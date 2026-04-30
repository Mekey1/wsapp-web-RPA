@echo off
chcp 65001 >nul

echo 正在清理所有 Node.js 进程...
taskkill /f /im node.exe 2>nul
if %errorlevel% == 0 (
    echo 已终止所有 Node.js 进程
) else (
    echo 未发现运行中的 Node.js 进程
)
timeout /t 1 >nul

echo 启动接收客户端 (端口5000，启用Node.js)...
set FLASK_PORT=5000
set WHATSAPP_PROFILE_DIR=C:\soft\RPA\.venv\whatsapp_chrome_profile_receiver
set DEBUG_PORT=9222
set ENABLE_NODE_BOT=true
set PYTHON_WEBHOOK_URL=http://localhost:5000/webhook
start "Receiver" .\Scripts\python.exe app.py
timeout /t 3

echo 启动发送客户端 (端口5002，禁用Node.js)...
set FLASK_PORT=5002
set WHATSAPP_PROFILE_DIR=C:\soft\RPA\.venv\whatsapp_chrome_profile
set DEBUG_PORT=9223
set ENABLE_NODE_BOT=false
set PYTHON_WEBHOOK_URL=http://localhost:5002/webhook
start "Sender" .\Scripts\python.exe app.py

echo 两个客户端已启动