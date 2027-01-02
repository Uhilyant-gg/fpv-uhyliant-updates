"""Where a camera already belongs: another server of this account, its cloud group or the account itself.

Two uses. The first sign-in on a PC opens the group that has the account's cameras (``choose_server``): before it the
station opened «Локально», saw the group's camera in the network and offered to flash it. And a camera the search found
that is already somebody's is said so (``CameraHome.place``), never «нова» and never flashed over.

What is known comes from the account's own document (the cameras of its local servers) and from the cloud's groups.
``GET /v1/group/mine`` names the account's cameras in every group; a cloud from before that (2.1.53) says only the
groups' names, but gives each group to a plain read, so there the cameras are counted from those.
Only hashes of the cameras' keys are kept (licences.camera_hashes), in ``people/<account>/cloud.json``.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

import cloud_api
import cloud_groups
from licences import camera_hashes
from plain_names import plain_texts

GROUPS_EVERY_S = 600  # the account's groups are asked again so often (CloudAccount.syncNow)


# --- what the cloud knows (worker thread) ------------------------------------------------------------------------
def ask_groups(client, session) -> dict:
    """{'groups': [{'id', 'name', 'code', 'cameras': [{'id', 'by', 'me'}] or None (not told), 'whole': the other members'
    cameras are among them}], 'owned': [keys]}.
    Raises CloudError only when the list itself cannot be had."""
    answer = client._call("GET", "/v1/group/mine", token=session.token)
    groups = []
    for entry in plain_texts(list(answer.get("groups") or [])):
        group = {"id": str(entry.get("id") or ""), "name": str(entry.get("name") or ""), "code": "", "cameras": None}
        group.update(whole=False, role=str(entry.get("role") or ""))
        if isinstance(entry.get("cameras"), list):
            group["cameras"] = [{"id": str(c), "by": "", "me": True} for c in entry["cameras"]]
        else:
            try:
                view = client._call("GET", "/v1/group/%s?since=-1" % group["id"], token=session.token).get("group")
            except cloud_api.CloudError:
                view = None
            if isinstance(view, dict):
                view = plain_texts(view)
                group.update(code=str(view.get("code") or ""), cameras=group_cameras(view), whole=True)
        groups.append(group)
    return {"groups": groups, "owned": [str(c) for c in answer.get("cameras") or []]}


def group_cameras(view) -> list:
    """The cameras of a group's view: [{'id', 'by': the owner's call sign, 'me': this account's own}]."""
    me, names = view.get("me") or "", {m.get("id"): str(m.get("callsign") or "") for m in view.get("members") or []}
    return [
        {"id": str(c.get("id") or ""), "by": names.get(c.get("owner"), ""), "me": bool(me) and c.get("owner") == me}
        for c in sorted(view.get("cameras") or [], key=lambda c: str(c.get("id") or ""))
    ]


# --- the account's document ---------------------------------------------------------------------------------------
def _values(items, kind) -> dict:
    return {k[len(kind) :]: i["v"] for k, i in (items or {}).items() if k.startswith(kind) and (i or {}).get("v")}


def _added_here(value) -> bool:
    """A camera somebody added: not a deleted or archived one, nor one a search only heard («found»), which the
    document holds too (as Account.has_own_cameras)."""
    state = (value.get("identity") or {}).get("onboardingState") or "ready"
    return not value.get("archived") and state in ("ready", "adding")


def document_cameras(items) -> dict:
    """{a camera's key: [the local servers it was added on]}."""
    out = {}
    for place, value in _values(items, "device:").items():
        if not _added_here(value):
            continue
        for key in camera_hashes({"openipcIdentity": value.get("identity") or {}}):
            homes = out.setdefault(key, [])
            if place.partition(":")[0] not in homes:
                homes.append(place.partition(":")[0])
    return out


def _same_side(server, group) -> bool:
    return not group.get("role") or (server.get("mode") == "owner") == (group["role"] == "owner")


