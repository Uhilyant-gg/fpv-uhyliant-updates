# Testing, test day, virtual camera, flight recorder

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- TESTING (owner, 2026-12-05: «ти сам проводитимеш всі тести»; «день тестів я призначу сам»): the owner gives
  access to his PC (Remote Control: Claude app → Settings → Claude Code → Remote Control, a folder there; then
  list_computer_folders + request_computer_folder) and Claude runs the tests itself: the station, its logs, the
  network/firewall/WireGuard, the camera, delay and CPU; the owner only connects the hardware. The owner sets the
  test day. Crash reports (owner chose this over a «send» button): crash_report.py writes DATA/crash-reports
  (errors incl. background threads, hard crashes via faulthandler reported at the next start, abnormal exit,
  QML errors once each, a frozen screen ≥5 s with every thread's stack; sanitised; newest 50) — read them there.
  Possibly missed (2026-12-05, to check with PC access): hardware decoding through PyAV (D3D11VA) without
  GStreamer; GStreamer compared on the owner's PC with the FEC work (not chosen earlier only because of Windows
  packaging); Windows sleep/update reboot during a flight (only the broadcast keeps it awake); a unique strong
  password per camera set by the station; FC compatibility across Betaflight/INAV/ArduPilot versions.
- TEST DAY (2026-12-05; plan + kit ready, date NOT set — waiting for the owner's answer on the page): plan
  docs/TEST_DAY_PLAN_UA.md, owner page https://claude.ai/artifact/4VnsSWA1XQVssdKKXTFkfu (2 days ≈ 12 h: day 1 LAN
  bench → video/latency → Windows; day 2 FC + controls over IP without props → SIM/Starlink/WireGuard/IPv6/broadcast →
  UART/CH341A flashing last; flight with props later). Kit tools/test_day (collect.py, read-only, no secrets in files,
  CI step on the virtual camera; clock.html for glass-to-glass): run `collect.py --label <step> --host <ip>` at every step.
