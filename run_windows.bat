@echo off
cd /d "%~dp0"
py speech2audacity.py
if errorlevel 1 pause
