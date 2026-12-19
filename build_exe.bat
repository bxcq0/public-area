@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name "交接台" --icon "assets\app.ico" --distpath dist --workpath build main.py
if errorlevel 1 (
  echo.
  echo 打包失败，请看上面的报错。
  pause
  exit /b 1
)
echo.
echo 已生成 dist\交接台.exe
pause
