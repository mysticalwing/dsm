# dsm — Debian Source Manager

A [`nrm`](https://github.com/Pana/nrm)-style mirror switcher for Debian `apt`,
written in Python 3 with zero dependencies. Also ships as a **pi** extension
(tool + slash command) and a pi skill.

```console
$ dsm list
Debian Source Manager  codename=trixie  file=/etc/apt/sources.list

   tuna       Tsinghua TUNA (清华)
    https://mirrors.tuna.tsinghua.edu.cn/debian
   ustc       USTC (中科大)
    https://mirrors.ustc.edu.cn/debian
 * official   Debian Official
    http://deb.debian.org/debian
```

## Why

Editing `/etc/apt/sources.list` by hand is error-prone: you forget a suite, mix
up `debian` vs `debian-security`, or silently lose your old config. `dsm` gives
you a one-liner switch, a latency benchmark, and a timestamped backup every time.

## Install

```bash
git clone git@github.com:mysticalwing/dsm.git
cd dsm
./install.sh              # symlinks bin/dsm onto your PATH
```

Or manually:

```bash
install -Dm755 bin/dsm ~/.local/bin/dsm
```

Requirements: Python 3.8+, `apt` on the target machine, `sudo` for writes.

## Usage

```bash
dsm list                      # all mirrors, current marked with *
dsm current                   # current mirror + raw sources file
dsm use tuna --dry-run        # preview the change
dsm use tuna                  # switch (prompts for sudo password)
dsm speedtest                 # latency ranking of every mirror
dsm speedtest --use-fastest   # benchmark, then switch to the winner
dsm ping ustc                 # probe a single mirror
dsm restore                   # undo: restore the newest .dsm-bak backup
dsm add mysrv https://mirror.example.cn/debian https://mirror.example.cn/debian-security
dsm remove mysrv
```

Global flags: `--root <path>` (test against a fake root), `--codename <name>`,
`--json` (machine output for `list` / `current`), `-q`.

### Built-in mirrors

| Key | Name |
|---|---|
| `tuna` | Tsinghua TUNA (清华) |
| `ustc` | USTC (中科大) |
| `aliyun` | Aliyun (阿里云) |
| `tencent` | Tencent Cloud (腾讯云) |
| `huawei` | Huawei Cloud (华为云) |
| `bfsu` | BFSU (北外) |
| `nju` | NJU (南京大学) |
| `sjtu` | SJTU (上海交大) |
| `163` | NetEase 163 (网易) |
| `official` | Debian Official (`deb.debian.org`) |
| `cf` | Debian Fastly CDN |

Custom mirrors are stored in `~/.config/dsm/mirrors.json` and merged with the
built-ins.

## What a switch writes

`dsm` regenerates the Debian sources file with `main non-free-firmware` for four
suites, emitting both `deb` and `deb-src`:

```
<codename>
<codename>-updates
<codename>-backports
<codename>-security
```

The archive vs. security host is chosen per mirror. The codename is detected
from `/etc/os-release` (`VERSION_CODENAME`) and can be overridden with
`--codename`.

Before every write, the previous file is copied to
`<file>.dsm-bak.YYYYmmdd-HHMMSS` beside it. `dsm restore` re-applies the newest
one (and backs up the current file first, so restore is itself reversible).

### Safety details

- Runs as you; only the final write escalates (`sudo tee` / `sudo cp`).
- Uses `tee` so a failed write never truncates the existing file.
- Third-party repos (e.g. `google-chrome.sources`) are never touched.
- `--root` lets you exercise every code path against a scratch directory.

## Testing

```bash
./test.sh        # runs tests/test_dsm.py against a temp fake root
```

## pi integration

| Path | What it is |
|---|---|
| `pi/extension/dsm.ts` | Registers a `dsm` tool and an interactive `/dsm` command |
| `pi/skill/SKILL.md` | Skill so the agent prefers `dsm` over hand-editing |

Copy them into pi's agent directory:

```bash
./install.sh --pi
```

## License

MIT
