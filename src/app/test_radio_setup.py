import _thread
import threading
import time

import pytest

import radio_setup
from radio_setup import TARGET, TRIES, RadioSetup, install, is_radio_card


@pytest.fixture(scope="module")
def app():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def script(tmp_path):
    path = tmp_path / "uhpult.lua"
    path.write_text("return {}", encoding="utf-8")
    return path


def make_card(root, version_file=False):
    if version_file:
        root.mkdir(parents=True)
        (root / "edgetx.sdcard.version").write_text("v2.12", encoding="utf-8")
    else:
        (root / "RADIO").mkdir(parents=True)
        (root / "MODELS").mkdir()
    return root


def test_the_script_goes_onto_the_radio_by_itself(tmp_path, script):
    card = make_card(tmp_path / "card")
    other = tmp_path / "usb"
    other.mkdir()
    assert is_radio_card(card) and not is_radio_card(other)
    found = [other]
    setup = RadioSetup(find=lambda: found, script=script, run_async=False)
    setup.scan()
    assert setup.card == "" and not setup.installed
    found.append(card)
    setup.scan()
    assert (card / "SCRIPTS" / "FUNCTIONS" / "uhpult.lua").read_text(encoding="utf-8") == "return {}"
    assert setup.installed and "Скрипт записано" in setup.message
    assert [p.name for p in (card / TARGET).parent.iterdir()] == ["uhpult.lua"], "nothing else is left there"


def test_no_radio_no_script(script):
    """No «Записати скрипт» / «Зберегти скрипт…» (owner 2026-12-10): written by itself when the radio shows up."""
    setup = RadioSetup(find=lambda: [], script=script, run_async=False)
    assert not hasattr(setup, "saveScript")
    setup.scan()
    assert not setup.installed and setup.message == "" and setup.card == ""


def test_the_lua_script_is_in_the_app():
    from radio_setup import SCRIPT

    text = SCRIPT.read_text(encoding="utf-8")
    assert "getOutputValue" in text and "serialWrite" in text and '"UP"' in text


def test_the_tick_stays_when_the_radio_leaves_the_drive_mode(tmp_path, script):
    """Bench 2026-12-28, G: step 1 lost its tick the moment the pilot went on to step 2."""
    card, found = make_card(tmp_path / "card"), []
    setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
    found.append(card)
    setup.scan()
    found.clear()
    setup.scan()
    assert setup.installed and setup.card == "", "remembered, and it is known that no drive is there"


def test_another_radio_that_refuses_the_script_takes_the_tick_away(tmp_path, script, monkeypatch):
    first, second = make_card(tmp_path / "first"), make_card(tmp_path / "second", version_file=True)
    found = [first]
    setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
    setup.scan()
    assert setup.installed
    monkeypatch.setattr(radio_setup, "install", lambda *_a: (_ for _ in ()).throw(OSError("read only")))
    found[:] = [second]
    setup.scan()
    assert setup.card == str(second) and not setup.installed


def test_a_failed_write_is_tried_again_and_success_is_said_only_then(tmp_path, script, monkeypatch):
    card, tries = make_card(tmp_path / "card"), []
    real = install

    def once_bad(root, path):
        tries.append(1)
        if len(tries) == 1:
            raise OSError("busy")
        return real(root, path)

    monkeypatch.setattr(radio_setup, "install", once_bad)
    setup = RadioSetup(find=lambda: [card], script=script, run_async=False)
    setup.scan()
    assert not setup.installed and "пробую ще раз" in setup.message
    setup.scan()
    assert setup.installed and "Скрипт записано" in setup.message and len(tries) == 2


def test_a_card_that_always_refuses_is_left_alone_until_it_comes_again(tmp_path, script, monkeypatch):
    card, tries = make_card(tmp_path / "card"), []

    def bad(*_a):
        tries.append(1)
        raise OSError("write protected")

    monkeypatch.setattr(radio_setup, "install", bad)
    found = [card]
    setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
    for _ in range(TRIES + 4):
        setup.scan()
    assert len(tries) == TRIES and "захищена від запису" in setup.message
    found.clear()
    setup.scan()
    assert "захищена від запису" in setup.message, "still the thing to repair"
    found.append(card)
    setup.scan()
    assert len(tries) == TRIES + 1, "plugged in again: tried again"
    found.clear()
    setup.scan()
    assert "Скрипт не записано" in setup.message and not setup.installed, "no «пробую ще раз» without a radio"


