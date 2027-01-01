# Camera, Uhiles firmware, agent, flashing, preparation

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- TWO COPIES OF THE FIRMWARE (A/B) (two DRAFT PRs, meant for 2.1.54, NOT merged; days on E3822A: 2026-12-23, the way back to one
  copy locked the camera once and was repaired; 2026-12-25 from 2.1.53, everything passed on the camera: change, updates, three bad images,
  22 resets at chosen places, three real power cuts, five ways back, the link lost during upload and write. The station's faults
  found that day (the update after a failed first change, words when the link is lost) are fixed in the draft and passed a short repeat
  on the camera the same day: the full copy to the PC is made, «нічого не записано» is gone, one press wrote once). NOT run: the
  «Оновити» window of a station built from this branch (the repeat ran its code from a script). After the review of 2026-12-25 the
  camera asks the flight controller itself before it writes or restarts («On the ground» in the design); NOT yet run on the camera.
  The nine findings of the station's review are fixed (evening of 2026-12-25, PC only, NOT run on the camera): design, «No last word is no
  answer», «Two stations», «Before the change to two copies». The camera answers 5 to new settings while it updates: written again later.
  Design and what was built:
  `docs/superpowers/specs/2026-12-22-camera-ab-update-design.md` («Built 2026-12»). On the camera `uhupgrade` (status, install, leave) writes
  the copy that does not run; the loader's script tries it three times; the camera keeps it only with video, agent and a station heard.
  In the station `camera_copies.py`: `Install` (called by `camera_reflash._with_copies`), `CopiesWatch` (the trial: ▶ and ARM wait, «Камера
  перевіряє нову прошивку…»), `copies_text` for «ПЗ камери». It starts to work only with a firmware whose package holds `uhupgrade`: with
  the pin of 2.1.53 nothing changes. Merged with 2.1.53: `uh.sh` rules, a note per station, `camera_touch` before `uhupgrade`.
  Texts are all in `camera_copies.TEXT` / `ERRORS` / `MISSING`. The words of `uhupgrade` (`uhu: step=`, `done=`, `error=`,
  `status`) are the contract of the two repositories: change both, and the virtual camera's stand-in (`rootfs.UHUPGRADE`).
  THE PROGRAMMER AND TWO COPIES (2026-12-24, PC only): a chip written from scratch has one copy again and no name of two copies left
  in the loader's settings (`nor_layout.TWO_COPIES`: an old `uh_probe` would have refused two copies for good); lost loader settings
  are taken from the camera's own copy (`env_copy`); `kernsize` is never below 2 MiB. A saved copy of the chip goes back as it was.
- FLASH BY UART OR PROGRAMMER REFUSES ANOTHER CHIP OR SENSOR (audit 2.1.48, U2 and U3, 2026-12-23; NOT verified on
  hardware): `camera_flash.check_chip` reads `soc` and `sensor` of the camera's own U-Boot settings on both ways (the
  programmer: from the copy just read, before it is saved and again before the writing) and stops with a plain text when
  they name another whole chip or another sensor. A missing name, a family («ssc33x») or «auto» still passes: a camera with
  the vendor's firmware often names nothing. The network way: `camera_reflash` checks the chip but still not the sensor
  itself (the search refuses such a camera before it).
  FOR THE BENCH (PR 1088, NOT verified): an unknown or `auto` `sensor` with no driver seen is left as it is, never cleared: with an empty word the loader runs `ipcinfo -s`, which hung the camera on 2026-12-08 and 2026-12-09.
