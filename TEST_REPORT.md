# Test and Pentest Report: DriveTech MF4U to BLF Converter

| | |
|---|---|
| Date | 2026-12-21 |
| Code version | `main`, commit `9879767` |
| Scope | `convert_app.py`, `tests/`, `.github/workflows/build.yml`, lock files, the built `.exe` |
| Test platform | Linux (Ubuntu, kernel 6.8), Python 3.10, asammdf 8.8.x, python-can 4.6.1 |
| Client files | Read in place from the local Downloads folder. None were copied into the repo, uploaded or sent anywhere. |

This report lists only what was actually run. Section 7 lists what was not tested.

## 1. Summary

| ID | Finding | Severity | Status |
|---|---|---|---|
| F1 | Wrong bus numbers: loggers that count buses from 0 had bus 0 and bus 1 merged into CAN 1 | **High** | Fixed |
| F2 | The temp file had a fixed, predictable name (`<output>.partial.blf`). A planted symlink there got the victim file overwritten, and a user's own file with that name was overwritten and then deleted | **Medium** | Fixed |
| F3 | Partial conversion reported as plain success: a cut-off (unfinalized) logger file showed "OK - all frames match" with no warning | **Medium** | Accepted: the app detects unfinalized files, but the on-screen note is hidden by product decision (2026-12-23) |
| F4 | No check that the number of frames read equals the number of frames the file declares | Low | Fixed (hardening) |
| F5 | The self-verification uses the same reader for source and output, so it cannot catch mapping errors such as F1 | Low | Mitigated: new independent BLF reader test |
| F6 | The released `.exe` is not code-signed | Low | Open (company certificate needed) |
| F7 | The `.exe` contains the app as Python bytecode, which can be decompiled. "No source code" is not IP protection | Info | Open (accepted risk) |
| F8 | The released zip holds a one-file exe, while the GitHub workflow builds a folder (onedir). The build source is unclear | Info | Open |
| F9 | The previously released `.exe` was built before F1 to F4 were fixed | High (for the release) | Fix pushed to `main`; **rebuild and re-sign the exe before release** |

Test totals after the fixes:
- `tests/test_accuracy.py` (new): 21 tests, **21 passed** (run with the real files enabled)
- `tests/vapt_tests.py`: 20 tests, **20 passed**

Before the fixes, the new suite had **5 failures**: F1 (2 tests), F2 (2 tests) and F3 (1 test).

## 2. Static analysis and dependency scan

| Tool | Command (short) | Result |
|---|---|---|
| semgrep 1.190.0 | `--config p/python p/security-audit p/secrets --metrics=off` | 237 rules, **0 findings** (run before and after the fixes) |
| bandit | `-r convert_app.py tests` | 0 High, 0 Medium, 8 Low. See below. |
| pip-audit | `--no-deps -r requirements-lock.txt` (20 packages) | **No known vulnerabilities** |
| pip-audit | `--no-deps -r requirements-build-lock.txt` (7 packages) | **No known vulnerabilities** |
| detect-secrets | `scan --all-files` (whole working tree) | **0 secrets** |
| git history grep | private keys, `password=`, `api_key=`, GitHub tokens over `git log -p --all` | 0 hits (1 commit) |
| Banned-construct grep (VAPT V4) | `eval(`, `exec(`, `pickle`, `subprocess`, `socket`, URLs, `ctypes`, ... in `convert_app.py` | none |

The bandit Low findings are all accepted:
- B311 (`random`) and B404/B603 (`subprocess`) are in the test code only: fuzz-data generation, and running the converter in a child process.
- B110 (`try/except/pass`) is in `convert_app.py`, in the best-effort temp-file cleanup, where ignoring the error is intended.

pip-audit queries the public vulnerability database with package names and versions only. No project data is sent.

## 3. Conversion accuracy (independent decoder)

