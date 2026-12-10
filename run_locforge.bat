@echo off
rem ============================================================
rem  LocForge - اجرای برنامه
rem ============================================================
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [خطا] محیط مجازی ساخته نشده است. ابتدا setup_env.bat را اجرا کنید.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"
python main.py
if errorlevel 1 (
    echo.
    echo [خطا] اجرای برنامه ناموفق بود. پیام بالا را بررسی کنید.
    pause
)
