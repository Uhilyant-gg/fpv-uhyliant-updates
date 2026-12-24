"""The drone camera's USB camera as «Камера 2 · USB» (owner 2026-12-16): its own stream only (no composed picture),
sent only while its window is open in flight, the same ⚙ as the main camera (preset, name)."""

import json
import threading

import camera_agent
import camera_pip as cp
from camera_pip import CameraPip, problem_text, usb_text


class Devices:
    def __init__(self, active="cam"):
        self.activeId = active


class Connections:
    def __init__(self, host="10.0.0.2"):
        self.host = host

    def control_host(self, camera):
        return self.host


def state(**over):
    st = {
        "ok": True,
        "usb": {
            "present": True,
            "supported": True,
            "id": "534d:2109",
            "name": "USB Video",
            "kind": "grabber",
            "format": "YUYV",
            "width": 720,
            "height": 576,
            "fps": 25,
        },
        "preset": "auto",
        "dev": "",
        "hold": False,
        "stream": {"wanted": False, "on": False, "pt": 99, "kbps": 0, "error": "", "pdelta": 1},
        "error": "",
        "httpStatus": 200,
    }
    for key, value in over.items():
        if key == "usb":
            st["usb"] = {**st["usb"], **value}
        else:
            st[key] = value
    return st


class Agent:
    """The camera's /api/v1/pip as our Waybeam module answers it (Uhiles 2.1.32: no composing), through the agent."""

    def __init__(self, ours=True):
        self.ours = ours
        self.calls = []
        self.st = state()
        self.answer = True
        self.missing = False

    def runs_ours_at(self, host):
        return self.ours and host == "10.0.0.2"

    def encoder_json(self, host, path):
        self.calls.append(path)
        if not self.answer:
            return None
        if self.missing:
            return {"httpStatus": 404}
        query = path.partition("?")[2]
        for item in filter(None, query.split("&")):
            key, _, value = item.partition("=")
            if key == "stream":
                on = value == "1"
                self.st["stream"] = {**self.st["stream"], "wanted": on, "on": on}
            elif key == "pdelta":
                self.st["stream"] = {**self.st["stream"], "pdelta": int(value)}
            elif key in ("preset", "dev"):
                self.st[key] = value
            else:
                self.st[key] = value == "1"
        return json.loads(json.dumps(self.st))


class Thermal:
    def __init__(self, receive=True):
        self.receive = receive
        self.step = 1
        self.live, self.fps, self.kbps, self.breaks = False, 0.0, 0, 0

    def can_receive(self, camera):
        return self.receive

    def port_step(self, camera):
        return self.step


def make(agent=None, host="10.0.0.2", store=None, receive=True, active="cam", clock=None):
    agent = agent or Agent()
    pip = CameraPip(
        Devices(active),
        Connections(host),
        agent,
        store_path=store,
        run_async=False,
        poll_ms=0,
        clock=clock or (lambda: 0.0),
    )
    pip.thermal = Thermal(receive)
    return pip, agent


# --- listed as «Камера 2 · USB» ---------------------------------------------------------------------------------------
def test_listed_as_camera_2_usb_while_a_device_is_plugged_in():
    pip, agent = make()
    pip.refresh()
    assert pip.available and pip.label == "Камера 2 · USB"
    agent.st["usb"] = {**agent.st["usb"], "kind": "thermal"}
    pip.refresh()
    assert pip.label == "Тепловізор · USB"
    pip.setName("Денна")  # its ⚙ «Назва», as the main camera's
    assert pip.label == "Денна · USB" and pip.ownName == "Денна"
    pip.setName("")
    assert pip.label == "Тепловізор · USB"
    agent.st["usb"] = {"present": False}
    pip._asked_at = -1e9
    pip.refresh()
    assert not pip.available and pip.label == ""


def test_not_our_firmware_shows_nothing():
    pip, agent = make(agent=Agent(ours=False))
    pip.refresh()
    assert not agent.calls and not pip.available


# --- sent only while its window is open in flight (owner 2026-12-16: «для збереження трафіку») ------------------------
def test_the_camera_sends_it_only_while_its_window_is_open_in_flight():
    pip, agent = make()
    pip.refresh()
    assert "/api/v1/pip?hold=1" in agent.calls, "no window open yet: held"
    assert any("stream=1" in c for c in agent.calls), "its own stream asked for (never composed)"
    assert not pip.sending and "вікно закрите" in pip.notSendingWhy
    pip.set_shown(True)  # extra_windows opened «Камера 2 · USB»
    assert agent.calls[-1] == "/api/v1/pip?hold=0" and pip.sending and pip.notSendingWhy == ""
    pip.set_shown(False)  # the pilot closed it
    assert agent.calls[-1] == "/api/v1/pip?hold=1" and not pip.sending
    assert agent.st["usb"]["present"] and agent.st["preset"] == "auto", "the device and its settings stay"


def test_held_after_the_flight_and_sent_again_at_the_next():
    """«Вийти»: the flown camera stops the USB stream (hold=1) even with nothing looked at; the next flight with the
    window open: hold=0."""
    pip, agent = make()
    pip.set_shown(True)
    pip.refresh()
    assert agent.st["hold"] is False
    pip._devices.activeId = ""  # «Вийти»
    pip.refresh()
    assert agent.calls[-1] == "/api/v1/pip?hold=1" and agent.st["hold"] is True
    calls = len(agent.calls)
    pip.refresh()
    assert len(agent.calls) == calls, "held once, not every poll"
    pip._devices.activeId = "cam"
    pip.refresh()
    assert "/api/v1/pip?hold=0" in agent.calls[calls:]