def match_groups(servers, groups) -> dict:
    """{server id: the cloud's group}. By the invitation code where the cloud tells it, then by the name (of two with
    one name by whose group it is), then a server with no name yet with the only group left; otherwise never by
    guess: a server that is left over may be of a group the account has left."""
    norm = cloud_groups.norm_code
    left = {k: v for k, v in servers.items() if v.get("mode") in ("owner", "member") and norm(v.get("code"))}
    free, out = list(groups or []), {}
    for same in (
        lambda v, g: bool(norm(g["code"])) and norm(v.get("code")) == norm(g["code"]),
        lambda v, g: bool(g["name"]) and v.get("name") == g["name"] and _same_side(v, g),
        lambda v, g: bool(g["name"]) and v.get("name") == g["name"],
        lambda v, g: not v.get("name") and len(free) == 1 and _same_side(v, g),
    ):
        for sid in list(left):
            found = [g for g in free if same(left[sid], g)]
            if len(found) == 1:
                out[sid] = found[0]
                free.remove(found[0])
                del left[sid]
    return out


def choose_server(items, answer) -> str:
    """The server a PC opens after its first sign-in, '' only when the account has none to open. answer:
    ``ask_groups`` or None. (Left alone it would be the first one by its id, which means nothing.)"""
    servers = _values(items, "server:")
    groups = (answer or {}).get("groups") or []
    matched = match_groups(servers, groups)
    counts = {sid: sum(c["me"] for c in g["cameras"]) for sid, g in matched.items() if g["cameras"] is not None}
    best = max(counts, key=counts.get, default="")
    if best and counts[best]:
        return best
    # Cameras in a group that cannot be told from another one of the same name: the newest of those servers.
    named = {g["name"] for g in groups if g not in matched.values() and any(c["me"] for c in g["cameras"] or ())}
    twins = [sid for sid, v in servers.items() if sid not in matched and v.get("name") and v["name"] in named]
    if twins:
        return max(twins, key=lambda sid: int(servers[sid].get("created") or 0))
    # Not told: a group is the better guess only when no local server has a camera to show.
    local = {sid: 0 for sid, v in servers.items() if v.get("mode") == "local"}
    for place, value in _values(items, "device:").items():
        if place.partition(":")[0] in local and _added_here(value):
            local[place.partition(":")[0]] += 1
    # (of equal ones the oldest)
    home = max(local, key=lambda sid: (local[sid], -int(servers[sid].get("created") or 0)), default="")
    if home and local[home]:
        return home
    gone = answer is not None and len(matched) == len(groups)  # every group is known: a server left over has none
    unknown = [
        sid
        for sid, v in servers.items()
        if v.get("mode") in ("owner", "member")
        and v.get("code")
        and sid not in counts
        and not (gone and sid not in matched and cloud_groups.is_cloud_code(v["code"]))
    ]
    return max(unknown, key=lambda sid: int(servers[sid].get("created") or 0), default=home)


def summary(items, answer, before=None, whole=True) -> dict:
    """What this PC keeps to say where a camera belongs. answer None: the groups stay as they were known; whole False:
    ``items`` are not the account's whole document, so its cameras stay as they were known. A group that did not answer
    keeps its cameras, and one the cloud told only the account's own cameras of keeps the other members' (``learnt``)."""
    out = {"devices": document_cameras(items) if whole else (before or {}).get("devices") or {}}
    if answer is None:
        out.update({k: (before or {}).get(k) or [] for k in ("groups", "owned")})
        return out
    sids = {g["id"]: sid for sid, g in match_groups(_values(items, "server:"), answer["groups"]).items()}
    known = {g.get("id"): g.get("cameras") or [] for g in (before or {}).get("groups") or []}
    out["groups"] = []
    for g in answer["groups"]:
        cameras, old = g["cameras"], known.get(g["id"], [])
        if cameras is None:
            cameras = old
        elif not g.get("whole"):
            own = {c["id"] for c in cameras}
            cameras = cameras + [c for c in old if not c["me"] and c["id"] not in own]
        cameras = sorted(
            cameras, key=lambda c: c["id"]
        )  # one order (group_cameras): what is the same is not saved again
        if cameras:
            out["groups"].append(
                {"id": g["id"], "name": g["name"], "server": sids.get(g["id"], ""), "cameras": cameras}
            )
    out["owned"] = answer["owned"]
    return out


