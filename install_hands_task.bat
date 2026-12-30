@echo off
rem Plain version of the hands task: administrator only, no UI access, nothing signed. Use install_hands_signed.bat
rem for UI access too. Build with HANDS_UIACCESS empty in build.bat first, or Windows will not start the exe.
rem The task starts the hands at every logon with no Windows prompt through a launcher that exits at once, so
rem Task Scheduler's time limit can never kill them. Right-click -> Run as administrator, once.
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo This needs administrator rights. Right-click the file and choose "Run as administrator".
  pause & exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_hands.ps1"
if errorlevel 1 (echo. & echo Failed. See the message above. & pause & exit /b 1)
pause