def test_try_again_is_never_said_without_a_radio(app, tmp_path, script, monkeypatch):
    """Review of #1008: the write fails, the window is closed, the radio unplugged, the window opened again."""
    card = make_card(tmp_path / "card")
    monkeypatch.setattr(radio_setup, "install", lambda *_a: (_ for _ in ()).throw(OSError("busy")))
    found = [card]
    setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
    setup.setWatching(True)
    assert "пробую ще раз" in setup.message
    setup.setWatching(False)
    found.clear()
    setup.setWatching(True)
    assert setup.card == "" and "Не відключайте" not in setup.message and "Скрипт не записано" in setup.message
    setup.setWatching(False)


def test_a_failure_never_stands_beside_the_tick(tmp_path, script, monkeypatch):
    """Review of #1008: one card refuses five times, the next one has the script already."""
    bad, good = make_card(tmp_path / "bad"), make_card(tmp_path / "good")
    install(good, script)
    monkeypatch.setattr(radio_setup, "install", lambda *_a: (_ for _ in ()).throw(OSError("write protected")))
    for tries in range(1, TRIES + 2):
        for between in ([], [[]]):  # straight from card to card, or none for a while
            found = [bad]
            setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
            for _ in range(tries):
                setup.scan()
            assert not setup.installed and "Не вдалося" in setup.message
            for drives in [*between, [good]]:
                found[:] = drives
                setup.scan()
            assert setup.installed and setup.message == "", (tries, between)


@pytest.mark.parametrize("broken", ["short", "gone"])
def test_a_card_that_lies_about_the_write_is_not_believed(tmp_path, script, monkeypatch, broken):
    """The copy returns without an error, the bytes are not on the card."""
    card = make_card(tmp_path / "card")
    old = card / TARGET
    old.parent.mkdir(parents=True)
    old.write_text("the old script", encoding="utf-8")
    if broken == "short":
        monkeypatch.setattr(radio_setup, "_write_through", lambda path, data: path.write_bytes(data[:3]))
    else:
        monkeypatch.setattr(radio_setup.os, "replace", lambda a, b: None)
    setup = RadioSetup(find=lambda: [card], script=script, run_async=False)
    setup.scan()
    assert not setup.installed and "Не вдалося" in setup.message
    assert old.read_text(encoding="utf-8") == "the old script", "the radio keeps its whole old script"


def test_the_bytes_are_flushed_to_the_card_before_success(tmp_path, script, monkeypatch):
    card, order = make_card(tmp_path / "card"), []
    real_sync, real_replace = radio_setup.os.fsync, radio_setup.os.replace
    monkeypatch.setattr(radio_setup.os, "fsync", lambda fd: (order.append("flush"), real_sync(fd)))
    monkeypatch.setattr(radio_setup.os, "replace", lambda a, b: (order.append("name"), real_replace(a, b)))
    install(card, script)
    assert order[:2] == ["flush", "name"]


def test_drives_that_cannot_be_listed_change_nothing(tmp_path, script):
    card, bad = make_card(tmp_path / "card"), []

    def find():
        if bad:
            raise OSError("not now")
        return [card]

    setup = RadioSetup(find=find, script=script, run_async=False)
    setup.scan()
    bad.append(1)
    setup.scan()
    assert setup.installed and setup.card == str(card)


def wait_for(app, what, seconds=10):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    assert what()


def test_slow_drives_never_hold_the_screen(app, tmp_path, script):
    """Trial 2.1.54-rc3: «Інструкції» stopped the screen for 1.2 s in ``scan()``."""
    card, go, seen = make_card(tmp_path / "card"), threading.Event(), []

    def find():
        seen.append(threading.current_thread())
        go.wait(10)
        return [card]

    setup = RadioSetup(find=find, script=script)
    told = []
    setup.changed.connect(lambda: told.append(threading.current_thread()))
    began = time.monotonic()
    setup.setWatching(True)
    setup.scan()
    setup.scan()
    assert time.monotonic() - began < 2, "the drives answer only when told to"
    wait_for(app, lambda: seen)
    assert len(seen) == 1 and seen[0] is not threading.main_thread(), "one look at a time, not on the screen's thread"
    setup.setWatching(False)  # closed meanwhile: what the look finds is still taken
    go.set()
    wait_for(app, lambda: setup.installed)
    assert told and set(told) == {threading.main_thread()}, "Qt is told by the screen's thread only"
    wait_for(app, lambda: not setup._timer.isActive())
    assert len(seen) == 1, "nobody looks: no more looks"


