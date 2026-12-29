"""Віртуальна камера SSC30KQ для перевірки станції без заліза.

    cd tools && sudo python3 -m virtual_camera [--state DIR] [--agent build/uhagent-x86_64]

На ПК власника — через tools/virtual_camera/start.ps1 (WSL). Команди в консолі (і через POST /vcam/cmd на 8099):
    стан | вимкнути | увімкнути | перезавантажити | скинути [повністю] | прошити наша|офіційна
    відео втрати 5 затримка 50 тремтіння 10 | керування втрати 5 затримка 50 тремтіння 10
    температура 85 | ніч | usb yuyv|mjpg|h264|вимк | сценарій [<назва> [вимк]] | команда <shell> | журнал | вихід
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import firmware, waybeam

ADMIN_PORT = 8099
WORDS = {
    "втрати": "loss",
    "loss": "loss",
    "затримка": "delay",
    "delay": "delay",
    "тремтіння": "jitter",
    "jitter": "jitter",
}

HELP = """Команди:
  стан                         що зараз на камері
  вимкнути / увімкнути         живлення (після увімкнення камера «забуває», як справжня: S01uhforget)
  перезавантажити              вимкнути й увімкнути
  скинути                      заводський стан: без пароля (чекає першого налаштування), без ID, агента, сторожа
  налаштувати <пароль>         «перше налаштування» на сторінці камери (робить людина; ≥8 символів)
  скинути повністю             те саме + новий SSH-ключ (як після перепрошивки: станція скаже «небезпечно»)
  прошити наша | офіційна      перепрошити з нуля (наша: без пароля, вхід лише ключем з U-Boot uh_keys)
  відео втрати 5 затримка 50 тремтіння 10      погіршити відео (%, мс, ±мс; 0 = без погіршення)
  керування втрати 5 затримка 50 тремтіння 10  погіршити канал керування (агент)
  профіль                      записані польоти через Starlink (обриви, втрати, затримка посекундно)
  профіль starlink-a | вимк    відео живе цей політ один раз, секунда за секундою; «вимк» — чисте відео
  температура 85               температура чипа, яку бачить станція
  ніч                          перемкнути нічний режим
  usb yuyv | h264 | вимк       USB-камера в роз’ємі камери (камера 2); h264 — непідходяща
  usb mjpg [важко|зайнято|жар] камера 2 лише з MJPG: кадрів менше, пауза через процесор, пауза через нагрів
  зона відмова <код> | вимк    вікно зони відмовляє з цією причиною (usb-priority, overlay…)
  сенсор 30 | вимк             найбільше кадрів, які дає сенсор (Waybeam урізає video0.fps до цього; як SSC30KQ)
  сенсор повільно 5 | вимк     сенсор дає стільки кадрів, хоч задано більше (SSC30KQ 2026-12-10: 5 замість 30)
  кадр на запит | вимк         повний кадр лише на запит станції (як Uhiles з intra refresh), без кадрів кліпу
  кодер відмовляє 1000 | 0     кодер SigmaStar не бере бітрейт нижче 1000: наш Waybeam іде на 1000 і пише /tmp/uhvenc-floor
  сценарій                     список сценаріїв (політ, втрати, failsafe…; їх вмикає й панель «Сценарії» станції)
  сценарій flight [вимк]       увімкнути / вимкнути сценарій; «сценарій усі вимк» — вимкнути всі
  польотник швидкість 57600    швидкість польотника MAVLink на ttyS2 (на ttyS3 — тихий Betaflight на 57600)
  betaflight швидкість 115200  швидкість тихого Betaflight на ttyS3
  crsf увімк | вимк            вхід приймача CRSF того ж Betaflight на ttyS4 (420000): телеметрія + канали від агента
  betaflight вимк | увімк      від’єднати / під’єднати тихий Betaflight (ttyS3 мовчить; скан при ввімкненні його не знайде)
  обрив увімк | вимк           зв’язок зник в обидва боки: відео, керування й SSH (як мертвий радіоканал), потім повернувся
  betaflight карта TAER1234    карта каналів Betaflight (map): порядок, у якому він бере канали приймача
  команда <shell>              виконати команду на камері (як по SSH)
  ipv6 <адреса> | вимк         публічна IPv6-адреса камери (SSH і агент відповідають і там)
  дрон <профіль>               інший дрон навколо камери (drones.py: bench, no-fc, ardupilot, betaflight-old-uvc, inav)
  польотник вимк | увімк       від’єднати / під’єднати польотник MAVLink на ttyS2
  копії так | ні | вимк        дві копії прошивки: камера може | не може | прошивка їх ще не знає (без цієї команди)
  копії версія 0.0-virtual     на камері ця старіша версія; «копії погана» — наступне оновлення не запрацює
  журнал                       останні дії станції на камері
  вихід                        вимкнути камеру й вийти"""


def command(camera, line: str) -> str:
    """One console command; the answer as text."""
    words = line.strip().split()
    if not words:
        return ""
    head = words[0].lower()
    if head in ("стан", "status", "state"):
        return json.dumps(camera.status(), ensure_ascii=False, indent=2)
    if head in ("вимкнути", "off"):
        camera.power_off()
        return "Камеру вимкнено."
    if head in ("увімкнути", "on"):
        camera.power_on()
        return f"Камеру увімкнено: {camera.ip}"
    if head in ("перезавантажити", "reboot"):
        camera.reboot()
        return "Камеру перезавантажено."
    if head in ("налаштувати", "setup"):
        password = " ".join(words[1:]).strip()
        return "Пароль задано." if camera.claim(password) else "Не вийшло: пароль вже задано або коротший за 8."
    if head in ("прошити", "flash"):
        kind = firmware.OURS if len(words) > 1 and words[1].lower() in ("наша", "ours", "uhyliant", "uhiles") else None
        if kind is None and not (len(words) > 1 and words[1].lower() in ("офіційна", "official")):
            return "прошити наша | прошити офіційна"
        camera.flash(kind or firmware.OFFICIAL)
        return "Прошито: " + ("наша прошивка (вхід лише ключем станції)." if kind else "офіційна OpenIPC.")
    if head in ("скинути", "reset"):
        full = len(words) > 1 and words[1].lower() in ("повністю", "full")
        camera.factory_reset(new_key=full)
        return "Скинуто до заводського стану" + (" з новим SSH-ключем." if full else ".")
    if head in ("відео", "video", "керування", "control"):
        link = camera.video_link if head in ("відео", "video") else camera.control_link
        values = {}
        for word, number in zip(words[1::2], words[2::2]):
            key = WORDS.get(word.lower())
            if key:
                values[key] = float(number.replace(",", "."))
        link.set(values.get("loss"), values.get("delay"), values.get("jitter"))
        return link.describe()
    if head in ("температура", "temp"):
        from . import rootfs

        rootfs.inside(camera.root, rootfs.TEMP_FILE).write_text(words[1] + "\n")
        return f"Температура чипа: {words[1]} °C"
    if head in ("ніч", "night"):
        camera.night = not camera.night
        return "Нічний режим: " + ("так" if camera.night else "ні")
    if head in ("зона", "zone") and len(words) > 1 and words[1] in ("відмова", "fail") and camera.zone is not None:
        code = words[2] if len(words) > 2 and words[2] not in ("вимк", "off") else ""
        camera.zone.fail = code
        return "Зона на камері: " + (f"відмовляє ({code})" if code else "працює")
    if head == "usb":
        kind = words[1] if len(words) > 1 else ""
        camera.usb_camera = kind if kind in waybeam.PIP_USB else ""
        camera.usb_load = {"важко": "busy", "зайнято": "full", "жар": "hot"}.get(words[2] if len(words) > 2 else "", "")
        return "USB-камера: " + " ".join(filter(None, (camera.usb_camera or "немає", camera.usb_load)))
    if head in ("кадр", "keys") and len(words) > 1:
        camera.keys_on_request = words[-1] not in ("вимк", "off")
        if camera.streamer:
            camera.streamer.keys_on_request = camera.keys_on_request
        return "Повний кадр: " + ("лише на запит" if camera.keys_on_request else "як у кліпі")
    if head in ("кодер", "encoder") and len(words) > 2 and words[1] in ("відмовляє", "refuses"):
        below = int(words[2]) if words[2].isdigit() else 0
        camera.encoder.refuse_below = below if camera.encoder else 0
        return f"Кодер не бере бітрейт нижче {below} кбіт/с" if below else "Кодер бере будь-який бітрейт"
    if head in ("сенсор", "sensor") and len(words) > 2 and words[1] in ("повільно", "slow"):
        slow = int(words[2]) if words[2].isdigit() and 1 <= int(words[2]) <= 240 else 0
        if camera.encoder:
            camera.encoder.sensor_slow = slow
        return f"Сенсор сповільнився: {slow} к/с, хоч задано більше" if slow else "Сенсор на своїй частоті"
    if head in ("сенсор", "sensor"):
        top = words[1] if len(words) > 1 else ""
        camera.sensor_fps = int(top) if top.isdigit() and 1 <= int(top) <= 240 else 0
        return "Сенсор: " + (f"щонайбільше {camera.sensor_fps} к/с" if camera.sensor_fps else "без обмеження")
    if head in ("профіль", "profile"):
        from . import starlink

        return starlink.command(camera.link_profile, words[1:])
    if head in ("сценарій", "scenario"):
        from . import scenarios

        return scenarios.command(camera.scenarios, words[1:])
    if head in ("команда", "run", "cmd"):
        code, out = camera.run(line.strip().split(None, 1)[1] if len(words) > 1 else "true")
        return f"{out.rstrip()}\n(код {code})"
    if head in ("дрон", "drone"):
        from . import drones

        return drones.apply(camera, words[1] if len(words) > 1 else "")
    if head in ("польотник", "fc") and len(words) == 2 and words[1] in ("вимк", "off", "увімк", "on"):
        camera.fc.plugged = words[1] in ("увімк", "on")
        return "Польотник MAVLink на ttyS2 " + ("під’єднано." if camera.fc.plugged else "від’єднано: порт мовчить.")
    if head in ("польотник", "fc") and len(words) > 2 and words[1] in ("швидкість", "baud") and words[2].isdigit():
        from . import fakefc

        baud = int(words[2])
        if baud not in fakefc.SPEEDS:
            return "Швидкості: " + ", ".join(map(str, fakefc.SPEEDS))
        camera.fc.line.set_baud(baud)
        return f"Польотник MAVLink на {rootfs_fc()} тепер на {baud}."
    if (
        head in ("betaflight", "бетафлайт")
        and len(words) > 2
        and words[1] in ("швидкість", "baud")
        and words[2].isdigit()
    ):
        from . import fakefc

        baud = int(words[2])
        if baud not in fakefc.SPEEDS:
            return "Швидкості: " + ", ".join(map(str, fakefc.SPEEDS))
        camera.betaflight.line.set_baud(baud)
        return f"Betaflight на ttyS3 тепер на {baud} (камера знайде його при наступному ввімкненні)."
    if head in ("betaflight", "бетафлайт") and len(words) == 2 and words[1] in ("вимк", "off", "увімк", "on"):
        camera.betaflight.plugged = words[1] in ("увімк", "on")
        return "Betaflight на ttyS3 " + ("під’єднано." if camera.betaflight.plugged else "від’єднано: порт мовчить.")
    if head in ("обрив", "cut") and len(words) > 1:
        return camera.set_cut(words[1] not in ("вимк", "off"))
    if head in ("betaflight", "бетафлайт") and len(words) > 2 and words[1] in ("карта", "map"):
        from . import fakefc

        try:
            fakefc.rc_map(words[2])
        except ValueError:
            return "Карта — 8 літер AERT1234 у будь-якому порядку, напр. TAER1234."
        camera.betaflight.map = words[2].upper()
        return f"Betaflight бере канали приймача за картою {camera.betaflight.map}."
    if head in ("crsf", "црсф") and len(words) > 1:
        camera.crsf.on = words[1] not in ("вимк", "off")
        return (
            "CRSF-вхід польотника на ttyS4 (420000) "
            + ("увімкнено" if camera.crsf.on else "вимкнено")
            + " — камера знайде його при наступному ввімкненні."
        )
    if head == "ipv6":
        address = words[1] if len(words) > 1 and words[1] not in ("вимк", "off") else ""
        return "IPv6 камери: " + (camera.set_ipv6(address) or "немає")
    if head in ("копії", "copies") and len(words) > 1:
        return camera.copies.command(words[1], words[2] if len(words) > 2 else "")
    if head in ("журнал", "log"):
        return "\n".join(f"{e['kind']:8} {e['text'][:150]}" for e in list(camera.events)[-40:])
    return HELP


def rootfs_fc():
    from . import rootfs

    return rootfs.FC_PORT


def admin(camera, port=ADMIN_PORT):
    """Control for scripts and tests: GET /vcam/state, POST /vcam/cmd (the console command as the body)."""

    class Admin(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, text, kind="application/json"):
            data = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/vcam/state":
                return self._send(200, json.dumps(camera.status(), ensure_ascii=False))
            if self.path == "/vcam/events":
                return self._send(200, json.dumps(list(camera.events), ensure_ascii=False))
            kind = {firmware.PATH: firmware.OFFICIAL, firmware.PATH_OWN: firmware.OURS}.get(self.path)
            package = firmware.package(kind, camera.copies.offered) if kind else None
            if package is not None:  # the test firmware for the station's «прошити з нуля» (firmware.py)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(package)))
                self.end_headers()
                self.wfile.write(package)
                return None
            return self._send(404, "{}")

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
            if self.path != "/vcam/cmd":
                return self._send(404, "{}")
            try:
                return self._send(200, command(camera, body), "text/plain")
            except Exception as error:  # noqa: BLE001 - said to the caller
                return self._send(500, f"{type(error).__name__}: {error}", "text/plain")

    server = ThreadingHTTPServer((camera.ip, port), Admin)  # the camera's address only
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="admin", daemon=True).start()
    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="virtual_camera", description="Віртуальна камера SSC30KQ (OpenIPC)")
    parser.add_argument("--state", default="/var/lib/uh-virtual-camera", help="де камера зберігає свої файли")
    parser.add_argument("--ip", default=None, help="адреса камери (за замовчуванням адреса цього комп’ютера)")
    parser.add_argument("--mac", default="", help="MAC камери (за замовчуванням MAC мережевої карти)")
    parser.add_argument("--agent", default="", help="x86-64 збірка агента (tools/build_agent.py --x86)")
    parser.add_argument("--video", default="", help="запис H.265/H.264 у форматі Annex B")
    parser.add_argument("--http-auth", choices=("writes", "all", "none"), default="writes")
    parser.add_argument("--boot-seconds", type=float, default=2.0)
    parser.add_argument("--fresh", action="store_true", help="почати з заводського стану")
    parser.add_argument("--no-console", action="store_true", help="без консолі (керування через порт 8099)")
    parser.add_argument("--drone", default="bench", help="який дрон навколо камери (drones.py)")
    args = parser.parse_args(argv)

    if not sys.platform.startswith("linux"):
        print("Віртуальна камера працює в Linux (на Windows — у WSL): tools/virtual_camera/start.ps1")
        return 2
    if os.geteuid() != 0:
        print("Потрібні права root (порти 22, 80, 554 і файлова система камери): sudo / wsl -u root")
        return 2
    if os.environ.get("VCAM_NAMESPACE") != "1":
        # Own mount namespace: the camera's mounts vanish with the program, whatever happens.
        env = dict(os.environ, VCAM_NAMESPACE="1", PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        cmd = ["unshare", "-m", "--propagation", "private", sys.executable, "-m", "virtual_camera", *sys.argv[1:]]
        os.execvpe("unshare", cmd, env)

    from . import video
    from .camera import VirtualCamera

    import fcntl

    state = Path(args.state)
    state.mkdir(parents=True, exist_ok=True)
    lock = open(state / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(f"Ця віртуальна камера вже працює ({state}): спершу вийдіть з неї («вихід»).")
        return 1
    agent = Path(args.agent) if args.agent else Path(__file__).resolve().parents[2] / "build" / "uhagent-x86_64"
    camera = VirtualCamera(
        state,
        ip=args.ip,
        mac=args.mac,
        agent=agent,
        clip=Path(args.video) if args.video else video.DEFAULT_CLIP,
        http_auth=args.http_auth,
        boot_s=args.boot_seconds,
    )
    import signal

    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    if args.drone != "bench":
        from . import drones

        print(drones.apply(camera, args.drone))
    camera.build(fresh=args.fresh)
    camera.power_on()
    admin(camera)
    print(
        f"Віртуальна камера працює: {camera.ip} (MAC {camera.mac}), "
        + (
            "наша прошивка (вхід лише ключем)"
            if camera.ours
            else ("пароль задано" if camera.claimed() else "чекає першого налаштування (/setup.html)")
        )
    )
    print(f"У станції: «Пристрої» → додати вручну → {camera.ip}. Керування: http://{camera.ip}:{ADMIN_PORT}")
    sys.stdout.flush()
    try:
        if args.no_console:
            threading.Event().wait()
        print(HELP)
        while True:
            try:
                line = input("камера> ")
            except EOFError:
                threading.Event().wait()
            if line.strip().lower() in ("вихід", "exit", "quit"):
                break
            try:
                print(command(camera, line))
            except Exception as error:  # noqa: BLE001 - the console goes on
                print(f"Помилка: {error}")
    except KeyboardInterrupt:
        pass
    finally:
        camera.close()
        print("Камеру вимкнено.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
