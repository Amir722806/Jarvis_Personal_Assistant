@echo off
rem JARVIS starts here. The desktop icon runs this file.
rem It starts JARVIS in the background (no black window stays open) and opens it in the browser.
cd /d "%~dp0"

rem Already running? Then only open the page.
powershell -NoProfile -Command "try { Invoke-WebRequest http://127.0.0.1:8000/api/history -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
  start "" http://127.0.0.1:8000
  exit /b
)

echo JARVIS is starting. The AI model takes about half a minute to load...
start "" ".venv\Scripts\pythonw.exe" server.py --open

rem Wait until the page answers (at most 3 minutes), then close this window.
powershell -NoProfile -Command "$end=(Get-Date).AddMinutes(3); while((Get-Date) -lt $end){ try { Invoke-WebRequest http://127.0.0.1:8000/api/history -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { Start-Sleep 1 } }; exit 1"
if %errorlevel%==0 exit /b
echo.
echo JARVIS did not start. The reason is at the end of logs\server.log
pause
