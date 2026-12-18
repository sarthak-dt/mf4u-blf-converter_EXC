# VAPT-style Test Report - DriveTech MF4U to MF4 Converter (v5)

> **Note:** this report was written for the MF4U to MF4 version. The BLF version reuses the same design and is covered by `tests/vapt_tests.py` (20 tests: all passed on Linux, 18 Dec 2026). Re-run the review before release.

Date: 21 Nov 2026. Tester: developer-side internal assessment (not an independent third-party certification).
Target: `convert_app.py` + packaged application. Re-run yourself: `python tests\vapt_tests.py`.

## Scope and attack surface
| Surface | Assessed? |
|---|---|
| Input file parsing (hostile / corrupted MDF files) | Yes - fuzzing + crafted files |
| File paths and names (unicode, long, symlink, missing, overwrite) | Yes |
| Resource exhaustion (CPU, memory, disk) | Yes |
| Network / command execution | Yes - audit hook + source review |
| Secrets / credentials in code | Yes |
| Third-party dependencies (CVE, versions, hashes, licenses) | Yes |
| UI behaviour (cancel, double-click, missing icon, errors) | Yes |
| Packaged application (PyInstaller bundle) | Yes - on Linux, see limits |
| Windows exe behaviour, antivirus/EDR, SmartScreen | **No** - must be done on Windows |

## Results (automated suite: 18 tests, 18 passed)
| ID | Test | Result |
|---|---|---|
| V1 | Fuzz 44 hostile files (truncated, bit-flipped, random, zero-filled, fake headers, wrong file types) | Pass - 39 clean errors, 5 converted, no crash, no leftover files |
| V1b | Hanging / memory-eating input is stoppable | Pass - see V8, V10 |
| V2a | Unicode and spaces in paths | Pass |
| V2b | Path ~220 characters | Pass |
| V2c | Output is a symlink to the input | Pass - blocked, input unchanged |
| V2d | Input deleted after selection | Pass - clean error |
| V2e | Output folder does not exist | Pass - clean error |
| V2f | Existing output file | Pass - replaced atomically with a valid file |
| V2g | Input file integrity after all tests | Pass - unchanged |
| V2h | Disk full (simulated) | Pass - clean error, no output |
| V3 | Network / program execution during conversion (Python audit hook) | Pass - none |
| V4 | Dangerous constructs in source (eval, exec, pickle, shell, sockets, URLs, ctypes) | Pass - none |
| V5 | Hard-coded secrets | Pass - none |
| V6 | Icon files missing | Pass - app still starts |
| V7 | Rapid double-click on Convert | Pass - no second process |
| V8 | Cancel during conversion of a corrupted file | Pass - process killed, UI usable, no leftovers |
| V9 | Normal conversion through the UI | Pass - counts match |
| V10 | Corrupted file that consumes memory without limit | Pass - stopped automatically after ~9 s at the 1 GB test limit |

## Key finding
`tests/samples/hang_sample.mf4u` (3.7 KB, a valid file with random bytes changed) sends the parser into an endless loop with
memory growing about 100 MB/s. Before the fix this could freeze or crash the user's PC. It is now stopped by the memory guard
(default limit: 8x file size, at least 2 GB, at most 60 % of RAM) or by the Cancel button. See `SECURITY_REVIEW.md` finding 1.

## Other scans
- bandit: 0 issues. pyflakes: clean.
- pip-audit: no known vulnerabilities (all 24 locked packages incl. build tools).
- Hash verification: all 24 packages match the Windows wheels (`pip download --require-hashes --platform win_amd64`).
- SBOM: 17 runtime components, matches the lock file.
- Packaging test: a PyInstaller bundle built with the same options (onefile, windowed, icon files bundled, asammdf collected)
  was started and converted a file successfully, including the child process and the icon lookup inside the bundle.

## Limits of this assessment (please read)
1. Tests ran on Linux (virtual display). Not verified on Windows 10/11: the .exe itself, full-size window start, taskbar icon,
   antivirus/EDR reaction, SmartScreen. Use `tests/WINDOWS_ACCEPTANCE_CHECKLIST.md`.
2. Only a generated sample file and corrupted variants were used. **No real logger `.mf4u` file was tested.**
3. Fuzzing was small (44 files per run). It found one serious case; more fuzzing may find more. Treat input files as trusted-source only.
4. A crafted file against an unknown asammdf bug cannot be excluded.
5. If the client requires a certified VAPT report (for example from an externally empanelled auditor), an independent audit is still needed;
   this report and `sbom.cdx.json` can be given to that auditor as input.
