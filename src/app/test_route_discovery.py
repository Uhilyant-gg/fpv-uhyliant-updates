import threading, unittest
from unittest.mock import patch
from route_discovery import _http_url, _rtsp_describe, fingerprint, plan_targets, route_is_sweepable


class RouteDiscoveryTests(unittest.TestCase):
    class RtspSocket:
        def __init__(self, response):
            self.response = response
            self.request = b''

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def sendall(self, value):
            self.request = value

        def settimeout(self, value):
            pass

        def recv(self, size):
            response = self.response
            self.response = b''
            return response

    def test_routed_camera_regression(self):
        targets = plan_targets(
            [{"name": "Wi-Fi", "network": "192.168.0.0/24"}],
            [{"name": "192.168.0.1", "network": "192.168.1.0/24"}],
            names={},  # not this machine's adapters (a WSL-like one on the build machine is skipped)
        )
        self.assertIn("192.168.1.50", targets)
        self.assertIn("192.168.0.12", targets)

    def test_unsafe_and_large_routes_are_not_swept(self):
        routes = [
            {"name": "Wi-Fi", "network": "0.0.0.0/0"},
            {"name": "Wi-Fi", "network": "8.8.8.0/24"},
            {"name": "Wi-Fi", "network": "10.0.0.0/8"},
            {"name": "vEthernet (WSL)", "network": "172.20.0.0/24"},
        ]
        self.assertEqual(plan_targets([], routes), [])
        self.assertFalse(route_is_sweepable("10.0.0.0/8", "Wi-Fi"))

    def test_a_virtual_adapter_named_only_by_its_address_is_not_swept(self):
        """The owner's PC (2026-12-07): Windows names WSL's adapter in routes only as «172.20.128.1»."""
        interfaces = [
            {"name": "192.168.0.13", "address": "192.168.0.13", "network": "192.168.0.0/24"},
            {"name": "172.20.128.1", "address": "172.20.128.1", "network": "172.20.128.0/24"},
        ]
        routes = [{"network": "172.20.128.0/24", "interface": "172.20.128.1", "name": "172.20.128.1"}]
        names = {"192.168.0.13": "Wi-Fi", "172.20.128.1": "vEthernet (WSL (Hyper-V firewall))"}
        targets = plan_targets(interfaces, routes, names=names)
        self.assertIn("192.168.0.2", targets)
        self.assertFalse(any(t.startswith("172.20.") for t in targets))
        self.assertEqual(len(targets), 254)

    def test_windows_host_routes_are_not_swept(self):
        routes = [
            {"name": "192.168.1.10", "network": "192.168.1.0/24"},
            {"name": "192.168.1.10", "network": "192.168.1.10/32"},
            {"name": "192.168.1.10", "network": "192.168.1.255/32"},
        ]
        targets = plan_targets([], routes)
        self.assertEqual(len(targets), len(set(targets)), "no address twice")
        self.assertNotIn("192.168.1.255", targets)
        self.assertFalse(route_is_sweepable("192.168.1.10/32", "Ethernet"))

    def test_camera_requests_never_go_through_a_system_proxy(self):
        import route_discovery

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit):
                return b"ok"

        with patch("route_discovery.urllib.request.urlopen", side_effect=AssertionError("default opener")):
            with patch.object(route_discovery._DIRECT, "open", return_value=Response()) as direct:
                body, status = route_discovery._fetch("http://192.168.1.50/x", "*/*", 10, threading.Event())
        self.assertEqual((body, status), (b"ok", 200))
        direct.assert_called_once()

    def test_ipv4_broadcast_host_route_is_rejected_without_overflow(self):
        self.assertFalse(route_is_sweepable("255.255.255.255/32", "Ethernet"))

    def test_all_rfc1918_24_routes_are_sweepable_but_public_linklocal_and_virtual_are_not(self):
        for network in ("10.20.30.0/24", "172.16.44.0/24", "192.168.77.0/24"):
            self.assertTrue(route_is_sweepable(network, "Ethernet"), network)
        for network, name in (
            ("100.64.1.0/24", "Ethernet"),
            ("169.254.2.0/24", "Ethernet"),
            ("192.168.1.0/24", "WireGuard Tunnel"),
        ):
            self.assertFalse(route_is_sweepable(network, name), (network, name))

    def test_known_private_host_is_direct_even_without_sweep(self):
        self.assertEqual(plan_targets([], [], ["192.168.1.50"]), ["192.168.1.50"])

    def test_real_endpoint_builder_uses_observed_ipv4_and_fixed_paths(self):
        self.assertTrue(_http_url("192.168.1.50", "/api/v1/config.json").endswith("192.168.1.50/api/v1/config.json"))
        self.assertTrue(_http_url("192.168.1.50", "/cgi-bin/status.cgi").endswith("192.168.1.50/cgi-bin/status.cgi"))
        self.assertNotIn("scrubbed", _http_url("192.168.1.50", "/cgi-bin/status.cgi"))

    def test_endpoint_builder_rejects_non_private_reconnect_hosts(self):
        for host in ("8.8.8.8", "100.64.1.2", "127.0.0.1", "169.254.2.3", "224.0.0.1"):
            with self.assertRaises(ValueError, msg=host):
                _http_url(host, "/cgi-bin/status.cgi")

    def test_rtsp_readiness_requires_successful_video_sdp(self):
        response = b"RTSP/1.0 200 OK\r\nContent-Type: application/sdp\r\nContent-Length: 28\r\n\r\nv=0\r\nm=video 0 RTP/AVP 96\r\n"
        connection = self.RtspSocket(response)
        with patch("route_discovery.socket.create_connection", return_value=connection):
            self.assertTrue(_rtsp_describe("192.168.1.50", 554, threading.Event()))
        self.assertIn(b"DESCRIBE rtsp://192.168.1.50:554/", connection.request)
        for response in (
            b"RTSP/1.0 401 Unauthorized\r\n\r\n",
            b"RTSP/1.0 200 OK\r\n\r\nv=0\r\nm=audio 0 RTP/AVP 96\r\n",
        ):
            connection = self.RtspSocket(response)
            with patch("route_discovery.socket.create_connection", return_value=connection):
                self.assertFalse(_rtsp_describe("192.168.1.50", 554, threading.Event()))

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_generic_onvif_or_reachable_host_is_not_openipc(self, fetch, tcp_open):
        fetch.return_value = (b"<html>generic camera</html>", 200)
        r = fingerprint("192.168.1.50", threading.Event())
        self.assertTrue(r["reachable"])
        self.assertFalse(r["openipc"])
        self.assertFalse(r["camera"])

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_status_cgi_observations_are_preserved_without_defaults(self, fetch, tcp_open):
        fetch.side_effect = lambda url, *args: (
            (None, 0)
            if url.endswith("config.json")
            else (b"OpenIPC Majestic Platform: ssc30kq Sensor: imx335 Firmware: v1.48.5.1-st-ultimate", 200)
        )
        r = fingerprint("192.168.1.50", threading.Event())
        self.assertTrue(r["openipc"])
        self.assertEqual(r["identity"]["platform"], "ssc30kq")
        self.assertEqual(r["identity"]["sensor"], "imx335")
        self.assertEqual(r["identity"]["soc"], "")

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_config_does_not_invent_stream_urls(self, fetch, tcp_open):
        fetch.side_effect = [
            (b'{"video0":{"codec":"h264"},"system":{"platform":"ssc30kq"}}', 200),
            (None, 0),
            (None, 0),
        ]
        r = fingerprint("192.168.1.50", threading.Event())
        self.assertTrue(r["openipc"])
        self.assertEqual(r["streams"], [])

    @patch("route_discovery._rtsp_describe", return_value=True)
    @patch("route_discovery._tcp_open", side_effect=lambda host, port, cancel: port == 554)
    @patch("route_discovery._fetch")
    def test_openipc_video_stream_is_added_only_after_rtsp_describe(self, fetch, tcp_open, describe):
        fetch.side_effect = [(b'{"system":{"platform":"ssc30kq","sensor":"imx335","version":"v1"}}', 200), (None, 0)]
        result = fingerprint("192.168.1.50", threading.Event())
        self.assertEqual(result["streams"], [{"name": "Основний", "port": 554, "path": "/", "protocol": "rtsp"}])
        describe.assert_called_once()
        self.assertEqual(describe.call_args.args[:2], ("192.168.1.50", 554))

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_nested_generic_version_is_not_majestic_version(self, fetch, tcp_open):
        fetch.side_effect = [
            (b'{"video0":{"version":"99"},"system":{"platform":"ssc30kq"}}', 200),
            (None, 0),
            (None, 0),
        ]
        self.assertEqual(fingerprint("192.168.1.50", threading.Event())["identity"]["majestic"], "")

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_r2d2_marker_requires_openipc_evidence(self, fetch, tcp_open):
        fetch.side_effect = [(None, 0), (b"R2D2 generic page", 200)]
        r = fingerprint("192.168.1.50", threading.Event())
        self.assertFalse(r["openipc"])
        self.assertFalse(r["r2d2"])
        self.assertFalse(r["camera"])

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_auth_required_is_preserved_without_openipc_claim(self, fetch, tcp_open):
        fetch.side_effect = [(None, 401), (None, 403), (None, 0)]
        r = fingerprint("192.168.1.50", threading.Event())
        self.assertTrue(r["camera"])
        self.assertTrue(r["authRequired"])
        self.assertFalse(r["openipc"])
        self.assertFalse(r["identity"]["verified"])

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_status_page_words_are_never_taken_for_the_chip_or_firmware(self, fetch, tcp_open):
        """«Тести 2.0.55» (owner's SSC30KQ): the chip read as «-temp» and the firmware as «Network» from the page."""
        page = (
            b'<html>OpenIPC <span id="chip-temp">79</span> <h3>Firmware</h3> <p>Network</p>'
            b"<dt>Chip</dt><dd>temperature</dd></html>"
        )
        metrics = b'node_uname_info{machine="armv7l",nodename="openipc-ssc30kq"} 1\n'
        fetch.side_effect = lambda url, *args: {
            "config.json": (b'{"isp":{"sensorConfig":"/etc/sensors/imx335_fpv.bin"}}', 200),
            "status.cgi": (page, 200),
            "/metrics": (metrics, 200),
        }[next(k for k in ("config.json", "status.cgi", "/metrics") if url.endswith(k))]
        identity = fingerprint("192.168.1.50", threading.Event(), "root", "x")["identity"]
        self.assertEqual((identity["platform"], identity["soc"], identity["sensor"]), ("ssc30kq", "ssc30kq", "imx335"))
        self.assertEqual(identity["firmware"], "")

    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_a_real_openipc_camera_is_known_by_its_metrics_and_sensor_setting(self, fetch, tcp_open):
        """The owner's SSC30KQ (2026-12-06): no chip/sensor in config.json or status.cgi; /metrics (no login)
        names the chip, majestic's isp.sensorConfig the sensor."""
        metrics = (
            b'node_uname_info{domainname="(null)",machine="armv7l",nodename="openipc-ssc30kq",release="4.9.84"} 1\n'
            b"isp_fps 24\n"
        )
        fetch.side_effect = lambda url, *args: {
            "config.json": (b'{"isp":{"sensorConfig":"/etc/sensors/imx335_fpv.bin"},"video0":{"codec":"h265"}}', 200),
            "status.cgi": (b"<html>OpenIPC</html>", 200),
            "/metrics": (metrics, 200),
        }[next(k for k in ("config.json", "status.cgi", "/metrics") if url.endswith(k))]
        r = fingerprint("192.168.1.50", threading.Event(), "root", "x")
        self.assertEqual(
            (r["identity"]["platform"], r["identity"]["soc"], r["identity"]["sensor"]), ("ssc30kq", "ssc30kq", "imx335")
        )
        from camera_onboarding import camera_onboarding

        self.assertTrue(camera_onboarding({**r, "identity": {**r["identity"], "firmware": "v1"}})["stageable"])