def test_the_radio_plugged_in_while_the_instructions_are_open_is_found(app, tmp_path, script, monkeypatch):
    monkeypatch.setattr(radio_setup, "LOOK_S", 0.05)
    card, found, looks = make_card(tmp_path / "card"), [], []
    setup = RadioSetup(find=lambda: looks.append(1) or list(found), script=script)
    setup.setWatching(True)
    wait_for(app, lambda: len(looks) > 2)
    assert not setup.installed
    found.append(card)
    wait_for(app, lambda: setup.installed)
    setup.setWatching(False)


def test_the_station_quits_while_a_drive_hangs(app, tmp_path, script, monkeypatch):
    monkeypatch.setattr(radio_setup, "CLOSE_S", 0.1)
    card, go = make_card(tmp_path / "card"), threading.Event()
    setup = RadioSetup(find=lambda: (go.wait(10), [card])[1], script=script)
    setup.setWatching(True)
    began = time.monotonic()
    setup.shutdown()
    assert time.monotonic() - began < 2
    go.set()
    assert setup._ended.wait(5), "the worker ends by itself"
    assert not (card / TARGET).exists(), "nothing new is written after the quit"
    setup.scan()
    assert not setup._timer.isActive() and setup._jobs.empty(), "no new look"


def test_a_write_that_has_begun_finishes_before_the_station_ends(app, tmp_path, script, monkeypatch):
    card, begun, real = make_card(tmp_path / "card"), threading.Event(), install

    def slow(root, path):
        begun.set()
        time.sleep(0.1)
        return real(root, path)

    monkeypatch.setattr(radio_setup, "install", slow)
    monkeypatch.setattr(radio_setup, "CLOSE_S", 10)
    setup = RadioSetup(find=lambda: [card], script=script)
    setup.setWatching(True)
    assert begun.wait(5)
    setup.shutdown()
    assert (card / TARGET).read_bytes() == script.read_bytes()


def test_no_memory_for_a_thread_is_tried_again(app, tmp_path, script, monkeypatch):
    monkeypatch.setattr(radio_setup, "LOOK_S", 0.05)
    card, refused, real = make_card(tmp_path / "card"), [], _thread.start_new_thread

    def start(*work):
        if not refused:
            refused.append(1)
            raise RuntimeError("can't start new thread")
        return real(*work)

    monkeypatch.setattr(_thread, "start_new_thread", start)
    setup = RadioSetup(find=lambda: [card], script=script)
    setup.setWatching(True)
    wait_for(app, lambda: setup.installed)
    assert refused
    setup.setWatching(False)
    setup.shutdown()


def test_a_slow_start_of_a_thread_never_holds_the_screen(app, tmp_path, script, monkeypatch):
    """Second review of #1008: every look started a thread of its own, and ``Thread.start()`` waits until it runs."""
    monkeypatch.setattr(radio_setup, "LOOK_S", 0.05)
    start, raw, by, asked = threading.Thread.start, _thread.start_new_thread, set(), []

    def thread_start(thread):
        asked.append(1)
        time.sleep(1.5)
        start(thread)

    def late(work, args, *more):
        asked.append(1)
        return raw(lambda: (time.sleep(1.5), work(*args, *more)), ())

    looks = []
    setup = RadioSetup(find=lambda: (by.add(threading.get_ident()), looks.append(1), [])[2], script=script)
    monkeypatch.setattr(threading.Thread, "start", thread_start)
    monkeypatch.setattr(_thread, "start_new_thread", late)
    held, last = 0, time.monotonic()
    setup.setWatching(True)
    while len(looks) < 4 and held < 1:
        app.processEvents()
        time.sleep(0.005)
        held, last = max(held, time.monotonic() - last), time.monotonic()
    assert held < 0.5, held
    setup.setWatching(False)
    setup.setWatching(True)
    assert len(asked) == 1 and len(by) == 1, "one thread for all the looks and all the windows"
    setup.setWatching(False)
    setup.shutdown()
    assert setup._ended.wait(5), "it ends with the station"


