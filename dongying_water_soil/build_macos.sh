#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "请在 macOS 12 或更高版本上执行此打包脚本。"
  exit 1
fi
PYTHON="${PYTHON:-python3}"
"$PYTHON" -c 'import sys; assert sys.version_info >= (3, 10), "需要 Python 3.10 或更高版本"'
if [[ ! -d .venv_mac ]]; then
  "$PYTHON" -m venv .venv_mac
fi
./.venv_mac/bin/python -m pip install --disable-pip-version-check -r requirements.txt pyinstaller
QT_QPA_PLATFORM=offscreen ./.venv_mac/bin/python -m pytest -q
mkdir -p resources
if [[ ! -f resources/app.icns ]]; then
  if [[ ! -f resources/app.png ]]; then
    echo "缺少 resources/app.png 图标素材。"
    exit 1
  fi
  rm -rf resources/app.iconset
  mkdir -p resources/app.iconset
  for size in 16 32 128 256 512; do
    sips -z "$size" "$size" resources/app.png --out "resources/app.iconset/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    sips -z "$double" "$double" resources/app.png --out "resources/app.iconset/icon_${size}x${size}@2x.png" >/dev/null
  done
  iconutil -c icns resources/app.iconset -o resources/app.icns
fi
./.venv_mac/bin/pyinstaller \
  --noconfirm --clean --windowed --noconsole \
  --osx-bundle-identifier "com.dongying.watersoil" \
  --name "东营油田水保平台" \
  --icon resources/app.icns \
  --add-data "resources:resources" \
  main.py
echo "已生成 dist/东营油田水保平台.app"
echo "本机测试可执行：xattr -cr dist/东营油田水保平台.app"
echo "对外分发前必须使用 Apple 开发者证书签名并完成公证。"
