@echo off
rem Enable .NET Framework 3.5 on Windows 10/11 (also provides CLR 2.0/3.0)
rem Sources: local NetFx3\sxs, mounted install media, or Windows Update
setlocal EnableDelayedExpansion
set "SRC=%~dp0NetFx3\sxs"
set "FOUND=0"

rem If already enabled, return success to avoid false failure
dism /online /get-featureinfo /featurename:NetFx3 2>nul | find /i "State : Enabled" >nul
if not errorlevel 1 (
  echo .NET Framework 3.5 is already enabled.
  echo RESULT=OK
  exit /b 0
)

rem 1) Local sxs source shipped with the package
if exist "%SRC%\microsoft-windows-netfx3-ondemand-package*.cab" (
  echo Using local source: %SRC%
  dism /online /enable-feature /featurename:NetFx3 /all /source:"%SRC%" /limitaccess /norestart
  if not errorlevel 1 (
    echo RESULT=OK
    exit /b 0
  )
)

rem 2) Probe common drive letters for mounted install media sources\sxs
for %%D in (C D E F G H I J K L) do (
  if "!FOUND!"=="0" if exist "%%D:\sources\sxs\microsoft-windows-netfx3-ondemand-package*.cab" (
    echo Using media source: %%D:\sources\sxs
    dism /online /enable-feature /featurename:NetFx3 /all /source:"%%D:\sources\sxs" /limitaccess /norestart
    if not errorlevel 1 (
      set "FOUND=1"
    )
  )
)
if "!FOUND!"=="1" (
  echo RESULT=OK
  exit /b 0
)

rem 3) Fall back to Windows Update (needs network; likely fails offline)
echo No local source found. Trying default source (requires Windows Update)...
dism /online /enable-feature /featurename:NetFx3 /all /norestart
if not errorlevel 1 (
  echo RESULT=OK
  exit /b 0
)

rem No usable source: emit a stable marker so the tool can report SKIP, not FAILURE
echo RESULT=NOSOURCE
echo [HINT] Failed to enable .NET 3.5: no installation source available.
echo Copy sources\sxs from a Windows 10/11 ISO to:
echo   %SRC%
echo Then run this tool again.
exit /b 2
