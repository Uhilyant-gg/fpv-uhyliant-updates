"""Which camera needs a firmware update: the row's «Потрібно оновити» (owner, 2.0.44 tests)."""

from firmware_updates import device_rows, newest_build

CATALOG = [
    {"platform": "ssc30kq", "sensor": "imx335", "variant": "fpv", "channel": "stable", "build": "2026-10-01"},
    {"platform": "ssc30kq", "sensor": "imx335", "variant": "fpv", "channel": "stable", "build": "2026-11-20"},
    {"platform": "ssc30kq", "sensor": "imx335", "variant": "fpv", "channel": "nightly", "build": "2026-12-03"},
]


def cam(cid, firmware="", state="ready", verified=True, **extra):
    identity = {"verified": verified, "platform": "ssc30kq", "sensor": "imx335", "firmware": firmware}
    return {"id": cid, "displayName": "Кам " + cid, "onboardingState": state, "openipcIdentity": identity, **extra}


def test_the_newest_stable_build_wins_over_a_nightly():
    assert newest_build(CATALOG, "SSC30KQ", "imx335")["build"] == "2026-11-20"


def test_each_camera_says_whether_it_needs_an_update():
    rows = device_rows(
        [
            cam("1", "OpenIPC 2026-10-01", active=True),
            cam("2", "OpenIPC 2026-11-20"),
            cam("3", state="pending-firmware"),
            cam("4", "OpenIPC master"),
            cam("5", "x", verified=False),
            cam("6", archived=True),
        ],
        CATALOG,
        True,
    )
    states = {r["id"]: (r["state"], r["text"]) for r in rows}
    assert states["1"] == ("needed", "Є новіша: 2026-11-20")
    assert states["2"] == ("current", "Остання версія")
    assert states["3"][0] == "needed"
    assert states["4"] == ("unknown", "Версію не порівняти"), "no date: the station does not guess"
    assert states["5"][0] == "unknown"
    assert "6" not in states
    assert rows[0]["active"] is True and rows[0]["name"] == "Кам 1"


def test_without_the_catalog_nothing_is_called_old():
    rows = device_rows([cam("1", "OpenIPC 2026-01-01")], [], False)
    assert rows[0]["state"] == "unknown" and rows[0]["text"] == "Нові версії ще не перевірено"


def test_a_firmware_older_than_the_station_was_checked_with_may_not_fly():
    # Owner (2.0.45 tests): the station does not let an out-of-date camera fly; no catalog is needed for it,
    # and a firmware without a date is never blocked.
    rows = device_rows([cam("1", "OpenIPC 2024-05-01"), cam("2", "OpenIPC master")], [], False)
    states = {r["id"]: (r["state"], r["text"]) for r in rows}
    assert states["1"] == ("required", "Застаріла прошивка: оновіть перед польотом (потрібна від 01.01.2025)")
    assert states["2"][0] == "unknown"
