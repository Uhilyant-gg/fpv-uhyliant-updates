"""Firmware licences on the station (owner 2026-12-21; tools/meet_worker/licence.js, docs REMOTE_OPERATIONS_CONCEPT
«Firmware licences»).

One licence = flashing one NEW camera with Uhiles; the camera is bound to it for good, so updating, re-flashing and
recovering it later cost nothing. The station asks only before writing a camera that is not bound yet («Прошивка
використає 1 ліцензію (залишиться N−1)»); an update of a camera that already runs Uhiles never asks and never calls
the cloud. Nothing here ever touches a flight: it is asked only by the flash paths (camera_reflash, camera_flash).

A camera is known by its chip's own serial (camera_identity: SigmaStar's eFuse id, read with its MACs; it survives
any reflash or new MAC), and by its MAC (U-Boot's ethaddr, eth0 on OpenIPC) when the chip tells none; a camera bound
before by its MAC stays bound (every key it has counts). The cloud gets only a hash of it. Offline: a camera bound before (this PC remembers
the account's bound cameras) is flashed as usual; a new one needs the cloud, said plainly. While the cloud has
licences off (its LICENCES var), every flash is free as before.

The developer account (the cloud's DEVELOPER_EMAILS) flashes free and sees «Панель розробника»: grant / take back by
e-mail, balances and history, prices and packs, the «безкоштовно» (tester) status. No payment yet: the cloud's stub
says «оплата ще не підключена».
"""

from __future__ import annotations

import hashlib
import threading
import uuid

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import cloud_api
import gui_offload
from camera_identity import chip_of, known_macs, normalize_chip, normalize_mac
from json_store import read_json_dict, write_json_atomic

EVERY_MS = 10 * 60_000
TEXT = {
    "none": "Ліцензій немає (0): нову камеру прошити не можна. Оплата з’явиться пізніше — поки що ліцензії "
    "видає розробник. Камери, прошиті раніше, оновлюються як завжди.",
    "signin": "Ліцензії живуть у хмарному акаунті: увійдіть у нього («Акаунт»), щоб прошити нову камеру. Камери, "
    "прошиті раніше, оновлюються й без цього.",
    "offline": "Нова камера потребує зв’язку з хмарою (ліцензія). Підключіть інтернет і спробуйте ще раз. Камери, "
    "прошиті раніше, оновлюються й без інтернету.",
    "update": "Оновіть станцію: хмара вже не працює з цією версією.",
    "bound": "Ця камера вже має ліцензію: прошивка безкоштовна.",
    "developer": "Акаунт розробника: ліцензію не буде витрачено.",
    "free": "Безкоштовний акаунт: ліцензію не буде витрачено.",
    "spend": "Прошивка використає 1 ліцензію (залишиться {left}).",
    "payment": "Оплата ще не підключена: поки що ліцензії видає розробник.",
}
ADMIN_TEXT = {
    "developer": "Це може лише акаунт розробника.",
    "email": "Перевірте пошту.",
    "bad request": "Перевірте числа.",
    "session": "Увійдіть у хмарний акаунт.",
    "offline": "Немає зв’язку з хмарою.",
    "too many": "Забагато запитів. Зачекайте.",
}


def device_key(mac) -> str:
    mac = normalize_mac(mac)
    return "mac:" + mac if mac else ""


def chip_key(chip) -> str:
    chip = normalize_chip(chip)
    return "chip:" + chip if chip else ""


def camera_hashes(item, macs=(), chip="") -> list:
    """Every key a camera is known by, the chip serial first (the one a new binding uses), then its MACs."""
    chips = [c for c in (normalize_chip(chip), chip_of(item or {})) if c]
    macs = [m for m in (normalize_mac(x) for x in list(macs) + sorted(known_macs(item or {}))) if m]
    keys = [chip_key(c) for c in dict.fromkeys(chips)] + [device_key(m) for m in dict.fromkeys(macs)]
    return [device_hash(k) for k in keys]


