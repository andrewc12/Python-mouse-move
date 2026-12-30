@echo off
echo Installing pywin32...
python -m pip install pywin32
if errorlevel 1 (
    echo.
    echo Install failed. Make sure Python is installed and added to PATH.
) else (
    echo.
    echo Done! You can now run window_switcher.py
)
pause
