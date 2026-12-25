"""Read lockfiles and collect the hosts an install has to reach."""

import json
import os
import re
import tomllib
from collections import defaultdict
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import urlsplit

from .downloads import NO_DOWNLOAD, NPM_RULES, PYPI_RULES, find_rule

SKIP_DIRS = {".git", ".hg", ".venv", "venv", "node_modules", "vendor", "site-packages", "__pycache__"}
NPM_REGISTRY = "https://registry.npmjs.org/"
YARN_REGISTRY = "https://registry.yarnpkg.com/"
PYPI = "https://pypi.org/simple"
CRATES_IO = {
    "registry+https://github.com/rust-lang/crates.io-index",
    "sparse+https://index.crates.io/",
}
DEFAULT_PORTS = {"https": 443, "http": 80, "ssh": 22, "git": 9418}
# Hosts that serve only part of an install, with the host they send clients to.
COMPANIONS = {
    "pypi.org": ["files.pythonhosted.org"],
    "download.pytorch.org": ["download-r2.pytorch.org"],
}
HOST = re.compile(r"(?=.{1,253}$)[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$")


class Result:
    def __init__(self):
        self.reasons = defaultdict(dict)  # (host, port) -> {(file, reason): count}
        self.unchecked = {}  # "name@version" -> file
        self.files = []
        self.unreadable = []  # (file, error)

    def add(self, host, port, file, reason):
        found = self.reasons[host, port]
        found[file, reason] = found.get((file, reason), 0) + 1

    def add_url(self, url, file, reason):
        target = parse_url(url)
        if target is None:
            return
        host, port, path = target
        self.add(host, port, file, reason)
        for companion in COMPANIONS.get(host, []) + github_companions(host, path):
            self.add(companion, 443, file, reason)

    def add_download(self, name, version, rule, file):
        when = rule.command or "install script"
        for host in rule.hosts:
            self.add(host, 443, file, f"{name}@{version or '?'}, {when}")


def parse_url(url):
    """Return (host, port, path), or None for local and unusable URLs."""
    url = re.sub(r"^(git|registry|sparse|direct|hg|svn|bzr)\+", "", url.strip())
    scp_style = re.match(r"(?:ssh://)?[\w.-]+@([\w.-]+):(?!\d+/)(.+)", url)
    if scp_style:
        url = f"ssh://{scp_style[1]}/{scp_style[2]}"
    try:
        parts = urlsplit(url)
        port = parts.port or DEFAULT_PORTS.get(parts.scheme)
    except ValueError:
        return None
    host = (parts.hostname or "").rstrip(".")
    if port is None or not HOST.match(host) or host.endswith(".localhost") or re.fullmatch(r"127\..*", host):
        return None
    return host, port, parts.path


def github_companions(host, path):
    if host != "github.com":
        return []
    if "/releases/download/" in path:
        return ["release-assets.githubusercontent.com"]
    if re.search(r"/(archive|tarball|zipball)/", path):
        return ["codeload.github.com"]
    return []


class NpmPackages:
    """Shared handling for the npm, yarn, pnpm and bun lockfiles."""

    def __init__(self, result, file, registries, replace_default=False):
        self.result = result
        self.file = file
        self.registries = registries
        self.replace_default = replace_default

    def add(self, name, version, url="", install_script=None):
        """install_script is None when the lockfile does not record it."""
        # npm swaps the public registry in lockfile URLs for the configured one.
        if not url or (self.replace_default and url.startswith(NPM_REGISTRY)):
            url = self.registries.get(name.split("/")[0]) or self.registries[""]
        # Git dependencies on GitHub are fetched as tarballs over HTTPS, even for ssh URLs.
        github = re.match(r"(?:git\+)?(?:\w+://)?(?:[^/@]+@)?github\.com[/:]([^/]+/[^/]+)$", url)
        if github:
            url = f"https://github.com/{github[1]}"
        self.result.add_url(url, self.file, "npm packages")
        if github:
            self.result.add("codeload.github.com", 443, self.file, "npm packages")

        rule = find_rule(NPM_RULES, name, version)
        if rule and (rule.command or install_script is not False):
            self.result.add_download(name, version, rule, self.file)
        elif install_script and not rule and name not in NO_DOWNLOAD:
            self.result.unchecked[f"{name}@{version}"] = self.file


def git_url(spec):
    """Expand the github:owner/repo shorthand; return "" for a registry version."""
    shorthand = re.match(r"(github|gitlab|bitbucket):", spec)
    if shorthand:
        return f"git+https://{shorthand[1]}.{'org' if shorthand[1] == 'bitbucket' else 'com'}/{spec[shorthand.end():]}"
    return spec if "://" in spec or spec.startswith("git@") else ""


