#!/bin/bash
# Mac：双击本文件即可启动（首次会自动装依赖）
cd "$(dirname "$0")" || exit 1
chmod +x ./start.sh 2>/dev/null || true
./start.sh
echo ""
echo "服务已结束。关闭本窗口即可。"
read -r -p "按回车键退出…" _
