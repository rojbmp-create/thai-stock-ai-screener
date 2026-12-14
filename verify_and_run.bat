@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo ERROR: Cannot find .venv\Scripts\python.exe
  echo Extract this upgrade into the existing C:\thai-stock-ai-screener folder.
  pause
  exit /b 1
)
echo [1/2] Checking Python syntax...
".venv\Scripts\python.exe" -m py_compile app.py screener.py analyzer.py news_fetcher.py notifier.py daily_trend_radar.py
if errorlevel 1 (
  echo Syntax check failed. Please review the error above.
  pause
  exit /b 1
)
echo [2/2] Running Dual-Engine pipeline...
".venv\Scripts\python.exe" app.py --no-browser
if errorlevel 1 (
  echo Pipeline returned an error. Review the log above.
  pause
  exit /b 1
)
echo.
echo SUCCESS: output\daily_report.html has been generated.
start "" "%CD%\output\daily_report.html"
pause
