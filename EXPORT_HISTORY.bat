@echo off
cd /d "%~dp0"
title PURE S^&R - Export history
echo  Saving candle history from MT5 for research. This only reads data and sends no orders.
".venv\Scripts\python.exe" -m pure_sr.export_history
pause
