@echo off
cd /d "%~dp0"
py -3 DIS.py
if errorlevel 1 (
  echo.
  echo DIS could not start. Check that Python is installed and Pillow is available.
  pause
)