def config_files(directory, root, name):
    """Yield the text of a config file from root down to directory."""
    folders = [directory, *directory.parents]
    for folder in reversed(folders[: folders.index(root) + 1]):
        path = folder / name
        if path.is_file():
            yield path.read_text(encoding="utf-8", errors="replace")


def npmrc_registries(directory, root):
    registries = {"": NPM_REGISTRY}
    for text in config_files(directory, root, ".npmrc"):
        for scope, url in re.findall(r"^\s*(?:(@[^:\s]+):)?registry\s*=\s*[\"']?([^\s\"']+)", text, re.M):
            registries[scope] = url
    return registries


def yarnrc_registries(directory, root):
    registries = {"": YARN_REGISTRY}
    for text in config_files(directory, root, ".yarnrc.yml"):
        scope = ""
        for line in text.splitlines():
            if line and not line[0].isspace():
                scope = ""
            elif re.match(r"\s+[\"']?[\w.-]+[\"']?:\s*$", line):
                scope = "@" + line.strip(" \t:\"'")
            match = re.match(r"\s*npmRegistryServer:\s*[\"']?([^\s\"']+)", line)
            if match:
                registries[scope] = match[1]
    return registries


def read_package_lock(path, root, file, result):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    npm = NpmPackages(result, file, npmrc_registries(path.parent, root), replace_default=True)
    if "packages" in data:
        for key, entry in data["packages"].items():
            if "node_modules/" not in key or entry.get("link") or entry.get("inBundle"):
                continue
            name = entry.get("name") or key.rpartition("node_modules/")[2]
            url = entry.get("resolved", "")
            if not url.startswith("file:"):
                npm.add(name, entry.get("version"), url, bool(entry.get("hasInstallScript")))
        return

    def walk(dependencies):  # lockfileVersion 1
        for name, entry in dependencies.items():
            version = entry.get("version", "")
            if not entry.get("bundled") and not version.startswith("file:"):
                npm.add(name, version, entry.get("resolved") or git_url(version))
            walk(entry.get("dependencies", {}))

    walk(data.get("dependencies", {}))


def read_yarn_lock(path, root, file, result):
    text = path.read_text(encoding="utf-8")
    berry = "__metadata:" in text
    npm = NpmPackages(result, file, yarnrc_registries(path.parent, root))
    for block in re.split(r"\n(?=\S)", text):
        if berry:
            match = re.search(r'^  resolution: "(@?[^@"]+)@([^"]+)"', block, re.M)
            if not match or re.match(r"(workspace|patch|link|portal|file|exec|virtual):", match[2]):
                continue
            url = "" if match[2].startswith("npm:") else git_url(match[2])
            name = match[1]
        else:
            match = re.match(r'"?(@?[^@"\s]+)@', block)
            resolved = re.search(r'^  resolved "([^"]+)"', block, re.M)
            if not match or not resolved:
                continue
            name, url = match[1], resolved[1]
        version = re.search(r'^  version:? "?([^"\s]+)', block, re.M)
        npm.add(name, version[1] if version else None, url)


def read_pnpm_lock(path, root, file, result):
    npm = NpmPackages(result, file, npmrc_registries(path.parent, root))
    text = path.read_text(encoding="utf-8")
    # Newer pnpm versions write two YAML documents, each with its own packages.
    sections = re.findall(r"^packages:\s*\n((?:(?:[ \t].*)?\n)*)", text + "\n", re.M)
    for block in re.split(r"\n(?=  \S)", "\n" + "\n".join(sections)):
        key = re.match(r"  '?/?(@[^/]+/[^@/']+|[^@/'][^@/']*)[@/]([^'():]+)", block)
        tarball = re.search(r"(?:tarball|repo): '?([^\s,}']+)", block)
        if key:
            npm.add(key[1], key[2].split("_")[0], tarball[1] if tarball else "")
        elif tarball:
            name = re.search(r"^    name: '?([^'\s]+)", block, re.M)
            npm.add(name[1] if name else "", None, tarball[1])


def read_bun_lock(path, root, file, result):
    text = path.read_text(encoding="utf-8")
    # bun.lock is JSON with comments and trailing commas. Strings are kept as they are.
    string = r'("(?:[^"\\]|\\.)*")'
    text = re.sub(string + r"|//[^\n]*", lambda m: m[1] or "", text)
    text = re.sub(string + r"|,(?=\s*[}\]])", lambda m: m[1] or "", text)
    npm = NpmPackages(result, file, npmrc_registries(path.parent, root))
    for entry in json.loads(text).get("packages", {}).values():
        name, _, version = entry[0].rpartition("@") if "://" not in entry[0] else split_spec(entry[0])
        if re.match(r"(workspace|file|link|root):", version):
            continue
        url = entry[1] if len(entry) > 1 and isinstance(entry[1], str) and "://" in entry[1] else ""
        if version.startswith("github:"):
            result.add("api.github.com", 443, file, "npm packages")
        npm.add(name, version, url or git_url(version))


