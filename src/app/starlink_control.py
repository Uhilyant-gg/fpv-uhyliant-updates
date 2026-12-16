"""The Starlink window's buttons (owner 2026-12-11, menu items M11, M12, M15, M18, M20–M24): commands to a dish or
to a Starlink router, sent only when the pilot pressed a button and, for anything that may cut the link, said «так»
to a question that says plainly what happens.

Which dish gets a command is always said: the dish on the drone (through the camera), the one next to the PC
(straight from the PC), or the one both use (one Starlink router). What the dish allows was found on the owner's dish
(firmware 2026.11, 2026-12-12): reboot unknown (never sent on the ground test), «тиша в ефірі» / «ігнорувати GPS» /
«скинути мапу неба» allowed, its settings (update deferral, snow melt) refused without a Starlink account login.
The settings' permission is learnt without changing anything: the current value is sent once when the window opens.
A ping and a speed test only a Starlink router does (a dish answers «Unimplemented»): they go to the router next to
that dish (192.168.1.1, the Mini's own on the drone).
"""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, Signal, Slot

import flight_recorder
import starlink_dish as sd
from qml_safe import plain

COMMAND_TIMEOUT_S = 6.0
SPEEDTEST_MAX_S = 90  # the router's test takes about 30 s
SPEEDTEST_STEP_S = 1.0
PING_TARGETS = ("1.1.1.1", "8.8.8.8")
SIDE_NAME = {"drone": "антена на дроні", "ground": "антена біля ПК", "same": "одна (дрон і ПК)"}
SIDE_WHAT = {"drone": "антену на дроні", "ground": "антену біля ПК", "same": "антену Starlink (одну для дрона й ПК)"}
SIDE_WHOSE = {"drone": "антени на дроні", "ground": "антени біля ПК", "same": "антени Starlink"}
ROUTER_NAME = {"drone": "роутер Starlink на дроні", "ground": "роутер Starlink біля ПК", "same": "роутер Starlink"}
SNOW_TEXT = {"auto": "авто", "on": "завжди", "off": "вимкнено"}
SNOW_FROM_TEXT = {v: k for k, v in SNOW_TEXT.items()}
# The commands that may cut the link: shown last, in red, in this order.
DANGER_ORDER = ("reboot", "routerReboot", "rf", "gps")
LOCKED_TEXT = "Антена не дає це змінити без входу в акаунт Starlink: лише в застосунку Starlink."


