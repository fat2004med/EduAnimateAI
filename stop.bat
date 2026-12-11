@echo off
setlocal
title EduAnimate AI - Stop
echo Stopping EduAnimate AI ...
powershell -NoProfile -Command "$ids = Get-NetTCPConnection -LocalPort 8000,5173 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if ($ids) { foreach ($i in $ids) { Stop-Process -Id $i -Force -ErrorAction SilentlyContinue }; Write-Host 'Stopped.' } else { Write-Host 'EduAnimate AI was not running.' }"
taskkill /fi "WINDOWTITLE eq EduAnimate Backend*" >nul 2>&1
taskkill /fi "WINDOWTITLE eq EduAnimate Frontend*" >nul 2>&1
echo Unfinished jobs are marked "interrupted" and can be resumed after the next start.
timeout /t 3 >nul
endlocal
