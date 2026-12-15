@echo off
setlocal
set "ROOT=%~dp0"
set "PYTHONPATH=%ROOT%src;%PYTHONPATH%"
python -m ruff check .
if errorlevel 1 exit /b %errorlevel%
python -m pytest -q
if errorlevel 1 exit /b %errorlevel%
python scripts\smoke.py
if errorlevel 1 exit /b %errorlevel%
echo make check: OK
