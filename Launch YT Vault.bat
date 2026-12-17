@echo off
setlocal
set "VENV_DIR=%LOCALAPPDATA%\YTVault\venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "VENV_PYW=%VENV_DIR%\Scripts\pythonw.exe"

if not exist "%VENV_PY%" (
    echo Setting up YT Vault environment in %VENV_DIR% ...
    python -m venv "%VENV_DIR%"
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r "%~dp0requirements.txt"
)

if exist "%VENV_PYW%" (
    start "" "%VENV_PYW%" "%~dp0app.py"
) else (
    "%VENV_PY%" "%~dp0app.py"
)
