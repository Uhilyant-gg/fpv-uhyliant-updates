"""The radio's own settings file: only the needed lines change, a cable pulled anywhere loses nothing, one undo.

The files here are made up in the shape EdgeTX writes them; the real reader and writer were tried by hand
(docs/notes/control-fc.md). No real drive is ever touched: the «card» is a temporary folder and ``Card`` answers for it.
"""

import binascii
import os

import pytest

import radio_settings as rs

NL = b"\r\n"
OWN = '      swtch: "ON"\n      func: PLAY_SCRIPT\n      def: "uhpult,1,On"\n'
OTHER = '   0:\n      swtch: "SA0"\n      func: PLAY_SCRIPT\n      def: "other,1,1x"\n'
VOLUME = '   2:\n      swtch: "ON"\n      func: VOLUME\n      def: "P1,1"\n'
CLI = "   VCP:\n      mode: CLI\n      power: 0\n"
AUX = "   AUX1:\n      mode: GPS\n      power: 1\n"


def radio_file(functions=OTHER + VOLUME, ports=CLI, version="2.12.6", board="pocket", mid=1000, disabled=0, volume=4):
    text = f"manuallyEdited: 0\nsemver: {version}\nboard: {board}\n"
    text += f"calib: \n   LH:\n      mid: {mid}\n      spanNeg: 900\n      spanPos: 950\n"
    text += "   :\n      mid: 1091\n      spanNeg: 949\n      spanPos: 985\n"  # as on a real radio: no such input
    text += f'currModel: 0\nttsLanguage: "en"\nwavVolume: {volume}\nvarioRepeat: 0\n'
    text += ("customFn: \n" + functions) if functions else ""
    text += ("serialPort: \n" + ports) if ports else ""
    text += "switchConfig: \n   SA:\n      name: \"\"\n      type: 2POS\n"
    text += f'ownerRegistrationID: "-eC!U*U*"\nradioGFDisabled: {disabled}\npwrOffIfInactive: 0\n'
    return signed(text.replace("\n", "\r\n").encode())


def signed(body: bytes) -> bytes:
    """As the radio writes it: the checksum of everything after the first line."""
    return b"checksum: %d\r\n" % binascii.crc_hqx(body, 0xFFFF) + body


def radio_saves(data: bytes, *changes) -> bytes:
    """The radio has read the station's file and written it again: the mark is gone, the checksum is right."""
    body = data.split(NL, 1)[1].replace(b"manuallyEdited: 1", b"manuallyEdited: 0")
    for old, new in changes:
        assert body.count(old) == 1, old
        body = body.replace(old, new)
    return signed(body)


class Card:
    """What Windows would say about the radio's card."""

    def __init__(self, serial="0badcafe"):
        self.number, self.room, self.ejects = serial, 1 << 30, []

    def serial(self, root):
        return self.number

    def free(self, root):
        return self.room

    def read(self, path):
        return path.read_bytes()

    def eject(self, root):
        self.ejects.append(root)
        return True


@pytest.fixture
def card(tmp_path):
    return make_card(tmp_path / "card")


@pytest.fixture
def store(tmp_path):
    return rs.Store(tmp_path / "copies")


def make_card(root, data=None):
    (root / "RADIO").mkdir(parents=True)
    (root / "MODELS").mkdir()
    (root / "MODELS" / "model00.yml").write_bytes(b"the model")
    (root / "RADIO" / "radio.yml").write_bytes(data or radio_file())
    return root


def settings_of(card):
    return card / "RADIO" / "radio.yml"


def names(card):
    return sorted(p.name for p in (card / "RADIO").iterdir())


def lines_changed(old, new):
    """(gone, come) and that everything else stands in the same order."""
    import difflib

    old, new = old.split(NL), new.split(NL)
    gone, come = [], []
    for what, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if what != "equal":
            gone += old[a:b]
            come += new[c:d]
    return gone, come


# ── The file ──

OUR_LINES = [b'      swtch: "ON"', b"      func: PLAY_SCRIPT", b'      def: "uhpult,1,On"']
MARK = b"manuallyEdited: 1"