NEW_METRICS = (
    b'node_uname_info{domainname="(null)",machine="armv7l",nodename="ssc30kq-imx335",release="4.9.84"} 1\n'
    b"# HELP venc0_bitrate_kbps Bitrate the first venc channel was given, kbit/s\nvenc0_bitrate_kbps 4096\n"
)


class NewOfficialFirmwareTests(unittest.TestCase):
    """The official OpenIPC firmware since 2026-12 (the owner's SSC30KQ after «Прошивка з нуля», 2026-12-06)."""

    def test_nodename_gives_chip_and_sensor(self):
        from route_discovery import _metrics_identity

        self.assertEqual(_metrics_identity(NEW_METRICS.decode()), ("ssc30kq", "imx335"))
        self.assertEqual(_metrics_identity('node_uname_info{nodename="openipc-ssc30kq"} 1'), ("ssc30kq", ""))
        self.assertEqual(_metrics_identity('node_uname_info{nodename="my-camera"} 1'), ("", ""))

    @patch("route_discovery.setup_pending", return_value=False)
    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_login_on_every_page_still_recognised_from_metrics(self, fetch, tcp_open, setup):
        fetch.side_effect = [(None, 401), (None, 401), (NEW_METRICS, 200)]
        r = fingerprint("192.168.0.2", threading.Event())
        self.assertTrue(r["openipc"] and r["identityVerified"])
        self.assertTrue(r["authRequired"], "a login is still needed")
        self.assertEqual((r["identity"]["platform"], r["identity"]["sensor"]), ("ssc30kq", "imx335"))

    @patch("route_discovery.setup_pending", return_value=True)
    @patch("route_discovery._tcp_open", side_effect=lambda host, port, cancel: port == 80)
    @patch("route_discovery._fetch")
    def test_camera_waiting_for_its_first_setup(self, fetch, tcp_open, setup):
        fetch.side_effect = [(NEW_METRICS, 200)]
        r = fingerprint("192.168.0.2", threading.Event())
        self.assertTrue(r["setupRequired"] and r["openipc"] and r["identityVerified"])
        self.assertFalse(r["authRequired"])
        self.assertEqual(r["identity"]["sensor"], "imx335")
        self.assertEqual(fetch.call_count, 1, "only /metrics: every other page sends to /setup.html")

    def test_setup_pending_reads_the_redirect_without_following_it(self):
        import urllib.error

        import route_discovery

        def answer(location, code=302):
            def opener(request, timeout):
                raise urllib.error.HTTPError(request.full_url, code, "x", {"Location": location}, None)

            return opener

        with patch.object(route_discovery._NO_REDIRECT, "open", side_effect=answer("/setup.html")):
            self.assertIs(route_discovery.setup_pending("192.168.0.2"), True)
        with patch.object(route_discovery._NO_REDIRECT, "open", side_effect=answer("/cgi-bin/live.cgi")):
            self.assertIs(route_discovery.setup_pending("192.168.0.2"), False)
        with patch.object(route_discovery._NO_REDIRECT, "open", side_effect=OSError("down")):
            self.assertIsNone(route_discovery.setup_pending("192.168.0.2"))
        self.assertIsNone(route_discovery.setup_pending("8.8.8.8"), "never outside the private network")


