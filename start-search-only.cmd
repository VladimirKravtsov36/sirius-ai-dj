@echo off
rem Starts the Sirius AI DJ server WITHOUT the model: songs are found and delivered only.
rem Open http://127.0.0.1:8010 after the "Mode" line appears. Stop with Ctrl+C.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-server.ps1"
if errorlevel 1 pause
