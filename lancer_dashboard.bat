@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Creation de l'environnement Python...
  py -3.13 --version >nul 2>&1
  if not errorlevel 1 (
    py -3.13 -m venv .venv
  ) else (
    py -3.12 --version >nul 2>&1
    if not errorlevel 1 (py -3.12 -m venv .venv) else (py -m venv .venv)
  )
  if errorlevel 1 goto error
)
call .venv\Scripts\activate.bat
python -c "import fastapi, uvicorn, multipart, requests, feedparser, bs4, anthropic, dotenv, ddgs, google.genai, streamlit" >nul 2>&1
if errorlevel 1 (
  echo Installation des dependances du tableau de bord et des campagnes...
  python -m pip install -r requirements-dashboard.txt -r requirements.txt
  if errorlevel 1 goto error
)
start "The Daily Briefing" http://127.0.0.1:8765
python -m uvicorn src.daily_briefing.server:app --host 127.0.0.1 --port 8765
if errorlevel 1 goto error
pause
exit /b 0
:error
echo Une erreur est survenue pendant l'installation ou le lancement.
echo Verifie que Python est installe et que ce PC peut telecharger les dependances.
pause
exit /b 1
