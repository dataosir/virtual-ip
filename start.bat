@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set PORT=8091
set HOST=127.0.0.1
set URL=http://127.0.0.1:8091/

echo.
echo ========================================
echo   virtual-ip 一键启动
echo ========================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo 未找到 Python。请先安装 Python 3.10+：
  echo   https://www.python.org/downloads/
  echo 安装时勾选 "Add python.exe to PATH"。
  pause
  exit /b 1
)

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo 需要 Python 3.10+。
  python -V
  pause
  exit /b 1
)

if not exist .env copy /Y .env.example .env >nul

if not exist .venv (
  echo 正在创建虚拟环境...
  python -m venv .venv
)

call .venv\Scripts\activate.bat
echo 正在检查依赖...
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo 依赖安装失败。
  pause
  exit /b 1
)

if not exist data\exports mkdir data\exports
if not exist data\uploads mkdir data\uploads

echo.
echo 启动后请打开: %URL%
echo 停止服务: 关闭本窗口或 Ctrl+C
echo.
start "" "%URL%"
python -m uvicorn app.main:app --host %HOST% --port %PORT%
pause
