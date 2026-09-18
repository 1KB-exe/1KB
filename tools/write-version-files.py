#!/usr/bin/env python3
"""Generate Windows resource and manifest version inputs from VERSION."""
import re
import sys
from pathlib import Path

if len(sys.argv) != 5:
    raise SystemExit("usage: write-version-files.py VERSION version.inc runtime.manifest launcher.manifest")

version = Path(sys.argv[1]).read_text(encoding="ascii").strip()
if not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version):
    raise SystemExit("VERSION must be major.minor.patch")
major, minor, patch = version.split(".")
Path(sys.argv[2]).write_text(
    f'#define ONEKB_VERSION {major},{minor},{patch},0\n'
    f'#define ONEKB_VERSION_TEXT "{version}"\n',
    encoding="ascii",
)

def manifest(name, description):
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="{name}" version="{major}.{minor}.{patch}.0" processorArchitecture="x86" />
  <description>{description}</description>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false" /></requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application><supportedOS Id="{{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}}" /></application></compatibility>
</assembly>
'''

Path(sys.argv[3]).write_text(manifest("1KB.Runtime", "1KB.exe application launcher runtime"), encoding="utf-8")
Path(sys.argv[4]).write_text(manifest("1KB.ConventionalLauncher", "1KB.exe conventional application launcher"), encoding="utf-8")
