@echo off
cd /d "%~dp0"
rem Use the Python environment created by windows\install.bat when it exists.
if exist "..\backend\.venv\Scripts\python.exe" (
  "..\backend\.venv\Scripts\python.exe" aegis_mt5_bridge.py
) else (
  python aegis_mt5_bridge.py
)
pause
