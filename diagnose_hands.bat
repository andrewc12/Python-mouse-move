@echo off
rem Reports why the hands are not running (signature, certificate, task result, log). Right-click -> Run as administrator,
rem then copy the output. It makes no changes except that it tries to start the hands once if they are not running.
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo This needs administrator rights. Right-click the file and choose "Run as administrator".
  pause & exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0diagnose_hands.ps1"
pause
