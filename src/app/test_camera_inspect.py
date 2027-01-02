import camera_outgoing
import camera_inspect as ci
import camera_setup as cs

IPV6 = (
    "2: eth0    inet6 2a0d:3344:1:2::10/64 scope global dynamic \\    valid_lft 86000sec\n"
    "3: ztabcdef    inet6 fd80:56c2:e21c:0:199:9389:e92c:eee5/88 scope global \\    valid_lft forever\n"
)
RELEASE = 'NAME="OpenIPC"\nVERSION_ID="2.5"\nOPENIPC_VERSION="2.5.06.12"\nBUILD_OPTION="fpv"\n'
MTD = (
    "dev:    size   erasesize  name\n"
    'mtd0: 00040000 00010000 "boot"\nmtd1: 00010000 00010000 "env"\n'
    'mtd2: 00200000 00010000 "kernel"\nmtd3: 00500000 00010000 "rootfs"\nmtd4: 00870000 00010000 "rootfs_data"\n'
)
DF = "Filesystem           1K-blocks      Used Available Use% Mounted on\n/dev/mtdblock4            8640      1520      7120  18% /overlay\n"


class Session:
    def __init__(self, answers):
        self.answers = answers
        self.commands = []

    def run(self, command):
        self.commands.append(command)
        return (0, self.answers[command]) if command in self.answers else (127, "")


def full():
    return {
        "ip -6 -o addr show scope global": IPV6,
        "cat /etc/os-release": RELEASE,
        "cat /proc/mtd": MTD,
        "df -k /overlay": DF,
        ci.READ_ONLY_COMMANDS["chip"]: "gk7205v300\n",
        ci.READ_ONLY_COMMANDS["sensor"]: "env imx307\n",
        ci.READ_ONLY_COMMANDS["ircut"]: "78\n79\n",
        camera_outgoing.READ_COMMAND: "outgoing:\n  servers:\n    - udp://93.170.12.5:5600\n",
    }


def test_the_usb_video_devices_and_when_nothing_is_known_of_them():
    assert ci.parse_usb("USB Video\nUSB Video\nup=71\n") == {"usb": ["USB Video"], "uptimeS": 71}
    assert ci.parse_usb("up=71\n") == {"usb": [], "uptimeS": 71}, "asked, and none there"
    assert ci.parse_usb("") == ci.parse_usb("sh: not found\n") == {}, "no answer is not «none»"
    answers = full()
    answers[ci.READ_ONLY_COMMANDS["usb"]] = "T2S Plus\nup=9\n"
    assert ci.read_facts(Session(answers))["usbVideo"] == {"usb": ["T2S Plus"], "uptimeS": 9}


def test_reads_every_fact():
    session = Session(full())
    facts = ci.read_facts(session)
    assert facts == {
        "ipv6": ["2a0d:3344:1:2::10"],
        "flashMb": 16,
        "freeKb": 7120,
        "firmware": "OpenIPC",
        "variant": "fpv",
        "version": "2.5.06.12",
        "platform": "gk7205v300",
        "sensor": "imx307",
        "push": "udp://93.170.12.5:5600",
        "ircutPins": [78, 79],
    }
    assert set(session.commands) == set(ci.READ_ONLY_COMMANDS.values()), "only the read-only commands"
    assert ci.summary(facts) == "OpenIPC fpv 2.5.06.12 · флеш 16 МБ · вільно 7,0 МБ"
    answers = full()
    answers[camera_outgoing.READ_COMMAND] = ""
    assert ci.read_facts(Session(answers))["push"] == "", "after power-on the camera sends to nobody"
    answers[camera_outgoing.READ_COMMAND] = (
        "outgoing:\n  servers:\n    - url: udp://1.2.3.4:5600\n      enabled: false\n"
    )
    assert ci.read_facts(Session(answers))["push"] == "", "a switched-off entry sends nothing"


def test_the_sensor_is_never_probed_on_the_camera():
    """Real camera 2026-12-08 21:58 and 2026-12-09 17:18: `ipcinfo --short-sensor` (raw /dev/mem + I2C to the sensor
    Waybeam is driving) ran 5-10 s, failed, and the camera hung (watchdog). The sensor's name is read from its running driver and U-Boot."""
    assert not any("ipcinfo" in c and "sensor" in c for c in ci.READ_ONLY_COMMANDS.values())
    assert "fw_printenv -n sensor" in ci.READ_ONLY_COMMANDS["sensor"]


