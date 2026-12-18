@echo off
chcp 65001 >nul
cd /d "%~dp0"
title loltext - 英雄联盟对局记录
echo.
echo   ╔══════════════════════════╗
echo   ║     loltext - 对局记录   ║
echo   ╚══════════════════════════╝
echo.
python lcu_tracker.py %*
echo.
echo   按任意键关闭...
pause >nul