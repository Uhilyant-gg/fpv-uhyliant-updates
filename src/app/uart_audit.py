"""Read-only audit of the camera's serial ports: what is wired where, before any control work.

No RC frames are ever sent here. The ports are looked at as the automatic search does (fc_link.survey): every
port listened to first without writing, then only the quiet ones asked the short MSP "which controller are you?"
at each speed; a port with anything streaming never gets another speed. That write is a plain MSP request, never
a control command.

The report answers the two questions the owner asked: how many UARTs the camera has, and which of
them is telemetry/OSD and which looks like the RC input for CRSF control.
"""

from __future__ import annotations

import time

from fc_link import AUTO_BAUDS, parse_ports, survey

INFO_COMMAND = (
    "echo MODEL:$(cat /proc/device-tree/model 2>/dev/null); "
    "echo ARCH:$(uname -m); "
    "echo MEM:$(free -m 2>/dev/null | awk 'NR==2{print $2 \"MB total, \" $4 \"MB free\"}'); "
    "echo KERNEL:$(uname -r); "
    "echo PORTS:; ls /dev/ttyAMA* /dev/ttyS* 2>/dev/null; echo ---; "
    "echo CMDLINE:; cat /proc/cmdline"
)

PRIORITY = {"CRSF": 3, "MAVLink": 2, "MSP": 1}
ROLE = {
    "CRSF": "схоже на RC-вхід (керування CRSF)",
    "MAVLink": "телеметрія ArduPilot/PX4",
    "MSP": "телеметрія/OSD MSP",
}


def parse_info(text: str) -> dict:
    """Model, architecture, memory, kernel and serial ports from one camera command."""
    model = arch = memory = kernel = ""
    raw_ports: list[str] = []
    cmdline = ""
    section = ""
    for line in str(text or "").splitlines():
        if line.startswith("MODEL:"):
            model = line[6:].strip()
        elif line.startswith("ARCH:"):
            arch = line[5:].strip()
        elif line.startswith("MEM:"):
            memory = line[4:].strip()
        elif line.startswith("KERNEL:"):
            kernel = line[7:].strip()
        elif line.strip() == "PORTS:":
            section = "ports"
        elif line.strip().startswith("CMDLINE:"):
            section = "cmdline"
            cmdline += line.strip()[len("CMDLINE:") :].strip()
        elif line.strip() == "---":
            section = ""
        elif section == "ports":
            raw_ports.extend(line.split())
        elif section == "cmdline":
            cmdline += line.strip()
    # The camera's own console port is never a flight-controller port.
    ports = parse_ports("\n".join(raw_ports) + "\n---\n" + cmdline)
    if not ports:
        ports = parse_ports(text)
    return {"model": model, "arch": arch, "memory": memory, "kernel": kernel, "ports": ports, "cmdline": cmdline}


def _row(port: str, survey_row: dict) -> dict:
    found = survey_row.get("found") or {}
    return {
        "port": port,
        "baud": found.get("baud", 0),
        "protocol": found.get("protocol", ""),
        "detail": found.get("detail", ""),
        "denied": survey_row.get("kind") == "denied",
        "stream": survey_row.get("kind") == "stream",
    }


def audit(session, ports=None, bauds=AUTO_BAUDS, pause=time.sleep, avoid=()) -> dict:
    """One row per port: its protocol at the speed that answers, an unknown stream, or silence."""
    info = parse_info(session.run(INFO_COMMAND)[1])
    if ports is None:
        ports = info["ports"]
    result = survey(session, ports, bauds, pause=pause, avoid=avoid, first_only=False)
    rows = [_row(port, row) for port, row in result["rows"].items()]
    return {
        "info": info,
        "rows": rows,
        "verdict": verdict(rows),
        "text": report_text(info, rows),
        "hung": result["hung"],
    }


def verdict(rows: list[dict]) -> dict:
    found = {row["protocol"] for row in rows if row["protocol"]}
    control = "CRSF" in found
    telemetry = bool(found & {"MAVLink", "MSP"})
    if control and telemetry:
        text = "Знайдено два UART: телеметрія/OSD і RC-вхід для керування (CRSF)."
    elif control:
        text = "Знайдено RC-вхід (CRSF); телеметрію/OSD не чути."
    elif telemetry:
        text = "Знайдено телеметрію/OSD; окремого RC-входу (CRSF) не чути."
    elif any(row.get("stream") for row in rows):
        text = "Є потік на іншій швидкості: задайте швидкість польотника вручну."
    elif any(not row["denied"] for row in rows):
        text = "На портах тихо: перевірте живлення польотника й дроти UART."
    else:
        text = "Порти камери недоступні: не вдалося відкрити жоден UART."
    return {"control": control, "telemetry": telemetry, "text": text}


def report_text(info: dict, rows: list[dict]) -> str:
    lines = []
    if info.get("model") or info.get("arch"):
        lines.append(f"Камера: {info.get('model') or 'модель невідома'} · {info.get('arch') or '?'}")
    if info.get("memory") or info.get("kernel"):
        lines.append(f"Пам’ять: {info.get('memory') or '?'} · ядро {info.get('kernel') or '?'}")
    for row in rows:
        port = row["port"].replace("/dev/", "")
        if row["denied"]:
            lines.append(f"{port}: немає доступу (порт зайнятий або відсутній)")
        elif row["protocol"]:
            detail = f" ({row['detail']})" if row["detail"] else ""
            lines.append(f"{port}: {row['protocol']}{detail}, {row['baud']} · {ROLE.get(row['protocol'], '')}")
        elif row.get("stream"):
            lines.append(f"{port}: невідомий потік (інша швидкість?) — швидкість не змінюю")
        else:
            lines.append(f"{port}: тиша")
    result = verdict(rows)
    lines.append(result["text"])
    return "\n".join(lines)