`tests/blf_reference_reader.py` is a new BLF parser written with only `struct` and `zlib`. It does **not** use python-can, which the app uses to write the BLF. It decodes the following object types: `CAN_MESSAGE`, `CAN_MESSAGE2`, `CAN_FD_MESSAGE`, `CAN_FD_MESSAGE_64`, `CAN_ERROR_EXT` and `LOG_CONTAINER`.

The synthetic MDF files are built in the test with known frames (the ground truth). Every BLF frame is compared field by field: bus, ID, extended flag, remote, error, FD, BRS, ESI, Tx/Rx, DLC, data bytes, and time (±2 µs).

| Test | Result |
|---|---|
| 3,000 mixed frames: CAN, CAN FD (0 to 64 bytes), remote, error, 11/29-bit, Rx/Tx | Pass |
| Bus numbers 1, 2, 3, 4, 5, 8, 9, 15, 16, 17, 32, 64, 128, 255: each kept as the same CAN channel | Pass |
| Bus 0 and bus 1 in one file must become CAN 1 and CAN 2 | **Failed before the fix (F1)**, passes now |
| No `BusChannel` field: defaults to CAN 1 | Pass |
| Extended-ID flag carried in ID bit 31 | Pass |
| Absolute start time in the BLF equals the MDF start time plus the first frame time (±1 ms, the BLF header precision) | Pass |
| Real file `D1F9.mf4u` (unfinalized, VN1630, 384,838 frames) against the independent reader, including the raw MDF bus number vs the BLF channel | **Failed before the fix (F1)**, passes now |
| Real file `339_new_tata_..._153303.mf4` (2,395 frames, 1,198 FD) | Pass |

## 4. Bad input, paths, temp files and UI

| Area | Test | Result |
|---|---|---|
| Empty | MDF with no groups: clean error, no output | Pass |
| Empty | 0-byte file: clean error, folder unchanged | Pass |
| Corrupted | Finalized file cut at 30, 60, 90 and 99%: error, no output, no temp | Pass |
| Corrupted | Unfinalized `D1F9.mf4u` cut at 10, 50 and 90%: converted the readable part and said "OK" with no warning | **F3**: detected in code (`convert_file` result); note not shown on screen by product decision |
| Fuzzing | 40 bit-flipped copies of `can_sample.mf4u`: 13 converted (output parses, in = out), 27 clean errors, 0 crashes, 0 leftovers | Pass |
| Fuzzing | VAPT V1: 44 hostile files (truncated, random, zero-filled, PE/ZIP headers, ...): no crash, no leftover | Pass |
| Paths | Output is a folder, output equals input, output is a hardlink or symlink to the input | Pass (blocked, input unchanged) |
| Paths | Read-only output folder, missing output folder, input deleted after selection | Pass (clean error) |
| Paths | Unicode and spaces in the path, ~220-character path | Pass |
| Paths | Disk full (simulated) | Pass |
| Symlink attack | Plant a symlink at `out.partial.blf` pointing to a victim file, then convert | **F2**: the victim was overwritten with BLF data. Now passes. |
| Temp files | A user file named `out.partial.blf` existed before converting | **F2**: it was overwritten and deleted. Now untouched. |
| Temp files | Exception in the middle of writing, and a forced verification mismatch: nothing left, nothing saved | Pass |
| Temp files | Converter process killed while writing (Cancel / memory guard): the UI cleanup removes the temp file | Pass |
| UI (VAPT V6 to V10) | Missing icons, double-click, Cancel, normal conversion with the result check, memory guard on a 30 MB limit | Pass |
| UI | Result window shows the per-type table, and the bus mapping ("MDF bus 0 -> CAN 1") | Checked by rendering the `D1F9.mf4u` result |
| Isolation (VAPT V3) | Audit hook: no socket, no process start during conversion | Pass |

## 5. Fixes made (in `convert_app.py`)

