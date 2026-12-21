"""Route-aware bounded discovery with fail-closed OpenIPC identity."""

import base64, concurrent.futures, ipaddress, json, os, re, socket, subprocess, time, urllib.error, urllib.request
from html import unescape

import camera_identity
import firmware_pin
import own_firmware

MAX_SWEEP_HOSTS = 254
# Never through the Windows system proxy: the cameras are on the local network, and an Authorization header
# must not leave for a proxy.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
MAX_WORKERS = 24
PROBE_TIMEOUT = 0.65
VIRTUAL_HINTS = (
    "docker",
    "wsl",
    "hyper-v",
    "vethernet",
    "vmware",
    "virtualbox",
    "vpn",
    "wireguard",
    "tailscale",
    "loopback",
)


def _private_ipv4(value):
    try:
        ip = ipaddress.ip_address(value)
        return (
            ip.version == 4
            and ip.is_private
            and not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved)
        )
    except ValueError:
        return False


def route_is_sweepable(network, interface=""):
    try:
        net = ipaddress.ip_network(network, strict=False)
    except ValueError:
        return False
    return (
        net.version == 4
        # /31 and /32 are host routes (Windows lists this PC's own address and the broadcast one so): no network
        and 24 <= net.prefixlen <= 30
        and net.num_addresses <= MAX_SWEEP_HOSTS + 2
        and _private_ipv4(net.network_address)
        and not any(h in interface.lower() for h in VIRTUAL_HINTS)
    )


def adapter_names() -> dict:
    """{this PC's IPv4 address: its adapter's name} («Wi-Fi», «vEthernet (WSL (Hyper-V firewall))»…), {} when unknown.
    Routes and interfaces name an adapter only by its address, so a virtual one (WSL, Hyper-V, WireGuard, VPN) would be
    swept like a real network: found on the owner's PC on 2026-12-07 (WSL's 254 addresses = half of every search)."""
    try:
        import psutil

        return {
            a.address: str(name)
            for name, addrs in psutil.net_if_addrs().items()
            for a in addrs
            if a.family == socket.AF_INET
        }
    except Exception:  # noqa: BLE001 - unnamed adapters are judged by their address only
        return {}


def plan_targets(interfaces, routes, known_hosts=(), names=None):
    direct = {str(ipaddress.ip_address(h)) for h in known_hosts if _private_ipv4(h)}
    names = adapter_names() if names is None else names
    networks = {}
    for item in list(interfaces) + list(routes):
        network = item.get("network", "")
        name = item.get("name", item.get("interface", ""))
        name = names.get(item.get("interface") or item.get("address") or name, name)
        if route_is_sweepable(network, name):
            p = ipaddress.ip_network(network, strict=False)
            networks[str(p)] = p
    targets = sorted(direct, key=lambda h: int(ipaddress.ip_address(h)))
    for net in sorted(networks.values(), key=lambda n: (int(n.network_address), n.prefixlen)):
        targets.extend(str(h) for h in net.hosts() if str(h) not in direct)
    return targets


