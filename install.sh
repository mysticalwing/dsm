#!/usr/bin/env bash
# dsm installer
#
#   curl -fsSL https://cdn.jsdelivr.net/gh/mysticalwing/dsm@main/install.sh | sh
#   ./install.sh                  # from a clone: links the local dsm.py
#   ./install.sh --uninstall
#
# Env: DSM_PREFIX  install dir (default ~/.local/bin or /usr/local/bin)
#      DSM_RAW_URL override the download base URL
#      DSM_BRANCH  branch to fetch (default main)
set -eu

REPO="mysticalwing/dsm"
BRANCH="${DSM_BRANCH:-main}"
# Raw GitHub can serve a stale cached copy of a path (notably right after a repo
# goes public). jsDelivr mirrors the same repo and is not affected. Override with
# DSM_RAW_URL to use raw.githubusercontent.com or a self-hosted copy.
RAW_URL="${DSM_RAW_URL:-https://cdn.jsdelivr.net/gh/$REPO@$BRANCH}"

usage() {
  cat <<'EOF'
dsm installer

  curl -fsSL https://cdn.jsdelivr.net/gh/mysticalwing/dsm@main/install.sh | sh
  ./install.sh                  # from a clone: links the local dsm.py
  ./install.sh --uninstall

Env: DSM_PREFIX    install dir (default ~/.local/bin, else /usr/local/bin)
     DSM_RAW_URL   override the download base URL
     DSM_BRANCH    branch to fetch (default main)
EOF
}

# ---- prerequisites -------------------------------------------------------
need() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "dsm: required command not found: $1" >&2
    exit 1
  }
}

need python3
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)'; then
  echo "dsm: Python 3.8+ required, found $(python3 -V 2>&1)" >&2
  exit 1
fi

# ---- pick a destination ---------------------------------------------------
pick_bin() {
  if [ -n "${DSM_PREFIX:-}" ]; then
    echo "$DSM_PREFIX"
    return
  fi
  case ":$PATH:" in *":$HOME/.local/bin:"*) echo "$HOME/.local/bin"; return ;; esac
  if [ -w /usr/local/bin ]; then echo /usr/local/bin; return; fi
  echo "$HOME/.local/bin"
}

BIN_DIR="$(pick_bin)"

# ---- locate dsm.py -------------------------------------------------------
# When piped through `sh`, BASH_SOURCE is empty/unset, so fall back to download.
script_dir=""
if [ -n "${BASH_SOURCE:-}" ]; then
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)" || script_dir=""
fi
local_py="$script_dir/dsm.py"

if [ -n "$local_py" ] && [ -f "$local_py" ]; then
  SRC_MODE="local"
  PY_SOURCE="$local_py"
else
  SRC_MODE="download"
  need curl
fi

# ---- uninstall -----------------------------------------------------------
do_uninstall() {
  removed=0
  for f in "$BIN_DIR/dsm" "$HOME/.local/bin/dsm" "/usr/local/bin/dsm"; do
    if [ -e "$f" ] || [ -L "$f" ]; then
      rm -f "$f" && echo "removed $f" && removed=1
    fi
  done
  [ "$removed" -eq 0 ] && echo "dsm: nothing to remove"
  echo "note: mirror config left at ${XDG_CONFIG_HOME:-$HOME/.config}/dsm/"
  exit 0
}
case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --uninstall|un|remove) do_uninstall ;;
  "") ;;
  *) echo "dsm: unknown argument: $1" >&2; usage; exit 2 ;;
esac

# ---- install -------------------------------------------------------------
mkdir -p "$BIN_DIR"
target="$BIN_DIR/dsm"

if [ "$SRC_MODE" = "local" ]; then
  chmod +x "$PY_SOURCE"
  if [ "$target" = "$PY_SOURCE" ]; then
    echo "dsm: already installed at $target"
  else
    ln -sf "$PY_SOURCE" "$target"
    echo "linked $target -> $PY_SOURCE"
  fi
else
  tmp="$(mktemp)"
  trap 'rm -f "$tmp"' EXIT INT TERM
  url="$RAW_URL/dsm.py"
  # GitHub accepts a token on raw URLs, which is what makes private repos work.
  auth=""
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    auth="Authorization: token $GITHUB_TOKEN"
  elif [ -n "${GH_TOKEN:-}" ]; then
    auth="Authorization: token $GH_TOKEN"
  fi
  echo "downloading $url"
  if ! curl -fsSL ${auth:+-H "$auth"} "$url" -o "$tmp"; then
    cat >&2 <<EOF
dsm: download failed.

If the repository is private, the public one-liner cannot work. Options:
  1. Install with an authenticated request (repo must be readable by the token):
       GITHUB_TOKEN=ghp_xxx \
         DSM_RAW_URL="https://raw.githubusercontent.com/$REPO/refs/heads/$BRANCH" \
         sh -c "$(curl -fsSL -H "Authorization: token \$GITHUB_TOKEN" \
                   "https://raw.githubusercontent.com/$REPO/refs/heads/$BRANCH/install.sh")"
     (an unauthenticated curl to a private repo 404s, so the one-liner must be
      fetched with the token too)

  2. Or clone and install locally:
       git clone git@github.com:$REPO.git && cd dsm && ./install.sh

  3. Or simply copy the single file (it has no dependencies):
       curl -fsSL -H "Authorization: token \$GITHUB_TOKEN" "$url" \
         -o /usr/local/bin/dsm && chmod +x /usr/local/bin/dsm
EOF
    exit 1
  fi
  # sanity check before replacing anything
  if ! head -n 1 "$tmp" | grep -q python; then
    echo "dsm: downloaded file does not look like a Python script" >&2
    exit 1
  fi
  install -m755 "$tmp" "$target"
  echo "installed $target"
fi

# ---- report --------------------------------------------------------------
echo
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo "note: $BIN_DIR is not on your PATH. Add it with:"
     echo "      export PATH=\"$BIN_DIR:\$PATH\"" ;; 
esac
echo "try: dsm list"
