@echo off
rem Installs the SpireAdvisor Companion add-on, for the box from the Steam Workshop: copies it to
rem %USERPROFILE%\.spire-advisor-companion\addon and adds "SpireAdvisor Companion" to the Start menu. Nothing starts
rem with Windows. Run it again from a newer download to update. SpireAdvisor is not touched.
cd /d "%~dp0"
set "PY=%USERPROFILE%\.spire-advisor-companion\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.spireadvisor\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.spireadvisor\py311\python.exe"
if not exist "%PY%" (
  echo No Python found: start the game once with SpireAdvisor so it sets up its Python, close the game,
  echo then run this again. Or run setup-python.cmd here first. See README.md.
  pause
  exit /b 1
)
"%PY%" -B "%~dp0addon.py" install
pause
