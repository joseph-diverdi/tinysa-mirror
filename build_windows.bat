@echo off
rem ------------------------------
rem Builds dist\tinySA-Mirror.exe (single file, no console window).
rem Run from a Command Prompt on Windows:   build_windows.bat
rem ------------------------------
cd /d "%~dp0"
py -m pip install --upgrade -r requirements.txt pyinstaller || exit /b 1
py -m PyInstaller --noconfirm --clean --onefile --windowed --name tinySA-Mirror tinysa_mirror.py || exit /b 1
echo Done: dist\tinySA-Mirror.exe
rem ------------------------------
