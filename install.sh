#!/usr/bin/env bash
# 独角数卡可视化部署：一行命令启动浏览器向导
# 用法（在全新 Ubuntu 22.04/24.04 服务器上，root 或免密 sudo）:
#   curl -fsSL https://YOUR-HOST/install.sh | bash
# 可选环境变量:
#   WIZARD_BASE_URL  wizard.py 的下载目录（默认与 install.sh 同源时由部署者改）
#   WIZARD_PORT      向导端口（默认 18080）
set -euo pipefail

BASE_URL="${WIZARD_BASE_URL:-https://raw.githubusercontent.com/Siang2012/dujiao-next-wizard/main}"
PORT="${WIZARD_PORT:-18080}"
DIR="$(mktemp -d)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "安装 python3..."
  if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi
  $SUDO apt-get update -qq
  $SUDO apt-get install -y -qq python3 curl ca-certificates >/dev/null
fi

echo "下载部署向导..."
curl -fsSL -o "$DIR/wizard.py" "$BASE_URL/wizard.py"
exec python3 "$DIR/wizard.py" --port "$PORT"