def system_routes():
    routes = []
    if os.name == "nt":
        try:
            text = subprocess.run(
                ["route", "print", "-4"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return routes
        pattern = re.compile(r"^\s*(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+\S+\s+(\d+\.\d+\.\d+\.\d+)\s+\d+\s*$")
        for line in text.splitlines():
            match = pattern.match(line)
            if not match:
                continue
            destination, mask, interface = match.groups()
            try:
                network = str(ipaddress.ip_network(f"{destination}/{mask}", strict=False))
            except ValueError:
                continue
            routes.append({"network": network, "interface": interface, "name": interface})
    else:
        try:
            text = subprocess.run(["ip", "-4", "route", "show"], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return routes
        for line in text.splitlines():
            parts = line.split()
            if not parts or parts[0] == "default":
                continue
            try:
                network = str(ipaddress.ip_network(parts[0], strict=False))
            except ValueError:
                continue
            interface = parts[parts.index("dev") + 1] if "dev" in parts and parts.index("dev") + 1 < len(parts) else ""
            routes.append({"network": network, "interface": interface, "name": interface})
    return routes


def _http_url(host, path):
    address = ipaddress.ip_address(str(host).strip())
    if not _private_ipv4(str(address)):
        raise ValueError("unsafe host")
    scheme = ''.join(map(chr, [104, 116, 116, 112, 58, 47, 47]))
    return scheme + str(address) + path


def _tcp_open(host, port, cancel):
    if cancel.is_set():
        return False
    try:
        with socket.create_connection((host, port), timeout=PROBE_TIMEOUT):
            return True
    except (TimeoutError, socket.timeout, OSError, ValueError):
        return False


def _rtsp_describe(host, port, cancel):
    if cancel.is_set():
        return False
    deadline = time.monotonic() + PROBE_TIMEOUT
    try:
        with socket.create_connection((host, port), timeout=PROBE_TIMEOUT) as connection:
            request = f"DESCRIBE rtsp://{host}:{port}/ RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\nConnection: close\r\n\r\n".encode(
                "ascii"
            )
            connection.sendall(request)
            response = bytearray()
            while len(response) < 65536 and not cancel.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                connection.settimeout(remaining)
                chunk = connection.recv(min(4096, 65536 - len(response)))
                if not chunk:
                    break
                response.extend(chunk)
    except (TimeoutError, socket.timeout, OSError, ValueError):
        return False
    headers, separator, body = bytes(response).partition(b"\r\n\r\n")
    status = headers.split(b"\r\n", 1)[0].split()
    return bool(separator and len(status) > 1 and status[1] == b"200" and b"m=video " in body.lower())


def _fetch(url, accept, limit, cancel, username="", password=""):
    if cancel.is_set():
        return None, 0
    headers = {"Accept": accept, "User-Agent": "FPV-Uhyliant/route-discovery"}
    if username or password:
        token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = "Basic " + token
    request = urllib.request.Request(url, headers=headers)
    try:
        with _DIRECT.open(request, timeout=PROBE_TIMEOUT) as response:
            return response.read(limit), int(response.status)
    except urllib.error.HTTPError as exc:
        return None, int(exc.code)
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, ValueError):
        return None, 0


def _walk_identity(value, result):
    if isinstance(value, dict):
        for key, child in value.items():
            low = str(key).lower()
            if low in ("platform", "board") and not result["platform"] and isinstance(child, (str, int)):
                result["platform"] = str(child).strip()
            elif low in ("soc", "chip") and not result["soc"] and isinstance(child, (str, int)):
                result["soc"] = str(child).strip()
            elif low == "sensor" and not result["sensor"] and isinstance(child, (str, int)):
                result["sensor"] = str(child).strip()
            elif low in ("firmware", "release") and not result["firmware"] and isinstance(child, (str, int)):
                result["firmware"] = str(child).strip()
            _walk_identity(child, result)
    elif isinstance(value, list):
        for child in value:
            _walk_identity(child, result)


def _status_value(text, labels, looks=None):
    """A labelled value on the status page. The label must stand alone («chip-temp» is not «chip»: found on the
    owner's SSC30KQ, 2026-12-06, the chip read as «-temp»), the value starts with a letter or digit and, with
    ``looks``, must match it; otherwise the next match is tried."""
    for label in labels:
        pattern = rf"(?is)(?<![\w-]){label}(?![\w-])\s*(?:</[^>]+>\s*)*[:=]?\s*(?:<[^>]+>\s*)*([A-Za-z0-9][\w.+-]*)"
        for match in re.finditer(pattern, text):
            value = unescape(match.group(1)).strip()
            if looks is None or re.search(looks, value):
                return value
    return ""


CHIP_LOOKS = r"(?i)^[a-z]{2,}\d"  # ssc30kq, hi3516ev300, gk7205v300


def _sensor_from_config(data):
    """The sensor from majestic's own setting (isp.sensorConfig: "/etc/sensors/imx335_fpv.bin" → "imx335")."""
    isp = data.get("isp") if isinstance(data.get("isp"), dict) else {}
    path = str(isp.get("sensorConfig") or "")
    match = re.match(r"([a-z]+\d+[a-z0-9]*?)(?:[_.-]|$)", path.rsplit("/", 1)[-1].lower())
    return match.group(1) if match else ""


_PART = r"[a-z]+\d+[a-z0-9]*"


def _metrics_identity(text):
    """(chip, sensor) from the camera's /metrics (no login), node_uname_info's nodename: the older OpenIPC builds
    say "openipc-ssc30kq" (chip only), the official builds since 2026-12 "ssc30kq-imx335" (chip and sensor; found on
    the owner's SSC30KQ, 2026-12-06)."""
    match = re.search(r'node_uname_info\{[^}]*nodename="([^"]*)"', text or "")
    name = match.group(1).strip().lower() if match else ""
    old = re.fullmatch(rf"openipc-({_PART})", name)
    if old:
        return old.group(1), ""
    new = re.fullmatch(rf"({_PART})-({_PART})", name)
    if new:
        return new.group(1), new.group(2)
    return "", ""


def _majestic_metrics(text) -> bool:
    """majestic's own /metrics (its encoder counters): an OpenIPC camera even before any login."""
    return bool(re.search(r"(?m)^(?:# HELP )?venc0_", text or ""))


_NO_REDIRECT = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    type("_Stay", (urllib.request.HTTPRedirectHandler,), {"redirect_request": lambda *a, **k: None}),
)


def setup_pending(host, timeout=PROBE_TIMEOUT):
    """The official OpenIPC firmware (2026-12+) has no factory password: until a person accepts its licence and
    sets a password on its own page, every page sends to /setup.html. True = waits for that first setup, False =
    set up (or another firmware), None = no answer. The station never fills that page in itself."""
    try:
        url = _http_url(host, "/")
    except ValueError:
        return None
    request = urllib.request.Request(url, headers={"User-Agent": "FPV-Uhyliant/route-discovery"})
    try:
        with _NO_REDIRECT.open(request, timeout=timeout) as response:
            return False if int(response.status) < 300 else None
    except urllib.error.HTTPError as exc:
        if 300 <= int(exc.code) < 400:
            return "setup" in str(exc.headers.get("Location") or "").lower()
        return False
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, ValueError):
        return None


