@echo off
setlocal
title EduAnimate AI - System check
cd /d "%~dp0"
if exist "%~dp0tools\ffmpeg\bin\ffmpeg.exe" set "PATH=%~dp0tools\ffmpeg\bin;%PATH%"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" backend\check_system.py
) else (
  echo The Python environment is not installed yet - basic checks only. Run setup.bat for the full check.
  where python >nul 2>&1 && (python --version) || echo [MISS] Python
  where node >nul 2>&1 && (node --version) || echo [MISS] Node.js
  where ffmpeg >nul 2>&1 && (echo [ OK ] FFmpeg) || echo [MISS] FFmpeg
  powershell -NoProfile -Command "Get-CimInstance Win32_Processor | Select-Object -ExpandProperty Name; '{0:N1} GB RAM' -f ((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB); Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name; Get-PSDrive -PSProvider FileSystem | Select-Object Name,@{n='FreeGB';e={[math]::Round($_.Free/1GB,1)}}"
)
pause
endlocal
