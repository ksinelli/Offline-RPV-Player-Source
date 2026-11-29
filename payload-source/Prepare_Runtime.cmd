@echo off
setlocal
cd /d "%~dp0"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
echo This setup uses an existing standard Windows x64 Python 3.13, 3.14 or 3.15.
echo It downloads pinned packages from PyPI and native libraries from ClassicUO GitHub.
echo It does not install another Python version or change your global packages.
choice /M "Proceed with runtime preparation"
if errorlevel 2 exit /b 1
if not "%~1"=="" goto explicit
set "RPV_EXISTING=%LOCALAPPDATA%\Offline RPV Player\release-1.0.0-beta.4-data\runtime\Scripts\python.exe"
if exist "%RPV_EXISTING%" (
  "%RPV_EXISTING%" -I "%~dp0provision_runtime.py" --probe >nul 2>&1
  if not errorlevel 1 goto existing
)
where py.exe >nul 2>&1
if errorlevel 1 goto pathfallback
for %%V in (3.15 3.14 3.13) do (
  py -0p 2>nul | findstr /L /C:"%%V" >nul
  if not errorlevel 1 (
    py -%%V -I "%~dp0provision_runtime.py" --probe >nul 2>&1
    if not errorlevel 1 (
      set "RPV_VERSION=%%V"
      goto launcher
    )
  )
)
:pathfallback
for /f "delims=" %%P in ('where python.exe 2^>nul') do (
  echo "%%P"| findstr /I /L /C:"\WindowsApps\" >nul
  if errorlevel 1 (
    "%%P" -I "%~dp0provision_runtime.py" --probe >nul 2>&1
    if not errorlevel 1 (
      set "RPV_PYTHON=%%P"
      goto direct
    )
  )
)
echo No compatible standard Windows x64 Python with Tcl/Tk and pip was found.
echo Download only if needed: https://www.python.org/downloads/windows/
echo If Python is installed elsewhere, run this command with its python.exe path as the argument.
py -0p 2>nul
pause
exit /b 1
:explicit
set "RPV_PYTHON=%~1"
goto direct
:existing
set "RPV_PYTHON=%RPV_EXISTING%"
goto direct
:launcher
echo Selected installed Python %RPV_VERSION%.
py -%RPV_VERSION% -I "%~dp0provision_runtime.py"
goto result
:direct
echo Selected Python: "%RPV_PYTHON%"
"%RPV_PYTHON%" -I "%~dp0provision_runtime.py"
:result
if errorlevel 1 (
  echo Runtime preparation did not finish. See errors above.
  pause
  exit /b 1
)
echo Runtime ready. Start Offline_RPV_Player.exe.
pause
