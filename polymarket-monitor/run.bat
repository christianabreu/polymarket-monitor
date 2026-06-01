@echo off
REM Windows launcher. Double-click or run from a terminal.
cd /d "%~dp0"

if not exist ".venv" (
  echo Creating virtual environment...
  python -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)

if not exist config.yaml copy config.yaml.example config.yaml
if not exist .env (
  echo ERROR: .env not found. Copy .env.example to .env and fill it in.
  exit /b 1
)

python -m src.main
