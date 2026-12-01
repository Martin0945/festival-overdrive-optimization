@echo off
rem Start the Overdrive overlay. Usage: overlay.cmd [SONG] [overlay options]
rem SONG = folder in songs\ (default: the newest song). Double-click = newest song.
setlocal
set "ARG=%~1"
if "%ARG%"=="" goto run
if "%ARG:~0,1%"=="-" goto run
shift
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0overlay.ps1" -Song "%ARG%" -Compact %1 %2 %3 %4 %5 %6 %7 %8 %9
goto :eof
:run
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0overlay.ps1" -Compact %*
