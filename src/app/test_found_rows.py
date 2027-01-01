"""found_rows: one row a camera in «Пристрої», with what the search learnt (owner, 2027-01-01)."""

import camera_outgoing
import found_rows
from found_rows import rows

ID = "e3822a30" + "0" * 24
MAC, CHIP = "02:37:f2:00:00:01", "0123456789abcdef"
ME, OTHER = "a" * 16, "b" * 16


def seen(host, **more):
    item = {"host": host, "openipc": True, "identityVerified": True, "identity": {"soc": "ssc30kq", "sensor": "imx335"}}
    item["identity"]["firmware"] = "Uhiles 2.1.54"
    return dict(item, **more)


def saved(did="62a764" + "1" * 26, state="found", host="192.168.1.127", **more):
    item = {"id": did, "host": host, "name": "", "displayName": did[:6].upper(), "onboardingState": state}
    return dict(item, archived=False, openipcIdentity={"platform": "ssc30kq"}, **more)


def nobody(_found):
    return None


def test_the_lan_and_the_tunnel_are_one_camera_with_its_own_code():
    found = [seen("10.47.1.1", cameraId=ID, mac=MAC), seen("192.168.1.127", cameraId=ID, mac=MAC, chip=CHIP)]
    (row,) = rows([saved()], found, nobody)
    assert row["code"] == "E3822A" and row["id"].startswith("62a764")
    assert row["what"] == "SSC30KQ · IMX335 · Uhiles 2.1.54"
    assert row["where"] == "Домашня мережа 192.168.1.127 · також через тунель"
    assert row["camera"]["chip"] == CHIP and row["camera"]["mac"] == MAC
    # Not saved: one row too, worked with at its LAN address.
    (row,) = rows([], found, nobody)
    assert row["id"] == "" and row["camera"]["host"] == "192.168.1.127" and row["code"] == "E3822A"
    # On the home screen: no row for its tunnel address either.
    assert rows([saved(state="ready")], found, nobody) == []


def test_two_cameras_are_never_joined():
    same = [seen("192.168.1.10", mac=MAC), seen("192.168.1.11", mac=MAC)]
    assert len(rows([], same, nobody)) == 2, "one factory MAC on two cameras of one network"
    assert (
        len(
            rows(
                [],
                [seen("192.168.1.10", cameraId=ID, chip=CHIP), seen("10.47.1.1", cameraId=ID, chip="f0" * 8)],
                nobody,
            )
        )
        == 2
    )
    assert len(rows([], [seen("192.168.1.10", mac=MAC), seen("10.47.1.1", mac=MAC)], nobody)) == 1


def test_what_is_not_known_is_not_said():
    locked = {"host": "192.168.1.50", "openipc": False, "authRequired": True, "identity": {}}
    (row,) = rows([], [locked, {"host": "192.168.1.1", "identity": {}}], nobody)
    assert (row["what"], row["busy"], row["code"]) == ("", "", "") and row["where"] == "Домашня мережа 192.168.1.50"
    assert found_rows.what({"platform": "hi3516ev300", "firmware": "2.6.06.17"}) == "HI3516EV300 · OpenIPC 2.6.06.17"
    (row,) = rows([saved()], [], nobody)
    assert not row["seen"] and row["what"] == "SSC30KQ" and row["code"] == "62A764"
    (row,) = rows([], [seen("10.47.1.1")], nobody)
    assert row["where"] == "Через тунель 10.47.1.1"


def test_a_name_the_pilot_gave_stays():
    (row,) = rows([dict(saved(), name="Крило", displayName="Крило")], [seen("192.168.1.127", cameraId=ID)], nobody)
    assert row["code"] == "Крило"


def test_another_station_on_the_camera_is_said_and_this_one_is_not():
    def busy(**pilot):
        return rows(
            [], [seen("192.168.1.127", pilot=dict({"id": OTHER, "name": "", "armed": False}, **pilot))], nobody, ME
        )[0]["busy"]

    assert busy(name="Ноутбук") == "зараз на зв’язку з іншою станцією «Ноутбук»"
    assert busy(armed=True) == "зараз у польоті на іншій станції", "only when the flight controller says so"
    assert busy(id=ME) == ""


def test_the_cameras_own_word_about_its_pilot():
    note = (
        "now=100\nat=%s\narmed=%s\npilot=%s\ns_id=" + ME + "\ns_name=ПК 1\ns_owner=" + OTHER + "\ns_owner_name=ПК 2\n"
    )
    assert camera_outgoing.parse_pilot(note % (99, "u", OTHER)) == {"id": OTHER, "name": "ПК 2", "armed": False}
    assert camera_outgoing.parse_pilot(note % (99, "1", ME)) == {"id": ME, "name": "ПК 1", "armed": True}
    assert camera_outgoing.parse_pilot(note % (99, "0", "c" * 16))["name"] == "", "a name of somebody else is not taken"
    for old in (note % (90, "1", OTHER), note % (99, "0", ""), "now=100\n", ""):
        assert camera_outgoing.parse_pilot(old) == {}
    assert "key" not in camera_outgoing.PILOT_COMMAND