def test_a_look_that_breaks_does_not_end_the_looks(app, tmp_path, monkeypatch):
    monkeypatch.setattr(radio_setup, "LOOK_S", 0.05)
    monkeypatch.setattr(radio_setup.job_faults, "note", lambda *_a: True)
    card, real, broken = make_card(tmp_path / "card"), radio_setup.look, []

    def once(*args):
        if not broken:
            broken.append(1)
            raise ValueError("nobody expected this")
        return real(*args)

    monkeypatch.setattr(radio_setup, "look", once)
    setup = RadioSetup(find=lambda: [card])
    setup.setWatching(True)
    wait_for(app, lambda: setup.installed)
    setup.setWatching(False)
    setup.shutdown()


@pytest.mark.parametrize("seen_gone", [True, False])  # False: the drive still answered right after the failure
def test_a_cable_pulled_after_the_renaming_is_not_called_a_failed_write(tmp_path, script, monkeypatch, seen_gone):
    """Second review of #1008: «Скрипт не записано» although the script was there."""
    ticked, card, gone = make_card(tmp_path / "ticked"), make_card(tmp_path / "card"), []
    found, real, real_card = [ticked], radio_setup.installed, radio_setup.is_radio_card
    setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
    setup.scan()
    assert setup.installed
    asked = []

    def read_back(root, path=script):
        asked.append(1)
        if len(asked) == 2:  # the first is the look before the write
            gone.append(1)
            found.clear()
            return False
        return real(root, path)

    monkeypatch.setattr(radio_setup, "installed", read_back)
    monkeypatch.setattr(radio_setup, "is_radio_card", lambda root: not (gone and seen_gone) and real_card(root))
    found[:] = [card]
    setup.scan()
    if seen_gone:
        assert setup.card == "" and "не підтверджено" in setup.message, "nobody says «пробую ще раз» without a radio"
    setup.scan()
    assert real(card, script), "it is there"
    assert setup.card == "" and "не підтверджено" in setup.message and "не записано" not in setup.message
    assert not setup.installed, "the tick was the other radio's"
    gone.clear()
    found.append(card)
    setup.scan()
    assert setup.installed and setup.message == ""


def test_a_cable_pulled_before_the_renaming_is_a_failed_write(tmp_path, script, monkeypatch):
    card, found = make_card(tmp_path / "card"), []
    monkeypatch.setattr(radio_setup, "_write_through", lambda *_a: (_ for _ in ()).throw(OSError("gone")))
    setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
    found.append(card)
    setup.scan()
    found.clear()
    setup.scan()
    assert "Скрипт не записано" in setup.message


@pytest.mark.parametrize("card_gone", [True, False])
def test_a_renaming_cut_by_the_cable_is_not_confirmed_a_refused_one_has_failed(
    tmp_path, script, monkeypatch, card_gone
):
    """The renaming reports an error, but the card may have done it before the cable went: nobody can know."""
    card, found, gone = make_card(tmp_path / "card"), [], []
    real_card = radio_setup.is_radio_card

    def replace(_fresh, _target):
        if card_gone:
            gone.append(1)
            found.clear()
        raise OSError("the renaming failed")

    monkeypatch.setattr(radio_setup.os, "replace", replace)
    monkeypatch.setattr(radio_setup, "is_radio_card", lambda root: not gone and real_card(root))
    with pytest.raises(OSError) as error:
        radio_setup.install(card, script)
    assert isinstance(error.value, radio_setup.NotConfirmed) == card_gone
    gone.clear()
    setup = RadioSetup(find=lambda: list(found), script=script, run_async=False)
    found.append(card)
    setup.scan()
    assert ("не підтверджено" in setup.message) == card_gone and not setup.installed
    assert ("Не вдалося записати" in setup.message) == (not card_gone)
