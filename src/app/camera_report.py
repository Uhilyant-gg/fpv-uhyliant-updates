"""A read-only report of a camera nobody has seen yet: what it is, for adding its model (docs/ADD_CAMERA_UA.md).

SCRIPT only reads. No sensor is probed (`ipcinfo --short-sensor` hung a real camera), nothing is written, not even to
the camera's RAM. Secrets never leave the camera: of U-Boot's settings only the names go out, and the values of the few
harmless ones (ENV_VALUES); of the kernel's command line only the memory and flash words. What does come is cleaned once
more here (clean): no address, MAC, serial number or key in the text a person sends on.

    collect(session)        over the station's SSH session
    from_answer(text)       what `ssh root@<camera> sh -s <script` printed (tools/camera_report.py)
    from_dump(data)         a programmer's copy of the whole chip: no camera needed
    text(report)            the report in plain Ukrainian
"""

from __future__ import annotations

import re

import camera_models
import device_models
import nor_layout as nl

# U-Boot's settings whose VALUE may be reported: the hardware and the flash and memory layout. Of any other (uh_wg,
# ethaddr, root's password, a Wi-Fi key…) only the name.
ENV_VALUES = (
    "soc",
    "sensor",
    "totalmem",
    "osmem",
    "memlx",
    "memsz",
    "baseaddr",
    "kernaddr",
    "kernsize",
    "rootaddr",
    "rootsize",
    "rootmtd",
    "mtdparts",
    "mtdids",
    "bootdelay",
    "ver",
    "updatetool",
)
# The words of the kernel's command line (and of bootargs) about memory and flash.
CMDLINE_WORDS = (
    "LX_MEM",
    "mma_heap",
    "mma_memblock_remove",
    "cma",
    "mem",
    "mtdparts",
    "root",
    "rootfstype",
    "console",
    "totalmem",
)

SECTIONS = {
    "chip": "fw_printenv -n soc 2>/dev/null; ipcinfo --chip-name 2>/dev/null",
    "sensor": camera_models.SENSOR_COMMAND,
    "cpu": "grep -iE '^(processor|model name|cpu part|cpu architecture|features|hardware)' /proc/cpuinfo",
    "memory": "grep -E '^(MemTotal|MemFree|MemAvailable|CmaTotal|CmaFree)' /proc/meminfo",
    "heap": "head -n 12 /proc/mi_modules/mi_sys_mma/mma_heap_name0 2>/dev/null; cat /proc/media-mem 2>/dev/null | head -n 12",
    "kernel": "uname -r; uname -m; ls -d /lib/ld-*.so* /lib/libc.so* 2>/dev/null; cat /proc/device-tree/model 2>/dev/null",
    "cmdline": "tr ' ' '\\n' </proc/cmdline | grep -E '^(" + "|".join(CMDLINE_WORDS) + ")='",
    "flash": "cat /proc/mtd; ls /sys/bus/spi/devices 2>/dev/null",
    "firmware": "grep -hE '^(NAME|OPENIPC_VERSION|BUILD_OPTION|BUILD_PLATFORM|UHYLIANT_VERSION|UHYLIANT_BOARD_STATE)=' "
    "/etc/os-release",
    "modules": "cut -d' ' -f1 /proc/modules | tr '\\n' ' '",
    "serial": "ls /dev/ttyS* /dev/ttyAMA* /dev/ttyUSB* /dev/ttyACM* 2>/dev/null; "
    "p=$(readlink -f /dev/serial0 2>/dev/null) && [ -e /dev/serial0 ] && echo \"serial0 = $p\"",
    # A Raspberry Pi (a camera answers these with little or nothing). Names only, from the kernel: no camera or encoder
    # is opened, so a running picture is not disturbed.
    "model": device_models.MODEL_COMMAND,
    "system": "grep -E '^(PRETTY_NAME|VERSION_CODENAME)=' /etc/os-release; getconf LONG_BIT; "
    "dpkg --print-architecture; command -v rpicam-vid gst-launch-1.0 ffmpeg",
    "video": "for d in /sys/class/video4linux/*; do [ -r $d/name ] && echo \"${d##*/} $(cat $d/name)\"; done; "
    "for d in /sys/bus/usb/devices/*:1.0; do [ \"$(cat $d/bInterfaceClass 2>/dev/null)\" = 0e ] && "
    "echo \"usb $(cat ${d%:*}/product 2>/dev/null || echo camera)\"; done",
    "audio": "for d in /dev/snd/pcmC*c; do [ -e $d ] && echo \"capture ${d##*/}\"; done; "
    "sed -n 's/^ *[0-9]* \\[[^]]*\\]: *//p' /proc/asound/cards",
    "env-names": "fw_printenv 2>/dev/null | sed -n 's/^\\([A-Za-z0-9_.-]*\\)=.*/\\1/p' | tr '\\n' ' '",
    "env": f"for n in {' '.join(ENV_VALUES)}; do v=$(fw_printenv -n $n 2>/dev/null) && echo \"$n=$v\"; done",
}
PI_SECTIONS = ("system", "video", "audio")
MARK = "@@ "
SCRIPT = (
    "".join(f"echo '{MARK}{name}'\n{{ {command}; }} 2>/dev/null\n" for name, command in SECTIONS.items()) + "true\n"
)

