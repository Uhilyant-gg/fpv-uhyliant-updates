"""«Зв’язок» → «Мережа ПК»: which networks of this PC are up, and which one reaches the camera.

Owner, 2.0.43 tests: the old line had no source of data («невідомо» always) and its «Виправити»
rebuilt the whole diagnostics on the GUI thread (a `route print` each time), so the video stalled.
Here the PC's adapters are read in a background thread every few seconds; the GUI only reads the
last result. «Виправити» is offered only when it can help: no adapter reaches the camera → look for
it again (the station's own search, also in the background).
"""

from __future__ import annotations

import ipaddress
import re
import socket
import threading

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

REFRESH_MS = 5000
# Adapters that are never the way to a camera. «lo» only as the whole name (Linux' lo, lo0): as a prefix it also hid
# Windows' «Local Area Connection» / «Local Network», and «Мережа ПК» said there is no network (audit 2.1.48, U12).
SKIP_PREFIXES = ("loopback", "vEthernet", "docker", "br-", "veth", "virbr")
SKIP_NAMES = re.compile(r"lo\d*", re.IGNORECASE)
# Wi-Fi by the adapter's name in the Windows languages that do not call it «Wi-Fi» / «WLAN».
WIFI_WORDS = (
    "wi-fi",
    "wifi",
    "wlan",
    "wireless",
    "бездрот",
    "беспровод",
    "безжич",
    "drahtlos",
    "sans fil",
    "inalámbric",
)


def skipped(name: str) -> bool:
    return bool(SKIP_NAMES.fullmatch(name)) or name.lower().startswith(tuple(p.lower() for p in SKIP_PREFIXES))


def read_adapters():
    """[{name, address, network, speedMbps, wifi}] of the adapters that are up and have an IPv4."""
    try:
        import psutil
    except ImportError:  # pragma: no cover - psutil is a declared dependency
        return []
    try:
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
    except OSError:
        return []
    out = []
    for name, items in addrs.items():
        stat = stats.get(name)
        if stat is None or not stat.isup or skipped(name):
            continue
        for item in items:
            if getattr(item, "family", None) != socket.AF_INET:
                continue
            address = str(item.address or "")
            mask = str(item.netmask or "255.255.255.0")
            try:
                ip = ipaddress.ip_address(address)
                network = ipaddress.ip_network(f"{address}/{mask}", strict=False)
            except ValueError:
                continue
            if ip.is_loopback or ip.is_link_local:
                continue
            lowered = name.lower()
            out.append(
                {
                    "name": name,
                    "address": address,
                    "network": str(network),
                    "speedMbps": int(stat.speed or 0),
                    "wifi": any(k in lowered for k in WIFI_WORDS),
                }
            )
    return out


def gone_words(item):
    """The PC's own network that reached the camera is gone (owner, 2026-12-05, ★1): said as it is."""
    if item.get("wifi"):
        return f"Wi-Fi ПК відключився (був {item['address']})"
    return f"кабель від’єднано або мережу вимкнено: {item['name']} (був {item['address']})"


def describe(adapters, camera_host="", reached=None):
    """The «Мережа ПК» line: {state, text, detail, fix, reaching} from the adapters and the camera's address.
    ``reached``: the adapter that reached the camera at the last look — gone now = the PC lost that network."""
    if reached and not any(a["name"] == reached["name"] for a in adapters or []):
        return {
            "state": "problem",
            "text": gone_words(reached),
            "detail": "Під’єднайте кабель або Wi-Fi знову: відео продовжиться само.",
            "fix": False,
            "reaching": reached,
        }
    if not adapters:
        return {
            "state": "problem",
            "text": "немає жодної підключеної мережі",
            "detail": "Під’єднайте кабель або Wi-Fi.",
            "fix": False,
        }
    reaching = None
    camera = None
    try:
        camera = ipaddress.ip_address(camera_host) if camera_host else None
    except ValueError:
        camera = None
    if camera is not None:
        for item in adapters:
            if camera in ipaddress.ip_network(item["network"]):
                reaching = item
                break

    def label(item):
        kind = "Wi-Fi" if item["wifi"] else item["name"]
        speed = f" · {item['speedMbps']} Мбіт/с" if item["speedMbps"] > 0 else ""
        return f"{kind} {item['address']}{speed}"

    parts = [label(x) for x in adapters[:3]] + ([f"ще {len(adapters) - 3}"] if len(adapters) > 3 else [])
    if camera is None:
        return {"state": "ready", "text": "; ".join(parts), "detail": "", "fix": False}
    if reaching is not None:
        return {
            "state": "ready",
            "text": f"до камери через {label(reaching)}",
            "detail": "Усі мережі ПК: " + "; ".join(parts),
            "fix": False,
            "reaching": {k: reaching[k] for k in ("name", "address", "wifi")},
        }
    # The camera is in another network: fine through WireGuard or a router, but then no local line reaches it.
    return {
        "state": "attention",
        "text": "камера не в мережі цього ПК (" + "; ".join(parts) + ")",
        "detail": "Нормально, якщо зв’язок іде через інтернет або WireGuard.",
        "fix": True,
    }


class PcNetwork(QObject):
    changed = Signal()
    _ready = Signal(object)

    def __init__(self, camera_host=lambda: "", rediscover=None, reader=read_adapters, interval_ms=REFRESH_MS):
        super().__init__()
        self._camera_host = camera_host
        self._rediscover = rediscover
        self._reader = reader
        self._state = {"state": "unknown", "text": "перевіряю…", "detail": "", "fix": False}
        self._reached, self._reached_for = None, ""
        self._busy = False
        self._ready.connect(self._take)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.refresh)

    @Slot(bool)
    def setActive(self, active):
        if active and not self._timer.isActive():
            self._timer.start()
            self.refresh()
        elif not active:
            self._timer.stop()

    @Slot()
    def refresh(self):
        if self._busy:
            return
        self._busy = True
        host = str(self._camera_host() or "")
        # The adapter that reached this camera last time; forgotten when the camera changes.
        reached = self._reached if self._reached_for == host else None

        def work():
            try:
                result = describe(self._reader(), host, reached)
            except Exception:  # noqa: BLE001 - never let a reading error kill the thread silently
                result = {"state": "unknown", "text": "не вдалося прочитати", "detail": "", "fix": False}
            self._ready.emit(result)

        threading.Thread(target=work, name="pc-network", daemon=True).start()

    def _take(self, result):
        self._busy = False
        host = str(self._camera_host() or "")
        if result.get("reaching"):
            self._reached, self._reached_for = result["reaching"], host
        elif self._reached_for != host:
            self._reached, self._reached_for = None, ""
        result = {k: v for k, v in result.items() if k != "reaching"}
        if result != self._state:
            self._state = result
            self.changed.emit()

    @Slot()
    def fix(self):
        """Look for the camera again (the station's own search runs in the background)."""
        if self._state.get("fix") and self._rediscover is not None:
            self._rediscover()
        self.refresh()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return dict(self._state)
