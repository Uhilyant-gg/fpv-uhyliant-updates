"""The cloud account of the current pilot: turning it on, signing in on another PC and keeping them in step.

Everything that blocks (network, scrypt, files, the key store) runs in one thread (gui_offload.Worker); what touches
the screen's objects comes back through ``_done``. Without the cloud's address (no worker in this build) the station
works as before. Nothing here logs a password, a key or the data.

Kept on this PC: ``people/<account>/cloud.json`` (the e-mail, the version and the hashes of what was agreed; no
secrets) and in the key store (Windows Credential Manager) the session, so each PC is signed in once.
Scheme «Б» (owner 2026-12-21): no encryption on the PC and no recovery code; a forgotten password is set anew by a
letter's code and the account's data stays in the cloud.
"""

from __future__ import annotations

import time
import uuid

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths
import cloud_api
import cloud_doc
from gui_offload import Worker
from json_store import read_json_dict, write_json_atomic

EVERY_MS = 60_000
SOON_MS = 3_000
MIN_PASSWORD = 8

TEXT = {
    "offline": "Немає зв’язку з хмарою: працюємо з копією на цьому ПК.",
    "auth": "Пошта або пароль неправильні.",
    "exists": "У хмарі вже є акаунт з цією поштою, але з іншим паролем. Введіть той пароль.",
    "closed": "Ця пошта не дозволена в хмарі (список ACCOUNT_EMAILS).",
    "code": "Код із листа неправильний або вже не діє.",
    "no mail": "Листи ще не налаштовані (ключ Brevo).",
    "mail": "Лист не відправився. Спробуйте ще раз.",
    "too many": "Забагато спроб. Зачекайте годину.",
    "session": "Пароль змінено на іншому ПК — введіть новий пароль.",
    "too big": "Дані акаунта завеликі для хмари.",
    "gone": "Хмара більше не має цього акаунта. Введіть пароль станції — вона створить його знову зі своєї копії "
    "(код прийде на пошту).",
    "update": "Оновіть станцію: хмара вже не працює з цією версією.",
}