def test_the_home_gear_of_a_held_camera_keeps_it_held():
    pip, agent = make(active="")
    agent.watched = lambda: "cam"
    pip.set_shown(True)
    pip.refresh()
    assert "/api/v1/pip?hold=1" in agent.calls and agent.st["hold"] is True


def test_a_firmware_without_hold_is_not_asked():
    pip, agent = make()
    del agent.st["hold"]
    pip.refresh()
    pip._devices.activeId = ""
    pip.refresh()
    assert not any("hold=" in c for c in agent.calls)


def test_the_router_mapped_the_next_port_elsewhere_the_camera_is_told():
    pip, agent = make()
    pip.thermal.step = 7
    pip.refresh()
    assert any("stream=1" in c and "pdelta=7" in c for c in agent.calls)


def test_no_way_to_show_it_no_own_stream_and_never_composed():
    pip, agent = make(receive=False)
    pip.refresh()
    assert not any("stream=" in c or "enabled=" in c for c in agent.calls) and not pip.streamOn


def test_the_stream_cannot_start_says_why_and_composes_nothing():
    """Owner 2026-12-16: no fallback to the composed picture — «не надсилає» with the camera's reason."""
    pip, agent = make()
    pip.set_shown(True)
    agent.st["error"] = "encoder"
    agent.st["stream"] = {**agent.st["stream"], "error": "encoder"}
    real = agent.encoder_json
    agent.encoder_json = lambda host, path: {**real(host, path), "stream": {**agent.st["stream"], "on": False}}
    pip.refresh()
    assert not pip.sending and pip.notSendingWhy.startswith("не надсилає: камера не змогла запустити кодування")
    assert not any("stream=0" in c or "enabled=" in c for c in agent.calls)


def test_a_usb_camera_we_cannot_take_says_why_once_and_in_its_window():
    """Bench 2.1.46: a USB camera the drone's camera cannot take: the ⚙ said the reason twice, the window was black."""
    pip, agent = make()
    pip.set_shown(True)
    agent.st = state(usb={"supported": False, "format": "H264"}, error="format")
    pip.refresh()
    assert pip.cannotWhy == pip.notSendingWhy and "дає лише H264" in pip.cannotWhy
    assert pip.message == "", "the status line has said it"
    agent.st = state()
    pip.refresh()
    pip.refresh()
    assert pip.sending and pip.cannotWhy == "" and pip.message == ""
    pip.set_shown(False)
    assert pip.notSendingWhy and pip.cannotWhy == "", "a closed window's rest is no trouble"


MJPG_USB = {"format": "MJPG", "kind": "thermal", "id": "32c9:2004", "width": 640, "height": 512, "fps": 50}


def test_an_mjpg_camera_an_older_firmware_refuses_needs_a_newer_firmware_not_another_camera():
    pip, agent = make()
    dev = {"id": "32c9:2004", "name": "ircam-composite", "kind": "thermal", "ok": False, "why": "mjpeg", "fmt": "MJPG"}
    agent.st = state(usb={**MJPG_USB, "supported": False}, error="format", devices=[dev])
    pip.refresh()
    assert "оновіть" in pip.cannotWhy and "потрібна камера" not in pip.cannotWhy
    assert "оновіть" in pip.devices[0]["why"]
    # the newer one refuses only sizes it cannot decode
    agent.st = state(
        usb={**MJPG_USB, "supported": False},
        error="format",
        devices=[dev],
        offers={"32c9:2004": "MJPG 3840x2160@30"},
    )
    pip.refresh()
    assert "завеликого розміру" in pip.cannotWhy and "оновіть" not in pip.cannotWhy + pip.devices[0]["why"]


def test_an_mjpg_camera_says_what_holds_its_frames_the_link_or_the_cameras_processor():
    """Owner 2026-12-22: decoded on the camera's processor, the main video first: fewer frames, then a pause (what a
    firmware up to 2.1.50 does)."""
    pip, agent = make()
    pip.set_shown(True)
    stream = {"wanted": True, "on": True, "fps": 12.6, "kbpsReal": 402, "w": 640, "h": 512, "pdelta": 1}

    def look(why="", fps=25, level=3, paused=False, **over):
        agent.st = state(
            usb=MJPG_USB,
            level=level,
            stream={**stream, "paused": paused},
            mjpg={"half": False, "fps": fps, "ms": 9.1, "bad": 0, "why": why},
            **over,
        )
        pip.refresh()

    look()
    assert pip.sending and pip.cannotWhy == "" and pip.streamInfo == "13 к/с · 402 кбіт/с · 640×512"
    look(why="cpu", fps=13)
    assert pip.sending and "процесор" in pip.streamInfo
    look(why="heat", fps=8)
    assert pip.sending and "гаряча" in pip.streamInfo
    look(why="cpu", fps=0, paused=True)
    assert not pip.sending and "процесор" in pip.notSendingWhy and "канал" not in pip.notSendingWhy
    assert pip.pauseWhy == pip.notSendingWhy and pip.cannotWhy == ""
    look(why="heat", fps=0, paused=True)
    assert "гаряча" in pip.notSendingWhy and "повернеться" in pip.streamInfo
    look(why="cpu", fps=0, paused=True, level=0)
    assert pip.notSendingWhy == cp.PAUSE_LINK, "the link is told first: it holds every kind of camera 2"
    look(paused=True, level=0)
    assert pip.notSendingWhy == cp.PAUSE_LINK
    look(error="mjpeg-bad")
    assert "кабель" in problem_text(agent.st)
    look()
    assert pip.pauseWhy == ""


