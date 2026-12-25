@echo off
setlocal
set "APP_DIR=%~dp0"
set "PY="
if defined TRANSCRIBE_GUI_PYTHON if exist "%TRANSCRIBE_GUI_PYTHON%" set "PY=%TRANSCRIBE_GUI_PYTHON%"
if not defined PY if exist "%APP_DIR%runtime\pythonw.exe" set "PY=%APP_DIR%runtime\pythonw.exe"
if not defined PY if exist "%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe" set "PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
if not defined PY set "PY=pythonw"
start "" "%PY%" "%APP_DIR%app.py" %*
endlocal