class StarlinkControl(QObject):
    changed = Signal()
    _done = Signal(object)  # {key, side, ok, text, …} from a worker thread

    def __init__(self, runtime, clock=time.monotonic, sleep=time.sleep):
        super().__init__()
        self._rt = runtime
        self._clock = clock
        self._sleep = sleep
        self._chosen = ""  # the side the pilot picked when there are two dishes
        self._busy: dict = {}  # (side, key) -> True while a command runs
        self._results: dict = {}  # (side, key) -> {ok, text}
        self._locked: dict = {}  # dishKey -> True (settings need a login) / False (allowed)
        self._probing: set = set()
        self._router: dict = {}  # side -> {"ok": bool, "hardware": str}
        self._router_asked: set = set()
        self._done.connect(self._apply)
        runtime.changed.connect(self.changed)

    # --- which dish ------------------------------------------------------------------------------------------
    def _sides(self) -> list:
        rt = self._rt
        if rt._same_dish():
            return ["same"]
        out = []
        if rt._available:
            out.append("drone")
        if rt._ground_available:
            out.append("ground")
        return out

    def _side(self) -> str:
        sides = self._sides()
        if not sides:
            return ""
        return self._chosen if self._chosen in sides else sides[0]

    def _data(self, side) -> dict:
        return (self._rt._data if side == "drone" else self._rt._ground) or {}

    def _pc_uses(self, side) -> bool:
        """This PC's internet goes through that dish."""
        return side in ("ground", "same")

    @Property("QVariantList", notify=changed)
    def targets(self):
        """The dishes a command can go to: [{side, text}] (one: no choice is shown)."""
        return plain([{"side": s, "text": SIDE_NAME[s]} for s in self._sides()])

    @Property(str, notify=changed)
    def target(self):
        return self._side()

    @Property(str, notify=changed)
    def targetText(self):
        side = self._side()
        return SIDE_NAME.get(side, "")

    @Slot(str)
    def setTarget(self, side):
        if side in ("drone", "ground", "same") and side != self._chosen:
            self._chosen = side
            self.changed.emit()
            self.look()

    # --- the channel to a dish / router ------------------------------------------------------------------------
    def _send(self, side, message, answer, router=False, timeout=COMMAND_TIMEOUT_S):
        rt = self._rt
        host, port = (sd.ROUTER_HOST, sd.ROUTER_GRPC_WEB_PORT) if router else (sd.DISH_HOST, sd.GRPC_WEB_PORT)
        if side in ("ground", "same"):
            opener = rt._router_open if router else rt._ground_open
            if opener is None:
                raise ConnectionError("not read")
            return sd.exchange(opener, message, answer, timeout=timeout, host=host, port=port)
        camera = rt._host()
        if not camera:
            raise ConnectionError("no camera")
        return rt._with_session(
            camera, lambda s: sd.exchange(s.open_tcp, message, answer, timeout=timeout, host=host, port=port)
        )

    # --- what the window shows ---------------------------------------------------------------------------------
    @Slot()
    def look(self):
        """The window opened or the dish changed: learn, without changing anything, whether the dish lets its
        settings be changed (its current value sent once) and whether a Starlink router answers next to it."""
        side = self._side()
        if not side:
            return
        data = self._data(side)
        key = str(data.get("dishKey") or side)
        cfg = data.get("config") or {}
        if key not in self._locked and key not in self._probing and "updateDeferral" in cfg:
            self._probing.add(key)
            message = sd.set_config_request(update_deferral=bool(cfg.get("updateDeferral")))
            self._work(lambda: self._probe(side, key, message))
        if side not in self._router_asked:
            self._router_asked.add(side)
            self._work(lambda: self._ask_router(side))

    def _probe(self, side, key, message):
        try:
            self._send(side, message, sd.SET_CONFIG_ANSWER)
            locked = False
        except sd.DishRefused as error:
            locked = error.code in (7, 16)
        except Exception:
            locked = None  # no answer: asked again next time
        return {"kind": "probe", "dishKey": key, "locked": locked}

    def _ask_router(self, side):
        try:
            answer = self._send(side, sd.request(sd.GET_STATUS), 3004, router=True, timeout=2.0)
            info = sd.device_info(sd._message(answer, 1))
            found = {"ok": True, "hardware": info.get("hardware") or ""}
        except Exception:
            found = {"ok": False, "hardware": ""}
        return {"kind": "router", "side": side, **found}

    def _mini(self, side) -> bool:
        hardware = (self._data(side).get("hardware") or "") + " " + self._router.get(side, {}).get("hardware", "")
        return "mini" in hardware.lower()

    @Property("QVariantList", notify=changed)
    def actions(self):
        """The buttons for the chosen dish, in the order the window shows them."""
        side = self._side()
        if not side:
            return []
        data = self._data(side)
        cfg = data.get("config") or {}
        locked = self._locked.get(str(data.get("dishKey") or side))
        router = self._router.get(side, {})
        rows = [
            {
                "key": "reboot",
                "title": "Перезавантажити антену",
                "kind": "button",
                "button": "Перезавантажити",
                "risky": True,
                "state": "",
            },
            {
                "key": "rf",
                "title": "Тиша в ефірі (антена не передає)",
                "kind": "toggle",
                "value": bool(data.get("rfInhibited")),
                "risky": not data.get("rfInhibited"),
                "state": "увімкнено — зв’язку немає" if data.get("rfInhibited") else "вимкнено",
            },
            {
                "key": "gps",
                "title": "Ігнорувати GPS антени",
                "kind": "toggle",
                "value": bool(data.get("gpsInhibited")),
                "risky": True,
                "state": "так" if data.get("gpsInhibited") else "ні",
                "hint": "Коли GPS глушать або підробляють: антена визначає місце без нього.",
            },
            {
                "key": "skyMap",
                "title": "Скинути мапу неба",
                "kind": "button",
                "button": "Скинути",
                "risky": False,
                "state": "",
                "hint": "Антена заповнить мапу знову, коли над нею пролітатимуть супутники.",
            },
            {
                "key": "deferral",
                "title": "Відкладати оновлення на 3 дні",
                "kind": "toggle",
                "value": bool(cfg.get("updateDeferral")),
                "risky": False,
                "state": "так" if cfg.get("updateDeferral") else "ні",
                "locked": locked is True,
            },
            {
                "key": "snow",
                "title": "Танення снігу",
                "kind": "choice",
                "value": SNOW_FROM_TEXT.get(cfg.get("snowMelt"), "auto"),
                "choices": [{"value": k, "text": t} for k, t in SNOW_TEXT.items()],
                "risky": False,
                "state": cfg.get("snowMelt") or "—",
                "locked": locked is True,
                "hint": "«Завжди» гріє антену й бере більше живлення.",
            },
        ]
        if router.get("ok"):
            rows += [
                {
                    "key": "speed",
                    "title": "Тест швидкості",
                    "kind": "button",
                    "button": "Почати",
                    "risky": False,
                    "state": "",
                    "hint": "≈30 с, бере весь канал: відео на цей час може гальмувати.",
                    "router": True,
                },
                {
                    "key": "ping",
                    "title": "Пінг в інтернет з роутера",
                    "kind": "button",
                    "button": "Пінг",
                    "risky": False,
                    "state": "",
                    "router": True,
                },
            ]
            if not self._mini(side):
                rows.append(
                    {
                        "key": "routerReboot",
                        "title": "Перезавантажити роутер Starlink",
                        "kind": "button",
                        "button": "Перезавантажити",
                        "risky": True,
                        "state": "",
                        "router": True,
                    }
                )
        rows.sort(key=lambda r: DANGER_ORDER.index(r["key"]) + 1 if r["key"] in DANGER_ORDER else 0)
        for row in rows:
            row["danger"] = row["key"] in DANGER_ORDER
            row["busy"] = bool(self._busy.get((side, row["key"])))
            result = self._results.get((side, row["key"]))
            row["result"] = result["text"] if result else ""
            row["ok"] = result["ok"] if result else True
            if row.get("locked"):
                row["reason"] = LOCKED_TEXT
            row.setdefault("hint", "")
            row.setdefault("locked", False)
        return plain(rows)

    @Slot(str, "QVariant", result="QVariantMap")
    def question(self, key, value=None):
        """What the confirmation says before a command: {title, text, risky, button} (the window adds «дрон у
        повітрі!» when the drone is or may be armed). Empty: no question, the command goes at once."""
        side = self._side()
        whose, name = SIDE_WHOSE.get(side, ""), SIDE_NAME.get(side, "")
        pc = " Цей ПК теж залишиться без інтернету." if self._pc_uses(side) else ""
        drone_dish = side in ("drone", "same")
        if key == "reboot":
            return {
                "title": f"Перезавантажити {SIDE_WHAT.get(side, '')}?",
                "text": "Антена перезапуститься: 1–2 хв без зв’язку."
                + (" Дрон піде у failsafe." if drone_dish else " Відео й керування дроном через інтернет зникнуть.")
                + pc,
                "risky": True,
                "button": "Перезавантажити",
            }
        if key == "routerReboot":
            return {
                "title": f"Перезавантажити {ROUTER_NAME.get(side, 'роутер')}?",
                "text": "Роутер перезапуститься: 1–2 хв без зв’язку через нього."
                + (" Дрон піде у failsafe." if drone_dish else " Відео й керування дроном через інтернет зникнуть.")
                + pc,
                "risky": True,
                "button": "Перезавантажити",
            }
        if key == "rf" and bool(value):
            back = (
                " Повернути передавач зі станції не вийде: до антени дрона не буде зв’язку — лише вимкнути й увімкнути"
                " живлення дрона."
                if side == "drone"
                else " Вимкнути «тишу» можна тут же, цією кнопкою."
            )
            return {
                "title": f"Тиша в ефірі: {name} перестане передавати?",
                "text": "Зв’язку через супутник не буде, доки «тишу» не вимкнуть."
                + (" Дрон піде у failsafe." if drone_dish else " Відео й керування дроном через інтернет зникнуть.")
                + pc
                + back,
                "risky": True,
                "button": "Увімкнути тишу",
            }
        if key == "gps":
            return {
                "title": f"{'Ігнорувати' if value else 'Знову брати'} GPS {whose}?",
                "text": "Антена "
                + (
                    "визначатиме місце без свого GPS (коли GPS глушать або підробляють)."
                    if value
                    else "знову братиме місце зі свого GPS."
                )
                + " Зв’язок може ненадовго зникнути, поки антена перебудовується"
                + (", тоді дрон піде у failsafe." if drone_dish else ".")
                + pc,
                "risky": True,
                "button": "Так",
            }
        if key == "skyMap":
            return {
                "title": f"Скинути мапу неба {whose}?",
                "text": "Зв’язок не зникне. Мапа почнеться з нуля й заповниться знову за кілька годин.",
                "risky": False,
                "button": "Скинути",
            }
        if key == "deferral":
            return {
                "title": "Відкладати оновлення антени на 3 дні?" if value else "Більше не відкладати оновлення?",
                "text": (
                    "Антена не ставитиме оновлення 3 дні."
                    if value
                    else "Антена ставитиме оновлення за своїм розкладом (може перезапуститися)."
                )
                + " Зв’язок зараз не зникне.",
                "risky": False,
                "button": "Так",
            }
        if key == "snow":
            what = SNOW_TEXT.get(str(value), "")
            return {
                "title": f"Танення снігу: «{what}»?",
                "text": "«Завжди» гріє антену й бере більше живлення; «авто» гріє лише коли треба."
                " Зв’язок не зникне, діє одразу.",
                "risky": False,
                "button": "Так",
            }
        if key == "speed":
            # Owner 2026-12-17: on the ground it starts at once; asked only while the drone is or may be in the air
            # («airOnly»: the window knows the arming, StarlinkControls.ask).
            return {
                "title": "Почати тест швидкості?",
                "text": "Триває ≈30 с і займає весь канал: відео й керування на цей час можуть гальмувати.",
                "risky": False,
                "airOnly": True,
                "button": "Почати",
            }
        # «ping»: a few seconds, the channel barely used, the link stays: no question (owner 2026-12-17).
        return {}

    # --- running a command ---------------------------------------------------------------------------------------
    @Slot(str, "QVariant")
    def run(self, key, value=None):
        side = self._side()
        if not side or self._busy.get((side, key)):
            return
        self._busy[(side, key)] = True
        self._results.pop((side, key), None)
        flight_recorder.event("starlink-command", key, side=side, value=value)
        self.changed.emit()
        self._work(lambda: self._command(side, key, value))

    def _work(self, job):
        def work():
            try:
                found = job()
            except Exception as error:  # noqa: BLE001 - told in the window, never raised in a thread
                found = {"kind": "error", "text": str(error)}
            if found is not None:
                self._done.emit(found)

        self._rt._run(work)

    def _command(self, side, key, value):
        out = {"kind": "command", "side": side, "key": key}
        try:
            if key == "reboot":
                try:
                    self._send(side, sd.reboot_request(), sd.REBOOT_ANSWER)
                except (ConnectionError, OSError):
                    pass  # a dish going down may close the connection before it answers
                text = "Команду надіслано: антена перезапускається (1–2 хв)"
            elif key == "routerReboot":
                try:
                    self._send(side, sd.reboot_request(), sd.REBOOT_ANSWER, router=True)
                except (ConnectionError, OSError):
                    pass
                text = "Команду надіслано: роутер перезапускається (1–2 хв)"
            elif key == "rf":
                answer = self._send(side, sd.inhibit_rf_request(bool(value)), sd.INHIBIT_RF_ANSWER)
                on = bool(sd._int(answer, 1, int(bool(value))))
                text = "Тишу ввімкнено: антена не передає" if on else "Передавач увімкнено"
            elif key == "gps":
                answer = self._send(side, sd.inhibit_gps_request(bool(value)), sd.INHIBIT_GPS_ANSWER)
                on = bool(sd._int(answer, 1, int(bool(value))))
                text = "Антена ігнорує свій GPS" if on else "Антена знову бере GPS"
            elif key == "skyMap":
                self._send(side, sd.clear_obstruction_map_request(), sd.CLEAR_OBSTRUCTION_MAP_ANSWER)
                text = "Антена прийняла скидання мапи неба"
            elif key == "deferral":
                self._send(side, sd.set_config_request(update_deferral=bool(value)), sd.SET_CONFIG_ANSWER)
                text = "Збережено"
            elif key == "snow":
                self._send(side, sd.set_config_request(snow_melt=str(value)), sd.SET_CONFIG_ANSWER)
                text = "Збережено: " + SNOW_TEXT.get(str(value), "")
            elif key == "ping":
                parts = []
                for address in PING_TARGETS:
                    found = sd.ping_result(
                        self._send(side, sd.ping_host_request(address), sd.PING_HOST_ANSWER, router=True)
                    )
                    if found["latencyMs"] is None:
                        parts.append(f"{address}: немає відповіді")
                    else:
                        ms = f"{found['latencyMs']:g}".replace(".", ",")
                        lost = f"{found['dropPct'] or 0:g}".replace(".", ",")
                        # no-break spaces: «38,8 мс» never splits over two lines (2.1.32 bench)
                        parts.append(f"{address}: {ms}\u00a0мс, втрати\u00a0{lost}\u00a0%")
                text = " · ".join(parts)
            elif key == "speed":
                text = self._speed(side)
            else:
                return {**out, "ok": False, "text": "Невідома команда"}
        except sd.DishRefused as error:
            if error.code in (7, 16) and key in ("deferral", "snow"):
                key_ = str(self._data(side).get("dishKey") or side)
                return {**out, "ok": False, "text": LOCKED_TEXT, "lockedKey": key_}
            return {**out, "ok": False, "text": "Не вийшло: " + sd.refusal_text(error.code)}
        except Exception:
            whom = (
                ROUTER_NAME.get(side, "роутер") if key in ("ping", "speed", "routerReboot") else SIDE_NAME.get(side, "")
            )
            return {**out, "ok": False, "text": f"Не вийшло: {whom} не відповідає"}
        return {**out, "ok": True, "text": text}

    def _speed(self, side):
        self._send(side, sd.start_speedtest_request(), sd.START_SPEEDTEST_ANSWER, router=True)
        started = self._clock()
        found = {}
        while self._clock() - started < SPEEDTEST_MAX_S:
            self._sleep(SPEEDTEST_STEP_S)
            found = sd.speedtest(
                self._send(side, sd.speedtest_status_request(), sd.SPEEDTEST_STATUS_ANSWER, router=True)
            )
            if not found["running"]:
                break
        if found.get("error"):
            return "Тест не вдався: " + found["error"]

        def mbps(v):
            return "—" if v is None else f"{v:g}".replace(".", ",")

        return f"↓ {mbps(found.get('downMbps'))} Мбіт/с · ↑ {mbps(found.get('upMbps'))} Мбіт/с"

    def _apply(self, found):
        kind = found.get("kind")
        if kind == "probe":
            self._probing.discard(found["dishKey"])
            if found["locked"] is not None:
                self._locked[found["dishKey"]] = found["locked"]
        elif kind == "router":
            self._router[found["side"]] = {"ok": found["ok"], "hardware": found["hardware"]}
        elif kind == "command":
            side, key = found["side"], found["key"]
            self._busy.pop((side, key), None)
            self._results[(side, key)] = {"ok": found["ok"], "text": found["text"]}
            if found.get("lockedKey"):
                self._locked[found["lockedKey"]] = True
            flight_recorder.event("starlink-command-done", found["text"], side=side, command=key, ok=found["ok"])
            if found["ok"] and key == "skyMap" and side in ("drone", "same"):
                self._rt.skyMapReset()  # the cached map goes at once; the window shows what the dish sends next
            if found["ok"]:
                self._rt.poll()  # the dish's new state (GPS, «тиша», settings) at once
        self.changed.emit()
