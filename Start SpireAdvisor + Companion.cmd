@echo off
rem Starts SpireAdvisor Companion with a console window: it starts the mod's own advisor server
rem and opens the browser page. Start the game before or after it; the companion never opens the game.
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
