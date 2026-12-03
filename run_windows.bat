@echo off
cd /d "%~dp0"
py speech4games.py
if errorlevel 1 pause
