@echo off
rem ============================================================
rem  LocForge - Build Windows executable (PyInstaller)
rem ============================================================
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment was not created. Run setup_env.bat first.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"

echo Building executable...
pyinstaller --noconfirm --clean LocForge.spec
if errorlevel 1 (
    echo [ERROR] Failed to build the EXE.
    pause
    exit /b 1
)

echo.
echo ============================================
echo   Executable created:
echo   dist\LocForge\LocForge.exe
echo ============================================
pause
