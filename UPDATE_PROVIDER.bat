@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" updater.py
if errorlevel 1 echo Update failed. Check the messages above.
pause
