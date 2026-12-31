@echo off
rem Double-click to open the app on a real phone. Shows a QR code to scan.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First time only: preparing the project...
  python -m venv .venv || goto failed
)
.venv\Scripts\python -c "import uvicorn, fastapi, langgraph, mcp, segno" 2>nul || .venv\Scripts\python -m pip install -r requirements.txt || goto failed
.venv\Scripts\python start.py --phone
pause
exit /b
:failed
echo.
echo Something went wrong. Python 3.11 or newer is needed.
pause
