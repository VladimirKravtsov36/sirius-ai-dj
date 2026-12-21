@echo off
rem Shows which models answer right now. "OK" means the model works.
set PYTHONIOENCODING=utf-8
for /f "delims=" %%p in ("%~dp0") do set "ROOT=%%~p"
set "PY=%ROOT%.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%ROOT%.local\yandex-music\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Python environment not found. See docs\LOCAL_SETUP.md.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "& '%ROOT%scripts\api-keys.ps1' -Action Load -Provider All 2>$null | Out-Null" 
"%PY%" -B -X utf8 "%ROOT%scripts\check_models.py"
echo.
pause