def test_a_slowed_camera_2_is_information_and_only_an_overheated_chip_stops_it():
    """Owner 2026-12-24: the firmware that says «slow» never pauses camera 2 for the link or the processor."""
    pip, agent = make()
    pip.set_shown(True)
    pip.thermal.live, pip.thermal.fps, pip.thermal.kbps = True, 5.0, 66

    def look(slow, level=3, paused=False, **over):
        stream = {"wanted": True, "on": True, "fps": 5.0, "kbpsReal": 64, "w": 352, "h": 288, "pdelta": 1}
        agent.st = state(level=level, slow=slow, stream={**stream, "paused": paused}, **over)
        pip.refresh()

    for slow, level, word in (("link", 0, "канал"), ("cpu", 3, "процесор"), ("heat", 3, "гаряча")):
        look(slow, level)
        assert pip.sending and not pip.lagging and pip.pauseWhy == pip.notSendingWhy == pip.cannotWhy == ""
        assert word in pip.streamInfo and word in pip.summary and "пауза" not in pip.summary + pip.streamInfo
    look("", mjpg={"half": False, "fps": 25, "ms": 9.1, "bad": 0, "why": ""})
    assert pip.streamInfo == "5 к/с · 64 кбіт/с · 352×288"
    look("heat", 0, paused=True)
    assert pip.lagging and not pip.sending and pip.pauseWhy == cp.HEAT_STOP == pip.notSendingWhy
    assert "перегрілась" in pip.pauseWhy and "пауза" not in pip.pauseWhy and "канал" not in pip.pauseWhy


def test_the_flown_drones_camera_2_is_looked_at_every_second_until_its_picture_comes():
    now = [100.0]
    pip, agent = make(clock=lambda: now[0])
    pip._poll_ms = cp.POLL_MS
    pip.remembers = lambda camera: camera == "cam"
    pip.set_shown(True)
    plugged(agent, None)  # the camera has just started: its USB device is not up yet
    asked = len(agent.calls)
    for _ in range(4):
        now[0] += 1
        pip.refresh()
    assert len(agent.calls) == asked + 4 and pip._timer.interval() == cp.HURRY_MS
    now[0] += cp.HURRY_S
    pip.refresh()
    assert pip._timer.interval() == cp.POLL_MS, "bounded: a camera 2 that never comes back is no load"
    pip.cameraEvent("back", {"host": "10.0.0.2"})
    pip.refresh()
    assert pip._timer.interval() == cp.HURRY_MS, "the camera is back: anew"
    pip.thermal.live = True
    pip.refresh()
    assert pip._timer.interval() == cp.POLL_MS
    pip.thermal.live = False
    pip.set_shown(False)
    pip.refresh()
    assert pip._timer.interval() == cp.POLL_MS, "its window is closed: nobody waits for it"


def test_an_older_firmware_opening_its_stream_is_never_switched_off():
    """Bench 2.1.31 (E3822A): Uhiles 2.1.31 says ``active`` for the seconds its own stream is still opening;
    ``enabled=0`` there switched the USB camera off altogether («немає сигналу»). Only a stream that cannot start
    (``error``) gets the composed picture switched off, once."""
    pip, agent = make()
    agent.st.update(enabled=True, active=True)  # composing until the stream is up
    pip.refresh()
    pip.refresh()
    assert any("stream=1" in c for c in agent.calls)
    assert not any("enabled=" in c for c in agent.calls), "never while the stream is opening"
    agent.st["stream"] = {**agent.st["stream"], "error": "encoder"}  # the camera cannot: composes again
    pip.refresh()
    assert agent.calls.count("/api/v1/pip?enabled=0") == 1
    assert pip.notSendingWhy, "says why"
    pip.refresh()
    pip.refresh()
    assert agent.calls.count("/api/v1/pip?enabled=0") == 1, "once"


def test_a_usb_camera_switched_off_by_an_older_station_is_switched_on_again_once():
    pip, agent = make()
    agent.st.update(enabled=False, active=False)
    pip.refresh()
    assert agent.calls.count("/api/v1/pip?enabled=1") == 1 and agent.st["enabled"] is True
    agent.st["enabled"] = False  # the pilot's own older choice comes back: not fought
    pip.refresh()
    pip.refresh()
    assert agent.calls.count("/api/v1/pip?enabled=1") == 1


def test_a_firmware_without_composing_gets_no_switch():
    pip, agent = make()
    pip.set_shown(True)
    pip.refresh()
    pip.refresh()
    assert not any("enabled=" in c for c in agent.calls)


def test_a_firmware_without_the_second_stream_says_update():
    pip, agent = make()
    del agent.st["stream"]
    pip.set_shown(True)
    pip.refresh()
    assert not any("stream=" in c for c in agent.calls) and "оновіть" in pip.notSendingWhy


# --- the same ⚙ as the main camera: preset, device, name ----------------------------------------------------------
def test_preset_and_device_are_kept_per_camera_and_given_back(tmp_path):
    store = tmp_path / "camera-thermal.json"
    pip, agent = make(store=store)
    pip.refresh()
    pip.setPreset("max")
    assert agent.calls[-1] == "/api/v1/pip?preset=max" and pip.preset == "max"
    pip.setPreset("huge")
    assert agent.calls[-1] == "/api/v1/pip?preset=max", "not a preset: nothing sent"
    agent.st["devices"] = [{"id": "534d:2109", "ok": True}, {"id": "0bda:5830", "ok": True}]
    pip.refresh()
    pip.setDevice("0bda:5830")
    assert agent.calls[-1] == "/api/v1/pip?dev=0bda%3A5830"
    assert json.loads(store.read_text())["cam"] == {"preset": "max", "dev": "0bda:5830"}
    # the camera forgot them (a reflash): given back once it is heard again
    agent2 = Agent()
    pip2, _ = make(agent=agent2, store=store)
    pip2.refresh()
    assert any("preset=max" in c and "dev=0bda%3A5830" in c for c in agent2.calls)


