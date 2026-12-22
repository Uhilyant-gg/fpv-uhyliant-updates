"""The height over the take-off point while the drone stands on the ground.

Betaflight, INAV and ArduPilot set it to 0 when the motors arm; until then the barometer wanders with the air pressure
(bench 2.1.47, bug 5: 1–2 m on the table), and a Betaflight with GPS gives its height over the sea. A drone that has not
armed yet is at its take-off point: 0. One that landed keeps its height unless it is back there. An armed drone's height,
and one whose arm state is not known, is never touched."""

from __future__ import annotations

GROUND_DRIFT_M = 3.0  # landed and this near the take-off height: at the take-off point, the rest is the barometer


class GroundHeight:
    def __init__(self):
        self._flown = False

    def note_armed(self, armed):
        self._flown = self._flown or armed is True

    def over_take_off(self, height, armed):
        """height: what the controller says (m), None unknown; armed: True / False / None (unknown, or an old answer)."""
        if height is None or armed is not False:
            return height
        return 0.0 if not self._flown or abs(height) < GROUND_DRIFT_M else height
