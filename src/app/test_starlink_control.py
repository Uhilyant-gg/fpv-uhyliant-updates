"""The Starlink window's buttons against a fake dish and router: real TCP servers speaking gRPC-Web.

Every request is checked byte for byte against the dish's own protos (its gRPC reflection, api_version 45,
firmware 2026.11): Request oneof numbers and the sub-messages' field numbers written out by hand below.
"""

import os
import socket
import struct
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402

import starlink_dish as sd  # noqa: E402
from starlink_runtime import StarlinkRuntime  # noqa: E402
from test_starlink_dish import msg, status_message  # noqa: E402

app = QCoreApplication.instance() or QCoreApplication([])
vint = sd._varint  # a raw varint (a key or a value)


def f32(n, v):
    return vint(n << 3 | 5) + struct.pack("<f", v)


def packed(n, values):
    body = struct.pack(f"<{len(values)}f", *values)
    return vint(n << 3 | 2) + vint(len(body)) + body


# The requests as the protoset says (Request: reboot 1001, dish_set_config 2010 {dish_config 1: DishConfig},
# DishConfig snow_melt_mode 1 / apply 1001, swupdate_three_day_deferral_enabled 7 / apply 7001,
# dish_clear_obstruction_map 2017, dish_inhibit_gps 2014 {inhibit_gps 1}, dish_inhibit_rf 2026 {inhibit_rf 1},
# start_speedtest 1027 {duration_s 1}, get_speedtest_status 1028, ping_host 1016 {address 3, size 4}).
EXPECTED = {
    "reboot": bytes.fromhex("ca3e00"),  # 1001<<3|2 = 8010
    # 2010<<3|2 = 16082 → d2 7d; then the sub-request's length, DishConfig in its field 1 (0a, length), the values:
    # swupdate_three_day_deferral_enabled 7 → 38 01, its apply 7001 → c8 b5 03 01; snow_melt_mode 1 → 08 01,
    # its apply 1001 → c8 3e 01. A false value is left out, as protobuf does.
    "deferral on": bytes.fromhex("d27d 08 0a06 3801 c8b50301"),
    "deferral off": bytes.fromhex("d27d 06 0a04 c8b50301"),
    "snow on": bytes.fromhex("d27d 07 0a05 0801 c83e01"),
    "clear map": bytes.fromhex("8a7e00"),  # 2017<<3|2 = 16138
    "gps on": bytes.fromhex("f27d020801"),  # 2014<<3|2 = 16114
    "gps off": bytes.fromhex("f27d00"),
    "rf on": bytes.fromhex("d27e020801"),  # 2026<<3|2 = 16210
    "rf off": bytes.fromhex("d27e00"),
    "speedtest": bytes.fromhex("9a4000"),  # 1027<<3|2 = 8218
    "speedtest status": bytes.fromhex("a24000"),  # 1028<<3|2 = 8226
    "ping 1.1.1.1": bytes.fromhex("c23f09") + b"\x1a\x071.1.1.1",  # 1016<<3|2 = 8130
}


def test_requests_are_encoded_as_the_protos_say():
    assert sd.reboot_request() == EXPECTED["reboot"]
    assert sd.set_config_request(update_deferral=True) == EXPECTED["deferral on"]
    assert sd.set_config_request(update_deferral=False) == EXPECTED["deferral off"]
    assert sd.set_config_request(snow_melt="on") == EXPECTED["snow on"]
    assert sd.clear_obstruction_map_request() == EXPECTED["clear map"]
    assert sd.inhibit_gps_request(True) == EXPECTED["gps on"]
    assert sd.inhibit_gps_request(False) == EXPECTED["gps off"]
    assert sd.inhibit_rf_request(True) == EXPECTED["rf on"]
    assert sd.inhibit_rf_request(False) == EXPECTED["rf off"]
    assert sd.start_speedtest_request() == EXPECTED["speedtest"]
    assert sd.speedtest_status_request() == EXPECTED["speedtest status"]
    assert sd.ping_host_request("1.1.1.1") == EXPECTED["ping 1.1.1.1"]


