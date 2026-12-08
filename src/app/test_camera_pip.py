import threading

import camera_agent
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
            self.st[key] = int(value) if key == "size" else value == "1"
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
