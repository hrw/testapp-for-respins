#!/usr/bin/env bash
# Run the Fedora QA tracker dev server.
# The venv lives OUTSIDE the project (the project dir is on NFS): ~/.venvs/respins
set -euo pipefail
cd "$(dirname "$0")"

VENV="$HOME/.venvs/respins"

if [ ! -x "$VENV/bin/python" ]; then
  mkdir -p "$HOME/.venvs"
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -r requirements.txt
fi

exec "$VENV/bin/python" app.py
