@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1

set "env_dir=%CD%\.venv-memorysleep"
set "env_python=%env_dir%\Scripts\python.exe"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "result=1"

if exist "%env_python%" (
    "%env_python%" -c "import sys" >nul 2>&1
    if not errorlevel 1 goto install
)

echo [1/3] Creating the MemorySleep Python environment...
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv "%env_dir%" || goto failed
    goto install
)

python -c "import sys" >nul 2>&1
if errorlevel 1 (
    echo Python 3 was not found. Install Python 3, then run this installer again.
    goto finish
)
python -m venv "%env_dir%" || goto failed

:install
echo [2/3] Installing project dependencies...
"%env_python%" -m pip install langchain-openai langchain-core python-dotenv pydantic chromadb filelock openai "httpx[socks]" || goto failed

echo [3/3] Checking installed dependencies...
"%env_python%" -m pip check || goto failed
"%env_python%" -c "import langchain_openai, langchain_core, dotenv, pydantic, chromadb, filelock, openai" || goto failed

echo.
echo Installation complete. Select this interpreter in VS Code:
echo "%env_python%"
echo.
echo To start chatting from a terminal in this folder:
echo .\.venv-memorysleep\Scripts\python.exe chat.py
set "result=0"
goto finish

:failed
echo.
echo Installation failed. See the error above and run this installer again.

:finish
popd
if /i not "%~1"=="--no-pause" pause
exit /b %result%
