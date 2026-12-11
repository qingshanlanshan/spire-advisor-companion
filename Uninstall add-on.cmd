@echo off
rem Removes the SpireAdvisor Companion add-on: its helper, its start with Windows, its Start menu entry and its
rem folder, and if you say so its settings, logs and own Python. SpireAdvisor and the Workshop box are not touched
rem (unsubscribe from the box on the Steam Workshop to remove it).
tasklist /fi "imagename eq SlayTheSpire2.exe" 2>nul | find /i "SlayTheSpire2.exe" >nul && (
  echo Close the game first, then run this again.
  pause
  exit /b 1
)
cd /d "%~dp0"
set "PY=%USERPROFILE%\.spire-advisor-companion\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.spireadvisor\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.spireadvisor\py311\python.exe"
if exist "%PY%" "%PY%" -B "%~dp0addon.py" uninstall --keep-folder
set "ALL="
set /p ALL=Also delete its settings and logs, and its own Python if it has one? [y/N] 
cd /d "%TEMP%"
if /i "%ALL%"=="y" (
  if exist "%LOCALAPPDATA%\SpireAdvisorCompanion" rmdir /s /q "%LOCALAPPDATA%\SpireAdvisorCompanion"
  echo Done.
  pause
  (goto) 2>nul & rmdir /s /q "%USERPROFILE%\.spire-advisor-companion"
)
echo Done.
pause
(goto) 2>nul & rmdir /s /q "%USERPROFILE%\.spire-advisor-companion\addon"
