@echo off
setlocal
cd /d "%~dp0.."
python RELEASES\release.py %*
set "result=%ERRORLEVEL%"
if not "%result%"=="0" pause
exit /b %result%
