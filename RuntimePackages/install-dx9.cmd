@echo off
rem Install legacy DirectX 9.0c runtime (June 2010 redist) silently.
rem Step 1: extract the self-extracting redist if DXSETUP not ready.
if not exist "%~dp0DXSETUP\dxsetup.exe" (
  echo Extracting DirectX redist ...
  "%~dp0directx_Jun2010_redist.exe" /Q /T:"%~dp0DXSETUP"
)
if not exist "%~dp0DXSETUP\dxsetup.exe" (
  echo RESULT=FAIL - extraction failed
  exit /b 1
)
rem Step 2: silent install. dxsetup exit 0 = success.
"%~dp0DXSETUP\dxsetup.exe" /silent
set RC=%errorlevel%
if "%RC%"=="0" (
  echo RESULT=OK
) else (
  echo RESULT=FAIL rc=%RC%
)
exit /b %RC%
