@echo off
rem Saves an API key once. It is stored encrypted for this Windows account in .local\yandex-music
rem and never goes to the repository. The key is typed hidden.
echo Which key to save?
echo   1 - Yandex Music token   (needed to search and download songs)
echo   2 - OpenRouter           (for the model)
echo   3 - Gemini               (for the model)
set /p CHOICE=Enter 1, 2 or 3: 
if "%CHOICE%"=="1" set "PROVIDER=Yandex"
if "%CHOICE%"=="2" set "PROVIDER=OpenRouter"
if "%CHOICE%"=="3" set "PROVIDER=Gemini"
if not defined PROVIDER (
  echo Nothing selected.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\api-keys.ps1" -Action Save -Provider %PROVIDER% -Prompt
echo.
pause