class FakeDevice:
    """A dish or router: answers each Request by its oneof number; records every request it got."""

    def __init__(self, answers):
        self.answers = answers  # oneof number -> (response field, body) | ("grpc", code, text) | "close"
        self.got = []
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(16)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                raw = b""
                while b"\r\n\r\n" not in raw:
                    raw += conn.recv(65536)
                head, _, body = raw.partition(b"\r\n\r\n")
                length = int(
                    [h for h in head.split(b"\r\n") if h.lower().startswith(b"content-length")][0].split(b":")[1]
                )
                while len(body) < length:
                    body += conn.recv(65536)
                assert b"POST /SpaceX.API.Device.Device/Handle" in head and b"application/grpc-web+proto" in head
                message = sd.unframe(body)
                self.got.append(message)
                number = next(iter(sd.decode(message)))
                answer = self.answers.get(number, ("grpc", 12, "Unimplemented"))
                if answer == "close":
                    continue
                if answer[0] == "grpc":
                    trailer = f"grpc-status:{answer[1]}\r\ngrpc-message:{answer[2]}\r\n".encode()
                    reply_body = b"\x80" + struct.pack(">I", len(trailer)) + trailer
                else:
                    field, payload = answer
                    payload = payload() if callable(payload) else payload
                    reply_body = sd.frame(msg(field, payload))
                conn.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/grpc-web+proto\r\nContent-Length: "
                    + str(len(reply_body)).encode()
                    + b"\r\n\r\n"
                    + reply_body
                )


def opener(port_for):
    def open_(host, port):
        return socket.create_connection(("127.0.0.1", port_for[(host, port)]), timeout=3)

    return open_


class Devices:
    activeId = "c1"


class Connections:
    def control_host(self, device_id):
        return "10.47.0.5"


class Shell:
    """The camera's SSH session: its forwarded TCP channels reach the drone's dish and the Mini's router."""

    ports = {}

    def __init__(self, host):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def open_tcp(self, host, port):
        return socket.create_connection(("127.0.0.1", Shell.ports[(host, port)]), timeout=3)


def config(deferral=False, snow=0):
    return vint(1 << 3) + vint(snow) + (vint(7 << 3) + vint(1) if deferral else b"")


def dish_status(dish_id, rf=False, gps_inhibit=False, deferral=False):
    base = status_message()
    info = msg(1, b"\x0a" + bytes([len(dish_id)]) + dish_id.encode())
    gps = msg(1015, vint(1 << 3) + vint(1) + (vint(4 << 3) + vint(1) if gps_inhibit else b""))
    outage = msg(1014, vint(1 << 3) + vint(14)) if rf else b""
    return base + info + gps + outage + msg(2000, config(deferral))


def runtime(ground=None, router=None, drone_dish=None, drone_router=None):
    ports = {}
    if ground:
        ports[(sd.DISH_HOST, sd.GRPC_WEB_PORT)] = ground.port
    if router:
        ports[(sd.ROUTER_HOST, sd.ROUTER_GRPC_WEB_PORT)] = router.port
    Shell.ports = {}
    if drone_dish:
        Shell.ports[(sd.DISH_HOST, sd.GRPC_WEB_PORT)] = drone_dish.port
    if drone_router:
        Shell.ports[(sd.ROUTER_HOST, sd.ROUTER_GRPC_WEB_PORT)] = drone_router.port
    rt = StarlinkRuntime(
        Devices(),
        Connections(),
        Shell,
        run_async=False,
        ground_open=opener(ports) if ground else None,
        router_open=opener(ports) if router else None,
    )
    rt.setActive(True)
    app.processEvents()
    return rt


def keys(control):
    return [a["key"] for a in control.actions]


def action(control, key):
    return next(a for a in control.actions if a["key"] == key)


