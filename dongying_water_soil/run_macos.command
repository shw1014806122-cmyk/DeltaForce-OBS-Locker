#!/bin/bash
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if [[ ! -d .venv_mac ]]; then
  python3 -m venv .venv_mac
fi
./.venv_mac/bin/python -m pip install -r requirements.txt
exec ./.venv_mac/bin/python main.py
