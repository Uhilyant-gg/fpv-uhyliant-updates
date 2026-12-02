"""The teaching flight's data, moment by moment, as read from the teaching video (demo/demo-track.json,
made by tools/build_demo_video.py).

The video is one lap; each lap ends with a 45° turn hidden in the seam's fade, so eight laps fly round
the pilot and the map track closes. state(t) gives everything the flight screen shows at second t of the
simulation (t counts from the moment the teaching video started, like the video players do).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

EARTH_M = 6371000.0
FALLBACK = {
    'rate': 1,
    'duration': 40.0,
    'home': {'lat': 50.4105, 'lon': 30.1210},
    'lapTurnDeg': -45.0,
    'laps': 8,
    'samples': [[float(t), 15.0 * t * 0.7, 15.0 * t * 0.7, 30.0, 45.0, 0.0, -25.0, 15.0, 0.0] for t in range(40)],
}


def _lerp(a, b, f):
    return a + (b - a) * f


def _lerp_deg(a, b, f):
    d = (b - a + 540) % 360 - 180
    return (a + d * f) % 360


class DemoTrack:
    def __init__(self, path=None):
        data = None
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8')) if path else None
        except (OSError, ValueError):
            data = None
        data = data if data and data.get('samples') else FALLBACK
        self.rate = float(data.get('rate', 10))
        self.duration = float(data.get('duration', len(data['samples']) / self.rate))
        self.samples = data['samples']
        self.turn = float(data.get('lapTurnDeg', -45.0))
        self.laps = int(data.get('laps', 8))
        self.home_lat = float(data['home']['lat'])
        self.home_lon = float(data['home']['lon'])
        last = self.samples[-1]
        rate = self.rate
        # One lap's way from its start to the next lap's start (one step further than the last sample).
        heading = math.radians(last[4])
        self.step = (last[1] + last[7] * math.sin(heading) / rate, last[2] + last[7] * math.cos(heading) / rate)
        # Where each lap starts, the octagon put round the pilot (its centre at home).
        corners, x, y = [], 0.0, 0.0
        for k in range(self.laps):
            corners.append((x, y))
            dx, dy = self._rotate(self.step, k * self.turn)
            x, y = x + dx, y + dy
        cx = sum(c[0] for c in corners) / len(corners)
        cy = sum(c[1] for c in corners) / len(corners)
        self.corners = [(c[0] - cx, c[1] - cy) for c in corners]

    @staticmethod
    def _rotate(v, degrees):
        """Turns a (east, north) vector by `degrees` the way a heading turns (clockwise seen from above)."""
        a = math.radians(degrees)
        e, n = v
        return (e * math.cos(a) + n * math.sin(a), -e * math.sin(a) + n * math.cos(a))

    def _sample(self, t):
        pos = (t % self.duration) * self.rate
        i = int(pos)
        f = pos - i
        a = self.samples[i % len(self.samples)]
        b = self.samples[(i + 1) % len(self.samples)] if i + 1 < len(self.samples) else a
        out = [_lerp(a[k], b[k], f) for k in range(len(a))]
        out[4] = _lerp_deg(a[4], b[4], f)
        return out

    def latlon(self, east, north):
        lat = self.home_lat + math.degrees(north / EARTH_M)
        lon = self.home_lon + math.degrees(east / (EARTH_M * math.cos(math.radians(self.home_lat))))
        return lat, lon

    def state(self, t: float) -> dict:
        t = max(0.0, t)
        lap = int(t // self.duration) % self.laps
        _, east, north, alt, heading, roll, pitch, speed, climb = self._sample(t)
        rot = lap * self.turn
        de, dn = self._rotate((east, north), rot)
        e, n = self.corners[lap][0] + de, self.corners[lap][1] + dn
        heading = (heading + rot) % 360
        lat, lon = self.latlon(e, n)
        h = math.radians(heading)
        return {
            'east': e,
            'north': n,
            'up': alt,
            'heading': heading,
            'yaw': heading,
            'roll': roll,
            'pitch': pitch,
            'groundSpeed': speed,
            'velocityNorth': speed * math.cos(h),
            'velocityEast': speed * math.sin(h),
            'climb': climb,
            'latitude': lat,
            'longitude': lon,
            'homeLatitude': self.home_lat,
            'homeLongitude': self.home_lon,
            'homeDistance': math.hypot(e, n),
            'homeBearing': math.degrees(math.atan2(-e, -n)) % 360,
        }
