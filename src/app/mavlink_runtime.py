import app_paths
import json
import math
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from PySide6.QtCore import QCoreApplication, QObject, Property, QThread, QTimer, Signal, Slot
from pymavlink import mavutil

import job_faults

from app_paths import ACCOUNT_DATA as DATA  # noqa: E402
import fc_failsafe  # noqa: E402
from arm_block import RC_HELD_S, stands
from armed_changes import ArmedChanges, SinceArmed  # noqa: E402
from fc_switches import (  # noqa: E402
    ardupilot_rudder,
    ardupilot_switches,
    ardupilot_arm_known,
    ardupilot_switches_known,
    ardupilot_unnamed,
    is_switch_param,
)
from fc_advice import QUIET_ADVICE, QUIET_AFTER_S  # noqa: E402
from flight_alerts import battery_cell_volts  # noqa: E402
from ground_height import GroundHeight  # noqa: E402

# This PC only (audit 2026-12-15, B11): the station's own bridge (fc_link) sends the drone's MAVLink to 127.0.0.1:14550;
# listening on every interface let anyone on the LAN / Starlink side feed the OSD fake telemetry.
DEFAULT_ENDPOINT = "udpin:127.0.0.1:14550"
OLD_DEFAULTS = ("udpin:0.0.0.0:14550",)  # a setting saved by an older build is moved to this PC only
HEARTBEAT_TIMEOUT = 3.0
HEARTBEAT_FRESH_S = 3.0  # «armed» older than this is not known: the height is then never held at 0 (ground_height)
HEIGHT_WAIT_S = 5.0  # GLOBAL_POSITION_INT gets this long from the start before VFR_HUD’s height is taken
PRESETS = {"UDP Listen": DEFAULT_ENDPOINT, "UDP Out": "udpout:127.0.0.1:14550", "TCP": "tcp:127.0.0.1:5760"}
STALE_AFTER = {
    "heartbeat": 3.0,
    "battery": 5.0,
    "gps": 5.0,
    "position": 3.0,
    "attitude": 2.0,
    "radio": 5.0,
    "home": 30.0,
    "wind": 10.0,
}
GROUP_FIELDS = {
    "heartbeat": ("armed", "flightMode"),
    "battery": (
        "batteryVoltage",
        "current",
        "batteryRemaining",
        "consumedMah",
        "cellCount",
        "cellVoltage",
        "rcReceiver",
    ),
    "gps": ("gpsFix", "satellites", "hdop"),
    "position": (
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
    ),
    "attitude": ("roll", "pitch", "yaw"),
    "radio": ("rssi", "rssiSource"),
    "home": (),
    # ArduPilot's own wind estimate (WIND, its EXTRA3 stream): where it blows FROM and how fast (the OSD compass).
    "wind": ("windFromDeg", "windSpeed"),
}

# ArduPilot's battery parameters the station takes its warning thresholds from (flight_alerts.fc_thresholds).
BATTERY_PARAMS = {"BATT_LOW_VOLT": "fcLowVolt", "BATT_LOW_MAH": "fcLowMah", "BATT_CAPACITY": "fcCapacityMah"}


def _num(value, scale=1.0, invalid=None):
    if value is None or value == invalid:
        return None
    try:
        return float(value) / scale
    except (TypeError, ValueError):
        return None


def _distance_m(a, b):
    if not a or not b:
        return None
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371000.0 * 2 * math.atan2(math.sqrt(h), math.sqrt(max(0.0, 1.0 - h)))


def _bearing_deg(frm, to):
    """Initial great-circle bearing from `frm` to `to` in degrees (0 = north), or None."""
    if not frm or not to or (frm[0] == to[0] and frm[1] == to[1]):
        return None
    lat1, lon1 = map(math.radians, frm)
    lat2, lon2 = map(math.radians, to)
    dlon = lon2 - lon1
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def _enum_name(prefix, value):
    for name in dir(mavutil.mavlink):
        if name.startswith(prefix) and getattr(mavutil.mavlink, name) == value:
            return name[len(prefix) :]
    return str(value)


def _version(value):
    if value in (None, 0):
        return ""
    return f"{(value >> 24) & 255}.{(value >> 16) & 255}.{(value >> 8) & 255}"


# The reader that ended by itself is started again after this long, doubled up to the maximum while it keeps failing.
RESTART_FIRST_MS = 2000
RESTART_MAX_MS = 30000


RC_REBOOT_MS = 2000  # the controller's clock is behind ours by more: no late packet, it started anew
RC_STALE_S = 8.0  # as msp_runtime gives its channels


