@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 晨读闹钟 · 词库服务启动中...
python server\app.py --host 0.0.0.0 --port 8080
pause
