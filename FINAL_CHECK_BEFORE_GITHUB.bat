@echo off
setlocal
cd /d "%~dp0"
python tools\check_artifacts.py
if errorlevel 1 (
  echo.
  echo FINAL CHECK FAILED. Do not upload yet.
  pause
  exit /b 1
)
echo.
echo FINAL CHECK PASSED. Upload the complete folder to GitHub.
pause