1. **F1, bus numbers.** New `bus_base()` reads only the `BusChannel` field, in chunks, once per file.
   - If any frame uses bus 0, the file is treated as 0-based: bus *n* becomes CAN *n+1*.
   - Otherwise bus *n* becomes CAN *n*.
   - Buses are never merged, and the mapping is shown in the result window.
2. **F2, temp file.** The temp file is now created with `tempfile.mkstemp()` in the output folder.
   - It is a random, exclusively created name (`.<output>.XXXX.partial`), so it never follows a symlink and never touches an existing file.
   - The worker sends the temp file's name to the UI, so Cancel and the memory guard delete exactly that file.
3. **F3, unfinalized input.** The app detects the `UnFinMF` header and returns it in the conversion result. The on-screen note was later hidden on request, so the user is not warned.
4. **F4, frame count.** If fewer frames are read than the file declares, the conversion fails with "file is damaged".
5. README updated (bus mapping). New test files: `tests/test_accuracy.py` and `tests/blf_reference_reader.py`.

Run the tests with:
```
python tests/vapt_tests.py
python -m unittest tests.test_accuracy -v
# optional, with real logger files (read only):
MF4U_REAL_FILES="/path/a.mf4u:/path/b.mf4" python -m unittest tests.test_accuracy -v
```

## 6. Exe security (static check of the released zip)

File checked: `MF4U_BLF_Converter.zip` (43.9 MB) from the local Downloads folder. It was extracted to a scratch folder and **not executed**.

| Check | Result |
|---|---|
| Content | One file only: `DriveTech_MF4U_to_BLF_Converter.exe` (one-file PyInstaller build). No source `.py`, no tests, no sample or client data, no `.git` |
| SHA-256 | `12f86d610c7ea8879c9a83af727719a6dc1aa1cab35bee5112cb2f436854897f` |
| ASLR / high-entropy ASLR / DEP / CFG | All enabled |
| UAC level | `asInvoker` (no admin rights requested) |
| Version info | DriveTech Intelligence, 1.0.0.0, correct names |
| Authenticode signature | **None (F6)** |
| Secrets in binary | None found (`password`, private-key markers) |
| App code | Present as bytecode (`convert_app`), which can be decompiled (**F7**) |
| Built from fixed code | **No (F9).** Rebuild with the GitHub workflow on this branch after merging |

## 7. Not tested

- **Windows runtime.** The exe was not run on Windows. Not tested on Windows: the native file dialog, path handling (drive letters, UNC paths, 260-character limit), `os.replace` while antivirus or the viewer holds the file, SmartScreen, and Defender scanning. Use `tests/WINDOWS_ACCEPTANCE_CHECKLIST.md`.
- **Opening the BLF in Vector CANalyzer/CANoe.** Not available here. Accuracy was checked with the independent reader instead.
- **Real multi-bus logger files.** No real file with 2 or more buses was available. Multi-bus mapping was tested with synthetic files only, and the real files have 1 bus each.
- **Real unfinalized files other than `D1F9.mf4u`**, and LIN, FlexRay and Ethernet (not supported, ignored by design).
- **Files larger than 1 GB** in this run. A 1 GB test was done earlier (13.5 M frames, passed, peak RAM 1.3 GB). RAM growth from asammdf memory-mapping is still a known limit for files of 5 GB and more.
- **Fuzzing depth.** Random bit flips only (84 cases in total). No coverage-guided fuzzing (e.g. Atheris).
- **Temp file if the whole app is killed** (Task Manager / power loss) during conversion. A hidden `.…partial` file can remain. It is not dangerous, but it is not cleaned up automatically.
- **Origin of the sample files.** The files in `tests/samples/` carry the asammdf 8.8 writer ID, so they were generated. Confirm that none was derived from client data before sharing the repo.
- **Dynamic analysis** of the exe (sandbox, Sysmon) and a scan of the exe's bundled DLLs for vulnerabilities.
