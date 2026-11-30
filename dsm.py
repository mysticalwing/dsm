#!/usr/bin/env python3
"""
dsm - Debian Source Manager

A `nrm`-style mirror switcher for Debian apt sources.

Usage:
    dsm list                 Show all known mirrors (marks current one)
    dsm current              Show the current mirror + raw sources
    dsm use <name>           Switch to a mirror (needs root / sudo)
    dsm use <name> --dry-run Preview the new sources.list without writing
    dsm speedtest            Benchmark all mirrors, show latency ranking
    dsm speedtest --use-fastest   Benchmark and switch to the fastest
    dsm restore              Restore the most recent backup
    dsm add <name> <base>    Add a custom mirror (main archive URL)
    dsm remove <name>        Remove a custom mirror
    dsm ping <name>          Ping/normalize a single mirror with timing

Options:
    --root PATH       Debian root (default /)
    --codename NAME   Override release codename (default: auto-detect)
    --json            Machine-readable output where supported
    -q, --quiet       Less chatter

Mirror config is stored in ~/.config/dsm/mirrors.json (custom entries only).
Every switch writes a timestamped backup next to the sources file.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "dsm"
CONFIG_FILE = CONFIG_DIR / "mirrors.json"

# ---------------------------------------------------------------------------
# Built-in mirror definitions
# ---------------------------------------------------------------------------
# `archive`  = base URL for the main Debian archive (dists/... layout).
# `security` = base URL for the security archive.
# Both may be None for non-Debian derivatives -> handled by templates.
# `distros` restricts a mirror to specific distro ids; empty = any Debian.
BUILTIN_MIRRORS: dict[str, dict] = {
    "tuna": {
        "name": "Tsinghua TUNA (清华)",
        "archive": "https://mirrors.tuna.tsinghua.edu.cn/debian",
        "security": "https://mirrors.tuna.tsinghua.edu.cn/debian-security",
    },
    "ustc": {
        "name": "USTC (中科大)",
        "archive": "https://mirrors.ustc.edu.cn/debian",
        "security": "https://mirrors.ustc.edu.cn/debian-security",
    },
    "aliyun": {
        "name": "Aliyun (阿里云)",
        "archive": "https://mirrors.aliyun.com/debian",
        "security": "https://mirrors.aliyun.com/debian-security",
    },
    "tencent": {
        "name": "Tencent Cloud (腾讯云)",
        "archive": "https://mirrors.cloud.tencent.com/debian",
        "security": "https://mirrors.cloud.tencent.com/debian-security",
    },
    "huawei": {
        "name": "Huawei Cloud (华为云)",
        "archive": "https://mirrors.huaweicloud.com/debian",
        "security": "https://mirrors.huaweicloud.com/debian-security",
    },
    "bfsu": {
        "name": "BFSU (北外)",
        "archive": "https://mirrors.bfsu.edu.cn/debian",
        "security": "https://mirrors.bfsu.edu.cn/debian-security",
    },
    "nju": {
        "name": "NJU (南京大学)",
        "archive": "https://mirror.nju.edu.cn/debian",
        "security": "https://mirror.nju.edu.cn/debian-security",
    },
    "sjtu": {
        "name": "SJTU (上海交大)",
        "archive": "https://mirror.sjtu.edu.cn/debian",
        "security": "https://mirror.sjtu.edu.cn/debian-security",
    },
    "163": {
        "name": "NetEase 163 (网易)",
        "archive": "http://mirrors.163.com/debian",
        "security": "http://mirrors.163.com/debian-security",
    },
    "official": {
        "name": "Debian Official",
        "archive": "http://deb.debian.org/debian",
        "security": "http://security.debian.org/debian-security",
    },
    "cf": {
        "name": "Debian CDN (Cloudflare)",
        "archive": "https://cdn-fastly.deb.debian.org/debian",
        "security": "https://cdn-fastly.deb.debian.org/debian-security",
    },
}

# Standard Debian components to emit when generating lists.
DEFAULT_COMPONENTS = "main non-free-firmware"

# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------
_USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str, s: str) -> str:
    if not _USE_COLOR:
        return s
    return f"\033[{code}m{s}\033[0m"


def green(s: str) -> str:
    return _c("32", s)


def yellow(s: str) -> str:
    return _c("33", s)


def red(s: str) -> str:
    return _c("31", s)


def cyan(s: str) -> str:
    return _c("36", s)


def bold(s: str) -> str:
    return _c("1", s)


def dim(s: str) -> str:
    return _c("2", s)


def err(msg: str) -> None:
    print(red("error: ") + msg, file=sys.stderr)


def ok(msg: str) -> None:
    print(green("✓ ") + msg)


class DsmError(Exception):
    """User-facing error: printed without a traceback, exits non-zero."""


# ---------------------------------------------------------------------------
# Config persistence
# ---------------------------------------------------------------------------
def load_custom_mirrors() -> dict[str, dict]:
    if not CONFIG_FILE.exists():
        return {}
    try:
        data = json.loads(CONFIG_FILE.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        err(f"cannot read {CONFIG_FILE}: {e}")
        return {}
    return data.get("mirrors", {})


def save_custom_mirrors(mirrors: dict[str, dict]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps({"mirrors": mirrors}, indent=2, ensure_ascii=False) + "\n",
        "utf-8",
    )


def all_mirrors() -> dict[str, dict]:
    merged = {k: v for k, v in BUILTIN_MIRRORS.items()}
    merged.update(load_custom_mirrors())
    return merged


# ---------------------------------------------------------------------------
# System detection
# ---------------------------------------------------------------------------
@dataclass
class Distro:
    id: str
    codename: str
    root: Path = Path("/")

    @property
    def sources_file(self) -> Path:
        # Prefer existing legacy file; fall back to the modern deb822 layout.
        legacy = self.root / "etc/apt/sources.list"
        deb822 = self.root / "etc/apt/sources.list.d/debian.sources"
        if legacy.exists():
            return legacy
        if deb822.exists():
            return deb822
        return legacy

    @property
    def is_deb822(self) -> bool:
        return self.sources_file.suffix == ".sources"


def read_os_release(root: Path) -> dict[str, str]:
    path = root / "etc/os-release"
    if not path.exists():
        path = root / "usr/lib/os-release"
    info: dict[str, str] = {}
    if path.exists():
        for line in path.read_text("utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            info[k.strip()] = v.strip().strip('"').strip("'")
    return info


def detect_distro(root: Path, codename_override: str | None) -> Distro:
    info = read_os_release(root)
    distro_id = info.get("ID", "debian")
    codename = (
        codename_override
        or info.get("VERSION_CODENAME")
        or info.get("DEBIAN_CODENAME")
        or ""
    )
    if not codename:
        # Debian derivatives sometimes only expose UBUNTU_CODENAME-like keys.
        codename = info.get("VERSION", "").split("(")[-1].split(")")[0].strip()
    if not codename:
        raise DsmError("cannot detect codename; pass --codename")
    return Distro(id=distro_id, codename=codename, root=root)


# ---------------------------------------------------------------------------
# Sources generation
# ---------------------------------------------------------------------------
def generate_sources(distro: Distro, mirror: dict) -> str:
    """Build the full sources content for Debian (legacy format)."""
    archive = mirror["archive"].rstrip("/")
    security = (mirror.get("security") or "").rstrip("/")

    comps = DEFAULT_COMPONENTS
    suites = [
        ("", f"deb {archive}/ {distro.codename} {comps}"),
        ("", f"deb-src {archive}/ {distro.codename} {comps}"),
        ("", f"deb {archive}/ {distro.codename}-updates {comps}"),
        ("", f"deb-src {archive}/ {distro.codename}-updates {comps}"),
        ("", f"deb {archive}/ {distro.codename}-backports {comps}"),
        ("", f"deb-src {archive}/ {distro.codename}-backports {comps}"),
    ]
    if security:
        suites.append(
            ("", f"deb {security}/ {distro.codename}-security {comps}"),
        )
        suites.append(
            ("", f"deb-src {security}/ {distro.codename}-security {comps}"),
        )

    # Only emit deb-src for archives that actually host the codename's Sources.
    # (Most Debian mirrors do; keep it simple and keep source lines.)
    header = [
        f"# Generated by dsm (Debian Source Manager)",
        f"# mirror: {mirror.get('name', '?')}",
        f"# codename: {distro.codename}",
        f"# generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
    ]
    return "\n".join(header) + "\n".join(line for _, line in suites) + "\n"


# ---------------------------------------------------------------------------
# Current mirror detection
# ---------------------------------------------------------------------------
_HOST_TO_MIRROR: dict[str, str] = {}
for _key, _m in BUILTIN_MIRRORS.items():
    for _url_key in ("archive", "security"):
        _u = _m.get(_url_key)
        if _u:
            _HOST_TO_MIRROR[urlparse(_u).netloc] = _key


def current_mirror_key(distro: Distro, mirrors: dict[str, dict]) -> str | None:
    path = distro.sources_file
    if not path.exists():
        return None
    try:
        text = path.read_text("utf-8", errors="ignore")
    except OSError:
        return None

    urls = _extract_urls(text)
    if not urls:
        return None

    merged_hosts = dict(_HOST_TO_MIRROR)
    for key, m in mirrors.items():
        if key in BUILTIN_MIRRORS:
            continue
        for u in (m.get("archive"), m.get("security")):
            if u:
                merged_hosts[urlparse(u).netloc] = key

    for url in urls:
        host = urlparse(url).netloc
        if host in merged_hosts:
            return merged_hosts[host]
    # Unknown mirror: return a pseudo key of the first host.
    return "custom:" + urlparse(urls[0]).netloc


def _extract_urls(text: str) -> list[str]:
    urls: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("deb ", "deb-src ")):
            parts = line.split()
            if len(parts) >= 2:
                url = parts[1]
                # Old-style: deb URL distro components
                if not url.endswith("/"):
                    urls.append(url + "/")
                else:
                    urls.append(url)
        elif "URIs:" in line:
            after = line.split("URIs:", 1)[1].strip()
            if after:
                u = after.split()[0]
                urls.append(u if u.endswith("/") else u + "/")
    return urls


# ---------------------------------------------------------------------------
# Writing / backup
# ---------------------------------------------------------------------------
def backup_path(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return path.with_name(f"{path.name}.dsm-bak.{stamp}")


def _needs_root(path: Path) -> bool:
    if os.geteuid() == 0:
        return False
    parent = path.parent
    # Can the current user write into the directory that contains the file?
    try:
        return not os.access(parent, os.W_OK) or (
            path.exists() and not os.access(path, os.W_OK)
        )
    except OSError:
        return True


def _sudo_run(argv: list[str]) -> int:
    """Run argv through sudo, inheriting terminal for password prompt."""
    try:
        return os.spawnvp(os.P_WAIT, "sudo", ["sudo", *argv])
    except FileNotFoundError:
        err("sudo not found; re-run as root")
        return 127


def write_file(path: Path, content: str, dry_run: bool) -> None:
    if dry_run:
        print(dim(f"--- {path} (dry-run) ---"))
        print(content, end="")
        print(dim("--- end ---"))
        return

    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists():
        bak = backup_path(path)
        data = path.read_bytes()
        if _needs_root(bak):
            if _sudo_run(["cp", "-a", str(path), str(bak)]) != 0:
                raise DsmError("backup failed")
        else:
            shutil.copy2(path, bak)
        print(dim(f"backup -> {bak}"))

    if _needs_root(path):
        # tee via sudo so we never lose content on partial writes
        import subprocess

        proc = subprocess.run(
            ["sudo", "tee", str(path)],
            input=content.encode(),
            stdout=subprocess.DEVNULL,
        )
        if proc.returncode != 0:
            raise DsmError(f"failed to write {path}")
    else:
        path.write_text(content, "utf-8")


def restore_latest(distro: Distro, dry_run: bool) -> None:
    path = distro.sources_file
    candidates = sorted(path.parent.glob(f"{path.name}.dsm-bak.*"))
    if not candidates:
        raise DsmError(f"no dsm backups found next to {path}")
    bak = candidates[-1]
    content = bak.read_text("utf-8", errors="ignore")
    print(dim(f"restoring from {bak}"))
    write_file(path, content, dry_run)
    if not dry_run:
        ok(f"restored {path}")


# ---------------------------------------------------------------------------
# Speed test
# ---------------------------------------------------------------------------
def _probe(url: str, timeout: float = 4.0) -> float | None:
    """Return latency in seconds for an HTTP HEAD/GET of url, else None."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "dsm/speedtest"})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            # read a little to force a round trip
            resp.read(2048)
        return time.perf_counter() - start
    except (urllib.error.URLError, socket.timeout, ssl.SSLError, OSError):
        return None