def test_old_saved_corner_size_and_display_are_dropped(tmp_path):
    store = tmp_path / "camera-thermal.json"
    store.write_text(json.dumps({"cam": {"enabled": False, "size": 40, "corner": "bl", "display": "corner"}}))
    pip, agent = make(store=store)
    pip.refresh()
    assert pip.saved("cam") == {}
    assert not any(k in c for c in agent.calls for k in ("size=", "corner=", "swap=", "enabled="))


def test_hardware_line_says_whether_it_is_sent_and_what_arrives():
    pip, agent = make()
    pip.set_shown(True)
    pip.refresh()
    assert pip.summary.startswith("надсилає · не доходить") and pip.lagging
    pip.thermal.live, pip.thermal.fps, pip.thermal.kbps, pip.thermal.breaks = True, 24.8, 402, 2
    assert pip.summary == "надсилає · 25 к/с · 402 кбіт/с · обривів: 2" and not pip.lagging
    assert pip.receivedKbps == 402
    agent.st["stream"] = {**agent.st["stream"], "paused": True}
    pip.refresh()
    assert "пауза" in pip.summary and pip.lagging and not pip.sending
    pip.set_shown(False)
    agent.st["stream"] = {**agent.st["stream"], "paused": False}
    pip.refresh()
    assert "вікно закрите" in pip.summary


def test_home_screen_camera_settings_ask_the_watched_camera():
    pip, agent = make(active="")
    agent.watched = lambda: "cam"
    pip.refresh()
    assert agent.calls[0] == "/api/v1/pip" and pip.available and pip.cameraId == "cam"
    agent.watched = lambda: ""
    pip.refresh()
    assert not pip.available and pip.cameraId == ""


# --- small things ---------------------------------------------------------------------------------------------------
def test_texts():
    assert problem_text({"error": "no-usb"}) == ""
    assert problem_text({"error": ""}) == ""
    assert "кодування" in problem_text({"error": "encoder"})
    assert "xyz" in problem_text({"error": "xyz"})
    assert usb_text({}) == ""
    assert not hasattr(cp, "CORNERS") and not hasattr(cp, "STREAM_SILENT_S"), "the composed picture's leftovers"


def test_no_answer_puts_back_what_the_camera_had():
    pip, agent = make()
    pip.refresh()
    agent.answer = False
    pip.setPreset("min")
    assert pip.preset == "auto" and pip.message


def made_with_ladder(clock=None):
    """A camera that already has an earlier choice of this station (its settings were given back once)."""
    agent = Agent()
    agent.st = state(preset="auto", ladder=True, anyKbps=True)
    pip, agent = make(agent, clock=clock)
    pip.refresh()
    pip.setPreset("k6144")
    pip.refresh()
    assert agent.st["preset"] == "k6144"
    return pip, agent


def hold_requests(pip):
    """The camera's answers wait: returns the function that lets them come (in the order asked)."""
    held, real = [], pip._run
    pip._run = lambda *a, **k: held.append((a, k))

    def let_go():
        pip._run = real
        for a, k in held:
            real(*a, **k)

    return held, let_go


def test_a_change_made_while_another_is_on_its_way_reaches_the_camera():
    """Bench 2.1.51 M3: it was dropped for good, the panel showed the new step and the camera kept the old one."""
    pip, agent = made_with_ladder()
    held, let_go = hold_requests(pip)
    pip.setPreset("k1946")
    pip.setPreset("k600")
    pip.setPreset("k300")
    assert len(held) == 1, "one request at a time"
    let_go()
    assert agent.st["preset"] == "k300" == pip.wantedPreset, "the last choice, at once"
    assert not any("k600" in c for c in agent.calls), "a step in between is not sent"
    calls = len(agent.calls)
    pip.refresh()
    assert len(agent.calls) == calls + 1, "only the usual look afterwards"


def test_a_change_without_an_answer_is_sent_again():
    clock = [0.0]
    pip, agent = made_with_ladder(lambda: clock[0])
    agent.answer = False
    pip.setPreset("k300")
    agent.answer = True
    assert agent.st["preset"] == "k6144"
    pip.refresh()
    assert agent.st["preset"] == "k6144", "not at once: a camera in trouble is not flooded"
    clock[0] += cp.RESEND_S
    pip.refresh()
    assert agent.st["preset"] == "k300"


def test_a_change_the_camera_refuses_is_not_repeated():
    clock = [0.0]
    pip, agent = made_with_ladder(lambda: clock[0])
    real = agent.encoder_json
    agent.encoder_json = lambda host, path: (
        (agent.calls.append(path), {"httpStatus": 400})[1] if "preset" in path else real(host, path)
    )
    agent.calls.clear()
    pip.setPreset("k300")
    for _ in range(5):
        clock[0] += 10
        pip.refresh()
    assert len([c for c in agent.calls if "preset" in c]) == 1


def test_a_look_answered_late_does_not_undo_a_change_on_its_way():
    pip, agent = made_with_ladder()
    held, let_go = hold_requests(pip)
    pip.refresh()  # a look, then a choice before its answer
    pip.setPreset("k300")
    assert len(held) == 2
    pip._take("cam", state(preset="auto", ladder=True, anyKbps=True), "", None)
    assert pip.busy and pip.preset == "k300", "the older answer says nothing of the choice"
    let_go()
    assert agent.st["preset"] == "k300" == pip.preset and not pip.busy


def test_lost_polls_hide_it_after_three():
    pip, agent = make()
    pip.refresh()
    agent.answer = False
    for _ in range(2):
        pip.refresh()
    assert pip.available
    pip.refresh()
    assert not pip.available


