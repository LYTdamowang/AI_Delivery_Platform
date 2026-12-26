@echo off
setlocal
chcp 65001 >nul

set "SKIP_WAIT=0"
for %%A in (%*) do (
    if /I "%%~A"=="-NoWait" set "SKIP_WAIT=1"
    if /I "%%~A"=="-NoBrowser" set "SKIP_WAIT=1"
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\platform.ps1" -Action start %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] Failed to start AI Delivery Platform ^(exit code %EXIT_CODE%^).
    if "%SKIP_WAIT%"=="0" timeout /t 15
    exit /b %EXIT_CODE%
)

if "%SKIP_WAIT%"=="0" timeout /t 2 >nul
exit /b 0
