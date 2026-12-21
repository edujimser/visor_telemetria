@echo off
REM Primera vez: crea un entorno virtual e instala dependencias. Despues solo arranca.
cd /d "%~dp0"
if not exist .venv (
  echo Creando entorno virtual...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python visor_telemetria.py config_telemetria.json
if errorlevel 1 pause
