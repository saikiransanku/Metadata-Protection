@echo off
REM Save current directory
set "orig_dir=%CD%"

REM Use a project-local virtual environment.
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
) else (
    call .venv\Scripts\activate.bat
)

REM Return to original directory
cd /d "%orig_dir%"

python manage.py runserver