- VIRTUAL CAMERA (owner chose option «А», 2026-12-05; a developer tool in tools/virtual_camera, NOT in the
  station; how-to for the owner: docs/VIRTUAL_CAMERA_UA.md). A fake OpenIPC SSC30KQ in WSL/Linux (root: ports 22,
  80, 554, chroot): Ubuntu's ordinary busybox in a chroot runs the station's SSH commands for real (NOT
  busybox-static: it is «standalone» and would run its own reboot/chpasswd instead of the stand-ins — a guard stops
  the camera then); stand-ins for cli (2-level /etc/majestic.yaml), ipcinfo, fw_printenv, chpasswd/passwd (the
  password's salted PBKDF2 hash in /etc/shadow, stored by the tool), majestic (killall -1 = reload), reboot/poweroff, ifconfig/ifup/ifdown; majestic web API
  (config.json, POST config with 400 for bad values, /request/idr, /night/*, /metrics, status.cgi); RTSP (UDP/TCP)
  + outgoing push from its own clip tools/virtual_camera/flight.h265 (build_clip.py; NEVER the decode probe: its
  timing square flashed white on the simulator's screen, 2026-12-05); our agent's x86-64 build (tools/build_agent.py --x86 →
  build/uhagent-x86_64) runs in place of the ARM build the station puts there (start-stop-daemon stand-in), UDP
  5770 passes through a lossy link to it on 15770; a Betaflight MSP responder on a pty bound as /dev/ttyS2; loss/
  delay/jitter for video and control; power off/on runs the init scripts (S01uhforget), factory reset (12345, id
  gone; «повністю» = new SSH key). Start on the owner's PC: `powershell -ExecutionPolicy Bypass -File
  tools\virtual_camera\start.ps1 [-Fresh]` (WSL Ubuntu, python3-paramiko; state in /var/lib/uh-virtual-camera;
  control console in the window, also http://<ip>:8099/vcam/state|cmd). The WSL subnet is never swept by a search:
  the camera is added by hand by the address it prints. End-to-end check: `python tools/virtual_camera/e2e.py
  --host <ip>` (47 checks: search → «треба прошити» → «Прошити по мережі» (sysupgrade -n stand-in: wiped like
  -Fresh, new SSH key, same MAC) → «Підготовка камери» with the station's mark → presets → no broken frame at 2 % loss → video incl. loss and push → agent → FC found →
  controls incl. 20 % loss → «Втрачено» → power off/on → reset); CI job «virtual-camera-e2e» (sudo on ubuntu) runs
  it on every PR. Run it before each release. Found while building it (check on the real SSC30KQ): the search's
  RTSP probe lists the stream only when the camera closes the connection after «Connection: close».
  Matched to the owner's real camera (read-only snapshot 2026-12-07; NOT released): /etc/majestic.yaml EMPTY (majestic
  on its defaults, saves only changes; `cli -g` exit 1 for defaults), majestic API from 127.0.0.1 without login
  (config.json, config.schema.json, /api/v1/set), `ipcinfo -c` = «ssc33x», Buildroot os-release (VIRTUAL pin now
  «lite»), split-layout U-Boot env, sysupgrade v1.0.91 help. STATION FIX: camera_fpv set NOTHING on an empty yaml
  (all «missing») → majestic_config reads majestic's running settings over SSH (wget 127.0.0.1/api/v1/config.json),
  sets via cli or /api/v1/set; camera_inspect/camera_features fill default keys the same way; the chip from
  `fw_printenv -n soc` first. Test day: config.json/api/v1/set without login on 127.0.0.1, yaml-cli -s on an empty file.
- «Камера-симулятор» and the «Сценарії» panel REMOVED from the station (owner, 2026-12-07, «Б»: «далі будемо тестити
  тільки на справжньому обладнанні»): the virtual camera stays ONLY as a developer CI check (tools/virtual_camera,
  job virtual-camera-e2e; virtual_camera_link keeps test_package/fetch_state for the e2e). New features are verified
  on the real camera; a virtual-camera stand-in is optional.
- FULL FLIGHT RECORDER (owner «А», 2026-12-08; NOT released, goes with the next release; NOT verified on hardware):
  flight_recorder.py writes recorder.jsonl.gz into the flight's black box folder (flight_log, «Чорна скринька»; from
  «Почати політ» to «Вийти»): 10×/s fast values (fps, lost, held, control age/loss/state, agent RTT, radio channel
  age, armed, battery V/cell/%/A, attitude, RSSI/LQ, decode ms/max/late frames from low_latency_player.PRIMARY_STATS),
  1×/s slow ones (loss/jitter/kbps/hidden/frozen, FEC lost/rebuilt from video_fec.last_window, ping, verdict, link
  type, preset, arm block, camera temp/load/CPU/uptime/venc kbps from camera_agent.report_for, PC network, Starlink,
  GPS, station CPU/RAM/threads via psutil, GUI lag); only changed fields per line, a whole sample every 10 s; events
  from any thread (flight_recorder.event: camera_journal actions, crash reports, video target written, PC network
  changed, uh-meet look-ups, every black box event). GUI thread only queues a dict; JSON+gzip in its own thread,
  flushed every 2 s. Measured: ≈21 KB a minute, writer 0.27 s CPU per 10 min. After the flight: Графік.html
  (flight_chart: lanes, outages red, held amber, events) + camera-logs/ (camera_logs: logread, uh-lastboot, FC probe
  log, dmesg, state; read-only, 6 tries 30 s apart). «Підсумок польоту»: «Відкрити графік», «Показати файл».
  Detail kept for the newest 50 flights / ≤500 MB (prune_detail), summaries as before (200).
  FIXES (drone tests 2026-12-09; NOT released): a camera that vanished (camera_blackbox) is a red cause even in the
  trailing outage while disarmed («…і до кінця польоту не повернулась» when no camera-back); an outage with the station's
  own GUI stall ≥1 s around it (1-s samples now carry guiLagMs = the recorder's max, else a late 1-s sample) and not much
  longer than the stall = «станція на ПК підвисла на N с»; camera-logs tries every known address of the camera (control
  host, WireGuard, record, last seen; README lists them); «Зв’язок» «Обривів за політ» = the link doctor's list length.
- Camera tracker (#633 / fw #52), drone-only checks: `trk.cpu` in /api/v1/zone ≤10 % at 30 fps (window off and on) and
  the encoder's fps unchanged; port1 crop lag in mode «m» (alternating whole / window: no wrong frames in the window,
  `trk.fps` ≈ half the stream's); a capture lands on what the pilot clicked with 100–300 ms video delay (age); box
  follows with the link cut for 1–3 s; out of the frame 2 s → released; USB picture swapped → station's tracker takes over.
- Not yet verified on real hardware: «Перенесення даних» (save to a flash drive, restore on another PC, restart),
  firewall, composed
  recording performance, the account key in Windows Credential Manager, the video broadcast to a real
  media server, YouTube/Facebook and SRT, and the probable landing area against real flight data.
- DRONE CHECK 2.1.24 / Uhiles 0.2.23 (Claude, 2026-12-15 13:15–13:35; no props, radio not plugged; PC and drone on the
  same Starlink router's Wi‑Fi, 192.168.1.x; the station's link = «Через WireGuard», hub on this PC). Results on the
  bench page https://claude.ai/artifact/4X6MEz2bXtT8mkSaL8aQzh (rows 39–49).
  - Camera: os-release 0.2.23-2fdb0b0. Running agent = the station's `uhagent-armv7` byte for byte (md5 cdc8556b…),
    BUT it lives on the flash overlay (/overlay/root/usr/bin/uhagent, written 11:11 right after the update boot): the
    image's own /rom/usr/bin/uhagent is the same SOURCE (AGENT_COMMIT) built by buildroot = 54 292 bytes, md5 8456f8d6…,
    so the station's md5 compare (camera_agent.py `md5sum {AGENT}`) still copies its 152 796-byte build onto flash after
    every update. The «image carries the station's agent byte for byte» goal of 0.2.23 is NOT met (works, costs one flash
    write + ~1 s per update). Fix belongs to the firmware build (put the station's built binary in the image) or the
    station (accept the image's build of the same commit).
  - /tmp/uhboot firstframe=33 (uptime s; boot after the update, not a power cycle). uh_lat parts (from /tmp/uhfps
    «ir 4 10», 720 rows, «Мінімум» 10 fps ≈100 kbit/s): frame 100 ms, intra-refresh wave ≈0.6 s, ≈10 kbit a frame;
    the station does not show them yet. /tmp/uhtape: a line every 10 s, 30 lines. uhwbwatch: restarts=0,
    frozen_restarts=0 for 23 min (flight 10.6 min at 10 fps, ≈7 min home screen, then a flight started from the station
    at 30 fps · 4.3 Mbit/s). No camera reboot (uptime 711→1363 s over 11 min).
  - Camera load average 12–15 all the time = SigmaStar kernel threads in D state (vpe/vif/venc), CPU 30–60 %; not a
    fault, but «load» in uhtape is not a CPU measure.
  - Video 3 min (preset «Мінімум», set by hand): 10 fps, loss 0 %, ping median 4 ms / p95 7 / max 10, jitter ≈6 ms;
    whole flight 10 min 38 s: 0 s without video, 0 hidden/frozen frames. The one «Камера перевантажена» (13:18) was my
    own grep over /usr/bin on the camera (CPU 100 %), not the camera.
  - Starlink window with the real dish: sentence «Антена на зв’язку · 100 % · 26 Вт» + «самоперевірка не пройшла, але
    інтернет працює», quality chart, outages list (12 entries), power chart, sky map + «Скинути», «− N° +» steps 1°
    and «Визначати автоматично» returns to auto. «Обладнання»: yellow (Starlink self-test + radio as «+1»), «ПК: пульт не
    підключено» amber. «Вийти» → «Підсумок польоту» shown (10 хв 38 с, 0 с, 10/8 к/с, 18 мс, «Були збої» = 0.5 s dish).
  - FC (failsafe.py, read only, 15 s): not armed, flags RXLOSS THROTTLE ARMSWITCH, ARM channel max still 1675 (stuck
    from the last radio session; the FC itself blocks arming).
  - Live remote test NOT done: no wired ISP at the owner's place for now (owner 2026-12-15 «поки немає дротового інтернету»).
- Audit package 2 (2026-12-15), only on the drone: heat easing thresholds (warm the camera on the ground, see the OSD
  line and the bitrate drop, then cool); SSH still reachable over the cable and the tunnel after DHCP/tunnel changes
  (uhssh restarts the listener), NOT over a Wi-Fi dongle; «Втрачено» on a camera that answers wipes its WireGuard key
  (the tunnel drops, the archive card says «ключ WireGuard на камері стерто»); a second group station gets its login
  on a group camera after a preparation, and loses it after «Видалити зі групи»; the hardened agent (static PIE) runs.
