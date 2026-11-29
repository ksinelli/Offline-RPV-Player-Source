@echo off
setlocal
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Offline RPV Player\release-1.0.0-beta.3-data\runtime\Scripts\python.exe"
if not exist "%PY%" (
 echo Prepared beta.3 runtime not found. Install beta.3 and run Prepare_Runtime.cmd first.
 pause
 exit /b 1
)
"%PY%" -I -u "%~dp0Start_Fast_Range_Test.py" %*
set "RC=%ERRORLEVEL%"
echo Exit code: %RC%
pause
exit /b %RC%