- THE CAMERA HUNG IN FLIGHT: A KERNEL BUG IN `mi_sys` (bench 2.1.47, 2026-12-22; fix fpv-uhyliant-firmware#82, its own PR, NOT
  released, NOT repeated or checked on the camera). Cause, read from the machine code of the driver in the flashed image (the
  same file as the SDK's): for each open VPE output port the video thread looks at the user depth (0 = skip the port), does
  other work, then looks at the port's buffer count, and 0 there is a kernel BUG. Our `port_close` (uh_zone.c) called
  `MI_SYS_SetChnOutputPortDepth(port, 0, 0)` and only then disabled the port: a close between the two looks = the camera hangs
  until the watchdog restarts it. The registers of the crash say the same: port 1, 640x360, count 0.
  When it closes: about 3 s after the station's last `arm=1` (camera_zone `_arm`: «Захват цілі» on and no video of the station's
  own, so right after the video returns from a camera restart or a lost link; the times of the crash fit), and when the zone
  window is switched off or changes its size. Fix: the count is never 0 (`uh_zone_port_off`: depth 0, count 4, then disable);
  a host test tries every order of the two threads and fails with the old call. MJPG for camera 2 (#81) opens no VPE port and
  closes none, it only adds load. The same (0, 0) close is in Waybeam's own QR reader and yolo code, which the station does
  not use: not changed.
- ONE VERSION NUMBER (owner 2026-12-15: «версії прошивки камери і прошивки станції мають збігатися»): from 2.1.25 the
  station X.Y.Z ships Uhiles X.Y.Z. Release flow (coordinator): merge the station PRs → in fpv-uhyliant-firmware run
  `python tools/sync_agent.py` (the station's main) and merge → tag that firmware commit `vX.Y.Z` (the image's
  UHYLIANT_VERSION comes from the tag; untagged builds are `0.0.0-dev-<hash>`) → pin it in firmware_pin.py
  (version X.Y.Z, build/url vX.Y.Z, sha256, size, agent_md5 from the release's manifest.json) in the last station PR with
  the version bump → release. The release pipeline refuses another number or another agent (tools/check_release_pin.py).
- NEWER UHILES THAN THE STATION + NO DEFAULT CHIP (audit 2.1.37, 2026-12-19; NOT released, NOT verified on hardware):
  a camera of ours (trusted mark) on a NEWER Uhiles than the pin (firmware_pin.newer_for) is state «station-old»:
  «Оновіть станцію: на камері новіша прошивка Uhiles vX…», stays on the home screen, flight waits, no «Додати»/wipe/
  «Оновити» offered; «ПЗ камери» says «новіша, ніж знає станція»; «Додавання камери» ends with «Закрити». Older Uhiles
  («Оновити») and foreign firmware / a version without a number («needs-flash») as before. Network flash
  (camera_reflash): no «SSC30KQ unless told otherwise» — the chip is asked on the camera right before sending
  (CHIP_COMMAND: U-Boot `soc`, else ipcinfo); another whole chip name or an unknown one (nothing / only the family
  «ssc33x» and the search did not learn it) → nothing sent or written, a plain text. NOT changed: the exact pin (owner
  2026-12-06 «інші не приймаються», 2026-12-15 «версії мають збігатися»); a compatibility range needs a signal the code
  does not have (the agent's protocol VERSION stayed 5 while features were added). Owner, 2026-12-19: «Лишити точний
  збіг» — do not offer a range again. Open: the
  adapter path (camera_flash.py) instructions stay SSC30KQ-only.
- AUDIT 2.1.37 TOPIC B (2026-12-19; NOT released, NOT verified on hardware, CI only): (1) the network flash does not write
  the pinned image again: a camera of ours whose UHYLIANT_VERSION already equals the pin gets «нічого не записано» before any
  backup/write (camera_reflash.TEXT["same"]); (2) FirmwareDownload.prefetch() at station start (20 s later, background,
  silent on failure, drops caches of older pins); (3) the UART adapter path reads U-Boot's `soc` and refuses another whole
  chip (camera_flash.check_chip); no `soc` / only a family still goes on to the memory-split check (a rescue of a camera
  with a wiped environment must stay possible). The programmer path only knows the SPI chip, not the SoC: unchanged.
- THE IMAGE CARRIES THE STATION'S AGENT BYTE FOR BYTE (drone check 2.1.24 found the image's agent was buildroot's own
  build, so the station wrote its build onto the flash overlay after every update): the agent is built only by the
  station's tools/build_agent.py with the zig pinned in tools/agent-requirements.txt (same bytes on Windows and Linux,
  checked 2026-12-15); the firmware repo keeps that binary (sync_agent.py) and its CI rebuilds it from the station at
  AGENT_COMMIT and compares. camera_agent.py: when /rom has the station's agent, an overlay copy is removed (AGENT_LOOK /
  DROP_OVERLAY_AGENT), so nothing is written to flash.
- Agent step 1 (owner chose it first in the NEXT TOPIC session, 2026-12-05; released in 2.0.48): the
  station asks the agent's status 2×/s (was 1×/s) and counts the control frames the camera took against those it
  sent (camera_agent.control_loss, ≈5 s window); new OSD element «ipControl» «Керування по IP» (on by default,
  only while «Керування дроном через станцію» is on): «КЕР 14 мс · 0,4%» = how long ago the camera got the last
  control frame + lost control frames; amber ≥100 ms / ≥1 %, red ≥300 ms / ≥5 %, «КЕР: FAILSAFE», «КЕР: зв’язку
  немає, тримаю», «КЕР: камера не відповідає» (no answer 1.5 s). The simulation shows it (follows the link
  scenarios; setEnabled does nothing while simulating). No protocol change (agent v2 already answered age/frames).
  PR #266 merged. Then the camera's report (owner chose «агент завжди, керування окремо», 2026-12-05): the station
  starts the agent (status only, control=0, no FC port in its config) by itself on every connected camera
  (CameraAgent._ensure every 5 s; an agent already running there is killed/replaced only when the drone is known
  disarmed, else left alone and looked at again in 30 s; no answer 20 s → started again); control on/off = the
  agent restarted with control=1/0 and a fresh key; the station quits → STOP (FORGET only with control on and
  maybe armed). Agent protocol v3: the status answer adds control, chip temperature (`temp_cmd`, ipcinfo --temp
  every 5 s), load (/proc/loadavg), uptime and majestic's /metrics lines with «venc» (read on the camera from
  127.0.0.1:80 every 1 s, ≤700 bytes) — in a thread, the 50 Hz loop never waits. The station: camera_metrics takes
  the bitrate from the agent (no /metrics HTTP polling while it is fresh, 3 s), camera_features takes tempC/load,
  «Обладнання» → «Камера» → line «Агент камери» («працює · відповідь N мс» / «не відповідає» / «ставлю на
  камеру…»). Checked: the real agent (x86-64 musl build) in WSL: status only writes nothing to the UART, temp
  and /metrics arrive; control writes. NOT verified on the SSC30KQ (ipcinfo output, /metrics names, CPU cost).
  FC link in the report: not done (the agent would have to read the FC UART that msposd/telemetry already read).
  Left of step 1: presets by number, key login. CI runs Python 3.11. Local agent check: zig cc -target
  x86_64-linux-musl, run in WSL Ubuntu (no gcc there).
