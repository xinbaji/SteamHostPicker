@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0steam_tool.py" --open
  exit /b 0
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0steam_tool.py" --open
  exit /b 0
)
start "" "http://127.0.0.1:8765/"
