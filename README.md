# DriveTech MF4U to BLF Converter

Converts the raw CAN / CAN FD frames of a `.mf4u` logger file into a Vector **BLF** file (CANalyzer / CANoe).
The file is read with [asammdf](https://github.com/danielhrisca/asammdf) and written with
[python-can](https://github.com/hardbyte/python-can). The original file is never modified.
Everything runs on your own PC - no internet connection, nothing is uploaded.

## For users (Windows)
1. Double-click **DriveTech_MF4U_to_BLF_Converter.exe**. The window opens full size.
2. Click **1. Select MF4U file...** and choose your file.
3. Click **2. Convert to BLF** and choose where to save the result.
4. The window shows frames in / frames out, CAN FD frames and buses. Every frame of the BLF is compared with the
   source before the file is saved ("OK - all frames match").
5. Click **3. View BLF frames** to see the frames (Time, Channel, ID, Type, Dir, DLC, Data), 1000 rows per page.
6. While converting, the button changes to **Cancel**. Click it to stop. If a file is damaged and uses too much memory,
   the app stops it automatically ("Stopped for safety") - the file is probably corrupted.

If Windows SmartScreen says "unknown publisher", click **More info -> Run anyway** (the exe is not code-signed yet).

## For the developer: build the .exe
Do this once on a Windows PC with **Python 3.12 (64-bit)** (tick *Add Python to PATH* when installing).

| Script | Result | Use when |
|---|---|---|
| `build_exe_onedir.bat` | Folder `dist\DriveTech_MF4U_to_BLF_Converter\` (zip it and send) | **Company PCs** - fewer antivirus warnings, easier license compliance |
| `build_exe.bat` | One file `dist\DriveTech_MF4U_to_BLF_Converter.exe` | Easy sharing |

Both scripts install only the exact, hash-verified packages from `requirements-lock.txt` / `requirements-build-lock.txt`,
embed the StellarAI (blue S) icon and Windows version information, and print the **SHA-256** of the exe at the end.
Without Python on your PC you can use the GitHub workflow instead: *Actions -> Build Windows EXE -> Run workflow*.

## Deploying in a company environment
1. Give IT/InfoSec: `SECURITY_REVIEW.md`, `VAPT_REPORT.md`, `sbom.cdx.json`, `THIRD_PARTY_LICENSES.md`, the source code and the exe's SHA-256.
2. Ask IT to **code-sign** the exe with the company certificate and/or allow-list the SHA-256 in antivirus/EDR.
3. Go through `tests\WINDOWS_ACCEPTANCE_CHECKLIST.md` on a Windows PC.
4. Distribute through an approved channel (software centre / internal share), not by email.
5. Before every new release run `pip-audit -r requirements-lock.txt` and rebuild if needed.

## Run from source / run the security tests (optional)
```
pip install -r requirements-lock.txt
python convert_app.py
python tests\vapt_tests.py
python -m unittest tests.test_accuracy -v
```

## Notes
- Only data that exists in the file is converted. Data lost from a truncated file cannot be recovered.
- Only open files from trusted sources (your own loggers).
- **What goes into the BLF:** raw CAN data, CAN FD, remote and error frames from all buses, with exact time stamps.
  BLF cannot store decoded signals (e.g. EngineRPM, A2L/XCP values): open the BLF in CANalyzer/CANoe with your DBC.
- A file that contains only decoded signals (no raw CAN frames) is refused with a clear message.
- LIN / FlexRay / Ethernet frames are not converted.
- Bus numbers: loggers that count from 1 keep their number (MDF bus 1 = CAN 1). Loggers that count from 0
  (e.g. Vector VN16xx: bus 0, 1) are shifted so every bus keeps its own channel (bus 0 = CAN 1, bus 1 = CAN 2).
  The result window shows the mapping.
- Files the logger did not finalize (power loss, card removed) are converted. Frames after a cut are not in
  the file and cannot be recovered.

## Folder
```
convert_app.py                 the application
assets\                        StellarAI logo: stellar_icon.svg (source, S mark only), stellar_logo.png (in-app), stellar.ico / stellar_icon.png (window, taskbar, exe)
version_info.txt               Windows file properties (company, product name)
build_exe_onedir.bat           build (folder)           build_exe.bat   build (single file)
requirements*.txt              pinned, hash-verified packages
.github\workflows\build.yml    optional GitHub build
tests\                         security test suite, samples, Windows checklist
SECURITY_REVIEW.md  VAPT_REPORT.md  sbom.cdx.json  THIRD_PARTY_LICENSES.md   approval package
```
