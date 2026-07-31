@echo off
setlocal
cd /d "%~dp0"
set /p SOURCE=Paste the full path to your ORIGINAL ui_artifacts folder: 
if "%SOURCE%"=="" (
  echo No path entered.
  pause
  exit /b 1
)
python tools\prepare_real_artifacts.py --source "%SOURCE%" --destination "ui_artifacts"
if errorlevel 1 (
  echo.
  echo Preparation failed. Read the error above.
  pause
  exit /b 1
)
echo.
echo Done. Upload this whole folder to GitHub.
pause