if __name__ == "__main__":
    unittest.main()


def test_each_camera_is_reported_the_moment_it_answers(monkeypatch):
    """Owner's test 2026-12-07: the camera appeared only after the whole sweep (~1.5 min)."""
    import threading

    import route_discovery

    def fingerprint(host, cancel):
        return {"host": host, "camera": host.endswith(".2"), "openipc": True}

    monkeypatch.setattr(route_discovery, "fingerprint", fingerprint)
    monkeypatch.setattr(route_discovery, "attach_macs", lambda items: items)
    seen = []
    found = route_discovery.discover_targets(
        ["192.168.0.1", "192.168.0.2", "192.168.0.3"], threading.Event(), on_found=seen.append
    )
    assert [x["host"] for x in seen] == ["192.168.0.2"] == [x["host"] for x in found]


# --- our own firmware «Uhiles»: only SSH (owner's camera, 2026-12-08: «Вказати IP» did not recognise it) ------------
OURS_ANSWER = (
    "NAME=Uhiles\nPRETTY_NAME=\"Uhiles 0.2.6-59a1ad2\"\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION=0.2.6-59a1ad2\n"
    "#uh-split#\nid 0123456789abcdef0123456789abcdef\nmac eth0 02:37:f2:00:00:01\n#uh-split#\nssc30kq\n\nenv imx335\n"
)


