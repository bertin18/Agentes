@echo off
setlocal
cd /d "%~dp0"
set "PAPERCLIP_NO_BROWSER=1"
if exist "dados\paperclip\instances\default\config.json" (
  call npx.cmd --yes paperclipai@2026.1202.0 run --data-dir "dados\paperclip"
) else (
  call npx.cmd --yes paperclipai@2026.1202.0 onboard --yes --bind loopback --no-install-service --data-dir "dados\paperclip"
)
if errorlevel 1 pause