def learnt(homes, view, server) -> dict:
    """``homes`` with the group that is open now, as the cloud showed it to this station: all its members' cameras are
    known afterwards too, when another server is open."""
    if not homes or not view.get("id") or not isinstance(view.get("cameras"), list):
        return homes
    group = {"id": view["id"], "name": str(view.get("name") or ""), "server": server, "cameras": group_cameras(view)}
    groups = list(homes.get("groups") or [])
    at = next((n for n, g in enumerate(groups) if g.get("id") == view["id"]), len(groups))
    groups[at : at + 1] = [group] if group["cameras"] else []
    return dict(homes, groups=groups)


# --- what the pilot reads ---------------------------------------------------------------------------------------
class CameraHome(QObject):
    """``place(camera)`` → {} (nobody's: a new camera) or {'mine', 'title', 'where', 'text', 'why', 'access'}. ``why``:
    said instead of the question about flashing ('' = it may be flashed); ``access``: said where the station asks for the camera's password."""

    changed = Signal()

    def __init__(self, account, homes, group):
        """homes: () -> ``summary`` kept on this PC; group: () -> the cloud group's view of the active server or {}."""
        super().__init__()
        self._account, self._homes, self._group, self._revision = account, homes, group, 0

    @Slot()
    def refresh(self):
        self._revision += 1
        self.changed.emit()

    @Property(int, notify=changed)
    def revision(self):
        """Read by a QML binding next to ``place``: asked again when what is known has changed."""
        return self._revision

    @Slot("QVariant", result="QVariantMap")
    def place(self, camera) -> dict:
        """camera: a found one (discovered) or a saved record."""
        if hasattr(camera, "toVariant"):
            camera = camera.toVariant()
        camera = dict(camera or {})
        chip = camera.get("chip") or (camera.get("openipcIdentity") or {}).get("seenChip") or ""
        keys = set(camera_hashes(camera, [camera.get("mac")], chip))
        if not keys:
            return {}
        active, view, homes = self._account.activeId, self._group() or {}, self._homes() or {}
        found = next((c for c in group_cameras(view) if c["id"] in keys), None)
        if found:
            return self._said(found, str(view.get("name") or ""), True)
        for group in homes.get("groups") or []:
            here = group.get("id") == view.get("id") if view.get("id") else group.get("server") == active
            if here and view:
                continue  # the group itself, read just now, does not have it any more
            found = next((c for c in group.get("cameras") or [] if c["id"] in keys), None)
            if found:
                return self._said(found, group["name"], here)
        names = {s["id"]: s["name"] for s in self._account.servers}
        for key in keys:
            for sid in (homes.get("devices") or {}).get(key) or []:
                if sid != active and sid in names:
                    return self._made(
                        True,
                        "Ця камера вже у вашому акаунті: «%s»." % names[sid],
                        "Відкрийте цей сервер у «Сервери» — камера там.",
                        "видаліть її на тому сервері",
                        "Ваш сервер «%s»" % names[sid],
                    )
        if keys & set(homes.get("owned") or ()):
            # In no group and on no server any more (deleted, or taken out of the group): it is free to be flashed.
            where = "Ця камера вже була у вашому акаунті."
            out = self._made(True, where, "", "")
            return dict(out, text=where + " Після «Додати» станція перевірить її.", why="", access=where)
        return {}

    def _said(self, camera, name, here):
        whose = "Ця камера вже" if camera["me"] or not camera["by"] else "Камера пілота %s вже" % camera["by"]
        how = (
            "Доступ до неї з’явиться сам, коли станція під’єднається до групи (якщо камеру не скидали)."
            if here
            else "Відкрийте цю групу в «Сервери» — камера там."
        )
        short = "Група «%s»" % name + ("" if camera["me"] or not camera["by"] else " · камера пілота " + camera["by"])
        return self._made(camera["me"], "%s у вашій групі «%s»." % (whose, name), how, "приберіть її з групи", short)

    @staticmethod
    def _made(mine, text, how, free, short=""):
        again = "Прошити її наново: %s або «Прошити через адаптер»." % free
        return {
            "mine": mine,
            "title": "Знайдено вашу камеру" if mine else "Знайдено камеру групи",
            "where": text,
            "short": short,  # the same in two words, for a row that says more («Пристрої»)
            "text": text + " Перепрошивати її не треба.",
            "why": "%s Станція її не перепрошиває. %s %s" % (text, how, again),
            "access": "%s %s" % (text, how),
        }
