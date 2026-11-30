#!/usr/bin/env bash
# install.sh - install dsm
#
#   ./install.sh          symlink bin/dsm into ~/.local/bin (or /usr/local/bin)
#   ./install.sh --pi     also install the pi extension and skill
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WITH_PI=0
for arg in "$@"; do
  case "$arg" in
    --pi) WITH_PI=1 ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

install_cli() {
  local dest_dir="$HOME/.local/bin"
  if [ ! -d "$dest_dir" ] || ! case ":$PATH:" in *":$dest_dir:"*) true;; *) false;; esac; then
    if [ -w /usr/local/bin ]; then
      dest_dir=/usr/local/bin
    fi
  fi
  mkdir -p "$dest_dir"
  ln -sf "$REPO_DIR/bin/dsm" "$dest_dir/dsm"
  chmod +x "$REPO_DIR/bin/dsm"
  echo "linked $dest_dir/dsm -> $REPO_DIR/bin/dsm"
  case ":$PATH:" in
    *":$dest_dir:"*) ;;
    *) echo "note: $dest_dir is not on your PATH" ;;
  esac
}

install_pi() {
  local agent_dir="${PI_AGENT_DIR:-$HOME/.pi/agent}"
  mkdir -p "$agent_dir/extensions" "$agent_dir/skills/debian-sources" "$agent_dir/bin"

  ln -sf "$REPO_DIR/bin/dsm" "$agent_dir/bin/dsm"
  echo "linked $agent_dir/bin/dsm"

  ln -sf "$REPO_DIR/pi/extension/dsm.ts" "$agent_dir/extensions/dsm.ts"
  echo "linked $agent_dir/extensions/dsm.ts"

  ln -sf "$REPO_DIR/pi/skill/SKILL.md" "$agent_dir/skills/debian-sources/SKILL.md"
  echo "linked $agent_dir/skills/debian-sources/SKILL.md"

  echo "restart pi (or /reload) to pick up the dsm tool, /dsm command and skill"
}

install_cli
[ "$WITH_PI" -eq 1 ] && install_pi
echo "done. try: dsm list"
