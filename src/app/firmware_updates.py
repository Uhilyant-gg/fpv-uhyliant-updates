"""Which camera needs a firmware update (owner, 2.0.44 tests: with several devices, a «Потрібно оновити»
button lights up on the one that needs it).

Pure: built from the station's devices and the official OpenIPC catalog. A camera's firmware is called
old only when both it and the newest build carry a date to compare; otherwise the station says it
cannot compare instead of guessing.
"""

import re
from datetime import date

import firmware_pin

STABLE_CHANNELS = {"stable", "release"}

# The oldest camera firmware this station release was checked with (owner, 2.0.45 tests: the station does not
# let an out-of-date camera fly). Raise it in a release once a newer firmware is verified with the station.
# A camera whose firmware carries no date is never blocked: the station says it cannot compare instead.
MIN_FIRMWARE_DATE = date(2025, 1, 1)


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
        and x.get("sensor") in (str(sensor or "").lower(), "*")
        and (not variant or x.get("variant") == variant)
    ]
    if not matches and variant == "fpv":
        # OpenIPC's real catalog (2026-12) has no «fpv» build: the station installs «lite» then.
        return newest_build(catalog, platform, sensor, "lite")
    if not matches:
        return None
    stable = [x for x in matches if str(x.get("channel") or "").lower() in STABLE_CHANNELS]
    pool = stable or matches
    return max(pool, key=lambda x: (_date(x.get("build")) or date.min, str(x.get("build") or "")))


def device_rows(devices, catalog, catalog_ready):
    """One row per camera: {id, name, active, firmware, state, text}; state is required (too old to fly) /
    needed / current / unknown."""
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
        elif _date(firmware) is not None and _date(firmware) < MIN_FIRMWARE_DATE:
            row.update(
                state="required",
                text="Застаріла прошивка: оновіть перед польотом (потрібна від "
                + MIN_FIRMWARE_DATE.strftime("%d.%m.%Y")
                + ")",
            )
        elif firmware_pin.pinned(identity.get("platform")):
            # The station installs only its pinned build (owner, 2026-12-06): no catalog needed, newer builds
            # in OpenIPC's catalog are never offered.
            pin = firmware_pin.pinned(identity.get("platform"))
            same = firmware_pin.matches(firmware, pin)
            if same is None:
                row.update(state="unknown", text="Версію прошивки ще не прочитано")
            elif same:
                row.update(state="current", text="Перевірена версія " + firmware_pin.label(pin))
            else:
                row.update(
                    state="needed",
                    text="Прошивка не перевірена — перепрошийте (потрібна " + firmware_pin.label(pin) + ")",
                )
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
