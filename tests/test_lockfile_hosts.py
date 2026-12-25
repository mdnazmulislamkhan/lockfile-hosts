import json

import pytest

from lockfile_hosts.cli import is_allowed, main
from lockfile_hosts.downloads import NO_DOWNLOAD, NPM_RULES, find_rule
from lockfile_hosts.scan import parse_url, scan

GITHUB_RELEASE = {"github.com", "release-assets.githubusercontent.com"}
PLAYWRIGHT = {"cdn.playwright.dev", "playwright.download.prss.microsoft.com", "storage.googleapis.com"}


@pytest.fixture
def project(tmp_path):
    def write(files):
        for name, content in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content if isinstance(content, str) else json.dumps(content))
        return tmp_path

    return write


def hosts(root, **options):
    return {host if port == 443 else f"{host}:{port}" for host, port in scan(root, **options).reasons}


def npm_lock(packages):
    return {"lockfileVersion": 3, "packages": {"": {}, **{f"node_modules/{k}": v for k, v in packages.items()}}}


def npm_entry(name, version, **extra):
    return {"version": version, "resolved": f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz", **extra}


def test_npm_install_script_download(project):
    root = project({"package-lock.json": npm_lock({"sqlite3": npm_entry("sqlite3", "5.1.7", hasInstallScript=True)})})
    assert hosts(root) == {"registry.npmjs.org"} | GITHUB_RELEASE


def test_npm_package_without_install_script_adds_no_download(project):
    root = project({"package-lock.json": npm_lock({"sqlite3": npm_entry("sqlite3", "5.1.7")})})
    assert hosts(root) == {"registry.npmjs.org"}


def test_unknown_install_script_is_reported(project):
    lock = npm_lock(
        {
            "mystery": npm_entry("mystery", "1.0.0", hasInstallScript=True),
            "esbuild": npm_entry("esbuild", "0.28.2", hasInstallScript=True),
        }
    )
    assert list(scan(project({"package-lock.json": lock})).unchecked) == ["mystery@1.0.0"]


def test_npm_skips_links_bundled_and_local_packages(project):
    lock = npm_lock(
        {
            "workspace": {"resolved": "packages/workspace", "link": True},
            "inside": {"version": "1.0.0", "inBundle": True},
            "local": {"version": "1.0.0", "resolved": "file:../local.tgz"},
        }
    )
    assert hosts(project({"package-lock.json": lock})) == set()


def test_npmrc_registry_replaces_the_public_one_only(project):
    lock = npm_lock(
        {
            "a": npm_entry("a", "1.0.0"),
            "@corp/b": {"version": "1.0.0", "resolved": "https://registry.npmjs.org/@corp/b/-/b-1.0.0.tgz"},
            "c": {"version": "1.0.0", "resolved": "https://mirror.example.com/c.tgz"},
        }
    )
    npmrc = "registry=https://npm.corp.example\n@corp:registry = https://scoped.corp.example:8443/\n"
    root = project({".npmrc": npmrc, "app/package-lock.json": lock})
    assert hosts(root) == {"npm.corp.example", "scoped.corp.example:8443", "mirror.example.com"}


@pytest.mark.parametrize(
    "url",
    [
        "git+ssh://git@github.com/owner/repo.git#abc",
        "git+https://github.com/owner/repo.git#abc",
        "https://codeload.github.com/owner/repo/tar.gz/abc",
    ],
)
def test_npm_github_dependency(project, url):
    found = hosts(project({"package-lock.json": npm_lock({"repo": {"version": "1.0.0", "resolved": url}})}))
    assert "codeload.github.com" in found
    assert "github.com:22" not in found


def test_npm_lockfile_version_1(project):
    lock = {
        "lockfileVersion": 1,
        "dependencies": {
            "a": {
                "version": "1.0.0",
                "resolved": "https://one.example.com/a.tgz",
                "dependencies": {"b": {"version": "1.0.0", "resolved": "https://two.example.com/b.tgz"}},
            },
            "c": {"version": "github:owner/c#abc"},
        },
    }
    assert hosts(project({"package-lock.json": lock})) == {
        "one.example.com",
        "two.example.com",
        "github.com",
        "codeload.github.com",
    }


def test_yarn_1(project):
    lock = """# yarn lockfile v1


"@scope/a@^1.0.0", "@scope/a@^1.1.0":
  version "1.1.0"
  resolved "https://registry.yarnpkg.com/@scope/a/-/a-1.1.0.tgz#abc"

playwright@^1.40.0:
  version "1.49.0"
  resolved "https://registry.yarnpkg.com/playwright/-/playwright-1.49.0.tgz#abc"
"""
    assert hosts(project({"yarn.lock": lock})) == {
        "registry.yarnpkg.com",
        "playwright.azureedge.net",
        "playwright.download.prss.microsoft.com",
    }


def test_yarn_berry(project):
    lock = """__metadata:
  version: 8

"@corp/a@npm:^1.0.0":
  version: 1.0.0
  resolution: "@corp/a@npm:1.0.0"

"app@workspace:.":
  version: 0.0.0-use.local
  resolution: "app@workspace:."

"b@owner/b":
  version: 2.0.0
  resolution: "b@https://github.com/owner/b.git#commit=abc"

"canvas@npm:^3.0.0":
  version: 3.2.5
  resolution: "canvas@npm:3.2.5"
"""
    yarnrc = 'npmScopes:\n  corp:\n    npmRegistryServer: "https://npm.corp.example"\n'
    assert hosts(project({"yarn.lock": lock, ".yarnrc.yml": yarnrc})) == {
        "npm.corp.example",
        "registry.yarnpkg.com",
        "codeload.github.com",
    } | GITHUB_RELEASE


def test_pnpm_with_two_documents(project):
    lock = """---
lockfileVersion: '9.0'

packages:

  '@pnpm/exe@12.0.0':
    resolution: {integrity: sha512-a}

---
lockfileVersion: '9.0'

packages:

  playwright@1.66.1:
    resolution: {integrity: sha512-a}
    engines: {node: '>=18'}

  tarball-package@https://files.example.com/x.tgz:
    resolution: {tarball: https://files.example.com/x.tgz}
    version: 1.0.0

  repo@git+https://git@github.com:owner/repo.git#abc:
    resolution: {commit: abc, repo: git@github.com:owner/repo.git, type: git}
    version: 1.0.0

snapshots:

  sqlite3@5.1.7: {}
"""
    result = scan(project({"pnpm-lock.yaml": lock}))
    assert {host for host, _ in result.reasons} == PLAYWRIGHT | {
        "registry.npmjs.org",
        "files.example.com",
        "github.com",
        "codeload.github.com",
    }


@pytest.mark.parametrize("key", ["/@sentry/cli@1.77.3", "/@sentry/cli/1.77.3", "'@sentry/cli@1.77.3(peer@1.0.0)'"])
def test_pnpm_key_styles(project, key):
    lock = f"packages:\n\n  {key}:\n    resolution: {{integrity: sha512-a}}\n"
    assert "downloads.sentry-cdn.com" in hosts(project({"pnpm-lock.yaml": lock}))


def test_bun(project):
    lock = """{
  // comment
  "lockfileVersion": 1,
  "packages": {
    "a": ["a@1.0.0", "", { "bin": "x,}" }, "sha512-a"],
    "b": ["b@1.0.0", "https://npm.example.com/b.tgz", {}, "sha512-a"],
    "c": ["c@github:owner/c#abc", {}, "owner-c-abc"],
    "d": ["d@workspace:packages/d"],
  },
}
"""
    assert hosts(project({"bun.lock": lock})) == {
        "registry.npmjs.org",
        "npm.example.com",
        "github.com",
        "api.github.com",
        "codeload.github.com",
    }


def test_requirements(project):
    text = """# https://comment.example.com
-i https://pypi.corp.example/simple
--extra-index-url=https://download.pytorch.org/whl/cpu
torch==2.5.0  # https://comment.example.com
Playwright[async]==1.40.0
tool @ git+https://git.example.com/team/tool@v1
-r other.txt
"""
    assert hosts(project({"requirements-dev.txt": text})) == {
        "pypi.corp.example",
        "download.pytorch.org",
        "download-r2.pytorch.org",
        "git.example.com",
        "playwright.azureedge.net",
        "playwright.download.prss.microsoft.com",
    }


def test_requirements_without_packages(project):
    assert hosts(project({"requirements.txt": "# nothing yet\n"})) == set()


def test_uv_lock(project):
    lock = """version = 1
[[package]]
name = "a"
version = "1"
source = { registry = "https://pypi.org/simple" }
wheels = [{ url = "https://files.pythonhosted.org/packages/a.whl" }]
[[package]]
name = "b"
version = "1"
source = { git = "https://github.com/owner/b?rev=main#abc" }
[[package]]
name = "app"
version = "1"
source = { editable = "." }
"""
    assert hosts(project({"uv.lock": lock})) == {"pypi.org", "files.pythonhosted.org", "github.com"}


def test_poetry_lock(project):
    lock = """[[package]]
name = "a"
version = "1"
[[package]]
name = "b"
version = "1"
[package.source]
type = "legacy"
url = "https://pypi.corp.example/simple"
[[package]]
name = "c"
version = "1"
[package.source]
type = "directory"
url = "../c"
"""
    assert hosts(project({"poetry.lock": lock})) == {"pypi.org", "files.pythonhosted.org", "pypi.corp.example"}


def test_cargo_lock(project):
    lock = """[[package]]
name = "app"
version = "1.0.0"
[[package]]
name = "a"
version = "1.0.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
[[package]]
name = "b"
version = "1.0.0"
source = "git+https://codeberg.org/owner/b?tag=v1#abc"
"""
    assert hosts(project({"Cargo.lock": lock})) == {"index.crates.io", "static.crates.io", "codeberg.org"}


def test_go(project):
    module = "module x\n\nrequire (\n\tgolang.org/x/sys v0.1.0\n)\n"
    root = project({"a/go.mod": module, "a/go.sum": "x", "b/go.mod": "module y\n"})
    assert hosts(root) == {"proxy.golang.org"}
    project({"b/go.mod": module})
    assert hosts(root) == {"proxy.golang.org", "sum.golang.org"}


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:4873/a.tgz",
        "http://127.0.0.1/a.tgz",
        "file:../a",
        "https://${HOST}/a",
        "https://bad\x1b[31m.example/a",
        "https://example.com:notaport/",
        "https://[broken/",
        "",
    ],
)
def test_unusable_urls(url):
    assert parse_url(url) is None


