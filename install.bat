@echo off
cd /d "%~dp0"

echo ==========================================
echo MR-ToF Analysis - Installation
echo ==========================================

echo Checking Python installation...

python --version

if errorlevel 1 (
    echo Python is not installed or not on PATH.
    echo Please install a compatible Python version.
    pause
    exit /b 1
)

echo Creating virtual environment...

python -m venv venv

if errorlevel 1 goto failed

echo Installing dependencies...

venv\Scripts\python.exe -m pip install --upgrade pip

if errorlevel 1 goto failed

venv\Scripts\python.exe -m pip install -r requirements.txt

if errorlevel 1 goto failed

echo.
echo Installation completed successfully.
echo Double-click run.bat to start MR-ToF Analysis.

pause
exit /b 0

:failed

echo.
echo Installation failed.
echo Check the error messages above.
pause
exit /b 1