@echo off
setlocal EnableExtensions
set "TARGET=%~dp0start-webui.cmd"
set "WORKDIR=%~dp0"
if not exist "%TARGET%" (
    echo Missing start-webui.cmd.
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $desktop=[Environment]::GetFolderPath('Desktop'); $lnk=$ws.CreateShortcut((Join-Path $desktop 'MemorySleep-2 WebUI.lnk')); $lnk.TargetPath=$env:TARGET; $lnk.WorkingDirectory=$env:WORKDIR; $lnk.Description='MemorySleep-2 Web UI'; $lnk.Save()"
if errorlevel 1 (
    echo Failed to create desktop shortcut.
    pause
    exit /b 1
)
echo Desktop shortcut created: MemorySleep-2 WebUI
pause
endlocal
