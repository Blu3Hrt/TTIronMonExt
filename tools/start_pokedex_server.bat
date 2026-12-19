@echo off
cd /d "%~dp0\.."
if not exist "data" mkdir "data"

:: Launch completely windowless in the background (pythonw.exe) with 10-minute GitHub Pages auto-push.
:: Logs write to data\pokedex_server.log; stop anytime with tools\stop_pokedex_server.bat.
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" /b pythonw tools\pokedex_server.py --port 8765 --auto-push-minutes 10 --log-file data\pokedex_server.log --pid-file data\pokedex_server.pid
) else (
    powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -WindowStyle Hidden -FilePath python -ArgumentList 'tools\pokedex_server.py','--port','8765','--auto-push-minutes','10','--log-file','data\pokedex_server.log','--pid-file','data\pokedex_server.pid'"
)
exit /b 0
