@echo off
rem Gives SpireAdvisor Companion its own Python (optional; see setup-python.ps1 and README.md).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-python.ps1" %*
pause
