@echo off
cd /d "%~dp0"
title PURE S^&R - Engine test
if not exist ".venv\installed.txt" call INSTALL.bat quiet
echo  Testing engines A to D on your MT5 history. This only reads data and sends no orders.
".venv\Scripts\python.exe" -m pure_sr.engine_test
pause
