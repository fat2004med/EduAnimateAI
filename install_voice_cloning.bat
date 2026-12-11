@echo off
setlocal EnableExtensions EnableDelayedExpansion
title EduAnimate AI - Optional personal voice (cloning) add-on
cd /d "%~dp0"
echo ==================================================================
echo  OPTIONAL personal-voice add-on (installed in .venv-voice, separate
echo  from the main app so the main app stays lightweight).
echo.
echo  Download / disk : about 2.5 - 3 GB (PyTorch CPU build + model files)
echo                    models are stored on the data drive (Voices\models)
echo  Speed           : runs on the CPU - on an i5-8250U expect several
echo                    times slower than real time. The free cloud notebooks
echo                    (Colab/Kaggle) are much faster for long lectures.
echo  Engines         : [1] Chatterbox Multilingual - MIT licence, 23 languages
echo                        incl. English and Hindi (adds an inaudible watermark)
echo                    [2] XTTS-v2 - Coqui Public Model License, NON-COMMERCIAL
echo                        use only, 17 languages incl. English and Hindi
echo  Urdu            : not supported by either model.
echo  Consent         : only your own voice or a voice you have explicit
echo                    permission to use. EduAnimate records your consent.
echo ==================================================================
choice /c 12BQ /m "Install [1] Chatterbox, [2] XTTS-v2, [B] both, or [Q] quit"
if errorlevel 4 exit /b 0
set "SEL=%errorlevel%"

set "PY="
where py >nul 2>&1 && py -3.11 -c "import sys" >nul 2>&1 && set "PY=py -3.11"
if not defined PY where py >nul 2>&1 && py -3.12 -c "import sys" >nul 2>&1 && set "PY=py -3.12"
if not defined PY set "PY=python"
echo Using %PY% (Python 3.11 is recommended for these packages)

if not exist ".venv-voice\Scripts\python.exe" (
  %PY% -m venv .venv-voice
  if errorlevel 1 (
    echo [ERROR] Could not create .venv-voice
    pause
    exit /b 1
  )
)
set "VP=%~dp0.venv-voice\Scripts\python.exe"
"%VP%" -m pip install --upgrade pip --quiet --no-cache-dir
if "%SEL%"=="1" goto chatterbox
if "%SEL%"=="3" goto chatterbox
goto xtts

:chatterbox
echo Installing Chatterbox Multilingual (PyTorch CPU is pulled in automatically on Windows) ...
"%VP%" -m pip install chatterbox-tts numpy --no-cache-dir
if errorlevel 1 echo [ERROR] Chatterbox installation failed.
if "%SEL%"=="1" goto probe

:xtts
echo Installing XTTS-v2 (coqui-tts) ...
"%VP%" -c "import torch" >nul 2>&1 || "%VP%" -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu --no-cache-dir
"%VP%" -m pip install coqui-tts numpy --no-cache-dir
if errorlevel 1 echo [ERROR] coqui-tts installation failed.

:probe
echo.
echo Checking the add-on ...
"%VP%" backend\voice_clone_worker.py --probe
echo.
echo The model weights are downloaded the first time you preview a personal voice.
echo Restart EduAnimate (stop.bat, start.bat) so Voice Studio detects the add-on.
pause
endlocal
