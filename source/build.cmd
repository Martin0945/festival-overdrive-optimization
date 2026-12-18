@echo off
rem Builds ..\FestivalOD\ : FestivalOD.exe (the C# compiler of Windows, nothing to install) and analyze\ (PyInstaller).
rem Usage: build.cmd [--no-analyze | --zip]      --no-analyze = only the exe, analyze\ stays as it is
rem                                            --zip = everything, packed as build\FestivalOD-0.10.0.zip
setlocal
cd /d "%~dp0"
set "OUT=..\FestivalOD"
if defined FOD_OUT set "OUT=%FOD_OUT%"
set "ANALYZE=1"
set "ZIP="
set "VERSION=0.10.0"
if "%~1"=="" goto start
if /i "%~1"=="--no-analyze" (set "ANALYZE=" & goto start)
if /i "%~1"=="--zip" (set "ZIP=1" & goto start)
echo Unknown argument "%~1". Usage: build.cmd [--no-analyze ^| --zip]
exit /b 2

:start
set "FW=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319"
set "MD=%WINDIR%\System32\WinMetadata"
if not exist "%FW%\csc.exe" (echo BUILD FAILED: %FW%\csc.exe not found ^(.NET Framework 4.8^). & exit /b 1)
if not exist "%OUT%" mkdir "%OUT%"
if not exist "%OUT%" (echo BUILD FAILED: cannot create %OUT%. & exit /b 1)

rem compiled under another name first: a failed build leaves the old exe
"%FW%\csc.exe" /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /utf8output /out:"%OUT%\FestivalOD.new.exe" /win32icon:app\icon.ico /resource:app\icon.ico,icon.ico ^
  /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll /r:Microsoft.VisualBasic.dll ^
  /r:System.Runtime.dll /r:System.Runtime.InteropServices.WindowsRuntime.dll ^
  /r:"%MD%\Windows.Foundation.winmd" /r:"%MD%\Windows.Media.winmd" /r:"%MD%\Windows.Graphics.winmd" ^
  /r:"%MD%\Windows.Globalization.winmd" /r:"%MD%\Windows.Storage.winmd" /r:"%MD%\Windows.Security.winmd" ^
  app\*.cs
if errorlevel 1 (echo BUILD FAILED: the C# code does not compile. & exit /b 1)
move /y "%OUT%\FestivalOD.new.exe" "%OUT%\FestivalOD.exe" >nul
if errorlevel 1 (del "%OUT%\FestivalOD.new.exe" & echo BUILD FAILED: %OUT%\FestivalOD.exe cannot be replaced - is it running? & exit /b 1)
echo Built %OUT%\FestivalOD.exe

if not defined ANALYZE (echo analyze\ skipped ^(--no-analyze^). & exit /b 0)
if not exist festival_od.spec (echo analyze\ skipped: no festival_od.spec. & exit /b 0)
rem a Python with PyInstaller ("python" may be only the Microsoft Store alias)
set "PY="
python -c "import PyInstaller" >nul 2>nul && set "PY=python"
if not defined PY py -3 -c "import PyInstaller" >nul 2>nul && set "PY=py -3"
if not defined PY (echo BUILD FAILED: no Python with PyInstaller ^(py -3 -m pip install pyinstaller -r requirements.txt^). & exit /b 1)
%PY% -m PyInstaller --noconfirm --distpath "%OUT%" --workpath build festival_od.spec
if errorlevel 1 (echo BUILD FAILED: PyInstaller. & exit /b 1)
if not exist "%OUT%\analyze\festival_od.exe" (echo BUILD FAILED: PyInstaller made no %OUT%\analyze\festival_od.exe. & exit /b 1)
echo Built %OUT%\analyze\festival_od.exe

if not defined ZIP exit /b 0
rem only the program: no settings.json, songs or recordings of this PC
set "PACK=build\pack\FestivalOD"
if exist build\pack rmdir /s /q build\pack
mkdir "%PACK%"
copy /y "%OUT%\FestivalOD.exe" "%PACK%\" >nul && copy /y app\README.txt "%PACK%\" >nul && copy /y ..\LICENSE "%PACK%\LICENSE.txt" >nul
if errorlevel 1 (echo BUILD FAILED: the files cannot be copied to %PACK%. & exit /b 1)
xcopy /e /i /q /y "%OUT%\analyze" "%PACK%\analyze" >nul
if errorlevel 1 (echo BUILD FAILED: analyze\ cannot be copied to %PACK%. & exit /b 1)
if exist "build\FestivalOD-%VERSION%.zip" del "build\FestivalOD-%VERSION%.zip"
"%WINDIR%\System32\tar.exe" -a -c -f "build\FestivalOD-%VERSION%.zip" -C build\pack FestivalOD
if errorlevel 1 (echo BUILD FAILED: the zip cannot be written. & exit /b 1)
echo Built build\FestivalOD-%VERSION%.zip
exit /b 0