def test_our_firmware_is_recognised_by_its_ssh_server_and_the_stations_key(monkeypatch):
    import route_discovery

    asked = []
    # No real network: a camera that is not ours falls through to the HTTP pages, which went to the real 192.168.0.x
    # with 0.65-s timeouts (2.6 s a run, slower under load, and a device answering on the build machine's network
    # would have changed the result).
    monkeypatch.setattr(route_discovery, "_fetch", lambda *args, **kwargs: (None, 0))
    monkeypatch.setattr(route_discovery, "setup_pending", lambda host, timeout=None: None)
    monkeypatch.setattr(route_discovery, "_tcp_open", lambda host, port, cancel: port == 22)
    monkeypatch.setattr(route_discovery, "_ssh_banner", lambda host, cancel: "SSH-2.0-dropbear_2022.83")
    monkeypatch.setattr(route_discovery, "OURS_PROBE", lambda host: asked.append(host) or OURS_ANSWER)
    found = route_discovery.fingerprint("192.168.0.10", threading.Event())
    assert asked == ["192.168.0.10"]
    assert found["camera"] and found["openipc"] and found["ours"] and found["identityVerified"]
    assert found["cameraId"] == "0123456789abcdef0123456789abcdef" and found["mac"] == "02:37:f2:00:00:01"
    assert found["identity"]["soc"] == "ssc30kq" and found["identity"]["sensor"] == "imx335"
    assert found["identity"]["firmware"] == "Uhiles 0.2.6-59a1ad2"
    from camera_onboarding import camera_onboarding
    from openipc_device import normalize_openipc_identity

    identity = normalize_openipc_identity(found["identity"], found["evidence"])
    assert camera_onboarding({**found, "identity": identity})["stageable"]
    # Another SSH server (a router, a PC) is never offered the station's key; another firmware is not ours.
    monkeypatch.setattr(route_discovery, "_ssh_banner", lambda host, cancel: "SSH-2.0-OpenSSH_9.6")
    assert not route_discovery.fingerprint("192.168.0.11", threading.Event())["camera"] and len(asked) == 1
    monkeypatch.setattr(route_discovery, "_ssh_banner", lambda host, cancel: "SSH-2.0-dropbear")
    monkeypatch.setattr(route_discovery, "OURS_PROBE", lambda host: 'NAME="OpenIPC"\nBUILD_OPTION=lite\n')
    assert not route_discovery.fingerprint("192.168.0.12", threading.Event())["camera"]


