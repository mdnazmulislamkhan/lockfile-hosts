"""npm packages that download more files from outside the registry.

The rules come from installing the packages behind a logging proxy on Linux x64
and reading which hosts they contacted. For a few packages the hosts or version
limits come from the package code or npm metadata.
"""

import re
from typing import NamedTuple

GITHUB_RELEASE = ("github.com", "release-assets.githubusercontent.com")
PLAYWRIGHT_MIRROR = "playwright.download.prss.microsoft.com"
NODE_HEADERS = "nodejs.org"


class Rule(NamedTuple):
    hosts: tuple
    since: tuple = ()
    before: tuple = ()
    command: str = ""  # set when a later command downloads, not the install script


def _playwright(command=""):
    return [
        Rule(("playwright.azureedge.net", PLAYWRIGHT_MIRROR), before=(1, 50), command=command),
        Rule(("cdn.playwright.dev", PLAYWRIGHT_MIRROR), since=(1, 50), before=(1, 57), command=command),
        Rule(
            ("cdn.playwright.dev", PLAYWRIGHT_MIRROR, "storage.googleapis.com"),
            since=(1, 57),
            command=command,
        ),
    ]


NPM_RULES = {
    "@playwright/browser-chromium": _playwright(),
    "@playwright/browser-firefox": _playwright(),
    "@playwright/browser-webkit": _playwright(),
    "@prisma/engines": [Rule(("binaries.prisma.sh",))],
    "@railway/cli": [Rule(GITHUB_RELEASE)],
    "@sentry/cli": [Rule(("downloads.sentry-cdn.com",), before=(2, 22, 3)), Rule((), since=(2, 22, 3))],
    "@tensorflow/tfjs-node": [Rule(("storage.googleapis.com",))],
    "argon2": [Rule(GITHUB_RELEASE, before=(0, 40)), Rule((), since=(0, 40))],
    "bigint-buffer": [Rule((NODE_HEADERS,))],
    "bcrypt": [Rule(GITHUB_RELEASE, before=(6,)), Rule((), since=(6,))],
    "better-sqlite3": [Rule(GITHUB_RELEASE, before=(13,)), Rule((), since=(13,))],
    "canvas": [Rule(GITHUB_RELEASE)],
    "chromedriver": [
        Rule(("chromedriver.storage.googleapis.com",), before=(115,)),
        Rule(("googlechromelabs.github.io", "storage.googleapis.com"), since=(115,)),
    ],
    "cpu-features": [Rule((NODE_HEADERS,))],
    "cwebp-bin": [Rule(("raw.githubusercontent.com",))],
    "cypress": [Rule(("download.cypress.io", "cdn.cypress.io"))],
    "deasync": [Rule((NODE_HEADERS,))],
    "dtrace-provider": [Rule((NODE_HEADERS,))],
    "duckdb": [Rule(("npm.duckdb.org",))],
    "dugite": [Rule(GITHUB_RELEASE)],
    "electron": [
        Rule(GITHUB_RELEASE, before=(42,)),
        Rule(GITHUB_RELEASE, since=(42,), command="the first `electron` run"),
    ],
    "electron-chromedriver": [Rule(GITHUB_RELEASE)],
    "faiss-node": [Rule(GITHUB_RELEASE)],
    "ffmpeg-static": [Rule(GITHUB_RELEASE)],
    "gifsicle": [Rule(("raw.githubusercontent.com",))],
    "gl": [Rule(GITHUB_RELEASE)],
    "grpc-tools": [Rule(("node-precompiled-binaries.grpc.io",))],
    "hnswlib-node": [Rule((NODE_HEADERS,))],
    "hugo-bin": [Rule(GITHUB_RELEASE)],
    "hugo-extended": [Rule(GITHUB_RELEASE)],
    "jpegtran-bin": [Rule(("raw.githubusercontent.com",))],
    "kerberos": [Rule(GITHUB_RELEASE)],
    "keytar": [Rule(GITHUB_RELEASE)],
    "mongodb-memory-server": [Rule(("fastdl.mongodb.org",))],
    "mozjpeg": [Rule(("raw.githubusercontent.com",))],
    "ngrok": [Rule(("bin.equinox.io",))],
    "node-pty": [Rule((NODE_HEADERS,))],
    "node-sass": [Rule((*GITHUB_RELEASE, NODE_HEADERS))],
    "onnxruntime-node": [Rule(GITHUB_RELEASE, before=(1, 22)), Rule(("api.nuget.org",), since=(1, 22))],
    "optipng-bin": [Rule(("raw.githubusercontent.com",))],
    "phantomjs-prebuilt": [Rule(GITHUB_RELEASE)],
    "playwright": _playwright("`playwright install`"),
    "playwright-chromium": _playwright(),
    "playwright-firefox": _playwright(),
    "playwright-webkit": _playwright(),
    "pngquant-bin": [Rule(("raw.githubusercontent.com",))],
    "protoc-gen-js": [Rule(GITHUB_RELEASE)],
    "puppeteer": [
        Rule(("storage.googleapis.com",), before=(20,)),
        Rule(("storage.googleapis.com", "edgedl.me.gvt1.com"), since=(20,), before=(22,)),
        Rule(("storage.googleapis.com",), since=(22,)),
    ],
    "re2": [Rule(GITHUB_RELEASE)],
    "registry-js": [Rule((NODE_HEADERS,))],
    "sharp": [Rule(GITHUB_RELEASE, before=(0, 33)), Rule((), since=(0, 33))],
    "ssh2": [Rule((NODE_HEADERS,))],
    "snyk": [Rule(("static.snyk.io", "downloads.snyk.io"))],
    "sqlite3": [Rule(GITHUB_RELEASE)],
    "supabase": [Rule(GITHUB_RELEASE, before=(2, 99)), Rule((), since=(2, 99))],
    "tree-sitter-cli": [Rule(GITHUB_RELEASE)],
    "unix-dgram": [Rule((NODE_HEADERS,))],
    "wasm-pack": [Rule(GITHUB_RELEASE)],
    "youtube-dl-exec": [Rule(("api.github.com", *GITHUB_RELEASE))],
}

