#!/bin/bash
cd "$(dirname "$0")" || exit 1
URL='http://127.0.0.1:8765'

fail() {
  echo ""
  echo "启动失败：$1"
  read -r -p '按回车键关闭窗口...' _
  exit 1
}

# 已经启动时直接打开；其他程序占用端口时不误打开。
if /usr/bin/curl --silent --max-time 2 "$URL/" | /usr/bin/grep -q '<title>素材版权雷达'; then
  /usr/bin/open "$URL"
  exit 0
fi
if /usr/sbin/lsof -nP -iTCP:8765 -sTCP:LISTEN -t >/dev/null 2>&1; then
  fail '8765 端口已被其他程序占用，请关闭占用该端口的程序后重试。'
fi

if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import sys; assert sys.version_info >= (3, 9)' >/dev/null 2>&1; then
  command -v python3 >/dev/null 2>&1 || fail '未找到 Python 3，请先安装 Python 3.9 或更高版本。'
  python3 -c 'import sys; assert sys.version_info >= (3, 9)' >/dev/null 2>&1 || fail '需要 Python 3.9 或更高版本。'
  echo '正在准备 Python 环境...'
  python3 -m venv .venv || fail '无法创建 Python 环境。'
fi
if ! .venv/bin/python -c 'from PIL import Image; import PIL; assert (11, 3) <= tuple(map(int, PIL.__version__.split(".")[:2])) < (12, 0)' >/dev/null 2>&1; then
  echo '首次启动，正在安装所需依赖，请保持联网...'
  .venv/bin/python -m pip install -r requirements.txt || fail '依赖安装失败，请检查网络和 Python 环境后重试。'
fi

echo '正在启动素材版权雷达...'
.venv/bin/python -u server.py &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null' EXIT
for ((i=0; i<30; i++)); do
  if /usr/bin/curl --silent --max-time 1 "$URL/" | /usr/bin/grep -q '<title>素材版权雷达'; then
    echo '启动成功。请保持此窗口打开；关闭窗口或按 Control-C 可停止服务。'
    /usr/bin/open "$URL" || echo "请在浏览器打开 $URL"
    wait "$server_pid"
    exit $?
  fi
  kill -0 "$server_pid" 2>/dev/null || fail '服务未能启动，请查看上方错误信息。'
  sleep 1
done
fail '服务启动超时，请查看上方错误信息。'
