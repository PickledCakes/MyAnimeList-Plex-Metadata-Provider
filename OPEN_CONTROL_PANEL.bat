@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "$port=(Get-Content -Raw config.json | ConvertFrom-Json).port; Start-Process ('http://127.0.0.1:'+ $port +'/admin')"
if exist data\panel.key (
  echo Enter this local control panel key in the browser:
  type data\panel.key
  echo.
) else (
  echo Start the provider first.
)
pause