# These have install scripts that contacted nothing outside the registry in the same check.
NO_DOWNLOAD = {
    "@ast-grep/cli",
    "@biomejs/biome",
    "@bufbuild/buf",
    "@github/keytar",
    "@parcel/watcher",
    "@prisma/client",
    "@serialport/bindings-cpp",
    "@swc/core",
    "@vscode/vsce-sign",
    "aws-sdk",
    "bufferutil",
    "core-js",
    "dprint",
    "electron-winstaller",
    "es5-ext",
    "esbuild",
    "fsevents",
    "isolated-vm",
    "lefthook",
    "leveldown",
    "lmdb",
    "msgpackr-extract",
    "msw",
    "node-llama-cpp",
    "nx",
    "prisma",
    "protobufjs",
    "simple-git-hooks",
    "tree-sitter",
    "tree-sitter-bash",
    "unrs-resolver",
    "utf-8-validate",
    "workerd",
    "vue-demi",
    "zeromq",
}

PYPI_RULES = {"playwright": NPM_RULES["playwright"]}


def version_key(version):
    match = re.match(r"\d+(?:\.\d+)*", version or "")
    return tuple(int(part) for part in match.group().split(".")) if match else None


def find_rule(rules, name, version):
    """Return the rule for a package version, or None when there is none.

    An unknown version gets the newest rule.
    """
    candidates = rules.get(name, [])
    key = version_key(version)
    if key is None:
        return candidates[-1] if candidates else None
    for rule in candidates:
        if key >= rule.since and (not rule.before or key < rule.before):
            return rule
    return None
