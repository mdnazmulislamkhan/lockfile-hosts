# lockfile-hosts

A sandbox or CI firewall with a host allowlist breaks `npm ci` when a package downloads a browser or a prebuilt binary from a host you did not list. You find the missing hosts one 403 at a time.

`lockfile-hosts` reads the lockfiles in a project and prints the hosts the install needs, with the package that needs each one. It runs no project code and makes no network requests.

People have hit this with [Playwright browsers](https://github.com/anthropics/claude-code/issues/15583) and [GitHub release files](https://github.com/anthropics/claude-code/issues/19512) in Claude Code on the web, and have asked for [better defaults](https://github.com/anthropics/sandbox-runtime/issues/18) in Anthropic's sandbox-runtime.

## Install

```
pipx install git+https://github.com/mdnazmulislamkhan/lockfile-hosts
```

It needs Python 3.11 or newer and has no dependencies.

## Use

In a clone of [earendil-works/pi](https://github.com/earendil-works/pi) at `cd9c7cd`:

```
$ lockfile-hosts
github.com                            canvas@3.2.3, install script (package-lock.json)
index.crates.io                       116 Rust crates (packages/env/daemon/Cargo.lock)
nodejs.org                            cpu-features@0.0.10, install script (2 files)
                                      ssh2@1.17.0, install script (2 files)
registry.npmjs.org                    660 npm packages (5 files)
release-assets.githubusercontent.com  canvas@3.2.3, install script (package-lock.json)
static.crates.io                      116 Rust crates (packages/env/daemon/Cargo.lock)
```

Check an allowlist you already have. Here `allowed.txt` has `registry.npmjs.org`, `*.crates.io` and `github.com`. The exit code is 1 when a host is missing, so this can run in CI after a dependency change:

```
$ lockfile-hosts --check allowed.txt
missing: nodejs.org  cpu-features@0.0.10, install script (package-lock.json); ssh2@1.17.0, install script (package-lock.json)
missing: release-assets.githubusercontent.com  canvas@3.2.3, install script (package-lock.json)
```

The file can be a text file with one host per line, or a JSON settings file with `network.allowedDomains` or `sandbox.network.allowedDomains`. Entries such as `*.crates.io` and `example.com:443` work.

`--format` prints the list for another tool:

| Format | Output |
|---|---|
| `claude` | the `sandbox.network.allowedDomains` setting of Claude Code |
| `srt` | the `network.allowedDomains` setting of sandbox-runtime |
| `harden-runner` | the `allowed-endpoints` input of StepSecurity's GitHub Action |
| `list` | one host per line |
| `json` | hosts with ports, files and reasons |

`--exclude FOLDER` skips a folder such as test fixtures. You can repeat it.

Read the list before you allow it. A lockfile can name any host, and allowing `github.com` also gives code in the sandbox a place to send data.

## What it reads

- `package-lock.json`, `npm-shrinkwrap.json`, `yarn.lock`, `pnpm-lock.yaml` and `bun.lock`, with registries from `.npmrc` and `.yarnrc.yml` inside the project
- `requirements*.txt`, `uv.lock` and `poetry.lock`
- `Cargo.lock` and `go.mod`

A lockfile does not say what an install script downloads. For that there is a table in [downloads.py](lockfile_hosts/downloads.py), with version ranges, because hosts change: Playwright 1.49 and 1.50 use different ones. It was built by installing packages behind a logging proxy and reading which hosts they contacted. For a few packages the hosts or the version limits come from the package code or npm metadata.

When `package-lock.json` marks an install script that is not in the table, the package is listed under the hosts as unchecked.

The output was tested by running installs through a proxy that blocked every host except the ones this tool printed. A test project with Playwright, Puppeteer, Electron and better-sqlite3 installed with npm, pnpm, Yarn 1, Yarn 4 and Bun. Installs with pip, uv, Cargo and Go worked too.

## Similar tools

- [whocalls](https://github.com/Nithinfgs/whocalls) runs a command and records the hosts it contacts. That covers any command and catches things a table cannot. The install has to run with open network access first.
- [harden-runner](https://github.com/step-security/harden-runner) does the same for GitHub Actions jobs in audit mode, and can then block other hosts.
- [lockfile-lint](https://github.com/lirantal/lockfile-lint) checks that npm and Yarn lockfile URLs point only to hosts you trust. It does not cover install script downloads.

## Limits

- The table was checked on Linux x64. Other systems can use other hosts.
- `yarn.lock`, `pnpm-lock.yaml` and `bun.lock` do not mark install scripts, so unknown ones are not reported there.
- Downloads by Cargo build scripts, Python source builds and your own scripts are not detected. Neither are downloads of Node, Python or Rust themselves.
- Mirrors set through environment variables or your home folder are not seen.
- The list can be longer than one install needs, for example when pnpm is set to skip a build script.

## Development

```
pip install -e . pytest
pytest
```

To add a package to the table, install it behind a logging proxy and include the hosts you saw in the pull request.

MIT license.
