#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "此启动器用于 macOS；其他系统请使用 Python 3.10+ 安装 requirements.txt 后运行 main.py。"
  exit 1
fi
python3 -c 'import sys; assert sys.version_info >= (3, 10), "需要 Python 3.10 或更高版本"'
if [[ ! -d .venv_mac ]]; then
  python3 -m venv .venv_mac
fi
./.venv_mac/bin/python -m pip install --disable-pip-version-check -r requirements.txt
exec ./.venv_mac/bin/python main.py
