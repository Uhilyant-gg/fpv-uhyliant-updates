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
    """Owner 2026-12-22: decoded on the camera's processor, the main video first: fewer frames, then a pause."""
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


def test_lost_polls_hide_it_after_three():
    pip, agent = make()
    pip.refresh()
    agent.answer = False
    for _ in range(2):
        pip.refresh()
    assert pip.available
    pip.refresh()
    assert not pip.available


def test_a_firmware_without_it_is_asked_again_only_after_five_minutes():
    now = [0.0]
    agent = Agent()
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()  # the camera is reached: it has run long enough by the time camera 2 is missing
    now[0] = 100.0
    agent.missing = True
    asked = len(agent.calls)
    pip.refresh()
    pip.refresh()
    now[0] = 399.0
    pip.refresh()
    assert agent.calls[asked:] == ["/api/v1/pip"] and not pip.available
    now[0] = 401.0
    agent.missing = False
    pip.refresh()
    assert pip.available


def test_a_404_right_after_the_camera_is_reached_is_asked_again_in_three_seconds():
    # Bench 2.1.36 row 16: the pip answered 404 right after an in-flight reboot and camera 2 came back after 5 min.
    now = [0.0]
    agent = Agent()
    agent.missing = True
    pip, _ = make(agent=agent, clock=lambda: now[0])
    pip.refresh()
    now[0] = 2.0
    pip.refresh()
    assert agent.calls == ["/api/v1/pip"]
    now[0] = 3.5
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
    pip.refresh()  # 404 from a camera reached long ago: five minutes
    agent.missing = False
    now[0] = 110.0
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
