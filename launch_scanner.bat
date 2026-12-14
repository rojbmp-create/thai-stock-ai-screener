@echo off
cd /d "C:\thai-stock-ai-screener"
echo Starting a fresh full-market Thai Stock AI Screener run...
"C:\thai-stock-ai-screener\.venv\Scripts\python.exe" "C:\thai-stock-ai-screener\app.py"
echo.
echo Scanner finished. Review output\daily_report.html above.
pause
