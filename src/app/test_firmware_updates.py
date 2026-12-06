"""Which camera needs a firmware update: the row's «Потрібно оновити» (owner, 2.0.44 tests)."""

from firmware_updates import device_rows, newest_build

CATALOG = [
    {"platform": "hi3516ev300", "sensor": "imx335", "variant": "fpv", "channel": "stable", "build": "2026-10-01"},
    {"platform": "hi3516ev300", "sensor": "imx335", "variant": "fpv", "channel": "stable", "build": "2026-11-20"},
    {"platform": "hi3516ev300", "sensor": "imx335", "variant": "fpv", "channel": "nightly", "build": "2026-12-03"},
]


def cam(cid, firmware="", state="ready", verified=True, platform="hi3516ev300", **extra):
    identity = {"verified": verified, "platform": platform, "sensor": "imx335", "firmware": firmware}
    return {"id": cid, "displayName": "Кам " + cid, "onboardingState": state, "openipcIdentity": identity, **extra}


def test_the_newest_stable_build_wins_over_a_nightly():
    assert newest_build(CATALOG, "HI3516EV300", "imx335")["build"] == "2026-11-20"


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


def test_a_pinned_chip_is_compared_only_with_its_pinned_build():
    # Owner (2026-12-06): the station installs one checked build; newer catalog builds are never offered.
    newer = [{"platform": "ssc30kq", "sensor": "*", "variant": "lite", "channel": "stable", "build": "2027-01-01"}]
    rows = device_rows(
        [
            cam("1", "2.6.12.05-lite", platform="ssc30kq"),
            cam("2", "2.6.12.05", platform="ssc30kq"),
            cam("3", "2.6.11.20-lite", platform="ssc30kq"),
            cam("4", "2.6.12.05-ultimate", platform="ssc30kq"),
            cam("5", "", platform="ssc30kq"),
            cam("6", "2.6.12.055", platform="ssc30kq"),
        ],
        newer,
        True,
    )
    states = {r["id"]: (r["state"], r["text"]) for r in rows}
    assert states["1"] == ("current", "Перевірена версія 2.6.12.05-lite")
    assert states["2"][0] == "current"
    assert states["3"] == ("needed", "Прошивка не перевірена — перепрошийте (потрібна 2.6.12.05-lite)")
    assert states["4"][0] == "needed", "another variant of the same day is another build"
    assert states["5"] == ("unknown", "Версію прошивки ще не прочитано")
    assert states["6"][0] == "needed"
    assert (
        device_rows([cam("1", "2.6.11.20", platform="ssc30kq")], [], False)[0]["state"] == "needed"
    ), "no catalog needed for a pinned chip"


def test_the_pin_replaces_the_catalog_for_its_chip_and_notes_a_newer_build():
    import firmware_pin

    catalog = [
        {"platform": "ssc30kq", "variant": "lite", "build": "nightly-20270101-aaaaaaa"},
        {"platform": "hi3516ev300", "variant": "lite", "build": "x"},
    ]
    out, newer = firmware_pin.apply(catalog)
    ssc = [x for x in out if x["platform"] == "ssc30kq"]
    assert ssc == [firmware_pin.PINNED["ssc30kq"]] and len(ssc[0]["sha256"]) == 64
    assert ssc[0]["url"].startswith("https://github.com/OpenIPC/firmware/releases/download/")
    assert {"platform": "hi3516ev300", "variant": "lite", "build": "x"} in out
    assert newer == {"ssc30kq": "nightly-20270101-aaaaaaa"}
