"""The camera chip's temperature and when it is too hot (owner, 2026-12-06: amber from 80 °C, red from 90 °C).

Read on the camera: ``ipcinfo --temp`` first, else majestic's /metrics (no login on the camera itself)
``node_hwmon_temp_celsius`` — the official OpenIPC firmware of 2026-12 publishes it there.
"""

from __future__ import annotations

WARM_C = 80  # amber: hot, still working
HOT_C = 90  # red: the chip slows down or resets near 100 °C
# The camera eases its video by itself from here (agent level 1: a lighter preset — bitrate −25 %, ≤30 frames), and
# gives it back only HEAT_BACK_C under it (no flapping). Owner 2026-12-16 («Автоперевірка 2.1.31», proposal 1): from
# 87 °C, not 90 °C — E3822A ran 87–88 °C with peaks at 90. Level 2 (−50 %) from EASE_HOT_C.
EASE_C = 87
EASE_HOT_C = 100
HEAT_BACK_C = 5  # = uhagent.c HEAT_BACK_DC

# One line for a shell (≤ 127 characters: the agent's temp_cmd buffer); the first number it prints is the °C.
COMMAND = (
    "ipcinfo --temp 2>/dev/null|grep .||wget -qO- http://127.0.0.1/metrics|"
    "sed -n 's/^node_hwmon_temp_celsius[^ ]* //p'|head -1"
)