def test_two_dishes_the_pilot_chooses_and_each_command_goes_to_that_one():
    drone = FakeDevice(
        {
            1004: (2004, dish_status("drone-dish")),
            2026: (2026, vint(1 << 3) + vint(1)),
            1001: (1001, b""),
            2010: ("grpc", 7, "Permission denied"),
        }
    )
    ground = FakeDevice({1004: (2004, dish_status("pc-dish")), 2017: (2015, b""), 2010: (2010, msg(1, config()))})
    rt = runtime(ground=ground, drone_dish=drone)
    c = rt.control
    assert [t["side"] for t in c.targets] == ["drone", "ground"]
    assert c.target == "drone" and c.targetText == "антена на дроні"
    # The window opened: the settings' permission learnt with the CURRENT value (nothing changes on the dish).
    rt.setMenuOpen(True)
    app.processEvents()
    assert EXPECTED["deferral off"] in drone.got
    assert action(c, "deferral")["locked"] and "акаунт Starlink" in action(c, "deferral")["reason"]
    assert "speed" not in keys(c), "no router answered next to the drone's dish"
    # «Тиша в ефірі» on the drone's dish: the question says what happens and that the station cannot undo it.
    q = c.question("rf", True)
    assert (
        q["risky"]
        and "спрацює фейлсейв дрона" in q["text"].lower()
        and "живлення дрона" in q["text"]
        and "ПК" not in q["text"]
    )
    c.run("rf", True)
    app.processEvents()
    assert EXPECTED["rf on"] in drone.got and EXPECTED["rf on"] not in ground.got, "only the drone's dish got it"
    assert action(c, "rf")["result"] == "Тишу ввімкнено: антена не передає"
    # The PC's dish chosen: the sky map is reset there, never on the drone's.
    c.setTarget("ground")
    app.processEvents()
    assert c.target == "ground"
    assert not action(c, "deferral")["locked"], "the PC's dish lets its settings change"
    q = c.question("reboot")
    assert "Цей ПК теж залишиться без інтернету" in q["text"]
    c.run("skyMap")
    app.processEvents()
    assert EXPECTED["clear map"] in ground.got and EXPECTED["clear map"] not in drone.got
    assert action(c, "skyMap")["result"] == "Антена прийняла скидання мапи неба"


def test_reboot_question_says_one_to_two_minutes_and_failsafe_and_a_closed_connection_is_sent():
    dish = FakeDevice({1004: (2004, dish_status("one")), 1001: "close"})
    rt = runtime(drone_dish=dish)
    c = rt.control
    q = c.question("reboot")
    assert q["title"] == "Перезапустити антену на дроні?"
    assert "1–2 хв без зв’язку" in q["text"] and "спрацює фейлсейв дрона" in q["text"].lower() and q["risky"]
    c.run("reboot")
    app.processEvents()
    assert EXPECTED["reboot"] in dish.got
    assert action(c, "reboot")["result"].startswith("Команду надіслано")


def test_one_router_for_both_router_commands_ping_and_speed_test():
    status_calls = {"n": 0}

    def speed_status():
        status_calls["n"] += 1
        running = status_calls["n"] < 3
        down = msg(1001, packed(1, [100.0, 250.5]))
        up = msg(1000, packed(1, [20.0, 41.5]))
        return (vint(1 << 3) + vint(1) if running else b"") + vint(2 << 3) + vint(7) + up + down

    router_status = msg(1, b"\x12\x02v3")  # WifiGetStatusResponse.device_info: hardware «v3» (Gen 3)
    router = FakeDevice(
        {
            1004: (3004, router_status),
            1016: (1016, msg(1, f32(2, 28.0))),
            1027: (1027, b""),
            1028: (1028, lambda: msg(1, speed_status())),
            1001: (1001, b""),
        }
    )
    same = dish_status("same-dish")
    ground = FakeDevice({1004: (2004, same)})
    drone = FakeDevice({1004: (2004, same)})
    rt = runtime(ground=ground, router=router, drone_dish=drone)
    c = rt.control
    c._sleep = lambda s: None
    assert [t["side"] for t in c.targets] == ["same"] and c.targetText.startswith("одна")
    rt.setMenuOpen(True)
    app.processEvents()
    assert {"speed", "ping", "routerReboot"} <= set(keys(c))
    c.run("ping")
    app.processEvents()
    assert EXPECTED["ping 1.1.1.1"] in router.got
    assert (
        action(c, "ping")["result"]
        == "1.1.1.1: 28\u00a0мс, втрати\u00a00\u00a0% · 8.8.8.8: 28\u00a0мс, втрати\u00a00\u00a0%"
    )
    c.run("speed")
    app.processEvents()
    assert EXPECTED["speedtest"] in router.got and EXPECTED["speedtest status"] in router.got
    assert action(c, "speed")["result"] == "↓ 250,5 Мбіт/с · ↑ 41,5 Мбіт/с"
    q = c.question("routerReboot")
    assert "спрацює фейлсейв дрона" in q["text"].lower() and "ПК теж" in q["text"]
    # One dish for both: its settings' check went straight from the PC, never through the camera.
    assert any(m[:2] == b"\xd2\x7d" for m in ground.got) and not any(m[:2] == b"\xd2\x7d" for m in drone.got)


