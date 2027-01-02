"""The cloud account of the current pilot: one account (owner 2026-12-21, plan step 2), always in the cloud.

The account made on this PC goes to the cloud by itself: with no internet the station works on, keeps the password in
the key store until the cloud is reached, then the letter's code is asked quietly («Акаунт», a note on the home
screen). Another PC signs in with the e-mail and the password and gets everything. «Вийти на всіх інших ПК» ends every
other session and sets a new password; the station's keys and the cameras' password change after it (key_rotation).

Everything that blocks (network, scrypt, files, the key store) runs in one thread (gui_offload.Worker); what touches
the screen's objects comes back through ``_done``. Without the cloud's address (no worker in this build) the station
works as before. Nothing here logs a password, a key or the data.

Kept on this PC: ``people/<account>/cloud.json`` (the e-mail, the version and the hashes of what was agreed; no
secrets) and in the key store (Windows Credential Manager) the session, so each PC is signed in once, and, only until
the account reaches the cloud, its password (``cloud/pending-<account>``).
Scheme «Б» (owner 2026-12-21): no encryption on the PC and no recovery code; a forgotten password is set anew by a
letter's code and the account's data stays in the cloud.
"""

from __future__ import annotations

import json
import time
import uuid

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths
import camera_home
import cloud_api
import cloud_doc
from gui_offload import Worker
from json_store import read_json_dict, write_json_atomic

EVERY_MS = 60_000
SOON_MS = 3_000
MIN_PASSWORD = 8
# The station's own tries stop on these (the pilot is asked in «Акаунт»); the rest is tried again at the next sync.
STUCK = ("auth", "exists", "closed", "update", "no mail")
ASK_MS = 40_000  # «Створити акаунт» waits so long for the cloud (four requests), then goes on without it
CODE_S = 30 * 60  # a letter's code lives this long (tools/meet_worker/account.js CODE_S): not sent again before

TEXT = {
    "offline": "Немає зв’язку з хмарою: працюємо з копією на цьому ПК.",
    "auth": "Пошта або пароль неправильні.",
    # «Увійти» in «Акаунт» with a password that is not this station's and that the cloud refused (owner 2026-12-22:
    # «Пошта або пароль неправильні» did not say which password is meant).
    "not station": "Це не пароль акаунта на цьому ПК, і хмара його не прийняла. Введіть пароль, яким входите в "
    "станцію.",
    "exists": "У хмарі вже є акаунт з цією поштою, але з іншим паролем. Введіть той пароль.",
    "closed": "Хмара не приймає нового акаунта на цю пошту. Якщо акаунт на ній уже є, введіть його пароль.",
    "invite": "Код запрошення неправильний або вже не діє (код живе 14 днів). Попросіть у власника групи новий. "
    "Станція працює й без хмари.",
    "code": "Код із листа неправильний або вже не діє.",
    "no mail": "Листи ще не налаштовані.",
    "mail": "Лист не відправився. Спробуйте ще раз.",
    "too many": "Забагато спроб. Зачекайте годину.",
    "session": "Вхід на цьому ПК завершено з іншого ПК (новий пароль) — введіть новий пароль акаунта.",
    "too big": "Дані акаунта завеликі для хмари.",
    # No session on this PC although nobody ended it: the Windows key store cannot be read, or holds nothing.
    "no store": "Windows не дає прочитати сховище паролів, тому станція не бачить входу в акаунт.",
    "no token": "На цьому ПК немає збереженого входу в акаунт — введіть пароль акаунта.",
    # The store does not take the session: kept in memory when it can still be read, else not signed in at all.
    "unkept": "Увімкнено, але Windows не дає зберегти вхід на цьому ПК: він діє, доки станція відкрита, після її "
    "перезапуску введіть пароль акаунта ще раз.",
    "unsaved": "Windows не дає зберегти вхід на цьому ПК, тому станція не може увійти в акаунт.",
    "gone": "Хмара більше не має цього акаунта. Введіть пароль станції — вона створить його знову зі своєї копії "
    "(код прийде на пошту).",
    "update": "Оновіть станцію: хмара вже не працює з цією версією.",
    # «Видалити акаунт назавжди» of a person whose PC is the server of a group with other people in it (group.js)
    "server mine": "Акаунт не видалено: ваш ПК — сервер групи, у якій є інші люди. Спершу її власник має видалити "
    "групу для всіх.",
    "current": "Хмара не прийняла поточний пароль. Введіть той, яким входите в акаунт.",
    "recent": "Пароль акаунта нещодавно змінено зі станції старої версії, тому видалити акаунт можна через добу після "
    "цього.",
}
# «Створити акаунт» with the e-mail of an account that has another password: {a station with no account: …}.
TAKEN = {
    True: "На цій пошті вже є акаунт, але пароль у нього інший. Новий не потрібен: натисніть «У мене вже є акаунт» і "
    "ввійдіть.",
    False: "На цій пошті вже є акаунт, але пароль у нього інший. Введіть пароль того акаунта або іншу пошту.",
}
TOO_MANY = (
    "Забагато спроб, тому хмара не каже, чи є на цій пошті акаунт. Спробуйте пізніше. Станція працює й без акаунта."
)
# «Забули пароль?» in «Акаунт»: what else differs there.
# «lost»: the new password was sent and no answer came: the cloud may have taken it already.
UNSURE = "Хмара не відповіла, тому невідомо, чи змінився пароль. Коли буде інтернет, "
NOT_CHANGED = "Немає зв’язку з хмарою, тому пароль не змінено. Спробуйте, коли буде інтернет."
CHANGE_TEXT = {
    "auth": TEXT["current"],
    "offline": NOT_CHANGED,
    "lost": UNSURE + "спробуйте ще раз. Попросить увійти — введіть новий пароль, а не підійде — старий.",
}
LOGOUT_TEXT = {
    "auth": TEXT["current"],
    "offline": NOT_CHANGED,
    "lost": UNSURE + "станція з’ясує це сама. Якщо попросить увійти, введіть новий пароль (не підійде — старий): ключі "
    "станції й паролі камер вона змінить сама.",
}
NOT_OUT = "Пароль акаунта не змінився: хмара не завершила вихід на інших ПК. Натисніть «Вийти на всіх інших ПК» ще раз."
FORGOTTEN_TEXT = {
    "offline": NOT_CHANGED,
    "e-mail": "Пошту змінено вже після того, як задали пароль, тому лист не підтвердить, що акаунт ваш. Поверніть "
    "попередню пошту.",
}
RESET_TEXT = dict(FORGOTTEN_TEXT, lost=UNSURE + "спробуйте увійти з новим паролем. Не підійде — замовте новий лист.")