def test_a_mac_seen_at_two_addresses_is_given_to_neither():
    import route_discovery

    table = {
        "192.168.0.2": "02:37:f2:00:00:01",
        "192.168.0.10": "02:37:f2:00:00:01",
        "192.168.0.7": "a0:b3:39:00:00:02",
    }
    items = [{"host": "192.168.0.2"}, {"host": "192.168.0.7"}, {"host": "192.168.0.10", "mac": "02:37:f2:00:00:01"}]
    route_discovery.attach_macs(items, read=lambda: table)
    assert [x["mac"] for x in items] == ["", "a0:b3:39:00:00:02", "02:37:f2:00:00:01"]


class FactorySensorTests(unittest.TestCase):
    """OpenIPC v1.48 (the owner's second drone, 2026-12-16): every page asks for a login and /metrics says only
    «openipc-ssc30kq»; the status page with the factory login names the sensor."""

    @patch("route_discovery.setup_pending", return_value=False)
    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_sensor_read_once_with_the_factory_login(self, fetch, tcp_open, setup):
        old_metrics = b'node_uname_info{machine="armv7l",nodename="openipc-ssc30kq"} 1\nvenc0_rcvd_bytes 1\n'
        page = b"<title>Device Status - OpenIPC</title><dt>Processor</dt><dd>ssc30kq</dd><dt>Sensor</dt><dd>imx335</dd>"
        fetch.side_effect = [(None, 401), (None, 401), (old_metrics, 200), (page, 200)]
        r = fingerprint("192.168.1.50", threading.Event())
        self.assertEqual((r["identity"]["platform"], r["identity"]["sensor"]), ("ssc30kq", "imx335"))
        self.assertEqual(fetch.call_args_list[-1].args[-2:], ("root", "12345"))
        from camera_onboarding import camera_onboarding

        self.assertTrue(camera_onboarding({**r, "identity": r["identity"]})["stageable"])

    @patch("route_discovery.setup_pending", return_value=False)
    @patch("route_discovery._tcp_open", return_value=False)
    @patch("route_discovery._fetch")
    def test_another_password_changes_nothing(self, fetch, tcp_open, setup):
        old_metrics = b'node_uname_info{nodename="openipc-ssc30kq"} 1\nvenc0_rcvd_bytes 1\n'
        fetch.side_effect = [(None, 401), (None, 401), (old_metrics, 200), (None, 401)]
        r = fingerprint("192.168.1.50", threading.Event())
        self.assertEqual(r["identity"]["sensor"], "")
        self.assertTrue(r["authRequired"])