@pytest.mark.parametrize(
    "functions, ports, come",
    [
        (OTHER + VOLUME, CLI, [b"   1:", *OUR_LINES, b"      mode: LUA"]),
        (OTHER, CLI, [b"   1:", *OUR_LINES, b"      mode: LUA"]),
        (VOLUME, AUX + CLI, [b"   0:", *OUR_LINES, b"      mode: LUA"]),
        ("", CLI, [b"customFn: ", b"   0:", *OUR_LINES, b"      mode: LUA"]),
        (OTHER, AUX, [b"   1:", *OUR_LINES, b"   VCP:", b"      mode: LUA", b"      power: 0"]),
        (
            "",
            "",
            [b"customFn: ", b"   0:", *OUR_LINES, b"serialPort: ", b"   VCP:", b"      mode: LUA", b"      power: 0"],
        ),
        (OTHER, CLI.replace("CLI", "LUA"), [b"   1:", *OUR_LINES]),
        (OTHER + "   5:\n" + OWN, CLI, [b"      mode: LUA"]),
    ],
)
def test_only_the_needed_lines_change_and_the_undo_gives_the_same_bytes(functions, ports, come):
    old = radio_file(functions, ports)
    edit = rs.plan(old)
    gone, new = lines_changed(old, edit.data)
    assert sorted(new) == sorted([MARK, *come])
    assert set(gone) <= {b"manuallyEdited: 0", b"      mode: CLI"}
    assert edit.data.startswith(old.split(NL)[0] + NL), "the old checksum stays, the mark tells the radio to take it"
    saved = radio_saves(edit.data)
    assert rs.plan(saved) is None, "set up already: nothing to do"
    back = rs.take_back(saved, edit.slot, edit.mode)
    assert radio_saves(back) == old, "byte for byte, once the radio has written it again"


def test_a_free_slot_is_found_and_a_used_one_never_touched():
    full = "".join(f'   {n}:\n      swtch: "SA0"\n      func: VOLUME\n      def: "P1,1"\n' for n in range(64))
    with pytest.raises(rs.Unknown, match="немає вільної"):
        rs.plan(radio_file(full))
    one_free = full.replace('   40:\n      swtch: "SA0"\n      func: VOLUME\n      def: "P1,1"\n', "")
    assert rs.plan(radio_file(one_free)).slot == 40


def broken(change):
    data = radio_file()
    return change(data)


@pytest.mark.parametrize(
    "data, why",
    [
        (radio_file(version="2.10.5"), "2.10.5"),
        (radio_file(version="2.11.3"), "2.11.3"),
        (radio_file(version="2.12.0"), "2.12.0"),
        (radio_file(version="2.13.1"), "2.13.1"),
        (radio_file(board="x9d+"), "x9d"),
        (radio_file(disabled=1), "Global Functions"),
        (radio_file(ports=CLI.replace("CLI", "TELEMETRY_MIRROR")), "зайнято"),
        (radio_file(ports=AUX.replace("GPS", "LUA") + CLI), "іншого порту"),
        (radio_file(OTHER + "   5:\n" + OWN.replace('"ON"', '"SA0"').replace(",On", ",1x")), "uhpult"),
        (radio_file(OTHER + "   5:\n" + OWN.replace('"ON"', '"SA0"')), "uhpult"),
        (radio_file(OTHER + "   5:\n" + OWN.replace('"ON"', '"SA0"'), CLI.replace("CLI", "LUA")), "uhpult"),
        (radio_file("   3:\n      weird\n"), rs.UNKNOWN),
        (radio_file(VOLUME + OTHER), rs.UNKNOWN),
        (radio_file(OTHER + OTHER), rs.UNKNOWN),
        (radio_file(OTHER.replace("0:", "64:")), rs.UNKNOWN),
        (broken(lambda d: d[:-20]), rs.UNKNOWN),
        (broken(lambda d: d.replace(NL, b"\n")), rs.UNKNOWN),
        (broken(lambda d: d.replace(b"wavVolume: 4", b"wavVolume: 5")), rs.UNKNOWN),
        (broken(lambda d: d.replace(b"manuallyEdited: 0", MARK)), rs.UNKNOWN),
        (broken(lambda d: signed(d.split(NL, 1)[1] + NL)), rs.UNKNOWN),
        (broken(lambda d: signed(d.split(NL, 1)[1] + b"customFn: \r\n")), rs.UNKNOWN),
        (b"", rs.UNKNOWN),
        (b"\0" * 4096, rs.UNKNOWN),
        (os.urandom(4096), rs.UNKNOWN),
        (b"x" * (rs.MAX_FILE + 1), rs.UNKNOWN),
    ],
)
def test_anything_not_known_exactly_changes_nothing(card, store, data, why):
    settings_of(card).write_bytes(data)
    found = rs.visit(card, store, Card())
    assert found.state == "manual" and not found.wrote and found.undo == ""
    assert why in found.why or (not data and "немає файла" in found.why)
    assert settings_of(card).read_bytes() == data and names(card) == ["radio.yml"]
    assert not store.base.exists(), "no copy without a change"


