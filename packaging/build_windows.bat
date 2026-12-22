@echo off
rem Build Saarini on a Windows PC, without GitHub. Output: packaging\dist\Saarini (and a zip).
rem
rem One-time setup (ask your IT person):
rem   1. Install Node.js 24 LTS      https://nodejs.org
rem   2. Install uv (Python manager)  https://docs.astral.sh/uv/   (run: winget install astral-sh.uv)
rem   3. Optional, for the installer: Inno Setup 6  https://jrsoftware.org/isinfo.php
rem
rem Then double-click this file, or run it from a Command Prompt in the repository folder.
rem Optional: build_windows.bat 1.0.0   (the version number to put on the files)

setlocal
cd /d "%~dp0\.."
set VERSION=%1
if "%VERSION%"=="" set VERSION=0.0.0

echo === 1/5 Building the web app
cd frontend
call npm ci || goto :fail
call npm run build || goto :fail
cd ..

echo === 2/5 Building the program
cd backend
call uv sync --locked --group build || goto :fail
call uv run --group build pyinstaller ..\packaging\saarini.spec --noconfirm --distpath ..\packaging\dist --workpath ..\packaging\build || goto :fail
cd ..

echo === 3/5 Testing the built program (this takes a minute)
set SAARINI_DATA_DIR=%TEMP%\saarini-smoke-%RANDOM%
powershell -NoProfile -Command "$p = Start-Process -FilePath 'packaging\dist\Saarini\Saarini.exe' -ArgumentList '--smoke-test','--smoke-out','%TEMP%\saarini-smoke.json' -Wait -PassThru; exit $p.ExitCode"
if errorlevel 1 (
  echo The built program failed its self-test. See %TEMP%\saarini-smoke.json
  goto :fail
)
echo Self-test passed.

echo === 4/5 Making the zip
powershell -NoProfile -Command "Compress-Archive -Path 'packaging\dist\Saarini' -DestinationPath 'packaging\Saarini-Windows-%VERSION%.zip' -Force" || goto :fail

echo === 5/5 Making the installer (skipped if Inno Setup is not installed)
set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if exist "%ISCC%" (
  "%ISCC%" /DAppVersion=%VERSION% packaging\installer.iss || goto :fail
) else (
  echo Inno Setup not found: no installer made. The zip is enough to run Saarini.
)

echo.
echo Done. Files are in the packaging folder.
exit /b 0

:fail
echo.
echo Something went wrong. Scroll up to see the first error message.
exit /b 1