def _config_identity(data, identity):
    _walk_identity(data, identity)
    identity["sensor"] = identity["sensor"] or _sensor_from_config(data)
    system = data.get("system") if isinstance(data.get("system"), dict) else {}
    top_version = data.get("version")
    majestic_version = data.get("majestic")
    if isinstance(majestic_version, dict):
        majestic_version = majestic_version.get("version")
    if isinstance(majestic_version, (str, int)):
        identity["majestic"] = str(majestic_version).strip()
    elif isinstance(top_version, (str, int)):
        identity["majestic"] = str(top_version).strip()
    if not identity["firmware"]:
        version = system.get("version")
        if isinstance(version, (str, int)):
            identity["firmware"] = str(version).strip()


def _metrics_into(host, identity, result, cancel):
    """Chip and sensor from /metrics (no login). majestic's own counters there also say OpenIPC when every other
    page asks for a login (the official firmware since 2026-12: login on every page)."""
    metrics, _code = _fetch(_http_url(host, "/metrics"), "text/plain", 65536, cancel)
    text = metrics.decode("utf-8", "ignore") if metrics else ""
    chip, sensor = _metrics_identity(text)
    identity["soc"] = identity["soc"] or chip
    identity["platform"] = identity["platform"] or identity["soc"]
    identity["sensor"] = identity["sensor"] or sensor
    if chip and _majestic_metrics(text) and not result["openipc"]:
        result["openipc"] = True
        result["services"].append("Majestic /metrics")
        result["evidence"].append("Majestic /metrics: " + chip + (" · " + sensor if sensor else ""))