def test_a_firmware_without_it_is_asked_a_few_times_then_only_every_five_minutes():
    now = [0.0]
    agent = Agent()
    agent.missing = True
    agent.report_for = lambda camera: {"uptimeS": 5000}  # the camera has run for long: no «it still starts»
    pip, _ = make(agent=agent, clock=lambda: now[0])
    now[0] = 100.0  # reached long ago
    pip._up_at["cam"] = 0.0
    pip._reachable = "cam"
    asked_at = []
    for second in range(100, 1300):
        now[0] = float(second)
        before = len(agent.calls)
        pip.refresh()
        if len(agent.calls) > before:
            asked_at.append(second - 100)
    # bounded tries with growing pauses, never a flood: 11 asks in the first 3 minutes, then one every 5 minutes
    assert asked_at == [0, 1, 2, 4, 6, 9, 15, 27, 51, 99, 195, 495, 795, 1095], asked_at
    assert agent.calls == ["/api/v1/pip"] * len(asked_at) and not pip.available


def test_the_video_program_started_anew_is_asked_about_camera_two_again_in_seconds():
    """Bench 2.1.50, fault C, by the flight's black box of 23:08: camera 2 ran, the camera's video program was killed
    (23:20:28), two asks got no answer, the third (9 s after the kill, the new program 5 s old) got HTTP 404 — and the
    next ask went out 301 s later, though the camera had the device «present, not wanted» from the 12th second."""
    now = [0.0]
    agent = Agent()
    agent.report_for = lambda camera: {"uptimeS": 800 + now[0]}  # the camera itself did not restart
    pip, _ = make(agent=agent, clock=lambda: now[0])
    asked_at = []

    def tick(second):
        now[0] = float(second)
        before = len(agent.calls)
        pip.refresh()
        if any(call == "/api/v1/pip" for call in agent.calls[before:]):
            asked_at.append(second)

    for second in range(0, 701, 3):  # 11 min of camera 2, asked every 3 s
        tick(second)
    assert pip.available and pip.streamOn
    del asked_at[:]
    agent.answer = False  # the video program is gone
    tick(702)
    tick(705)
    agent.answer, agent.missing = True, True  # the new one answers, its USB part is not up yet
    tick(708)
    assert not pip.available and asked_at == [702, 705, 708]
    agent.missing = False
    agent.st = state()  # as the camera said it from then on: the device there, its stream not wanted
    sent = len(agent.calls)
    for second in range(709, 730):
        tick(second)
    assert asked_at[3] == 709, asked_at  # a second after the 404, not 300
    assert pip.available and "/api/v1/pip?stream=1&pdelta=1" in agent.calls[sent:]  # and its stream is asked for again


def test_without_the_new_tries_the_same_restart_is_the_five_minutes_of_the_bench(monkeypatch):
    """The cause of fault C, proven: the station before this change (no tries past the camera's start) asks 300 s after
    that one 404, as the black box shows (404 at 716,3 s of the flight, the next ask 301 s later)."""
    monkeypatch.setattr(cp, "PIP_RETRY_STEPS", ())
    now = [0.0]
    agent = Agent()
    agent.report_for = lambda camera: {"uptimeS": 800 + now[0]}
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()
    now[0] = 708.0
    agent.missing = True
    pip.refresh()  # the one 404
    agent.missing = False
    asked = len(agent.calls)
    for second in range(709, 1008):
        now[0] = float(second)
        pip.refresh()
    assert len(agent.calls) == asked and not pip.available  # 299 s: not one ask
    now[0] = 1008.0
    pip.refresh()
    assert pip.available


def test_a_video_program_that_stays_away_is_asked_with_growing_pauses():
    now = [0.0]
    agent = Agent()
    agent.report_for = lambda camera: {"uptimeS": 800 + now[0]}
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()
    agent.missing = True
    asked_at = []
    for second in range(100, 300):
        now[0] = float(second)
        before = len(agent.calls)
        pip.refresh()
        if len(agent.calls) > before:
            asked_at.append(second - 100)
    assert asked_at == [0, 1, 2, 4, 6, 9, 15, 27, 51, 99, 195], asked_at
    agent.missing = False
    now[0] = 400.0
    pip.cameraEvent("back", {"host": "10.0.0.2"})  # the camera is back: asked at once, the row starts anew
    pip.refresh()
    assert pip.available and pip._refused == {}


def test_a_404_right_after_the_camera_is_reached_is_asked_again_at_once():
    # Bench 2.1.36 row 16: the pip answered 404 right after an in-flight reboot and camera 2 came back after 5 min.
    now = [0.0]
    agent = Agent()
    agent.missing = True
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()
    now[0] = 0.5
    pip.refresh()
    assert agent.calls == ["/api/v1/pip"]
    now[0] = 1.5
    agent.missing = False
    pip.refresh()
    assert pip.available


def test_a_404_while_the_agent_says_the_camera_just_booted_is_not_old_firmware():
    now = [0.0]
    agent = Agent()
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()
    now[0] = 500.0  # reached long ago (the station never saw it go), but the camera itself booted 10 s ago
    agent.report_for = lambda camera: {"uptimeS": 10} if camera == "cam" else {}
    agent.missing = True
    pip.refresh()
    now[0] = 504.0
    agent.missing = False
    pip.refresh()
    assert pip.available


def test_the_camera_back_event_asks_for_camera_two_again_at_once():
    now = [0.0]
    agent = Agent()
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()
    now[0] = 100.0
    agent.missing = True
    pip.refresh()  # 404 from a camera reached long ago: asked again in 1 s
    agent.missing = False
    now[0] = 100.5
    pip.cameraEvent("lost", {"host": "10.0.0.2"})
    pip.refresh()
    assert not pip.available
    pip.cameraEvent("back", {"host": "10.0.0.2", "restarted": True})
    pip.refresh()
    assert pip.available