def test_unknown_answers():
    session = Session({"cat /proc/mtd": "garbage", "df -k /overlay": "nothing"})
    facts = ci.read_facts(session)
    assert facts["flashMb"] == 0 and facts["freeKb"] == 0 and facts["ipv6"] == []
    assert not any("zerotier" in c for c in session.commands), "no ZeroTier (removed 2026-12-08)"
    assert ci.summary(facts) == ""


def test_link_local_and_private_ipv6_are_ignored():
    text = "inet6 fe80::1/64 scope link\ninet6 fd00::5/64 scope global\ninet6 2001:4860::1/64 scope global\n"
    assert ci.parse_global_ipv6(text) == ["2001:4860::1"]


def test_inspect_uses_the_shared_login():
    camera = Session(full())

    class Shell:
        def __init__(self, host, user, password):
            self.password = password

        def __enter__(self):
            if self.password != "12345":
                raise cs.SetupError("no-access")
            return camera

        def __exit__(self, *exc):
            return False

    result = ci.inspect_camera("192.168.1.10", [("root", "wrong"), ("root", "12345")], Shell)
    assert result["state"] == "read" and result["platform"] == "gk7205v300"
    assert ci.inspect_camera("192.168.1.10", [("root", "wrong")], Shell)["state"] == "no-access"


def test_shell_accepts_ipv6_addresses(tmp_path):
    class Client:
        def connect(self, host, **kwargs):
            self.host = host

        def close(self):
            pass

    with cs.CameraShell(
        "fd80:56c2:e21c:0:199:9389:e92c:eee5", "root", "12345", tmp_path / "k", client_factory=Client
    ) as s:
        assert s.client.host.startswith("fd80:")


class CountingShell:
    """A camera that counts logins and can drop the connection."""

    def __init__(self):
        self.logins = 0
        self.closed = 0
        self.broken = False
        self.password = "12345"

    def __call__(self, host, user, password):
        camera = self

        class Shell:
            def __enter__(self):
                if password != camera.password:
                    raise cs.SetupError("no-access")
                camera.logins += 1
                return self

            def __exit__(self, *exc):
                camera.closed += 1
                return False

            def run(self, command):
                if camera.broken:
                    raise OSError("connection lost")
                return Session(full()).run(command)

        return Shell()


def test_pool_logs_in_once_and_reuses_the_session():
    camera = CountingShell()
    pool = ci.InspectorPool(lambda _host: [("root", "12345")], camera)
    for _ in range(5):
        assert pool.inspect("192.168.1.10")["platform"] == "gk7205v300"
    assert camera.logins == 1, "one login for many reads"
    assert pool.open_sessions == 1


def test_pool_logs_in_again_after_the_connection_drops():
    camera = CountingShell()
    pool = ci.InspectorPool(lambda _host: [("root", "12345")], camera)
    pool.inspect("192.168.1.10")
    camera.broken = True
    assert pool.inspect("192.168.1.10")["state"] == "failed"
    assert camera.closed >= 1 and pool.open_sessions == 0
    camera.broken = False
    assert pool.inspect("192.168.1.10")["state"] == "read"
    assert camera.logins == 3, "first login, one immediate re-login when the link dropped, then a new session"


def test_pool_close_all_before_a_flight():
    camera = CountingShell()
    pool = ci.InspectorPool(lambda _host: [("root", "12345")], camera)
    pool.inspect("192.168.1.10")
    pool.inspect("192.168.1.11")
    pool.close_all()
    assert pool.open_sessions == 0 and camera.closed == 2


def test_pool_reports_a_wrong_password():
    camera = CountingShell()
    camera.password = "other"
    pool = ci.InspectorPool(lambda _host: [("root", "a"), ("root", "12345")], camera)
    assert pool.inspect("192.168.1.10")["state"] == "no-access"
    assert pool.open_sessions == 0


def test_hardware_names_are_checked():
    assert ci.parse_token("gk7205v300\n") == "gk7205v300"
    assert ci.parse_token("rm -rf /; echo") == ""
    assert ci.parse_token("") == ""


