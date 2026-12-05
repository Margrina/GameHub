@echo off
cd /d "%~dp0"
python get_tools.py || (echo Could not get the download tools. & exit /b 1)
python -m PyInstaller --noconfirm --onedir --windowed --name GameHub --icon "%~dp0icon.ico" ^
  --add-data "%~dp0gamehub\ui;gamehub\ui" --add-data "%~dp0gamehub\ubisoft_games.json;gamehub" --add-data "%~dp0gamehub\tools;gamehub\tools" ^
  --collect-submodules gamehub --collect-all webview --collect-all pythonnet --collect-all clr_loader ^
  --distpath "%~dp0dist" --workpath "%TEMP%\gamehub_build" --specpath "%TEMP%\gamehub_build" GameHub.pyw || (echo Build failed. Close GameHub and try again. & exit /b 1)
echo.
echo Built: %~dp0dist\GameHub\GameHub.exe