def test_a_camera_reached_again_after_it_was_gone_is_new_for_the_404_rule():
    now = [0.0]
    agent = Agent()
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()
    now[0] = 200.0
    agent.ours = False  # rebooting: its agent does not answer
    pip.refresh()
    now[0] = 230.0
    agent.ours, agent.missing = True, True
    pip.refresh()
    now[0] = 234.0
    agent.missing = False
    pip.refresh()
    assert pip.available


def test_encoder_json_reads_the_answer_body():
    agent = camera_agent.CameraAgent.__new__(camera_agent.CameraAgent)
    sent = []

    class Out:
        def emit(self, path, wait):
            sent.append(path)
            wait["status"] = 200
            wait["body"] = '{"ok":true,"hold":false}'
            wait["event"].set()

    agent._encoder_out = Out()
    agent.runs_ours_at = lambda host: True
    result = {}
    t = threading.Thread(target=lambda: result.update(agent.encoder_json("10.0.0.2", "/api/v1/pip")))
    t.start()
    t.join(5)
    assert sent == ["/api/v1/pip"] and result == {"ok": True, "hold": False, "httpStatus": 200}
    Out.emit = lambda self, path, wait: (wait.update(status=404, body="Not Found"), wait["event"].set())
    t = threading.Thread(target=lambda: result.update(answer=agent.encoder_json("10.0.0.2", "/api/v1/pip")))
    t.start()
    t.join(5)
    assert result["answer"] == {"httpStatus": 404}
    assert agent.encoder_json("10.0.0.2", "/api/v1/pip") is None


def test_camera_two_ladder_steps_go_as_they_are_or_as_the_nearest_on_an_older_firmware():
    """Owner 2026-12-16: camera 2's ladder (second_presets) as «k<kbit/s>» to a firmware that says "ladder" (fw#65); an
    older one gets the nearest of its own four, the pilot's step kept here."""
    pip, agent = make()
    agent.st = state(preset="auto", ladder=True, anyKbps=True, amin=0, amax=0)
    pip.refresh()
    pip.setPreset("k1024")
    assert agent.calls[-1] == "/api/v1/pip?preset=k1024" and pip.wantedPreset == "k1024" and pip.ladder
    pip.setPreset("k2560")
    assert agent.calls[-1] == "/api/v1/pip?preset=k2560", "a step edited at the station: its bitrate as it is"
    pip.auto_limits = lambda mode: {"minKbps": 100, "maxKbps": 1229 if mode == 2 else 6144}
    pip.setPreset("auto2")
    assert agent.calls[-1] == "/api/v1/pip?preset=auto&amin=100&amax=1229" and pip.wantedPreset == "auto2"
    assert pip.autoLimits, "this firmware takes «Авто»'s limits for camera 2"
    fw65, agent = make()
    agent.st = state(preset="auto", ladder=True)
    fw65.refresh()
    fw65.auto_limits = pip.auto_limits
    fw65.setPreset("k1024")
    assert agent.calls[-1] == "/api/v1/pip?preset=k1200" and not fw65.ladder, "fw#65's seven: the nearest"
    fw65.setPreset("auto2")
    assert agent.calls[-1] == "/api/v1/pip?preset=auto", "no limits to a firmware that does not take them"
    old, agent = make()
    agent.st = state(preset="auto")
    old.refresh()
    old.setPreset("k300")
    assert agent.calls[-1] == "/api/v1/pip?preset=min" and not old.ladder
    assert old.wantedPreset == "k300", "the pilot's step stays chosen"
    old.setPreset("bogus")
    assert agent.calls[-1] == "/api/v1/pip?preset=min"


def test_camera_two_heard_again_gets_the_stations_set_as_it_is_now(tmp_path):
    """Owner 2026-12-17: the station is the one source. A step edited while camera 2 was away goes when it is heard
    again; what the camera already has is not sent."""
    store = tmp_path / "camera-thermal.json"
    pip, agent = make(store=store)
    agent.st = state(preset="auto", ladder=True, anyKbps=True, amin=0, amax=0)
    pip.refresh()
    steps = {"8": "k1946"}
    pip.station_preset = lambda key, preset: steps.get(key, preset)
    pip.keep_key("8")
    pip.setPreset("k1946")
    assert pip.stationKey == "8" and json.loads(store.read_text())["cam"]["key"] == "8"
    steps["8"] = "k2560"  # «Відеопотоки»: step 8 edited while the camera was away
    agent2 = Agent()
    agent2.st = state(preset="k1946", ladder=True, anyKbps=True, amin=0, amax=0)
    pip2, _ = make(agent=agent2, store=store)
    pip2.station_preset = pip.station_preset
    pip2.refresh()
    assert any("preset=k2560" in c for c in agent2.calls) and pip2.wantedPreset == "k2560"
    agent3 = Agent()
    agent3.st = state(preset="k2560", ladder=True, anyKbps=True, amin=0, amax=0)
    pip3, _ = make(agent=agent3, store=store)
    pip3.station_preset = pip.station_preset
    pip3.refresh()
    assert not any("preset=" in c for c in agent3.calls), "the camera has it: nothing sent"


# --- the device swapped (owner 2026-12-22: «і з uvc і з картою захоплення, оприділяти автоматично») -------------------
CARD = {
    "id": "534d:0021",
    "name": "USB Video",
    "kind": "grabber",
    "format": "YUYV",
    "width": 720,
    "height": 576,
    "fps": 25,
}
CORE = {
    "id": "32c9:2004",
    "name": "ircam-composite",
    "kind": "thermal",
    "format": "MJPG",
    "width": 640,
    "height": 512,
    "fps": 50,
}


