@echo off
rem Install XNA Framework Redistributable 4.0 silently via msiexec.
msiexec /i "%~dp0xnafx40_redist.msi" /qn /norestart
set RC=%errorlevel%
if "%RC%"=="0" (
  echo RESULT=OK
) else (
  if "%RC%"=="3010" (
    echo RESULT=OK - reboot required
  ) else (
    echo RESULT=FAIL rc=%RC%
  )
)
rem msiexec success codes: 0 / 3010; treat both as success
if "%RC%"=="3010" exit /b 0
exit /b %RC%
