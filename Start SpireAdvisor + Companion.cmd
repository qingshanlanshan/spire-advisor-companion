@echo off
rem Starts SpireAdvisor Companion with a console window (the game normally starts it without one): it starts
rem SpireAdvisor's advisor server and opens the companion's page. It never opens the game.
cd /d "%~dp0"
set "PY=%USERPROFILE%\.spire-advisor-companion\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.spireadvisor\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.spireadvisor\py311\python.exe"
if not exist "%PY%" (
  echo No Python found: start the game once with SpireAdvisor so it sets up its Python,
  echo or run setup-python.cmd. See README.md.
  pause
  exit /b 1
)
rem SpireAdvisor's portable Python ignores this folder unless it is put on its path
"%PY%" -B -c "import sys, runpy; sys.path.insert(0, r'%~dp0.'); runpy.run_module('companion', run_name='__main__', alter_sys=True)" %*
if errorlevel 1 pause
