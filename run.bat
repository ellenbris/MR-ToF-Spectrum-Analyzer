@echo off
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo Virtual environment not found.
    echo Please run install.bat first.
    pause
    exit /b 1
)

venv\Scripts\python.exe main.py

if errorlevel 1 (
    echo.
    echo MR-ToF Analysis encountered an error.
    pause
    exit /b 1
)