@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python rebuild_renderer.py %*
) else (
  py -3 rebuild_renderer.py %*
)
set RC=%ERRORLEVEL%
echo Exit code: %RC%
pause
exit /b %RC%
