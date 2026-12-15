@echo off
setlocal
set "ROOT=%~dp0"
set "PYTHONPATH=%ROOT%src;%PYTHONPATH%"
python -m ruff check .
if errorlevel 1 exit /b %errorlevel%
python -m pytest -q
if errorlevel 1 exit /b %errorlevel%
python -m plugins_rescuer.cli.main --platform spigot --from 1.12.2 --to 26.1.2 ./example-plugin
if errorlevel 1 exit /b %errorlevel%
echo make check: OK
