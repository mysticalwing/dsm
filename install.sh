#!/usr/bin/env bash
# Install dsm: symlink dsm.py into a bin dir on your PATH.
set -euo pipefail

dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bin="$HOME/.local/bin"
case ":$PATH:" in *":$bin:"*) ;; *) [ -w /usr/local/bin ] && bin=/usr/local/bin ;; esac

chmod +x "$dir/dsm.py"
mkdir -p "$bin"
ln -sf "$dir/dsm.py" "$bin/dsm"
echo "linked $bin/dsm -> $dir/dsm.py"