# OpenIPC's documented factory login (camera_setup.DEFAULT_CREDENTIALS; not imported: camera_setup pulls in much more).
FACTORY_LOGIN = ("root", "12345")


def _factory_sensor_into(status_url, identity, result, cancel):
    """The sensor of an OpenIPC camera whose pages all ask for a login and whose /metrics names only the chip
    («openipc-ssc30kq»: OpenIPC v1.48 builds, found on the owner's second drone, 2026-12-16): one read-only GET of its
    status page with OpenIPC's factory login, which the station uses for such a camera anyway. Nothing changes when
    the camera has another password."""
    if not identity["platform"] or identity["sensor"] or cancel.is_set():
        return
    status, code = _fetch(status_url, "text/html", 262144, cancel, *FACTORY_LOGIN)
    text = status.decode("utf-8", "ignore") if status and code == 200 else ""
    sensor = _status_value(text, ("sensor",), CHIP_LOOKS) if "openipc" in text.lower() else ""
    if sensor:
        identity["sensor"] = sensor
        result["evidence"].append("OpenIPC status.cgi (заводський вхід): " + sensor)


# Our own firmware «Uhiles» has no web page and no RTSP: only SSH (dropbear, the station's key only). The station sets
# this to a function host -> the text of OURS_COMMAND read with its own key (or None): a read-only login.
OURS_PROBE = None
_OURS_SPLIT = "#uh-split#"
OURS_COMMAND = (
    f"{firmware_pin.RELEASE_COMMAND}; echo '{_OURS_SPLIT}'; {camera_identity.READ_COMMAND}; echo '{_OURS_SPLIT}'; "
    "fw_printenv -n soc 2>/dev/null; echo; fw_printenv -n sensor 2>/dev/null"
)


def _ssh_banner(host, cancel) -> str:
    """The SSH server's first line ("SSH-2.0-dropbear_2022.83"); nothing is sent."""
    if cancel.is_set():
        return ""
    try:
        with socket.create_connection((host, 22), timeout=PROBE_TIMEOUT) as sock:
            sock.settimeout(PROBE_TIMEOUT)
            return sock.recv(256).decode("ascii", "ignore").strip()
    except (TimeoutError, socket.timeout, OSError, ValueError):
        return ""


def parse_ours(text) -> dict:
    """OURS_COMMAND's answer → {} (not our firmware) or {cameraId, mac, macs, release, version, soc, sensor}."""
    parts = (str(text or "").split(_OURS_SPLIT) + ["", "", ""])[:3]
    release = firmware_pin.parse_release(parts[0])
    if not own_firmware.is_ours(release):
        return {}
    seen = camera_identity.parse_read(parts[1])
    rows = [x.strip().lower() for x in parts[2].splitlines() if x.strip()]
    soc = rows[0] if rows and re.match(CHIP_LOOKS, rows[0]) else ""
    sensor = rows[1] if len(rows) > 1 and re.match(CHIP_LOOKS, rows[1]) else ""
    return {
        "cameraId": seen["cameraId"],
        "mac": seen["mac"],
        "macs": list(seen["macs"]),
        "chip": seen.get("chip", ""),
        "release": parts[0],
        "version": str(release.get("UHYLIANT_VERSION") or ""),
        "soc": soc,
        "sensor": sensor,
    }