def mirror_probe_url(mirror: dict, distro: Distro) -> str:
    base = mirror.get("archive") or mirror.get("security")
    if not base:
        return ""
    base = base.rstrip("/")
    return f"{base}/dists/{distro.codename}/Release"


def speedtest(
    distro: Distro, mirrors: dict[str, dict], use_fastest: bool, dry_run: bool
) -> None:
    print(bold(f"Benchmarking {len(mirrors)} mirrors (codename: {distro.codename})…\n"))
    results: list[tuple[str, float | None]] = []
    for key, m in mirrors.items():
        url = mirror_probe_url(m, distro)
        if not url:
            results.append((key, None))
            continue
        t = _probe(url)
        results.append((key, t))

    # Best of 2 attempts for reliability
    refined: list[tuple[str, float | None]] = []
    for key, t in results:
        if t is not None:
            m = mirrors[key]
            url = mirror_probe_url(m, distro)
            t2 = _probe(url)
            if t2 is not None:
                t = min(t, t2)
        refined.append((key, t))

    refined.sort(key=lambda kv: (kv[1] is None, kv[1] if kv[1] else 9e9))
    for key, t in refined:
        name = mirrors[key].get("name", key)
        if t is None:
            print(f"  {red('✗')} {key:<10} {name:<28} {dim('unreachable')}")
        else:
            bar = "▌" * max(1, min(30, int(t * 1000 / 10)))
            print(f"  {green('•')} {key:<10} {name:<28} {t*1000:8.1f} ms  {cyan(bar)}")

    if use_fastest:
        best = next((k for k, t in refined if t is not None), None)
        if not best:
            raise DsmError("no reachable mirror found")
        print()
        ok(f"fastest: {best}")
        _do_use(distro, mirrors, best, dry_run)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def _do_use(
    distro: Distro, mirrors: dict[str, dict], key: str, dry_run: bool
) -> None:
    if key not in mirrors:
        raise DsmError(f"unknown mirror: {key!r}. Run `dsm list`.")
    mirror = mirrors[key]
    if not mirror.get("archive"):
        raise DsmError(f"mirror {key!r} has no archive URL")

    content = generate_sources(distro, mirror)
    print(cyan(f"switching to {bold(key)}") + f"  ({mirror.get('name', '?')})")
    write_file(distro.sources_file, content, dry_run)
    if not dry_run:
        ok(f"{distro.sources_file} updated")
        print(dim("run `sudo apt update` to refresh package indexes"))


