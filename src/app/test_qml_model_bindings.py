"""Every ``devicesModel.<name>`` used by QML must exist in the Qt meta-object.

Python tests call model methods directly, so a member missing from the Qt
meta-object (for example after PySide drops a subclass's members) only breaks
the real UI. This test reads the QML and checks the meta-object QML uses.
"""

import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_JS_MEMBERS = {"length", "toString", "valueOf", "connect", "disconnect"}


def _qml_members(model_name):
    names = set()
    # «_….qml» is a scene another test writes for itself, gone a moment later.
    for path in HERE.glob("[!_]*.qml"):
        for match in re.finditer(r"(?<![\w.])" + model_name + r"\.([A-Za-z_]\w*)", path.read_text(encoding="utf-8")):
            names.add(match.group(1))
    return names - _JS_MEMBERS


def _meta_names(meta):
    names = {meta.property(i).name() for i in range(meta.propertyCount())}
    for i in range(meta.methodCount()):
        names.add(meta.method(i).name().data().decode())
    return names


# QML context property name -> (module, class) as registered in main.py.
MODELS = {
    "station": ("backend", "Station"),
    "osdPresets": ("osd_presets", "OsdPresetsRuntime"),
    "fcOsd": ("osd_displayport", "DisplayPortScreen"),
    "account": ("account", "AccountRuntime"),
    "changelog": ("changelog", "Changelog"),
    "groupServer": ("group_runtime", "GroupRuntime"),
    "setupScreen": ("setup_screen", "SetupScreen"),
    "devicesModel": ("devices_routeaware", "Devices"),
    "videoRuntime": ("video", "VideoRuntime"),
    "secondaryVideoRuntime": ("video", "VideoRuntime"),
    "mspSerial": ("serial_telemetry", "MspSerialTransport"),
    "crsfSerial": ("serial_telemetry", "CrsfSerialTransport"),
    "videoWorkspaceRuntime": ("video", "VideoWorkspaceRuntime"),
    "streamWorkspace": ("stream_workspace", "StreamWorkspace"),
    "cameraCredentials": ("camera_credentials", "CameraCredentials"),
    "cameraPresets": ("camera_presets", "CameraPresets"),
    "cameraPresetExecutor": ("camera_preset_executor", "CameraPresetExecutor"),
    "linkDiagnostics": ("link_diagnostics", "LinkDiagnostics"),
    "stationBackup": ("station_backup", "StationBackup"),
    "dataTransfer": ("data_transfer", "DataTransfer"),
    "pairingRegistry": ("pairing", "PairingRegistry"),
    "mavlinkRuntime": ("mavlink_runtime", "MavlinkRuntime"),
    "telemetryRuntime": ("telemetry_provider", "TelemetryRouter"),
    "vehicleRuntime": ("vehicle", "VehicleRuntime"),
    "timelineRuntime": ("timeline_runtime", "TimelineRuntime"),
    "displayRuntime": ("display_runtime", "DisplayRuntime"),
    "updater": ("updater_engine", "Updater"),
    "diagnosticsRuntime": ("diagnostics_runtime", "DiagnosticsRuntime"),
    "controllerRuntime": ("controller_runtime", "ControllerRuntime"),
    "flightAlerts": ("flight_alerts_runtime", "FlightAlertsRuntime"),
    "dvrRuntime": ("dvr_runtime", "DvrRuntime"),
    "linkMonitor": ("link_monitor", "LinkMonitor"),
    "linkDoctor": ("link_doctor", "LinkDoctor"),
    "extraWindows": ("extra_windows", "ExtraWindowsRuntime"),
    "starlinkDish": ("starlink_runtime", "StarlinkRuntime"),
    "cameraFeatures": ("camera_features", "CameraFeaturesRuntime"),
    "blackBox": ("flight_log", "BlackBoxRuntime"),
    "videoLibrary": ("video_library", "VideoLibrary"),
    "linkTest": ("link_test", "LinkTestRuntime"),
    "mapMarks": ("map_marks", "MapMarksRuntime"),
    "windRuntime": ("wind", "WindRuntime"),
    "mapTiles": ("map_tiles", "MapTilesRuntime"),
    "fcLink": ("fc_link", "FcLinkRuntime"),
    "controllerActions": ("controller_actions", "ControllerActions"),
    "videoPresets": ("video_presets", "VideoPresetsRuntime"),
    "cameraFlash": ("camera_flash", "CameraFlash"),
    "connectionsRuntime": ("connections_runtime", "ConnectionsRuntime"),
}


class QmlModelBindingTests(unittest.TestCase):
    def test_every_model_member_used_by_qml_is_visible_to_qt(self):
        import importlib

        problems = []
        for name, (module_name, class_name) in sorted(MODELS.items()):
            cls = getattr(importlib.import_module(module_name), class_name)
            missing = sorted(_qml_members(name) - _meta_names(cls.staticMetaObject))
            if missing:
                problems.append(name + ": " + ", ".join(missing))
        self.assertEqual(problems, [], "QML uses members unknown to Qt")

    def test_devices_model_members_used_by_qml_are_visible_to_qt(self):
        import devices_routeaware as module

        meta = module.Devices.staticMetaObject
        missing = sorted(_qml_members("devicesModel") - _meta_names(meta))
        self.assertEqual(missing, [], "QML uses devicesModel members unknown to Qt: " + ", ".join(missing))

    def test_route_aware_signals_are_registered(self):
        import devices_routeaware as module

        meta = module.Devices.staticMetaObject
        for signature in ("manualChanged()", "scanStateChanged()", "firmwarePreparationRequested(QString)"):
            self.assertGreaterEqual(meta.indexOfSignal(signature), 0, signature)


class ExposedObjectsTests(unittest.TestCase):
    def test_qml_is_given_only_what_it_uses(self):
        # Audit S14: an object no screen reads is not put into QML.
        exposed = re.findall(r"\('(\w+)', rt\.", (HERE / "startup_context.py").read_text(encoding="utf-8"))
        qml = "\n".join(path.read_text(encoding="utf-8") for path in HERE.glob("[!_]*.qml"))
        for name in (
            "cameraCredentials",
            "cameraPresets",
            "cameraPresetExecutor",
            "pairingRegistry",
            "mavlinkRuntime",
            "mspSerial",
            "crsfSerial",
            "vehicleRuntime",
            "diagnosticsRuntime",
            "linkTest",
        ):
            self.assertNotIn(name, exposed)
            self.assertIsNone(re.search(r"\b" + name + r"\b", qml), name)


if __name__ == "__main__":
    unittest.main()
