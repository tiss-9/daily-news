@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Creation de l'environnement Python...
  py -m venv .venv
  if errorlevel 1 goto error
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements-dashboard.txt
if errorlevel 1 goto error
start "The Daily Briefing" http://127.0.0.1:8765
python -m uvicorn server:app --host 127.0.0.1 --port 8765
pause
exit /b 0
:error
echo Une erreur est survenue pendant l'installation ou le lancement.
pause
exit /b 1
