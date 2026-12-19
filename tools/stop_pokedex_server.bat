@echo off
cd /d "%~dp0\.."
:: Perform a final silent GitHub Pages publish and stop the background Pokedex server cleanly.
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" /b pythonw tools\pokedex_server.py --stop --log-file data\pokedex_server.log --pid-file data\pokedex_server.pid
) else (
    python tools\pokedex_server.py --stop --log-file data\pokedex_server.log --pid-file data\pokedex_server.pid
)
exit /b 0