def test_ircut_pins_are_read_from_the_camera_itself():
    assert ci.READ_ONLY_COMMANDS["ircut"] == "uhircut", "Uhiles has no majestic (firmware v0.2.8)"
    assert ci.parse_ircut("78\n79\n") == [78, 79]
    assert ci.parse_ircut('"78"\n"79"') == [78, 79]
    for bad in ("", "78\n", "78\n78", "sh: cli: not found\n", "78\n9999"):
        assert ci.parse_ircut(bad) == []


# --- the camera's clock: set from this PC at every connect (owner 2026-12-16, no button) ------------------------------


def test_every_connect_sets_a_wrong_camera_clock_from_the_pc():
    answers = full()
    answers[ci.READ_ONLY_COMMANDS["clock"]] = "1000\n"  # the camera woke up in 1970

    class Camera(Session):
        def run(self, command):
            self.commands.append(command)
            if command.startswith("date -u -s"):
                return 0, ""
            return (0, self.answers[command]) if command in self.answers else (127, "")

    camera = Camera(answers)

    class Shell:
        def __init__(self, host, user, password):
            pass

        def __enter__(self):
            return camera

        def __exit__(self, *exc):
            return False

    pool = ci.InspectorPool(lambda _host: [("root", "12345")], Shell)
    first = pool.inspect("192.168.1.10")
    sets = [c for c in camera.commands if c.startswith("date -u -s")]
    assert len(sets) == 1 and sets[0].startswith("date -u -s @"), camera.commands
    assert first["clockSynced"] is True and first["clockOffsetS"] < -1e9
    epoch = int(sets[0].split("@")[1].split()[0])
    import time

    assert abs(epoch - time.time()) < 5, "the PC's own time"


def test_a_clock_already_right_is_left_alone():
    answers = full()
    answers[ci.READ_ONLY_COMMANDS["clock"]] = "1700000000\n"
    session = Session(answers)
    facts = ci.read_facts(session, wall=lambda: 1700000000.4)
    assert facts["clockOffsetS"] == -0.4 and facts["clockSynced"] is True
    assert not any(c.startswith("date -u -s") for c in session.commands)
    facts = ci.read_facts(Session(answers), wall=lambda: 1700000060.0)  # 60 s off; the set fails (127)
    assert facts["clockOffsetS"] == -60.0 and facts["clockSynced"] is False


def test_clock_set_command_has_a_busybox_fallback():
    assert ci.clock_set_command(0) == "date -u -s @0 >/dev/null 2>&1 || date -u -s '1970-01-01 00:00:00' >/dev/null"


def test_the_cameras_wireguard_handshake_is_read():
    answers = full()
    answers[ci.READ_ONLY_COMMANDS["wg"]] = "pub=abc\nstate=up\nhandshake=12\nrx=10\n"
    assert ci.read_facts(Session(answers), wall=lambda: 1000.0)["wgHandshakeAt"] == 988.0
    answers[ci.READ_ONLY_COMMANDS["wg"]] = "state=up\nhandshake=-1\n"
    assert ci.read_facts(Session(answers), wall=lambda: 1000.0)["wgHandshakeAt"] == -1
    assert "wgHandshakeAt" not in ci.read_facts(Session(full()))


def test_a_question_goes_through_the_open_session_and_a_dead_one_is_closed(monkeypatch):
    """PR 1089: who flies is asked with no login of its own where the station has a session open."""
    import threading

    opened, closed, gate = [], [], threading.Event()

    class Open:
        def __enter__(self):
            opened.append(self)
            return self

        def __exit__(self, *a):
            closed.append(self)

    monkeypatch.setattr(ci, "read_facts", lambda session: {})
    monkeypatch.setattr(ci, "OPEN_WAIT_S", 0.05)
    pool = ci.InspectorPool(lambda host: [("root", "x")], lambda h, u, p: Open())
    assert pool.through_open("h", lambda s: "said") is None and opened == [], "none is opened for a question"
    pool.inspect("h")
    assert pool.through_open("h", lambda s: "said") == "said" and len(opened) == 1 and closed == []
    assert pool.through_open("h", lambda s: gate.wait(5)) is None and len(closed) == 1, "a broken link: not for long"
    gate.set()
    pool.inspect("h")
    assert pool.through_open("h", lambda s: 1 / 0) is None and pool.open_sessions == 0