def test_user_part_of_a_url_is_dropped():
    assert parse_url("https://someone@npm.example.com/a") == ("npm.example.com", 443, "/a")


def test_node_modules_and_excluded_folders_are_skipped(project):
    lock = npm_lock({"a": npm_entry("a", "1.0.0")})
    root = project({"node_modules/x/package-lock.json": lock, "tests/fixtures/package-lock.json": lock})
    assert hosts(root, exclude=["tests/fix*"]) == set()
    assert hosts(root) == {"registry.npmjs.org"}


def test_rules_do_not_overlap_or_conflict():
    assert not NO_DOWNLOAD & set(NPM_RULES)
    for name, rules in NPM_RULES.items():
        assert rules[0].since == () and rules[-1].before == (), name
        for older, newer in zip(rules, rules[1:]):
            assert older.before == newer.since, name


def test_rule_for_unknown_and_prerelease_versions():
    assert find_rule(NPM_RULES, "playwright", None).since == (1, 57)
    assert find_rule(NPM_RULES, "playwright", "1.50.0-beta.1").since == (1, 50)


def test_allowlist_patterns():
    assert is_allowed("a.example.com", 443, ["*.example.com"])
    assert not is_allowed("example.com", 443, ["*.example.com"])
    assert not is_allowed("badexample.com", 443, ["*.example.com"])
    assert is_allowed("example.com", 443, ["Example.com:443"])
    assert not is_allowed("example.com", 443, ["example.com:22"])


