#!/usr/bin/env bash
# 下载 .NET 各版本离线安装包（官方 aka.ms / Microsoft Download 直链）
set -u
OUT="D:/2026-11-28-21-46-11/RuntimeDoctorExe/RuntimePackages"
mkdir -p "$OUT"

items=(
"dotnetfx35.exe|https://download.microsoft.com/download/2/0/e/20e90413-712f-438c-988e-fdaa79a8ac3d/dotnetfx35.exe"
"windowsdesktop-runtime-6.0-win-x64.exe|https://aka.ms/dotnet/6.0/windowsdesktop-runtime-win-x64.exe"
"windowsdesktop-runtime-6.0-win-x86.exe|https://aka.ms/dotnet/6.0/windowsdesktop-runtime-win-x86.exe"
"windowsdesktop-runtime-7.0-win-x64.exe|https://aka.ms/dotnet/7.0/windowsdesktop-runtime-win-x64.exe"
"windowsdesktop-runtime-7.0-win-x86.exe|https://aka.ms/dotnet/7.0/windowsdesktop-runtime-win-x86.exe"
"windowsdesktop-runtime-8.0-win-x86.exe|https://aka.ms/dotnet/8.0/windowsdesktop-runtime-win-x86.exe"
"windowsdesktop-runtime-9.0-win-x64.exe|https://aka.ms/dotnet/9.0/windowsdesktop-runtime-win-x64.exe"
"windowsdesktop-runtime-9.0-win-x86.exe|https://aka.ms/dotnet/9.0/windowsdesktop-runtime-win-x86.exe"
"dotnet-runtime-6.0-win-x64.exe|https://aka.ms/dotnet/6.0/dotnet-runtime-win-x64.exe"
"dotnet-runtime-6.0-win-x86.exe|https://aka.ms/dotnet/6.0/dotnet-runtime-win-x86.exe"
"dotnet-runtime-7.0-win-x64.exe|https://aka.ms/dotnet/7.0/dotnet-runtime-win-x64.exe"
"dotnet-runtime-7.0-win-x86.exe|https://aka.ms/dotnet/7.0/dotnet-runtime-win-x86.exe"
"dotnet-runtime-8.0-win-x64.exe|https://aka.ms/dotnet/8.0/dotnet-runtime-win-x64.exe"
"dotnet-runtime-8.0-win-x86.exe|https://aka.ms/dotnet/8.0/dotnet-runtime-win-x86.exe"
"dotnet-runtime-9.0-win-x64.exe|https://aka.ms/dotnet/9.0/dotnet-runtime-win-x64.exe"
"dotnet-runtime-9.0-win-x86.exe|https://aka.ms/dotnet/9.0/dotnet-runtime-win-x86.exe"
)

pids=()
for item in "${items[@]}"; do
  name="${item%%|*}"
  url="${item#*|}"
  if [ -s "$OUT/$name" ]; then
    echo "SKIP $name (exists)"
    continue
  fi
  (
    curl -fL --retry 3 --retry-delay 2 --connect-timeout 25 \
      -o "$OUT/$name.part" -w "$name HTTP=%{http_code} SIZE=%{size_download}\n" "$url" \
      && [ -s "$OUT/$name.part" ] \
      && mv "$OUT/$name.part" "$OUT/$name" \
      || { rm -f "$OUT/$name.part"; echo "FAIL $name"; }
  ) &
  pids+=($!)
  if [ "${#pids[@]}" -ge 5 ]; then
    wait "${pids[0]}"
    pids=("${pids[@]:1}")
  fi
done
wait
echo "=== DOWNLOAD DONE ==="
ls -lh "$OUT"/*.exe