- The camera forgets the operator at power-off (owner chose option «А», 2026-12-05; released in 2.0.48;
  NOT verified on the SSC30KQ): camera_guard also installs /etc/init.d/S01uhforget (before the network and
  majestic): the station's video address deleted. What stays: the camera's own password. The inspector reads it
  every 5 s; when the camera forgot it the station writes it again at once (control_host). «Перевірити камеру» has
  the line «Забування після вимкнення». Video choice stays manual before the flight (owner, 2026-12-05); the router
  is never touched by «Втрачено».
- «Підготовка камери» (owner chose «А», then «пристрої з агентом автоматично додаються на головний екран»,
  2026-12-05; released in 2.0.48; NOT verified on hardware): camera_prepare.py, every 10 s and on
  devices.changed, for every saved camera (deviceGroup 01, not archived, private host) without
  identity['prepared'].v == 1, never while known armed: own password (camera_passwords.ensure_now; skipped while
  the station is in a group: password = «group»), the agent's program (left alone while an agent runs), guard +
  S01uhforget; checks md5s; devices.mark_prepared → onboardingState ready (home screen) + rtsp 554 /stream=0
  when no stream. Failure → «Пристрої» says it, retry in 60 s. A search keeps the station's notes (archive,
  archiveHistory, prepared, groupAddedBy) and never changes an archived camera; another firmware build drops
  «prepared» (prepared again, new password through the factory login). The flash panel says «✓ Камеру знайдено:
  X · підготовлено, камера на головному екрані». Simplified (owner «+так», 2026-12-05): only «Підготовка» installs anything (camera_passwords has no
  timer of its own; camera_guard only starts a stopped guard and notes station/arm state); a camera with its own
  password is never tried with the factory 12345; every 5 min a prepared camera is checked with its own password
  (refused = reset/reflashed → prepared again); preparation checks the video (RTSP DESCRIBE /stream=0) before the
  home screen («Камера не віддає відео»); «Обладнання» → «Камера» → line «Підготовка» (пароль/агент/сторож/
  забування/відео ✓) + «Підготувати ще раз». Group cameras get the group's password (see camera passwords).
- ONLY UHILES (owner 2026-12-08: «видаляй … офіційну прошивку, залиш тільки нашу»; NOT released, NOT verified on
  hardware): the station works only with Uhiles. Gone: «Офіційна OpenIPC» in «Додати» and its pin (firmware_pin = OWN
  only; release_ok/update_for take only UHYLIANT_VERSION), the Majestic runtime (camera_fpv, majestic_config,
  camera_audio + «Звук», the second stream / USB-encoder switching, «Прошивка камери» centre and its update session,
  openipc_upgrade, hardware_e2e, tools/firmware_compare), the guard/forget install (they are in the image: only checked).
  Kept only to flash Uhiles from another firmware: search (setupRequired, chip/sensor from /metrics), the claim on
  /setup.html (camera_add phase claim, station password), network sysupgrade -n with the token (camera_refind),
  UART/CH341A (both now write uh_keys + uh_id into U-Boot with the boot settings; firmware_download.FirmwareDownload
  fetches only the pinned Uhiles image). Any non-Uhiles camera → «needs-flash» → «Пристрої» → «Додати» = ONE question
  «Камеру буде прошито прошивкою Uhiles з нуля…». Pinned + «Оновити» by one press as before (older Uhiles stays on the
  home screen, sysupgrade without -n). Camera ⚙ = the Uhiles view only. Leftovers removed (owner «запускай в
  роботу», 2026-12-09, PR 3): presets only through the agent (no cli/SSH, no majestic HTTP, no USB thermal, one
  stream; «ЗАРАЗ» = what the camera confirmed, no read-back), camera_metrics = the agent's report only, key frame/
  IR-cut only through the agent, rtsp_udp + pulled video gone, camera_outgoing = waybeam.json only (codec read there),
  connections_runtime treats every camera as Uhiles (SSH probe port, always pushed, no «ours» note). KEPT (owner «А»,
  2026-12-09): «Адреса станції» for Uhiles (static/bind/UPnP). Still there: camera_passwords' password on the camera
  (own_state/ensure_now, rotation after «Втрачено») — tied to the claim password; the IR-cut pins read with majestic's
  cli (no source on Uhiles: the firmware session gives one). The network flash writes no «Звіти» before/after report any more (adapter
  flashing still does). Virtual camera: the official mode stays only as the factory state; e2e = claim → network flash
  to Uhiles → the rest on Uhiles. Changelog line (add with the version bump): «Станція працює лише з прошивкою Uhiles:
  камеру з іншою прошивкою (і з офіційною OpenIPC) «Додати» прошиває Uhiles — по мережі або через адаптер; вибору
  «Офіційна OpenIPC», звуку камери й «Центру прошивки» більше немає.»
