@echo off
setlocal EnableExtensions EnableDelayedExpansion
title EduAnimate AI
cd /d "%~dp0"
set "VPY=%~dp0.venv\Scripts\python.exe"
set "PORT=8000"
set "URL=http://127.0.0.1:%PORT%"

if not exist "%VPY%" (
  echo [ERROR] The Python environment was not found. Run setup.bat first.
  pause
  exit /b 1
)
set "DATA_DIR=%USERPROFILE%\EduAnimateAI"
if exist D:\ set "DATA_DIR=D:\EduAnimateAI"
if exist "backend\data_location.txt" set /p DATA_DIR=<"backend\data_location.txt"
if not exist "!DATA_DIR!\Logs" mkdir "!DATA_DIR!\Logs" 2>nul
set "LOG=!DATA_DIR!\Logs\server.log"

rem Already running?
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing '%URL%/api/health' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 (
  echo EduAnimate AI is already running - opening the browser.
  start "" "%URL%/"
  exit /b 0
)

rem Build the UI if needed
if not exist "frontend\dist\index.html" (
  where npm >nul 2>&1
  if errorlevel 1 (
    echo [WARN] The user interface has not been built and Node.js is not installed.
    echo        Install Node.js LTS and run setup.bat. The API will still start.
  ) else (
    echo Building the user interface ...
    pushd frontend
    call npm run build
    popd
  )
)

where ffmpeg >nul 2>&1
if errorlevel 1 if not exist "%~dp0tools\ffmpeg\bin\ffmpeg.exe" echo [WARN] FFmpeg not found: video rendering will be unavailable until it is installed.

echo 1/4 Starting the FastAPI backend on %URL% ...
start "EduAnimate Backend" /min "%~dp0scripts\run_backend.bat"

echo 2/4 Waiting for the backend ...
set /a TRIES=0
:wait
set /a TRIES+=1
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing '%URL%/api/health' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto ready
if !TRIES! GEQ 60 goto failed
timeout /t 1 /nobreak >nul
goto wait

:ready
echo 3/4 Backend is running.
if /i "%~1"=="dev" (
  echo      Starting the React development server on http://localhost:5173 ...
  start "EduAnimate Frontend (dev)" /min cmd /c "cd /d "%~dp0frontend" && npm run dev"
  timeout /t 4 /nobreak >nul
  set "URL=http://localhost:5173"
)
echo 4/4 Opening !URL! in your browser ...
start "" "!URL!/"
echo.
echo EduAnimate AI is running. Keep the minimised "EduAnimate Backend" window open.
echo Use stop.bat to close it. Logs: !LOG!
timeout /t 5 >nul
exit /b 0

:failed
echo [ERROR] The backend did not start within 60 seconds.
echo         Last lines of !LOG!:
powershell -NoProfile -Command "if (Test-Path '!LOG!') { Get-Content -Tail 25 '!LOG!' }"
echo.
echo Common causes: port %PORT% in use (run stop.bat), missing packages (run setup.bat),
echo or the data folder in backend\data_location.txt is not writable.
pause
exit /b 1
