@echo off
REM Builds a FOLDER version (dist\DriveTech_MF4U_to_BLF_Converter\DriveTech_MF4U_to_BLF_Converter.exe).
REM Recommended for corporate PCs: it does not unpack itself into %TEMP% at every start,
REM so antivirus / EDR tools flag it far less often than the single-file version.
cd /d "%~dp0"
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install --require-hashes -r requirements-lock.txt -r requirements-build-lock.txt || goto :fail
pyinstaller --onedir --noconfirm --clean --windowed --name DriveTech_MF4U_to_BLF_Converter --icon assets\stellar.ico --add-data "assets;assets" --version-file version_info.txt --collect-all asammdf --add-data "THIRD_PARTY_LICENSES.md;." convert_app.py || goto :fail
echo.
echo SHA-256 of the exe:
certutil -hashfile dist\DriveTech_MF4U_to_BLF_Converter\DriveTech_MF4U_to_BLF_Converter.exe SHA256
echo Done. Send the whole folder dist\DriveTech_MF4U_to_BLF_Converter (zip it).
pause
exit /b 0
:fail
echo BUILD FAILED - copy the red error lines above and ask for help.
pause
exit /b 1
