# Release history 2.0.34…2.0.47 (moved from CLAUDE.md on 2026-12-05)

Kept for reference: what each test release contained, the owner's test results and decisions made then.
Current open items live in CLAUDE.md.

- 2.0.47 (2026-12-05): RELEASED to the test channel on the owner's «запускай збірку» (PR #264, run 47456557527 green;
  public manifest = 2.0.47; check list page «Тести 2.0.47»). Crash reports (crash_report.py) come after it, in 2.0.48. owner's «Тести 2.0.46» result: 6 of 15 «так» (1–4, 6, 7);
  not checked yet 9–15 (camera «ПЗ камери» text, flight with the camera, «Зберегти скрипт…», transfer, «Оновити» on the
  card, flashing to the end, recording). Fixed: 8 ZeroTier «не встановлює» (owner's video: «Файл не підписаний
  ZeroTier»): Windows gives the signer in capitals (O="ZEROTIER, INC."), the check wanted «O=ZeroTier» with case →
  zerotier_setup.signer_organisation compares the O= field without case (the real 1.14.2 MSI's certificate checked
  here: valid to 2027, timestamped). NOT verified on Windows. 5 «Діагностика» (owner chose: remove the tab): no tab;
  «Зв’язок» has a last line «Звіт» (Зберегти = diagnosticsRuntime.export(), Виправити = the station's safe fix);
  the camera check report = «Обладнання» → «Камера» → «Звіт до й після прошивки»; Ctrl+Shift+D, home «Діагностика»
  actions and preflight «Діагностика мережі» open «Зв’язок»; DiagnosticsPanel.qml deleted. Also: «Знайти камеру» in
  «Зв’язок» was always shown (`parent.pc` was the button row) → only when the PC network has a fix.
  Video over UDP (owner, 2026-12-04: «потрібно щоб завжди було udp»; chose «UDP, а TCP лише як запасний»;
  broadcast RTMP/RTSP stays TCP, SRT is the UDP way): LowLatencyPlayer opens an rtsp:// camera with
  rtsp_transport=udp (4 s to open), FFmpeg's own silent switch off; no picture over UDP → the same stream over TCP,
  player.transport = "tcp": amber «TCP» in the camera row of the flight bar (main + extra windows through
  extraWindows.reportTransport) and the line «Спосіб відео» in «Зв’язок» with the cause and what to do; every
  new open tries UDP first again. Pushed video (SDP) and files unchanged. NOT verified with the real camera.
  Then (owner chose option 1 for «UDP lost in flight»): a picture that stopped by itself → the next open races
  UDP and TCP at once (first picture wins, UDP when within 0.3 s; ≈3–4 s without video instead of ≈8); while on
  TCP the player tries UDP in the background every 30 s (a second RTSP session up to 4 s: the camera sends
  twice meanwhile) and moves the picture to it without a gap, closing TCP.
  «Інструкції» → «Відео по UDP: найменша затримка» (owner, 2026-12-04): 6 steps (check now — ticked from
  player.transport; one network or ZeroTier; Windows firewall for FPV-Uhyliant.exe; «Адреса станції» port 5600+
  UDP on the router / «Адреса камери»; networks that block UDP; nothing to restart — the 30 s UDP retry);
  «Зв’язок» → «Спосіб відео» TCP has «Як увімкнути UDP ›» opening it; the instructions window is glassDense.
  Last frame on video loss (owner chose «Лише показувати», 2026-12-05): link_monitor keeps a reference to the
  newest frame and makes the picture only at the loss, full size (was a 960 px copy up to 1 s old), JPG 92; not
  darkened; the banner adds «· N с тому». Not saved as a photo (owner). Scroll bars (owner: «полоска прокручування
  закриває деталі», done by an agent): theme.scrollGutter 14 taken off every scrolling content's width.
  Owner's answers to the next ideas (2026-12-05: «1. ТАК 2. ТАК 3. ТАК 4. UDP максимальний приорітет 5. буде пізніше»):
  1 DONE: «Дозволити UDP» (video_firewall.py, firewall_rule.VIDEO_RULE «FPV Uhyliant - camera video (UDP)», inbound
  UDP, this program only, any address): the station reads the rule at start (no rights needed); the button is in
  «Зв’язок» → «Спосіб відео» while on TCP and in the UDP instruction step 3 (ticked when the rule is there); one
  UAC «Так»; never asked by itself. NOT verified on Windows. 4: the UDP retry stays every 30 s, no back-off (UDP
  has the top priority). 2 FEC / packet repeat (agent step 4) and 3 the control link's status on the OSD (age of
  the last control frame, agent step 1): agreed, NEXT in a new session (camera agent work). 5 hardware test day: later.
  Low bitrate, best picture (owner, 2026-12-05: «1 і 2», then «Обидва: А і Б»): the ladder's 1024 rung is
  «Ощадливий» (720p, 30 fps, 1 Mbit/s, full frame every 2 s; station-built presets follow by themselves). Camera
  noise reduction/sharpening: NOT possible on the SSC30KQ (OpenIPC: isp.nr/isp.sharpen only on HiSilicon/Goke, and
  they restart the video). Instead A) the first preset per camera reads /api/v1/config.json and raises
  video<N>.maxQp under 42 to 42 (MIN_MAX_QP; a lower ceiling makes the camera overshoot its bitrate, OpenIPC
  measured 4×); B) key_frame.py: loss ≥ 0.5 % → GET /request/idr, at most once a second, not in the simulation.
  NOT verified on the real camera (maxQp key on SigmaStar, IDR answer).
