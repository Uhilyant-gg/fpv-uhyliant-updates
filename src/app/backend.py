import app_paths
import json, math
from PySide6.QtCore import QObject, Property, QSettings, Signal, Slot
from flight_alerts import DEFAULT_THRESHOLDS, FC_THRESHOLDS, fc_thresholds, validate_threshold, validate_thresholds
import osd_elements
from home_dashboard import home_dashboard
import osd_fonts
import station_settings
from station_settings import validate_station_settings

from app_paths import ACCOUNT_DATA as DATA  # noqa: E402

DATA.mkdir(parents=True, exist_ok=True)


class HomeDashboard(QObject):
    changed = Signal()

    def __init__(self, devices):
        super().__init__()
        self._devices = devices
        self._controller = None
        self._model = home_dashboard(self._current_items(), devices.streams)
        devices.changed.connect(self.refresh)
        devices.streamsChanged.connect(self.refresh)
        devices.discoveryChanged.connect(self.refresh)

    def _current_items(self):
        # Archived cameras are out of use and do not affect the home state.
        return [item for item in self._devices.items if not item.get('archived')]

    def setController(self, controller):
        """Include an observed RC controller in the Home next action."""
        self._controller = controller
        controller.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        controller = self._controller.evidence() if self._controller is not None else None
        self._model = home_dashboard(self._current_items(), self._devices.streams, controller)
        self.changed.emit()

    @Property(str, notify=changed)
    def health(self):
        return self._model["health"]

    @Property(str, notify=changed)
    def title(self):
        return self._model["title"]

    @Property(str, notify=changed)
    def summary(self):
        return self._model["summary"]

    @Property(int, notify=changed)
    def deviceCount(self):
        return self._model["deviceCount"]

    @Property(int, notify=changed)
    def verifiedCount(self):
        return self._model["verifiedCount"]

    @Property(int, notify=changed)
    def pendingCount(self):
        return self._model["pendingCount"]

    @Property(int, notify=changed)
    def warningCount(self):
        return self._model["warningCount"]

    @Property('QVariantMap', notify=changed)
    def nextAction(self):
        return dict(self._model["nextAction"])