- OWN FIRMWARE (owner, 2026-12-06; decisions taken; built only after the current PRs → release → test day): plan
  docs/OWN_FIRMWARE_PLAN_UA.md, owner page https://claude.ai/artifact/NpFy5pjnGXFJHKRfngd27s. Owner chose: straight
  to Waybeam, NO Majestic stage (1Б); password + station key + WireGuard via U-Boot env at flash, no person (3А);
  separate repo fpv-uhyliant-firmware (4А), images in public fpv-uhyliant-releases (5А); A/B two firmware copies with a
  U-Boot change, adapter recovery documented (6Б); 16 MB only (7А); FEC ours vs Waybeam's on the bench (8А); NO rented
  relay for now: group PC behind CGNAT without IPv6 = no internet flights, the station says so (9); NO ZeroTier in our
  build, WireGuard only, group PC = hub, drone dials out (10Б). Waybeam lacks RTSP/temp/bitrate metric/night: push
  only, the agent bridges its 127.0.0.1 HTTP API. OPEN: «Пароль до камери має знати тільки розробник» — the owner is
  asked what it means (placeholder in «Безпека»). Phases Ф0…Ф3 + ФW ≈ 3–4 months to internet flights.
- «ЧОРНА СКРИНЬКА» КАМЕРИ (owner «А + Б», 2026-12-07, after the SSC30KQ hung 3× with no ping until a power cycle; NOT
  released, NOT verified on hardware): camera_journal.py = per-camera ring (50) of every station action (CameraShell
  login/run/put incl. UART probes with port+baud, the agent's start, live video settings through the agent; a repeated
  action keeps one line with its count; secrets hidden); camera_blackbox.py: an agent that answered goes silent 10 s
  → TCP knock on port 22 (no login) → «Камера зникла» in «Звіти» (last 20 actions, seconds before the loss, last
  state from the agent); when it answers: «повернулась через N с, uptime M с» + /tmp/uh-lastboot.log after a restart
  (our firmware, fpv-uhyliant-firmware PR #6: pstore/ramoops at 0x25000000 + reset reason + pmsg log + flash copy
  1×/min, and the hardware WATCHDOG armed 15 s — it was inactive: nobody held it without Majestic), else logread.
  Not in the ring yet: fc_link's MSP/MAVLink reader start (its own exec_command; PR #380 was open there).
