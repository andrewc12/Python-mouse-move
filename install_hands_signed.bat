@echo off
rem Install the hands with UI ACCESS and ADMINISTRATOR rights together, started by a scheduled task at every logon.
rem   UI access      lets the grid and status box draw above every other window, including always-on-top and
rem                  administrator windows (not the lock screen, UAC prompts or exclusive full-screen games).
rem   administrator  lets the hands click and type into administrator windows.
rem Run build.bat first. Right-click this file -> Run as administrator, once, and again after rebuilding the hands.
rem It makes a certificate that only this PC trusts, copies the hands to C:\Program Files\VoiceMouse\hands (the only
rem place Windows grants UI access from), signs them, installs the task and checks that the hands started.
rem If it reports error 0x800702E4, Windows will not let Task Scheduler start a UI-access program on your PC:
rem then set HANDS_ADMIN_MANIFEST empty in build.bat, rebuild, and start the hands by double-clicking them instead.
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo This needs administrator rights. Right-click the file and choose "Run as administrator".
  pause & exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_hands.ps1" -Signed
if errorlevel 1 (echo. & echo Failed. See the message above. & pause & exit /b 1)
pause
