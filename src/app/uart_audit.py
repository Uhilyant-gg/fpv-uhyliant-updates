"""Read-only audit of the camera's serial ports: what is wired where, before any control work.

No RC frames are ever sent here. On each port and speed the station listens and, once in the
middle, asks the flight controller the same short "which controller are you?" question the normal
auto-detection already asks. That write is a plain MSP request, never a control command.

The report answers the two questions the owner asked: how many UARTs the camera has, and which of
them is telemetry/OSD and which looks like the RC input for CRSF control.
"""

from __future__ import annotations

import time

from fc_link import AUTO_BAUDS, BAUDS, FLOW_BYTES, PROBE_PAUSE_S, identify, parse_hex, parse_ports, sample_command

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


def _row(port: str, baud: int, found: dict | None, denied: bool) -> dict:
    return {
        "port": port,
        "baud": baud,
        "protocol": (found or {}).get("protocol", ""),
        "detail": (found or {}).get("detail", ""),
        "denied": denied,
    }


def audit(session, ports=None, bauds=AUTO_BAUDS, pause=time.sleep) -> dict:
    """One row per port: its protocol at the first speed that answers, or silence."""
    info = parse_info(session.run(INFO_COMMAND)[1])
    if ports is None:
        ports = info["ports"]
    rows = []
    for port in ports:
        best = None
        denied = True
        for baud in bauds:
            if rows or baud != bauds[0]:
                pause(PROBE_PAUSE_S)  # one try at a time, with a pause
            code, text = session.run(sample_command(port, baud))
            if code == 3:
                continue
            denied = False
            data = parse_hex(text)
            found = identify(data)
            if found and (best is None or PRIORITY.get(found["protocol"], 0) > PRIORITY.get(best["protocol"], 0)):
                best = _row(port, baud, found, False)
                break
            if baud == bauds[0] and len(data) >= FLOW_BYTES:
                break  # a stream at the first speed: never another speed under it (fc_link.detect)
        rows.append(best or _row(port, 0, None, denied))
    return {"info": info, "rows": rows, "verdict": verdict(rows), "text": report_text(info, rows)}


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
        else:
            lines.append(f"{port}: тиша")
    result = verdict(rows)
    lines.append(result["text"])
    return "\n".join(lines)
