@echo off
cd /d "%~dp0"
if not exist ".venv\installed.txt" call INSTALL.bat quiet
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q pytest==9.2.0 httpx==0.29.0
".venv\Scripts\python.exe" -m pytest -q
pause
