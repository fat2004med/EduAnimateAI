@echo off
rem Runs the FastAPI backend (started minimised by start.bat).
cd /d "%~dp0.."
set "DATA_DIR=%USERPROFILE%\EduAnimateAI"
if exist D:\ set "DATA_DIR=D:\EduAnimateAI"
if exist "backend\data_location.txt" set /p DATA_DIR=<"backend\data_location.txt"
if exist "%~dp0..\tools\ffmpeg\bin\ffmpeg.exe" set "PATH=%~dp0..\tools\ffmpeg\bin;%PATH%"
set "PYTHONUTF8=1"
"%~dp0..\.venv\Scripts\python.exe" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 >> "%DATA_DIR%\Logs\server.log" 2>&1
