@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==^> 正在打包双屏助手 Windows 版
python -m PyInstaller --clean --noconsole --onefile ^
  --name "dual-display-assistant" ^
  --icon "icon.ico" ^
  "dual-display-assistant-windows.py"
echo.
echo 完成，可执行文件在 dist\dual-display-assistant.exe
pause
