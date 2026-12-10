"""«Налаштування польотного екрана»: the flight screen without a drone, to arrange the OSD, presets and windows.

Owner decisions (2026-12-05): option «А» — no panel over the video, «Вийти» and «OSD, пресети, пороги» on the
flight bar, a small note in a corner; and «також повністю прибрати всі симуляції звідси» — nothing here
pretends to be a drone, a link, Starlink or a flight. The station's own data sources show what they really
have (no drone: nothing). Only the OSD gets fixed sample numbers (PLACEHOLDER), so its elements can be placed;
they never change and never reach the map, the track, the warnings or the flight log. Flights with trouble
are tried on the virtual camera (tools/virtual_camera).
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

# What the OSD shows while setting up: one still moment of a flight, level, no position (no map, no track).
PLACEHOLDER = {
    'connected': True,
    'provider': 'setup',
    'armed': True,
    'flightMode': 'ACRO',
    'batteryVoltage': 16.2,
    'current': 17.7,
    'batteryRemaining': 78,
    'consumedMah': 396,
    'cellCount': 4,
    'cellVoltage': 4.05,
    'gpsFix': 3,
    'satellites': 16,
    'hdop': 0.8,
    'altitude': 30.4,
    'relativeAltitude': 30.4,
    'groundSpeed': 17.4,
    'climb': 0.0,
    'heading': 353,
    'yaw': 353,
    'homeDistance': 872,
    'homeBearing': 251,
    'roll': 0.0,
    'pitch': 0.0,
    'rssi': 80,
    'rssiDbm': -62,
    'linkQuality': 98,
    'freshness': {},
    'health': 'ok',
}


class SetupScreen(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False

    @Slot()
    def start(self):
        if not self._active:
            self._active = True
            self.changed.emit()

    @Slot()
    def stop(self):
        if self._active:
            self._active = False
            self.changed.emit()

    @Property(bool, notify=changed)
    def active(self):
        return self._active

    @Property('QVariantMap', notify=changed)
    def telemetry(self):
        """The OSD's sample numbers while setting up; empty otherwise."""
        return dict(PLACEHOLDER) if self._active else {}

    @Property('QVariantMap', constant=True)
    def sample(self):
        """The same still numbers for the «Налаштування OSD» preview while no drone sends any (always there)."""
        return dict(PLACEHOLDER)

    @Property('QVariantMap', notify=changed)
    def video(self):
        """The OSD's «Відео» element while setting up: the photo stands for a playing video."""
        return {'state': 'playing', 'streamId': 'setup'} if self._active else {}