def cmd_list(distro: Distro, mirrors: dict[str, dict], as_json: bool) -> None:
    current = current_mirror_key(distro, mirrors)
    if as_json:
        payload = {
            "codename": distro.codename,
            "current": current,
            "mirrors": [
                {
                    "key": k,
                    "name": v.get("name", k),
                    "archive": v.get("archive"),
                    "security": v.get("security"),
                    "current": k == current,
                    "builtin": k in BUILTIN_MIRRORS,
                }
                for k, v in mirrors.items()
            ],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    print(bold("Debian Source Manager") + dim(f"  codename={distro.codename}  file={distro.sources_file}"))
    print()
    for key, m in mirrors.items():
        mark = green("* ") if key == current else "  "
        tag = "" if key in BUILTIN_MIRRORS else dim(" [custom]")
        print(f" {mark}{key:<10} {m.get('name', key)}{tag}")
        print(f"    {dim(m.get('archive', ''))}")
    if current and current.startswith("custom:"):
        print()
        print(yellow(f"note: current mirror ({current[7:]}) is not in the list"))


def cmd_current(distro: Distro, mirrors: dict[str, dict], as_json: bool) -> None:
    key = current_mirror_key(distro, mirrors)
    path = distro.sources_file
    raw = path.read_text("utf-8", errors="ignore") if path.exists() else ""
    if as_json:
        print(
            json.dumps(
                {
                    "file": str(path),
                    "mirror": key,
                    "raw": raw,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    print(bold("file: ") + str(path))
    print(bold("mirror: ") + (green(key) if key else red("(unrecognized)")))
    print()
    for line in raw.splitlines():
        if line.strip().startswith("#") or not line.strip():
            print(dim(line))
        else:
            print(line)


def cmd_use(
    distro: Distro, mirrors: dict[str, dict], key: str, dry_run: bool
) -> None:
    _do_use(distro, mirrors, key, dry_run)


def cmd_add(name: str, archive: str, security: str | None) -> None:
    custom = load_custom_mirrors()
    if name in BUILTIN_MIRRORS:
        raise DsmError(f"{name!r} is a built-in mirror; choose another name")
    custom[name] = {
        "name": name,
        "archive": archive.rstrip("/"),
        "security": (security or "").rstrip("/"),
    }
    save_custom_mirrors(custom)
    ok(f"added custom mirror {name!r} -> {CONFIG_FILE}")


def cmd_remove(name: str) -> None:
    custom = load_custom_mirrors()
    if name not in custom:
        raise DsmError(f"no custom mirror named {name!r}")
    del custom[name]
    save_custom_mirrors(custom)
    ok(f"removed {name!r}")


def cmd_ping(distro: Distro, mirrors: dict[str, dict], key: str) -> None:
    if key not in mirrors:
        raise DsmError(f"unknown mirror: {key!r}")
    url = mirror_probe_url(mirrors[key], distro)
    if not url:
        raise DsmError(f"mirror {key!r} has no probe URL")
    print(f"probing {url}")
    t = _probe(url, timeout=8.0)
    if t is None:
        raise DsmError(f"{key} is unreachable ({url})")
    print(green(f"ok  {t*1000:.1f} ms"))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dsm",
        description="Debian Source Manager - a nrm-style mirror switcher for apt.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--root", default="/", help="Debian root (default /)")
    p.add_argument("--codename", default=None, help="Override release codename")
    p.add_argument("--json", action="store_true", help="JSON output where supported")
    p.add_argument("-q", "--quiet", action="store_true")

    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="list mirrors")
    sub.add_parser("current", help="show current mirror and raw sources")

    sp = sub.add_parser("use", help="switch to a mirror")
    sp.add_argument("name")
    sp.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("speedtest", help="benchmark mirrors")
    sp.add_argument("--use-fastest", action="store_true")
    sp.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("restore", help="restore latest backup")
    sp.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("add", help="add a custom mirror")
    sp.add_argument("name")
    sp.add_argument("archive")
    sp.add_argument("security", nargs="?", default=None)

    sp = sub.add_parser("remove", help="remove a custom mirror")
    sp.add_argument("name")

    sp = sub.add_parser("ping", help="probe one mirror")
    sp.add_argument("name")

    return p


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        root = Path(args.root).resolve()
        distro = detect_distro(root, args.codename)
        return _dispatch(args, distro, all_mirrors())
    except DsmError as e:
        err(str(e))
        return 1
    except KeyboardInterrupt:
        err("interrupted")
        return 130


def _dispatch(args, distro: "Distro", mirrors: dict[str, dict]) -> int:
    if args.cmd == "list":
        cmd_list(distro, mirrors, args.json)
    elif args.cmd == "current":
        cmd_current(distro, mirrors, args.json)
    elif args.cmd == "use":
        cmd_use(distro, mirrors, args.name, args.dry_run)
    elif args.cmd == "speedtest":
        speedtest(distro, mirrors, args.use_fastest, args.dry_run)
    elif args.cmd == "restore":
        restore_latest(distro, args.dry_run)
    elif args.cmd == "add":
        cmd_add(args.name, args.archive, args.security)
    elif args.cmd == "remove":
        cmd_remove(args.name)
    elif args.cmd == "ping":
        cmd_ping(distro, mirrors, args.name)
    else:
        build_parser().print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
