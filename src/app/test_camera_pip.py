import threading

import camera_agent
import json

import camera_pip as cp
from camera_pip import CameraPip, problem_text, usb_text


class Devices:
    activeId = "cam"


class Connections:
    def __init__(self, host="10.0.0.2"):
        self.host = host

    def control_host(self, camera):
        return self.host


def state(**over):
    st = {
        "ok": True,
        "enabled": True,
        "swap": False,
        "size": 30,
        "usb": {
            "present": True,
            "supported": True,
            "name": "USB2.0 PC CAMERA",
            "format": "YUYV",
            "width": 640,
            "height": 480,
            "fps": 30,
        },
        "active": True,
        "fps": 15.0,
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
    """The camera's /api/v1/pip as our Waybeam module answers it, through the agent."""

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
        if "size=99" in path:
            return {"ok": False, "error": "size must be 15..50", "httpStatus": 400}
        query = path.partition("?")[2]
        for item in filter(None, query.split("&")):
            key, _, value = item.partition("=")
            self.st[key] = int(value) if key == "size" else (value if key == "corner" else value == "1")
        return dict(self.st)


def make(agent=None, host="10.0.0.2"):
    agent = agent or Agent()
    return CameraPip(Devices(), Connections(host), agent, run_async=False, poll_ms=0), agent


def test_shown_only_with_a_usb_camera_on_our_firmware():
    pip, agent = make()
    assert not pip.available
    pip.refresh()
    assert agent.calls == ["/api/v1/pip"]
    assert pip.available and pip.supported and pip.enabled and not pip.swapped and pip.size == 30
    assert pip.usbName == "USB2.0 PC CAMERA" and pip.usbInfo == "640×480 · 30 к/с · YUYV"
    agent.st = state(usb={"present": False})
    pip.refresh()
    assert not pip.available

    other, agent = make(Agent(ours=False))
    other.refresh()
    assert agent.calls == [] and not other.available


def test_on_off_swap_size():
    pip, agent = make()
    pip.refresh()
    pip.setEnabled(False)
    assert agent.calls[-1] == "/api/v1/pip?enabled=0" and not pip.enabled
    pip.toggle()
    assert agent.calls[-1] == "/api/v1/pip?enabled=1" and pip.enabled
    pip.swap()
    assert agent.calls[-1] == "/api/v1/pip?swap=1" and pip.swapped
    pip.swap()
    assert agent.calls[-1] == "/api/v1/pip?swap=0" and not pip.swapped
    pip.setSize(45)
    assert agent.calls[-1] == "/api/v1/pip?size=45" and pip.size == 45
    pip.setSize(100)  # clamped to the camera's range
    assert agent.calls[-1] == "/api/v1/pip?size=50" and pip.size == 50
    n = len(agent.calls)
    pip.setSize(50)  # nothing changes: nothing sent
    assert len(agent.calls) == n


def test_no_answer_puts_back_what_the_camera_had():
    pip, agent = make()
    pip.refresh()
    agent.answer = False
    pip.swap()
    assert not pip.swapped and "не відповіла" in pip.message


def test_lost_polls_hide_the_controls_after_three():
    pip, agent = make()
    pip.refresh()
    agent.answer = False
    pip.refresh()
    pip.refresh()
    assert pip.available
    pip.refresh()
    assert not pip.available


def test_unsupported_camera_says_why_and_sends_nothing():
    pip, agent = make()
    agent.st = state(usb={"supported": False, "format": "MJPG"}, active=False, error="format")
    pip.refresh()
    assert pip.available and not pip.supported
    assert "MJPG" in pip.message
    n = len(agent.calls)
    pip.setEnabled(False)
    pip.swap()
    assert len(agent.calls) == n


def test_texts():
    assert problem_text({"error": "no-usb"}) == ""
    assert problem_text({"error": ""}) == ""
    assert "стабілізацією" in problem_text({"error": "port1-busy"})
    assert "xyz" in problem_text({"error": "xyz"})
    assert usb_text({}) == ""


def test_a_firmware_without_it_is_asked_again_only_after_five_minutes():
    # Real camera 2026-12-08: a build without picture-in-picture answered 404 to a request every 3 s.
    now = [0.0]
    agent = Agent()
    agent.missing = True
    pip = CameraPip(Devices(), Connections("10.0.0.2"), agent, run_async=False, poll_ms=0, clock=lambda: now[0])
    pip.refresh()
    pip.refresh()
    now[0] = 299.0
    pip.refresh()
    assert agent.calls == ["/api/v1/pip"] and not pip.available
    now[0] = 301.0
    agent.missing = False
    pip.refresh()
    assert len(agent.calls) == 2 and pip.available


def test_encoder_json_reads_the_answer_body():
    agent = camera_agent.CameraAgent.__new__(camera_agent.CameraAgent)
    sent = []

    class Out:
        def emit(self, path, wait):
            sent.append(path)
            wait["status"] = 200
            wait["body"] = '{"ok":true,"enabled":true}'
            wait["event"].set()

    agent._encoder_out = Out()
    agent.runs_ours_at = lambda host: True
    result = {}
    t = threading.Thread(target=lambda: result.update(agent.encoder_json("10.0.0.2", "/api/v1/pip")))
    t.start()
    t.join(5)
    assert sent == ["/api/v1/pip"] and result == {"ok": True, "enabled": True, "httpStatus": 200}
    # an error page that is not JSON: the status alone («not there», not «no answer»)
    Out.emit = lambda self, path, wait: (wait.update(status=404, body="Not Found"), wait["event"].set())
    t = threading.Thread(target=lambda: result.update(answer=agent.encoder_json("10.0.0.2", "/api/v1/pip")))
    t.start()
    t.join(5)
    assert result["answer"] == {"httpStatus": 404}
    # never from the station's own thread (it would wait there)
    assert agent.encoder_json("10.0.0.2", "/api/v1/pip") is None


# --- «Тепловізор» (owner 2026-12-16, E3822A: a thermal core through a USB grabber) -----------------------------------
def thermal(tmp_path, **over):
    agent = Agent()
    usb = {"name": "USB Video", "width": 720, "height": 576, "fps": 25, **over.pop("usb", {})}
    agent.st = state(corner="tr", usb=usb, **over)
    store = tmp_path / "camera-thermal.json"
    return CameraPip(Devices(), Connections(), agent, store_path=store, run_async=False, poll_ms=0), agent, store


def test_corner_size_full_screen_go_to_the_camera(tmp_path):
    pip, agent, _ = thermal(tmp_path)
    pip.refresh()
    assert pip.hasCorner and pip.corner == "tr" and not pip.large
    pip.setCorner("bl")
    assert agent.calls[-1] == "/api/v1/pip?corner=bl" and pip.corner == "bl"
    pip.setCorner("middle")  # not a corner: nothing sent
    pip.setCorner("bl")  # already there: nothing sent
    assert agent.calls[-1] == "/api/v1/pip?corner=bl" and len(agent.calls) == 2
    pip.setLarge(True)
    assert agent.calls[-1] == "/api/v1/pip?size=40" and pip.large
    pip.setLarge(False)
    assert agent.calls[-1] == "/api/v1/pip?size=25" and not pip.large
    pip.toggleFull()  # Shift+U in flight
    assert agent.calls[-1] == "/api/v1/pip?swap=1" and pip.swapped
    pip.setFull(False)
    assert agent.calls[-1] == "/api/v1/pip?swap=0" and not pip.swapped


def test_a_firmware_without_corners_gets_none(tmp_path):
    pip, agent, _ = thermal(tmp_path)
    del agent.st["corner"]
    pip.refresh()
    assert not pip.hasCorner and pip.corner == "tr"
    pip.setCorner("bl")
    assert agent.calls == ["/api/v1/pip"]


def test_off_lifts_the_30_fps_cap_and_says_so(tmp_path):
    """Off = the camera does not read the grabber (uh_pip: no capture, no composing) and «active» goes false, so its
    agent gives the 30-fps cap back (test_camera_agent: the grabber present, the picture not composed = no cap)."""
    pip, agent, _ = thermal(tmp_path)
    pip.refresh()
    assert pip.fpsNote == cp.ON_TEXT and "30 к/с" in pip.fpsNote
    pip.setEnabled(False)
    assert agent.calls[-1] == "/api/v1/pip?enabled=0"
    assert pip.fpsNote == cp.OFF_TEXT and "обмеження 30 к/с знято" in pip.fpsNote
    pip.toggleFull()  # off: no full screen either
    assert agent.calls[-1] == "/api/v1/pip?enabled=0"


def test_settings_are_kept_per_camera_and_given_back_on_reconnect(tmp_path):
    pip, agent, store = thermal(tmp_path)
    pip.refresh()
    pip.setCorner("br")
    pip.setLarge(True)
    pip.setEnabled(False)
    pip.swap()  # «на весь екран» is not kept by the station (a flight-time switch; the camera keeps its own)
    assert json.loads(store.read_text(encoding="utf-8")) == {"cam": {"corner": "br", "size": 40, "enabled": False}}

    # The camera comes back with its own defaults (another station changed them, or a fresh flash): the station's
    # choice goes back to it once, only what differs.
    again, agent2, _ = thermal(tmp_path)
    again.refresh()
    assert agent2.calls[0] == "/api/v1/pip"
    assert agent2.calls[1:] == ["/api/v1/pip?enabled=0&size=40&corner=br"], agent2.calls
    assert again.corner == "br" and again.large and not again.enabled
    again.refresh()
    assert len(agent2.calls) == 3, "once per reconnect, not at every poll"

    # The agent goes (camera out of reach) and comes back: given back again if the camera lost them.
    agent2.ours = False
    again.refresh()
    agent2.ours = True
    agent2.st.update(corner="tr", size=30)
    again.refresh()
    assert agent2.calls[-1] == "/api/v1/pip?size=40&corner=br", agent2.calls

    # Already as the station wants: nothing sent.
    agent2.ours = False
    again.refresh()
    agent2.ours = True
    n = len(agent2.calls)
    again.refresh()
    assert len(agent2.calls) == n + 1

    # The camera is removed from the station: its settings go.
    again.forget("cam")
    assert json.loads(store.read_text(encoding="utf-8")) == {}


def test_nothing_given_back_without_a_grabber_or_to_old_firmware(tmp_path):
    store = tmp_path / "camera-thermal.json"
    store.write_text(json.dumps({"cam": {"corner": "bl", "size": 40, "enabled": True}, "bad": "x"}), encoding="utf-8")
    pip, agent, _ = thermal(tmp_path, usb={"present": False})
    pip.refresh()
    assert agent.calls == ["/api/v1/pip"], "no grabber: nothing to set"
    agent.st["usb"]["present"] = True
    del agent.st["corner"]
    pip._asked_at = -1e9
    pip.refresh()
    assert agent.calls[-1] == "/api/v1/pip?size=40", "Uhiles 2.1.29 has no corner"


class Thermal:
    def __init__(self, receive=True):
        self.receive = receive
        self.silent = 0.0
        self.step = 1
        self.is_full = False

    def can_receive(self, camera):
        return self.receive

    def silent_for(self):
        return self.silent

    def port_step(self, camera):
        return self.step

    def full(self):
        return self.is_full

    def set_full(self, on):
        self.is_full = on


def stream_pip(receive=True, clock=None):
    agent = Agent()
    agent.st = state(stream={"wanted": False, "on": False, "pt": 99, "kbps": 0, "error": ""})
    pip = CameraPip(Devices(), Connections(), agent, run_async=False, poll_ms=0, clock=clock or (lambda: 0.0))
    pip.thermal = Thermal(receive)
    return pip, agent


def answer_stream(agent):
    """The camera's answer to stream=1/0: its own stream on (as Uhiles with the separate thermal stream)."""
    real = agent.encoder_json

    def call(host, path):
        if "stream=" in path:
            on = "stream=1" in path
            agent.calls.append(path)
            agent.st["stream"] = {**agent.st["stream"], "wanted": on, "on": on}
            agent.st["active"] = not on
            return dict(agent.st)
        return real(host, path)

    agent.encoder_json = call


def test_this_station_asks_for_the_thermal_cameras_own_stream():
    pip, agent = stream_pip()
    answer_stream(agent)
    pip.refresh()
    assert any("stream=1" in c for c in agent.calls)
    assert pip.streamOn and pip.fpsNote == cp.STREAM_TEXT
    # Shift+U (owner 2026-12-16): its own window and the main video change places (Main.qml), the camera swaps nothing.
    asked = []
    pip.swapWindowRequested.connect(lambda: asked.append(1))
    pip.setFull(True)
    assert asked == [1] and not pip.thermal.is_full and not any("swap=" in c for c in agent.calls)
    pip.setThermalShownAsMain(True)  # Main swapped them
    assert pip.swapped
    pip.setFull(True)  # already swapped: nothing more
    assert asked == [1]
    pip.toggleFull()  # Shift+U again: back
    assert asked == [1, 1]
    pip.setThermalShownAsMain(False)
    assert not pip.swapped
    pip.thermal.is_full = True  # a window made full screen by its own ⤢ hid the main video: Shift+U = the swap
    pip.setFull(True)
    assert not pip.thermal.is_full and asked == [1, 1, 1]


def test_the_router_mapped_the_next_port_elsewhere_the_camera_is_told():
    pip, agent = stream_pip()
    pip.thermal.step = 7
    answer_stream(agent)
    pip.refresh()
    assert any("stream=1" in c and "pdelta=7" in c for c in agent.calls)


def test_no_way_to_show_it_no_own_stream():
    pip, agent = stream_pip(receive=False)
    pip.refresh()
    assert not any("stream=" in c for c in agent.calls) and not pip.streamOn


def test_an_older_firmware_is_never_asked_for_it():
    pip, agent = stream_pip()
    del agent.st["stream"]
    pip.refresh()
    assert not any("stream=" in c for c in agent.calls)


def test_no_thermal_packets_back_to_the_composed_picture():
    now = [0.0]
    pip, agent = stream_pip(clock=lambda: now[0])
    answer_stream(agent)
    pip.refresh()
    assert pip.streamOn
    now[0] = cp.STREAM_SILENT_S + 1
    pip.thermal.silent = cp.STREAM_SILENT_S + 1
    pip.refresh()  # the camera says it sends, nothing came: composed again for this run
    assert "stream=0" in agent.calls[-1] and not pip.streamOn
    pip.refresh()
    assert "stream=1" not in agent.calls[-1]


def test_hardware_line_says_how_it_is_shown_and_what_arrives():
    pip, agent = stream_pip()
    answer_stream(agent)
    pip.refresh()
    assert pip.summary.startswith("окремим вікном · не доходить") and pip.lagging
    pip.thermal.live, pip.thermal.fps, pip.thermal.kbps, pip.thermal.breaks = True, 24.8, 402, 2
    assert pip.summary == "окремим вікном · 25 к/с · 402 кбіт/с · обривів: 2" and not pip.lagging
    assert pip.receivedKbps == 402
    agent.st["stream"] = {**agent.st["stream"], "paused": True}
    pip.refresh()
    assert "пауза" in pip.summary and pip.lagging
    pip.setDisplay("corner")
    assert pip.summary.startswith("у кутку основного відео")


def test_home_screen_camera_settings_ask_the_watched_camera():
    """Bench 2.1.31: no camera flown (activeId ""), the ⚙ open on the home screen → «USB-пристрої» of that camera."""

    class NoneFlown:
        activeId = ""

    agent = Agent()
    agent.watched = lambda: "cam"
    pip = CameraPip(NoneFlown(), Connections(), agent, run_async=False, poll_ms=0)
    pip.refresh()
    assert agent.calls == ["/api/v1/pip"] and pip.available and pip.cameraId == "cam"
    agent.watched = lambda: ""  # the ⚙ closed
    pip.refresh()
    assert not pip.available and pip.cameraId == ""


# --- held off-flight (owner 2026-12-16, «Автоперевірка 2.1.31» proposal 3) -------------------------------------------
def test_the_usb_picture_is_held_after_the_flight_and_back_at_the_next():
    """«Вийти»: the flown camera stops its USB picture (hold=1) even with nothing looked at; the next flight: hold=0."""
    pip, agent = make()
    agent.st = state(hold=False)
    pip.refresh()
    assert not any("hold=" in c for c in agent.calls), "flying: nothing to change"
    pip._devices.activeId = ""  # «Вийти»: the home screen, no ⚙ open
    pip.refresh()
    assert agent.calls[-1] == "/api/v1/pip?hold=1" and agent.st["hold"] is True
    assert agent.st["enabled"] is True and agent.st["usb"]["present"], "the device and its settings stay"
    calls = len(agent.calls)
    pip.refresh()
    assert len(agent.calls) == calls, "held once, not every poll"
    pip._devices.activeId = "cam"  # the next flight
    pip.refresh()
    assert "/api/v1/pip?hold=0" in agent.calls[calls:] and agent.st["hold"] is False


def test_the_home_gear_of_a_held_camera_keeps_it_held():
    """The camera's ⚙ on the home screen (watched): looked at, still held — it is not flying."""
    pip, agent = make()
    agent.watched = lambda: "cam"
    agent.st = state(hold=False)
    pip._devices.activeId = ""
    pip.refresh()
    assert "/api/v1/pip?hold=1" in agent.calls and agent.st["hold"] is True


def test_a_firmware_without_hold_is_not_asked():
    pip, agent = make()
    pip.refresh()
    pip._devices.activeId = ""
    pip.refresh()
    assert not any("hold=" in c for c in agent.calls)


def test_camera_two_ladder_steps_go_as_they_are_or_as_the_nearest_on_an_older_firmware():
    """Owner 2026-12-16: camera 2's ladder (second_presets) as «k<kbit/s>» to a firmware that says "ladder" (fw#65); an
    older one gets the nearest of its own four, the pilot's step kept here."""
    pip, agent = make()
    agent.st = state(preset="auto", ladder=True)
    pip.refresh()
    pip.setPreset("k1200")
    assert agent.calls[-1] == "/api/v1/pip?preset=k1200" and pip.wantedPreset == "k1200" and pip.ladder
    old, agent = make()
    agent.st = state(preset="auto")
    old.refresh()
    old.setPreset("k300")
    assert agent.calls[-1] == "/api/v1/pip?preset=min" and not old.ladder
    assert old.wantedPreset == "k300", "the pilot's step stays chosen"
    old.setPreset("bogus")
    assert agent.calls[-1] == "/api/v1/pip?preset=min"