def device_hash(key: str) -> str:
    """What the cloud gets of a camera: never the MAC itself."""
    return hashlib.sha256(("uh-device\n" + key).encode("utf-8")).hexdigest()


class LicenceClient(cloud_api.CloudClient):
    def info(self) -> dict:
        return self._call("GET", "/v1/licence/info")

    def bound(self, device: str) -> bool:
        return bool(self._call("GET", "/v1/licence/device?d=" + device).get("bound"))

    def me(self, session) -> dict:
        return self._call("GET", "/v1/licence/me", token=session.token)

    def use(self, session, device: str, label: str = "") -> dict:
        return self._call("POST", "/v1/licence/use", {"device": device, "label": label}, session.token)

    def buy(self, session, licences: int) -> dict:
        return self._call("POST", "/v1/licence/buy", {"licences": int(licences)}, session.token)

    def admin(self, session, action: str, body=None) -> dict:
        if body is None:
            return self._call("GET", "/v1/licence/admin/" + action, token=session.token)
        return self._call("POST", "/v1/licence/admin/" + action, body, session.token)


class Licences(QObject):
    changed = Signal()
    _done = Signal(object)

    def __init__(self, url, session, devices, cache_path, run_async=True, client=None):
        """session(): the cloud account's signed-in cloud_api.Session or None (cloud_runtime.current_session)."""
        super().__init__()
        self._client = client or (LicenceClient(url) if url else None)
        self._session_of, self._devices, self._path = session, devices, cache_path
        self._run_async = run_async
        self._lock = threading.Lock()
        self._cache = read_json_dict(cache_path)
        self._offline = False
        self._who = ""
        self._admin = {"accounts": [], "history": [], "email": "", "message": "", "busy": False}
        self._done.connect(lambda finish: finish())
        self._timer = QTimer(self)
        self._timer.setInterval(EVERY_MS)
        self._timer.timeout.connect(self.refresh)

    # --- the cache (this PC): what the cloud said last, per account ----------------------------------------
    def _email(self):
        """The signed-in account as of the last refresh (cheap: QML reads it often; the key store is read there)."""
        return self._who

    def _session(self):
        try:
            return self._session_of() if self._client is not None else None
        except Exception:  # noqa: BLE001 - no key store: signed out
            return None

    def _mine(self, email=None) -> dict:
        email = self._email() if email is None else email
        return dict((self._cache.get("accounts") or {}).get(email) or {}) if email else {}

    def _store(self, email, mine=None, info=None):
        with self._lock:
            if info is not None:
                self._cache["info"] = info
            if email and mine is not None:
                accounts = dict(self._cache.get("accounts") or {})
                accounts[email] = mine
                self._cache["accounts"] = accounts
            cache = dict(self._cache)
        try:
            write_json_atomic(self._path, cache)
        except OSError:
            pass  # only a cache: the cloud is asked again

    def _bound_here(self, hashes, email=None) -> bool:
        bound = set(self._mine(email).get("bound") or [])
        return any(h in bound for h in hashes)

    # --- what QML sees -----------------------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def on(self):
        """The cloud has licences on (last known): before that the station flashes as always."""
        return bool((self._cache.get("info") or {}).get("on"))

    @Property(bool, notify=changed)
    def developer(self):
        return bool(self._mine().get("developer"))

    @Property(bool, notify=changed)
    def free(self):
        return bool(self._mine().get("free"))

    @Property(int, notify=changed)
    def balance(self):
        return int(self._mine().get("balance") or 0)

    @Property(bool, notify=changed)
    def signedIn(self):
        return bool(self._email())

    @Property(str, notify=changed)
    def label(self):
        """«Ліцензії: N» beside the account; "" while licences are off and this is not the developer."""
        mine = self._mine()
        if not mine or not (self.on or mine.get("developer")):
            return ""
        if mine.get("developer") or mine.get("free"):
            return "Ліцензії: без обмежень"
        return "Ліцензії: %d" % int(mine.get("balance") or 0)

    @Property("QVariantList", notify=changed)
    def history(self):
        return list(self._mine().get("history") or [])

    @Property("QVariantList", notify=changed)
    def packs(self):
        return list((self._cache.get("info") or {}).get("packs") or [])

    @Property(str, notify=changed)
    def currency(self):
        return str((self._cache.get("info") or {}).get("currency") or "UAH")

    @Property(str, notify=changed)
    def paymentText(self):
        return TEXT["payment"]

    # --- asking the cloud ----------------------------------------------------------------------------------------
    def _background(self, job, finish):
        def work():
            try:
                outcome = job()
            except cloud_api.CloudError as error:
                outcome = error
            except Exception:  # noqa: BLE001 - said as no answer
                outcome = cloud_api.Offline()
            self._done.emit(lambda: finish(outcome))

        if self._run_async:
            gui_offload.spawn(work)  # Thread.start() held the screen for 5.2 s on a slow PC (2026-12-28)
        else:
            work()

    @Slot()
    def start(self):
        self.refresh()
        self._timer.start()

    @Slot()
    def follow(self):
        """The cloud account changed something: asked again only when another account is signed in (or none)."""
        session = self._session()
        if (session.email if session is not None else "") != self._who:
            self.refresh()

    @Slot()
    def refresh(self):
        if self._client is None:
            return
        session = self._session()
        who = session.email if session is not None else ""
        if who != self._who:
            self._who = who
            self.changed.emit()

        def job():
            info = self._client.info()
            mine = self._client.me(session) if session is not None else None
            return info, mine, session.email if session is not None else ""

        def finish(outcome):
            if isinstance(outcome, cloud_api.CloudError):
                self._offline = isinstance(outcome, cloud_api.Offline)
            else:
                info, mine, email = outcome
                self._offline = False
                self._store(email, mine, info)
            self.changed.emit()

        self._background(job, finish)

    def _device(self, device_id):
        return next((x for x in getattr(self._devices, "items", []) if x.get("id") == device_id), {}) or {}

    @Slot(str, bool, result="QVariantMap")
    def questionFor(self, device_id, updating=False):
        """The line under «Камеру буде прошито…»: {text, blocked}. An update asks nothing."""
        if updating or self._client is None:
            return {"text": "", "blocked": False}
        mine = self._mine()
        if not self.on and not mine.get("developer"):
            return {"text": "", "blocked": False}
        hashes = camera_hashes(self._device(str(device_id or "")))
        if hashes and self._bound_here(hashes):
            return {"text": TEXT["bound"], "blocked": False}
        if not self.signedIn:
            return {"text": TEXT["signin"], "blocked": True}
        if mine.get("developer"):
            return {"text": TEXT["developer"], "blocked": False}
        if mine.get("free"):
            return {"text": TEXT["free"], "blocked": False}
        if not mine:
            return {"text": TEXT["offline"], "blocked": True}
        left = int(mine.get("balance") or 0)
        if left < 1:
            return {"text": TEXT["none"], "blocked": True}
        return {"text": TEXT["spend"].format(left=left - 1), "blocked": False}

    def use(self, device_id="", macs=(), ours=False, chip="") -> str:
        """Right before a camera is written (a flash thread; blocks). "" = go on; otherwise why not, for the window.
        ours: the camera already runs Uhiles (an update): never asked, never counted."""
        if ours or self._client is None:
            return ""
        item = self._device(str(device_id or ""))
        hashes = camera_hashes(item, macs, chip)
        session = self._session()
        email = session.email if session is not None else ""
        if hashes and self._bound_here(hashes, email):
            return ""
        # The chip serial when known, else the MAC; neither (a rare adapter case): a key of its own, so the flash is still counted once.
        device = hashes[0] if hashes else device_hash("unknown:" + uuid.uuid4().hex)
        name = str(item.get("displayName") or item.get("name") or "")[:60]
        try:
            if session is None:
                if not self._client.info().get("on"):
                    return ""
                return "" if any(self._client.bound(h) for h in hashes) else TEXT["signin"]
            answer = self._client.use(session, device, name)
        except cloud_api.CloudError as error:
            if error.code == "none":
                self._update_balance(email, 0)
                return TEXT["none"]
            if error.code == "update":
                return TEXT["update"]
            if error.code in ("session", "gone"):
                return TEXT["signin"]
            # Offline or the cloud broken: a camera bound before goes on; a new one only while licences are off.
            return "" if not self.on else TEXT["offline"]
        mine = self._mine(email)
        if answer.get("reason") != "off":
            mine["bound"] = list(dict.fromkeys(list(mine.get("bound") or []) + [device] + hashes))
        if "balance" in answer:
            mine["balance"] = int(answer.get("balance") or 0)
        self._store(email, mine)
        self._done.emit(self.refresh)
        return ""

    def _update_balance(self, email, balance):
        mine = self._mine(email)
        mine["balance"] = balance
        self._store(email, mine)
        self._done.emit(self.changed.emit)

    @Slot(int, result=str)
    def buy(self, licences):
        """«Купити»: no payment yet (the cloud's stub)."""
        return TEXT["payment"]

    # --- «Панель розробника» -------------------------------------------------------------------------------------
    @Property("QVariantList", notify=changed)
    def adminAccounts(self):
        return list(self._admin["accounts"])

    @Property("QVariantList", notify=changed)
    def adminHistory(self):
        return list(self._admin["history"])

    @Property(str, notify=changed)
    def adminEmail(self):
        return self._admin["email"]

    @Property(str, notify=changed)
    def adminMessage(self):
        return self._admin["message"]

    @Property(bool, notify=changed)
    def adminBusy(self):
        return self._admin["busy"]

    def _admin_call(self, work, said=""):
        session = self._session()
        if session is None or self._client is None:
            self._admin["message"] = ADMIN_TEXT["session"]
            self.changed.emit()
            return
        self._admin.update(busy=True, message="")
        self.changed.emit()
        email = self._admin["email"]

        def job():
            work(session)
            accounts = self._client.admin(session, "accounts").get("accounts") or []
            history = self._client.admin(session, "history?email=" + email).get("history") if email else []
            info = self._client.info()
            return accounts, history, info

        def finish(outcome):
            self._admin["busy"] = False
            if isinstance(outcome, cloud_api.CloudError):
                self._admin["message"] = ADMIN_TEXT.get(outcome.code, "Хмара відмовила: " + outcome.code)
            else:
                accounts, history, info = outcome
                self._admin.update(accounts=accounts, history=history or [], message=said)
                self._store("", None, info)
            self.changed.emit()
            self.refresh()

        self._background(job, finish)

    @Slot()
    def adminLoad(self):
        self._admin_call(lambda session: None)

    @Slot(str)
    def adminShow(self, email):
        self._admin["email"] = str(email or "").strip().lower()
        self.adminLoad()

    @Slot(str, int)
    def adminGrant(self, email, n):
        self._admin["email"] = str(email or "").strip().lower()
        self._admin_call(
            lambda s: self._client.admin(s, "grant", {"email": email, "n": int(n)}), "Видано %d → %s" % (n, email)
        )

    @Slot(str, int)
    def adminTake(self, email, n):
        self._admin["email"] = str(email or "").strip().lower()
        self._admin_call(
            lambda s: self._client.admin(s, "take", {"email": email, "n": int(n)}), "Забрано %d у %s" % (n, email)
        )

    @Slot(str, bool)
    def adminFree(self, email, on):
        self._admin["email"] = str(email or "").strip().lower()
        said = ("%s прошиває безкоштовно" if on else "%s знову витрачає ліцензії") % email
        self._admin_call(lambda s: self._client.admin(s, "free", {"email": email, "on": bool(on)}), said)

    @Slot(str, "QVariantList")
    def adminPrices(self, currency, packs):
        """packs: [{licences, price}] (price "" = not set yet)."""
        body = {
            "currency": str(currency or "UAH"),
            "packs": [{"licences": int(p.get("licences") or 0), "price": p.get("price")} for p in packs],
        }
        self._admin_call(lambda s: self._client.admin(s, "prices", body), "Ціни збережено")