class CloudAccount(QObject):
    changed = Signal()
    restartRequested = Signal()
    _done = Signal(object)

    def __init__(self, account, data, vault, url, pc_id_path, idle=lambda: True, folder=None, run_async=True):
        super().__init__()
        self._account, self.data, self._vault, self._idle = account, data, vault, idle
        self._client = cloud_api.CloudClient(url) if url else None
        self._folder = folder or app_paths.personal_data
        self._run_async = run_async
        self._worker = Worker("cloud") if run_async else None
        self._done.connect(lambda finish: finish())
        self._busy, self._offline, self._session_over, self._waiting = False, False, False, False
        self._message, self._synced_at, self._code_sent = "", 0, False
        self._restart_waits = False
        self._gone, self._confirm = False, None  # _confirm: (e-mail, password) while a new account waits for its code
        data.pc_id = self._pc_id(pc_id_path)
        self._timer = QTimer(self)
        self._timer.setInterval(EVERY_MS)
        self._timer.timeout.connect(self.syncNow)
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.setInterval(SOON_MS)
        self._soon.timeout.connect(self.syncNow)

    @staticmethod
    def _pc_id(path) -> str:
        value = read_json_dict(path).get("id")
        if not value:
            value = uuid.uuid4().hex[:16]
            try:
                write_json_atomic(path, {"id": value})
            except OSError:
                pass
        return str(value)

    def start(self):
        if self.available:
            self._timer.start()
            self._soon.start()

    @Slot()
    def soon(self):
        """Something changed here: the next sync in a moment."""
        if self.available and self._link():
            self._soon.start()

    # --- what is kept ----------------------------------------------------------------------------------
    def _link_path(self):
        person = self._account.personId
        return self._folder(person) / "cloud.json" if person else None

    def _link(self) -> dict:
        path = self._link_path()
        link = read_json_dict(path) if path else {}
        return link if link.get("email") and link.get("email") == self._account.email else {}

    def _save_link(self, link) -> None:
        path = self._link_path()
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(path, link)

    def _session(self):
        link, person = self._link(), self._account.personId
        if not link:
            return None
        try:
            token = self._vault.get("cloud/token-" + person)
        except Exception:  # noqa: BLE001 - no key store: signed out
            return None
        if not token:
            return None
        return cloud_api.Session(link["email"], bytes(token).decode("ascii"))

    def _keep_session(self, session) -> None:
        self._vault.put("cloud/token-" + self._account.personId, session.token.encode("ascii"))

    def _new_link(self, session) -> None:
        old = self._link()
        self._keep_session(session)
        # The same account again (a new password, here or on another PC): what was agreed still holds.
        same = old.get("email") == session.email
        link = dict(old, version=-1) if same else {"email": session.email, "version": -1, "state": {}}
        self._save_link(link)
        # The first sync after this pulls everything: a cloud that holds nothing gets this PC's whole copy.
        self._session_over, self._gone = False, False

    # --- what QML sees ---------------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def available(self):
        return self._client is not None and bool(getattr(self._vault, "available", False))

    @Property(str, notify=changed)
    def state(self):
        if not self._link():
            return "off"
        if self._session_over or self._session() is None:
            return "password"
        return "offline" if self._offline else "on"

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(str, notify=changed)
    def status(self):
        """One line for «Акаунт»."""
        state = self.state
        if state == "off":
            return "Акаунт є лише на цьому ПК."
        if state == "password":
            return TEXT["gone"] if self._gone else TEXT["session"]
        if state == "offline":
            return TEXT["offline"]
        if self._waiting:
            return "Є зміни з іншого ПК: застосуються на головному екрані."
        if not self._synced_at:
            return "Увімкнено."
        return "✓ Синхронізовано о " + time.strftime("%H:%M", time.localtime(self._synced_at))

    @Property(bool, notify=changed)
    def codeSent(self):
        return self._code_sent

    @Property(bool, notify=changed)
    def confirming(self):
        """A new cloud account waits for the code from its letter (``confirm``)."""
        return self._confirm is not None

    def _restart(self):
        """Now, or when the station is back on the home screen (asked again at every sync)."""
        self._restart_waits = not self._idle()
        if not self._restart_waits:
            self.restartRequested.emit()

    def _say(self, message):
        self._message = message
        self.changed.emit()

    # --- running ---------------------------------------------------------------------------------------
    def _run(self, job, finish):
        """``job()`` in the thread, then ``finish(result)`` on the screen's thread; an error becomes a message."""
        self._busy, self._message = True, ""
        self.changed.emit()

        def work():
            try:
                result, error = job(), ""
            except cloud_api.CloudError as refused:
                result, error = None, refused.code
            except Exception:  # noqa: BLE001 - nothing of the request is logged: it may hold secrets
                result, error = None, "server"

            def done():
                self._busy = False
                self._offline = error == "offline"
                if error in ("session", "gone"):
                    self._session_over, self._gone = True, error == "gone"
                if error:
                    self._message = TEXT.get(error, "Хмара відповіла помилкою. Спробуйте пізніше.")
                else:
                    finish(result)
                self.changed.emit()

            self._done.emit(done)

        if self._run_async:
            self._worker.submit(work)
        else:
            work()

    def _ready(self) -> bool:
        return self.available and not self._busy

    # --- turning it on ---------------------------------------------------------------------------------
    @Slot(str)
    def enable(self, password):
        """This station's account goes to the cloud (or signs in again after the password changed elsewhere)."""
        if not self._ready():
            return
        email = self._account.email
        if not email:
            return self._say("Спершу вкажіть пошту в акаунті.")
        if len(password) < MIN_PASSWORD:
            return self._say("Пароль має бути щонайменше з 8 символів.")
        # A new cloud account is made only with this station's own password (no typo becomes the account's) — also
        # again, when the cloud lost it: then this PC's copy goes up by itself.
        may_register = self._account.password_ok(password) or (not self._link() and not self._account.hasPassword)
        client = self._client

        def job():
            try:
                return client.login(email, password)
            except cloud_api.CloudError as error:
                if error.code != "auth" or not may_register:
                    raise
            # No such account (or another password: then «exists»): first a letter confirms the address.
            client.signup(email)
            return None

        def finish(session):
            if session is None:
                self._confirm = (email, password)
                self._message = "Лист із кодом відправлено на " + email + ". Введіть код, щоб увімкнути хмару."
                return
            self._signed_up(password, session)

        self._run(job, finish)

    def _signed_up(self, password, session):
        self._confirm = None
        if self._account.password_ok(password):
            self._account.rememberPassword(password)
        else:
            self._account.adopt_password(password)
        self._new_link(session)
        self._soon.start()

    @Slot(str)
    def confirm(self, code):
        """The code from the letter: the new cloud account is made and this PC's copy goes up."""
        if not self._ready() or self._confirm is None:
            return
        email, password = self._confirm
        if email != self._account.email:  # the e-mail changed meanwhile: ask again
            self._confirm = None
            return self._say("Пошта акаунта змінилась: увімкніть хмару ще раз.")
        client = self._client
        self._run(lambda: client.register(email, str(code).strip(), password), lambda s: self._signed_up(password, s))

    # --- signing in on a station without an account ------------------------------------------------------
    def _arrive(self, session, password, document):
        """Signed in on a PC with no account: the account and its servers are made here, the rest follows the
        restart (the first sync takes everything the cloud holds)."""
        items = (document or {}).get("items") or {}
        servers = {k: i["v"] for k, i in items.items() if k.startswith("server:") and i.get("v")}
        callsign = ((items.get("account") or {}).get("v") or {}).get("callsign", "")
        keep = self._account.deviceCount > 0 or not servers
        if not self._account.createSyncedPerson(callsign, session.email, password, keep):
            return self._say("Не вдалося зберегти акаунт на цьому ПК.")
        self.data.apply(servers)
        self._new_link(session)
        self._restart()

    def _sign_in(self, password, session_job):
        client = self._client
        new_station = not self._account.personId

        def job():
            session = session_job()
            return session, client.pull(session)[1] if new_station else None

        def finish(result):
            session, document = result
            self._code_sent = False
            if new_station:
                self._arrive(session, password, document)
            elif self._account.email == session.email:
                self._account.adopt_password(password)
                self._new_link(session)
                self._soon.start()

        self._run(job, finish)

    @Slot(str, str)
    def signIn(self, email, password):
        if not self._ready():
            return
        email = str(email).strip().lower()
        if not email or not password:
            return self._say("Вкажіть пошту й пароль.")
        client = self._client
        self._sign_in(password, lambda: client.login(email, password))

    @Slot(str)
    def forgot(self, email):
        if not self._ready():
            return
        email = str(email).strip().lower()
        client = self._client

        def finish(_):
            self._code_sent = True
            self._message = "Лист із кодом відправлено на " + email + "."

        self._run(lambda: client.forgot(email), finish)

    @Slot(str, str, str)
    def resetPassword(self, email, code, password):
        """«Забули пароль?»: the letter's code and a new password; the account's data stays in the cloud."""
        if not self._ready():
            return
        email = str(email).strip().lower()
        if len(password) < MIN_PASSWORD:
            return self._say("Пароль має бути щонайменше з 8 символів.")
        client = self._client
        self._sign_in(password, lambda: client.reset(email, code.strip(), password))

    # --- the password --------------------------------------------------------------------------------
    @Slot(str, str, result=str)
    def changePassword(self, old, new):
        """'' when done or started (``message`` says how it ended), else why not."""
        session = self._session() if self.available else None
        if session is None:
            return self._account.setPassword(old, new)
        if not self._account.password_ok(old):
            return "Поточний пароль неправильний."
        if len(new) < MIN_PASSWORD:
            return "Пароль має бути щонайменше з 8 символів."
        if not self._ready():
            return "Зачекайте: триває обмін з хмарою."
        client = self._client

        def finish(changed_session):
            self._account.setPassword(old, new)
            self._keep_session(changed_session)
            self._message = "✓ Пароль змінено"

        self._run(lambda: client.change_password(session, new), finish)
        return ""

    @Slot()
    def disable(self):
        """This PC leaves the cloud; its data stays here and the cloud's stays in the cloud."""
        person = self._account.personId
        for name in ("cloud/token-", "cloud/key-"):  # «key-»: the data key of scheme «А», gone with it
            try:
                self._vault.delete(name + person)
            except Exception:  # noqa: BLE001 - nothing stored
                pass
        path = self._link_path()
        if path:
            path.unlink(missing_ok=True)
        self._session_over, self._offline, self._message = False, False, ""
        self._gone, self._confirm = False, None
        self.changed.emit()

    # --- in step ---------------------------------------------------------------------------------------
    @Slot()
    def syncNow(self):
        if self._restart_waits:
            return self._restart()
        if not self._ready() or self._session_over:
            return
        session = self._session()
        if session is None:
            return
        link, data, client = self._link(), self.data, self._client
        ui = data.ui()

        def job():
            local, observable = data.gather(ui), data.observable(ui)
            state = cloud_doc.observe(local, link.get("state") or {}, observable, int(time.time()))
            since = -1 if cloud_doc.changed_here(state) else int(link.get("version", -1))
            for attempt in range(3):
                version, document = client.pull(session, since)
                if document is None and version == since:
                    return None
                items = (document or {}).get("items") or {}
                result = cloud_doc.merge(local, state, items, observable)
                if not result.push:
                    break
                try:
                    version = client.push(session, version, {"v": 1, "items": result.items})
                    break
                except cloud_api.CloudError as error:
                    if error.code != "conflict" or attempt == 2:
                        raise
                    since = -1
            return version, state, local, result

        def finish(outcome):
            self._synced_at = int(time.time())
            if outcome is None or self._account.personId != ui["person"]:
                return
            version, state, local, result = outcome
            applied, restart = set(), False
            if result.apply and self._idle():
                applied, restart = data.apply(result.apply)
            waiting = bool(set(result.apply) - applied)
            self._waiting = waiting and not self._idle()
            state = cloud_doc.settle(state, local, result, applied)
            # A change that waits is asked for again: the next pull takes the whole document.
            self._save_link(dict(self._link(), version=-1 if waiting else version, state=state))
            if restart:
                self._restart()

        self._run(job, finish)