# What both BATTERY_STATUS and SYS_STATUS tell of a battery: our field, theirs, the scale (-1 = it does not know).
BATTERY_FIGURES = (("current", "current_battery", 100.0), ("batteryRemaining", "battery_remaining", 1.0))


BATTERY_SLOW_S = 30.0  # a battery told seldom (a slow link) is silent after 2.5 of its own intervals, this at most


def _cells_mv(msg):
    """A battery's cells, or its whole voltage in the first place: the 11th to 14th are told apart (0 = not there)."""
    cells = [*(getattr(msg, "voltages", None) or []), *(getattr(msg, "voltages_ext", None) or [])]
    return [v for v in cells if 0 < v < 65535]


class MavlinkWorker(QThread):
    telemetry = Signal(object)
    failed = Signal(str)

    def __init__(self, endpoint, baud, target_system=0, target_component=0, armed_changes=None):
        super().__init__()
        self._armed_changes = armed_changes or ArmedChanges()
        self.endpoint = endpoint
        self.baud = baud
        self.target_system = target_system
        self.target_component = target_component
        self._stop = threading.Event()
        self._master = None
        self._data = {}
        self._seen = {}
        self._field_seen = {}
        self._since_armed = SinceArmed()  # where the channels stood since the motors were off
        self._rc_held = []  # the last real value of every channel: a switch keeps its place when they end
        self._rc_boot = 0  # the controller's own clock (ms) of the last RC_CHANNELS
        self._battery_says = {}  # BATTERY_FIGURES its message gives, and when last: SYS_STATUS's are not used then
        self._battery_id = None  # the lowest battery number heard: the others' figures are not mixed into it
        self._battery_heard = {}  # number -> (when last, seconds between its last two messages)
        self._battery_volts = {}  # number -> (the last, the most it showed): whose cells it may have (battery_cell_volts)
        self._battery_payload = False  # the main one is the payload's: only until another is heard
        self._other_batteries = {}  # the others, for the alarm only: number (None: SYS_STATUS) -> (when, its values)
        self._rc_at = None  # when RC_CHANNELS last came: not in GROUP_FIELDS, the channels never go stale by themselves
        self._home = None
        self._position = None
        self._last_heartbeat = 0.0
        self._ground = GroundHeight()
        self._started = time.monotonic()
        self._received = 0
        self._bad = 0
        self._lost = 0
        self._last_seq = {}
        self._types = Counter()
        self._window = deque()
        self._last_packet = 0.0
        self._vehicle = None
        self._vehicle_since = 0.0  # its first heartbeat: «only heartbeats since then» = it sends no data (fc_advice)
        self._switch_params = {}  # FLTMODE_CH / RCn_OPTION as they went by (fc_switches)

    def _other_battery(self, msg) -> bool:
        """A second battery's message (their mAh and percent would take turns in one field): the lowest number counts, 0 on
        nearly every drone, and another one only where no lower is ever sent."""
        number, now = int(getattr(msg, "id", 0) or 0), time.monotonic()
        cells = [v / 1000.0 for v in _cells_mv(msg)]
        self._keep_most_volts(number, sum(cells))
        before = self._battery_heard.get(number)
        self._battery_heard[number] = (now, now - before[0] if before else 0.0)
        # MAV_BATTERY_FUNCTION_PAYLOAD: the drone lives without it. The avionics' one it does not.
        payload, main = int(getattr(msg, "battery_function", 0) or 0) == 4, self._battery_id
        if payload == self._battery_payload:
            other = main is not None and number > main and not self._battery_silent(main)
        else:
            other = payload and main not in (None, number)
        if other:
            if not payload:
                values = {
                    "batteryVoltage": sum(cells) or None,
                    "voltageMost": self._battery_volts[number][1] or None,
                    "batteryRemaining": _num(getattr(msg, "battery_remaining", None), 1.0, -1),
                }
                if len(cells) > 1:
                    values["cellCount"] = len(cells)
                self._other_batteries[number] = (now, values)
            return True
        self._battery_id, self._battery_payload = number, payload
        self._other_batteries.pop(number, None)
        return False

    def _keep_most_volts(self, number, volts):
        """With the motors off a pause, or a fall no resting pack has, means that another battery may be in."""
        last, most = self._battery_volts.get(number, (0.0, 0.0))
        if self._data.get("armed") is not True and (volts < 0.9 * last or self._battery_silent(number)):
            most = 0.0
        self._battery_volts[number] = (volts, max(most, volts))

    def _battery_silent(self, number, since=None) -> bool:
        at, every = self._battery_heard.get(number, (-1e9, 0.0))
        quiet = time.monotonic() - (at if since is None else since)
        return quiet >= max(STALE_AFTER["battery"], min(2.5 * every, BATTERY_SLOW_S))

    def _battery_told(self, field) -> bool:
        """BATTERY_STATUS gives this figure and has not fallen silent."""
        return not self._battery_silent(self._battery_id, self._battery_says.get(field, -1e9))

    def _sys_voltage_of_another(self) -> bool:
        """SYS_STATUS may tell another battery's voltage (PX4: the emptiest's), which would take turns with the main one's.
        ArduPilot's is the main one's; with one battery the newer word of the two counts, or a fall would be late."""
        if self._data.get("autopilotType") == "ARDUPILOTMEGA" or not self._battery_told("batteryVoltage"):
            return False
        return any(number != self._battery_id and not self._battery_silent(number) for number in self._battery_heard)

    def forget_controller(self):
        """Another drone's data come from now on: who the last controller was and its settings go."""
        self._vehicle = None
        self._vehicle_since = 0.0
        self._switch_params = {}
        self._rc_at = None
        self._rc_held, self._rc_boot = [], 0
        self._battery_id = None
        self._battery_says = {}
        self._battery_heard = {}
        self._battery_volts = {}
        self._battery_payload = False
        self._other_batteries = {}
        self._since_armed = SinceArmed()
        self._field_seen.pop("armed", None)  # the last drone's «disarmed» says nothing of this one
        for field in (
            "armed",
            "fcSwitches",
            "fcSwitchesKnown",
            "armingRudder",
            "rudderArm",
            "fcYawChannel",
            "rcChannels",
            "rcReceived",
            *BATTERY_PARAMS.values(),
        ):
            self._data.pop(field, None)

    def stop(self):
        self._stop.set()
        if self._master is not None:
            try:
                self._master.close()
            except Exception:
                pass

    def _touch(self, group):
        self._seen[group] = time.monotonic()

    def _link(self, now):
        while self._window and now - self._window[0] > 5.0:
            self._window.popleft()
        total = self._received + self._lost
        loss = (100.0 * self._lost / total) if total else 0.0
        quiet = bool(
            self._vehicle_since
            and now - self._vehicle_since >= QUIET_AFTER_S
            and not any(at >= self._vehicle_since for group, at in self._seen.items() if group != "heartbeat")
        )
        return {
            "messagesReceived": self._received,
            "packetsLost": self._lost,
            "packetLossPercent": loss,
            "badData": self._bad,
            "messageRate": len(self._window) / 5.0,
            "lastPacketAge": None if not self._last_packet else now - self._last_packet,
            "uptime": now - self._started,
            "messageTypes": dict(self._types.most_common(12)),
            "rxErrors": self._data.get("rxErrors"),
            "fixedErrors": self._data.get("fixedErrors"),
            "txBuffer": self._data.get("txBuffer"),
            "localNoise": self._data.get("localNoise"),
            "remoteNoise": self._data.get("remoteNoise"),
            "remoteRssi": self._data.get("remoteRssi"),
            # Any controller (audit 2.1.48): its own system number (the camera sends the controls to one number), and
            # «there, but sends nothing but heartbeats» (its telemetry rates are 0): fc_advice says what to set.
            "systemId": self._vehicle[0] if self._vehicle else None,
            "onlyHeartbeat": quiet,
            "quietAdvice": QUIET_ADVICE if quiet else "",  # «Обладнання» shows it on the controller's line
        }

    def _snapshot(self):
        now = time.monotonic()
        out = dict(self._data)
        ages = {}
        freshness = {}
        for group, limit in STALE_AFTER.items():
            seen = self._seen.get(group)
            age = None if seen is None else max(0.0, now - seen)
            ages[group] = age
            fresh = age is not None and age < limit
            out[group + "Fresh"] = fresh
            for field in GROUP_FIELDS[group]:
                field_seen = self._field_seen.get(field)
                field_fresh = field_seen is not None and now - field_seen < limit
                freshness[field] = field_fresh if field_seen is not None else None
                if not field_fresh:
                    out[field] = None
        if out.get("fcSwitchesKnown") is None and self._data.get("autopilotType") == "ARDUPILOTMEGA":
            out["fcSwitchesKnown"] = False  # it names them, none has come yet (a PX4 never does: not known)
        out["fcFailsafe"] = fc_failsafe.mavlink_failsafe(self._data.get("autopilotType"), self._switch_params)
        connected = self._last_heartbeat > 0 and now - self._last_heartbeat < HEARTBEAT_TIMEOUT
        out["armedAt"] = self._field_seen.get("armed")
        out["armedSaid"] = self._data.get("armed") if out["armedAt"] is not None else None
        out["rcChannelsAt"] = self._rc_at
        fresh = [dict(b) for number, (at, b) in self._other_batteries.items() if not self._battery_silent(number, at)]
        for battery in fresh:
            battery["cellVoltage"] = battery_cell_volts(battery, out.get("cellCount"))
        out["otherBatteries"] = fresh or None
        # ArduPilot only ever counts its percent from the mAh; PX4 always mixes the voltage in, corrected by the current.
        # The others do not say (flight_time_left looks for itself).
        out["percentCounted"] = {"ARDUPILOTMEGA": True, "PX4": False}.get(self._data.get("autopilotType"))
        if self._rc_at is not None and now - self._rc_at > RC_STALE_S:
            out["rcChannels"] = None  # the link died: where the drone's switches were then says nothing now
        out["rcHeld"] = list(self._rc_held) or None
        out["rcSinceArmed"] = self._since_armed.get(now)
        if self._data.get("autopilotType") == "ARDUPILOTMEGA":
            # Each channel says its own function: all read = every ARM switch is in the list, also when there is none.
            out["fcArmNamed"] = ardupilot_arm_known(self._switch_params)
            out["fcUnnamed"] = ardupilot_unnamed(self._switch_params)
        out["connected"] = connected
        out["heartbeat"] = connected
        out["ages"] = ages
        out["freshness"] = freshness
        out["link"] = self._link(now)
        out["health"] = (
            "connected"
            if connected
            else ("traffic-no-heartbeat" if self._last_packet and now - self._last_packet < 3 else "disconnected")
        )
        return out

    def _emit(self, group=None, **values):
        if group:
            self._touch(group)
            for field in GROUP_FIELDS[group]:
                if field in values:
                    self._field_seen[field] = self._seen[group]
        self._data.update(values)
        self.telemetry.emit(self._snapshot())

    def _candidate(self, msg):
        sysid, compid = msg.get_srcSystem(), msg.get_srcComponent()
        if self.target_system and sysid != self.target_system:
            return False
        if self.target_component and compid != self.target_component:
            return False
        return True

    def _accept_identity(self, msg):
        if not self._candidate(msg):
            return False
        sysid, compid = msg.get_srcSystem(), msg.get_srcComponent()
        autopilot = getattr(msg, "autopilot", mavutil.mavlink.MAV_AUTOPILOT_INVALID)
        if self._vehicle is None and autopilot != mavutil.mavlink.MAV_AUTOPILOT_INVALID:
            self._vehicle = (sysid, compid)
            self._vehicle_since = time.monotonic()
        return self._vehicle == (sysid, compid)

    def _account(self, msg):
        now = time.monotonic()
        kind = msg.get_type()
        self._last_packet = now
        self._window.append(now)
        if kind == "BAD_DATA":
            self._bad += 1
            return False
        self._received += 1
        self._types[kind] += 1
        key = (msg.get_srcSystem(), msg.get_srcComponent())
        seq = msg.get_seq()
        previous = self._last_seq.get(key)
        if previous is not None:
            gap = (seq - previous - 1) & 255
            if gap < 128:
                self._lost += gap
        self._last_seq[key] = seq
        return True

    def _handle(self, msg):
        if not self._account(msg):
            self.telemetry.emit(self._snapshot())
            return
        kind = msg.get_type()
        if kind == "HEARTBEAT" and self._accept_identity(msg):
            self._last_heartbeat = time.monotonic()
            armed = bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
            self._ground.note_armed(armed)
            self._armed_changes.note(armed, self._last_heartbeat)
            self._since_armed.note_armed(armed, self._last_heartbeat)
            try:
                mode = mavutil.mode_string_v10(msg)
            except Exception:
                mode = "UNKNOWN"
            self._emit(
                "heartbeat",
                armed=armed,
                flightMode=mode,
                systemId=msg.get_srcSystem(),
                componentId=msg.get_srcComponent(),
                vehicleType=_enum_name("MAV_TYPE_", msg.type),
                autopilotType=_enum_name("MAV_AUTOPILOT_", msg.autopilot),
                systemStatus=_enum_name("MAV_STATE_", msg.system_status),
                mavlinkVersion=int(msg.mavlink_version),
            )
            return
        if self._vehicle and (msg.get_srcSystem(), msg.get_srcComponent()) != self._vehicle and kind != "RADIO_STATUS":
            self.telemetry.emit(self._snapshot())
            return
        if kind == "AUTOPILOT_VERSION":
            self._emit(
                flightSoftwareVersion=_version(getattr(msg, "flight_sw_version", 0)),
                middlewareVersion=_version(getattr(msg, "middleware_sw_version", 0)),
                osVersion=_version(getattr(msg, "os_sw_version", 0)),
                boardVersion=int(getattr(msg, "board_version", 0)),
                vendorId=int(getattr(msg, "vendor_id", 0)),
                productId=int(getattr(msg, "product_id", 0)),
                vehicleUid=str(int(getattr(msg, "uid", 0))) if getattr(msg, "uid", 0) else "",
                capabilities=int(getattr(msg, "capabilities", 0)),
            )
        elif kind == "PARAM_VALUE":
            # The controller's own battery warnings (ArduPilot BATT_*), when its parameters go by (read, never set).
            name = str(getattr(msg, "param_id", "") or "").split("\x00")[0]
            field = BATTERY_PARAMS.get(name)
            value = _num(getattr(msg, "param_value", None))
            if is_switch_param(name) and value is not None and math.isfinite(value):
                # Which switch is ARM / the mode switch: the «Пульт» never puts a station action on it.
                self._switch_params[name] = int(value)
                self._emit(
                    fcSwitches=ardupilot_switches(self._switch_params),
                    fcSwitchesKnown=ardupilot_switches_known(self._switch_params),
                )
                if name == "ARMING_RUDDER":
                    self._emit(armingRudder=int(value))
                if name == "RCMAP_YAW":
                    self._emit(fcYawChannel=int(value) - 1 if 1 <= value <= 16 else None)
                self._emit(rudderArm=ardupilot_rudder(self._switch_params))
            if name in fc_failsafe.PARAMS and value is not None and math.isfinite(value):
                self._switch_params[name] = int(value)
                self._emit()
            if field and value is not None and math.isfinite(value) and value > 0:
                self._emit(**{field: value})
        elif kind == "SYS_STATUS":
            left = _num(getattr(msg, "battery_remaining", None), 1.0, -1)
            self._other_batteries[None] = (time.monotonic(), {"batteryRemaining": left})
            self._emit(
                "battery",
                **(
                    {}
                    if self._sys_voltage_of_another()
                    else {"batteryVoltage": _num(msg.voltage_battery, 1000.0, 65535)}
                ),
                **{
                    # While BATTERY_STATUS tells it, its figure stays: here it may be another battery's (PX4: the emptiest).
                    field: self._data.get(field) if self._battery_told(field) else _num(getattr(msg, name), scale, -1)
                    for field, name, scale in BATTERY_FIGURES
                },
                controllerLoad=_num(getattr(msg, "load", None), 10.0, 65535),
                communicationErrors=int(getattr(msg, "errors_comm", 0)),
                # MAV_SYS_STATUS_SENSOR_GPS (0x20) among the sensors the controller has.
                gpsPresent=bool(int(getattr(msg, "onboard_control_sensors_present", 0) or 0) & 0x20),
                # MAV_SYS_STATUS_SENSOR_3D_MAG (0x04): a compass.
                magPresent=bool(int(getattr(msg, "onboard_control_sensors_present", 0) or 0) & 0x04),
                # MAV_SYS_STATUS_SENSOR_RC_RECEIVER (0x10000): there and healthy (not in its radio failsafe).
                rcReceiver=bool(
                    int(getattr(msg, "onboard_control_sensors_present", 0) or 0)
                    & int(getattr(msg, "onboard_control_sensors_health", 0) or 0)
                    & 0x10000
                ),
            )
        elif kind == "BATTERY_STATUS" and self._other_battery(msg):
            self.telemetry.emit(self._snapshot())
        elif kind == "BATTERY_STATUS":
            valid = _cells_mv(msg)
            values = {f: _num(getattr(msg, name, None), scale, -1) for f, name, scale in BATTERY_FIGURES}
            values = {f: v for f, v in values.items() if v is not None or self._battery_told(f)}
            self._battery_says.update({f: time.monotonic() for f, v in values.items() if v is not None})
            if valid:
                values["batteryVoltage"] = sum(valid) / 1000.0
                self._battery_says["batteryVoltage"] = time.monotonic()
            # Per-cell voltages only when the controller gives each cell (one value is the pack total).
            if len(valid) > 1:
                values["cellCount"] = len(valid)
                values["cellVoltage"] = round(sum(valid) / len(valid) / 1000.0, 2)
            consumed = getattr(msg, "current_consumed", -1)
            if consumed is not None and consumed >= 0:
                values["consumedMah"] = int(consumed)
            self._emit("battery", **values)
        elif kind == "GPS_RAW_INT":
            sats = int(getattr(msg, "satellites_visible", 0))
            eph = getattr(msg, "eph", 65535)
            self._emit(
                "gps",
                gpsFix=int(getattr(msg, "fix_type", 0)),
                satellites=None if sats == 255 else sats,
                hdop=None if eph == 65535 else eph / 100.0,
            )
        elif kind == "GLOBAL_POSITION_INT":
            self._position = (msg.lat / 1e7, msg.lon / 1e7)
            fresh = time.monotonic() - self._last_heartbeat <= HEARTBEAT_FRESH_S
            height = self._ground.over_take_off(
                _num(getattr(msg, "relative_alt", None), 1000.0), self._data.get("armed") if fresh else None
            )
            hdg = getattr(msg, "hdg", 65535)
            self._emit(
                "position",
                latitude=self._position[0] if any(self._position) else None,
                longitude=self._position[1] if any(self._position) else None,
                altitude=height,
                relativeAltitude=height,
                velocityNorth=_num(getattr(msg, "vx", None), 100.0),
                velocityEast=_num(getattr(msg, "vy", None), 100.0),
                velocityDown=_num(getattr(msg, "vz", None), 100.0),
                heading=None if hdg == 65535 else hdg / 100.0,
                homeDistance=_distance_m(self._home, self._position),
                homeBearing=_bearing_deg(self._position, self._home),
            )
        elif kind == "VFR_HUD":
            # Its height is over the sea on ArduPilot and PX4: only for a controller that never tells the one over the
            # take-off point (GLOBAL_POSITION_INT); the two never take turns in one field (bench 2.1.46).
            if self._data.get("relativeAltitude") is None and time.monotonic() - self._started > HEIGHT_WAIT_S:
                self._emit("position", altitude=float(msg.alt))
            self._emit(
                "position",
                groundSpeed=float(msg.groundspeed),
                heading=float(msg.heading),
                climb=_num(getattr(msg, "climb", None)),
                homeDistance=_distance_m(self._home, self._position),
                homeBearing=_bearing_deg(self._position, self._home),
            )
        elif kind == "WIND":
            direction, speed = _num(getattr(msg, "direction", None)), _num(getattr(msg, "speed", None))
            if direction is not None and speed is not None and math.isfinite(direction) and math.isfinite(speed):
                self._emit("wind", windFromDeg=direction % 360.0, windSpeed=max(0.0, speed))
        elif kind == "ATTITUDE":
            self._emit(
                "attitude", roll=math.degrees(msg.roll), pitch=math.degrees(msg.pitch), yaw=math.degrees(msg.yaw)
            )
        elif kind == "RADIO_STATUS":
            # Beside a receiver's own RSSI (RC_CHANNELS) the telemetry radio's one is not taken.
            rssi = int(msg.rssi) if getattr(msg, "rssi", 255) != 255 else None
            own = self._data.get("rssiSource") == "RC_CHANNELS" and self._data.get("rssi") is not None
            self._emit(
                "radio",
                **({} if own else {"rssi": rssi, "rssiSource": "RADIO_STATUS"}),
                remoteRssi=int(msg.remrssi) if getattr(msg, "remrssi", 255) != 255 else None,
                txBuffer=int(getattr(msg, "txbuf", 0)),
                localNoise=int(getattr(msg, "noise", 0)),
                remoteNoise=int(getattr(msg, "remnoise", 0)),
                rxErrors=int(getattr(msg, "rxerrors", 0)),
                fixedErrors=int(getattr(msg, "fixed", 0)),
            )
        elif kind == "RC_CHANNELS":
            rssi = int(msg.rssi) if getattr(msg, "rssi", 255) != 255 else None
            other = rssi is None and self._data.get("rssiSource") == "RADIO_STATUS"  # the telemetry radio's one stays
            before, self._rc_at = self._rc_at, time.monotonic()
            # What the autopilot takes as its channels (an override included): the station checks control over IP.
            count = min(int(getattr(msg, "chancount", 0)), 18)
            channels = [int(getattr(msg, f"chan{i}_raw", 0)) for i in range(1, 19)]
            received = count if self._data.get("autopilotType") == "ARDUPILOTMEGA" else None
            if received is not None:
                # ArduPilot counts only what its receiver gives (RC_Channels::get_valid_channel_count), and always sends the
                # values of its 16 channels, the ones that came over IP too (get_radio_in). 0 = nothing comes there. All are
                # kept: with a receiver of 8 a switch on channel 12 still counts at a handover (reviews of PR 1085).
                channels = [v if v < 65535 else 0 for v in channels]
                count = 16 if received or any(channels) else 0
            if received == 0:
                rssi = None  # no receiver's: RSSI_TYPE may read it from a channel, this station's own one
                other = self._data.get("rssiSource") == "RADIO_STATUS"
            channels = channels[:count]
            boot = int(getattr(msg, "time_boot_ms", 0))
            passed = self._rc_at - before if before is not None else 0.0
            if passed > RC_HELD_S or boot + RC_REBOOT_MS < self._rc_boot + passed * 1000:
                self._rc_held = []  # what was in between nobody saw, or it started anew, its switches too
            self._rc_boot = boot
            held = stands(channels, self._rc_held, max(len(channels), len(self._rc_held)))
            self._rc_held = [int(v) for v in held]
            self._since_armed.note_channels(self._rc_held if channels or received == 0 else [], self._rc_at)
            self._emit(
                "radio",
                **({} if other else {"rssi": rssi, "rssiSource": "RC_CHANNELS"}),
                rcChannels=channels,
                rcReceived=received,
            )
        elif kind == "HOME_POSITION":
            lat, lon = msg.latitude / 1e7, msg.longitude / 1e7
            if lat or lon:
                self._home = (lat, lon)
                self._touch("home")
                # Kept while the flight lasts: the home point does not go stale like a position.
                self._data["homeLatitude"], self._data["homeLongitude"] = lat, lon
            self._emit(
                "position",
                homeDistance=_distance_m(self._home, self._position),
                homeBearing=_bearing_deg(self._position, self._home),
            )
        else:
            self.telemetry.emit(self._snapshot())

    def run(self):
        try:
            kwargs = {"autoreconnect": True, "robust_parsing": True}
            if not self.endpoint.startswith(("udp", "tcp")):
                kwargs["baud"] = self.baud
            self._master = mavutil.mavlink_connection(self.endpoint, **kwargs)
            self._emit()
            while not self._stop.is_set():
                msg = self._master.recv_match(blocking=True, timeout=0.25)
                if msg is not None:
                    self._handle(msg)
                else:
                    self.telemetry.emit(self._snapshot())
        except Exception as exc:
            if not self._stop.is_set():
                self.failed.emit(str(exc))
        finally:
            if self._master is not None:
                try:
                    self._master.close()
                except Exception:
                    pass
            self._master = None


