@echo off
chcp 65001 >nul
cd /d "%~dp0"
title PTTR Live Console
python server.py
pause
