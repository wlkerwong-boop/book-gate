@echo off
rem bookgate installer entry (Windows).
rem All the real work is in bootstrap.py - this file only finds Python and runs it.
rem Keep this file ASCII-only: cmd reads .bat bytes in the OEM codepage.
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "BOOT="
if exist "%~dp0bootstrap.py" set "BOOT=%~dp0bootstrap.py"
if not defined BOOT if exist "%~dp0installer\bootstrap.py" set "BOOT=%~dp0installer\bootstrap.py"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)

if not defined PY (
  echo.
  echo   This PC has no Python yet.
  echo   1. The download page is opening now: https://www.python.org/downloads/
  echo   2. Run the installer and TICK "Add Python to PATH" on the first screen.
  echo   3. Then double-click this file again.
  echo.
  start "" "https://www.python.org/downloads/"
  pause
  exit /b 1
)

if not defined BOOT (
  echo.
  echo   bootstrap.py not found next to this file.
  echo   Unzip the whole package first, then double-click the installer inside it.
  pause
  exit /b 1
)

%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)"
if errorlevel 1 (
  echo.
  echo   Python is too old, need 3.9 or newer.
  echo   Get it here: https://www.python.org/downloads/
  pause
  exit /b 1
)

%PY% "%BOOT%"
if errorlevel 1 pause
