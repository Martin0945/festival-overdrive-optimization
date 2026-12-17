@echo off
rem Starts ..\FestivalOD\FestivalOD.exe (built by build.cmd) from a terminal and waits for it.
rem Usage: overlay.cmd [SONG] [options]     nothing = the main window, --help = the options
if not exist "%~dp0..\FestivalOD\FestivalOD.exe" (echo FestivalOD.exe is not built yet: run source\build.cmd & exit /b 1)
"%~dp0..\FestivalOD\FestivalOD.exe" %*