def test_an_old_checksum_that_fits_by_chance_is_not_used():
    lines = [b"checksum: 1", b"manuallyEdited: 0", b"a: 1"]
    lines[0] = b"checksum: %d" % binascii.crc_hqx(MARK + NL + b"a: 1", 0xFFFF)
    with pytest.raises(rs.Unknown):
        rs._mark(lines)


# ── A visit ──


def test_the_whole_way_there_and_back(card, store):
    old, drive = settings_of(card).read_bytes(), Card()
    (card / "SOUNDS").mkdir()
    (card / "SOUNDS" / "a.wav").write_bytes(b"x")
    done = rs.visit(card, store, drive)
    assert done.state == "ready" and done.wrote and done.ejected and done.undo and drive.ejects == [card]
    new = settings_of(card).read_bytes()
    assert new == rs.plan(old).data and names(card) == ["radio.yml", "radio_new.yml"], "no temporary file is left"
    assert (card / "RADIO" / "radio_new.yml").read_bytes() == old, "the radio's own spare is the pilot's file"
    copy = store.base / done.undo / "card"
    copied = {str(p.relative_to(copy).as_posix()): p.read_bytes() for p in copy.rglob("*") if p.is_file()}
    assert copied == {"RADIO/radio.yml": old, "MODELS/model00.yml": b"the model"}
    # Looked at again, before and after the radio has read the file: nothing more is written.
    (card / "RADIO" / "radio_new.yml").unlink()
    for data in (new, radio_saves(new), radio_saves(new)):
        settings_of(card).write_bytes(data)
        again = rs.visit(card, store, drive)
        assert again.state == "ready" and not again.wrote and again.undo == done.undo
        assert settings_of(card).read_bytes() == data
    assert len(list(store.base.iterdir())) == 1 and len(drive.ejects) == 1
    back = rs.put_back(card, store, drive, done.undo)
    assert back.state == "back" and back.wrote and back.ejected
    assert radio_saves(settings_of(card).read_bytes()) == old
    # From now on the station leaves this radio alone.
    for data in (settings_of(card).read_bytes(), old):
        settings_of(card).write_bytes(data)
        left = rs.visit(card, store, drive)
        assert left == rs.Settings("manual", rs.RETURNED) and settings_of(card).read_bytes() == data


def test_an_undo_before_the_radio_has_read_the_file_is_the_very_same_file(card, store):
    old = settings_of(card).read_bytes()
    done = rs.visit(card, store, Card())
    assert rs.put_back(card, store, Card(), done.undo).state == "back"
    assert settings_of(card).read_bytes() == old


def test_a_radio_set_up_by_hand_is_left_as_it_is(card, store):
    data = radio_file("   7:\n" + OWN, CLI.replace("CLI", "LUA"))
    settings_of(card).write_bytes(data)
    assert rs.visit(card, store, Card()) == rs.Settings("ready")
    assert settings_of(card).read_bytes() == data and not store.base.exists()


