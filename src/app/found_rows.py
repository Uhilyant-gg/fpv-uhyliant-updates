"""«Пристрої»: one row for one camera, with everything the search learnt about it (owner, 2027-01-01: «мало інформації про
те, що знайдено», and one camera stood there twice: at its address in the LAN and at the one in the tunnel).

Pure: the saved records and what the search found go in, the rows of the window come out. What is not known is left out,
never guessed."""

from __future__ import annotations

from camera_identity import normalize_chip, normalize_mac, valid_id
from connections_runtime import in_tunnel
from devices import auto_name, camera_code

WAITING = ("found", "adding")  # saved records that wait in «Пристрої», not on the home screen


def _id(item) -> str:
    value = str(item.get("cameraId") or "")
    return value if valid_id(value) else ""


def same_camera(a, b) -> bool:
    """Two found addresses are one camera: by the chip's serial, else by the id the station wrote on it, else by the MAC.
    A MAC alone joins only an address of the LAN with one of the tunnel: cameras leave the factory with one and the same
    MAC, so two of them in one network are two cameras."""
    for read in (lambda x: normalize_chip(x.get("chip")), _id):
        one, two = read(a), read(b)
        if one and two:
            return one == two
    mac = normalize_mac(a.get("mac"))
    return bool(mac) and mac == normalize_mac(b.get("mac")) and in_tunnel(a.get("host")) != in_tunnel(b.get("host"))


def camera_like(item) -> bool:
    """Routers and PCs get no row (owner 2026-12-23)."""
    return bool(item.get("openipc") or item.get("authRequired"))


def what(identity) -> str:
    """«SSC30KQ · IMX335 · Uhiles 2.1.54», of what is known."""
    identity = identity or {}
    firmware = str(identity.get("firmware") or "").strip()
    if firmware and not firmware.lower().startswith(("uhiles", "openipc")):
        firmware = "OpenIPC " + firmware
    chip = str(identity.get("soc") or identity.get("platform") or "").strip().upper()
    return " · ".join(x for x in (chip, str(identity.get("sensor") or "").strip().upper(), firmware) if x)


def where(hosts) -> str:
    near = [h for h in hosts if h and not in_tunnel(h)]
    far = [h for h in hosts if h and in_tunnel(h)]
    if near:
        return "Домашня мережа " + ", ".join(near) + (" · також через тунель" if far else "")
    return "Через тунель " + ", ".join(far) if far else ""


def busy(pilot, me) -> str:
    """The station the camera itself names as its pilot (camera_outgoing.parse_pilot). Its link stays after the flight
    screen is closed, so «у польоті» is said only when the flight controller says «armed»."""
    pilot = pilot or {}
    if not pilot.get("id") or pilot["id"] == me:
        return ""
    name = " «%s»" % pilot["name"] if pilot.get("name") else ""
    return ("зараз у польоті на іншій станції" if pilot.get("armed") else "зараз на зв’язку з іншою станцією") + name


def _groups(discovered) -> list:
    groups: list = []
    for item in discovered:
        home = next((g for g in groups if any(same_camera(item, x) for x in g)), None)
        if home is None:
            groups.append([item])
        else:
            home.append(item)
    return groups


def _first(members, key):
    return next((x[key] for x in members if x.get(key)), "")


def _row(saved, members, me) -> dict:
    """members: the camera at every address it answered at, the one to work with first."""
    main = members[0] if members else {}
    camera_id = next((_id(x) for x in members if _id(x)), "")
    camera = dict(saved or main)
    for key, value in (("chip", _first(members, "chip")), ("mac", _first(members, "mac"))):
        if value:
            camera[key] = value
    code = camera_code(camera_id) if camera_id else ""
    if saved and (not code or not auto_name(saved.get("name"), saved.get("host"))):
        code = str(saved.get("displayName") or "")
    told = max((what(x.get("identity")) for x in members), key=len, default="")
    hosts = [x.get("host") for x in members] or [(saved or {}).get("host")]
    return {
        "id": saved["id"] if saved else "",
        "state": saved["onboardingState"] if saved else "",
        "seen": bool(members),
        "camera": camera,
        "code": code,
        "what": told or what((saved or {}).get("openipcIdentity")),
        "where": where(hosts),
        "busy": busy(next((x["pilot"] for x in members if x.get("pilot")), {}), me),
    }


def rows(items, discovered, saved_for, me="") -> list:
    """The records that wait for «Додати», then the cameras with no record yet. saved_for(found) → its saved record or
    None (devices_routeaware); me: this station's id on a camera ('' = it has none)."""
    hosts = {x.get("host"): x for x in items}
    waiting = {x["id"]: [] for x in items if x.get("onboardingState") in WAITING and not x.get("archived")}
    fresh = []
    for group in _groups([x for x in discovered if camera_like(x)]):
        group.sort(key=lambda x: (not x.get("identityVerified"), in_tunnel(x.get("host"))))
        owners = [hosts[x["host"]] for x in group if x.get("host") in hosts]
        owners += [s for s in map(saved_for, group) if s and not s.get("archived")]
        record = next((s for s in owners if s["id"] in waiting), None)
        if record:
            waiting[record["id"]].extend(group)
        elif not owners:  # else on the home screen, or in the archive at this very address
            fresh.append(group)
    saved = {x["id"]: x for x in items}
    return [_row(saved[did], members, me) for did, members in waiting.items()] + [_row(None, g, me) for g in fresh]