def test_a_mini_router_is_not_rebooted_apart_from_the_dish():
    router = FakeDevice({1004: (3004, msg(1, b"\x12\x0bmini1_prod2"))})
    rt = runtime(drone_dish=FakeDevice({1004: (2004, dish_status("mini"))}), drone_router=router)
    rt.setMenuOpen(True)
    app.processEvents()
    assert "ping" in keys(rt.control) and "routerReboot" not in keys(rt.control)


def test_a_refused_command_says_why():
    dish = FakeDevice({1004: (2004, dish_status("x")), 2014: ("grpc", 7, "Permission denied")})
    rt = runtime(drone_dish=dish)
    rt.control.run("gps", True)
    app.processEvents()
    row = action(rt.control, "gps")
    assert not row["ok"] and row["result"] == "Не вийшло: антена не дозволяє цю команду без входу в акаунт Starlink"


def test_the_dish_tells_its_rf_silence_and_gps_ignore():
    s = sd.status(sd.decode(dish_status("z", rf=True, gps_inhibit=True)))
    assert s["rfInhibited"] and s["gpsInhibited"] and s["outageText"] == "передавач вимкнено («тиша в ефірі»)"
    s = sd.status(sd.decode(dish_status("z")))
    assert s["rfInhibited"] is False and s["gpsInhibited"] is False


def test_every_command_asks_first_and_the_dangerous_ones_come_last():
    """Owner 2026-12-15: a short «what happens and for how long» before EVERY command; the dangerous four last."""
    drone = FakeDevice({1004: (2004, dish_status("drone-dish")), 2010: (2010, msg(1, config()))})
    router = FakeDevice({1004: (3004, msg(1, b"\x12\x02v3"))})
    rt = runtime(ground=FakeDevice({1004: (2004, dish_status("pc-dish"))}), router=router, drone_dish=drone)
    c = rt.control
    for key in ("reboot", "rf", "gps", "skyMap", "deferral", "snow", "speed", "routerReboot"):
        q = c.question(key, True if key in ("rf", "gps", "deferral") else ("on" if key == "snow" else None))
        assert q.get("title") and q.get("text") and q.get("button"), key
    assert c.question("speed")["risky"] is False and "30 с" in c.question("speed")["text"]
    # Owner 2026-12-17: the speed test asks only in the air; the ping never asks.
    assert c.question("speed")["airOnly"] is True
    assert c.question("ping") == {}
    order = [a["key"] for a in c.actions]
    danger = [k for k in order if k in ("reboot", "routerReboot", "rf", "gps")]
    assert (
        order[-len(danger) :] == danger
        and danger == ["reboot", "routerReboot", "rf", "gps"]
        or "routerReboot" not in danger
    )
    assert all(a["danger"] == (a["key"] in ("reboot", "routerReboot", "rf", "gps")) for a in c.actions)
