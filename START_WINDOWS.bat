@echo off
title AI Video Studio V2.0
echo ============================================
echo   AI Video Studio V2.0 - Starting Up...
echo ============================================

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Install it with: winget install Python.Python.3.12
    pause
    exit /b 1
)

where ffmpeg >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] FFmpeg is not installed or not in PATH.
    echo Install it with: winget install Gyan.FFmpeg
    pause
    exit /b 1
)

if not exist ".env" (
    echo DEEPSEEK_API_KEY=> .env
    echo [INFO] Created .env - add your DeepSeek API key in Settings inside the app!
)

echo Checking Python packages...
pip install -q -r requirements.txt

echo Opening http://127.0.0.1:8000 in your browser...
start "" http://127.0.0.1:8000
python -m uvicorn server:app --host 127.0.0.1 --port 8000
pause
