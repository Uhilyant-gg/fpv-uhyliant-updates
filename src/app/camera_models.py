"""The camera models the station knows: one catalogue, and the answer «may our firmware be written to this camera».

A new camera is added by a line here, its pinned image (firmware_pin.OWN) and the checks on the real board
(docs/ADD_CAMERA_UA.md), not by new code. Only a «supported» model is ever written to, and only when the camera's chip
AND its sensor are known: a wrong chip's image can brick a board, a wrong sensor's leaves it without video.

    supported     checked on real hardware, an image is pinned
    known         we know what it is; there is no checked image yet, nothing is written
    (not listed)  unknown to the station, nothing is written

RAM and flash of the models that are not supported yet are from OpenIPC's pages and sources, not from a board: they are
for people and the read-only report (camera_report), no code decides by them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SUPPORTED, KNOWN = "supported", "known"


@dataclass(frozen=True)
class Model:
    chip: str
    sensor: str
    family: str  # the chip family (the firmware repository's uhyliant/families)
    state: str
    ram_mb: int
    flash_mb: int = 16
    pin: str = ""  # the key of its image in firmware_pin.OWN (version, SHA-256, the agent's md5); "" = no image

    @property
    def id(self) -> str:
        return f"{self.chip}-{self.sensor}"

    @property
    def name(self) -> str:
        return f"{self.chip.upper()} з сенсором {self.sensor.upper()}"


MODELS = (
    Model("ssc30kq", "imx335", "infinity6e", SUPPORTED, ram_mb=256, pin="ssc30kq"),
    Model("ssc338q", "imx335", "infinity6e", KNOWN, ram_mb=256),
    Model("ssc30kd", "imx335", "infinity6e", KNOWN, ram_mb=128),
    Model("ssc377de", "imx335", "infinity6c", KNOWN, ram_mb=128),
    Model("ssc377qe", "imx335", "infinity6c", KNOWN, ram_mb=256),
)

# The camera's own word about its sensor, never `ipcinfo --short-sensor` (it probes the sensor while the video runs and
# hung the real camera, camera_inspect): U-Boot's setting, and the driver that is loaded (sensor_imx335_mipi).
SENSOR_COMMAND = (
    "echo \"env $(fw_printenv -n sensor 2>/dev/null)\"; "
    "sed -n 's/^sensor_\\([a-z0-9]*\\)_.*/driver \\1/p' /proc/modules 2>/dev/null; true"
)


def supported() -> tuple[Model, ...]:
    return tuple(m for m in MODELS if m.state == SUPPORTED)


def chip_name(text) -> str:
    """A whole chip name («ssc30kq»), or "": a family («ssc33x»), nothing or rubbish names no chip."""
    lines = str(text or "").strip().splitlines()
    value = lines[0].strip().lower() if lines else ""
    return value if re.fullmatch(r"[a-z]{2,}\d[a-z0-9]*", value) and not value.endswith("x") else ""


def sensor_name(text) -> str:
    """The sensor («imx335» from «IMX335», «imx335_fpv»), or "" for nothing, «auto» and the like."""
    lines = str(text or "").strip().splitlines()
    word = re.split(r"[^a-z0-9]", lines[0].strip().lower())[0] if lines else ""
    if not re.fullmatch(r"[a-z]+\d[a-z0-9]*", word):
        return ""
    known = next((m.sensor for m in MODELS if re.fullmatch(m.sensor + r"[a-z]*", word)), "")
    return known or word


def sensors_said(text) -> set[str]:
    """Every sensor the camera named (SENSOR_COMMAND's answer): more than one = its own words do not agree."""
    found = re.findall(r"(?m)^(?:env|driver) +(\S+)", str(text or ""))
    return {name for name in map(sensor_name, found) if name}


def find(chip, sensor) -> Model | None:
    chip, sensor = chip_name(chip), sensor_name(sensor)
    return next((m for m in MODELS if m.chip == chip and m.sensor == sensor), None)


def candidates(chip="") -> tuple[Model, ...]:
    """The supported models a camera can be: all of them while its chip is not known."""
    return tuple(m for m in supported() if chip_name(chip) in ("", m.chip))


def cable_model(env) -> tuple[Model | None, str]:
    """For the adapter and the programmer: (the model whose image is written, "") or (None, why nothing is written).

    U-Boot's settings are all these ways have, and a vendor's or a damaged U-Boot may not name the chip or the sensor.
    What it names must be supported; what it does not name is taken from the catalogue only while a single supported
    model is left. With two of them nothing is guessed."""
    env = env or {}
    soc, chip = str(env.get("soc") or "").strip().lower(), chip_name(env.get("soc"))
    sensor = sensor_name(env.get("sensor"))
    if soc and not chip and not soc.endswith("x"):  # a word that is no chip we can read: not the same as silence
        return None, refusal("", sensor)
    if chip and not candidates(chip):
        return None, refusal(chip, sensor)
    fits = [m for m in candidates(chip) if sensor in ("", m.sensor)]
    if len(fits) == 1:
        return fits[0], ""
    if chip or (sensor and not fits):
        return None, refusal(chip or supported()[0].chip, sensor)
    return None, refusal("", sensor)


def supported_text() -> str:
    """«SSC30KQ з сенсором IMX335», every supported model."""
    return ", ".join(m.name for m in supported())


NOTHING = "Нічого не записано."


def refusal(chip, sensors) -> str:
    """Why our firmware must not be written to a camera with this chip and these sensors (a name or what
    ``sensors_said`` gave), in one or two plain sentences; "" = it may be."""
    chip = chip_name(chip)
    sensors = {sensor_name(sensors)} - {""} if isinstance(sensors, str) else set(sensors or ())
    chips = {m.chip for m in supported()}
    if not chip:
        return f"Станція не змогла визначити чип камери. {NOTHING} Чужа прошивка може зіпсувати плату."
    if chip not in chips:
        if any(m.chip == chip for m in MODELS):
            return f"Камеру з чипом {chip.upper()} станція знає, але перевіреної прошивки Uhiles для неї ще немає. {NOTHING}"
        return f"Чип цієї камери — {chip.upper()}: прошивки Uhiles для нього немає. {NOTHING}"
    if not sensors:
        return f"Станція не змогла визначити сенсор камери. {NOTHING} З чужим сенсором камера лишилася б без відео."
    if len(sensors) > 1:
        named = " і ".join(sorted(s.upper() for s in sensors))
        return f"Камера називає різні сенсори: {named}. {NOTHING} Перезапустіть камеру й спробуйте ще раз."
    sensor = next(iter(sensors))
    if not any(m.chip == chip and m.sensor == sensor for m in supported()):
        ours = ", ".join(m.sensor.upper() for m in supported() if m.chip == chip)
        return (
            f"Сенсор цієї камери — {sensor.upper()}: прошивка Uhiles для {chip.upper()} поки лише з {ours}. {NOTHING}"
            " З іншим сенсором камера лишилася б без відео."
        )
    return ""
