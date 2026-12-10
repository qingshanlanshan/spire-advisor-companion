@echo off
rem Removes SpireAdvisor Companion: this folder, and if you say so its settings, logs and own Python.
rem SpireAdvisor itself is not touched.
tasklist /fi "imagename eq SlayTheSpire2.exe" 2>nul | find /i "SlayTheSpire2.exe" >nul && (
  echo Close the game first, then run this again.
  pause
  exit /b 1
)
echo This removes SpireAdvisor Companion from the game's mods:
echo   %~dp0
set "ALL="
set /p ALL=Also delete its settings and logs, and its own Python if it has one? [y/N] 
if /i "%ALL%"=="y" (
  if exist "%LOCALAPPDATA%\SpireAdvisorCompanion" rmdir /s /q "%LOCALAPPDATA%\SpireAdvisorCompanion"
  if exist "%USERPROFILE%\.spire-advisor-companion" rmdir /s /q "%USERPROFILE%\.spire-advisor-companion"
)
echo Done.
pause
cd /d "%TEMP%"
(goto) 2>nul & rmdir /s /q "%~dp0"
