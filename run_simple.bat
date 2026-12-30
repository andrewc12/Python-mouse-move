@echo off
rem Simple mode: everything in one normal program. No administrator, no hands helper, no UI access, no signing,
rem no scheduled task. The grid and status box are drawn and clicks are made by this program itself.
rem (Administrator windows will not accept clicks or keys in this mode - that is a Windows rule for normal programs.)
rem Uses dist\voice_mouse.exe if you have built it, otherwise runs voice_mouse.py with Python (no build needed;
rem keep voice_mouse.py, voice_mouse_hands.py and voice_mouse_ui.py in the same folder). Extra options pass through:
rem     run_simple.bat --corner top-left
rem Messages show in this window and in %LOCALAPPDATA%\voice_mouse or beside the program (voice_mouse.log).
cd /d "%~dp0"
if exist "dist\voice_mouse.exe" goto use_exe
where py >nul 2>&1
if errorlevel 1 (set "PYEXE=python") else (set "PYEXE=py")
%PYEXE% voice_mouse.py %*
goto end
:use_exe
"dist\voice_mouse.exe" %*
:end
if errorlevel 1 (
  echo.
  echo The program stopped with an error. See the message above.
  pause
)
