@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Загружаю свежие данные с KASE и собираю отчёт...
echo.
python run.py --open
if errorlevel 1 (
  echo.
  echo Что-то пошло не так. Проверьте подключение к интернету и попробуйте ещё раз.
  pause
)