def plugged(agent, usb, **over):
    """The camera with this device (None = nothing plugged in); its own settings (hold, preset, stream) stay."""
    for key in ("offers", "mjpg"):
        agent.st.pop(key, None)
    present = {"present": True, "supported": True, **usb} if usb else {"present": False, "supported": False}
    devices = [{"ok": True, **usb}] if usb else []
    agent.st.update({"usb": present, "devices": devices, "error": "" if usb else "no-usb", **over})


def test_a_swapped_device_brings_its_own_name_kind_and_reason_and_nothing_of_the_old_one_stays():
    now = [0.0]
    pip, agent = make(clock=lambda: now[0])
    # an older firmware: the thermal camera with MJPG only is refused, and why is said
    plugged(agent, {**CORE, "supported": False}, error="format")
    pip.refresh()
    pip.set_shown(True)
    assert pip.label == "Тепловізор · USB" and "лише MJPG" in pip.cannotWhy and "лише MJPG" in pip.summary
    pip.setName("Нічна")
    plugged(agent, None)
    now[0] += 3
    pip.refresh()
    assert not pip.available and pip.cannotWhy == pip.label == pip.deviceName == pip.deviceId == pip.message == ""
    plugged(agent, CARD)
    now[0] += 3  # a camera that had a USB device is asked as often as with it: the next one shows at once
    pip.refresh()
    assert pip.available and pip.deviceId == "534d:0021" and pip.label == "Камера 2 · USB"
    assert pip.usbInfo == "720×576 · 25 к/с · YUYV" and pip.cannotWhy == "" and pip.sending
    assert "MJPG" not in pip.summary + pip.notSendingWhy + pip.message + pip.deviceName
    plugged(agent, CORE, offers={"32c9:2004": "MJPG 640x512@50"}, mjpg={"fps": 25, "ms": 9.0, "bad": 0, "why": ""})
    now[0] += 3  # so fast that the station never saw it out
    pip.refresh()
    assert pip.label == "Нічна · USB" and pip.sending, "its own name back with it"


def test_no_usb_device_yet_is_asked_every_few_seconds():
    now = [100.0]
    pip, agent = make(clock=lambda: now[0])
    plugged(agent, None)
    pip.refresh()
    now[0] += 3
    pip.refresh()
    assert len(agent.calls) == 1, "a drone without a camera 2 is not asked at every look"
    plugged(agent, CARD)
    now[0] += 3
    pip.refresh()
    assert pip.available


def test_the_window_that_opens_for_a_device_back_again_does_not_hold_and_release_it():
    """The window closes with the device and opens with it: told before the camera is asked to hold a closed window."""
    pip, agent = make()
    pip.changed.connect(lambda: pip.set_shown(pip.available))
    for usb in (CARD, None, CORE, None, CARD):
        plugged(agent, usb)
        pip.refresh()
        assert pip.sending is bool(usb)
    assert not [c for c in agent.calls if "hold" in c], agent.calls


def test_a_choice_kept_for_a_device_that_is_not_there_leaves_the_one_that_is(tmp_path):
    pip, agent = make(store=tmp_path / "pip.json")
    pip.set_shown(True)
    plugged(agent, CARD, devices=[{**CARD, "ok": True}, {**CORE, "ok": True}])
    pip.refresh()
    pip.setDevice("534d:0021")
    plugged(agent, CORE)
    before = len(agent.calls)
    pip.refresh()
    pip.refresh()
    assert pip.sending and pip.deviceId == "32c9:2004" and agent.calls[before:] == [cp.PATH] * 2, "nothing is asked for"
    assert pip.saved("cam")["dev"] == "534d:0021", "the choice waits for its device"


def test_a_device_that_gives_no_picture_yet_is_not_sent_away():
    pip, agent = make()
    plugged(agent, CORE, error="usb-stream", stream={**agent.st["stream"], "wanted": True, "on": False})
    pip.refresh()
    assert "чекає на неї" in pip.cannotWhy and "не підтримується" not in pip.cannotWhy


def test_a_usb_camera_that_does_not_answer_after_a_restart_is_said():
    """Bench 2.1.48, bug 2: the thermal camera gone after a restart, the top bar said «усе працює»."""
    from camera_pip import USB_STUCK_TEXT, problem_text

    pip, _ = make()
    assert pip.usbTrouble == ""
    pip._state = state(error="no-usb", usb={"present": False})
    assert pip.usbTrouble == "" and problem_text(pip._state) == "", "nothing plugged in is no trouble"
    pip._state = state(error="usb-stuck", usb={"present": False})
    assert pip.usbTrouble == USB_STUCK_TEXT == problem_text(pip._state)
    assert len(pip.usbTrouble) <= 26 and "живлення" in pip.usbTroubleTodo


def test_a_usb_camera_the_drone_camera_gave_up_on_gets_the_true_remedy():
    """Bench 2.1.49 + owner 2026-12-23: the thermal camera is fed by its own BEC, the camera's plug cannot restart it.
    When the camera tried everything and gave up («usb-power») the station says what really helps, not «пробує сама»."""
    from camera_pip import USB_POWER_TEXT, USB_POWER_TODO, USB_STUCK_TEXT, USB_STUCK_TODO, problem_text

    pip, _ = make()
    pip._state = state(error="usb-stuck", usb={"present": True})
    assert pip.usbTroubleTodo == USB_STUCK_TODO and "сама" in USB_STUCK_TODO, "still trying: wait"
    pip._state = state(error="usb-power", usb={"present": True})
    assert pip.usbTrouble == USB_STUCK_TEXT, "the same short top-bar line"
    assert pip.usbTroubleTodo == USB_POWER_TODO and "сама" not in USB_POWER_TODO
    assert problem_text(pip._state) == USB_POWER_TEXT
    assert "вимкніть" not in USB_POWER_TEXT and "пробує" not in USB_POWER_TEXT
    assert "Вимкніть і ввімкніть" in USB_POWER_TODO, "the remedy stays in «Обладнання», for a drone on the ground"


