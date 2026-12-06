"""The camera chip's temperature and when it is too hot (owner, 2026-12-06: amber from 80 °C, red from 90 °C).

Read on the camera: ``ipcinfo --temp`` first, else majestic's /metrics (no login on the camera itself)
``node_hwmon_temp_celsius`` — the official OpenIPC firmware of 2026-12 publishes it there.
"""

from __future__ import annotations

WARM_C = 80  # amber: hot, still working
HOT_C = 90  # red: the chip slows down or resets near 100 °C

# One line for a shell (≤ 127 characters: the agent's temp_cmd buffer); the first number it prints is the °C.
COMMAND = (
    "ipcinfo --temp 2>/dev/null|grep .||wget -qO- http://127.0.0.1/metrics|"
    "sed -n 's/^node_hwmon_temp_celsius[^ ]* //p'|head -1"
)