def test_check_exit_codes(project, capsys):
    root = project(
        {
            "package-lock.json": npm_lock({"a": npm_entry("a", "1.0.0")}),
            "good.json": {"sandbox": {"network": {"allowedDomains": ["*.npmjs.org"]}}},
            "bad.txt": "pypi.org  # Python\n",
            "wrong.json": {"permissions": {}},
        }
    )
    assert main([str(root), "--check", str(root / "good.json")]) == 0
    capsys.readouterr()
    assert main([str(root), "--check", str(root / "bad.txt")]) == 1
    assert capsys.readouterr().out == "missing: registry.npmjs.org  npm packages (package-lock.json)\n"
    assert main([str(root), "--check", str(root / "wrong.json")]) == 2


def test_check_does_not_pass_when_a_lockfile_is_unreadable(project, capsys):
    root = project(
        {
            "package-lock.json": npm_lock({"a": npm_entry("a", "1.0.0")}),
            "web/package-lock.json": "<<<<<<< HEAD",
            "allow.txt": "registry.npmjs.org\n",
        }
    )
    assert main([str(root), "--check", str(root / "allow.txt")]) == 2
    assert "skipped web/package-lock.json" in capsys.readouterr().err


def test_output_formats(project, capsys):
    root = project({"package-lock.json": npm_lock({"a": npm_entry("a", "1.0.0")})})

    def output(style):
        assert main([str(root), "--format", style]) == 0
        return capsys.readouterr().out

    assert output("list") == "registry.npmjs.org\n"
    assert output("harden-runner") == "allowed-endpoints: >\n  registry.npmjs.org:443\n"
    domains = {"network": {"allowedDomains": ["registry.npmjs.org"]}}
    assert json.loads(output("srt")) == domains
    assert json.loads(output("claude")) == {"sandbox": domains}
    assert json.loads(output("json"))["hosts"][0]["reasons"] == [
        {"file": "package-lock.json", "reason": "npm packages", "count": 1}
    ]
    assert output("text") == "registry.npmjs.org  1 npm package (package-lock.json)\n"


def test_no_lockfile(tmp_path, capsys):
    assert main([str(tmp_path)]) == 2
    assert "no readable lockfiles" in capsys.readouterr().err
