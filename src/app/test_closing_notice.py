"""The station's closing (audit 2.1.48, L17): the waits run beside each other and a small window says so when they last."""

import sys
import threading
import time

import pytest

import closing_notice


class Window:
    def __init__(self):
        self.log = []

    def show(self, text):
        self.log.append(("show", text, threading.current_thread().name))

    def text(self, text):
        self.log.append(("text", text))

    def pump(self):
        pass

    def close(self):
        self.log.append(("close",))


def test_a_quick_closing_shows_nothing():
    made = []
    notice = closing_notice.ClosingNotice(after_s=5, window=lambda: made.append(1) or Window())
    notice.start()
    notice.say("recording")
    notice.stop()
    assert made == []


def test_a_slow_closing_says_what_it_waits_for_from_its_own_thread():
    window = Window()
    notice = closing_notice.ClosingNotice(after_s=0.05, window=lambda: window)
    notice.say("recording")
    notice.start()
    deadline = time.monotonic() + 5
    while not window.log and time.monotonic() < deadline:
        time.sleep(0.01)  # the screen's thread stands here as it does in the real closing
    notice.say("camera agent")
    while ("text", closing_notice.line("camera agent")) not in window.log and time.monotonic() < deadline:
        time.sleep(0.01)
    notice.stop()
    assert window.log[0][:2] == ("show", closing_notice.line("recording")) and window.log[0][2] != "MainThread"
    assert ("text", closing_notice.line("camera agent")) in window.log and window.log[-1] == ("close",)
    assert "запис" in closing_notice.line("recording") and closing_notice.line("пошук чогось") == closing_notice.line(
        ""
    )


def test_a_window_that_cannot_be_made_never_stops_the_closing():
    def broken():
        raise OSError("no desktop")

    notice = closing_notice.ClosingNotice(after_s=0, window=broken)
    notice.start()
    time.sleep(0.1)
    notice.say("recording")
    notice.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="the window is Windows' own")
def test_the_real_window_opens_and_closes():
    import ctypes

    notice = closing_notice.ClosingNotice(after_s=0)
    notice.say("recording")
    notice.start()
    find = ctypes.WinDLL("user32", use_last_error=True).FindWindowW
    find.argtypes, find.restype = [ctypes.c_wchar_p, ctypes.c_wchar_p], ctypes.c_void_p
    deadline = time.monotonic() + 5
    while not find("Static", "\n" + closing_notice.line("recording")) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert find("Static", "\n" + closing_notice.line("recording"))
    notice.stop()
    assert not find("Static", "\n" + closing_notice.line("recording"))


def test_the_ports_and_the_update_check_are_waited_for_together(monkeypatch):
    """Router ports 4 s, the hub's port 4 s, the update check 3 s stood one after another."""
    import types

    import main

    class Anything:
        def __getattr__(self, name):
            return Anything()

        def __call__(self, *a, **k):
            return None

    ended = []

    def slow(name):
        def shutdown(wait_s=4.0):
            worker = threading.Thread(target=lambda: (time.sleep(0.5), ended.append(name)), daemon=True)
            worker.start()
            return worker

        return shutdown

    rt = types.SimpleNamespace(
        **{
            n: Anything()
            for n in (
                "pc_power dvr_runtime camera_thermal timeline zone_runtime camera_agent group credentials camera_audio "
                "link_panel broadcast connections camera_features black_box map_tiles fc_link inspector video links "
                "pairing m msp_serial crsf_serial controller controller_actions radio_setup u"
            ).split()
        }
    )
    rt.station_reach = types.SimpleNamespace(shutdown=slow("router"))
    rt.wireguard_hub = types.SimpleNamespace(shutdown=slow("hub"))
    asked = []
    rt.u = types.SimpleNamespace(shutdown=lambda timeout_ms=3000: asked.append(timeout_ms))
    rt.d = types.SimpleNamespace(stopSearches=lambda: None)
    rt.camera_agent = types.SimpleNamespace(close=lambda wait_s: None, closing_over=lambda: None)
    failed = []
    started = time.monotonic()
    main.make_shutdown(rt, log=lambda name, error: failed.append((name, error)))()
    assert failed == [] and sorted(ended) == ["hub", "router"], "both are waited for before the program ends"
    assert time.monotonic() - started < 0.95, "beside each other, not one after another"
    assert asked == [0, 3000], "the update check is asked to stop first, waited for last"
