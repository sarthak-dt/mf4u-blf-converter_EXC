# Third-party software and licenses

DriveTech MF4U to BLF Converter contains the following open-source components (generated 21 Nov 2026).

## Included in the application (runtime)
| Package | Version | License | Project page |
|---|---|---|---|
| asammdf | 8.8.33 | GNU Lesser General Public License v3 or later (LGPLv3+) | https://github.com/danielhrisca/asammdf |
| attrs | 26.1.0 | MIT | https://www.attrs.org/en/stable/changelog.html |
| canmatrix | 1.2 | BSD License | http://github.com/ebroecker/canmatrix |
| chardet | 7.7.0 | 0BSD | https://github.com/chardet/chardet |
| click | 8.5.1 | BSD-3-Clause | https://github.com/pallets/click/ |
| deflate | 0.9.0 | MIT License | https://github.com/dcwatson/deflate |
| isal | 1.9.1 | PSF-2.0 | https://github.com/pycompression/python-isal |
| lxml | 6.1.3 | BSD-3-Clause | https://lxml.de/ |
| lz4 | 4.4.5 | BSD License | https://github.com/python-lz4/python-lz4 |
| numexpr | 2.14.2 | MIT | https://github.com/pydata/numexpr |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://numpy.org |
| pandas | 3.1.1 | BSD-3-Clause | https://pandas.pydata.org |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| psutil | 7.2.2 | BSD-3-Clause | https://github.com/giampaolo/psutil |
| python-can | 4.6.1 | GNU Lesser General Public License v3 (LGPL-3.0-only) | https://github.com/hardbyte/python-can |
| python-dateutil | 4.0.0 | BSD-3-Clause | https://github.com/dateutil/dateutil |
| typing-extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| tzdata | 2026.6 | Apache-2.0 | https://github.com/python/tzdata |
| wrapt | 1.17.3 | BSD-2-Clause | https://github.com/GrahamDumpleton/wrapt |
| zstd | 1.5.7.2 | BSD | https://github.com/sergey-dryabzhinsky/python-zstd |

## Build tools (used to create the .exe)
| Package | Version | License | Project page |
|---|---|---|---|
| altgraph | 0.17.5 | MIT License | https://altgraph.readthedocs.io |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| pefile | 2024.8.26 | see project |  |
| pyinstaller | 6.22.3 | GNU General Public License v2 (GPLv2) | https://pyinstaller.org |
| pyinstaller-hooks-contrib | 2026.10 | Apache Software License; GNU General Public License v2 (GPLv2) | https://github.com/pyinstaller/pyinstaller-hooks-contrib |
| pywin32-ctypes | 0.2.3 | see project |  |
| setuptools | 84.2.1 | see project |  |

## Notes for the legal / compliance review
- **python-can is LGPL-3.0-only** (same rules as asammdf below). It is used unmodified; the folder build keeps it
  as replaceable files in `_internal\can\`. Source: https://github.com/hardbyte/python-can (v4.6.1).
- **asammdf is LGPL-3.0-or-later.** It is bundled into the .exe. LGPL requires that the user can obtain the
  asammdf source and replace the library with a modified version. The **folder build (`build_exe_onedir.bat`)**
  keeps asammdf as separate, replaceable files and is the easier way to comply. Keep the asammdf source link
  above with the delivered software, and include this file.
- **PyInstaller is GPL-2.0 with a special exception** that allows the programs it creates to be distributed under
  any license. The exception covers the bootloader embedded in the .exe. Confirm with your legal team.
- All other runtime components are permissive licenses (BSD / MIT / Apache / PSF).
- This summary is not legal advice.
