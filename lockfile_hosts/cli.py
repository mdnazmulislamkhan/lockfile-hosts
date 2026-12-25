"""Command line for lockfile-hosts."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .scan import scan


def entry(host, port):
    return host if port == 443 else f"{host}:{port}"


def print_text(result):
    width = max((len(entry(*key)) for key in result.reasons), default=0)
    for host, port in sorted(result.reasons):
        # The same package can be locked in several folders of a monorepo.
        files = {}
        for (file, reason), count in result.reasons[host, port].items():
            files.setdefault(reason, []).append((file, count))
        label = entry(host, port)
        for reason, found in files.items():
            where = found[0][0] if len(found) == 1 else f"{len(found)} files"
            total = sum(count for _, count in found)
            if reason.endswith(("packages", "crates")):
                reason = f"{total} {reason if total > 1 else reason[:-1]}"
            print(f"{label:<{width}}  {reason} ({where})")
            label = ""
    if result.unchecked:
        print("\nInstall scripts this tool has no data on. They may need more hosts:")
        for package, file in sorted(result.unchecked.items()):
            print(f"  {package} ({file})")


def render(result, style):
    entries = [entry(*key) for key in sorted(result.reasons)]
    if style == "list":
        return "\n".join(entries)
    if style == "harden-runner":
        lines = [f"  {host}:{port}" for host, port in sorted(result.reasons)]
        return "\n".join(["allowed-endpoints: >", *lines])
    if style == "json":
        hosts = [
            {
                "host": host,
                "port": port,
                "reasons": [
                    {"file": file, "reason": reason, "count": count}
                    for (file, reason), count in found.items()
                ],
            }
            for (host, port), found in sorted(result.reasons.items())
        ]
        return json.dumps({"hosts": hosts, "unchecked": sorted(result.unchecked)}, indent=2)
    settings = {"network": {"allowedDomains": entries}}
    return json.dumps(settings if style == "srt" else {"sandbox": settings}, indent=2)


def read_allowlist(path):
    """Read a settings JSON file, or a text file with one host per line."""
    text = Path(path).read_text(encoding="utf-8-sig")
    if not text.lstrip().startswith(("{", "[")):
        lines = (line.split("#")[0].strip() for line in text.splitlines())
        return [line for line in lines if line]
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("sandbox", data).get("network", {}).get("allowedDomains")
    if not isinstance(data, list):
        raise ValueError("no network.allowedDomains list in it")
    return data


def is_allowed(host, port, allowlist):
    for pattern in allowlist:
        name, _, allowed_port = pattern.lower().partition(":")
        if allowed_port and allowed_port != str(port):
            continue
        if name in ("*", host) or (name.startswith("*.") and host.endswith(name[1:])):
            return True
    return False


def check(result, path):
    allowlist = read_allowlist(path)
    missing = [key for key in sorted(result.reasons) if not is_allowed(*key, allowlist)]
    for key in missing:
        first_file = {}
        for file, reason in result.reasons[key]:
            first_file.setdefault(reason, file)
        reasons = "; ".join(f"{reason} ({file})" for reason, file in first_file.items())
        print(f"missing: {entry(*key)}  {reasons}")
    if not missing:
        print(f"{path} allows all {len(result.reasons)} hosts.")
    if missing:
        return 1
    return 2 if result.unreadable else 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="lockfile-hosts",
        description="List the network hosts a project's dependency install needs, from its lockfiles.",
    )
    parser.add_argument("path", nargs="?", default=".", help="project folder (default: current folder)")
    parser.add_argument(
        "--format",
        choices=["text", "list", "json", "claude", "srt", "harden-runner"],
        default="text",
        help="output format (default: text)",
    )
    parser.add_argument(
        "--check",
        metavar="FILE",
        help="compare with an existing allowlist; exit 1 if a host is missing from it",
    )
    parser.add_argument(
        "--exclude",
        metavar="FOLDER",
        action="append",
        default=[],
        help="skip a folder, relative to PATH; * works; can be repeated",
    )
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    if not Path(args.path).is_dir():
        parser.error(f"{args.path} is not a folder")
    try:
        result = scan(args.path, args.exclude)
        for file, error in result.unreadable:
            print(f"lockfile-hosts: skipped {file}: {error}", file=sys.stderr)
        if not result.files:
            print(f"lockfile-hosts: no readable lockfiles in {args.path}", file=sys.stderr)
            return 2
        if args.check:
            return check(result, args.check)
    except (OSError, ValueError) as error:
        print(f"lockfile-hosts: {error}", file=sys.stderr)
        return 2

    if args.format == "text":
        print_text(result)
    else:
        print(render(result, args.format))
    return 0