_CLEAN = (
    (re.compile(r"-----BEGIN .*?(?:-----END [^-]*-----|\Z)", re.S), "(ключ)"),
    (re.compile(r"\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b"), "(MAC)"),
    (re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])"), "(адреса)"),
    (re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])"), "(адреса)"),
    # A key or a serial number: 16 and more hex digits, or a long base64 word.
    (re.compile(r"(?<![\w/+])(?:0x)?[0-9a-fA-F]{16,}(?![\w/+])"), "(номер)"),
    (re.compile(r"(?<![\w/+])(?=[A-Za-z0-9+/]*\d)(?=[A-Za-z0-9+/]*[A-Z])[A-Za-z0-9+/]{40,}={0,2}"), "(ключ)"),
)


def clean(text) -> str:
    """The text without addresses, MACs, serial numbers and keys, printable characters only."""
    text = "".join(c for c in str(text or "") if c in "\n\t" or c.isprintable())
    for pattern, instead in _CLEAN:
        text = pattern.sub(instead, text)
    return text


def _env(values: dict) -> dict:
    """What may be said of U-Boot's settings: the names, the harmless values, bootargs' words on memory and flash."""
    said = {k: clean(values[k]) for k in ENV_VALUES if values.get(k)}
    words = [w for w in str(values.get("bootargs", "")).split() if w.split("=")[0] in CMDLINE_WORDS]
    if words:
        said["bootargs"] = clean(" ".join(words))
    return said


def _report(chip, family, sensors, facts) -> dict:
    pi = device_models.pi_name(facts.get("board", ""))
    if pi:
        return {
            "device": device_models.RASPBERRY_PI,
            "name": pi,
            "chip": "",
            "chipSaid": "",
            "sensors": [],
            "family": "",
            "refusal": device_models.NOT_SUPPORTED,
            **facts,
        }
    model = next((m for m in camera_models.MODELS if m.chip == chip), None)
    return {
        "device": device_models.CAMERA,
        "chip": chip,
        "chipSaid": family,
        "sensors": sorted(sensors),
        "family": model.family if model else "",
        "refusal": camera_models.refusal(chip, sensors),
        **facts,
    }


def from_answer(answer) -> dict:
    """The report from SCRIPT's own output."""
    parts: dict[str, str] = {}
    name = ""
    for line in str(answer or "").replace("\r", "").splitlines():
        if line.startswith(MARK):
            name = line[len(MARK) :].strip()
        elif name in SECTIONS:
            parts[name] = parts.get(name, "") + line + "\n"
    said = parts.get("chip", "").split()
    chip = next((c for c in map(camera_models.chip_name, said) if c), "")
    env = dict(line.partition("=")[::2] for line in parts.get("env", "").splitlines() if "=" in line)
    cores = len(re.findall(r"(?mi)^processor\s*:", parts.get("cpu", "")))
    total = re.search(r"MemTotal:\s+(\d+)", parts.get("memory", ""))
    sizes = [int(size, 16) for size in re.findall(r"(?m)^mtd\d+:\s+([0-9a-fA-F]+)\s", parts.get("flash", ""))]
    facts = {
        "from": "camera",
        "board": clean(parts.get("model", "")).strip(),
        "cores": cores,
        "linuxRamKb": int(total.group(1)) if total else 0,
        "flashMb": round(sum(sizes) / nl.MIB),
        "env": _env(env),
        "envNames": sorted(set(re.findall(r"[\w.-]+", parts.get("env-names", "")))),
        "sections": {
            k: clean(parts[k]).strip()
            for k in (
                "kernel",
                "cpu",
                "memory",
                "heap",
                "cmdline",
                "flash",
                "firmware",
                "modules",
                "serial",
                *PI_SECTIONS,
            )
            if parts.get(k, "").strip()
        },
    }
    if device_models.pi_name(facts["board"]):
        facts["can"] = device_models.capabilities(
            facts["board"], parts.get("video", ""), parts.get("audio", ""), parts.get("serial", "")
        )
    return _report(chip, clean(" ".join(said)), camera_models.sensors_said(parts.get("sensor", "")), facts)


def collect(session) -> dict:
    """The report of the camera behind this SSH session (camera_setup.with_camera's action)."""
    _, answer = session.run(SCRIPT)
    return from_answer(answer)


ENV_SIZES = (nl.ENV_SIZE, 0x8000, 0x4000, 0x2000, 0x1000)
SIGNS = ((b"\x27\x05\x19\x56", "ядро (uImage)"), (b"hsqs", "файлова система (squashfs)"), (b"UBI#", "UBI"))