def test_the_pilots_later_changes_survive_the_undo(card, store):
    old = settings_of(card).read_bytes()
    done = rs.visit(card, store, Card())
    mine = b'   3:\r\n      swtch: "SB0"\r\n      func: VOLUME\r\n      def: "P1,1"\r\nserialPort: '
    now = radio_saves(settings_of(card).read_bytes(), (b"mid: 1000", b"mid: 1024"), (b"serialPort: ", mine))
    now = radio_saves(now, (b"wavVolume: 4", b"wavVolume: 1"))
    settings_of(card).write_bytes(now)
    seen = rs.visit(card, store, Card())
    assert seen.state == "ready" and seen.undo == done.undo, "calibrated anew: still the same radio"
    assert rs.put_back(card, store, Card(), done.undo).state == "back"
    want = radio_saves(old, (b"mid: 1000", b"mid: 1024"), (b"wavVolume: 4", b"wavVolume: 1"), (b"serialPort: ", mine))
    assert radio_saves(settings_of(card).read_bytes()) == want
    assert (store.base / done.undo / "before-undo.yml").read_bytes() == now, "a copy before the undo too"


def test_the_pilot_took_one_of_the_two_away(card, store):
    """The station does not fight with the pilot; the button puts back only what is still the station's."""
    done = rs.visit(card, store, Card())
    now = radio_saves(settings_of(card).read_bytes(), (b"mode: LUA", b"mode: GPS"))
    settings_of(card).write_bytes(now)
    seen = rs.visit(card, store, Card())
    assert seen.state == "manual" and not seen.wrote and seen.undo and settings_of(card).read_bytes() == now
    assert rs.put_back(card, store, Card(), done.undo).state == "back"
    left = settings_of(card).read_bytes()
    assert b"uhpult" not in left and b"mode: GPS" in left


def test_a_file_the_station_cannot_read_any_more_is_not_undone(card, store):
    """EdgeTX was updated since: the pilot does it by hand and the file stays."""
    done = rs.visit(card, store, Card())
    now = radio_saves(settings_of(card).read_bytes(), (b"semver: 2.12.6", b"semver: 2.13.0"))
    settings_of(card).write_bytes(now)
    seen = rs.visit(card, store, Card())
    assert seen.state == "manual" and seen.undo == "" and "2.13.0" in seen.why
    assert rs.put_back(card, store, Card(), done.undo).state == "manual"
    assert settings_of(card).read_bytes() == now


def test_the_radio_refused_the_file(card, store):
    old = settings_of(card).read_bytes()
    done = rs.visit(card, store, Card())
    settings_of(card).replace(card / "RADIO" / "radio_error.yml")
    settings_of(card).write_bytes(old)  # the spare was taken
    seen = rs.visit(card, store, Card())
    assert seen.state == "manual" and "не прийняв" in seen.why and not seen.undo, "not tried again and again"
    assert settings_of(card).read_bytes() == old
    empty = began_empty()  # the worst: the spare did not help and the radio began anew
    settings_of(card).write_bytes(empty)
    assert rs.visit(card, store, Card()).undo == done.undo
    assert rs.put_back(card, store, Card(), done.undo).state == "back"
    assert settings_of(card).read_bytes() == old


def began_empty():
    body = radio_file("", "", mid=1023).split(NL, 1)[1]
    return signed(body.replace(b"spanNeg: 900", b"spanNeg: 1008").replace(b"spanPos: 950", b"spanPos: 1008"))


@pytest.mark.parametrize("since", ["by hand", "calibrated anew", "from empty"])
def test_an_old_refused_file_never_brings_the_old_settings_over_new_ones(card, store, since):
    """The refused file stays on the card; the pilot set the radio up by hand and calibrated it anew since."""
    old = settings_of(card).read_bytes()
    done = rs.visit(card, store, Card())
    settings_of(card).replace(card / "RADIO" / "radio_error.yml")
    now = radio_saves(rs.plan(old).data)
    if since == "calibrated anew":
        now = radio_saves(now, (b"mid: 1000", b"mid: 1024"), (b"wavVolume: 4", b"wavVolume: 1"))
    elif since == "from empty":
        now = radio_saves(began_empty(), (b"mid: 1023", b"mid: 1011"), (b"spanNeg: 1008", b"spanNeg: 930"))
    settings_of(card).write_bytes(now)
    assert rs.visit(card, store, Card()).undo == ""
    rs.put_back(card, store, Card(), done.undo)
    assert settings_of(card).read_bytes() == now


