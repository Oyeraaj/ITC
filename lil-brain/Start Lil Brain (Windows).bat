@echo off
setlocal
cd /d "%~dp0"
title Lil Brain
chcp 65001 >nul 2>&1

set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY (python --version >nul 2>&1 && set "PY=python")
if not defined PY goto nopython

%PY% make_shortcut.py --auto
%PY% server.py %*
echo.
echo Lil Brain has stopped. You can close this window.
pause
exit /b 0

:nopython
echo.
echo  Lil Brain needs Python 3 (free) to run, and it isn't installed yet.
echo.
echo  1. The Python download page will open now.
echo  2. Download and run the installer. IMPORTANT: tick "Add python.exe to PATH".
echo  3. Then double-click "Start Lil Brain (Windows)" again.
echo.
start "" "https://www.python.org/downloads/"
pause
exit /b 1
