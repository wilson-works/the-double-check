@echo off
rem Double-click this file to open Double Check. The first start sets it up.
setlocal
title Double Check
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist ".venv\ready.txt" goto open

set "FIND="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && set "FIND=py -3"
if not defined FIND python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && set "FIND=python"
if not defined FIND (
  echo Double Check needs Python 3.12 or later, and it is not on this computer yet.
  echo Get it from https://www.python.org/downloads/ then double-click this file again.
  pause
  exit /b 1
)
echo Setting up Double Check. This happens once and can take a few minutes.
%FIND% -m venv .venv || goto failed
"%PY%" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto failed
echo ready> ".venv\ready.txt"

:open
"%PY%" -m doublecheck %*
if errorlevel 1 pause
exit /b %ERRORLEVEL%

:failed
echo The setup did not finish. Check that this computer is online, then double-click this file again.
pause
exit /b 1
