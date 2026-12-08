"""How the station reaches a camera: connection types, saved addresses and status texts.

Pure helpers shared by the runtime and its tests. The cloud type exists in the
list so the pilot sees it, but it stays unavailable until a server is configured.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

# The order and the names follow the owner's choice (2026-12-04, option 3 after the R2 Defense manual's «routes»):
# from the shortest way to the longest, each named by what it is.
TYPES = ("local", "starlink", "static", "cloud")
LABELS = {
    "local": "Локальна мережа",
    "starlink": "Адреса камери",
    "static": "Адреса станції",
    "cloud": "Через ZeroTier",
}
# When each one works (the tooltip on the card).
HINTS = {
    "local": "Камера і станція в одній мережі (той самий Wi-Fi чи роутер). Найменша затримка.",
    "starlink": "Камера має свою адресу в інтернеті (IPv6, напр. через Starlink) — станція підключається до неї.",
    "static": "ПК має білу адресу в інтернеті — камера сама надсилає відео на станцію.",
    "cloud": "Працює майже завжди, коли є інтернет; трохи більша затримка. Запасний варіант.",
}
ADDRESS_TYPES = ("static", "starlink")
DEFAULT_VIDEO_PORT = 554
FACT_KEYS = (
    "ztInstalled",
    "ztNode",
    "ztNetwork",
    "ipv6",
    "flashMb",
    "freeKb",
    "firmware",
    "variant",
    "version",
    "video",  # the camera's own video settings (camera_inspect.parse_video): a small dict
    "ircutPins",  # the IR-cut filter's pins from the official firmware (kept for our firmware)
)

_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


def is_ipv4(value: Any) -> bool:
    try:
        ipaddress.IPv4Address(str(value or "").strip())
    except ValueError:
        return False
    return True


def validate_address(kind: str, value: Any) -> str:
    """Return the normalized address for ``kind`` or raise ValueError."""
    text = str(value or "").strip().strip("[]")
    if kind == "starlink":
        try:
            address = ipaddress.IPv6Address(text)
        except ValueError:
            raise ValueError("address-invalid") from None
        if address.is_unspecified or address.is_loopback or address.is_multicast:
            raise ValueError("address-invalid")
        return str(address)
    if kind == "static":
        try:
            address = ipaddress.IPv4Address(text)
        except ValueError:
            if _HOSTNAME.match(text) and not text.replace(".", "").isdigit():
                return text.lower()
            raise ValueError("address-invalid") from None
        if address.is_unspecified or address.is_loopback or address.is_multicast:
            raise ValueError("address-invalid")
        return str(address)
    raise ValueError("address-invalid")


def status_entry(state: str, latency_ms: int | None = None, label: str | None = None) -> dict[str, Any]:
    labels = {
        "available": f"{latency_ms} мс" if latency_ms is not None else "доступно",
        "unavailable": "недоступно",
        "checking": "перевірка…",
        "unconfigured": "вказати адресу",
        "unsupported": "немає сервера",
    }
    return {"state": state, "latencyMs": latency_ms, "label": label or labels[state]}


def can_fly(selected: str, statuses: Mapping[str, Mapping[str, Any]]) -> bool:
    return bool(selected) and statuses.get(selected, {}).get("state") == "available"


def url_host(host: str) -> str:
    """IPv6 literals need brackets inside a URL."""
    try:
        return f"[{host}]" if isinstance(ipaddress.ip_address(host), ipaddress.IPv6Address) else host
    except ValueError:
        return host


def _fact(value):
    """A saved fact as it may come back: a plain value, a list, or a dict of plain values (the video)."""
    if isinstance(value, (str, int, float, bool, list)):
        return value
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items() if isinstance(v, (str, int, float, bool))}
    return None


class ConnectionStore:
    """Per-camera addresses: {device_id: {"static": "...", "starlink": "..."}}."""

    def __init__(self, path: Path | str):
        self.path = Path(path)

    def load(self) -> dict[str, dict[str, str]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        result: dict[str, dict[str, str]] = {}
        if not isinstance(raw, dict):
            return result
        for device_id, addresses in raw.items():
            if not isinstance(addresses, dict):
                continue
            clean = {}
            for kind in ADDRESS_TYPES:
                try:
                    clean[kind] = validate_address(kind, addresses.get(kind))
                except ValueError:
                    continue
            port = addresses.get("pushPort")
            if isinstance(port, int) and not isinstance(port, bool) and 1024 <= port <= 65535:
                clean["pushPort"] = port
            if addresses.get("pushCodec") in ("h264", "h265"):
                clean["pushCodec"] = addresses["pushCodec"]
            payload = addresses.get("pushPayload")
            if isinstance(payload, int) and not isinstance(payload, bool) and 96 <= payload <= 127:
                clean["pushPayload"] = payload
            if isinstance(addresses.get("pushConfigured"), str) and addresses["pushConfigured"].startswith("udp://"):
                clean["pushConfigured"] = addresses["pushConfigured"]
            for key in ("ztSource", "starlinkSource"):
                # "group": set from the group server (ConnectionsRuntime.apply_links).
                if addresses.get(key) in ("camera", "manual", "group"):
                    clean[key] = addresses[key]
            if addresses.get("staticSource") in ("station", "manual"):
                clean["staticSource"] = addresses["staticSource"]
            if addresses.get("ours") is True:
                clean["ours"] = True  # our firmware, remembered while it is prepared again (ConnectionsRuntime._ours)
            if addresses.get("chosen") in TYPES:  # the connection the pilot chose (kept across restarts)
                clean["chosen"] = addresses["chosen"]
            if is_ipv4(addresses.get("lanIp")):
                clean["lanIp"] = str(addresses["lanIp"]).strip()
            facts = addresses.get("facts")
            if isinstance(facts, dict):
                clean["facts"] = {k: _fact(v) for k, v in facts.items() if k in FACT_KEYS and _fact(v) is not None}
            try:
                from zerotier_local import validate_network_id, validate_node_id

                network, node = (
                    validate_network_id(addresses.get("ztNetwork")),
                    validate_node_id(addresses.get("ztNode")),
                )
                clean.update(ztNetwork=network, ztNode=node)
            except ValueError:
                pass
            if clean:
                result[str(device_id)] = clean
        return result

    def save(self, data: Mapping[str, Mapping[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)
