@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>nul
if errorlevel 1 goto python_fallback
py -3 -m venv .venv
if errorlevel 1 goto fail
goto install
:python_fallback
python -m venv .venv
if errorlevel 1 goto fail
:install
".venv\Scripts\python.exe" -c "import PySide6" >nul 2>nul
if not errorlevel 1 goto launch
echo Installing PySide6 in the local environment. This is needed only once.
".venv\Scripts\python.exe" -m pip install PySide6
if errorlevel 1 goto fail
:launch
".venv\Scripts\python.exe" storage_inventory.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo.
echo Setup or launch failed. Check that Python 3.10+ is installed and internet is available for first setup.
pause
exit /b 1
