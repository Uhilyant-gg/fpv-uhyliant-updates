"""The test-day kit without hardware: secrets never reach a file, the camera's answers are read right."""

from __future__ import annotations

import json

from test_day import camera, collect, sanitize

SECRET = "Kq7vT9mWx2LpR4sZbN8c"


def test_clean_masks_secret_values_and_known_passwords():
    text = (
        f"password: hunter22\nwifi_psk=abcd1234\n\"token\": \"t0k3n-value\"\nAuthorization: Basic Zm9vOmJhcg==\n"
        f"rtsp://root:{SECRET}@192.168.1.10/stream=0\nlogin worked with {SECRET}\nenabled: true\n"
        "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----\nhost 192.168.1.10\n"
    )
    out = sanitize.clean(text, [SECRET])
    for gone in ("hunter22", "abcd1234", "t0k3n-value", "Zm9vOmJhcg", SECRET, "AAAA"):
        assert gone not in out
    assert "enabled: true" in out and "host 192.168.1.10" in out
    assert sanitize.leaks(out, [SECRET]) == []


def test_clean_obj_masks_secret_keys():
    data = {"password": "x1y2z3", "nested": [{"authtoken": "abc"}], "note": f"pw {SECRET}", "count": 3}
    out = sanitize.clean_obj(data, [SECRET])
    assert out["password"] == sanitize.MASK and out["nested"][0]["authtoken"] == sanitize.MASK
    assert SECRET not in json.dumps(out) and out["count"] == 3


SAMPLES = """T 100.00
S cpu  1000 0 500 8000 100 0 0 0 0 0
P 10 majestic 300 100
P 20 uhagent 10 5
L 0.50 0.40 0.30 1/50 99
M MemFree: 20000 kB MemAvailable: 30000 kB
C 55.5
T 110.00
S cpu  1400 0 600 8800 100 0 0 0 0 0
P 10 majestic 500 150
P 20 uhagent 14 6
L 0.70 0.40 0.30 1/50 99
M MemFree: 19000 kB MemAvailable: 29000 kB
C 57.0
"""


def test_parse_samples_counts_cpu_per_process():
    out = camera.parse_samples(SAMPLES)
    assert out["samples"] == 2 and out["seconds"] == 10.0
    assert out["cpu_busy_pct"] == round(100 * 500 / 1300, 1)
    assert out["process_cpu_pct"] == {"majestic": 25.0, "uhagent": 0.5}
    assert out["temp_c"] == {"min": 55.5, "max": 57.0, "last": 57.0}
    assert out["load_max"] == 0.7 and out["mem_free_kb_min"] == 29000


def test_judge_reads_the_camera_facts():
    facts = {
        "chip": "ssc30kq",
        "sensor": "imx335",
        "os_release": 'OPENIPC_VERSION="2.6.12.05"\nBUILD_OPTION=lite',
        "temp": "52.1",
        "metrics_local": "# HELP x\nvenc0_bitrate_kbps 4012\nisp_again 1024\n",
        "kernel_packet": "/proc/net/packet\n/proc/net/raw\nCONFIG_PACKET=y",
        "mtd": 'dev:    size   erasesize  name\nmtd0: 00050000 00010000 "boot"\nmtd1: 00fb0000 00010000 "rest"\n',
        "majestic_on_flash": "ls: /overlay/upper/etc/majestic.yaml: No such file or directory\n-rw-r--r-- 1 root /etc/majestic.yaml",
        "df": "Filesystem 1K-blocks Used Available Use% Mounted on\ntmpfs 30000 100 29900 0% /tmp",
        "station_files": "/etc/uhyliant-id abc 9\n/etc/uhyliant-flash -\n/usr/bin/uhagent def 100\n/etc/init.d/S01uhforget x 1\n/usr/bin/uhguard y 2",
        "processes": "  12 root  /usr/bin/uhagent /etc/uhagent.conf",
        "macs": "eth0 00:11:22:33:44:55\nlo 00:00:00:00:00:00",
        "fw_printenv": "ethaddr=00:11:22:33:44:55",
    }
    checks = {
        name: ok
        for name, ok, _value in camera.judge(facts, {"cpu_busy_pct": 40.0, "process_cpu_pct": {"uhagent": 0.5}})
    }
    assert checks["Чип SSC30KQ"] and checks["Сенсор IMX335"] and checks["Прошивка OpenIPC"]
    assert checks["ipcinfo --temp дає число"] and checks["/metrics має бітрейт venc"]
    assert checks["AF_PACKET у ядрі (/proc/net/packet)"] and checks["Флеш 16 МБ (для «lite»)"]
    assert checks["majestic.yaml лише в RAM"] and checks["Місце в /tmp ≥ 12 МБ (прошивка по мережі)"]
    assert checks["Мітка «прошито нами»"] is False and checks["Агент працює"]
    assert checks["MAC eth0 = ethaddr з U-Boot"] and checks["Агент бере < 10 % процесора"]


