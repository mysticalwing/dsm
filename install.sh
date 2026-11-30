#!/usr/bin/env bash
# install.sh - install the dsm CLI
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

dest_dir="$HOME/.local/bin"
if [ ! -d "$dest_dir" ] || ! case ":$PATH:" in *":$dest_dir:"*) true;; *) false;; esac; then
  if [ -w /usr/local/bin ]; then
    dest_dir=/usr/local/bin
  fi
fi

mkdir -p "$dest_dir"
chmod +x "$REPO_DIR/bin/dsm"
ln -sf "$REPO_DIR/bin/dsm" "$dest_dir/dsm"
echo "linked $dest_dir/dsm -> $REPO_DIR/bin/dsm"

case ":$PATH:" in
  *":$dest_dir:"*) ;;
  *) echo "note: $dest_dir is not on your PATH" ;;
esac

echo "done. try: dsm list"
