@echo off
title IronMon Viewer Pokedex Server (127.0.0.1:8765)
cd /d "%~dp0\.."
echo Starting IronMon Viewer Pokedex Server...
echo   Local Viewer : http://127.0.0.1:8765/
echo   API Endpoint : http://127.0.0.1:8765/api/catch
echo   Database     : data\viewer_pokedex.db
echo.
python tools\pokedex_server.py --port 8765
pause
