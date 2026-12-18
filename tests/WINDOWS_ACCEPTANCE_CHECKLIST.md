# Windows acceptance checklist (do this on a real Windows PC after building)

| # | Check | Expected | OK? |
|---|---|---|---|
| 1 | Build with `build_exe_onedir.bat` (Python 3.12, 64-bit) | `DriveTech_MF4U_to_BLF_Converter.exe` created, SHA-256 printed | |
| 2 | Right-click the exe -> Properties -> Details | Company "DriveTech Intelligence", product name shown | |
| 3 | Exe file icon in Explorer | StellarAI blue S logo | |
| 4 | Start the app | Opens **full size**; title bar "DriveTech MF4U to BLF Converter"; logo in title bar and taskbar | |
| 5 | Select a real `.mf4u` file with CAN frames, Convert, choose output | Result "Done", "OK - all frames match" | |
| 5b | Open the .blf in CANalyzer/CANoe with the DBC | Frames, channels and decoded signals look correct | |
| 6 | Open the new .mf4 in your normal MDF tool | Opens, channels present | |
| 7 | Convert, then click **Cancel** | Stops, "Cancelled", no output file | |
| 8 | Select `tests\samples\hang_sample.mf4u` and Convert | Stopped automatically with "Stopped for safety" within about 10-30 s; PC stays responsive | |
| 9 | Select a text file renamed to .mf4u | Red "Conversion failed" message | |
| 10 | Antivirus / EDR | No detection. If flagged, use the folder build and ask IT to allow-list the SHA-256 | |
| 11 | Un-maximize the window | Returns to the small v1 size, content still visible | |
