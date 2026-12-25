@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0steam_tool.py" %*
  goto :done
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0steam_tool.py" %*
  goto :done
)
echo [SteamHostPicker] Python not found. Please install Python 3.10+ first.
pause
exit /b 1
:done
if errorlevel 1 pause
