@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
"%~dp0engine\Scripts\python.exe" -I -X utf8 "%~dp0scripts\diagnose.py"
set "rc=%errorlevel%"
pause
exit /b %rc%
