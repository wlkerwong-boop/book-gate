@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ==============================================
echo   bookgate 安装（Windows）
echo ==============================================
echo.

rem 1. 找 python
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [X] 这台电脑还没有 Python。
  echo     打开 https://www.python.org/downloads/ 下载安装，
  echo     安装时务必勾选 "Add Python to PATH"，装完再双击本文件。
  echo.
  pause
  exit /b 1
)

%PY% -c "import sys; sys.exit(0 if sys.version_info>=(3,9) else 1)"
if errorlevel 1 (
  echo [X] Python 版本太旧，需要 3.9 以上。
  echo     去 https://www.python.org/downloads/ 装新版。
  echo.
  pause
  exit /b 1
)
for /f "delims=" %%v in ('%PY% -V 2^>^&1') do echo [OK] %%v

rem 2. 建独立环境
set "BG_HOME=%USERPROFILE%\Bookgate"
if not exist "%BG_HOME%" mkdir "%BG_HOME%"
set "VENV=%BG_HOME%\.venv"
if not exist "%VENV%\Scripts\python.exe" (
  echo - 正在准备运行环境（第一次要下载几十兆，慢点正常）...
  %PY% -m venv "%VENV%"
  if errorlevel 1 (
    echo [X] 建环境失败，请把上面的信息截图发给帮你装的人。
    pause
    exit /b 1
  )
)

rem 3. 装包
echo - 正在安装/更新 bookgate...
"%VENV%\Scripts\python.exe" -m pip install --quiet --upgrade pip setuptools wheel
if exist "%~dp0pyproject.toml" (
  "%VENV%\Scripts\python.exe" -m pip install --quiet --upgrade "%~dp0[pdf]"
) else (
  "%VENV%\Scripts\python.exe" -m pip install --quiet --upgrade "bookgate[pdf] @ https://github.com/wlkerwong-boop/book-gate/archive/refs/heads/main.zip"
)
if errorlevel 1 (
  echo [X] 安装失败，多半是网络问题（连不上 PyPI）。换网络再试。
  pause
  exit /b 1
)
"%VENV%\Scripts\python.exe" -m bookgate --help >nul 2>nul
if errorlevel 1 (
  echo [X] 装上了但跑不起来，请截图发给帮你装的人。
  pause
  exit /b 1
)
echo [OK] bookgate 已就绪

rem 4. 生成双击入口
> "%BG_HOME%\开始翻译.bat" (
  echo @echo off
  echo chcp 65001 ^>nul
  echo set "BOOKGATE_HOME=%BG_HOME%"
  echo "%VENV%\Scripts\python.exe" -m bookgate wizard %%*
  echo echo.
  echo pause
)

echo.
echo ==============================================
echo   装好了
echo ==============================================
echo.
echo   以后要翻译：双击 "%BG_HOME%\开始翻译.bat"
echo   做出来的书在：%BG_HOME%\输出
echo.
if exist "%BG_HOME%" start "" "%BG_HOME%"
pause