def split_spec(spec):
    at = spec.index("@", 1)
    return spec[:at], "@", spec[at + 1 :]


def add_python(result, file, name, version):
    rule = find_rule(PYPI_RULES, name, version)
    if rule:
        result.add_download(name, version, rule, file)


def read_requirements(path, root, file, result):
    index, extra, packages = PYPI, [], False
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = re.sub(r"(^|\s)#.*", "", line).strip()
        option = re.match(r"(-i|--index-url|--extra-index-url|-f|--find-links)[\s=]+(\S+)", line)
        if option:
            if option[1] in ("-i", "--index-url"):
                index = option[2]
            else:
                extra.append(option[2])
            continue
        url = re.search(r"(?:^|\s|@)((?:\w+\+)?\w+://\S+)", line)
        if url:
            result.add_url(url[1], file, "Python packages")
        elif re.match(r"[A-Za-z0-9]", line):
            packages = True
            pin = re.match(r"([\w.-]+)(?:\[[^\]]*\])?\s*(?:==\s*([\w.]+))?", line)
            add_python(result, file, pin[1].lower(), pin[2])
    if packages:
        for url in [index, *extra]:
            result.add_url(url, file, "Python packages")


def read_uv_lock(path, root, file, result):
    for package in load_toml(path).get("package", []):
        source = package.get("source", {})
        if source.get("registry"):
            result.add_url(source["registry"], file, "Python packages")
        for url in [source.get("git"), source.get("url")]:
            if url:
                result.add_url(url, file, "Python packages")
        for artifact in [package.get("sdist", {}), *package.get("wheels", [])]:
            if artifact.get("url"):
                result.add_url(artifact["url"], file, "Python packages")
        add_python(result, file, package.get("name"), package.get("version"))


def read_poetry_lock(path, root, file, result):
    for package in load_toml(path).get("package", []):
        source = package.get("source", {})
        if source.get("type") not in ("directory", "file"):
            result.add_url(source.get("url", PYPI), file, "Python packages")
        add_python(result, file, package.get("name"), package.get("version"))


def read_cargo_lock(path, root, file, result):
    for package in load_toml(path).get("package", []):
        source = package.get("source")
        if source in CRATES_IO:
            result.add("index.crates.io", 443, file, "Rust crates")
            result.add("static.crates.io", 443, file, "Rust crates")
        elif source:
            result.add_url(source, file, "Rust crates")


def read_go_mod(path, root, file, result):
    text = path.read_text(encoding="utf-8")
    if not re.search(r"^\s*require\b", text, re.M):
        return
    result.add("proxy.golang.org", 443, file, "Go modules")
    if not path.with_name("go.sum").is_file():
        result.add("sum.golang.org", 443, file, "Go checksums, because there is no go.sum")


def load_toml(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


READERS = {
    "package-lock.json": read_package_lock,
    "npm-shrinkwrap.json": read_package_lock,
    "yarn.lock": read_yarn_lock,
    "pnpm-lock.yaml": read_pnpm_lock,
    "bun.lock": read_bun_lock,
    "uv.lock": read_uv_lock,
    "poetry.lock": read_poetry_lock,
    "Cargo.lock": read_cargo_lock,
    "go.mod": read_go_mod,
}


def reader_for(path):
    if path.name in READERS:
        return READERS[path.name]
    if path.suffix == ".txt" and ("requirements" in path.stem or path.parent.name == "requirements"):
        return read_requirements
    return None


def is_excluded(folder, patterns):
    return any(fnmatch(folder, pattern.rstrip("/")) for pattern in patterns)


def scan(root, exclude=()):
    root = Path(root).resolve()
    result = Result()
    for folder, dirs, names in os.walk(root):
        relative = Path(folder).relative_to(root)
        dirs[:] = sorted(
            d for d in dirs if d not in SKIP_DIRS and not is_excluded((relative / d).as_posix(), exclude)
        )
        for name in sorted(names):
            path = Path(folder, name)
            reader = reader_for(path)
            if reader is None or not path.is_file():
                continue
            file = path.relative_to(root).as_posix()
            try:
                reader(path, root, file, result)
            except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
                result.unreadable.append((file, error))
            else:
                result.files.append(file)
    return result
