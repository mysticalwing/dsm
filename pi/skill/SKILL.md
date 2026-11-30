---
name: debian-sources
description: Switch, benchmark, or inspect Debian apt mirrors with the dsm CLI (Tsinghua TUNA, USTC, Aliyun, Tencent, and more). Use when apt is slow, when changing /etc/apt/sources.list, adding a mirror, or restoring a previous sources config.
compatibility: Linux with apt (Debian/Ubuntu); needs root/sudo to write sources files.
---

# Debian source management (`dsm`)

`dsm` is a `nrm`-style mirror switcher for Debian apt. The CLI is installed at
`~/.pi/agent/bin/dsm` (Python 3). It is on `PATH`, and a matching `dsm` tool is
registered in pi, so prefer the tool over hand-editing files.

## Rules

- Never hand-edit `/etc/apt/sources.list` when `dsm` can do it. `dsm` keeps a
  timestamped backup (`.dsm-bak.<stamp>`) on every write; manual edits do not.
- Always preview a switch with `--dry-run` (or `dryRun: true`) before writing.
- Writing needs root. `dsm` shells out to `sudo` (via `tee`/`cp`), which prompts
  for a password on the terminal. It cannot complete non-interactively; if sudo
  is unavailable, tell the user the exact command to run instead of retrying.
- After a real switch, remind the user to run `sudo apt update`.
- Do not touch `google-chrome.sources`-style third-party repos. `dsm` manages
  only the Debian archive/security file.

## Commands

```bash
dsm list                     # all mirrors, current marked with *
dsm current                  # current mirror + raw sources file
dsm use tuna --dry-run       # preview
dsm use tuna                 # switch (sudo prompt)
dsm speedtest                # latency ranking of every mirror
dsm speedtest --use-fastest  # benchmark, then switch to the fastest
dsm ping ustc                # probe a single mirror
dsm add mysrv https://mirror.example.cn/debian https://mirror.example.cn/debian-security
dsm remove mysrv
dsm restore                  # restore most recent .dsm-bak backup
```

Global flags: `--root <path>` (test against a fake Debian root),
`--codename <name>` (override detected codename), `--json` (machine output for
`list`/`current`), `-q`.

## Built-in mirror keys

`tuna` (Tsinghua), `ustc`, `aliyun`, `tencent`, `huawei`, `bfsu`, `nju`, `sjtu`,
`163` (NetEase), `official` (deb.debian.org), `cf` (Fastly CDN).

Custom mirrors are stored in `~/.config/dsm/mirrors.json` and appear alongside
the built-ins.

## What a switch writes

For Debian, `dsm` regenerates the file with `main non-free-firmware` for
`<codename>`, `<codename>-updates`, `<codename>-backports`, and
`<codename>-security` (archive vs. security host chosen per mirror). Both `deb`
and `deb-src` lines are emitted. The codename is auto-detected from
`/etc/os-release` (`VERSION_CODENAME`) and can be overridden with `--codename`.

## Testing without root

Point at a scratch root so nothing system-wide changes:

```bash
mkdir -p /tmp/fr/etc/apt
printf 'ID=debian\nVERSION_CODENAME=bookworm\n' > /tmp/fr/etc/os-release
printf 'deb http://deb.debian.org/debian bookworm main\n' > /tmp/fr/etc/apt/sources.list
dsm --root /tmp/fr list
dsm --root /tmp/fr use tuna
dsm --root /tmp/fr restore
```