def from_dump(data: bytes) -> dict:
    """The report of a whole chip read with a programmer: the settings block wherever it lies, the parts by their marks."""
    env, env_at = {}, -1
    for at in range(0, min(len(data), 2 * nl.MIB), 0x1000):
        head = data[at + 4 : at + 5]
        if not head.isalpha():
            continue
        for size in ENV_SIZES:
            env = nl.parse_env(data[at : at + size])
            if env:
                env_at = at
                break
        if env:
            break
    parts = []
    for at in range(0, len(data), 0x1000):
        for sign, what in SIGNS:
            if data[at : at + 4] == sign and not (sign == b"UBI#" and parts and parts[-1][1] == what):
                parts.append((at, what))
    facts = {
        "from": "dump",
        "cores": 0,
        "linuxRamKb": 0,
        "flashMb": round(len(data) / nl.MIB),
        "env": _env(env),
        "envNames": sorted(k for k in env if re.fullmatch(r"[\w.-]+", k)),
        "envAt": env_at,
        "parts": parts,
        "sections": {},
    }
    return _report(
        camera_models.chip_name(env.get("soc")),
        clean(env.get("soc", "")),
        {camera_models.sensor_name(env.get("sensor"))} - {""},
        facts,
    )


TITLES = {
    "kernel": "Ядро й бібліотека",
    "cpu": "Процесор",
    "memory": "Пам’ять Linux",
    "heap": "Пам’ять відео",
    "cmdline": "Рядок запуску ядра (лише пам’ять і флеш)",
    "flash": "Розділи флеш",
    "firmware": "Прошивка",
    "modules": "Модулі ядра",
    "serial": "Послідовні порти",
    "system": "Система",
    "video": "Камери й кодувальники",
    "audio": "Звук",
}


def _pi_text(report: dict) -> str:
    can = report["can"]
    cameras = ", ".join(f"{c['name']} ({c['bus']})" for c in can["cameras"]) or "не знайдено"
    h264 = "апаратний" if can["codecs"]["h264"] == "hardware" else "лише процесором"
    if can["h264Limit"]:
        h264 += f", за документацією до {can['h264Limit']}"
    lines = [
        "Звіт про Raspberry Pi (FPV Uhyliant)",
        "Джерело: сам пристрій, лише читання. Без ключів, паролів і адрес.",
        "",
        f"Модель: {report['name']}",
        f"Пам’ять Linux: {report['linuxRamKb'] // 1024} МБ",
        f"Ядер процесора: {report['cores']}",
        f"Кодувальник H.264: {h264}",
        f"Камери: {cameras}",
        f"Мікрофон: {'є' if can['sound'] else 'не знайдено'}",
        f"Послідовні порти: {', '.join(can['serial']) or 'не знайдено'}",
        report["refusal"],
    ]
    for name, body in report["sections"].items():
        lines += ["", f"== {TITLES[name]} ==", body]
    return "\n".join(lines) + "\n"


def text(report: dict) -> str:
    if report["device"] == device_models.RASPBERRY_PI:
        return _pi_text(report)
    unknown = "не вдалося дізнатися"
    source = "копія флешки з програматора" if report["from"] == "dump" else "камера, лише читання"
    lines = [
        "Звіт про камеру (FPV Uhyliant)",
        f"Джерело: {source}. Без ключів, паролів і адрес.",
        "",
        f"Чип: {report['chip'].upper() or unknown}"
        + (f" (камера каже: {report['chipSaid']})" if report["chipSaid"] else ""),
        f"Сімейство: {report['family'] or 'у каталозі станції немає'}",
        f"Сенсор: {', '.join(s.upper() for s in report['sensors']) or unknown}",
        f"Флеш: {report['flashMb']} МБ" if report["flashMb"] else f"Флеш: {unknown}",
    ]
    if report["from"] == "camera":
        ram = f"{report['linuxRamKb'] // 1024} МБ (уся пам’ять плати більша: частину забирає відео)"
        lines.append(f"Пам’ять Linux: {ram if report['linuxRamKb'] else unknown}")
        lines.append(f"Ядер процесора: {report['cores'] or unknown}")
    lines.append("Прошивка Uhiles: " + (report["refusal"] or "ця модель підтримується."))
    if report["from"] == "dump":
        lines += ["", "== На флешці =="]
        at = report["envAt"]
        lines.append(f"{at:#010x} налаштування U-Boot" if at >= 0 else "налаштування U-Boot не знайдено")
        lines += [f"{at:#010x} {what}" for at, what in report["parts"]]
    lines += ["", "== U-Boot =="]
    lines += [f"{k}={v}" for k, v in report["env"].items()]
    hidden = [k for k in report["envNames"] if k not in report["env"]]
    lines.append("Інші налаштування, лише назви: " + (", ".join(hidden) or "немає"))
    for name, body in report["sections"].items():
        lines += ["", f"== {TITLES[name]} ==", body]
    return "\n".join(lines) + "\n"
