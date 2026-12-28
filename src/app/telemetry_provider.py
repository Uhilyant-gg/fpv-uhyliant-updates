"""Normalized read-only telemetry provider boundary and provider selection."""

import app_paths
from PySide6.QtCore import QObject, Property, Signal, Slot

from telemetry_fields import NORMALIZED_FIELDS, TelemetryFields, Throttle  # noqa: E402


def unavailable_telemetry(provider=""):
    telemetry = {key: None for key in NORMALIZED_FIELDS}
    telemetry["provider"] = provider
    return telemetry


class TelemetryProvider(QObject):
    changed = Signal()

    def __init__(self, name, runtime):
        super().__init__()
        self._name = name
        self._runtime = runtime
        runtime.changed.connect(self.changed)

    @Property(str, constant=True)
    def name(self):
        return self._name

    @Property(bool, constant=True)
    def readOnly(self):
        return True

    @Property("QVariantMap", notify=changed)
    def telemetry(self):
        raw = dict(self._runtime.telemetry or {})
        normalized = {key: raw.get(key) for key in NORMALIZED_FIELDS}
        normalized["provider"] = self._name
        return normalized

    def take_armed(self):
        """Every ARM and disarm since the last take (armed_changes); a protocol that does not tell it gives nothing."""
        changes = getattr(self._runtime, "armed_changes", None)
        return changes.take() if changes is not None else ([], None, None)

    @Property(str, notify=changed)
    def error(self):
        return str(self._runtime.error or "")

    @Property(bool, notify=changed)
    def available(self):
        return self.telemetry.get("connected") is True


class MavlinkProvider(TelemetryProvider):
    def __init__(self, runtime):
        super().__init__("MAVLink", runtime)


class MspProvider(TelemetryProvider):
    def __init__(self, runtime):
        super().__init__("MSP", runtime)


class CrsfProvider(TelemetryProvider):
    def __init__(self, runtime):
        super().__init__("CRSF", runtime)


class TelemetryRouter(QObject):
    """Stable QML/vehicle-facing provider that can switch read-only backends.

    The screen hears of new data at most 20 times a second (``Throttle``), and QML reads it from ``fields``:
    one property and one signal per value, fired only when that value changed.
    """

    changed = Signal()
    SETTINGS_KEY = "telemetry/provider"

    def __init__(self, providers, active="MAVLink", settings=None):
        super().__init__()
        self._providers = {p.name: p for p in providers}
        self._settings = settings or app_paths.settings()
        saved = str(self._settings.value(self.SETTINGS_KEY, active) or active)
        self._active = (
            saved
            if saved in self._providers
            else (active if active in self._providers else next(iter(self._providers), ""))
        )
        self._fields = TelemetryFields(self)
        self._throttle = Throttle(self._publish, parent=self)
        self.published = 0  # how many times the screen was told (tests bound it)
        for provider in self._providers.values():
            provider.changed.connect(self._provider_changed)
        self._fields.update(self.telemetry)

    @Property(QObject, constant=True)
    def fields(self):
        return self._fields

    @Property(str, notify=changed)
    def name(self):
        return self._active

    @Property(bool, constant=True)
    def readOnly(self):
        return True

    @Property("QVariantMap", notify=changed)
    def telemetry(self):
        provider = self._providers.get(self._active)
        return dict(provider.telemetry) if provider else unavailable_telemetry(self._active)

    @Property(str, notify=changed)
    def error(self):
        provider = self._providers.get(self._active)
        return provider.error if provider else ""

    @Property(bool, notify=changed)
    def available(self):
        provider = self._providers.get(self._active)
        return bool(provider and provider.available)

    def take_armed(self):
        """The chosen protocol's ARM changes (one reader: the flight journal); what the others said is let go."""
        taken = {name: provider.take_armed() for name, provider in self._providers.items()}
        return taken.get(self._active, ([], None, None))

    @Slot(str, result=bool)
    def select(self, name):
        if name not in self._providers:
            return False
        if name != self._active:
            self._active = name
            self._settings.setValue(self.SETTINGS_KEY, name)
            self._settings.sync()
            self._throttle.flush()
        return True

    def _provider_changed(self):
        provider = self.sender()
        if provider is None or provider.name == self._active:
            self._throttle.request()

    def _publish(self):
        self.published += 1
        self._fields.update(self.telemetry)
        self.changed.emit()