- CLEANUP (owner, 2026-12-04: «починаємо з прибирання», plan of 3 steps agreed, behaviour must not change):
  step 1 DONE (unused code: 40 Python modules nothing imported + their tests, 6 QML panels nothing opened,
  Main.qml service-mode page and the unused «ВІДЕО» streams popup); step 3 DONE (docs no longer point at
  «Сервіс», the old design prompt archived). Step 2 NEXT: split Main.qml (one-line Popup/Loader blocks) into
  separate files, the policy tests that read Main.qml's text updated with it. Step 2 DONE (PR after #262):
  Main.qml laid out by qmlformat (one statement per line, comments and texts kept), the centred modal windows
  are CenterPopup.qml (maxWidth/maxHeight, fill/edge) and the right-edge flight-screen windows SideSheet.qml;
  3 more popups nothing opened removed (recording, controller, backup); policy tests read Main.qml through
  source_text.read_source (layout-insensitive). Checked: every popup opened in the old and the new build,
  pictures identical pixel for pixel. Use `pyside6-qmlformat` for new QML. Session environment
  «fpv-uhyliant-updates» has a setup script (Qt libs, xvfb, requirements-dev, ruff 0.8.6).
- 2.0.46 (2026-12-04): RELEASED to the test channel (PR #261, run 47442240961 green; public manifest =
  2.0.46; check list page «Тести 2.0.46», 15 checks). Next: the owner runs it; code clean-up continues in a new
  session («Прибирання коду (після 2.0.46)»). Contents: owner's «Тести 2.0.45» result: 5 of 15 «так»;
  not checked yet 6, 7, 9, 10, 15. Fixed: 1/11 hints on the lock and Mbit/s were never shown (the row's HoverHint,
  z 1000, took the mouse; now z −1 under them, test with real hover); 8 ZeroTier 1.16+ has no network controller
  (404 on /controller), so a group server could not be created: the station checks /controller first and puts
  ZeroTier 1.14.2 in its place by itself (pinned installer, the newer one removed first, one UAC «Так») and
  creates the group again (owner chose); 3 «Діагностика» = a «Для чого» line + one compact line per part;
  4 «Пристрої»: «Прошити через адаптер» beside the search + a «Камеру не знайдено?» card; the flashing steps
  show drawings like the real devices (owner chose option 1 over his photos: tools/build_flash_art.py → SVG →
  src/app/flashart/*.png, packaged with --add-data in every build). NOT verified on Windows (ZeroTier swap).
  Later in 2.0.46 (owner): the UART picture redrawn after his reference photo (RX1/TX1 pads at the bottom edge
  between the heatsink and the bottom connector; GND = lowest pin of the AUDIO connector); the map trail comes
  out of the notch between the arrow's tail wings (the drone's point is the notch); «Обладнання»: no «⋯» menus,
  plain buttons under each group (Камера: «Перевірити камеру», «Перезавантажити камеру»; Дрон: «Перевірити
  UART», «Задати порт вручну…»), long values wrap. Camera firmware (owner chose): firmware_updates.MIN_FIRMWARE_DATE
  (2025-01-01; raise it in a release once a newer firmware is verified) — an older dated firmware = state
  «required»: «Почати політ»/«Політ» blocked, home primary «Спершу оновіть камеру», red card «Оновити», red
  «Прошивка камери» row + «Оновити зараз» in the preflight check; a firmware without a date is never blocked;
  a newer catalog build never blocks. «Оновити ПЗ» removed from «Обладнання».
- 2.0.45 (2026-12-04): RELEASED to the test channel (PR #260, run 47428647847 green; public manifest = 2.0.45;
  check list page «Тести 2.0.45», 15 checks). Next: the owner runs it and sends the result. Contents: owner's 2.0.44 test result: 8 of 19 «так»,
  «цей ПК» = 87 ms (was 775 ms). Fixed: the lock on the flight bar was not seen (faint 12 px) → 16 px, open =
  amber, closed = green (owner chose). «Оновити» on the home screen camera card (owner: «НЕ ТАК! На головному екрані є додані камери, якщо є
  оновлення загорається кнопка оновити»; the first try, a camera list in «Сервіс», was reverted): firmware_updates.py
  decides per camera (the official catalog's newest stable fpv build has a later date than the camera's firmware;
  no date = «не порівняти», never guessed); the catalog is read in the background at the start and every 6 h
  (OpenIPCFirmwareAcquisition.checkUpdates, HomePanel Timer); the button opens the firmware page for that camera.
  NOT verified on a real camera (date formats). «Сервіс» REMOVED (owner chose option 1): no home menu item;
  flashing without a network = «Пристрої» → «Камера не знаходиться?» → «Прошити через адаптер» (flashPopup,
  CameraFlashPanel); diagnostics + the camera check report = «Налаштування станції» → «Діагностика»; the
  firmware page (firmwarePopup) opens from the card's «Оновити»; openService() maps old callers there.
  OPEN from the owner: the map arrow and the trail «живуть кожен своїм життям» in the simulation (screenshot:
  the full octagon loop below, the live arrow outside it, no line between them); NOT reproduced here with the
  plain simulation over several laps, at zoom 13–16 and at 150 % screen scale (the arrow, the trail's last
  point and the line to the drone all at the same pixel). The owner's 2nd screenshot: «Усе добре», map in the
  small window top-right, zoom ~16, arrow ~50 px left of the line, no line between them. Next: reproduce in the
  real app (Main.qml map window, detached?), maybe ask the owner for a short screen recording. Not checked yet from «Тести 2.0.44»: 1, 12–19.
  Extras the owner accepted (1–4 «так», DONE, NOT verified on hardware): 1) Windows Firewall rule for TFTP flashing
  (firewall_rule.py, one UAC «Так», UDP from the local subnet, the station's program only); 2) after flashing
  the camera is searched for and added by itself (CameraFlashPanel: every 20 s, 12 tries); 3) what the camera
  really sends: majestic /metrics without login (camera_metrics.py, every 2 s, venc*bitrate* lines; names not
  verified on the SSC30KQ), the flight bar's Mbit/s is amber when <90 % arrives, the hint says «камера шле X,
  доходить Y (втрачається Z%)»; 4) «Порада» in «Зв’язок»: this PC's processor ≥85 % over ~10 s → lower the
  preset (link_advice.CpuAverage). Item 5 (server settings empty page) dropped: the window opens only from ⚙.
  Engineering menu with a simulated SSC30KQ (search, flashing, settings): proposed in detail, then REJECTED by the
  owner (2026-12-04: «відмовляємся від цього, не потрібно навантажувати код») — do not offer it again.
- 2.0.44 (2026-12-04): RELEASED to the test channel (PR #258 + #259, run 47412265614 green; public manifest =
  2.0.44). The first run 47409388045 failed only on a Windows path in test_low_latency_player.py (fixed in #259;
  the player was right). Check list page «Тести 2.0.44» made (21 checks: «цей ПК» number, the 2.0.43 fixes,
  unchecked 23–26 from 2.0.43, optional checks with the camera: smooth video, CPU load). Next: the owner runs it
  and sends the result. Owner: «разом із декодером, перемикач не потрібен». VIDEO DELAY (owner
  chose option B after the measurements): every camera video (Main.qml `player`, `secondaryPlayer`, ExtraVideoWindow) is now LowLatencyPlayer
  (low_latency_player.py, QML `import Uhyliant.Video`): PyAV (`av` in requirements, `--collect-all av` in the
  Windows builds, startup probe «pyav») opens the stream with fflags=nobuffer (live only; a recorded file
  would lose its probed packets), low_delay, probesize 32, analyzeduration 0, one decoding thread, and puts
  only the newest frame into the VideoOutput's QVideoSink (DVR, broadcast, link monitor, videoDelay, zoom
  unchanged); end/error → errorOccurred → the station's recovery. Measured here: Qt 6.8 MediaPlayer 714 ms,
  Qt 6.10/6.12 LowLatencyStreaming worse (1.2–1.7 s, frames lost), own player 39–41 ms. decode_probe uses
  the same player and pairs a square by the frame's number (startTime), not by order. Software decoding only
  (watch CPU on a weak PC with 1080p60 H.265); owner («додай зараз»): Кам 2 (secondaryPlayer) and every extra stream window (ExtraVideoWindow livePlayer) use it too; only the simulation's teaching files keep Qt's MediaPlayer (loop, pause, sync).
  NOT verified on the owner's Windows PC / real camera RTSP. Owner's 2.0.43 test
  results (checklist page «Тести 2.0.43»): 12 of 26 «так»; «цей ПК» = 775 ms on the owner's Windows PC. Not checked yet: 23 flashing without a network, 24 «Зберегти
  скрипт…», 25 transfer, 26 ZeroTier. Fixed here: lock on the flight bar has its own 0.4 s hint (HoverHint default
  is 5 s); «Обладнання» in the simulation: «Оновити» / «Перезавантажити камеру» answer with a plain line
  (reboot still asks first); «Сервіс» = «Прошивка камери» + «Діагностика» with a one-line subtitle
  (TabbedHub.subtitle), the camera check report is a button under the diagnostics, the old service mode and
  the «Перевірка обладнання» tab are gone; FlightLogPanel/RecordingPanel hide their own «Закрити» in a hub;
  OSD cell voltage takes a dot or a comma; «Мережа ПК» in «Зв’язок» = pc_network.py (psutil adapters read in a
  background thread every 5 s, names the adapter that reaches the camera; «Знайти камеру» only when no adapter
  does) — the old line had no data source (LinkDiagnostics.observeNetwork is never called) and its «Виправити»
  rebuilt diagnostics with `route print` on the GUI thread; zoomed video is dragged with the mouse
  (VideoZoom DragHandler, only while zoomed); every simulation scenario shows a real station warning
  (flight_alerts: telemetry-stale, failsafe RTL/!FS!, gps-lost after a fix, far-from-home homeDistanceMax 2000 m,
  disarmed in the air (>2 m, 15 s), disk-low, camera-hot 75/90 °C; FC cellCount used when the preset's is 0;
  sim «Низький заряд» = 18 %) and each warning has a «показувати» switch in the OSD preset card 6 (switches are
  thresholds show* = 0/1, kept per preset; «Зв’язок і відео» switch hides the amber link banner); map: a stale
  position is the grey last-known arrow at the trail's end, and the simulation freezes the data while
  «Обрив телеметрії» (the arrow flew on while the trail stopped).
  LQ/RSSI with the controls over IP (owner chose: hide by hand, no automatic hiding): the OSD element «link» is
  now named «Радіолінк пульта (LQ, RSSI)»; new OSD element «ipLink» «Зв’язок по IP» (on by default): «IP 48 мс · 0,3%»
  (owner: short; «IP⇄» = controls over IP) from the flight bar's drone ping and linkDoctor.details,
  amber at ≥1 % loss / ≥120 ms, red at ≥5 % / ≥250 ms. The age of the last control frame needs the agent's
  status stream (agent step 1), not shown yet.
- 2.0.43 (2026-12-04): RELEASED to the test channel (PR #257, run 47392046791 green; public manifest =
  2.0.43). Next: the owner runs docs/TESTS_WITHOUT_HARDWARE.md and picks the next topic in a new session. Contents: connection kinds named and ordered like the R2 Defense
  «routes» (owner chose option 3: names and look only, no automatic choice): «Локальна мережа», «Адреса камери»
  (was «Starlink IPv6»), «Адреса станції» (was «Статичний IP»), «Через ZeroTier»; a tooltip says when each
  works; the camera settings fields follow the same order. Also the R2 ideas (owner: «реалізовуй»), DONE:
  1) «Зв’язок» → «Затримка відео» = «≈ N мс: канал X · цей ПК Y» (link_advice.delay_split: channel = half the
  ping to the drone, this PC = 60 ms decode + smoothing; a measured lens-to-screen delay replaces the estimate,
  then «цей ПК і камера») with plain words which part is bigger; 8) a «Порада» box on top of «Зв’язок»
  (link_advice.advice, ≤3 tips: losses/unevenness → lower preset or «Авто», outages by side, ZeroTier through a
  server, slow channel → local, long smoothing); LinkDoctor.delaySplit/advice, simulated too; 7) a lock in each
  camera row of the flight bar: green closed over ZeroTier (encrypted), dim open otherwise, said in the hint;
  6) «Обладнання» → «ПЗ камери»: the firmware version read from the camera, the add-ons (guard, agent) are
  brought to the station's version by the station itself on the ground (already so), «Оновити» opens the
  firmware center for this camera (not while armed, not in the simulation). Home: the update progress bar
  under its words (owner). «Цей ПК» timed by the station itself (owner, option 1): decode_probe.py, once per
  station version, 20 s after the start and only while no video plays, sends probe/decode-probe.h265 (3 s,
  720p H.265, a white square every 15th frame; tools/build_decode_probe.py) as RTP to its own Qt player
  over an SDP file and times each square from its last packet to the decoded frame (median, first left
  out) → DATA/decode-probe.json; delay_split uses it (+ smoothing) instead of 60 ms, «без монітора» in the
  text. FINDING to check on the owner's PC: here (Linux, Qt 6.8 FFmpeg, no HW decoder) the player holds
  ~21 frames ≈ 700 ms at 30 fps whatever the fps — if Windows shows the same, the flight video has a big
  avoidable delay in the player (Qt 6.8 has no low-latency option; Qt 6.10 playbackOptions or our own
  decoder). The simulation shows the real timed share too (setup_sim.decode_ms), so it is seen without a
  camera. After this release the owner runs docs/TESTS_WITHOUT_HARDWARE.md (22 checks without hardware)
  and sends «так/ні» + the «цей ПК» number. Also the FULL AUDIT (owner, 2026-12-04: «повний аудит… ти знаєш
  краще»): 4 read-only audits (video/link 15, updates/storage 13, camera/control safety 14, UI 25) and fixes.
  Safety: MSP armed decoded (MSP_STATUS/_EX), unknown = maybe armed for every risky action (agent on/off,
  camera reboot/update, guard), «Керування дроном» OFF asks first; the agent never sends channels older than
  0.2 s and follows a new camera address; agent frames v2 = HMAC-SHA256 (16 B), no key on the wire, no replay;
  no S98 autostart, the conf with the key removed after start, killed on the ground at station exit; failsafe
  capture refused with AUX1 on; the guard uses /proc/uptime, notes the arm state at once, never acts on
  armed=1/u, keeps Wi-Fi when the default route is wlan0; CH341A refuses chips >16 MiB; UART flashing checks
  the env at 0x40000, `sf read` OK, saveenv + printenv read-back before reset; configurator bridge refused
  while the agent flies. Video: no blocking network calls on the GUI thread, API timeouts never fall back to
  the SSH majestic reload, broadcast stop/recorder error fixed, «Авто» per camera with rollback, smoothing
  anchored on the fastest packet, no system proxy for ZeroTier. Storage/updates: atomic settings writes,
  damaged files skipped in copies, restore deletes only what the copy lists, newer-only updates (engine +
  helper), group password checks outside the lock with backoff, group settings only from the owner, release
  inputs never pasted into Python. UI: compact flight bar at <1100 px, preset menu 470 px, denser link/Starlink/
  settings/service windows, Ukrainian service screens, «МОЇ ПРИСТРОЇ», comma decimals on the OSD. Then (owner: «роби
  як радиш»): «Сервіс» back in the home menu (firmware, also without a network, and diagnostics); «Оновлення»
  = one state line + one button (check → download → restart); one «Закрити» at the bottom of the hub tabs
  (pages with clean-up close through closePanel(), a busy firmware page keeps it disabled; pages hide their
  own when inHub); page headings in one style (theme.title, sentence case); «Пульт» rows: no «не призначено»
  text, «Призначити» disabled without a radio. Left: server settings page when empty. Not verified on hardware.
  Release only on «випускай».
- 2.0.42 (2026-12-04): RELEASED to the test channel (PR #256, run 47374145915 green; public manifest =
  2.0.42); also contains the camera flashing below: «Пульт» reorganised (owner, option 1): status + sticks on top; only the
  channels that do something (sticks, assigned switches; all shown while none is known), «Усі канали (N) ▸»
  for the rest; switches as compact one-line rows (hint under the mouse, live position «вгорі/посередині/
  внизу» or the knob's value, «Призначити»/«Змінити», ✕); «День / Ніч / Клацнути» inside the «Шторка» row (no
  separate block); «Керування дроном через станцію» folded with its state in the title, the switch stays in
  the title, messages show even folded. The flight-screen «Пульт» is the same panel (side sheet, glassDense);
  the IR-cut buttons are narrow so the row fits 640 px. Home: «Пристроїв ще не додано» (was «Камер…»).
  Release only on «випускай».
- 2.0.41 (2026-12-04): RELEASED to the test channel (PR #255, run 47352754199 green; public manifest =
  2.0.41). Next: the owner tests 2.0.41 and picks what to add next. Owner's remarks on 2.0.40: Starlink panel — more room at the right edge,
  no «Деталі» / «Перевірити зараз» (the station polls every 3 s), the dish address is a row in «Зв’язок»;
  simulation — the wheel zooms the teaching video (mainZoom disabled in setupMode: the main output lay over
  it); «Зв’язок» — no «Мережа ПК детально»: one line «Мережа ПК» with «Виправити» only when a safe fix
  exists (diagnostics file stays in «Сервіс» → «Діагностика»). Ideas offered next (owner to pick): camera
  agent steps 1–4, /metrics real values, «+ Додати камеру», owner messages (R2D2 4), cloud accounts, group server.
- 2.0.40 (2026-12-03): RELEASED to the test channel (PR #254, run 47181309216 green; public manifest =
  2.0.40). Next: the owner tests 2.0.40 and sends remarks. Owner's remarks on 2.0.39: «Пресети відео» → AUTO limits: a typed value
  beside each slider (only one within the limits; bitrate up to 12 = Mbit/s, from 100 = kbit/s), the lowest
  bitrate from 100 kbit/s (was 256), limits kept station-wide (`_autoLimits` in the presets file; were lost with
  no camera picked, e.g. in the simulation, and a dragged slider kept its old position), the window's
  background denser (theme.glassDense 0.95); AUTO is row «1» in the presets list and folds like them
  (a click opens its limits, one open at a time). Recording settings (folder, content, format, size, fps,
  quality) moved to «Налаштування станції» → «Запис відео» (RecordingSettingsPanel.qml); «Польотні логи» →
  «Відео» keeps the records, the folder to open and «Налаштування запису…». «Інструкції»: each instruction
  folds under its title (Guide in InstructionsPanel.qml; w.openInstructions(key) opens one). «Пульт»: the
  status card follows controllerActions.via (script = «✓ усі N каналів»; joystick = few channels + offer the
  script; none = «USB Serial (VCP)» + uhpult), «Як поставити скрипт на пульт ›» opens the radio instruction;
  the old «режим джойстика» texts gone from the card. Through the script the sticks are always AETR
  (owner chose this over reading the FC's channel map): no stick wizard then (controllerWizardRow hidden),
  the channel list names each stick; the wizard stays for the joystick way. «Дрони і пресети» tab removed
  (owner, option 1): the in-flight warnings' thresholds live in each OSD preset (osd_presets "alerts"; a
  camera = its drone, so they come back with its preset; old presets take the station's current ones);
  PresetsPanel.qml / presets_runtime.py deleted, settings_presets.PresetStore stays for backups/transfer;
  station settings open on «Пульт». «Обладнання»: denser background (theme.glassDense) and at the bottom
  «⟳ Перезавантажити камеру» (asks first; CameraGuard.reboot over SSH, never while armed, not in the
  simulation; later the Raspberry Pi too). CI pins ruff 0.8.6: format with `python -m ruff` at that version.
- 2.0.39 (2026-12-03): RELEASED to the test channel (PR #252 + #253, run 47120847025 green; public manifest =
  2.0.39). The first run 47117594596 failed on Windows-only test issues (camera guard shell tests, FC bridge
  test timing; fixed in #253); PR CI also caught a real broadcast race (rtp_broadcast: buffered packets now go
  first). Next: the owner tests 2.0.39 (TX16S script, «Керування дроном» on the ground without propellers,
  camera guard). Contents (owner's remarks on 2.0.38): 1) «Пресети відео» = one list for all
  cameras, no Кам 1 / Кам 2 tabs, «Межі «Авто»» shared too; each camera's preset is picked on the flight
  bar; Кам 2 (thermal, USB card) takes a preset's size/fps when the card gives them, a bigger size becomes
  the card's largest (usb_mode); the stream is named by the device (no change, owner), presets
  over 3 Mbit/s are grey with an orange ⚠ (theme.caution) and a hint. 2) «Авто» = its own mode (AutoRegulator, not
  preset stepping): bitrate/fps/gop within shared limits (min/max bitrate, min/max fps, ping to the drone,
  reaction), the size kept; «AUTO» sliders + «ЗАРАЗ» in the presets window; works for Кам 2 too (bitrate
  only). FEC/packet repeat wait for the camera agent (P0.12 step 4). Not verified on the real SSC30KQ.
  3) «Авто» confirms a step by the camera's API answer, SSH read-back at most every 30 s; the simulation
  runs the real regulator on the simulated link (autoKey removed). 4) Mouse-wheel zoom of the video under
  the mouse, towards the cursor (VideoZoom.qml + zoom rect in picture.frag/PictureEffect; main, extra,
  detached and demo videos). 5) «Пульт» on the flight bar (after «Обладнання»; ControllerPanel.qml, also in
  settings): sticks + channels 1000…2000 live, switches assigned by flipping (controller_actions.py, a stick
  channel refused, one switch = one action): swap streams, «картинка в картинці» (Кам 2 window), шторка
  day/night (camera_night.py: majestic GET /night/on|off, «Клацнути» flips it 4× → day; NOT verified on the
  SSC30KQ), preset (3-pos: «Авто» / presets), REC, zoom knob. 6) All radio channels (owner: the station mirrors
  the radio exactly, a 3-pos switch = 3 values): our Lua script radio/uhpult.lua (function script, USB-VCP =
  LUA, global function ON → Lua Script uhpult, USB «Serial (VCP)») sends 32 outputs (getOutputValue, frame
  "UP"+count+int16 LE+sum; µs = 1500 + v/2); controller_serial.py reads it (0483:5740, a silent port left
  alone 60 s), joystick (6 axes) is the fallback. Home menu «Інструкції» (InstructionsPanel.qml): the steps;
  radio_setup.py writes the script onto the radio connected as «USB Storage (SD)» by itself, «Зберегти
  скрипт…» for by hand. NOT verified on the real TX16S (Lua serialWrite to USB-VCP, getOutputValue).
  Stage 2 = control over IP to the FC with failsafe, with the camera agent (P0.12).
  7) From the R2D2 list (owner said yes to 1–3, 8–18, "integrated, no salad"): where the link broke (link_doctor
  outage side, in «Зв’язок» and the flight log); Starlink quality % + 5-min graph + dish traffic; mandatory update
  (signed minVersion blocks «Летіти»); glass-to-glass delay («Зв’язок» → «Виміряти», video_delay.py); last frame
  under the OSD when video is lost; FC as tcp://127.0.0.1:5760 for Configurator/Mission Planner (fc_port_bridge.py,
  the station's MSP polling pauses meanwhile); camera guard (camera_guard.py, sh script installed over SSH:
  network restart after 3 min / reboot after 15 min without the station, never while armed; Wi-Fi off while
  armed unless the station comes through it; «Стан камери» → «⋯» → «Перевірити камеру»). 13 (UART audit) and
  14 (FC OSD via DisplayPort) already existed. 17/18 (owner: «давай все в цій сесії» = option A, through the
  camera agent): the C camera agent STARTED — src/agent/uhagent.c (33 KB static ARMv7, tools/build_agent.py
  with zig, built in CI into src/app/agent/, gitignored), installed by the station over SSH (CameraShell.put);
  UDP 5770, frames "UH"+seq+channels+16-byte key (fresh random key per enable, memory only, conf 0600);
  50 Hz MSP_SET_RAW_RC or MAVLink 2 RC_CHANNELS_OVERRIDE to the FC port fc_link found; failsafe on the camera
  after 0.5 s: «Без сигналу» (default, FC's own failsafe) / «Тримати 1 с» / «Задані положення» (captured
  from the radio); camera_agent.py: off at every start, on/off only when not armed, only with the radio via
  our script and an MSP/MAVLink port; checks the FC takes the channels (MSP_RC 105 / RC_CHANNELS read-back →
  rcChannels) and names the FC setting otherwise; «Пульт» → «Керування дроном через станцію» (confirm first).
  NOT verified on hardware (never flown: first test on the ground without propellers). Left: 11 FEC/packet
  repeat (agent step 4), agent steps 1–3 (status stream, presets by number, «Авто» on the camera),
  4 (owner messages, no answer yet).
- 2.0.38 (2026-12-03): RELEASED to the test channel (PR #251, run 47080773452 green; public manifest = 2.0.38). Next: the owner tests 2.0.38 (presets on the real SSC30KQ: HTTP API path, no pause, 720p). Owner's remark on 2.0.37 presets — «Пресети відео» window is
  setup only (a click opens that preset's settings under it, nothing is sent to the camera; «Зараз у камері»
  and the «Авто» switch removed, «Межі «Авто»» stay, «Відновити стандартні» under «⋯», Кам 2 restores the
  thermal ladder); presets/«Авто» are switched only on the flight bar beside the camera's number: the menu
  shows each preset in short (size · fps · Mbit/s) and «Авто» with its limits; the row shows size and codec
  as read from the camera (nowFor/wantFor/readFor: the station reads a stream it does not know by itself,
  once a minute at most), received fps and Mbit/s, delay; what the camera holds otherwise than the preset is
  yellow. Also (owner, 2026-12-02, after researching the SSC30KQ): a preset goes into the camera without a
  pause — majestic's HTTP API (CameraApi: one POST /api/v1/config with only what differs from what the camera
  holds, cbr once per camera, kept connection and login, then GET /request/idr best effort; then read-back
  over SSH); SSH `cli -s` + `killall -1` stays as the fallback (old firmware without the API). Flight size
  1280×720: the station's ladder is all 720p (30 fps below 3 Mbit/s, 60 above; old station-built presets move
  to it, the pilot's stay); 1920×1080 only set by hand (≤60 fps, IMX335: 720p up to 120, FPS adds 120);
  a preset of another size than the camera holds is ⚠ in the menu (encoder rebuild, short pause), «Авто»
  keeps the held size and only changes fps (auto_fps) / bitrate / gop. NOT verified on the real SSC30KQ
  (API path, /request/idr, login over HTTP). Collect further remarks; release only on «випускай».
- 2.0.37 (2026-12-02): RELEASED to the test channel (PR #249, run 46950212749 green; public manifest =
  2.0.37; delayed ~2.5 h by a GitHub Actions outage). CodeQL fixes merged to main without a release (PR #250:
  disabled stub workflows get `permissions: {}`, relay tests no longer bind 0.0.0.0; alerts #1–#3, #8, #9
  closed); the owner dismisses the 3 code alerts #5–#7 (rtp_relay.py / push_video.py) as «won't fix» (the
  station must hear video on every interface). Old draft PRs: #215, #216 empty Copilot drafts (may be closed
  by the owner, harmless); #219 «Cloud accounts» WIP (2.2k lines) kept as the start of that topic. The
  temporary branch automation/codeql-fixes can be deleted by the owner (this session may not delete refs).
  Next session: the owner tests 2.0.37 (presets «Зараз у камері» on the real SSC30KQ, Кам 2 thermal,
  «⏏ Вийти», «Обладнання» → «Підготовка до польоту») and sends remarks. Contents: video presets window as a side
  sheet with stream tabs and «Зараз у камері» (video_presets: read_commands/cli -g read-back after every
  write, setNow, cameraNow, sizeChoices/streamFpsChoices/controls; in the sim for show via _sim_now);
  «⚙ Налаштування» at the bottom of a stream's preset menu; no ☰ flight menu («⏏ Вийти», preflight in
  «Обладнання», main video to another display by a click on «Кам 1», quit only on home); «Обладнання»
  bar block in the Info style (hardware level only); theme.sideSheet 640 for all side windows; sim: no
  jump back after «Висока затримка». NOT verified on hardware: stream read-back/write on the real SSC30KQ.
- 2.0.36 (2026-12-02): RELEASED to the test channel (PR #247 + #248, run 46916571003 green; public
  manifest = 2.0.36). The first run 46913087975 failed on Windows: rtp_relay sent a due packet past one still
  waiting in the pacer (8/9 swapped); fixed in #248. Next: the owner tests 2.0.36. Contents (owner's
  remarks after 2.0.35): update ready = one button «⟳ Перезапустити: версія» + ✕; «Польотний екран з
  симуляцією»; Starlink sky map: dish mark + rim scale, map turns clockwise by the mount angle (was the
  wrong way); detached Windows windows (extra streams and the main video) get the small window's buttons
  (DetachedWindowControls.qml); Starlink panel 760 wide, «Тангаж/Крен»; «Зв’язок» holds ALL the network
  (channel, internet PC, ZeroTier, dish, DNS ping dns_ping.py, PC network detail), one line per state
  (CompactLine.qml); «Обладнання» = hardware only, groups Камера/Дрон/Станція, problems first, rare actions
  under «⋯», power with cell voltage + mAh (new telemetry consumedMah/cellCount/cellVoltage), drone GPS,
  camera temp 75/90 °C; bar button «Обладнання» as a word between «Зв’язок» and Starlink. Owner keeps the
  half see-through popups. NOT verified on hardware: mAh/cell from a real FC, DNS check on the owner's PC,
  sky map turn on the real dish. Still to test from 2.0.35: Starlink panel on the real dish, thermal presets.
- 2.0.35 (2026-12-02): RELEASED to the test channel (PR #246, run 46882798998 green; manifest in the
  releases repo = 2.0.35). Next: the owner tests 2.0.35 on the real dish (Starlink panel: «Положення антени»,
  sky map, mount angle) and the thermal camera presets. Contents:
  the map no longer freezes the station on a long trail (it added only new points; was rebuilding all on
  every telemetry sample); «Небо й земля» horizon removed (saved → plain line); new reticles Т-подібний,
  Шеврон «^», Ромб з крапкою; new horizons: roll arc, dotted (Betaflight-style), side bars (INAV-style);
  «Вигляд» chosen from a row of pictures (MarkPainter.qml draws both the OSD and the pictures);
  Starlink panel: every dish reading (signal, dish GPS, azimuth/elevation, update) + the dish's sky map
  (obstruction map, 2008) + OSD tile «Starlink: сигнал»; the dish's angle to the nose (starlink_mount.py:
  learned in level flight, typed one wins) turns the sky map (drone silhouette) and gives the map arrow a
  heading from the dish; the FC heading is used for the arrow only once it matches the GPS direction of
  travel (HeadingCheck, flightTrack.fcHeadingTrusted); the dish's attitude (quaternion 1049, both readings
  learned, alignment 1027) gives azimuth/pitch/roll and the heading — NOT verified on the real dish.
- 2.0.34 (2026-12-02): RELEASED to the test channel (PR #245, run 46866640450 green; public manifest = 2.0.34).
  Next session: the owner tests 2.0.34 (thermal presets and «Обладнання» → USB line
  on the real SSC30KQ are the first things to verify). 2.0.33 was released (PR #244, run 46812690248).
  2.0.34 contents: the OSD horizon/ladder canvas covers the whole picture (it was cut by its
  centre box at a steep pitch); ladder rungs within ±45° of the present pitch; skyground tint stays in the box.
  Map: the trail is kept by the station (flight_track.py, 2×/s, whole flight, thinned) and reaches the arrow;
  without a fresh position the arrow stays grey with seconds beside it, cleared only when leaving the flight
  screen; click on «Дрон: MGRS» / a saved point copies MGRS, right click lat, lon; «H» hides the home point;
  no green line home. Every stream's ⚙ (the main one too) is «Картинка»; streams are named «Кам 1/2/3».
  Presets: two streams for now (owner): Кам 1 = the SSC30KQ, Кам 2 = the thermal camera on its USB capture
  card, encoded by the same SSC30KQ (majestic .usbcam): channel 2, presets sent only for the .usbcam keys the
  firmware answers (camera_features probes usbBitrate/Size/Fps/GopSize → usb.controls) — NOT verified on
  hardware. Keys 1…0 act on the stream on the big screen (Main.keysChannel; its row on the top bar is marked).
  Simulation: presets only look real per stream (VideoPresetsRuntime.sim_choice; «Авто» follows the scenario),
  bitrate/fps follow them, a weak preset softens the picture; demo-night removed (two teaching streams).
  Map window: its buttons, strip, corner and the map's own buttons show only under the mouse; the drone's
  coordinates sit clear of the resize corner; the imagery credit moves above them in a narrow window.
  Thermal camera = analog → AV2USB capture card → SSC30KQ USB (docs/hardware/SSC30KQ_THERMAL_WIRING.md; an
  example, not a requirement — any FC/UARTs). Its presets: build_usb_ladder from the card's modes
  (v4l2-ctl --list-formats-ext → usb.modes, ≤720×576), 0.4…3 Mbit/s; size/fps sent only as one of the card's
  modes, else only the bitrate; «Обладнання» shows the card's modes and what the station can change.
  Firmware: official OpenIPC + our add-ons over SSH, no custom build unless official cannot do it.
  2.0.33: «Симуляція польотних показників» (was «Налаштування польотного екрану»): teaching video = real FPV
  flight (Idaho, Chauncy Earl, CC BY 3.0) as a seamless loop, data read from the picture
  (tools/build_demo_video.py → demo/demo-track.json, demo_track.py; each lap = a side of an octagon round
  the pilot, fields west of Kyiv). simulation.py: every data source (telemetry router, link monitor/doctor,
  Starlink, connections, camera features, FC link, controller, group ping, presets, DVR, broadcast) returns
  setupSim.values(name) while simulating; REC/LIVE only for show; flight log only with a real camera.
  Scenarios in 4 groups, combinable, pause, «Показати все по черзі»; videos misbehave per scenario (shader
  blocks/grain in picture.frag — "noise" is a reserved word there, stutter, freeze, black). Also in 2.0.33:
  taskbar icon (WM_SETICON + shortcut AppUserModelID, shortcut VERSION 4); camera icon for every video;
  window buttons hide on mouse leave (map over a window too); fit/fill button by the number; stream ⚙ =
  «Картинка» (brightness, contrast, saturation, shadows, sharpness, anti-fog; no 180°/mirror/quality; no
  stabilisation); ⧉ separate Windows window for every window incl. map; minimal half see-through sound
  panel; theme.glass for popups over the video; LIVE always beside REC. Next: the owner tests 2.0.33.
  2.0.32 (released, run 46788040470) contents:
  OSD tiles drag again in the app (made once, by count — the list is rebuilt on every telemetry sample);
  the map window moves by its strip and resizes (preventStealing: the map's own drag took the mouse);
  new windows stack top-right one under another; 4th ready layout «Усе стовпчиком праворуч»; one ✓ in
  the stream presets menu; stream icons: every video = camera (no USB plug; thermal too since 2026-12-02);
  OSD settings as six numbered cards, preset rename/copy/delete under «⋯»; «Польотні логи» with
  «Що записується ▸», the log adds roll/pitch, server ping, fps of extra streams, «Авто» switches with
  the reason, map marks (no GPS position); icons: AppUserModelID + window icon, the desktop shortcut
  remade (VERSION 3) with a fresh-named .ico copy, a package check for the icon; LICENSE (proprietary).
  First release from the public releases repo.
