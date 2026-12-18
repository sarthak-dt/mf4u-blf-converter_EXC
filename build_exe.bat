@echo off
REM Builds a SINGLE-FILE DriveTech_MF4U_to_BLF_Converter.exe (easy to send). Use Python 3.12 (64-bit).
cd /d "%~dp0"
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
REM --require-hashes: only the exact, hash-verified package files are installed.
pip install --require-hashes -r requirements-lock.txt -r requirements-build-lock.txt || goto :fail
pyinstaller --onefile --noconfirm --clean --windowed --name DriveTech_MF4U_to_BLF_Converter --icon assets\stellar.ico --add-data "assets;assets" --version-file version_info.txt --collect-all asammdf --add-data "THIRD_PARTY_LICENSES.md;." convert_app.py || goto :fail
echo.
echo SHA-256 of your exe (give this to IT/security for verification):
certutil -hashfile dist\DriveTech_MF4U_to_BLF_Converter.exe SHA256
echo Done. Your program is here: dist\DriveTech_MF4U_to_BLF_Converter.exe
pause
exit /b 0
:fail
echo BUILD FAILED - copy the red error lines above and ask for help.
pause
exit /b 1
