#!/usr/bin/env python3
"""Takes out of the built station what it never loads (run after PyInstaller, on its output folder).

PyInstaller's Qt hooks pack every QML module of PySide6 with its libraries, the browser engine (150 MB)
included, and --collect-all takes every MAVLink dialect. The lists below name what the station does not
import; afterwards every library that stays is read, and one that still needs a removed library stops
the build.

    python tools/slim_package.py dist/FPV-Uhyliant
"""

import shutil
import sys
from fnmatch import fnmatch
from pathlib import Path

# Qt libraries (file name patterns, anywhere under PySide6).
QT_FILES = (
    "Qt6WebEngine*",
    "Qt6WebView*",
    "Qt6WebChannel*",
    "Qt6WebSockets*",
    "QtWebEngine*",
    "Qt6Pdf*",
    "Qt63D*",
    "Qt6Quick3D*",
    "Qt6Charts*",
    "Qt6DataVisualization*",
    "Qt6Graphs*",
    "Qt6Scxml*",
    "Qt6StateMachine*",
    "Qt6Sensors*",
    "Qt6RemoteObjects*",
    "Qt6TextToSpeech*",
    "Qt6Test.dll",
    "Qt6QuickTest*",
    "Qt6VirtualKeyboard*",
    "Qt6QuickTimeline*",
    "qtvirtualkeyboardplugin*",
    "qpdf.dll",
)
# Folders under PySide6.
QT_FOLDERS = (
    "qml/Qt3D",
    "qml/Qt5Compat",
    "qml/QtCharts",
    "qml/QtDataVisualization",
    "qml/QtGraphs",
    "qml/QtQuick3D",
    "qml/QtRemoteObjects",
    "qml/QtScxml",
    "qml/QtSensors",
    "qml/QtTest",
    "qml/QtTextToSpeech",
    "qml/QtWebChannel",
    "qml/QtWebEngine",
    "qml/QtWebSockets",
    "qml/QtWebView",
    "qml/QtQml/StateMachine",
    "qml/QtQuick/Pdf",
    "qml/QtQuick/Scene2D",
    "qml/QtQuick/Scene3D",
    "qml/QtQuick/Timeline",
    "qml/QtQuick/VirtualKeyboard",
    "resources",  # the browser engine's own files
    "translations/qtwebengine_locales",
    "plugins/qmltooling",  # the QML debugger and profiler
)
# The station speaks Ukrainian; English is Qt's fallback.
LANGUAGES = ("uk", "en")
# The one MAVLink dialect the station uses, and the ones it is built from.
DIALECTS = ("__init__", "ardupilotmega", "common", "standard", "minimal")


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def unused(internal: Path) -> list[Path]:
    """Every file and folder of the package's ``_internal`` that the station never loads."""
    qt = internal / "PySide6"
    found = [qt / name for name in QT_FOLDERS if (qt / name).exists()]
    for file in qt.rglob("*"):
        if not file.is_file() or any(folder in file.parents for folder in found):
            continue
        if any(fnmatch(file.name, pattern) for pattern in QT_FILES):
            found.append(file)
        elif file.suffix == ".qm" and file.stem.rsplit("_", 1)[-1] not in LANGUAGES:
            found.append(file)
    dialects = internal / "pymavlink" / "dialects"
    for file in dialects.rglob("*") if dialects.is_dir() else ():
        if file.is_file() and file.name.split(".")[0] not in DIALECTS:
            found.append(file)
    return found


def imported_libraries(binary: Path) -> set[str]:
    """The DLL names a Windows library asks for when it is loaded."""
    import pefile  # comes with PyInstaller on Windows

    pe = pefile.PE(str(binary), fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        return {entry.dll.decode("ascii", "replace").lower() for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])}
    finally:
        pe.close()


def broken(internal: Path, removed: set[str], imports=imported_libraries) -> list[str]:
    """What stays in the package and still needs a removed library."""
    problems = []
    for binary in internal.rglob("*"):
        if binary.suffix.lower() not in (".dll", ".pyd"):
            continue
        missing = imports(binary) & removed
        if missing:
            problems.append(f"{binary.relative_to(internal)} needs {', '.join(sorted(missing))}")
    return problems


def slim(package: Path, imports=imported_libraries) -> int:
    """Removes the unused parts of a built package and returns the bytes taken out."""
    internal = package / "_internal"
    if not (internal / "PySide6").is_dir():
        raise SystemExit(f"{package} is not a built station: no _internal/PySide6")
    targets = unused(internal)
    removed = set()
    freed = 0
    for target in targets:
        for file in [target] if target.is_file() else target.rglob("*"):
            if file.suffix.lower() == ".dll":
                removed.add(file.name.lower())
        freed += _size(target)
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    problems = broken(internal, removed, imports)
    if problems:
        raise SystemExit("Slimming broke the package:\n" + "\n".join(problems))
    return freed


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        raise SystemExit("usage: slim_package.py <built station folder>")
    package = Path(arguments[0])
    before = _size(package)
    freed = slim(package)
    print(f"Package: {before / 1e6:.0f} MB -> {(before - freed) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