class FakeShell:
    def __init__(self, host, user, password, known_hosts=None):
        if password != SECRET:
            error = type("AuthenticationException", (Exception,), {})
            raise error()
        self.password = password

    def run(self, command, timeout=10):
        if command.startswith("i=0"):
            return 0, SAMPLES
        if "fw_printenv" in command:
            return 0, f"ethaddr=00:11:22:33:44:55\nwifi_password={SECRET}"
        return 0, f"answer to {command[:20]} {SECRET}"

    def close(self):
        pass


class Vault:
    available = True

    def get(self, key):
        return json.dumps({"on": SECRET}).encode() if key == "camera/cam1" else None


def test_collect_uses_own_password_only_for_a_known_camera_and_never_saves_it(tmp_path, monkeypatch):
    import sqlite3

    data = tmp_path / "data"
    data.mkdir()
    with sqlite3.connect(data / "station.db") as db:
        db.execute("CREATE TABLE devices(id TEXT, name TEXT, host TEXT, identity_json TEXT)")
        db.execute("INSERT INTO devices VALUES('cam1','Дрон 1','10.0.0.5','{}')")
    monkeypatch.setattr(camera, "http_metrics", lambda host: "venc0_bitrate_kbps 100")
    monkeypatch.setattr(camera, "rtsp_describe", lambda host: {"ok": True, "status": "RTSP/1.0 200 OK"})
    monkeypatch.setattr(camera, "tcp_time", lambda host, port: 1.0)

    cam, used = camera.collect(
        "10.0.0.5", seconds=1, vault=Vault(), data_dir=data, shell=FakeShell, log=lambda *_: None
    )
    assert cam["login"] == {"state": "no-access", "kind": ""}  # key unknown: the own password is not offered

    (data / "camera_known_hosts").write_text("10.0.0.5 ssh-ed25519 AAAAC3Nza\n", encoding="utf-8")
    cam, used = camera.collect(
        "10.0.0.5", seconds=1, vault=Vault(), data_dir=data, shell=FakeShell, log=lambda *_: None
    )
    assert cam["login"] == {"state": "ok", "kind": "own"} and used == [SECRET]
    assert cam["record"]["id"] == "cam1" and cam["samples"]["process_cpu_pct"]["majestic"] == 25.0

    out = tmp_path / "out"
    facts = cam.pop("facts")
    for name, text in facts.items():
        collect.write(out, f"camera/{name}.txt", text, used)
    collect.write(out, "camera/camera.json", cam, used)
    (out / "leak.txt").write_text("oops " + SECRET, encoding="utf-8")
    assert collect.final_check(out, used) == ["leak.txt"]
    assert not (out / "leak.txt").exists()
    for path in out.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8")


def test_summary_renders_checks():
    cam = {
        "host": "10.0.0.5",
        "record": {"id": "cam1", "name": "Дрон 1"},
        "login": {"state": "ok", "kind": "factory"},
        "from_pc": {
            "rtsp": {"ok": True, "status": "RTSP/1.0 200 OK", "codec": "H265", "ms": 4},
            "tcp_ms": {22: 1.0, 554: None},
        },
        "samples": {
            "cpu_busy_pct": 30,
            "process_cpu_pct": {"majestic": 20},
            "seconds": 10,
            "temp_c": {"min": 50, "max": 52, "last": 52},
        },
        "checks": [("Чип SSC30KQ", True, ["ssc30kq"]), ("x", None, None)],
    }
    meta = {"label": "bench", "started": "now", "folder": "F", "repo_version": "2.0.53"}
    text = collect.summary(meta, {"installed": {"p": {"current": "2.0.53"}}}, {}, cam)
    assert "| Чип SSC30KQ | ✓ | ssc30kq |" in text and "| x | ? |  |" in text and "554: —" in text