- OUR FIRMWARE IS «Uhiles» (owner, 2026-12-08; NOT released, goes with the next release): every text the operator
  sees says «Uhiles» («Uhiles 0.2.5 · перевірена», «Uhiles (тестова)» / «Офіційна OpenIPC» in «Додати», «Є нова прошивка
  Uhiles v0.2.5 · Оновити»: firmware_pin.OWN_NAME, update_for label). Firmware v0.2.5 (fpv-uhyliant-firmware #13):
  os-release NAME=Uhiles / PRETTY_NAME «Uhiles <version>», login banner, package uhiles.ssc30kq-nor-split.tgz. The
  identifiers stay: BUILD_OPTION/variant «uhyliant», UHYLIANT_VERSION, /etc/uhyliant*, U-Boot uh_* — a camera on v0.2.4
  is still ours and gets «Оновити». Changelog lines for new releases say «Uhiles» (old entries left as they were).
- AFTER 2.0.65 ON THE REAL CAMERA (2026-12-08; NOT released, goes with the next release): a camera on the home screen
  never leaves it by itself: camera_prepare turns needs-flash/needs-claim into «elsewhere» («шукаю її») unless the
  camera is proven the same (its id, a MAC it told, or for a setup page a MAC seen at that address only), and follows
  it to the one other address where the PC sees its MAC; a search never gives a record of our firmware to another
  firmware family by an old MAC (attach_macs drops a MAC seen at two addresses); route_discovery recognises «Uhiles»
  (only SSH: dropbear banner → station-key login reading os-release, /etc/uhyliant-id, soc/sensor; OURS_PROBE set in
  main.py) in the search and «Вказати IP», its id moves the record to the new address. SSH knocks: an address where the
  agent answers is never knocked (connections_runtime: else every 30 s, camera_journal.Knocks; wireguard_hub meet: else one knock per look;
  sim: 24 → 4 a minute, 0 with the agent); our camera's inspector logs in every 60 s while its agent answers (was 5 s);
  a gateway MAC that SendARP could not read is no «PC moved» (it kept the hub in 2-s mode). The station always starts
  on the home screen (active camera cleared at start). «Передпольотна перевірка» window removed: the silent checks' problems
  show on the bar's «Зв’язок»/«Обладнання» (preflight_check group/level, rechecked every 3 s). «Заборона арму» (owner: «при критичних
  помилках заборона арму і червоний значок біля обладнання»): arm_block.py — critical = preflight level "problem"
  (link bad, Starlink; a low battery is only amber and never blocks — owner 2026-12-21), «Підготовка» blocking the active camera, video lost; «Обладнання» red «ARM заборонено:
  …»; with control over IP the agent's frames keep channel 5 (AUX1) low while the drone is KNOWN disarmed, held until the
  pilot lowers the switch (no arm by itself when the block lifts), an armed drone never touched. NOT verified on the
  virtual camera (fakefc) yet; an ARM on another AUX channel is not covered. Then (21:11 + 21:13 on the real camera: it vanished
  right after the agent's (re)start `stty -F /dev/ttyS3 115200 …` both times, the second at «Керування дроном через
  станцію» on; NOT verified on hardware): the agent's start READS the FC port's speed first and changes it only when it
  differs (fc_link.speed_once, noted begin/end in PROBE_LOG like a search); agent config control=2 (every status-only
  start with an MSP/MAVLink port): the controls are switched on/off by bit 1 of the signed status request (status flag
  bit 4 «switchable»), no restart, no SSH (a changed failsafe or an older agent = the old restart); the agent keeps the
  FC port OPEN once opened (no open/close every 3 s), MSP questions only while the data are asked. Fewer camera calls
  while the agent answers: guard note 60 s (was 20), camera_features 60 s (was 15), intra/status 60 s once known,
  picture-in-picture 30 s without a USB camera and 5 min after a 404. The control switch always shows the agent's real
  state (binding restored), «Камера не на зв’язку» of the IR-cut leaves after 8 s. The agent change is in this repo
  (src/agent/uhagent.c; the station puts its own build over the firmware's /usr/bin/uhagent): the firmware image should
  carry the new agent too (firmware repo). The video target
  public → WireGuard → LAN at 21:11:17/21:11:38/21:12:01 matched three type choices (the code writes the public
  address only with «Адреса станції» chosen): not a station switch, unless the owner says he did not click. RtpStats: a new sender
  address (WireGuard → LAN) or a sequence jump ≥3000 is a restart, not loss. Real camera: check the knocks in its log,
  the search finding it at a new DHCP address, the WG→LAN switch in the preflight.
- CHIP SERIAL = THE CAMERA'S LASTING ID (plan stage 1, 2026-12-22; not released, NOT verified on a real camera):
  camera_identity.READ_COMMAND also reads the SoC serial — `ipcinfo -i` (SigmaStar eFuse id, the one uhmac uses), then
  /sys/devices/soc0/serial_number, then /proc/cpuinfo «Serial»; the first 8–64 hex digits that are not all 0 / all f
  win (identity['chip'], written only by preparation, never by a search, never wiped by an unreadable one).
  match_saved: id → chip → MAC → IP; licences bind «chip:<serial>» (hash), MAC kept as fallback and old MAC bindings
  still count. The UART/programmer path has no serial (U-Boot only): MAC there. The virtual camera's ipcinfo -i
  answers 000000000000 (MAC fallback is what e2e covers). To verify on the SSC30KQ: what `ipcinfo -i` prints.
- ONE CAMERA = ONE ID (owner chose option 1, 2026-12-05; NOT released, goes with the next release; NOT verified
  on hardware): camera_identity.py. «Підготовка камери» writes the station's device id onto the camera
  (/etc/uhyliant-id, overlay: kept across reboots, gone after a reflash; read back → prepared['id']) and notes
  every interface's MAC (identity['mac'] = eth0, ['macs'] = all; replaces what a search saw); cameras prepared
  before (2.0.48) get only the id + MAC (no VERSION bump, not prepared again); an id not written never keeps a
  camera off the home screen (tried again in 60 s). A search reads each camera's MAC from this PC's neighbour
  table (`arp -a` / /proc/net/arp, no login, its own thread) and matches a saved camera by id → MAC → IP (IP
  only when the MAC belongs to no other saved camera and the record's known MACs do not contradict it): a new DHCP
  address keeps the record (host updated), swapped addresses are not mixed up, an archived camera is found but
  never changed. Preparation reads the id first (own logins + every saved camera's own password): another saved
  camera's id = the two records swap addresses (devices.take_host), nothing written; an id from another station
  (outside a group) on a record not prepared here and without its own password = this record takes that id
  (devices.adopt_id: devices + streams); a short-code clash is said on the ⚙ («⚠ Такий самий ID має камера…»),
  never renamed. To verify on the SSC30KQ: /etc writable and kept, /sys/class/net MACs, whether a UART/programmer
  reflash keeps ethaddr (else the MAC changes at every boot and only the id/IP match). Not done: a camera behind a
  router / over ZeroTier has no neighbour entry (matched by IP, then fixed by preparation's id check).
- CAMERA MUST BE FLASHED BY US (owner, 2026-12-05: «ключ кожної станції», «станція передає прошивку», a removed
  station's cameras stay in the group; NOT released, NOT verified on hardware): flash_mark.py. Every station has an
  Ed25519 key (Credential Manager station/flash-key); a full flash (camera_reflash: firmware sent to /tmp, `sysupgrade
  --kernel --rootfs -n --force_ver`; camera_flash UART/programmer, the UART path now also erases rootfs_data) is noted
  as pending (MAC); the wiped camera then gets a signed mark /etc/uhyliant-flash (pub, group, time, MACs) before
  anything else. camera_prepare prepares only own/group marks (cameras prepared in 2.0.48+ without a mark: one
  reflash); otherwise the camera goes to «Пристрої» → «Додати» («Додавання камери», below).
  Group: /v1/flash shares public keys + registered marks (removed member: key out, its marks stay). To verify on the
  SSC30KQ: sysupgrade's --kernel/--rootfs/-n/--force_ver, /tmp space for ~10 MB, the wipe removing /etc/*. Later:
  the station key in the encrypted copy («Перенесення даних»), else a new PC must reflash every camera.
- «ДОДАВАННЯ КАМЕРИ» (owner chose «А» + «Б», 2026-12-05; NOT released, NOT verified on hardware): a search never
  puts a camera on the home screen: new / deleted / lost-trust cameras are «found» in «Пристрої» → «Знайдено нову
  камеру» + «Додати» (also «Вказати IP»). camera_add.py + CameraAddDialog.qml: check → ONE question «Камеру буде
  прошито з нуля…» only when not trusted → network flash (no network way: CameraFlashPanel in the same window, it
  goes on when the camera is found) → preparation (home shows it «adding», «Готую камеру…») → video → home; failure
  = reason + ONE action, camera back to «found». camera_prepare prepares by itself only ready/adding cameras
  (drive() for the window). FlashNeededBox deleted. Option «Б» (real catalog): OpenIPC's real manifest (schema 1:
  builds → «chip_variant», no sensor/SHA-256, files on GitHub) is now read: newest build, SHA-256 from GitHub's
  release API; SSC30KQ gets «lite» (no «fpv» build there; the «split» firmware.bin is cut into kernel + rootfs).
  Test day: «lite» on the SSC30KQ (16 MB NOR; rootfs 5.9 MB does not fit an 8 MB chip), sysupgrade with it. The
  virtual camera offers its own test firmware (/vcam/firmware.tgz; station takes it only from that camera).
- NEXT TOPIC (owner, 2026-12-05: «переходимо до прошивки камери, агента, безпеки при втраті дрона і тому
  подібне»): start in a NEW session. Camera firmware (flashing verified on the real SSC30KQ), the camera agent
  (P0.12: step 1 status stream + the age of the last control frame on the OSD; step 4 FEC / packet repeat — both
  agreed 2026-12-05), safety when the drone is lost (failsafe over IP, the camera guard). Ask the owner first.
  Left from the simulation agents (changing them changes the real station, owner's OK needed): the Starlink row
  in «Зв’язок» stays green during a dish update; the real dish says «на зв’язку» during an obstruction/update so
  the OSD tile and «Зв’язок» row show nothing wrong; Main.qml `Connections { target: dvrRuntime;
  onStatusChanged }` listens for a signal the recorder does not have (the recording notice probably never
  shows); the bar's Mbit/s hint says «втрат немає» at 6 % loss (counts only <90 % arriving); «Обладнання»'s
  dot ignores battery/GPS; «Живлення» uses fixed limits, not the OSD preset's; opening «Трансляція» settings in
  the simulation could clear the real saved address.
- Camera agent (owner chose option A on 2026-12-03; DELIVERY_ROADMAP.md P0.12; STARTED in 2.0.39 with the
  drone's controls over IP, see 2.0.39 item 7): our small C program on the camera over official OpenIPC, installed by the
  station over SSH; 1) status stream + presets by number + key login, 2) «Авто» on the camera, 3) move the
  remaining SSH work to it. Meanwhile keep fixing the station (СК) from the owner's remarks.
- Decided for later (owner, 2026-12-02), with our firmware patches (newest OpenIPC + our add-ons, not done
  yet): presets stored on the camera itself, the station sends only the preset's number and the camera
  applies everything at once; «Авто» can then run on the camera (faster, independent of the link to the
  station). Also from the research: /api/v1/config.json gives every key with its range (learn limits from
  the firmware), /metrics (no login) gives venc0_bitrate_kbps and isp_* for the real values on the bar,
  bitrate 0 = «Автоматично» in builds from 2026-10 (show it as «Авто (камера)»), night mode via /night/*.
- Camera flashing beyond the network (owner, 2026-12-04: BOTH ways, for first-timers; any adapter, the
  instructions use the most common; SSC30KQ only): BUILT, NOT verified on hardware. «Сервіс» → «Прошивка
  камери» → «Прошити через адаптер або програматор» (CameraFlashPanel.qml, camera_flash.py): one step at a
  time with drawn pictures; the station checks each step. UART (uboot_console.py, pyserial): finds the adapter
  by itself, stops U-Boot by sending Ctrl-C/Enter/Esc at power-on (vendor prompt «Anjoy #»), reads `sf probe 0`
  and `printenv`, gives the camera an address next to the PC's and pings it, saves boot+env (0x50000) via
  `md.b`, serves uImage/rootfs from its own TFTP (tftp_server.py) and writes them (nor_layout.py: the same map and
  boot settings as after an update over the network, any chip size: kernel @0x50000, rootfs at the first 64 KiB border
  behind it, `-(firmware)`; until 2026-12-24 it was OpenIPC's old map with `${memlx}` left unfilled), each part CRC32-checked
  in RAM and after read-back, then setenv bootargs (the camera's own LX_MEM / mma_heap kept — stops if
  missing) + bootcmd, saveenv, reset. Programmer (ch341a.py): WinUSB via pyusb+libusb-package or WCH's own
  driver via CH341DLL (CH341StreamSPI4, at most 2048 + 4 bytes a call: 4004 and more are refused, tried on a CH341A
  2026-12-23). `ch341a.windows_problem` asks Windows for the programmer's problem code (28 = no driver): the window says so
  on the tile and at the step «Вставте програматор у USB» by itself and goes on by itself when the driver came (owner,
  2026-12-23); before that pyusb's NotImplementedError ended in «Непередбачена помилка», with WCH's driver too.
  JEDEC check, reads the whole chip twice, saves it («…-full.bin»), composes the image (the camera's own boot loader kept, env rebuilt with CRC). Since the owner's audit of
  2026-12-23 (run on the real chip of E3822A on 2026-12-24, WCH's driver: Uhiles 2.1.51 written in 6 min 24 s, the camera
  started, then its own copy put back in 5 min 1 s, whole chip equal both times; NOT run: a writing cut in the middle, WinUSB,
  Windows without a driver, another camera or chip, the USB-UART way): the whole chip is read again right before the first erase (another content = nothing
  written, back to the copy) and compared after the last block, what differs is written again, up to three rounds; the
  loader and its settings go last; a protected chip is named before the first erase (protection bits of the status register;
  80 alone, as on E3822A, is only the lock of that register) or by a block that keeps its content; a writing that did not end leaves «…-full.bin.writing», and the window opened anew goes on
  from that copy (what the chip holds then is saved as «…-part.bin»); up to three saved copies of the same camera
  (`flash_copies.py`: the newest first, one content once, at least one from a running camera; the same MAC, or the same loader when the settings are lost) can go back
  instead of a new firmware. Measured on E3822A through WCH's driver: 119 KiB/s, two reads 4 min 36 s, 228 blocks 4 min 36 s.
  Firmware: Uhiles (acquisition.fetch_own_bytes).
  The owner's reference guide (R2D2 PDF): UART pads RX1/TX1 on the back near SPEAKER/MIC, CP2102 «USB TO TTL»,
  CH341A jumper 1-2, «25xx» slot, chip notch = pin 1, WCH driver. Open: verify on the owner's camera; Windows
  firewall for TFTP (port 69); auto-adding the camera after flashing; licences later.
- AUDIT PACKAGE 1 (2026-12-15; NOT released, NOT verified on the camera): the agent adds the lines «uh_boot <uptime s at the
  first delivered frame, -1 not yet> <uptime s now>» (the camera's uhwbwatch notes /tmp/uhboot) and «uh_lat <frame interval
  ms×10> <intra-refresh wave ms> <mean frame kbit×10>» after the /metrics lines (same format as uh_fps; protocol stays v5;
  `parse_status` → `boot`, `latency`; the station does not show them yet), and a RAM ring /tmp/uhtape (30 lines, one per
  10 s: up, temp, load, cpu, fps, sens, kbps, quiet) that the firmware's uhlastlog copies to the flash after the log, so
  «Звіти» → «Камера зникла» can show the numbers before a hang the watchdog reset (it clears RAM). METRICS_OWN 140 → 200.
- AUDIT PACKAGE 2 (2026-12-15, audit №9/№4/№5/№6; NOT verified on hardware). Heat (№9): the agent eases the video
  from the chip's temperature (uhagent.c HEAT_*: level 1 from 90 °C = bitrate ×0.75 + ≤30 fps, level 2 from 100 °C =
  ×0.5; back 5 °C under; config `heat=<warm>,<hot>` in 0.1 °C changes them without a new agent; never stops anything,
  only through the presets/«Авто» path, so a station that drives no preset gets no easing); status line «uh_heat», OSD
  alert «Камера перегріта … відео полегшено». Thresholds are a guess until the «нагрів» test on the drone.
  «Втрачено» (№4): the hub removal was already there (wireguard_hub.remove / member → /v1/camera-wg/remove); now the
  camera, if it answers, gets its wg.key, meet.token and wg.conf wiped first (camera_lost.WIPE_COMMAND), tunnel down 2 s
  later. SSH (№5): Uhiles `uhssh` binds dropbear to the cable's private IPv4, wg* and 127.0.0.1 (never wlan/public/
  IPv6; escape hatch /etc/uhyliant/ssh_everywhere); station keys = the group's member list (group_server /v1/ssh-keys,
  camera_prepare._keys_step writes /etc/uhyliant/station_keys + `uhkeys apply` on group cameras on the ground; a
  removed station loses its login at each camera's next preparation). Agent hardening (№6): station build static-PIE +
  stack protector (musl has no FORTIFY), image build PIE + SSP + FORTIFY=2 + relro/now (check_image checks it);
  test_agent_junk.py (ASan/UBSan, ~6000 junk packets before the signature check) in CI.
- THERMAL DRONE E3822A (2026-12-16, released in 2.1.30): an analogue thermal camera through a USB grabber, composed into
  the stream by Waybeam's PiP. Measured on the camera (main 10 fps / 100 kbit/s, Opus audio on): PiP 12.3–12.8 fps before,
  20–25 (≈23.5) after fw#59 (cached row buffer), exactly 25 with audio off; CPU ≈95 % either way (one A7 core saturated),
  PiP compose ≈10 ms/frame, ksoftirqd ≈14 % (USB); Opus costs the last ≈2 fps. Temperature 58→77 °C over ≈15 min, 83–84 °C
  after ≈8 min with the crop build — watch it on the drone. fw#60 auto-crops the grabber's black bands (min-merge, 1/8 cap,
  luma ≤ 28; a fully black first frame = unknown; PAL 16:15; status `crop:[x,y,w,h]`; E3822A crop 28,24 672x529).
  The agent caps the main video at 30 fps while a USB picture is composed (`uh_usbpic 1 30`, «тепловізор у кадрі»);
  without presets it lowers Waybeam's video0.fps and keeps the old value in /etc/uhusbfps. NOT yet checked on the drone.
  «0,0 Мбіт/с» cause: the camera kept video0.bitrate=100 («Мінімум» saved on the camera) and «Як у камері» kept it.
  The E3822A full flash backup holds another vendor's VPN keys: never commit it.
- AGENT AT BOOT (after 2.1.33, fw#74 + station PR; owner's case: a flight ≈20 s after a camera update waited for the
  station's SSH start of the agent, first picture 3.7–3.95 s). The station writes /etc/uhagent.boot (0600, only when it
  changes; never on an image without /etc/init.d/S97uhagent): status-only config with a key of that camera's own
  (Credential Manager `station/camera-agent-boot`, per camera, new after 30 days; request numbers = ms since the key was
  made, so no earlier boot's request is taken). S97uhagent (after Waybeam) starts it: control=0 always, no receiver input,
  no failsafe values; the FC port only when that boot holds it at that speed (/tmp/uh-uart-boot); writes the session file
  as the station does. The station takes it with the boot key at once (no SSH): at its own start, and while the agent in
  use is silent ≥1 s (a probe beside each status ask). Controls only through a new agent with a fresh key (kill-free
  starts skip only the boot agent, STEERING_PIDS). Bench E3822A 2026-12-17 (2.1.33 + the script by hand): the boot agent
  answered at camera uptime 13 s (the station's start came ≈32 s after a reboot before), FC port held, control off; the
  encoder was not up yet at 13 s (key-frame ask answered 0). Known limit: an OLDER station (2.1.33) on a camera with a
  boot file leaves the boot agent alone in flight («running») — only after a downgrade (old stations never write it).
  Not yet checked with the full new station + image on the drone.
- «ПОВЕРНУТИ СТАНДАРТНУ ПРОШИВКУ» (owner 2026-12-21; not released, NOT verified on a real camera): camera ⚙ →
  «Повернути стандартну прошивку» → one confirmation (Uhiles's protection goes, settings wiped, the licence stays bound
  to this camera, Uhiles back for free via «Пристрої» → «Додати», login root + password set on the camera's page) →
  `camera_reflash.restoreStock`: refused while armed / maybe armed in flight or flown by someone in the group;
  `firmware_pin.STOCK` (SSC30KQ: OpenIPC nightly-20261205-2ec49d0 lite split, SHA-256 pinned; `firmware_download.
  fetch_stock_bytes`, only from github.com/OpenIPC/firmware/releases) → the same network flash with `-n` (no station
  key / id in U-Boot, no flash mark noted, no flash copy) → the camera comes back official, waiting for its first setup;
  `camera_passwords.flashed_stock` drops its `on`. Another chip: only by wire (adapter/CH341A). Risk: OpenIPC may delete
  old nightly releases: mirrored (2026-12-22) as pre-release `stock-ssc30kq-nightly-20261205-2ec49d0` in
  fpv-uhyliant-releases; STOCK «mirror» is tried first, OpenIPC's «url» only as a fallback, SHA-256 checked either way.
  The licence ledger (#846) needs no change: the licence is bound to the chip serial forever. e2e: 13а in run_ours.

