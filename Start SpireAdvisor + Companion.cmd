@echo off
rem Starts the What-If companion (which starts the mod's own advisor server),
rem then opens the browser page and launches Slay the Spire 2 through Steam.
rem Close the game first: the companion needs port 47800 before the mod starts.
cd /d "%~dp0"
set "PY=%USERPROFILE%\.spire-whatif\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Companion Python not found at %PY%
  echo See README.md, "Setup".
  pause
  exit /b 1
)
"%PY%" -B -m companion %*
if errorlevel 1 pause
