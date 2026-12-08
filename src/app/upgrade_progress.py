"""What the camera is doing while it writes new firmware, in simple Ukrainian (owner, 2026-12-08: «потрібно
відображати реальні дії камери»).

OpenIPC's sysupgrade writes its log to /tmp/uh-sysupgrade.log (camera_reflash reads its tail every few seconds) and,
since its RAM hand-off (v1.0.92+), serves the same log over plain HTTP while SSH is gone. Each known line becomes one
short Ukrainian step («Записую прошивку · 45 %»); a line the station does not know is shown as the camera said it (the
window shows it grey, under the step). Nothing here talks to the camera: parse() only reads text.
"""

from __future__ import annotations

import re

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# sysupgrade's dd writes: «Written: 45% (3.1 of 6.8 MB)»; flashcp -v: «Writing data: 640k/2048k (31%)».
WRITTEN = re.compile(r"^Written:\s*(\d{1,3})%")
FLASHCP = re.compile(r"^(Erasing blocks|Writing data|Verifying data)\b.*?\((\d{1,3})%\)")
ERASEALL = re.compile(r"^Erasing .*?(\d{1,3})\s*% complete")

# (what the line contains, lower case; «=…»: the whole line, a section title — the banner's «Kernel	3.18» is not one) → (stage, Ukrainian). The first match from the top wins.
STAGES = (
    ("nothing was flashed", "failed", "Камера не записала прошивку й перезапускається зі старою"),
    ("nothing was written", "failed", "Камера відмовилась записати прошивку, нічого не змінено"),
    ("unconditional reboot", "reboot", "Камера перезапускається з новою прошивкою"),
    ("update complete", "reboot", "Прошивку записано, камера перезапускається"),
    ("rebooting", "reboot", "Камера перезапускається"),
    ("firmware updated", "written", "Прошивку записано, перевіряю записане"),
    ("kernel updated", "written", "Ядро записано"),
    ("rootfs updated", "written", "Систему записано"),
    ("settings staged", "settings", "Зберігаю налаштування камери"),
    ("settings carried over", "settings", "Налаштування камери збережено"),
    ("erase overlay", "erase", "Стираю старі налаштування камери"),
    ("=overlayfs", "erase", "Стираю старі налаштування камери"),
    ("writing ", "write", "Записую прошивку у флеш-пам’ять"),
    ("update firmware from", "write", "Записую прошивку у флеш-пам’ять"),
    ("firmware (split nor image)", "write", "Записую прошивку у флеш-пам’ять"),
    ("split nor layout", "write", "Записую прошивку у флеш-пам’ять"),
    ("update rootfs from", "rootfs", "Записую систему камери (rootfs)"),
    ("=rootfs", "rootfs", "Записую систему камери (rootfs)"),
    ("update kernel from", "kernel", "Записую ядро камери"),
    ("=kernel", "kernel", "Записую ядро камери"),
    ("verifying rootfs", "verify", "Перевіряю прошивку перед записом"),
    ("=verify", "verify", "Перевіряю прошивку перед записом"),
    ("follow it from another machine", "ram", "Камера перейшла в режим запису: вхід по SSH закрито"),
    ("ssh, the webui", "ram", "Камера перейшла в режим запису: вхід по SSH закрито"),
    ("handing pid 1", "ram", "Камера переходить у режим запису"),
    ("flashing from ram", "ram", "Камера записує прошивку з пам’яті"),
    ("moving the flash phase into ram", "ram", "Камера переходить у режим запису"),
    ("stop services", "stop", "Камера зупиняє відео й служби, звільняє пам’ять"),
    ("majestic stopped", "stop", "Камера зупиняє відео й служби, звільняє пам’ять"),
    ("ram left to flash", "stop", "Камера звільнила пам’ять для запису"),
    ("synchronizing time", "check", "Камера звіряє годинник"),
    ("new version, going to update", "check", "Прошивка підходить камері, починаю"),
    ("same version", "check", "Прошивка підходить камері, починаю"),
    ("soc ok", "check", "Перевіряю, чи прошивка підходить камері"),
    ("platform ok", "check", "Перевіряю, чи прошивка підходить камері"),
    ("updating:", "check", "Перевіряю, чи прошивка підходить камері"),
    ("local archive unpacked", "unpack", "Архів прошивки розпаковано"),
    ("unpacking", "unpack", "Розпаковую архів прошивки"),
    ("archive:", "unpack", "Розпаковую архів прошивки"),
    ("openipc system updater", "start", "Камера запустила оновлення прошивки"),
)
FLASHCP_STAGE = {
    "erasing blocks": ("erase-flash", "Стираю місце під прошивку"),
    "writing data": ("write", "Записую прошивку у флеш-пам’ять"),
    "verifying data": ("written", "Перевіряю записане"),
}
DETAIL_MAX = 160


def lines(log) -> list:
    """The log as plain lines: colour codes gone, flashcp's \\r updates split, empty lines dropped."""
    text = ANSI.sub("", str(log or "")).replace("\r", "\n")
    return [x.strip() for x in text.split("\n") if x.strip()]


def _stage(line):
    low = line.lower()
    found = FLASHCP.match(line)
    if found:
        stage, text = FLASHCP_STAGE[found.group(1).lower()]
        return stage, text
    if ERASEALL.match(line):
        return "erase", "Стираю старі налаштування камери"
    for key, stage, text in STAGES:
        if (low == key[1:]) if key.startswith("=") else (key in low):
            return stage, text
    return None


def _percent(line):
    for pattern in (WRITTEN, FLASHCP, ERASEALL):
        found = pattern.match(line)
        if found:
            return max(0, min(100, int(found.groups()[-1])))
    return -1


def parse(log, previous=None) -> dict:
    """{"stage", "text", "percent" (-1 unknown), "detail"} for the newest lines of the log.

    stage/text: the newest line the station knows (a «Written: N%» line belongs to the stage before it); when the
    window of lines holds none, the previous answer's stage stays. percent: only from the very last line (an old
    percent is never shown as current). detail: the camera's own last line, as it said it."""
    previous = previous or {}
    seen = lines(log)
    out = {
        "stage": previous.get("stage", ""),
        "text": previous.get("text", ""),
        "percent": -1,
        "detail": seen[-1][:DETAIL_MAX] if seen else str(previous.get("detail", "")),
    }
    for line in reversed(seen):
        if WRITTEN.match(line):
            continue  # its stage is the line above it
        known = _stage(line)
        if known:
            out["stage"], out["text"] = known
            break
    if seen:
        out["percent"] = _percent(seen[-1])
    if out["percent"] >= 0 and not out["text"]:
        out["stage"], out["text"] = "write", "Записую прошивку у флеш-пам’ять"
    return out


def follow_urls(log) -> list:
    """The «http://addr[:port]/» lines sysupgrade prints before its RAM hand-off (where it serves its log)."""
    return re.findall(r"http://([0-9.]+)(?::(\d+))?/", ANSI.sub("", str(log or "")))


def megabytes(size: int) -> str:
    return f"{size / 1048576:.1f}".replace(".", ",")
