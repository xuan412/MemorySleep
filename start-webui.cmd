@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "VENV_PY=%CD%\.venv-memorysleep\Scripts\python.exe"

if exist "%VENV_PY%" (
    "%VENV_PY%" -c "import sys" >nul 2>&1
    if not errorlevel 1 goto environment_ready
)
(
    echo Python environment is missing or cannot run on this computer. Running installer...
    call "%CD%\install-dependencies.cmd" --no-pause
    if errorlevel 1 goto failed
)

:environment_ready
if not exist "%CD%\.env" (
    if not exist "%CD%\.env.example" (
        echo Missing .env and .env.example.
        goto failed
    )
    copy /y "%CD%\.env.example" "%CD%\.env" >NUL
    echo Created .env. Use the model setup button on the web page.
)

echo Starting MemorySleep-2 Web UI...
echo First run: fill in the chat and embedding settings in the page.
"%VENV_PY%" "%CD%\server.py"
if errorlevel 1 goto failed
goto finish

:failed
echo.
echo Startup failed. Check the message above.
pause
:finish
popd
endlocal