class CloudAccount(QObject):
    changed = Signal()
    restartRequested = Signal()
    signedIn = Signal()  # the password was typed on this PC and the cloud took it (cloud_groups.signed_in)
    passwordSet = Signal()  # «Забули пароль?» gave a new one (the encrypted copy is made again with it)
    created = Signal(str, str)  # ``create`` is over: made | taken | arrived | error, and what to say
    homesChanged = Signal()  # where the account's cameras are (homes)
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
        self._held = None  # (person, token) of a session the key store did not take (_keep_session)
        self._message, self._synced_at, self._code_sent = "", 0, False
        self._restart_waits = False
        self._homes = None  # (account, homes) as kept in its cloud.json
        self._homes_at = None  # when the account's groups were last asked (time.monotonic)
        self._gone, self._confirm = False, None  # _confirm: (e-mail, password) while a new account waits for its code
        self._forgotten = None  # (letter's kind, e-mail, when) while «Забули пароль?» waits for the code
        self._stuck = False  # the account's own way to the cloud stopped (another password there): asked in «Акаунт»
        # main: (the groups the other PCs' stations just left) the keys and the cameras' password change (key_rotation)
        self.on_logout_others = None
        self.sign_out = None  # main: key_rotation, which finishes a sign-out whose answer was lost
        self.this_station = None  # main: () -> this PC's node in its group ('' none), read in the worker thread
        self.before_delete = lambda: ""  # main: who flies in the account's groups ('' = nobody; blocking)
        self.before_leave = lambda: ""  # main: ... and who flies now over this PC or from it; quick
        self.on_delete = None  # main: () -> the job that takes this PC out of the account's groups (group_runtime)
        self.on_invite = None  # main: a group invitation code typed at the first start → the join request (once)
        self._invite = ""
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
            held = self._held if self._held and self._held[0] == person else None
            token = held[1] if held else self._vault.get("cloud/token-" + person)
        except Exception:  # noqa: BLE001 - no key store: signed out
            return None
        if not token:
            return None
        return cloud_api.Session(link["email"], bytes(token).decode("ascii"))

    def store_trouble(self) -> str:
        """Why there is no session on this PC: "no store" / "no token" (TEXT), "" when another PC ended it."""
        try:
            token = self._vault.get("cloud/token-" + self._account.personId)
        except Exception:  # noqa: BLE001 - no key store: named whatever else happened
            return "no store"
        return "" if token or self._session_over else "no token"

    def current_session(self):
        """The signed-in session for the licences (licences.py; any thread), None when signed out."""
        if not self.available or self._session_over:
            return None
        return self._session()

    def _keep_session(self, session) -> bool:
        """False when there is no session to work with: the key store neither takes it nor can be read."""
        person, token = self._account.personId, session.token.encode("ascii")
        self._held = None
        try:
            self._vault.put("cloud/token-" + person, token)
        except Exception:  # noqa: BLE001 - no key store
            try:
                self._vault.get("cloud/token-" + person)
            except Exception:  # noqa: BLE001 - unreadable too: nothing is synced against such a store
                self._message = TEXT["unsaved"]
                return False
            self._held = (person, token)
        return True

    def _new_link(self, session) -> None:
        old = self._link()
        self._keep_session(session)
        # The same account again (a new password, here or on another PC): what was agreed still holds.
        same = old.get("email") == session.email
        link = dict(old, version=-1) if same else {"email": session.email, "version": -1, "state": {}}
        self._save_link(link)
        # The first sync after this pulls everything: a cloud that holds nothing gets this PC's whole copy.
        self._session_over, self._gone = False, False
        self._drop_pending()
        self.signedIn.emit()

    def _keep(self) -> str:
        """The one station of this account that stays in its groups: this PC's."""
        return self.this_station() if self.this_station is not None else ""

    # The password of an account not in the cloud yet (no internet at its first start): kept in the key store only
    # until the cloud is reached, then dropped. {"p": password, "sent": when the letter with the code went}.
    def _pending(self, person=None) -> dict:
        person = person or self._account.personId
        if not person or not self.available:
            return {}
        try:
            raw = self._vault.get("cloud/pending-" + person)
            value = json.loads(bytes(raw).decode("utf-8")) if raw else {}
        except Exception:  # noqa: BLE001 - nothing readable: nothing waits
            return {}
        return value if isinstance(value, dict) and isinstance(value.get("p"), str) else {}

    def _put_pending(self, value, person=None) -> None:
        person = person or self._account.personId
        value = dict(value)
        if "i" not in value:  # the group invitation code stays with the waiting account until it is in the cloud
            invite = self._pending(person).get("i") if person else ""
            if invite:
                value["i"] = invite
        try:
            self._vault.put("cloud/pending-" + person, json.dumps(value).encode("utf-8"))
        except Exception:  # noqa: BLE001 - not kept: the password is asked in «Акаунт» later
            pass

    def _drop_pending(self) -> None:
        person = self._account.personId
        if person:
            try:
                self._vault.delete("cloud/pending-" + person)
            except Exception:  # noqa: BLE001 - nothing stored
                pass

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
        if self.forgotten:
            return "Введіть код із листа, надісланого на " + self._account.email + ", і новий пароль."
        if state == "off":
            if self.confirming:
                return (
                    "Введіть код із листа, надісланого на "
                    + self._account.email
                    + ". Він лише підтверджує пошту: пароль лишається той, що ви ввели."
                )
            if self._pending() and not self._stuck:
                if self._offline:
                    return "Немає інтернету: станція працює, хмара підключиться сама, щойно він з’явиться."
                return "Підключаю акаунт до хмари…"
            return "Введіть пароль акаунта — і акаунт буде на будь-якому вашому ПК."
        if state == "password":
            trouble = self.store_trouble()
            if trouble == "no store":
                return TEXT[trouble]
            return TEXT["gone"] if self._gone else TEXT[trouble or "session"]
        if self._held:
            return TEXT["unkept"]
        if state == "offline":
            return TEXT["offline"]
        if self._waiting:
            return "Є зміни з іншого ПК: застосуються на головному екрані."
        if not self._synced_at:
            return "Увімкнено."
        return "✓ Синхронізовано о " + time.strftime("%H:%M", time.localtime(self._synced_at))

    @Property(str, notify=changed)
    def note(self):
        """A quiet line on the home screen when the cloud needs the pilot (never a window): '' otherwise."""
        if not self.available or not self._account.personId:
            return ""
        state = self.state
        if self.confirming or self.forgotten:
            return "Хмара: введіть код із листа, надісланого на " + self._account.email + "."
        if state in ("on", "offline") and self._held:
            return "Хмара: " + TEXT["unkept"].removeprefix("Увімкнено, але ")
        if state == "password" and self.store_trouble() == "no store":  # a password typed now would not be kept
            return "Хмара: Windows не відкриває сховище паролів."
        if state == "password" or (state == "off" and (self._stuck or not self._pending())):
            return "Хмара: введіть пароль акаунта в «Акаунті»."
        return ""

    @Property(bool, notify=changed)
    def codeSent(self):
        return self._code_sent

    @Property(bool, notify=changed)
    def confirming(self):
        """A new cloud account waits for the code from its letter (``confirm``)."""
        if self.forgotten:
            return False
        if self._confirm is not None:
            return True
        pending = self._pending() if not self._link() else {}
        return bool(pending.get("sent")) and time.time() - pending["sent"] < CODE_S

    @Property(bool, notify=changed)
    def forgotten(self):
        """«Забули пароль?» in «Акаунт»: the letter is sent, its code and a new password are awaited."""
        return self._forgotten is not None and time.time() - self._forgotten[2] < CODE_S

    def _restart(self):
        """Now, or when the station is back on the home screen (asked again at every sync)."""
        self._restart_waits = not self._idle()
        if not self._restart_waits:
            self.restartRequested.emit()

    def _say(self, message):
        self._message = message
        self.changed.emit()

    # --- running ---------------------------------------------------------------------------------------
    def _run(self, job, finish, quiet=False, texts=None, gave_up=None, refused=None):
        """``job()`` in the thread, then ``finish(result)`` on the screen's thread; an error becomes a message.
        quiet: the station's own try (an account waiting for the cloud): no internet is said only by ``status``.
        texts: what this job says of an error in its own words («lost»: sent, but no answer came). gave_up(): the thread hangs, ``finish`` will not come.
        refused(): the cloud surely did nothing."""
        self._busy, self._message = True, ""
        self.changed.emit()

        unsure = dict(texts, offline=texts["lost"]) if texts and "lost" in texts else texts

        def work():
            said, nothing = texts, False
            try:
                result, error = job(), ""
            except cloud_api.CloudError as refusal:
                result, error = None, refusal.code
                said = unsure if getattr(refusal, "sent", False) else texts
                nothing = not getattr(refusal, "sent", False) and error != "server"
            except Exception:  # noqa: BLE001 - nothing of the request is logged: it may hold secrets
                result, error = None, "server"

            def done():
                self._busy = False
                self._refused(error, quiet, said)
                if nothing and refused is not None:
                    refused()
                if not error:
                    finish(result)
                self.changed.emit()

            self._done.emit(done)

        def stuck():
            self._busy = False
            self._message = "" if quiet else (unsure or {}).get("offline") or TEXT["offline"]
            if gave_up is not None:
                gave_up()
            self.changed.emit()

        if self._run_async:
            self._worker.submit(work, gave_up=lambda: self._done.emit(stuck))
        else:
            work()

    def _refused(self, error, quiet, texts=None):
        """What the cloud's answer means for the station ('' = it took the request)."""
        self._offline = error == "offline"
        if error in ("session", "gone"):
            self._session_over, self._gone = True, error == "gone"
            if self.sign_out is not None:
                self.sign_out.ended()
        if quiet and error in STUCK and not self._link():
            self._stuck = True  # another password in the cloud, a closed address…: said once, not retried
        if error == "offline" and quiet:
            pass
        elif error in (texts or {}):
            self._message = texts[error]
        elif error == "closed" and self._invite_code():
            self._message = TEXT["invite"]
        elif error:
            self._message = TEXT.get(error, "Хмара відповіла помилкою. Спробуйте пізніше.")

    def _ready(self) -> bool:
        return self.available and not self._busy

    # --- a new account (the wizard) -----------------------------------------------------------------------
    @Slot(str, str, str)
    def create(self, callsign, email, password):
        """«Створити акаунт»: the cloud is asked first whether the e-mail has an account (owner 2026-12-31: with another
        password a second account without the cloud was made here, and that was said only later). It has: nothing is
        made on this PC. The same password: that account comes here. Too many tries: it is not known, so nothing is made
        either. No internet, or a cloud that refuses for another reason: the account is made here and goes to the cloud
        later by itself, as before. ``created`` always tells the end: the window waits for it."""
        email = str(email).strip().lower()
        reason = self._account.person_problem(callsign, email, password)
        if reason:
            return self.created.emit("error", reason)
        if not self.available:
            return self._make(callsign, email, password)
        if self._busy:
            return self.created.emit("error", "Хмара ще зайнята. Спробуйте за кілька секунд.")
        client, first = self._client, not self._account.personId
        invite = self._invite if first else ""  # a code typed in this wizard, never the open account's own
        waits = [True]  # the answer of a thread that was given up comes too late: the account is made already

        def ask():
            try:
                session = client.login(email, password)
            except cloud_api.CloudError as error:
                if error.code != "auth":
                    raise
                if not waits:  # given up meanwhile: the account is made, its own letter comes with the next sync
                    return "later", "offline"
                client.signup(email, invite)  # a letter goes only when the address is free
                return "letter", None
            return "mine", (session, client.pull(session)[1], self._groups(session)) if first else None

        def job():
            try:
                return ask()
            except cloud_api.CloudError as error:
                return {"exists": "taken", "too many": "too many"}.get(error.code, "later"), error.code
            except Exception:  # noqa: BLE001 - nothing of the request is logged: it may hold secrets
                return "later", "server"

        def finish(result):
            if not waits:
                return
            waits.clear()
            verdict, more = result
            try:
                if verdict == "taken":
                    end = "taken", TAKEN[first]
                elif verdict == "too many":
                    end = "error", TOO_MANY
                elif verdict == "mine" and first:
                    self._arrive(more[0], password, *more[1:])
                    end = ("arrived", "") if self._account.personId else ("error", self._message)
                else:
                    sent = int(time.time()) if verdict == "letter" else 0
                    return self._make(callsign, email, password, sent, more if verdict == "later" else "")
            except Exception:  # noqa: BLE001 - a full disk, a key store that refuses: the window must not wait for ever
                end = "error", "Не вдалося зберегти акаунт на цьому ПК."
                if first and self._account.personId:  # it is here, only not signed in: «Акаунт» asks the password
                    end = "arrived", ""
                    self._restart()
            self.created.emit(*end)

        def too_long():
            if waits:
                self._busy = False
                finish(("later", "offline"))
                self.changed.emit()

        if self._run_async:
            QTimer.singleShot(ASK_MS, self, too_long)
        self._run(job, finish, quiet=True, gave_up=lambda: finish(("later", "offline")))

    def _make(self, callsign, email, password, sent=0, refused=""):
        """The account on this PC. sent: when the letter with its code went (no second one is sent), 0 = not yet.
        refused: what the cloud has just answered, so it is not asked the same again at once."""
        first = not self._account.personId
        reason = self._account.createPerson(callsign, email, password)
        if reason:
            return self.created.emit("error", reason)
        if first:
            self.join(password, sent, refused)
        else:
            self.joinLater(self._account.lastCreatedId, password, sent)
        self.created.emit("made", "")

    # --- turning it on ---------------------------------------------------------------------------------
    @Slot(str)
    def join(self, password, sent=0, refused=""):
        """The account just made on this PC goes to the cloud by itself: now, or once the PC is online (the password
        waits in the key store until then). Nothing is asked here: the letter's code comes as a quiet note."""
        if not self.available or not self._account.personId or not self._account.email:
            return
        self._stuck = False
        waits = {
            "p": str(password),
            **({"sent": sent} if sent else {}),
            **({"i": self._invite} if self._invite else {}),
        }
        self._put_pending(waits)
        if refused:  # the next sync tries again
            self._refused(refused, True)
        else:
            self._enable(password)

    @Slot(str, result=str)
    def setInvite(self, code):
        """The group invitation code typed in the first-run wizard (optional): it goes with the registration (it lets
        a new person in while the cloud keeps a list of e-mails) and, once the account is in the cloud, files the join
        request by itself. '' or a plain reason."""
        import cloud_groups

        code = str(code or "").strip()
        if not code:
            self._invite = ""
            return ""
        plain = cloud_groups.norm_code(code)
        if not plain:
            return "Код запрошення неправильний: він має вигляд UH-XXXX-XXXX-XXXX. Перевірте його або залиште поле порожнім."
        self._invite = plain
        return ""

    def _invite_code(self) -> str:
        return self._invite or str(self._pending().get("i") or "")

    @Slot(str, str)
    def joinLater(self, person_id, password, sent=0):
        """«＋ Додати акаунт»: that account goes to the cloud once the station runs it (after its restart)."""
        if self.available and person_id:
            self._put_pending({"p": str(password), **({"sent": sent} if sent else {})}, person_id)

    def _auto_join(self):
        """The account still waits for the cloud: tried again quietly (every sync, so soon after the PC is online)."""
        pending = self._pending()
        if not pending or self._stuck or self._link() or self.confirming or self.forgotten or not self._ready():
            return
        self._enable(pending["p"])

    @Slot(str)
    def enable(self, password):
        """The account's password typed in «Акаунт»: this station's account goes to the cloud (now, or by itself once
        the PC is online), or signs in again after the password changed elsewhere."""
        if not self._ready():
            return
        self._stuck = False
        if not self._link() and self._account.password_ok(password) and self._pending().get("p") != password:
            self._put_pending({"p": str(password)})
        self._enable(password)

    def _enable(self, password):
        if not self._ready():
            return
        email = self._account.email
        if not email:
            return self._say("Спершу вкажіть пошту в акаунті.")
        if len(password) < MIN_PASSWORD:
            return self._say("Пароль має бути щонайменше з 8 символів.")
        pending = self._pending()
        if pending and not self._link() and pending.get("p") == password:
            sent = pending.get("sent") or 0
            if sent and time.time() - sent < CODE_S:  # the letter is on its way: its code, not a new one
                self._confirm = (email, password)
                return self._say("Лист із кодом відправлено на " + email + ". Введіть код із нього.")
        # A new cloud account is made only with this station's own password (no typo becomes the account's) — also
        # again, when the cloud lost it: then this PC's copy goes up by itself.
        may_register = self._account.password_ok(password) or (not self._link() and not self._account.hasPassword)
        client = self._client
        invite = self._invite_code()

        def job():
            try:
                return client.login(email, password)
            except cloud_api.CloudError as error:
                if error.code != "auth":
                    raise
                if not may_register:
                    raise cloud_api.CloudError("not station") from error
            # No such account (or another password: then «exists»): first a letter confirms the address.
            client.signup(email, invite)
            return None

        def finish(session):
            if session is None:
                self._confirm = (email, password)
                if self._pending().get("p") == password:
                    self._put_pending({"p": password, "sent": int(time.time())})
                self._message = "Лист із кодом відправлено на " + email + ". Введіть код із нього."
                return
            self._signed_up(password, session)

        self._run(job, finish, quiet=pending.get("p") == password)

    def _expect_out(self):
        """The request that signs the other PCs out goes to the cloud next. → what to do when the cloud did nothing."""
        if self.sign_out is None or not self.sign_out.expect():
            return lambda: None
        return self.sign_out.nothing

    def _signed_up(self, password, session, reset=False):
        self._confirm = self._forgotten = None
        invite = self._invite_code()
        if self.sign_out is not None:
            # (a password just set by a letter tells nothing of an earlier sign-out, also when it is the old one)
            self.sign_out.signed_in(not reset and self._account.password_ok(password))
        if self._account.password_ok(password):
            self._account.rememberPassword(password)
        else:
            self._account.adopt_password(password)
        self._new_link(session)
        self._soon.start()
        self._invite = ""
        # The same invitation code files the join request by itself: the pilot never types it twice.
        if invite and self.on_invite is not None:
            self.on_invite(invite)

    @Slot(str)
    def confirm(self, code):
        """The code from the letter: the new cloud account is made and this PC's copy goes up."""
        if not self._ready() or not self.confirming:
            return
        email, password = self._confirm or (self._account.email, self._pending().get("p", ""))
        if email != self._account.email:  # the e-mail changed meanwhile: ask again
            self._confirm = None
            return self._say("Пошта акаунта змінилась: введіть пароль акаунта ще раз.")
        client = self._client
        self._confirm = (email, password)
        invite = self._invite_code()
        self._run(
            lambda: client.register(email, str(code).strip(), password, invite), lambda s: self._signed_up(password, s)
        )

    @Slot()
    def sendAgain(self):
        """«Надіслати лист ще раз»: a new code (the old one stops working)."""
        if not self._ready() or not self.confirming:
            return
        email, password = self._confirm or (self._account.email, self._pending().get("p", ""))
        client = self._client

        def finish(_):
            self._confirm = (email, password)
            if self._pending():
                self._put_pending({"p": password, "sent": int(time.time())})
            self._message = "Новий лист із кодом відправлено на " + email + "."

        invite = self._invite_code()
        self._run(lambda: client.signup(email, invite), finish)

    # --- signing in on a station without an account ------------------------------------------------------
    def _arrive(self, session, password, document, groups=None):
        """Signed in on a PC with no account: the account and its servers are made here, the rest follows the
        restart (the first sync takes everything the cloud holds). A PC with cameras of its own stays on them; on
        any other the group with the account's cameras opens. groups: ``_groups``."""
        items = (document or {}).get("items") or {}
        servers = {k: i["v"] for k, i in items.items() if k.startswith("server:") and i.get("v")}
        callsign = ((items.get("account") or {}).get("v") or {}).get("callsign", "")
        keep = self._account.has_own_cameras() or not servers
        if not self._account.createSyncedPerson(callsign, session.email, password, keep):
            return self._say("Не вдалося зберегти акаунт на цьому ПК.")
        self.data.apply(servers)
        first = "" if keep else camera_home.choose_server(items, groups)
        if first:
            self._account.open_first(first)
        self._new_link(session)
        self._keep_homes(camera_home.summary(items, groups), groups is not None)
        self._restart()

    # --- where the account's cameras are (camera_home) ----------------------------------------------------
    def _groups(self, session):
        """The account's groups and its cameras in them, None when not told (worker thread): never in the way of the
        sign-in or of a sync."""
        try:
            return camera_home.ask_groups(self._client, session)
        except Exception:  # noqa: BLE001 - no answer, or one this station does not understand
            return None

    def _keep_homes(self, homes, told):
        if told:
            self._homes_at = time.monotonic()
        if homes != self._link().get("homes"):
            self._save_link(dict(self._link(), homes=homes))
            self._homes = None
            self.homesChanged.emit()

    def keep_group(self, view):
        """The open group as the cloud shows it to this station (the new cloud's list names only the own cameras)."""
        homes = self.homes()
        now = camera_home.learnt(homes, view or {}, self._account.activeId)
        if now != homes:
            self._keep_homes(now, False)

    def homes(self) -> dict:
        """``camera_home.summary`` of this account (asked for every found camera: the file is read once)."""
        person = self._account.personId
        if self._homes is None or self._homes[0] != person:
            self._homes = (person, self._link().get("homes") or {})
        return self._homes[1]

    def _sign_in(self, password, session_job):
        client = self._client
        new_station = not self._account.personId

        def job():
            session = session_job()
            if not new_station:
                return session, None, None
            return session, client.pull(session)[1], self._groups(session)

        def finish(result):
            session, document, groups = result
            self._code_sent = False
            if new_station:
                self._arrive(session, password, document, groups)
            elif self._account.email == session.email:
                if self.sign_out is not None:
                    self.sign_out.signed_in(self._account.password_ok(password))
                self._account.adopt_password(password)
                self._new_link(session)
                self._soon.start()
            if session.groups and self.on_logout_others is not None:
                self.on_logout_others(session.groups)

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
        self._sign_in(password, lambda: client.reset(email, code.strip(), password, self._keep()))

    # --- «Забули пароль?» of the account of this station ------------------------------------------------
    def _forgotten_reason(self) -> str:
        """Why the password cannot be set anew by a letter now; ''."""
        if self._account.inFlight:
            return "Під час польоту недоступно."
        if not self._account.email:
            return "У цього акаунта немає пошти, на яку надіслати код."
        # In the cloud the e-mail is not changed; outside it anybody at this PC may write his own there.
        if not self._link() and self._account.email_changed_since_password():
            return FORGOTTEN_TEXT["e-mail"]
        return ""

    @Slot()
    def forgotPassword(self):
        """A letter with a code (again: a new one, the old stops working). The cloud says itself whether it has the
        account: then the code sets its new password; an account only on this PC is registered with the new one."""
        if not self._ready():
            return
        reason = self._forgotten_reason()
        if reason:
            return self._say(reason)
        client, email, invite = self._client, self._account.email, self._invite_code()
        linked, again = bool(self._link()) and not self._gone, self.forgotten

        def job():
            try:
                client.signup(email, invite)
                return "signup"
            except cloud_api.CloudError as error:
                # «closed»: only new accounts are refused, the one of this PC is there already.
                if error.code != "exists" and not (error.code == "closed" and linked):
                    raise
            client.forgot(email)
            return "reset"

        def finish(kind):
            self._forgotten = (kind, email, time.time())
            # ``status`` says the rest. Over the limit the cloud sends nothing and does not say so: the last code holds.
            self._message = "Новий лист відправлено (не більше трьох на годину)." if again else ""

        self._run(job, finish, texts=FORGOTTEN_TEXT)

    @Slot()
    def cancelForgotten(self):
        self._forgotten = None
        self._say("")

    @Slot(str, str)
    def newPassword(self, code, password):
        """The letter's code and a new password. This station's own password changes only once the cloud took them; the
        account's other PCs then ask for the new one."""
        if not self._ready() or not self.forgotten:
            return
        kind, email, _ = self._forgotten
        reason = self._forgotten_reason()
        if not reason and email != self._account.email:
            reason = FORGOTTEN_TEXT["e-mail"]
        if not reason and len(password) < MIN_PASSWORD:
            reason = "Пароль має бути щонайменше з 8 символів."
        if reason:
            return self._say(reason)
        client, invite, code = self._client, self._invite_code(), str(code).strip()
        nothing = self._expect_out() if kind == "reset" else lambda: None
        if kind == "reset" and self._session_over and self.sign_out is not None:
            self.sign_out.ended()  # no session is left to tell later whether the cloud did it

        def job():
            if kind == "signup":
                return client.register(email, code, password, invite)
            return client.reset(email, code, password, self._keep())

        def finish(session):
            said = "✓ Новий пароль задано."
            if session.groups and self.on_logout_others is not None:
                said += " Інші ваші ПК вийшли з груп. " + self.on_logout_others(session.groups)
            else:
                nothing()
            self._signed_up(password, session, reset=kind == "reset")
            self._message = said
            self.passwordSet.emit()

        self._run(job, finish, texts=RESET_TEXT, refused=nothing)

    # --- the password --------------------------------------------------------------------------------
    @Slot(str, str, result=str)
    def changePassword(self, old, new):
        """'' when done or started (``message`` says how it ended), else why not."""
        session = self._session() if self.available else None
        if session is None and self._link():  # the cloud would keep the old one: never on this PC alone
            return TEXT[self.store_trouble() or ("gone" if self._gone else "session")] + " Пароль не змінено."
        if session is None:
            reason = self._account.setPassword(old, new)
            if not reason and self._pending():  # not in the cloud yet: it goes there with the new one
                self._stuck = False
                self._put_pending({"p": new})
            return reason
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

        self._run(lambda: client.change_password(session, old, new), finish, texts=CHANGE_TEXT)
        return ""

    @Slot(str, str, result=str)
    def logoutOthers(self, old, new):
        """«Вийти на всіх інших ПК»: the account's other stations leave its groups and every other PC's session ends in
        the cloud with a new password; then, once the groups' servers took them off, the station's keys and the cameras'
        password change (key_rotation; on each camera at its next contact on the ground). '' when started
        (``message`` says how it ended), else why not."""
        if self._account.inFlight:
            return "Під час польоту недоступно."
        session = self._session() if self.available else None
        if session is None:
            return "Потрібен зв’язок з хмарою: спробуйте, коли станція буде онлайн."
        if not self._account.password_ok(old):
            return "Поточний пароль неправильний."
        if len(new) < MIN_PASSWORD:
            return "Пароль має бути щонайменше з 8 символів."
        if new == old:
            return "Новий пароль має відрізнятися від поточного."
        if not self._ready():
            return "Зачекайте: триває обмін з хмарою."
        client = self._client

        nothing = self._expect_out()

        def finish(changed_session):
            # (the change of keys is kept first: a program that stops here then still finishes it)
            rotated = self.on_logout_others(changed_session.groups or []) if self.on_logout_others is not None else ""
            self._account.setPassword(old, new)
            self._keep_session(changed_session)
            self._message = "✓ Інші ПК вийшли з акаунта. " + (rotated or "")
            self.signedIn.emit()
            self._soon.start()

        job = lambda: client.change_password(session, old, new, self._keep())  # noqa: E731
        self._run(job, finish, texts=LOGOUT_TEXT, refused=nothing)
        return ""

    @Slot(str, result=str)
    def deleteAccount(self, password):
        """«Видалити акаунт назавжди»: the account goes from the cloud (its groups are handed over or deleted there, its
        cameras are free), then from this PC, which restarts. '' when started (``message`` says how it ended), else
        why not; nothing changes here unless the cloud really deleted it."""
        if self._account.inFlight:
            return "Під час польоту недоступно."
        busy = self._account.whyNotSwitch()  # before the cloud deletes anything; also who flies over this PC
        if busy:
            return busy
        if not self._idle():
            return "Спершу завершіть запис, трансляцію або прошивку камери."
        session = self._session() if self.available and not self._session_over else None
        if session is None:
            return "Потрібен зв’язок з хмарою: спробуйте, коли станція буде онлайн."
        if not self._account.password_ok(password):
            return "Пароль неправильний."
        if not self._ready():
            return "Зачекайте: триває обмін з хмарою."
        client, person = self._client, self._account.personId
        leave = self.on_delete() if self.on_delete is not None else None

        def job():
            why = self.before_delete()
            if why:
                return why, ""
            client.delete_account(session, password)
            kept = self.before_leave()  # a flight that began meanwhile keeps its network on this PC
            if kept:
                return "", kept
            if leave is not None:
                try:
                    kept = leave() or ""  # a flight that began, or the hub did not let the stations go
                except Exception:  # noqa: BLE001 - the account is gone already: this PC lets it go too
                    pass
            return "", kept

        def finish(said):
            why, kept = said
            if why:
                self._message = why
                return
            for name in ("token-", "pending-"):
                try:
                    self._vault.delete("cloud/" + name + person)
                except Exception:  # noqa: BLE001 - nothing stored
                    pass
            kept = kept or self._account.remove_now(person)
            # The rest is «прибрати з цього ПК» in the same window, after the landing.
            self._message = f"Акаунт у хмарі видалено, а з цього ПК ще ні. {kept}" if kept else "✓ Акаунт видалено."

        self._run(job, finish)
        return ""

    # --- in step ---------------------------------------------------------------------------------------
    @Slot()
    def syncNow(self):
        if self._restart_waits:
            return self._restart()
        if not self._ready() or self._session_over:
            return
        session = self._session()
        if session is None:
            return self._auto_join()
        link, data, client = self._link(), self.data, self._client
        ui = data.ui()
        ask = self._homes_at is None or time.monotonic() - self._homes_at >= camera_home.GROUPS_EVERY_S
        if ask:
            self._homes_at = time.monotonic()  # an answer that does not come is not asked for at every sync either

        def job():
            local, observable = data.gather(ui), data.observable(ui)
            # What this PC lost by damage is never a deletion (audit 2.1.48, S2): the cloud's copy comes back instead.
            known = link.get("state") or {}
            seen = data.trusted_state(ui, local, known, observable)
            state = cloud_doc.observe(local, seen, observable, int(time.time()))
            # (a station from before «homes» needs the whole document once)
            whole = seen is not known or cloud_doc.changed_here(state) or "homes" not in link
            since = -1 if whole else int(link.get("version", -1))
            groups = self._groups(session) if ask else None
            for attempt in range(3):
                version, document = client.pull(session, since)
                if document is None and version == since:
                    if groups is None:
                        return None
                    said = {key: {"v": value} for key, value in local.items()}
                    return lambda before: camera_home.summary(said, groups, before, whole=False)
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
            return version, state, local, result, lambda before: camera_home.summary(result.items, groups, before)

        def finish(outcome):
            self._synced_at = int(time.time())
            if self.sign_out is not None and self._account.personId == ui["person"] and self.sign_out.still_in():
                self._message = NOT_OUT
            if outcome is None or self._account.personId != ui["person"]:
                return
            if callable(outcome):  # nothing new in the account; its groups were asked
                return self._keep_homes(outcome(self.homes()), False)
            version, state, local, result, homes = outcome
            applied, restart = set(), False
            if result.apply and self._idle():
                applied, restart = data.apply(result.apply)
            waiting = bool(set(result.apply) - applied)
            self._waiting = waiting and not self._idle()
            state = cloud_doc.settle(state, local, result, applied)
            # A camera new on this PC: its hidden password (secret:camera-on:<id>) is taken at the next pass, once the
            # camera is here (camera_passwords; owner 2026-12-21: the other PC opens it with no question).
            arrived = any(key.startswith("device:") for key in applied)
            # A change that waits is asked for again: the next pull takes the whole document.
            self._save_link(dict(self._link(), version=-1 if waiting or arrived else version, state=state))
            self._keep_homes(homes(self.homes()), False)  # with what the open group told meanwhile
            data.settled(ui)
            if restart:
                self._restart()
            elif arrived:
                self._soon.start()

        self._run(job, finish)
