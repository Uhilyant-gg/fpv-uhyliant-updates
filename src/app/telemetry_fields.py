"""Telemetry for QML one value at a time, and a limit on how often the screen hears of new data.

Every QML binding that read ``telemetryRuntime.telemetry.<x>`` depended on the whole map: one new
number re-evaluated every binding of the flight screen. ``TelemetryFields`` has one property and one
signal per value, and a signal fires only when its value really changed, so a new roll angle
re-evaluates only what draws the horizon (owner, 2026-12-07, «Б»).
"""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal, Slot

NORMALIZED_FIELDS = (
    "connected",
    "armed",
    # When the controller said so (time.monotonic, stamped by the thread that read it): «Заборона арму» tells an answer
    # from before the pilot's ARM from one after it (camera_agent, arm_block).
    "armedAt",
    "armedSaid",  # the last word on ARM, also once it is old and ``armed`` says None
    "flightMode",
    "batteryVoltage",
    "current",
    "batteryRemaining",
    "consumedMah",
    # The percent is counted from the mAh (True), made from the voltage (False), not known (None): flight_time_left.
    "percentCounted",
    # MAVLink: [{batteryVoltage, voltageMost, batteryRemaining, cellCount, cellVoltage}] of the batteries whose figures are
    # not the ones above. Only for the low-battery warnings.
    "otherBatteries",
    "cellCount",
    "cellVoltage",
    "gpsFix",
    # Whether the flight controller has a GPS at all (its own sensor list), None unknown: gps_source.py tells a drone
    # without GPS from one waiting for a fix.
    "gpsPresent",
    # Whether it has a compass (magnetometer), None unknown: without one and without GPS its heading is only the
    # gyro turned from where it was switched on (osd_compass.compass_heading).
    "magPresent",
    "satellites",
    "hdop",
    "altitude",
    "relativeAltitude",
    "groundSpeed",
    "velocityNorth",
    "velocityEast",
    "velocityDown",
    "climb",
    "heading",
    "homeDistance",
    "homeBearing",
    "latitude",
    "longitude",
    "homeLatitude",
    "homeLongitude",
    "roll",
    "pitch",
    "yaw",
    # The controller's own wind estimate (ArduPilot WIND): degrees it blows FROM, m/s (the OSD compass).
    "windFromDeg",
    "windSpeed",
    "rssi",
    "rssiSource",  # whose it is: "MSP", "RC_CHANNELS" (the drone's receiver) or "RADIO_STATUS" (a telemetry radio)
    "rcReceiver",  # MAVLink SYS_STATUS: the controller has a radio receiver and it is healthy (None: not told)
    "rssiDbm",
    "linkQuality",
    "rcChannels",
    "rcReceived",  # ArduPilot: how many of them its own receiver gives (0 = they came over IP only); None: not told
    "rcHeld",  # MAVLink: the last real value of each channel since the controller's start (0 = none): arm_block.stands
    "rcChannelsAt",  # when they came (time.monotonic): is it a new answer (stick_axes)
    # {low, high} of every channel since the motors were off, None = not seen by this station (armed_changes.SinceArmed).
    "rcSinceArmed",
    # The controller's own battery warnings (its configuration, flight_alerts.fc_thresholds).
    "fcWarnCellVoltage",
    "fcLowVolt",
    "fcLowMah",
    "fcCapacityMah",
    # Which radio switch is the controller's ARM / a flight mode (fc_switches): the «Пульт» never takes those.
    "fcSwitches",
    # True: that list is the whole of it (or the controller has no such list); False: still being asked for.
    "fcSwitchesKnown",
    # True: every switch that arms this drone is in that list. False: ARM is missing there or may also follow another mode
    # (Betaflight's linked modes), or the list is not read whole yet. None: the controller names no switches (arm_block).
    "fcArmNamed",
    # ArduPilot: channels (0-based) without a function that may be a tuning knob all the same (ardupilot_unnamed).
    "fcUnnamed",
    # Would the controller notice that the control frames stopped (fc_failsafe): "ok", what is wrong, None = not read yet.
    "fcFailsafe",
    # ArduPilot ARMING_RUDDER (0 off / 1 arm / 2 arm+disarm by the rudder stick) as it went by: «Заборона арму» holds only
    # the ARM switch, so this one is named in «Готовність до зльоту» (audit 2.1.37).
    "armingRudder",
    # {channel, reversed} of the stick that arms (ARMING_RUDDER ≥ 1): «Заборона арму» holds it too (fc_switches).
    "rudderArm",
    # ArduPilot RCMAP_YAW, 0-based: which of rcChannels is the yaw (stick_axes). None = not read.
    "fcYawChannel",
    "health",
    "ages",
    "freshness",
    "link",
)
FIELDS = NORMALIZED_FIELDS + ("provider",)

# The screen hears of new flight-controller data at most this often (20 times a second).
PUBLISH_INTERVAL_MS = 50


def _same(a, b):
    if a is b:
        return True
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        return False
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    try:
        return bool(a == b)
    except Exception:
        return False


def _make_fields_class():
    members = {}
    for name in FIELDS:
        signal = Signal()
        members[name + "Changed"] = signal

        def getter(self, _name=name):
            return self._values.get(_name)

        members[name] = Property("QVariant", getter, notify=signal)

    # For a binding that reads many values (the OSD's list of tiles): while ``telling()`` it keeps what it has and reads
    # ``told``, whose signal comes once after the last value. A binding none of these values touches hears nothing.
    members["toldChanged"] = told_changed = Signal()
    members["told"] = Property(int, lambda self: self._told, notify=told_changed)

    @Slot(result=bool)
    def telling(self):
        return self._telling

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        self._values = {}
        self._telling = False
        self._told = 0

    def update(self, values):
        """Take a whole telemetry snapshot; each changed value tells its own bindings, nothing else."""
        changed = []
        for name in FIELDS:
            value = values.get(name)
            if name not in self._values or not _same(self._values[name], value):
                if name not in self._values and value is None:
                    self._values[name] = None
                    continue
                self._values[name] = value
                changed.append(name)
        # Asked again from inside (a slot that updates): only the outer call says the end.
        outermost = len(changed) > 1 and not self._telling
        if outermost:
            self._telling = True
        try:
            for name in changed:
                getattr(self, name + "Changed").emit()
        finally:
            if outermost:
                self._telling = False
                self._told += 1
                self.toldChanged.emit()
        return changed

    def snapshot(self):
        return {name: self._values.get(name) for name in FIELDS}

    members.update({"__init__": __init__, "update": update, "telling": telling, "snapshot": snapshot})
    return type("TelemetryFields", (QObject,), members)


TelemetryFields = _make_fields_class()


class Throttle(QObject):
    """Calls ``callback`` at once, then at most once per ``interval_ms`` while asked more often.

    Without a running Qt application (plain unit tests) it calls straight away.
    """

    def __init__(self, callback, interval_ms=PUBLISH_INTERVAL_MS, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self._callback = callback
        self._interval = interval_ms / 1000
        self._clock = clock
        self._last = -1e9
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fire)

    def request(self):
        if QCoreApplication.instance() is None:
            self._fire()
            return
        if self._timer.isActive():
            return
        wait = self._interval - (self._clock() - self._last)
        if wait <= 0:
            self._fire()
        else:
            self._timer.start(max(1, int(wait * 1000)))

    def flush(self):
        self._timer.stop()
        self._fire()

    def _fire(self):
        self._last = self._clock()
        self._callback()
