#!/usr/bin/env bash
# Run the dsm test suite.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
exec python3 -m unittest discover -s tests -t . -v "$@"