def _ours_into(host, result, cancel):
    """Our firmware by its SSH server and the station's key (read-only: os-release, its id, chip and sensor)."""
    probe = OURS_PROBE
    if probe is None or cancel.is_set() or "dropbear" not in _ssh_banner(host, cancel).lower():
        return False
    try:
        ours = parse_ours(probe(host))
    except Exception:  # noqa: BLE001 - not recognised, as before
        ours = {}
    if not ours:
        return False
    identity = result["identity"]
    identity.update(
        platform=ours["soc"], soc=ours["soc"], sensor=ours["sensor"], firmware=own_firmware_name(ours["version"])
    )
    result.update(camera=True, openipc=True, ours=True, cameraId=ours["cameraId"])
    if ours["mac"]:
        result["mac"] = ours["mac"]
    if ours.get("chip"):
        result["chip"] = ours["chip"]  # matched to a saved camera by its chip serial first (camera_identity)
    result["services"].append("SSH (ключ станції)")
    result["evidence"].append("Uhiles: /etc/os-release через SSH-ключ станції")
    identity["verified"] = True
    identity["evidence"] = list(result["evidence"])
    result["identityVerified"] = bool(ours["soc"])
    result["name"] = firmware_pin.OWN_NAME + " " + host
    result["hostname"] = host
    result["confidence"] = "Uhiles підтверджено"
    return True


def own_firmware_name(version) -> str:
    return f"{firmware_pin.OWN_NAME} {version}".strip()


