@echo off
cd /d "%~dp0\.."
if exist "data\pokedex_server.pid" (
    set /p DEX_PID=<"data\pokedex_server.pid"
    if not "%DEX_PID%"=="" (
        taskkill /PID %DEX_PID% /F >nul 2>&1
    )
    del /f /q "data\pokedex_server.pid" >nul 2>&1
) else (
    powershell -NoProfile -WindowStyle Hidden -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*pokedex_server.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
)
exit /b 0