def test_a_usb_camera_deaf_in_flight_is_told_calmly_and_never_as_an_order():
    """Owner 2026-12-23: a USB camera lost in flight is recovered in flight too (its own port's reset). The pilot is
    told what the camera does, then when it will be back; no «вимкніть» in flight."""
    from camera_pip import USB_STUCK_TEXT, problem_text

    pip, _ = make()
    pip._state = state(error="usb-air", usb={"present": True})
    assert pip.usbTrouble == USB_STUCK_TEXT and "пробує повернути" in problem_text(pip._state)
    assert "сама" in pip.usbTroubleTodo
    pip._state = state(error="usb-later", usb={"present": True})
    assert pip.usbTrouble == USB_STUCK_TEXT and "після посадки" in problem_text(pip._state)
    assert "після посадки" in pip.usbTroubleTodo
    for code in ("usb-air", "usb-later"):
        pip._state = state(error=code, usb={"present": True})
        for text in (problem_text(pip._state), pip.usbTroubleTodo):
            assert "вимкніть" not in text.lower() and "!" not in text


# --- a camera 2 the drone had is not there: said in flight, its button stays (bench 2.1.50, fault B) -------------------
DEAF = {"usb": {"present": False, "supported": False, "name": "", "id": ""}, "error": "usb-stuck"}  # as E3822A said it


def flown(remembers=True, uptime=5000):
    now = [0.0]
    agent = Agent()
    agent.report_for = lambda camera: {"uptimeS": uptime + now[0]}
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.remembers = lambda camera: remembers and camera == "cam"

    def look(second):
        now[0] = float(second)
        pip._asked_at = -1e9
        pip.refresh()

    return pip, agent, look


def test_a_deaf_usb_camera_keeps_its_button_and_is_told_at_once():
    pip, agent, look = flown()
    look(0)
    assert pip.available and pip.listed and pip.lostText == ""
    agent.st = state(**DEAF)
    look(3)
    assert not pip.available and pip.listed, "the button and the window stay"
    assert pip.lostText == "Камера 2 не відповідає · камера дрона пробує повернути її"
    assert pip.cannotWhy == pip.notSendingWhy == pip.lostWhy
    assert pip.lostWhy == "не надсилає: USB-камера не відповідає, камера дрона пробує повернути її"
    for code, text in (
        ("usb-air", "Камера 2 не відповідає · камера дрона пробує повернути її"),
        ("usb-later", "Камера 2 не відповідає · повернеться після посадки або перезапуску її живлення"),
        ("usb-power", "Камера 2 не відповідає · повернеться після перезапуску її живлення"),
    ):
        agent.st = state(**dict(DEAF, error=code))
        look(6)
        assert pip.lostText == text and pip.listed, code
    agent.st = state()  # its picture is back: the message goes by itself
    look(9)
    assert pip.available and pip.lostText == "" and pip.lostWhy == ""


def test_a_camera_two_that_left_the_bus_is_told_once_it_is_sure():
    pip, agent, look = flown()
    look(0)
    agent.st = state(usb={"present": False, "supported": False})
    look(3)
    assert pip.listed and pip.lostText == "", "one odd answer is no loss"
    look(9)
    assert pip.lostText == "", "not sure yet"
    look(12)
    assert pip.lostText == "Камеру 2 не видно · дрон не бачить її USB-плату"
    assert pip.lostWhy == "не надсилає: дрон не бачить її USB-плату"


def test_at_the_start_of_a_flight_a_remembered_camera_two_that_is_not_there_is_told():
    pip, agent, look = flown()
    agent.st = state(**DEAF)
    look(0)  # the first answer of this flight: never seen since the station started, remembered from before
    assert pip.listed and pip.lostText.startswith("Камера 2 не відповідає")
    pip, agent, look = flown(uptime=5)
    agent.st = state(usb={"present": False, "supported": False})
    for second in range(0, 30, 3):
        look(second)
    assert pip.lostText == "", "the camera started a moment ago: its USB devices may not be up yet"
    for second in range(30, 60, 3):
        look(second)
    assert pip.lostText == "Камеру 2 не видно · дрон не бачить її USB-плату"


def test_a_drone_that_never_had_a_camera_two_is_told_nothing():
    pip, agent, look = flown(remembers=False)
    agent.st = state(**DEAF)
    for second in range(0, 30, 3):
        look(second)
    assert not pip.listed and pip.lostText == "" and pip.lostWhy == ""
    assert pip.usbTrouble  # «Обладнання» still says a plugged-in device is deaf


def test_a_camera_that_does_not_answer_about_camera_two_keeps_the_button():
    pip, agent, look = flown()
    look(0)
    agent.missing = True  # its video program was started anew
    look(3)
    assert pip.listed and not pip.available and pip.lostText == ""
    agent.missing = False
    look(6)
    assert pip.available and pip.lostText == ""
    agent.answer = False
    for second in range(9, 40, 3):
        look(second)
    assert pip.listed and pip.lostText == "Камера 2: чекаю відповіді камери дрона"
    agent.answer = True
    look(42)
    assert pip.lostText == ""


def test_on_the_home_screen_nothing_is_said_of_a_lost_camera_two():
    now = [0.0]
    agent = Agent()
    agent.st = state(**DEAF)
    agent.watched = lambda: "cam"  # its ⚙ is open on the home screen, nothing flies
    pip, _ = make(agent=agent, active="", clock=lambda: now[0])
    pip.remembers = lambda camera: True
    pip.refresh()
    assert not pip.listed and pip.lostText == ""
