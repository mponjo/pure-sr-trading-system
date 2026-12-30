@echo off
setlocal
cd /d "%~dp0"
title PURE S^&R
if not exist ".venv\installed.txt" (
  call INSTALL.bat quiet || exit /b 1
)
".venv\Scripts\python.exe" -c "import MetaTrader5, numpy, fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
  echo  Some packages are missing. Repairing...
  call INSTALL.bat quiet || exit /b 1
)
".venv\Scripts\python.exe" -m pure_sr.dashboard
if errorlevel 1 (
  echo.
  echo  PURE S^&R stopped with an error. Details are in data\pure_sr.log
)
pause