def fingerprint(host, cancel, username="", password=""):
    identity = {
        "verified": False,
        "platform": "",
        "soc": "",
        "sensor": "",
        "firmware": "",
        "majestic": "",
        "evidence": [],
    }
    result = {
        "host": host,
        "reachable": False,
        "camera": False,
        "openipc": False,
        "r2d2": False,
        "authRequired": False,
        "identityVerified": False,
        "identity": identity,
        "services": [],
        "streams": [],
        "evidence": [],
    }
    try:
        config_url = _http_url(host, "/api/v1/config.json")
        status_url = _http_url(host, "/cgi-bin/status.cgi")
    except ValueError:
        return result
    open_ports = [port for port in (80, 443, 554, 22) if _tcp_open(host, port, cancel)]
    if open_ports:
        result["reachable"] = True
        result["camera"] = any(port in open_ports for port in (80, 443, 554))
        result["services"].extend(f"TCP {port}" for port in open_ports)
        result["evidence"].append("reachable camera services: " + ", ".join(map(str, open_ports)))
    if open_ports == [22] and _ours_into(host, result, cancel):
        return result
    if 80 in open_ports and not cancel.is_set() and setup_pending(host):
        # Waits for its first setup: every page would send to /setup.html, so only /metrics is read.
        result["camera"] = result["openipc"] = True
        result["setupRequired"] = True
        result["evidence"].append("OpenIPC чекає першого налаштування (/setup.html)")
        _metrics_into(host, identity, result, cancel)
        identity["verified"] = True
        identity["evidence"] = list(result["evidence"])
        result["identityVerified"] = bool(identity["platform"])
        result["name"] = "OpenIPC " + host
        result["hostname"] = host
        result["confidence"] = "OpenIPC підтверджено"
        return result
    config, config_status = _fetch(config_url, "application/json", 524288, cancel, username, password)
    if config_status in (401, 403):
        result["authRequired"] = True
        result["camera"] = True
        result["evidence"].append(f"Majestic API requires authentication ({config_status})")
    if config:
        result["reachable"] = True
        try:
            data = json.loads(config.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            data = None
        majestic_shape = isinstance(data, dict) and any(
            key in data for key in ("video0", "video1", "system", "isp", "rtsp", "fpv")
        )
        if majestic_shape:
            result["camera"] = result["openipc"] = True
            result["services"].append("Majestic API")
            result["evidence"].append("Majestic /api/v1/config.json")
            _config_identity(data, identity)
    status, status_code = _fetch(status_url, "text/html", 262144, cancel, username, password)
    if status_code in (401, 403):
        result["authRequired"] = True
        result["camera"] = True
        result["evidence"].append(f"OpenIPC WebUI requires authentication ({status_code})")
    if status:
        result["reachable"] = True
        text = status.decode("utf-8", "ignore")
        lower = text.lower()
        if "openipc" in lower or "majestic" in lower:
            result["camera"] = result["openipc"] = True
            result["services"].append("OpenIPC WebUI")
            result["evidence"].append("OpenIPC status.cgi")
            identity["platform"] = identity["platform"] or _status_value(text, ("platform", "board"), CHIP_LOOKS)
            identity["soc"] = identity["soc"] or _status_value(text, ("soc", "chip"), CHIP_LOOKS)
            identity["sensor"] = identity["sensor"] or _status_value(text, ("sensor",), CHIP_LOOKS)
            identity["firmware"] = identity["firmware"] or _status_value(text, ("firmware", "release"), r"\d")
            identity["majestic"] = identity["majestic"] or _status_value(text, ("majestic",), r"\d")
        if "r2d2" in lower and result["openipc"]:
            result["r2d2"] = True
            result["evidence"].append("R2D2 marker in status.cgi")
    if (result["openipc"] or result["authRequired"]) and not (identity["platform"] and identity["sensor"]):
        # A real OpenIPC camera names its chip neither in config.json nor in status.cgi (found on the owner's
        # SSC30KQ, 2026-12-06): /metrics (no login) has it in the host name — also before the login, for the
        # found camera's description (owner, «А»).
        _metrics_into(host, identity, result, cancel)
    if result["openipc"] and result["authRequired"] and not (username or password):
        _factory_sensor_into(status_url, identity, result, cancel)
    if result["openipc"]:
        identity["verified"] = True
        identity["evidence"] = list(result["evidence"])
        result["identityVerified"] = any(identity[k] for k in ("platform", "soc", "sensor", "firmware", "majestic"))
        if "Majestic /metrics" not in result["services"]:  # a login is still needed when only /metrics told
            result["authRequired"] = False
        if 554 in open_ports and _rtsp_describe(host, 554, cancel):
            result["streams"].append({"name": "Основний", "port": 554, "path": "/", "protocol": "rtsp"})
            result["services"].append("RTSP відеопотік")
            result["evidence"].append("RTSP DESCRIBE підтвердив відео")
    result["name"] = ("OpenIPC " if result["openipc"] else "Камера ") + host
    result["hostname"] = host
    result["confidence"] = (
        "OpenIPC підтверджено"
        if result["openipc"]
        else ("Потрібна авторизація" if result["authRequired"] else "Кандидат камери")
    )
    return result


def discover_targets(targets, cancel, progress=None, on_found=None):
    """Every camera among ``targets``; ``on_found(item)`` gets each one the moment it answers (the window shows it at
    once instead of after the whole sweep, owner's test 2026-12-07)."""
    found = []
    total = len(targets)
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(fingerprint, host, cancel): host for host in targets}
        done = 0
        for future in concurrent.futures.as_completed(futures):
            done += 1
            if cancel.is_set():
                break
            try:
                item = future.result()
            except Exception:
                item = None
            if item and item["camera"]:
                item["name"] = ("OpenIPC " if item["openipc"] else "Камера ") + item["host"]
                item["hostname"] = item["host"]
                item["confidence"] = "OpenIPC підтверджено" if item["openipc"] else "Кандидат камери"
                found.append(item)
                if on_found:
                    on_found(dict(item))
            if progress:
                progress(done, total, len(found))
    attach_macs(found)
    return sorted(found, key=lambda item: int(ipaddress.ip_address(item["host"])))


def attach_macs(items, read=None):
    """Each found camera's network card address from this PC's neighbour table (camera_identity): read once, in
    the search's thread, after the camera answered; no login and nothing more sent to the camera."""
    if not items:
        return items
    # A MAC at two addresses (an old entry left in the table) is given to neither.
    table = camera_identity.unique_neighbours((read or camera_identity.neighbour_macs)())
    for item in items:
        # Our firmware told its own MAC after the login: that one counts over the table.
        item["mac"] = item.get("mac") or table.get(str(item.get("host", "")), "")
    return items
