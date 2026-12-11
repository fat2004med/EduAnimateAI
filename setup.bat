@echo off
setlocal EnableExtensions EnableDelayedExpansion
title EduAnimate AI - Setup
cd /d "%~dp0"
echo ==================================================================
echo   EduAnimate AI - Setup (lightweight local installation)
echo   No GPU, Docker, WSL, Ollama or large AI models are installed.
echo ==================================================================
echo.
set "MISSING="

rem ---------------------------------------------------------------- 1. Python
set "PY="
where py >nul 2>&1 && py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY (
  where python >nul 2>&1 && python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo [ERROR] Python 3.10 or newer was not found.
  echo         Install Python 3.11 or 3.12 ^(64-bit^) from https://www.python.org/downloads/windows/
  echo         and tick "Add python.exe to PATH" in the installer. Then run setup.bat again.
  pause
  exit /b 1
)
for /f "delims=" %%v in ('%PY% -c "import sys;print(sys.version.split()[0])"') do set "PYVER=%%v"
echo [ OK ] 1. Python !PYVER!

rem ---------------------------------------------------------------- 2. Node.js
set "NODE_OK=0"
where node >nul 2>&1 && set "NODE_OK=1"
if "!NODE_OK!"=="1" (
  for /f "delims=" %%v in ('node --version') do echo [ OK ] 2. Node.js %%v
) else (
  if exist "frontend\dist\index.html" (
    echo [INFO] 2. Node.js not found - the included pre-built interface will be used.
    echo        Install Node.js LTS from https://nodejs.org/ only if you want to change or rebuild the UI.
  ) else (
    echo [MISS] 2. Node.js not found - needed once to build the user interface.
    echo        Install the LTS version from https://nodejs.org/ and run setup.bat again.
    set "MISSING=!MISSING! Node.js"
  )
)

rem ---------------------------------------------------------------- 3. FFmpeg
set "FF_OK=0"
where ffmpeg >nul 2>&1 && set "FF_OK=1"
if exist "%~dp0tools\ffmpeg\bin\ffmpeg.exe" set "FF_OK=1"
if "!FF_OK!"=="1" (
  echo [ OK ] 3. FFmpeg found
) else (
  echo [MISS] 3. FFmpeg not found - needed to create MP4 videos.
  echo        Option A: winget install Gyan.FFmpeg   ^(then open a new terminal^)
  echo        Option B: download a "release essentials" build from https://www.gyan.dev/ffmpeg/builds/
  echo                  and copy its bin folder to: %~dp0tools\ffmpeg\bin\
  set "MISSING=!MISSING! FFmpeg"
)

rem ---------------------------------------------------------------- 4. virtual environment
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo      4. Creating Python virtual environment in .venv ...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [ERROR] Could not create the virtual environment.
    pause
    exit /b 1
  )
)
set "VPY=%~dp0.venv\Scripts\python.exe"
echo [ OK ] 4. Virtual environment: .venv

rem ---------------------------------------------------------------- 5. local dependencies
echo      5. Installing lightweight dependencies (requirements-local.txt) ...
"%VPY%" -m pip install --upgrade pip --quiet --no-cache-dir
"%VPY%" -m pip install -r requirements-local.txt --quiet --no-cache-dir
if errorlevel 1 (
  echo [ERROR] Installing requirements-local.txt failed. Check your internet connection and try again.
  pause
  exit /b 1
)
echo [ OK ] 5. Local dependencies installed
echo      Installing local voice engines: Piper TTS and Kokoro (about 60 MB of packages) ...
"%VPY%" -m pip install "piper-tts>=1.2" "kokoro-onnx>=0.4" --quiet --no-cache-dir
if errorlevel 1 (
  echo [WARN] The voice engines could not be installed. Windows built-in voices can still narrate.
  echo        Python 3.11 or 3.12 is recommended for Piper on Windows.
  set "MISSING=!MISSING! Piper-TTS"
) else (
  echo [ OK ]    Piper + Kokoro installed ^(voices are downloaded later in Voice Studio^)
)

rem ---------------------------------------------------------------- 6. data folder on D:
set "DEFAULT_DATA=%USERPROFILE%\EduAnimateAI"
if exist D:\ set "DEFAULT_DATA=D:\EduAnimateAI"
if exist "backend\data_location.txt" set /p DEFAULT_DATA=<"backend\data_location.txt"
echo.
echo      6. Application data folder (projects, audio, videos, voices).
echo         Default: !DEFAULT_DATA!
set "DATA_DIR="
set /p "DATA_DIR=        Press Enter to accept, or type another folder: "
if not defined DATA_DIR set "DATA_DIR=!DEFAULT_DATA!"
>"backend\data_location.txt" echo !DATA_DIR!
"%VPY%" backend\init_db.py
if errorlevel 1 (
  echo [ERROR] Could not create the data folder/database in !DATA_DIR!
  pause
  exit /b 1
)
echo [ OK ] 6. Data folder ready: !DATA_DIR!

rem ---------------------------------------------------------------- 7. build the UI
if "!NODE_OK!"=="1" (
  echo      7. Building the user interface ^(npm install + npm run build^) ...
  pushd frontend
  call npm install --no-audit --no-fund --loglevel=error
  if errorlevel 1 (
    echo [ERROR] npm install failed.
    set "MISSING=!MISSING! UI-build"
  ) else (
    call npm run build
    if errorlevel 1 (
      echo [ERROR] UI build failed.
      set "MISSING=!MISSING! UI-build"
    ) else (
      echo [ OK ] 7. User interface built
    )
  )
  popd
) else (
  if exist "frontend\dist\index.html" (echo [ OK ] 7. Using the pre-built user interface) else (echo [SKIP] 7. UI not built ^(Node.js missing^))
)

rem ---------------------------------------------------------------- 8. disk, RAM and GPU check
echo.
echo      8. System check (disk space, RAM, GPU, tools):
if exist "%~dp0tools\ffmpeg\bin\ffmpeg.exe" set "PATH=%~dp0tools\ffmpeg\bin;%PATH%"
"%VPY%" backend\check_system.py

rem ---------------------------------------------------------------- 9. summary
echo.
if defined MISSING (
  echo ==================================================================
  echo  Setup finished with missing items:!MISSING!
  echo  Install them as described above and run setup.bat again.
  echo ==================================================================
) else (
  echo ==================================================================
  echo  Setup complete. Run start.bat to open EduAnimate AI.
  echo ==================================================================
)
pause
endlocal