class MavlinkRuntime(QObject):
    changed = Signal()
    notice = Signal(str)

    def __init__(self, auto_start=True):
        super().__init__()
        settings = app_paths.settings()
        self._endpoint = str(settings.value("mavlink/endpoint", DEFAULT_ENDPOINT))
        if self._endpoint in OLD_DEFAULTS:
            self._endpoint = DEFAULT_ENDPOINT
            settings.setValue("mavlink/endpoint", self._endpoint)
        self._baud = int(settings.value("mavlink/baud", 115200))
        self._enabled = str(settings.value("mavlink/enabled", "true")).lower() not in ("0", "false")
        self._target_system = int(settings.value("mavlink/system", 0))
        self._target_component = int(settings.value("mavlink/component", 0))
        self.armed_changes = ArmedChanges()  # for the flight journal: every ARM, whatever reader heard it
        self._worker = None
        self._stopping = set()  # workers told to stop, kept until they finished
        self._error = ""
        self._telemetry = {"connected": False, "heartbeat": False, "health": "disconnected", "link": {}}
        self._generation = 0
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.setInterval(50)
        self._emit_timer.timeout.connect(self.changed)
        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.timeout.connect(self._restart_after_fault)
        self._restart_delay_ms = RESTART_FIRST_MS
        self._restart_generation = -1
        if auto_start and self._enabled:
            self.start()

    @Property(str, notify=changed)
    def endpoint(self):
        return self._endpoint

    @Property(int, notify=changed)
    def baud(self):
        return self._baud

    @Property(bool, notify=changed)
    def enabled(self):
        return self._enabled

    @Property("QVariantList", constant=True)
    def presets(self):
        return [{"name": k, "endpoint": v} for k, v in PRESETS.items()]

    @Property(bool, notify=changed)
    def running(self):
        return self._worker is not None and self._worker.isRunning()

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Property("QVariantMap", notify=changed)
    def telemetry(self):
        return self._telemetry

    @Slot(str, int, bool, int, int)
    def configure(self, endpoint, baud, enabled, target_system=0, target_component=0):
        endpoint = endpoint.strip()
        if not endpoint:
            self._error = "MAVLink endpoint не може бути порожнім"
            self.changed.emit()
            return
        self.stop()
        self._endpoint = endpoint
        self._baud = max(1200, min(int(baud), 4000000))
        self._enabled = bool(enabled)
        self._target_system = max(0, min(int(target_system), 255))
        self._target_component = max(0, min(int(target_component), 255))
        settings = app_paths.settings()
        settings.setValue("mavlink/endpoint", self._endpoint)
        settings.setValue("mavlink/baud", self._baud)
        settings.setValue("mavlink/enabled", self._enabled)
        settings.setValue("mavlink/system", self._target_system)
        settings.setValue("mavlink/component", self._target_component)
        self._error = ""
        self.changed.emit()
        if self._enabled:
            self.start()

    @Slot(result=str)
    def exportReport(self):
        DATA.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
        path = DATA / f"mavlink-diagnostics-{stamp}.json"
        safe = {
            "generatedUtc": datetime.now(timezone.utc).isoformat(),
            "endpoint": self._endpoint,
            "baud": self._baud,
            "targetSystem": self._target_system,
            "targetComponent": self._target_component,
            "enabled": self._enabled,
            "backendError": self._error,
            "telemetry": self._telemetry,
        }
        path.write_text(json.dumps(safe, ensure_ascii=False, indent=2), encoding="utf-8")
        self.notice.emit("Звіт MAVLink збережено: " + str(path))
        return str(path)

    @Slot()
    def start(self):
        if self._worker is not None or not self._enabled:
            return
        self._generation += 1
        generation = self._generation
        self._error = ""
        self._restart_timer.stop()
        worker = MavlinkWorker(
            self._endpoint, self._baud, self._target_system, self._target_component, self.armed_changes
        )
        self._worker = worker
        worker.telemetry.connect(lambda values, g=generation: self._on_telemetry(g, values))
        worker.failed.connect(lambda error, g=generation: self._on_error(g, error))
        worker.finished.connect(lambda g=generation, w=worker: self._on_finished(g, w))
        worker.start()
        self.changed.emit()

    def start_polling(self, same_controller=True):
        """A stream starts through the camera (fc_link)."""
        if not same_controller:
            self.armed_changes.forget()
        if self._worker is not None and not same_controller:
            self._worker.forget_controller()

    @property
    def switches_known(self) -> bool:
        """The controller named all its switches and its failsafe (fc_link asks again for the ones that got lost)."""
        return self._telemetry.get("fcSwitchesKnown") is True and self._telemetry.get("fcFailsafe") is not None

    def _restart_after_fault(self):
        if self._restart_generation == self._generation and self._worker is None and self._enabled:
            self.start()

    @Slot()
    def stop(self):
        self._generation += 1
        self._restart_timer.stop()
        self._restart_delay_ms = RESTART_FIRST_MS
        worker = self._worker
        self._worker = None
        if worker is not None:
            # Code audit 2.1.26 (C6): never waited on the screen's thread (1.5 s before); the stopping thread is kept
            # until it says it finished (_on_finished), so a QThread still running is never freed under itself.
            self._stopping.add(worker)
            worker.stop()
        self._telemetry = {"connected": False, "heartbeat": False, "health": "disconnected", "link": {}}
        self.changed.emit()

    def _on_telemetry(self, generation, values):
        if generation != self._generation:
            return
        self._restart_delay_ms = RESTART_FIRST_MS  # it reads again: the next fault is retried quickly
        self._telemetry = dict(values)
        # A MAVLink stream brings tens of messages a second: the screen hears of them at most 20 times a second.
        if QCoreApplication.instance() is None:
            self.changed.emit()
        elif not self._emit_timer.isActive():
            self._emit_timer.start()

    def _on_error(self, generation, error):
        if generation != self._generation:
            return
        self._error = error
        self._telemetry = {"connected": False, "heartbeat": False, "health": "disconnected", "link": {}}
        self.changed.emit()

    def _on_finished(self, generation, worker):
        if generation == self._generation and worker is self._worker:
            self._worker = None
            self._telemetry = {"connected": False, "heartbeat": False, "health": "disconnected", "link": {}}
            # The reader ended by itself (an error in the port, in a message): nobody started another, and an ArduPilot
            # drone had no data until the station was restarted (audit 2.1.48, S6). It is started again by itself,
            # a little later each time while it keeps failing; stop() and a new address end the waiting.
            if self._enabled:
                job_faults.note("mavlink-reader", RuntimeError(self._error or "the reader ended"))
                self._restart_generation = generation
                self._restart_timer.start(self._restart_delay_ms)
                self._restart_delay_ms = min(self._restart_delay_ms * 2, RESTART_MAX_MS)
        self._stopping.discard(worker)
        worker.deleteLater()
        self.changed.emit()

    def shutdown(self):
        self.stop()
        # The station quits: its event loop is over (no finished signal comes), so the threads are waited here, bounded.
        for worker in list(self._stopping):
            worker.wait(1500)

    def stopped(self):
        """False while a reader still runs after the bounded wait above (its port is still opening, a slow PC): Python
        must not destroy its running QThread (as with updater.stopped)."""
        return not any(w is not None and w.isRunning() for w in (self._worker, *self._stopping))
