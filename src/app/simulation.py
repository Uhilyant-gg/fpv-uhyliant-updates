"""«Симуляція польотних показників»: every data source of the flight screen can show simulated values.

While the simulation is on, setup_sim.SetupSimRuntime gives each source (telemetry, link, Starlink,
group server, presets...) its simulated values; the source returns them instead of its own, so the
OSD, map, warnings, landing area, top bar and panels all agree with each other and with the teaching
video. Nothing is sent anywhere and nothing is written: the flight log runs only with a real camera.

A source takes part by mixing in Simulated and starting a getter with:

    if (v := self.simulated('details')) is not NOT_SIMULATED:
        return v
"""

from __future__ import annotations

NOT_SIMULATED = object()


class Simulated:
    """Mixin for a QObject with a `changed` signal."""

    _simulation = None  # a function giving {property name: value}, or None

    def simulate(self, values):
        """Start (a function giving the values) or stop (None) showing simulated values."""
        if values is None and self._simulation is None:
            return
        self._simulation = values
        self.changed.emit()

    @property
    def simulating(self):
        return self._simulation is not None

    def simulated(self, name):
        if self._simulation is None:
            return NOT_SIMULATED
        values = self._simulation() or {}
        return values[name] if name in values else NOT_SIMULATED


def wire(sim, targets):
    """Keeps each target (name -> QObject with Simulated) on the simulation while it is active."""

    def apply():
        on = sim.active
        for name, target in targets.items():
            if on:
                if target.simulating:
                    target.changed.emit()
                else:
                    target.simulate(lambda n=name: sim.values(n))
            else:
                target.simulate(None)

    sim.changed.connect(apply)
    return apply
