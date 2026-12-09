"""A camera that has just booted gets the station's SSH work one at a time, spaced (camera_pace)."""

import threading

import camera_pace as cp
import camera_setup


def setup_function(_f):
    cp.reset()


def teardown_function(_f):
    cp.reset()
    cp.clock = __import__("time").monotonic
    cp.sleep = __import__("time").sleep


def in_thread(fn):
    out = []
    t = threading.Thread(target=lambda: out.append(fn()))
    t.start()
    t.join(5)
    return out[0] if out else None


def test_young_only_while_up_less_than_two_minutes():
    now = [1000.0]
    cp.clock = lambda: now[0]
    assert not cp.young("cam") and cp.needs_look("cam"), "unknown: no wait, but a look at the next login"
    cp.note_uptime("cam", 46)
    assert cp.young("cam") and not cp.needs_look("cam")
    now[0] += cp.YOUNG_S - 46 + 1
    assert not cp.young("cam")
    assert cp.needs_look("cam"), "heard long ago: looked at again"
    cp.note_uptime("cam", "garbage")
    cp.note_uptime("", 5)
    assert not cp.young("")


def test_commands_on_a_young_camera_are_spaced_and_one_at_a_time():
    """2026-12-09 17:17:54–58: some 20 commands and 16 logins in 4 s on a camera 46 s after power-on."""
    now = [0.0]
    slept = []
    cp.clock = lambda: now[0]

    def sleep(s):
        slept.append(round(s, 3))
        now[0] += s

    cp.sleep = sleep
    cp.note_uptime("cam", 46)

    def burst():
        for _ in range(3):
            with cp.turn("cam"):
                now[0] += 0.1  # the command takes 100 ms
        return True

    assert in_thread(burst)
    assert slept == [0.4, 0.4], "each start at least GAP_S after the one before"
    slept.clear()
    cp.note_uptime("old", 600)
    assert (
        in_thread(lambda: [cp.turn("old").__enter__() for _ in range(3)]) and slept == []
    ), "a settled camera: no wait"
    cp.note_uptime("cam", 46)
    with cp.turn("cam"):
        pass
    assert slept == [], "the GUI thread is never held up"


def test_two_threads_never_run_on_a_young_camera_at_once():
    cp.note_uptime("cam", 10)
    cp.sleep = lambda s: None
    inside, most = [0], [0]
    lock = threading.Lock()

    def work():
        for _ in range(5):
            with cp.turn("cam"):
                with lock:
                    inside[0] += 1
                    most[0] = max(most[0], inside[0])
                __import__("time").sleep(0.002)
                with lock:
                    inside[0] -= 1

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert most[0] == 1


class _Out:
    def __init__(self, text):
        self.text = text
        self.channel = type("C", (), {"recv_exit_status": lambda s: 0, "exit_status_ready": lambda s: True})()

    def read(self):
        return self.text.encode()


def test_a_login_reads_the_uptime_when_nothing_told_it(tmp_path):
    ran = []

    class Client:
        def load_host_keys(self, *_a):
            pass

        def set_missing_host_key_policy(self, *_a):
            pass

        def connect(self, *_a, **_k):
            pass

        def save_host_keys(self, *_a):
            pass

        def exec_command(self, command, timeout=None):
            ran.append(command)
            return None, _Out("46\n"), None

        def close(self):
            pass

    shell = camera_setup.CameraShell("192.168.0.11", "root", "x", tmp_path / "kh")
    import paramiko

    real = paramiko.SSHClient
    paramiko.SSHClient = Client
    try:
        with shell:
            pass
        assert ran == [cp.UPTIME_COMMAND] and cp.young("192.168.0.11")
        with shell:
            pass
        assert ran == [cp.UPTIME_COMMAND], "heard lately: not read again"
    finally:
        paramiko.SSHClient = real