class FakeCamera:
    """cli -g/-s/-d over a dict, like majestic.yaml; majestic «runs» unless a key it does not know was set."""

    def __init__(self, values, unknown=()):
        self.values, self.unknown, self.commands = dict(values), set(unknown), []

    def run(self, command, timeout=10):
        self.commands.append(command)
        parts = command.split()
        if parts[:2] == ["cli", "-g"]:
            return 0, str(self.values.get(parts[2], ""))
        if parts[:2] == ["cli", "-s"]:
            self.values[parts[2]] = parts[3]
        if parts[:2] == ["cli", "-d"]:
            self.values.pop(parts[2], None)
        if parts[0] == "pidof":
            return 0, "" if self.unknown & set(self.values) else "123"
        return 0, ""


def test_motion_steps_change_the_camera_and_always_put_its_own_values_back(tmp_path, monkeypatch):
    from test_day import motion

    monkeypatch.setattr(motion, "SETTLE_S", 0)
    monkeypatch.setattr(motion, "record", lambda host, path, seconds: {"frames": 10, "peakToMean": 3.0})
    monkeypatch.setattr(motion, "watch_metrics", lambda host, seconds: [{"isp_exptime": "4000", "isp_again": "2048"}])
    cam = FakeCamera({".isp.antiFlicker": "50", ".isp.exposure": "20"}, unknown={".video0.intraLine"})
    results = motion.run("10.0.0.5", ["base", "exp4", "intra"], 0.1, tmp_path, cam, log=lambda *_: None)
    assert [r["step"] for r in results] == ["base", "exp4", "intra"]
    assert results[1]["exptime"] == 4000 and results[1]["again"] == 2048
    assert "не прийняв" in results[2]["note"]  # majestic stopped: the camera's values back at once
    assert cam.values == {".isp.antiFlicker": "50", ".isp.exposure": "20"}  # all as before, the new keys gone
    assert json.loads((tmp_path / "original.json").read_text(encoding="utf-8"))[".video0.intraLine"] is None
    assert "exp4" in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_motion_puts_the_values_back_after_an_error(tmp_path, monkeypatch):
    from test_day import motion

    monkeypatch.setattr(motion, "SETTLE_S", 0)

    def broken(*_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(motion, "record", broken)
    monkeypatch.setattr(motion, "watch_metrics", lambda host, seconds: [])
    cam = FakeCamera({".isp.exposure": "20"})
    try:
        motion.run("10.0.0.5", ["exp2"], 0.1, tmp_path, cam, log=lambda *_: None)
    except KeyboardInterrupt:
        pass
    assert cam.values == {".isp.exposure": "20"}


def test_uhiles_judge_skips_majestic_rows():
    facts = {
        "os_release": 'NAME=Uhiles\nBUILD_OPTION="uhyliant"\nOPENIPC_VERSION="2.6.12.09"',
        "chip": "ssc33x",
        "fw_printenv": "soc=ssc30kq\nethaddr=02:00:00:00:00:01",
        "waybeam_json": '{"outgoing": {"server": "udp://10.47.0.1:5600"}}',
    }
    checks = {name: (ok, value) for name, ok, value in camera.judge(facts, {})}
    assert checks["Чип SSC30KQ"] == (True, "ssc30kq")
    assert "/metrics має бітрейт venc" not in checks and "majestic.yaml лише в RAM" not in checks
    assert checks["Куди камера шле відео (Waybeam)"] == (True, "udp://10.47.0.1:5600")


def test_station_key_login_is_tried_first_and_never_made():
    class Vault:
        available = True

        def __init__(self):
            self.puts = []

        def get(self, key):
            return None

        def put(self, key, value):
            self.puts.append(key)

    vault = Vault()
    assert camera.station_key(vault) is None and vault.puts == []
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    vault.get = lambda key: raw if key == "station/ssh-key" else None
    kinds = [kind for kind, _user, _secret in camera.logins("", vault)]
    assert kinds[0] == "key" and kinds[-1] == "factory"


def test_the_kit_never_probes_the_sensor():
    """`ipcinfo --short-sensor` hung the real SSC30KQ (2026-12-09 17:18): the kit reads the sensor from U-Boot."""
    from test_day import camera as kit

    assert not any("ipcinfo" in c and "sensor" in c for c in kit.FACTS.values())


# --- failsafe.py: the IP-control safety check without props --------------------------------------------------
def _msp_answer(command: int, payload: bytes) -> bytes:
    checksum = len(payload) ^ command
    for value in payload:
        checksum ^= value
    return b"$M>" + bytes([len(payload), command]) + payload + bytes([checksum])


def test_failsafe_reads_arm_flags_and_channels_from_betaflight_answers():
    import struct

    from msp_runtime import MspParser
    from test_day import failsafe

    status = struct.pack("<HHHIBHBBB", 125, 0, 0x23, 0, 0, 5, 3, 0, 0) + bytes([26]) + struct.pack("<I", 0b110)
    rc = struct.pack("<6H", 1500, 1500, 988, 1500, 1000, 1000)
    frames = MspParser().feed(_msp_answer(150, status) + b"\x00junk" + _msp_answer(105, rc))
    parsed = failsafe.parse_status_ex(frames[0].payload)
    assert parsed == {"armed": False, "disable": 6, "names": ["FAILSAFE", "RXLOSS"]}
    assert failsafe.parse_rc(frames[1].payload)[failsafe.ARM_CHANNEL] == 1000


def _status_ex(count: int, disable: int) -> bytes:
    import struct

    head = struct.pack("<HHHIBHBBB", 125, 0, 0x23, 0, 0, 5, 3, 0, 0)
    return head + bytes([count]) + struct.pack("<I", disable)


def test_failsafe_names_the_arm_switch_by_its_place_and_never_guesses_a_flag():
    """The custom controller of 2026-12-28 has 27 flags: bit 25 was called the ARM switch, which is bit 26 there."""
    from test_day import failsafe

    def names(count, *bits):
        return failsafe.parse_status_ex(_status_ex(count, sum(1 << b for b in bits)))["names"]

    assert names(26, 2, 25) == ["RXLOSS", "ARMSWITCH"], "Betaflight 4.2 – 4.5"
    assert names(27, 2, 24, 25, 26) == ["RXLOSS", "MOTOR_PROTO", "невідомий прапорець 25", "ARMSWITCH"]
    assert names(30, 1, 25, 28, 29) == ["FAILSAFE", "невідомий прапорець 25", "невідомий прапорець 28", "ARMSWITCH"]
    # Betaflight 4.0 (21 flags): bit 6 is THROTTLE there, not CRASH.
    assert names(21, 1, 2, 6, 20) == ["FAILSAFE", "RXLOSS", "невідомий прапорець 6", "ARMSWITCH"]
    assert names(0) == []
    # INAV answers in 16 bytes, without the list: not known is not «none».
    assert failsafe.parse_status_ex(_status_ex(26, 6)[:16])["names"] is None


def test_failsafe_summary_times_the_reaction_to_the_station_gone_and_back():
    from test_day import failsafe

    rows = [
        {"t": 0.0, "kind": "station", "running": True},
        {"t": 0.5, "kind": "status", "armed": False, "names": []},
        {"t": 0.6, "kind": "rc", "rc": [1500, 1500, 1000, 1500, 1000]},
        {"t": 10.0, "kind": "station", "running": False},
        {"t": 10.4, "kind": "status", "armed": False, "names": []},
        {"t": 11.2, "kind": "status", "armed": False, "names": ["RXLOSS"]},
        {"t": 12.6, "kind": "status", "armed": False, "names": ["FAILSAFE", "RXLOSS"]},
        {"t": 30.0, "kind": "station", "running": True},
        {"t": 45.5, "kind": "status", "armed": False, "names": []},
    ]
    out = failsafe.summarize(rows)
    assert out["rxloss_after_s"] == 1.2 and out["failsafe_after_s"] == 2.6
    assert out["rxloss_gone_after_back_s"] == 15.5
    assert out["armed_ever"] is False and out["arm_max"] == 1000


def test_failsafe_camera_side_opens_only_a_held_port_and_stops_by_itself():
    from test_day import failsafe

    command = failsafe.remote_command("/dev/ttyS3", 30)
    assert "stty" not in command and "exit 5" in command and "D=30" in command
    assert command.index("exit 5") < command.index('exec 3<>"$P"')  # the held-port check comes first
    assert "( exec 3<>" in command  # a subshell: the port never becomes the session's controlling terminal
