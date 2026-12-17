@echo off
rem Start PII Masker. Keep this window open while you use it; press Ctrl+C to stop.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Run install.ps1 first.
  pause
  exit /b 1
)
if exist ".env" for /f "usebackq eol=# tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
".venv\Scripts\python.exe" -m pii_masker %*
