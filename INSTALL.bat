@echo off
setlocal
cd /d "%~dp0"
title PURE S^&R - Install
echo.
echo  Installing PURE S^&R. This is needed once and can take a few minutes.
echo.
set "PY="
for %%V in (3.14 3.13 3.12) do py -%%V -c "import sys; sys.exit(0 if sys.maxsize>2**32 else 1)" >nul 2>&1 && set "PY=py -%%V"
if not defined PY (
  python -c "import sys; sys.exit(0 if (3,11)<=sys.version_info[:2]<=(3,14) and sys.maxsize>2**32 else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo  No suitable 64-bit Python was found. Versions 3.11 to 3.14 work.
  echo  Install one from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  goto :fail
)
if not exist ".venv\Scripts\python.exe" (
  echo  Creating a private Python environment...
  %PY% -m venv .venv || goto :fail
)
echo  Installing packages...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto :fail
".venv\Scripts\python.exe" -c "import MetaTrader5, numpy, fastapi, uvicorn" || goto :fail
echo ok> ".venv\installed.txt"
echo.
echo  Installed. Double-click START.bat to begin.
if "%~1"=="" pause
exit /b 0
:fail
echo.
echo  Installation did not finish. Read the message above, then see Troubleshooting in README.md.
pause
exit /b 1
