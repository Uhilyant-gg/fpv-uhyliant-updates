import pytest
from slim_package import slim


def _package(tmp_path):
    internal = tmp_path / "_internal"
    for name in (
        "PySide6/Qt6WebEngineCore.dll",
        "PySide6/Qt6Quick.dll",
        "PySide6/Qt6Location.dll",
        "PySide6/qml/QtWebEngine/qmldir",
        "PySide6/qml/QtQuick/Dialogs/qmldir",
        "PySide6/translations/qtbase_de.qm",
        "PySide6/translations/qtbase_uk.qm",
        "pymavlink/dialects/v20/ardupilotmega.py",
        "pymavlink/dialects/v20/all.py",
    ):
        file = internal / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"x")
    return tmp_path


def _left(package):
    return {f.relative_to(package / "_internal").as_posix() for f in package.rglob("*") if f.is_file()}


def test_only_what_the_station_never_loads_is_removed(tmp_path):
    package = _package(tmp_path)
    assert slim(package, imports=lambda binary: set()) == 4
    assert _left(package) == {
        "PySide6/Qt6Quick.dll",
        "PySide6/Qt6Location.dll",
        "PySide6/qml/QtQuick/Dialogs/qmldir",
        "PySide6/translations/qtbase_uk.qm",
        "pymavlink/dialects/v20/ardupilotmega.py",
    }


def test_a_library_that_still_needs_a_removed_one_stops_the_build(tmp_path):
    needs = lambda binary: {"qt6webenginecore.dll"} if binary.name == "Qt6Quick.dll" else set()
    with pytest.raises(SystemExit, match="Qt6Quick.dll needs qt6webenginecore.dll"):
        slim(_package(tmp_path), imports=needs)


def test_a_folder_that_is_not_a_built_station_is_refused(tmp_path):
    with pytest.raises(SystemExit):
        slim(tmp_path)