class Station(QObject):
    changed = Signal()
    notice = Signal(str)
    osdSettingsSaved = Signal()
    OSD_ENABLED_KEY = "osd/station-enabled"
    # «Чіткість відео» (owner, 2026-12-06): the station sharpens the picture on the graphics card; on by default.
    VIDEO_SHARPEN_KEY = "video/display-sharpen"
    OSD_OPACITY_KEY = "osd/station-opacity"
    OSD_SCALE_KEY = "osd/station-scale"
    OSD_POSITION_KEY = "osd/station-position"
    OSD_ELEMENTS_KEY = "osd/station-elements"
    OSD_ELEMENT_VISIBILITY_KEY = "osd/station-element-visibility"
    OSD_SOURCE_KEY = "osd/source"
    OSD_FONT_COLOR_KEY = "osd/font-color"
    OSD_STYLE_KEY = "osd/style"
    OSD_OUTLINE_KEY = "osd/outline"
    OSD_MARKS_KEY = "osd/marks"
    OSD_FC_LOOK_KEY = "osd/fc-look"
    OSD_GRID_VERSION_KEY = "osd/grid-version"
    OSD_ELEMENT_NAMES = station_settings.ELEMENT_NAMES
    OSD_POSITIONS = station_settings.POSITIONS
    OSD_DEFAULT_ELEMENT_VISIBILITY = station_settings.DEFAULT_ELEMENT_VISIBILITY
    OSD_DEFAULT_OPACITY = station_settings.DEFAULT_OPACITY
    OSD_DEFAULT_SCALE = station_settings.DEFAULT_SCALE
    OSD_DEFAULT_POSITION = station_settings.DEFAULT_POSITION
    ALERT_THRESHOLDS_KEY = "alerts/thresholds"
    ALERT_MANUAL_KEY = "alerts/manual"

    def __init__(self, settings=None):
        super().__init__()
        self._settings = settings or app_paths.settings()
        self._osd_enabled = self._read_osd_enabled()
        self._video_sharpen = str(self._settings.value(self.VIDEO_SHARPEN_KEY, True)).strip().lower() not in (
            "0",
            "false",
            "no",
            "off",
        )
        self._opacity = self._read_osd_number(self.OSD_OPACITY_KEY, self.OSD_DEFAULT_OPACITY, 0, 1)
        self._scale = self._read_osd_number(
            self.OSD_SCALE_KEY, self.OSD_DEFAULT_SCALE, station_settings.SCALE_MIN, station_settings.SCALE_MAX
        )
        self._osd_source = self._read_choice(
            self.OSD_SOURCE_KEY, station_settings.SOURCES, station_settings.DEFAULT_SOURCE
        )
        self._font_color = self._read_choice(
            self.OSD_FONT_COLOR_KEY, station_settings.FONT_COLORS, station_settings.DEFAULT_FONT_COLOR
        )
        self._style = self._read_style()
        self._outline = str(self._settings.value(self.OSD_OUTLINE_KEY, True)).strip().lower() not in (
            "0",
            "false",
            "no",
            "off",
        )
        self._position = self._read_osd_position()
        self._marks = self._read_marks()
        self._fc_look = self._read_fc_look()
        self._elements = self._read_osd_elements()
        self._pack_old_stacks()
        self._element_visibility = self._read_osd_element_visibility()
        self._osd_settings_error = ""
        self._alert_thresholds = self._read_alert_thresholds()
        # Owner 2026-12-10: the battery warnings come from the flight controller by itself; the pilot may type his
        # own over them (those names are kept here, per OSD preset) and go back with «з польотника».
        self._alert_manual = self._read_alert_manual()
        self._fc_alerts = {}
        self._armed = False
        self._recording = False
        self._streaming = False

    def _read_alert_thresholds(self):
        try:
            stored = json.loads(str(self._settings.value(self.ALERT_THRESHOLDS_KEY, "{}")))
        except (TypeError, ValueError):
            stored = {}
        return validate_thresholds(stored)

    def _read_alert_manual(self):
        try:
            stored = json.loads(str(self._settings.value(self.ALERT_MANUAL_KEY, "[]")))
        except (TypeError, ValueError):
            stored = []
        return {str(n) for n in stored if n in FC_THRESHOLDS} if isinstance(stored, list) else set()

    def _write_alerts(self):
        self._settings.setValue(self.ALERT_THRESHOLDS_KEY, json.dumps(self._alert_thresholds, sort_keys=True))
        self._settings.setValue(self.ALERT_MANUAL_KEY, json.dumps(sorted(self._alert_manual)))

    def exportSettings(self):
        """All station settings that belong in a vehicle preset."""
        return {
            "osd": {
                "enabled": self._osd_enabled,
                "opacity": self._opacity,
                "scale": self._scale,
                "position": self._position,
                "elements": {name: list(value) for name, value in self._elements.items()},
                "elementVisibility": dict(self._element_visibility),
                "source": self._osd_source,
                "fontColor": self._font_color,
                "style": self._style,
                "outline": self._outline,
                "marks": {name: dict(values) for name, values in self._marks.items()},
                "fcLook": dict(self._fc_look),
            },
            "alerts": {**self._alert_thresholds, "manual": sorted(self._alert_manual)},
        }

    def applySettings(self, settings):
        """Validate and apply a complete settings set (all or nothing), then persist it."""
        try:
            value = validate_station_settings(settings)
        except ValueError:
            return False
        osd = value["osd"]
        self._osd_enabled = osd["enabled"]
        self._opacity = osd["opacity"]
        self._scale = osd["scale"]
        self._position = osd["position"]
        self._elements = {name: list(pos) for name, pos in osd["elements"].items()}
        self._element_visibility = dict(osd["elementVisibility"])
        self._osd_source, self._font_color, self._outline = osd["source"], osd["fontColor"], osd["outline"]
        self._style = osd["style"]
        self._marks = {name: dict(values) for name, values in osd["marks"].items()}
        self._fc_look = dict(osd["fcLook"])
        alerts = dict(value["alerts"])
        self._alert_manual = set(alerts.pop("manual", []) or [])
        self._alert_thresholds = alerts
        self._settings.setValue(self.OSD_ENABLED_KEY, self._osd_enabled)
        self._settings.setValue(self.OSD_OPACITY_KEY, self._opacity)
        self._settings.setValue(self.OSD_SCALE_KEY, self._scale)
        self._settings.setValue(self.OSD_POSITION_KEY, self._position)
        self._settings.setValue(self.OSD_ELEMENTS_KEY, json.dumps(self._elements))
        self._settings.setValue(self.OSD_ELEMENT_VISIBILITY_KEY, json.dumps(self._element_visibility))
        self._write_look()
        self._write_alerts()
        saved = self._save_osd_settings()
        if saved:
            self.osdSettingsSaved.emit()
        self.changed.emit()
        return saved

    @Property("QVariantMap", notify=changed)
    def alertThresholds(self):
        """The thresholds in force: the pilot's own, else the flight controller's, else the station's defaults."""
        values = dict(self._alert_thresholds)
        for name, value in self._fc_alerts.items():
            if name not in self._alert_manual:
                values[name] = value
        return values

    @Property("QVariantMap", notify=changed)
    def alertSources(self):
        """Where each battery threshold comes from: "fc" (the flight controller), "manual" (typed) or "default"."""
        return {
            name: "manual" if name in self._alert_manual else ("fc" if name in self._fc_alerts else "default")
            for name in FC_THRESHOLDS
        }

    @Property("QVariantMap", notify=changed)
    def fcAlertValues(self):
        """The thresholds the flight controller itself has (empty while none is known)."""
        return dict(self._fc_alerts)

    @Slot("QVariantMap")
    def noteFcTelemetry(self, telemetry):
        """The flight controller's telemetry: its own battery thresholds are taken as they come (kept until it sends
        others, also while its data go stale)."""
        found = fc_thresholds(telemetry or {})
        merged = {**self._fc_alerts, **found}
        if merged != self._fc_alerts:
            self._fc_alerts = merged
            self.changed.emit()

    @Slot(str, float, result=bool)
    def setAlertThreshold(self, name, value):
        """Validate, apply and persist one alert threshold with the other station settings (typed = the pilot's own
        over the flight controller's)."""
        try:
            normalized = validate_threshold(name, value)
        except ValueError:
            return False
        self._alert_thresholds[name] = normalized
        if name in FC_THRESHOLDS:
            self._alert_manual.add(name)
        self._write_alerts()
        saved = self._save_osd_settings()
        self.changed.emit()
        return saved

    @Slot(str, result=bool)
    def useFcAlert(self, name):
        """Back to the flight controller's own value of one threshold."""
        if name not in self._alert_manual:
            return False
        self._alert_manual.discard(name)
        self._write_alerts()
        saved = self._save_osd_settings()
        self.changed.emit()
        return saved

    @Slot(result=bool)
    def resetAlertThresholds(self):
        self._alert_thresholds = dict(DEFAULT_THRESHOLDS)
        self._alert_manual = set()
        self._write_alerts()
        saved = self._save_osd_settings()
        self.changed.emit()
        return saved

    @Property("QVariantList", constant=True)
    def osdElementCatalog(self):
        """The OSD elements in their groups (osd_elements.catalogue): what «Елементи на екрані» lists."""
        return osd_elements.catalogue()

    def _read_style(self):
        """The OSD style; never stored yet: «Класичний» for a station that already has OSD settings (it keeps its
        look), «Кутки» for a new one. Stored at once, so it never changes by itself later."""
        value = str(self._settings.value(self.OSD_STYLE_KEY, ""))
        if value in station_settings.STYLES:
            return value
        old = any(
            self._settings.value(key) not in (None, "")
            for key in (
                self.OSD_SOURCE_KEY,
                self.OSD_FONT_COLOR_KEY,
                self.OSD_ELEMENTS_KEY,
                self.OSD_POSITION_KEY,
                self.OSD_MARKS_KEY,
                self.OSD_ELEMENT_VISIBILITY_KEY,
                self.OSD_ENABLED_KEY,
            )
        )
        value = station_settings.OLD_STYLE if old else station_settings.DEFAULT_STYLE
        self._settings.setValue(self.OSD_STYLE_KEY, value)
        return value

    @Property(str, notify=changed)
    def osdStyle(self):
        """classic / corners / hud / rings: station_settings.STYLES."""
        return self._style

    @Slot(str, result=bool)
    def chooseOSDStyle(self, value):
        if value not in station_settings.STYLES:
            return False
        if value != self._style:
            self._style = value
            self._look_changed()
        return True

    def _read_choice(self, key, allowed, default):
        value = str(self._settings.value(key, default))
        return value if value in allowed else default

    def _read_marks(self):
        try:
            stored = json.loads(str(self._settings.value(self.OSD_MARKS_KEY, "{}")))
            return validate_station_settings({"osd": {"marks": stored}})["osd"]["marks"]
        except (TypeError, ValueError):
            return station_settings.default_marks()

    @Property("QVariantMap", notify=changed)
    def osdMarks(self):
        """The look of the reticle and the horizon line (both always in the centre)."""
        return {name: dict(values) for name, values in self._marks.items()}

    @Slot(str, str, "QVariant", result=bool)
    def setOSDMark(self, element, key, value):
        try:
            value = station_settings.validate_mark(element, key, value)
        except ValueError:
            return False
        if self._marks[element].get(key) != value:
            self._marks[element][key] = value
            self._look_changed()
        return True

    def _read_fc_look(self):
        try:
            return osd_fonts.validate_look(json.loads(str(self._settings.value(self.OSD_FC_LOOK_KEY, "{}"))))
        except (TypeError, ValueError):
            return dict(osd_fonts.DEFAULT_LOOK)

    @Property("QVariantMap", notify=changed)
    def osdFcLook(self):
        """How the OSD is drawn: the pilot's font («auto» = the controller's own), colour and outline (osd_fonts)."""
        return {**self._fc_look, "ink": osd_fonts.color_of(self._fc_look)}

    @Property("QVariantList", constant=True)
    def osdFcFonts(self):
        """The fonts the pilot chooses from: «Як у польотника», then the built-in ones (osd_fonts.catalogue)."""
        return osd_fonts.catalogue()

    @Slot(str, "QVariant", result=bool)
    def setOSDFcLook(self, key, value):
        if key not in osd_fonts.DEFAULT_LOOK:
            return False
        try:
            look = osd_fonts.validate_look({**self._fc_look, key: value})
        except ValueError:
            return False
        if look != self._fc_look:
            self._fc_look = look
            self._look_changed()
        return True

    def _write_look(self):
        self._settings.setValue(self.OSD_MARKS_KEY, json.dumps(self._marks, sort_keys=True))
        self._settings.setValue(self.OSD_FC_LOOK_KEY, json.dumps(self._fc_look, sort_keys=True))
        self._settings.setValue(self.OSD_SOURCE_KEY, self._osd_source)
        self._settings.setValue(self.OSD_FONT_COLOR_KEY, self._font_color)
        self._settings.setValue(self.OSD_STYLE_KEY, self._style)
        self._settings.setValue(self.OSD_OUTLINE_KEY, self._outline)

    def _look_changed(self):
        self._write_look()
        if self._save_osd_settings():
            self.osdSettingsSaved.emit()
        self.changed.emit()

    @Property(str, notify=changed)
    def osdSourceMode(self):
        """fc / both / station: see station_settings.SOURCES."""
        return self._osd_source

    @Property(str, notify=changed)
    def osdFontColor(self):
        return self._font_color

    @Property(bool, notify=changed)
    def osdOutline(self):
        return self._outline

    @Slot(str, result=bool)
    def setOSDSourceMode(self, value):
        if value not in station_settings.SOURCES:
            return False
        if value != self._osd_source:
            self._osd_source = value
            self._look_changed()
        return True

    @Slot(str, result=bool)
    def setOSDFontColor(self, value):
        if value not in station_settings.FONT_COLORS:
            return False
        if value != self._font_color:
            self._font_color = value
            self._look_changed()
        return True

    @Slot(bool)
    def setOSDOutline(self, value):
        if bool(value) != self._outline:
            self._outline = bool(value)
            self._look_changed()

    def _read_osd_enabled(self):
        value = self._settings.value(self.OSD_ENABLED_KEY, True)
        return str(value).strip().lower() not in ("0", "false", "no", "off")

    def _read_osd_number(self, key, default, minimum, maximum):
        try:
            value = float(self._settings.value(key, default))
        except (TypeError, ValueError):
            return default
        if not math.isfinite(value):
            return default
        return max(minimum, min(maximum, value))

    def _read_osd_position(self):
        value = str(self._settings.value(self.OSD_POSITION_KEY, self.OSD_DEFAULT_POSITION))
        return value if value in self.OSD_POSITIONS else self.OSD_DEFAULT_POSITION

    def _read_osd_elements(self):
        try:
            values = json.loads(str(self._settings.value(self.OSD_ELEMENTS_KEY, "{}")))
        except (ValueError, TypeError):
            return {}
        if not isinstance(values, dict):
            return {}
        return {
            key: value
            for key, value in values.items()
            if key in self.OSD_ELEMENT_NAMES
            and isinstance(value, list)
            and len(value) == 2
            and all(
                isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and 0 <= n <= 100
                for n in value
            )
        }

    def _pack_old_stacks(self):
        """Once: the places saved before the OSD grid of 2.1.15 lose the old gaps between a stack's lines."""
        try:
            version = int(self._settings.value(self.OSD_GRID_VERSION_KEY, 1))
        except (TypeError, ValueError):
            version = 1
        if version >= osd_elements.GRID_VERSION:
            return
        packed = osd_elements.pack_stacks(self._elements)
        if packed != self._elements:
            self._elements = packed
            self._settings.setValue(self.OSD_ELEMENTS_KEY, json.dumps(self._elements))
        self._settings.setValue(self.OSD_GRID_VERSION_KEY, osd_elements.GRID_VERSION)

    def _read_osd_element_visibility(self):
        values = dict(self.OSD_DEFAULT_ELEMENT_VISIBILITY)
        try:
            saved = json.loads(str(self._settings.value(self.OSD_ELEMENT_VISIBILITY_KEY, "{}")))
        except (ValueError, TypeError):
            return values
        if isinstance(saved, dict):
            values.update(
                {key: value for key, value in saved.items() if key in self.OSD_ELEMENT_NAMES and type(value) is bool}
            )
        return values

    @Property(bool, notify=changed)
    def osdEnabled(self):
        return self._osd_enabled

    @Property(bool, notify=changed)
    def videoSharpen(self):
        """«Чіткість відео»: contrast-adaptive sharpening on screen (PictureEffect.qml)."""
        return self._video_sharpen

    @Slot(bool)
    def setVideoSharpen(self, value):
        if bool(value) != self._video_sharpen:
            self._video_sharpen = bool(value)
            self._settings.setValue(self.VIDEO_SHARPEN_KEY, self._video_sharpen)
            self.changed.emit()

    @Property(float, notify=changed)
    def osdOpacity(self):
        return self._opacity

    @Property(float, notify=changed)
    def osdScale(self):
        return self._scale

    @Property(str, notify=changed)
    def osdPosition(self):
        return self._position

    @Property('QVariantMap', notify=changed)
    def osdElements(self):
        return dict(self._elements)

    @Property('QVariantMap', notify=changed)
    def osdEnabledElements(self):
        return dict(self._element_visibility)

    @Property(str, notify=changed)
    def osdSettingsError(self):
        return self._osd_settings_error

    def exportOsdSnapshot(self):
        return {
            'enabled': self._osd_enabled,
            'opacity': self._opacity,
            'scale': self._scale,
            'position': self._position,
        }

    @Slot(bool)
    def setOSDEnabled(self, value):
        enabled = bool(value)
        if enabled == self._osd_enabled:
            return
        self._osd_enabled = enabled
        self._settings.setValue(self.OSD_ENABLED_KEY, enabled)
        if self._save_osd_settings():
            self.osdSettingsSaved.emit()
        self.changed.emit()

    @Slot(float, float, result=bool)
    def setOSDStyle(self, o, s):
        if (
            not math.isfinite(o)
            or not math.isfinite(s)
            or not 0 <= o <= 1
            or not station_settings.SCALE_MIN <= s <= station_settings.SCALE_MAX
        ):
            return False
        self._opacity = o
        self._scale = s
        self._settings.setValue(self.OSD_OPACITY_KEY, o)
        self._settings.setValue(self.OSD_SCALE_KEY, s)
        saved = self._save_osd_settings()
        if saved:
            self.osdSettingsSaved.emit()
        self.changed.emit()
        return saved

    @Slot(str, result=bool)
    def setOSDPosition(self, value):
        if value not in self.OSD_POSITIONS:
            return False
        self._position = value
        self._settings.setValue(self.OSD_POSITION_KEY, value)
        saved = self._save_osd_settings()
        if saved:
            self.osdSettingsSaved.emit()
        self.changed.emit()
        return saved

    @Slot(str, float, float, result=bool)
    def setOSDElementPosition(self, name, x, y):
        """Position in percent of the OSD area, kept to 0.01 % so grid alignment survives."""
        if name not in self.OSD_ELEMENT_NAMES or not math.isfinite(x) or not math.isfinite(y):
            return False
        if name in ("reticle", "horizon"):  # always in the centre of the picture (owner decision)
            return False
        if not 0 <= x <= 100 or not 0 <= y <= 100:
            return False
        self._elements[name] = [round(x, 2), round(y, 2)]
        self._settings.setValue(self.OSD_ELEMENTS_KEY, json.dumps(self._elements))
        saved = self._save_osd_settings()
        if saved:
            self.osdSettingsSaved.emit()
        self.changed.emit()
        return saved

    @Slot("QVariantMap", result=bool)
    def setOSDElements(self, elements):
        """Put back a whole arrangement (undo / cancel of the on-screen arranging)."""
        try:
            osd = validate_station_settings({"osd": {"elements": dict(elements or {})}})["osd"]
        except ValueError:
            return False
        self._elements = {name: list(pos) for name, pos in osd["elements"].items()}
        self._settings.setValue(self.OSD_ELEMENTS_KEY, json.dumps(self._elements))
        saved = self._save_osd_settings()
        if saved:
            self.osdSettingsSaved.emit()
        self.changed.emit()
        return saved

    @Slot(str, bool, result=bool)
    def setOSDElementEnabled(self, name, enabled):
        if name not in self.OSD_ELEMENT_NAMES:
            return False
        value = bool(enabled)
        if self._element_visibility.get(name) == value:
            return True
        self._element_visibility[name] = value
        self._settings.setValue(self.OSD_ELEMENT_VISIBILITY_KEY, json.dumps(self._element_visibility))
        saved = self._save_osd_settings()
        if saved:
            self.osdSettingsSaved.emit()
        self.changed.emit()
        return saved

    @Slot()
    def resetOSDStyle(self):
        self._opacity = self.OSD_DEFAULT_OPACITY
        self._scale = self.OSD_DEFAULT_SCALE
        self._position = self.OSD_DEFAULT_POSITION
        self._elements = {}
        self._element_visibility = dict(self.OSD_DEFAULT_ELEMENT_VISIBILITY)
        self._osd_source = station_settings.DEFAULT_SOURCE
        self._font_color = station_settings.DEFAULT_FONT_COLOR
        self._outline = True
        self._marks = station_settings.default_marks()
        self._fc_look = dict(osd_fonts.DEFAULT_LOOK)
        self._write_look()
        self._settings.setValue(self.OSD_OPACITY_KEY, self._opacity)
        self._settings.setValue(self.OSD_SCALE_KEY, self._scale)
        self._settings.setValue(self.OSD_POSITION_KEY, self._position)
        self._settings.setValue(self.OSD_ELEMENTS_KEY, "{}")
        self._settings.setValue(self.OSD_ELEMENT_VISIBILITY_KEY, json.dumps(self._element_visibility))
        if self._save_osd_settings():
            self.osdSettingsSaved.emit()
        self.changed.emit()

    def _save_osd_settings(self):
        self._settings.sync()
        self._osd_settings_error = (
            "Не вдалося зберегти налаштування OSD. Перевірте доступ до папки даних."
            if self._settings.status() != QSettings.NoError
            else ""
        )
        return self._osd_settings_error == ""

    def setRecordingActive(self, active):
        self._recording = bool(active)

    @Slot(str)
    def action(self, v):
        self.notice.emit(v)

    def canInstallUpdate(self):
        r = []
        if self._armed:
            r.append('автопілот озброєний')
        if self._recording:
            r.append('активний запис')
        if self._streaming:
            r.append('активна трансляція')
        return (not r, 'Неможливо оновити: ' + ', '.join(r) if r else '')