def test_settings_taken_away_on_the_radio_are_not_written_again(card, store):
    old = settings_of(card).read_bytes()
    rs.visit(card, store, Card())
    settings_of(card).write_bytes(old)
    seen = rs.visit(card, store, Card())
    assert seen == rs.Settings("manual", "налаштувань від станції на пульті вже немає")
    assert settings_of(card).read_bytes() == old


# ── The cable, the card, other programs ──


class Pulled(OSError):
    pass


def steps_of(monkeypatch, pull_at, card):
    """Every touch of a file in order; at number ``pull_at`` the card goes away, in the middle of a write too."""
    count = []

    def step(path):
        count.append(1)
        if len(count) >= pull_at and str(path).startswith(str(card)):
            raise Pulled("the cable is out")

    real_replace, real_write = os.replace, rs._write_through

    def replace(a, b):
        step(b)
        real_replace(a, b)

    def write(path, data):
        try:
            step(path)
        except Pulled:
            with open(path, "wb") as out:
                out.write(data[: len(data) // 2])
            raise
        real_write(path, data)

    monkeypatch.setattr(rs.os, "replace", replace)
    monkeypatch.setattr(rs, "_write_through", write)
    drive = Card()
    drive.read = lambda path: (step(path), path.read_bytes())[1]
    return drive, count


def test_the_cable_pulled_at_every_point_of_the_setting(tmp_path):
    ends = set()
    for at in range(1, 40):
        card, store = make_card(tmp_path / f"card{at}"), rs.Store(tmp_path / f"copies{at}")
        old = settings_of(card).read_bytes()
        new = rs.plan(old).data
        with pytest.MonkeyPatch.context() as patch:
            drive, count = steps_of(patch, at, card)
            try:
                whole = rs.visit(card, store, drive).state == "ready"
            except OSError as error:
                whole = False
                assert isinstance(error, rs.Unsure) == (settings_of(card).read_bytes() == new), at
        data = settings_of(card).read_bytes()
        assert data in (old, new), f"at {at}: never half a file under the radio's name"
        spare = card / "RADIO" / "radio_new.yml"
        assert not spare.exists() or spare.read_bytes() == old, at
        ends.add((data == new, whole))
        # Plugged in again: it finishes, and the undo still knows the pilot's file.
        done = rs.visit(card, store, Card())
        assert done.state == "ready" and settings_of(card).read_bytes() == new, at
        assert sorted(p.name for p in store.base.iterdir()) == [done.undo], "one change, one copy"
        assert rs.put_back(card, store, Card(), done.undo).state == "back"
        assert settings_of(card).read_bytes() == old, at
        if len(count) < at:
            break
    else:
        raise AssertionError("the visit never came to its end")
    assert ends == {(False, False), (True, False), (True, True)}


def the_radio_can_start(card):
    """radio.yml is there whole, or the spare is a file the radio wrote itself: a right checksum and no mark."""
    if not settings_of(card).exists():
        rs.parse((card / "RADIO" / "radio_new.yml").read_bytes())
    return True


@pytest.mark.parametrize("read_by_the_radio", [False, True])
def test_the_cable_pulled_while_a_name_changes_hands(tmp_path, read_by_the_radio):
    """On FAT the old name may be gone before the new one is there."""
    for undo in (False, True):
        for name in ("radio.yml", "radio_new.yml"):
            root = tmp_path / f"{undo}-{name}"
            card, store = make_card(root / "card"), rs.Store(root / "copies")
            old = settings_of(card).read_bytes()
            if undo:
                done = rs.visit(card, store, Card())
                if read_by_the_radio:
                    settings_of(card).write_bytes(radio_saves(settings_of(card).read_bytes()))
            real = os.replace

            def cut(a, b, name=name, real=real):
                if os.path.basename(b) == name:
                    if os.path.exists(b):
                        os.unlink(b)
                    raise Pulled("the cable is out")
                real(a, b)

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(rs.os, "replace", cut)
                with pytest.raises(Pulled):
                    rs.put_back(card, store, Card(), done.undo) if undo else rs.visit(card, store, Card())
            assert the_radio_can_start(card)
            if name == "radio.yml" and not (undo and read_by_the_radio):
                assert (card / "RADIO" / "radio_new.yml").read_bytes() == old


def test_the_cable_pulled_at_every_point_of_the_undo(tmp_path):
    for at in range(1, 40):
        card, store = make_card(tmp_path / f"card{at}"), rs.Store(tmp_path / f"copies{at}")
        old = settings_of(card).read_bytes()
        done = rs.visit(card, store, Card())
        now = radio_saves(settings_of(card).read_bytes(), (b"wavVolume: 4", b"wavVolume: 1"))
        settings_of(card).write_bytes(now)
        back = rs.take_back(now, 1, "CLI")
        with pytest.MonkeyPatch.context() as patch:
            drive, count = steps_of(patch, at, card)
            try:
                rs.put_back(card, store, drive, done.undo)
            except OSError:
                pass
        assert settings_of(card).read_bytes() in (now, back), at
        again = rs.visit(card, store, Card())
        if settings_of(card).read_bytes() == now:
            assert again.state == "ready" and again.undo == done.undo, "the button is there again"
            assert rs.put_back(card, store, Card(), done.undo).state == "back"
        assert rs.visit(card, store, Card()) == rs.Settings("manual", rs.RETURNED), at
        assert radio_saves(settings_of(card).read_bytes()) == radio_saves(old, (b"wavVolume: 4", b"wavVolume: 1"))
        if len(count) < at:
            return
    raise AssertionError("the undo never came to its end")


@pytest.mark.parametrize(
    "error", [PermissionError(13, "read only"), OSError(28, "no room"), PermissionError(32, "held")]
)
@pytest.mark.parametrize("where", ["write", "name"])
def test_a_card_that_refuses_keeps_the_pilots_file(card, store, monkeypatch, error, where):
    old, real_write, real_replace = settings_of(card).read_bytes(), rs._write_through, os.replace

    def refuse(path):
        if str(path).startswith(str(card)):
            raise error

    if where == "write":
        monkeypatch.setattr(rs, "_write_through", lambda path, data: (refuse(path), real_write(path, data)))
    else:
        monkeypatch.setattr(rs.os, "replace", lambda a, b: (refuse(b), real_replace(a, b)))
    for _ in range(3):
        with pytest.raises(OSError):
            rs.visit(card, store, Card())
    assert settings_of(card).read_bytes() == old and names(card) == ["radio.yml"]
    assert len(list(store.base.iterdir())) == 1, "the copies of tries that changed nothing do not pile up"


def test_little_room_is_seen_before_anything_is_written(card, store):
    old, drive = settings_of(card).read_bytes(), Card()
    drive.room = 1000
    found = rs.visit(card, store, drive)
    assert found.state == "manual" and "мало місця" in found.why
    assert settings_of(card).read_bytes() == old and names(card) == ["radio.yml"] and not store.base.exists()


def test_a_card_that_lies_about_the_write_never_gets_the_name(card, store):
    old, drive = settings_of(card).read_bytes(), Card()
    drive.read = lambda path: path.read_bytes()[:-1] if path.suffix == ".tmp" else path.read_bytes()
    with pytest.raises(OSError):
        rs.visit(card, store, drive)
    assert settings_of(card).read_bytes() == old and names(card) == ["radio.yml"]


def test_no_copy_no_change(card, store, monkeypatch):
    """The PC's disk is full, or the copy is not the same: the card is not touched."""
    old, real = settings_of(card).read_bytes(), rs._write_through
    monkeypatch.setattr(rs, "_write_through", lambda path, data: real(path, data[:-1]))
    with pytest.raises(OSError):
        rs.visit(card, store, Card())
    assert settings_of(card).read_bytes() == old and names(card) == ["radio.yml"]
    assert list(store.base.iterdir()) == [], "no half copy is left"


def test_settings_changed_by_somebody_else_meanwhile_are_not_overwritten(card, store):
    other, drive = radio_file(volume=9), Card()

    def read(path):
        if path.suffix == ".tmp":
            settings_of(card).write_bytes(other)
        return path.read_bytes()

    drive.read = read
    with pytest.raises(rs.Stopped):
        rs.visit(card, store, drive)
    assert settings_of(card).read_bytes() == other


def test_the_station_quits_or_may_not_write(card, store):
    old = settings_of(card).read_bytes()
    assert rs.visit(card, store, Card(), may_write=False).state == "failed"
    assert rs.visit(card, store, Card(), stopping=lambda: True).state == "failed"
    asked = []
    with pytest.raises(rs.Stopped):  # in the middle of the copying
        rs.visit(card, store, Card(), stopping=lambda: asked.append(1) or len(asked) > 2)
    assert settings_of(card).read_bytes() == old and names(card) == ["radio.yml"]


def test_a_card_windows_does_not_name_is_left_alone(card, store):
    old = settings_of(card).read_bytes()
    assert rs.visit(card, store, Card(serial="")).state == "manual"
    assert settings_of(card).read_bytes() == old


# ── Which radio ──


def test_the_undo_is_for_its_own_radio_only(tmp_path, store):
    first, second = make_card(tmp_path / "a"), make_card(tmp_path / "b")
    done = rs.visit(first, store, Card("aaaa0001"))
    # Another radio on the same letter: not set by the station, then set by it too. The first one's button does nothing.
    before = settings_of(second).read_bytes()
    assert rs.put_back(second, store, Card("bbbb0002"), done.undo) == rs.Settings()
    assert settings_of(second).read_bytes() == before
    other = rs.visit(second, store, Card("bbbb0002"))
    now = settings_of(second).read_bytes()
    assert other.undo != done.undo and rs.put_back(second, store, Card("bbbb0002"), done.undo) == rs.Settings()
    assert settings_of(second).read_bytes() == now
    assert rs.put_back(first, store, Card("aaaa0001"), done.undo).state == "back"
    assert rs.visit(second, store, Card("bbbb0002")).undo == other.undo


def test_two_radios_with_one_copied_card(tmp_path, store):
    """A card copied whole has the same number, so the second radio looks like the first one calibrated anew: it is left
    alone, by hand. With a record for each of them the calibration tells which is which."""
    first = make_card(tmp_path / "a", radio_file(mid=1000))
    second = make_card(tmp_path / "b", radio_file(mid=1033))
    one = rs.visit(first, store, Card())
    old = settings_of(second).read_bytes()
    seen = rs.visit(second, store, Card())
    assert seen.state == "manual" and seen.undo == "" and settings_of(second).read_bytes() == old
    two = store.begin(second, "0badcafe", old, rs.plan(old), lambda: False)
    assert rs.visit(first, store, Card()).undo == one.undo
    assert store.find("0badcafe", old)["folder"] == two["folder"]
    assert rs.put_back(first, store, Card(), one.undo).state == "back"
    assert settings_of(first).read_bytes() == radio_file(mid=1000)


def test_a_spoilt_record_is_no_reason_to_guess(card, store):
    done = rs.visit(card, store, Card())
    (store.base / done.undo / "record.json").write_text("{", encoding="utf-8")
    settings_of(card).write_bytes(radio_saves(settings_of(card).read_bytes()))
    now = settings_of(card).read_bytes()
    assert rs.visit(card, store, Card()) == rs.Settings("ready")
    assert rs.put_back(card, store, Card(), done.undo) == rs.Settings()
    assert settings_of(card).read_bytes() == now


def test_too_much_on_the_card(card, store, monkeypatch):
    monkeypatch.setattr(rs, "MAX_COPY", 10)
    old = settings_of(card).read_bytes()
    found = rs.visit(card, store, Card())
    assert found.state == "manual" and "завеликі" in found.why and settings_of(card).read_bytes() == old
