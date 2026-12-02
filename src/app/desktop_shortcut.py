"""A desktop shortcut to the station, made once by the program itself (Windows).

The installer offers one; stations installed earlier without it, or with the old icon, get it the
first time this version runs. The shortcut starts the launcher and takes its icon from the
program, so later updates change the icon too. A shortcut the pilot deleted is not made again.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

VERSION = 4
# The icon file the shortcut points at: a new name for each shortcut VERSION, so Windows cannot show the
# icon it keeps in its cache for the old path (the old glasses stayed on the desktop otherwise).
ICON_NAME = f'FPV-Uhyliant-icon-{VERSION}.ico'
NAME = 'FPV Uhyliant.lnk'
# The station's name for Windows (the same one the program gives its windows, see windows_icon.APP_ID):
# on the shortcuts it lets the taskbar group the running station with them and take its icon.
APP_ID = 'Uhilyant.FPVUhyliant.Station'

# Sets System.AppUserModel.ID on a shortcut (WScript.Shell cannot): IShellLink + IPropertyStore.
AUMID_CS = r"""
using System; using System.Runtime.InteropServices;
public static class FpvAumid {
  [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class CShellLink {}
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("0000010b-0000-0000-C000-000000000046")]
  interface IPersistFile { void GetClassID(out Guid c); [PreserveSig] int IsDirty();
    void Load([MarshalAs(UnmanagedType.LPWStr)] string f, uint m); void Save([MarshalAs(UnmanagedType.LPWStr)] string f, bool r);
    void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string f); void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string f); }
  [StructLayout(LayoutKind.Sequential, Pack=4)] struct PKEY { public Guid fmtid; public uint pid; }
  [StructLayout(LayoutKind.Explicit, Size=24)] struct PV { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr p; }
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
  interface IPropertyStore { void GetCount(out uint c); void GetAt(uint i, out PKEY k); void GetValue(ref PKEY k, out PV v);
    void SetValue(ref PKEY k, ref PV v); void Commit(); }
  public static void Set(string lnk, string id) {
    object link = new CShellLink();
    ((IPersistFile)link).Load(lnk, 2);
    PKEY key = new PKEY(); key.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"); key.pid = 5;
    PV v = new PV(); v.vt = 31; v.p = Marshal.StringToCoTaskMemUni(id);
    try { IPropertyStore ps = (IPropertyStore)link; ps.SetValue(ref key, ref v); ps.Commit();
          ((IPersistFile)link).Save(lnk, true); }
    finally { Marshal.FreeCoTaskMem(v.p); Marshal.ReleaseComObject(link); }
  }
}
"""

# 1) the desktop shortcut, made again; 2) on it, the Start menu shortcuts and the ones pinned to the
# taskbar that start the station: the fresh icon and the station's name for Windows; 3) Windows redraws
# its icons. Prints what it did (one JSON line) for the marker file.
SCRIPT = (
    "$ErrorActionPreference='Continue'; $out=@(); $sh=New-Object -ComObject WScript.Shell; "
    "$d=[Environment]::GetFolderPath('Desktop'); "
    "$s=$sh.CreateShortcut((Join-Path $d $env:FPV_LNK)); "
    "$s.TargetPath=$env:FPV_TARGET; $s.WorkingDirectory=$env:FPV_DIR; "
    "$s.IconLocation=$env:FPV_ICON + ',0'; $s.Description='FPV Uhyliant'; $s.Save(); "
    "$aumid=$true; try { Add-Type -TypeDefinition $env:FPV_AUMID_CS -ErrorAction Stop } catch { $aumid=$false; $out+='aumid code: '+$_ }; "
    "$dirs=@($d, [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('CommonPrograms'), "
    "(Join-Path $env:APPDATA 'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar')); "
    "$mine=@($env:FPV_TARGET.ToLower(), $env:FPV_PROGRAM.ToLower()); "
    "foreach ($dir in $dirs) { if (-not (Test-Path $dir)) { continue }; "
    "Get-ChildItem -Path $dir -Filter *.lnk -Recurse -ErrorAction SilentlyContinue | ForEach-Object { "
    "$f=$_.FullName; try { $l=$sh.CreateShortcut($f); if ($mine -notcontains ([string]$l.TargetPath).ToLower()) { return }; "
    "$l.IconLocation=$env:FPV_ICON + ',0'; $l.Save(); "
    "if ($aumid) { [FpvAumid]::Set($f, $env:FPV_APP_ID) }; $out+='ok: '+$f } catch { $out+='failed: '+$f+': '+$_ } } }; "
    "try { & ie4uinit.exe -show } catch {}; "
    "ConvertTo-Json -Compress @{aumid=$aumid; shortcuts=@($out)}"
)


def encoded(script: str) -> str:
    """PowerShell's -EncodedCommand form: no quoting problems with the C# code in the script."""
    import base64

    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


def icon_file(root: Path, program: Path) -> Path:
    """The icon for the shortcut: the program's .ico copied under a fresh name; the program itself
    when the .ico is not there."""
    source = program.parent / '_internal' / 'fpv-uhyliant.ico'
    target = root / ICON_NAME
    try:
        for old in root.glob('FPV-Uhyliant-icon-*.ico'):
            if old.name != ICON_NAME:
                old.unlink()
        if source.is_file():
            if not target.is_file() or target.read_bytes() != source.read_bytes():
                target.write_bytes(source.read_bytes())
            return target
    except OSError:
        pass
    return program


def ensure(install_root, marker, platform=None, run=subprocess.run):
    """Make the shortcut once per shortcut VERSION; returns True when it was made."""
    platform = platform or sys.platform
    if platform != 'win32' or not install_root:
        return False
    root = Path(install_root)
    launcher = root / 'FPV-Uhyliant-Launcher.exe'
    program = root / 'app' / 'current' / 'FPV-Uhyliant.exe'
    if not launcher.is_file() or not program.is_file():
        return False
    marker = Path(marker)
    try:
        if json.loads(marker.read_text(encoding='utf-8')).get('version', 0) >= VERSION:
            return False
    except (OSError, ValueError, AttributeError):
        pass
    icon = icon_file(root, program)
    env = dict(
        os.environ,
        FPV_LNK=NAME,
        FPV_TARGET=str(launcher),
        FPV_PROGRAM=str(program),
        FPV_DIR=str(root),
        FPV_ICON=str(icon),
        FPV_APP_ID=APP_ID,
        FPV_AUMID_CS=AUMID_CS,
    )
    try:
        result = run(
            ['powershell', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 0:
        return False
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(
            json.dumps({'version': VERSION, 'result': report(result)}, ensure_ascii=False), encoding='utf-8'
        )
    except OSError:
        pass
    return True


def report(result):
    """What the script said it did (its last JSON line), kept in the marker for diagnosis."""
    for line in reversed(str(getattr(result, 'stdout', '') or '').splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return None
