@echo off
rem Starts the Sirius AI DJ server WITH the model that understands requests.
rem Needs a saved OpenRouter or Gemini key (add-key.cmd). Open http://127.0.0.1:8010
rem after the "Mode: WITH MODEL" line appears. Stop with Ctrl+C.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-server.ps1" -WithModel
if errorlevel 1 pause
