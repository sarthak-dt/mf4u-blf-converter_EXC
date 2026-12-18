# Security Review - DriveTech MF4U to MF4 Converter (v5)

> **Note:** this report was written for the MF4U to MF4 version. The BLF version reuses the same design and is covered by `tests/vapt_tests.py` (20 tests: all passed on Linux, 18 Dec 2026). Re-run the review before release.

Date: 21 Nov 2026. Scope: `convert_app.py`, its dependencies and the build process.
Method: static analysis (bandit, pyflakes), dependency CVE scan (pip-audit), license scan, automated VAPT-style tests
(see `VAPT_REPORT.md`), hostile-file fuzzing, packaging test, manual code review.
This is a developer-side assessment. It is **not** a certified third-party audit.

## Application summary
- Offline desktop tool: no network access, no telemetry, no server, no login, no stored secrets.
- Reads one user-selected file and writes one new file. The input file is never modified.
- Runs with the rights of the logged-in user. No administrator rights needed.
- File parsing happens in a separate, killable process with a memory limit.

## Findings and status
| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | **A 3.7 KB corrupted file made the MDF parser use 100 % CPU and unlimited memory** (577 MB at 5 s, 3.8 GB at 45 s) - denial of service against the user's PC | Medium-High | **Fixed** - converter runs in a separate process; an automatic **memory guard** stops it (limit = 8x file size, min 2 GB, max 60 % of RAM); the Convert button also becomes **Cancel** |
| 2 | Worker thread updated the window directly (not thread-safe, result could never show / UI freeze) | Medium (reliability) | **Fixed** - result handled in the UI thread via a queue |
| 3 | Failed conversion could leave a half-written .mf4 | Low | **Fixed** - temp file, verification, then atomic rename; temp file removed on failure/cancel |
| 4 | Unpinned dependencies (`>=`) allow a different or malicious package version to be installed later (supply chain) | Medium | **Fixed** - exact versions + SHA-256 hashes (`requirements-lock.txt`); build uses `--require-hashes` |
| 5 | Output equal to input (including via symlink) could destroy the input | Medium | **Fixed** - blocked by `samefile` check |
| 6 | No free-disk-space check | Low | **Fixed** |
| 7 | Unhandled UI exceptions failed silently | Low | **Fixed** - shown in an error dialog |
| 8 | bandit B110 (silent `except: pass`) on icon loading | Low | **Fixed** - error is stored, app still starts without icon |
| 9 | Exe is not code-signed (Windows SmartScreen shows "unknown publisher") | Info | **Open** - needs a company code-signing certificate |
| 10 | `--onefile` exe unpacks into `%TEMP%` at every start; often flagged by antivirus/EDR | Info | **Mitigation** - use `build_exe_onedir.bat` |
| 11 | asammdf is LGPL-3.0 and is bundled in the exe | Compliance | **Open** - see `THIRD_PARTY_LICENSES.md`; folder build recommended; legal review |

## Remaining risk (cannot be removed by code)
- The MDF parser (asammdf, pure Python) processes the file. Only convert files from trusted sources. A new, unknown
  parser bug triggered by a crafted file cannot be ruled out. Impact is limited by process isolation, the memory guard and Cancel.
- The exe contains Python, numpy, pandas, lxml and others. Rebuild when security updates appear (`pip-audit -r requirements-lock.txt`).

## Dependency audit - 21 Nov 2026
`pip-audit` on `requirements-lock.txt` (17 packages) and `requirements-build-lock.txt` (7 packages): **no known vulnerabilities**.
A forced upgrade (`uv pip compile --upgrade`) changed nothing - every package is already the newest allowed version.
All 24 pinned packages were hash-verified against the real Windows (win_amd64, Python 3.12) files.

| Package | Pinned | Note |
|---|---|---|
| asammdf | 8.8.33 | latest |
| numpy 2.5.5, pandas 3.1.1, lxml 6.1.3, psutil 7.2.2 | pinned | latest |
| numexpr, lz4, isal, zstd, deflate, python-dateutil, tzdata, typing-extensions, attrs, click, chardet | pinned | latest |
| pyinstaller 6.22.3 (+ helpers, build only) | pinned | latest |
| canmatrix | 1.2 | 1.3.3 exists, but asammdf 8.8.33 requires exactly 1.2; no known vulnerability in 1.2 |

## Files for the approval package
`SECURITY_REVIEW.md`, `VAPT_REPORT.md`, `sbom.cdx.json` (software bill of materials), `THIRD_PARTY_LICENSES.md`,
`requirements-lock.txt`, `requirements-build-lock.txt`, source code, and the SHA-256 of the final exe (printed by the build script).
