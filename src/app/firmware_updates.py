"""Which camera needs a firmware update (owner, 2.0.44 tests: with several devices, a «Потрібно оновити»
button lights up on the one that needs it).

Pure: built from the station's devices and the official OpenIPC catalog. A camera's firmware is called
old only when both it and the newest build carry a date to compare; otherwise the station says it
cannot compare instead of guessing.
"""

import re
from datetime import date

STABLE_CHANNELS = {"stable", "release"}


def _date(text):
    """The newest YYYY-MM-DD (or YYYYMMDD) date in a version string, or None."""
    found = []
    for y, m, d in re.findall(r"(20\d\d)[-.]?(\d\d)[-.]?(\d\d)", str(text or "")):
        try:
            found.append(date(int(y), int(m), int(d)))
        except ValueError:
            continue
    return max(found) if found else None


def newest_build(catalog, platform, sensor, variant="fpv"):
    """The build the station would install: the stable channel first, then the newest date."""
    matches = [
        x
        for x in catalog or []
        if x.get("platform") == str(platform or "").lower()
        and x.get("sensor") == str(sensor or "").lower()
        and (not variant or x.get("variant") == variant)
    ]
    if not matches:
        return None
    stable = [x for x in matches if str(x.get("channel") or "").lower() in STABLE_CHANNELS]
    pool = stable or matches
    return max(pool, key=lambda x: (_date(x.get("build")) or date.min, str(x.get("build") or "")))


def device_rows(devices, catalog, catalog_ready):
    """One row per camera: {id, name, active, firmware, state, text}; state is needed / current / unknown."""
    rows = []
    for device in devices or []:
        if device.get("archived"):
            continue
        identity = device.get("openipcIdentity") or {}
        firmware = " ".join(
            str(identity.get(k) or "").strip() for k in ("firmware", "version") if str(identity.get(k) or "").strip()
        )
        row = {
            "id": device.get("id", ""),
            "name": device.get("displayName") or device.get("name") or device.get("host") or "Камера",
            "active": device.get("active") is True,
            "firmware": firmware or "ще не прочитано",
        }
        if device.get("onboardingState") == "pending-firmware":
            row.update(state="needed", text="Нова камера: потрібна прошивка")
        elif identity.get("verified") is not True:
            row.update(state="unknown", text="Камеру ще не перевірено")
        elif not catalog_ready:
            row.update(state="unknown", text="Нові версії ще не перевірено")
        else:
            build = newest_build(catalog, identity.get("platform"), identity.get("sensor"))
            have, latest = _date(firmware), _date((build or {}).get("build"))
            if build is None:
                row.update(state="unknown", text="Для цієї камери немає прошивки в каталозі")
            elif have is None or latest is None:
                row.update(state="unknown", text="Версію не порівняти")
            elif latest > have:
                row.update(state="needed", text="Є новіша: " + str(build.get("build")))
            else:
                row.update(state="current", text="Остання версія")
        rows.append(row)
    return rows
