@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "VENV_PY=%CD%\.venv-memorysleep\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo Python environment not found. Running installer...
    call "%CD%\install-dependencies.cmd" --no-pause
    if errorlevel 1 goto failed
)

if not exist "%CD%\.env" (
    if not exist "%CD%\.env.example" (
        echo Missing .env and .env.example.
        goto failed
    )
    copy /y "%CD%\.env.example" "%CD%\.env" >NUL
    echo Created .env. The web page will open the model settings on first run.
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
