@echo off
title Local File Transfer
cd /d "%~dp0"

echo ============================================
echo   Local File Transfer - Starting...
echo ============================================
echo.

REM Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH.
    echo Please install Python 3.8+ from https://python.org
    echo.
    pause
    exit /b 1
)

REM Check dependencies
python -c "import flask; import qrcode; import PIL" >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies...
    pip install -r requirements.txt
    echo.
)

REM Start the application
python server.py

pause
