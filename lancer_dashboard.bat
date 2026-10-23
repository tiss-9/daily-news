@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Creation de l'environnement Python local...
  py -m venv .venv
  if errorlevel 1 goto error
)
call ".venv\Scripts\python.exe" -m pip install --upgrade pip
call ".venv\Scripts\python.exe" -m pip install -r requirements-dashboard.txt
if errorlevel 1 goto error
call ".venv\Scripts\python.exe" -m streamlit run app.py
if errorlevel 1 goto error
goto end
:error
echo.
echo Une erreur est survenue. Verifie que Python 3.10+ est installe et accessible avec la commande py.
pause
:end