class LargeNetworkTests(unittest.TestCase):
    """Audit 2.1.48, U5: on a network larger than 254 addresses the camera in another /24 was never looked for."""

    PC = [{"name": "192.168.5.20", "address": "192.168.5.20", "network": "192.168.4.0/22"}]

    def test_own_slash_24_first_then_the_rest_of_the_real_network(self):
        from route_discovery import plan_search

        plan = plan_search(self.PC, [], names={"192.168.5.20": "Ethernet"})
        self.assertEqual(len(plan["targets"]), 254)
        self.assertTrue(all(h.startswith("192.168.5.") for h in plan["targets"]))
        self.assertEqual(len(plan["wide"]), 1022 - 254)
        self.assertIn("192.168.7.254", plan["wide"])
        self.assertNotIn("192.168.4.0", plan["wide"])  # the network's own address is no host
        self.assertLess(plan["wide"].index("192.168.6.9"), plan["wide"].index("192.168.7.9"))  # nearest blocks first
        self.assertEqual(len(set(plan["wide"])), len(plan["wide"]))
        self.assertEqual(plan["skipped"], 0)
        self.assertEqual(plan_targets(self.PC, [], names={}), plan["targets"])

    def test_a_huge_network_is_bounded_and_says_how_much_was_left(self):
        from route_discovery import MAX_WIDE_HOSTS, plan_search

        pc = [{"name": "10.20.30.40", "address": "10.20.30.40", "network": "10.0.0.0/8"}]
        plan = plan_search(pc, [], names={})
        self.assertEqual(len(plan["targets"]), 254)
        self.assertEqual(len(plan["wide"]), MAX_WIDE_HOSTS)
        self.assertEqual(plan["skipped"], 2**24 - 2 - 254 - MAX_WIDE_HOSTS)
        blocks = {h.rsplit(".", 1)[0] for h in plan["wide"]}
        self.assertIn("10.20.29", blocks)
        self.assertIn("10.20.31", blocks)
        self.assertNotIn("10.99.0", blocks)  # nearest to this PC first, never the whole /8

    def test_windows_on_link_route_with_the_real_mask(self):
        from route_discovery import plan_search

        # `route print` names the PC's address as the interface; a virtual adapter of that size is still skipped.
        routes = [
            {"network": "172.16.0.0/20", "interface": "172.16.3.7", "name": "172.16.3.7"},
            {"network": "172.30.0.0/20", "interface": "172.30.0.1", "name": "172.30.0.1"},
        ]
        plan = plan_search([], routes, names={"172.30.0.1": "vEthernet (WSL)", "172.16.3.7": "Wi-Fi"})
        self.assertEqual(plan["targets"][0], "172.16.3.1")
        self.assertEqual(len(plan["targets"]) + len(plan["wide"]), 4094)
        self.assertFalse([h for h in plan["targets"] + plan["wide"] if h.startswith("172.30.")])

    def test_only_the_addresses_that_are_alive_are_asked_who_they_are(self):
        from route_discovery import alive_hosts

        knocked = []

        def knock(host):
            knocked.append(host)
            return host == "192.168.6.9"  # its SSH answered (also a camera behind a router)

        table = {"192.168.7.200": "00:11:22:33:44:55", "192.168.1.1": "aa:bb:cc:dd:ee:ff"}
        wide = ["192.168.6.9", "192.168.6.10", "192.168.7.200"]
        alive = alive_hosts(wide, threading.Event(), knock=knock, neighbours=lambda: table)
        self.assertEqual(sorted(knocked), sorted(wide))
        self.assertEqual(alive, ["192.168.6.9", "192.168.7.200"])  # answered, or this PC learnt its MAC
        cancel = threading.Event()
        cancel.set()
        self.assertEqual(alive_hosts(wide, cancel, knock=knock, neighbours=lambda: table), [])

    def test_route_print_is_read_in_the_oem_code_page(self):
        # U11: text=True read the OEM text as ANSI and stdout became None on a byte ANSI has not: every search failed.
        import route_discovery

        seen = {}

        class Done:
            stdout = (
                "          0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.20     25\n"
                "      192.168.0.0    255.255.252.0         On-link      192.168.1.20    281\n"
            )

        def run(*a, **kw):
            seen.update(kw)
            return Done()

        with patch.object(route_discovery.os, "name", "nt"), patch.object(route_discovery.subprocess, "run", run):
            routes = route_discovery.system_routes()
        self.assertEqual(seen.get("encoding"), "oem")
        self.assertEqual(seen.get("errors"), "replace")
        self.assertNotIn("text", seen)
        self.assertIn({"network": "192.168.0.0/22", "interface": "192.168.1.20", "name": "192.168.1.20"}, routes)

        class Broken:
            stdout = None

        with (
            patch.object(route_discovery.os, "name", "nt"),
            patch.object(route_discovery.subprocess, "run", lambda *a, **kw: Broken()),
        ):
            self.assertEqual(route_discovery.system_routes(), [])
