# OSD, flight screen, windows, summary, home screen UI

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- SMALL DISPLAY = SMALLER SCALE BY ITSELF (owner 2026-12-31, «Помітно, на 17 %»; `screen_fit.py`, no setting). Less free room than
  1536×800 points = the scale goes down until there is that much, but a point stays ≥0.20 mm by the display's real size (EDID,
  `GetDpiForMonitor` raw; unknown or senseless = Windows' scale). «The window fits 1024×640» is stronger. 14″ 1920×1080 150 % →
  1.25; 1080p 100 % and 15.6″ 125 % unchanged; never under 1. Recording and broadcast are grabbed in display pixels: same size.
  PC 2: 1.25, seen on its real screen with rc11 (2027-01-01). Text that says something: 11–12 points, not 8–10.
- ITEMS MOVED BY A «parent: <id>» BINDING LIE IN THE REVERSE ORDER (bench 2.1.53, F11). The target's zoom window was all black since
  #929: its black rectangle lay on top. Now real children of `recorded`. The map had the same: the trail over the drone's arrow,
  the weather over home and the points; each item has its own `z` now. Several such items in one place: always a `z`. Only a test of
  the pixels sees it (`test_record_composite_qml.py`, needs a graphics card or Windows; Linux CI checks the order). NOT looked at
  on the drone.
- FOUR SMALL CHANGES OF THE LOOK (owner 2026-12-25, «роби всі чотири»; NOT looked at on the station): the card says «Ввести
  пароль ›», the reason is in its hint; a narrow chart puts «мін · сер · макс» on its own line (`UnifiedChart.statsBelow`, shared
  by charts side by side); one `CloseButton.qml` in every window, 10 px from the right edge (`pad` = the space the window leaves
  around its content, 16 in the windows in the middle); a long camera name takes two lines in the archive.
- F2 (restart the video) REMOVED (owner 2026-12-25, «прибери її»): the station restarts the video itself (`recoverPrimary`,
  untouched). `startSelected()` stays: «Почати політ» and that recovery use it.
- FLIGHT BAR, THE MOCKUPS THE OWNER APPROVED 2026-12-25 (offscreen only, NOT checked by hand, not with two stations):
  · A chip with the number of red and yellow messages at the message line's right end, from two on (`messageLineCount`).
  · The pilot has no strip over the video any more: `ViewersButton.qml`, an eye with the number of viewers on the bar; its list
    offers the drone. With «Чистий екран» the eye is hidden with the bar. `ControlHandover.qml` is the viewer's side only.
  · REC and LIVE: white off, green running, yellow with a trouble (`dvrRuntime.trouble`) or no address; never red. White house.
  · «Графіки потоків» = `SidebarIcon` kind «activity» (Tabler's shape, drawn), so the icon font is unchanged.
- R / F9 STOP THE RECORDING IN FLIGHT ONLY WHEN HELD 1 s (owner 2026-12-25; offscreen only, NOT checked by hand): `key_hold.py`
  (a QML Shortcut has no release), `recordKey()` in Main.qml. «In flight» = `mayBeArmed()`, as for «Вийти». Starting, the click on
  «● REC» and the radio's switch act at once. REFUSED by the owner the same day, do not propose again: the line under the bar
  going red for alarms other than the link; OSD figures moving away from the map or the camera 2 window.
- UI AUDIT 2.1.52, the fixes that needed no answer of the owner (for 2.1.53; checked off screen only, NOT on the drone):
  · «Чистий екран» opens the bar for every red message, those the bar itself makes too (`FlightBar.hasBad`).
  · The buttons of the bar and the side panel never take the keyboard (the space bar pressed REC again).
  · One battery threshold everywhere: the message's own (`station.alertThresholds.cellVoltageMin`) in «Обладнання», its chart,
    the check at «▶» and the trend; 0 = off everywhere. On the ground amber, in flight red.
  · Return modes: `flight_alerts.RETURN_MODES` = the OSD's «ДОДОМУ» words, kept equal by a test. MSP/CRSF still give no mode.
  · «Усе працює» only while every icon is calm (else the slot is empty); no controller data = amber on both, never «Летіти
    можна»; the station's restart of the camera is blue everywhere, the camera tile's dot too.
  · The map says «Немає інтернету…» after 3 tiles in a row not reached and asks one tile again every 10 s.
  · REFUSED by the owner (2026-12-24, «не роби цих змін»), do not propose again: denser windows over the video (`Theme.glass`
    0.72 stays) and the video's size buttons at the bottom right (they stay at the top left).
  · The rest of the windows (2026-12-24, off screen): in «Прошивка без мережі» the words and the picture scroll, «Далі» and the
    red message stay in sight; a narrow home header shows «Оновити» alone; the camera's ⚙ brings each question into view and
    forgets the stock-firmware question when another camera is opened; an own video window says «немає сигналу» too.
- AFTER 2.1.50, two owner remarks (2026-12-24; NOT checked on the station):
  · A standing or missing picture is red on «Зв’язок» AND «Обладнання» at once and stays so until the picture is back, also
    when the cause becomes known (`link_panel._places`). Every other red keeps one place (his radio = «Обладнання» only).
  · «Small map: a dark strip blinks at the left edge». Found: Qt asks for a tile only once it is on the map's view and
    draws nothing there until it has it (≈0,1 s from the station's own tile server); a tile that leaves the view before it
    came is cancelled and asked again next time. Fix (`FlightMap.qml`, `overscan`): every picture layer is one tile
    (256 px) larger than the map on each side and cut off by it; the items map is not zoomed out further than those layers
    can show. `pan(0, 0)` in `follow()` did nothing (Qt 6.8 returns at once) and is gone; the #771 fix is the by-hand
    follow. Measured (GPU render into memory, drawn tiles, server slowed to 0,1 s), frames with a bare edge, before → after:
    small map, jitter 16/240 → 0, slow drag 34/300 → 2; full screen 21/240 → 0, 24/300 → 0. NOT proven: that this is all
    of what his recording showed (why the side panel matters, and three blinks in 3 s). A zoom step or a jump further than
    one tile still loads in sight. Test: `test_flight_map_edge_qml.py` (no timing: the server stops answering).
  · Video delay, owner: «давай показувати тільки затримку по мережі». «Відео» on the top bar, its bar and arrow, the top
    of «Зв’язок», its tile and chart show `delay_split` «channel» only (half the ping, ONE WAY; «Керування» stays the
    command there and back). This PC's share, the smoothing and «Виміряти» are in the details, named. Thresholds moved
    with the number so colours turn where they did: ceiling 150 → 100 ms, «half of the normal over it» still counts
    VIDEO_PC_MS 50 (`link_panel`); chain and charts >100 amber, >250 red, now on the «Канал» link, not «ПК». The black
    box and the flight summary are unchanged (they keep the ping and the smoothing).
  · Top bar rows: larger names, numbers and arrow, and long state bars («розширити полоски стану»): 110 px at 1366
    (to 180 on a wider window), 60 at 125 %, 44 at 150 % (2.1.50: 48 / 34 / 34); a filled part is never under 9 px. The
    width follows the window only, so nothing moves with a message or a digit. The room came from the preset column
    (264 → 240), the gaps (2 px) and the icons (32): the message slot is not narrower than in 2.1.50 at
    1366, 1280, 1100 and at 125 / 150 % (on 1920 it is narrower, ≈865 px). Picture
    `docs/design/top-bar-rows-bylo-stalo.png` (drawn data). Still so: at 150 % on 1366 px the message slot is ≈45 px.
  · The decode probe was one frame too long: it did not send the relay's frame-end mark (`frame_flush`). It does now; a
    stored result of the old way is measured again (`decode_probe.METHOD`).
    Measured on the owner's PC (the real player class, video-card decoding, 3 runs of each): 47–54 ms before, 13–20 ms
    after. Of what is left ≈5 ms is decoding and hand-over, the rest the player's smoothing wait (10–30 ms,
    `frame_pacing`). `link_test.py` still adds its own constant 60 ms (encoder, decoder, screen): not changed.

- FLIGHT SCREEN TOP BAR (owner approved 2026-12-23, «так, роби панель за макетом», for 2.1.50; mockup
  `docs/design/windows-concept/4-flight-top-bar.html`; CI and offscreen only, NOT checked by hand or in flight):
  fixed places: preset · «Керування»/«Відео» (bar, ms, trend) · ONE message · «Графіки потоків» (plain) and «Зв’язок» (green / yellow for a trouble that does not stop the flight / red critical) (owner asked), Starlink and «Обладнання» icons · REC ·
  LIVE · help · «Вийти»; a 4 px line under the bar = the worst of the two channels. ONE CAUSE, ONE RED PLACE (a standing
  picture: two, see «AFTER 2.1.50» above): red only for no new frame (0,5 s) or commands not reaching the drone; what
  follows is grey or «—». ALL MESSAGES IN THE ONE SLOT
  (owner 2026-12-23): no ARM chip, «ARM заборонено: …» is a message; nothing more while its cause is already told. Model:
  `link_panel.py` (pure; thresholds are its constants, no setting), fed by `link_panel_runtime.py`; yellow = worse than
  this link's own normal (first 10 s) for 3 s, or picture delay over 150 ms; a colour holds 2 s. The FC failsafe time is
  not read by the station, so «commands lost» = the agent's hold/failsafe or no answer for ≈1,2 s. Tones: one on yellow,
  two on red (switch in «Звук з камери», or with the warnings on a camera without a microphone). The delay graph left the
  bar; «Графіки потоків» opens from «Зв’язок». NO ADVICE to the pilot in the messages (owner 2026-12-23): only what
  happened; camera 2 that stopped sending is told in yellow («Камера 2 не шле відео», after 3 s); REC and LIVE are narrow and never change size (the time is under the word), «Вийти» is a house (to the home screen); in «Чистий екран» the line stays at the top edge when the bar is hidden; an action is named only when something is to be pressed in the station. The ground warning of a low (not
  charged) battery is told only before the first arm of the flight; in flight the low voltage is told as before.
- INTERFACE AUDIT OF 2.1.48 (owner «yes» to every item, 2026-12-23, for 2.1.49; CI and offscreen only, NOT checked by hand):
  one «Прибрати пристрій» offline; «Зв’язок» never green without video; every number once in «Обладнання»; camera passwords and
  «Зробити копію» only when not in the cloud and something is not saved; DVR only MP4; no «Запустити відео» over the video, no
  «Звіти» tab (its folder button is at the foot of the flight log), no list of non-camera addresses; questions are `AskPopup`
  (never a Dialog's Yes / No / Cancel); «✕», «Локальна», «FPV Uhyliant»; QML gets only the objects it reads.
  Kept on purpose: station settings tabs «Відеопотоки» / «Пульт» / «OSD» (without a drone the flight screen cannot be opened).
- BENCH 2.1.47, SMALL ONES (2026-12-22, for 2.1.48; NOT checked by hand or on a drone; a failing test was written first for each):
  * HEIGHT (bug 5): `ground_height.GroundHeight` for MSP (Betaflight, INAV) and MAVLink (ArduPilot, PX4): a drone that has not
    armed yet is at 0 (the barometer drifts 1–2 m; a Betaflight with GPS gives its height over the sea until it arms); after a
    landing 0 when within 3 m of the take-off height, else the real one (a roof, a disarm in the air). Armed, or the arm state
    not known / older than 3 s → never touched. So a drone lifted by hand before the first arming shows 0 too. CRSF telemetry has
    only the GPS height over the sea: unchanged.
  * «ОЧІКУВАНО» OVER A HANG (bug 4): one order of the station explains ONE restart, the first after it. A boot (or a loss) after
    the camera had answered again is judged by itself (`camera_blackbox._ordered`, `camera_journal.back_after_restart`), in both
    reports and in the flight's event, so the summary does not call the hang planned either.
  * YELLOW FOR 0,1 s (bug 7; it was 55 ms, 4 frames): one pause counts from 200 ms (`flight_verdict.DISTURBED_SEEN_MS`, was 50);
    short ones in a row still count from 0,5 s together.
  * GREEN DOT AT «ПОЛЬОТНИК: НЕМАЄ ДАНИХ» (bug 8): while the camera restarts and until the data come the row is grey («чекаю дані
    польотника»), also for a controller not seen before.
  * «ВІК КОМАНД ПУЛЬТА НА ДРОНІ» (bug 9): «— мс зараз» when nothing is sent (`UnifiedChart.live`); the line of the last flight stays.
  * CLOSING THE STATION (bug 10): a camera read that ends after the closing is no crash report (`ConnectionsRuntime._tell`).
- BENCH 2.1.46, SCREENS AND SUMMARY (2026-12-22, released in 2.1.47; NOT checked by hand): HEIGHT on the OSD is only the one over the
  take-off point (MSP_ALTITUDE, or GPS height minus the height at arming; MAVLink GLOBAL_POSITION_INT, VFR_HUD only when a
  controller never sends it): the height over the sea never takes turns with it. SUMMARY: a battery taken off with the
  drone known disarmed is no failure (`flight_verdict.ground_power_offs`); a camera boot from before «▶» neither; one camera
  that answers at two addresses = one restart (`_once_per_camera`, by the boot time); a dish outage is not blamed for a LAN
  flight. `flight_log.SUMMARY_VERSION` 4: old flights are recounted when opened. HOME: «Пульт» asks for no attention when nothing
  is wrong, live cameras stand first. CLOSING the station with the motors on says what will happen to the drone.
  «КАМЕРУ 2 НЕ ВИДНО» (owner's addition, `second_camera.py`): remembered per drone (any USB video device), one calm line on the
  home screen and in «Обладнання», «Прибрати» ends it, black box + journal, never red, never closes «▶».
- BENCH 2.1.45, WINDOWS (2026-12-22, released in 2.1.46; NOT checked by hand): the zoom window lies over the main video's buttons
  (z 29.2: Qt gives the hover only to the topmost item), its hint lies under its own buttons. `StillTimer.qml` instead of
  `Timer.restart()` for «shown while the mouse moves»: restart() toggles `running`, the buttons were hidden and shown at every
  move and lost their hover. `HoverHint` wraps at 380 px. `UnifiedChart`: «—» for «зараз» when the newest point has no value
  and no link. The WireGuard icon: at home an address that did not answer is asked again in 15 s (`camera_journal.OTHER_RETRY_S`), one
  that answered every 5 min. The radio is «не підключено» only after a 3 s first look. The record's firmware = what the
  camera itself said last (`devices.note_firmware`). A resting camera has no к/с in ⚙. `extra_windows`: the store's file is
  looked at every 2 s in a thread, never on the GUI thread.
- «НАЛАШТУВАННЯ СТАНЦІЇ» (owner 2026-12-16): «Польотний екран» removed; Пульт · OSD · Відеопотоки · Запис відео ·
  Трансляція · Перенесення даних. «OSD» = OsdSettingsPanel in the hub; «Відеопотоки» = VideoPresetsPanel (inHub) with
  StreamCameras on top (Камера 1 / Камера 2 · USB; a camera not connected keeps the choice: videoPresets.chooseCamera,
  secondPresets.chooseCamera). The setup mode (flight screen without a drone) opens only from OSD → «Розставити».
  NOT verified on a camera.
- «Запис відео» and «Трансляція» pages (owner 2026-12-16, «під новий загальний стиль»): verdict card on top,
  SettingCard groups with SettingRow segmented controls, long texts under ⓘ; «Камера 2 · USB» instead of «USB-відео»;
  format and folder folded under «Додатково».

- Home card messages (owner 2026-12-16): only what that camera's ⚙ configures or diagnoses (ID line, «Летить: …», preparation/update, UDP firewall; list held by `test_navigation_ui_policy`). No flight controller, radio, Starlink, internet or server states: flight screen and their own windows.
- Home cards (2026-12-16, owner on 2.1.31): `ConnectionsRuntime.presence` = online / checking (≤8 s after start: grey pulsing dot, not folded) / offline; only a real answer (SSH/agent or video) counts, not a port proven open. «Готую камеру…» shows only after the camera answered (`blockFor` «waiting» = no text, flight still waits). Not run in the real app window.
- «Налаштування польотного екрана» replaces the simulation (owner, 2026-12-05, option «А»: plan «так»,
  Starlink = fake dish on the virtual camera, background = a real drone photo «Поле з дрона», public domain USDA,
  tools/build_setup_background.py → setup-field*.jpg; NOT released): PR 1 done — sample values stand still (no
  flight, no tour/pause, no teaching video; the mp4s are no longer packaged); no panel over the video (owner,
  option «А»): the normal flight bar with «OSD, пресети, пороги» (in place of «⚠ Втрачено») and «⏏ Вийти», a small
  note «Налаштування екрана — дрона немає» in the bottom-right corner; the warning buttons are gone. ALL simulation
  removed (owner «також повністю прибрати всі симуляції звідси», PR #292): setup_sim.py, simulation.py (the
  Simulated mixin of 17 data sources), demo_track.py gone; setup_screen.py gives only still OSD sample numbers (no
  position: no map/track); the bar, «Зв’язок», «Обладнання», sound, REC/LIVE show the real state. Kept: the photo
  and the layout windows (extraWindows demo: Кам 1 / тепловізор as still photos). PR 2 done (owner chose
  «Віртуальний на MAVLink»): the virtual camera's flight controller (fakefc.py) speaks MAVLink 2 like ArduCopter
  (heartbeat/mode, battery, GPS, position, attitude, home, RC; takes the agent's RC_CHANNELS_OVERRIDE) and flies;
  12 scenarios (scenarios.py; console `сценарій <key> [вимк]`, /vcam/state «scenarios», «virtual»: true):
  політ, втрати відео 5 %, обрив 10 с, затримка 300 мс, втрати керування 20 %, батарея, без GPS, далеко,
  failsafe (RTL home, lands), дисарм (falls), перегрів 90 °C, камера вимкнулась 20 с; «Втрачено» = the real
  button. The station (virtual_camera_link.py) asks only the active camera on a private IPv4, port 8099, every
  2 s / 30 s; a purple «ВІРТУАЛЬНА КАМЕРА · Сценарії» panel on the flight screen only then. e2e 43 checks.
  LATER: Betaflight over MSP lacks home distance, battery %/cells and FAILSAFE in the station (MSP 106/108/
  109/130/STATUS flags). Next: PR 3 fake Starlink dish in the virtual camera (station must find a dish not only
  at 192.168.100.1). The OSD horizon (pitch 0, centre) does not lie on the photo's horizon (≈28 % from the top).
- FC OSD ON THE WHOLE VIDEO (owner, 2026-12-07: «завжди осд на ввесь екран», no switch; NOT released, NOT verified on
  hardware): OsdOverlay.fcArea = the visible picture of its videoItem (VideoOutput contentRect / Image painted box, mapped;
  the whole overlay without video); the DisplayPort grid (any canvas) covers it edge to edge, the picture is drawn with
  cells of the video's shape («image://fcosd/<frame>/<colour>/<outline>/<cell shape ‰>», osd_displayport.cell_width),
  characters keep their shape centred in a cell. «Що показувати» = exactly three (owner): «OSD як на польотнику» (fc) /
  «OSD польотника + OSD станції» (both) / «Тільки OSD станції» (station); the old «Лише OSD у відео» (video) becomes fc.
  In «both» the station's corner tiles can lie over the FC's corner elements (both now reach the edges).
- FC OSD = REAL OSD FONTS (owner 2026-12-08: the TTF look-alikes of 2.0.65 rejected, «прибери відображення, та виправ
  шрифти», «А» + «якісні цифрові шрифти»; NOT released, goes with the next release; NOT verified on the drone). Every
  cell is the glyph of its code (page × 256 + code) from a glyph sheet (osd_fonts.py; DisplayPortScreen keeps codes,
  ``lines`` still uses osd_symbols). Built in (tools/build_osd_fonts.py, pinned commits + SHA-256, fonts/LICENSES.md):
  HD = the HDZero goggles' own BTFL/INAV/ARDU sheets 24×36 + 36×54 (MIT; BMP→PNG same pixels, grey 127 transparent)
  + INAV's own HD font (inav-configurator resources/osd/digital, GPL; per-glyph PNGs composed by the build tool,
  default HD for INAV);
  analogue = Betaflight / INAV (512) / ArduPilot .mcm unchanged (GPL-3.0, GPL-3.0.txt). Checked and NOT used:
  msp-osd and ArduPilot's Walksnail packs = SNEAKY_FPV designs (permission for those projects only); Betaflight has no
  HD font of its own. «Автоматично» (default)
  = the controller's firmware (MSP_FC_VARIANT, fcOsd.variant), HD set on a grid wider than 30 columns; the sheet
  nearest to the cell's screen height (address part 6, steps of 6 px), .mcm pixels enlarged whole. Colour «Як у
  шрифті» (default) / white…red / own = multiply tint; outline «Як у шрифті» / thicker black / shadow / dark box;
  opacity. Card 3 has no preview and NO loading of own fonts (owner «не потрібно кнопку», PR #429's loader removed);
  a built-in font for another FC than the connected one: amber «Цей шрифт для …, а польотник — …». Address
  «image://fcosd/<frame>/<rrggbb | font>/<outline>/<cell ‰>/<font>/<cell px>». Changelog line for the release: «OSD польотника малюється справжніми шрифтами OSD, як в
  окулярах: HD-шрифти HDZero і INAV, шрифти Betaflight / INAV / ArduPilot; шрифт підбирається під польотник сам.»
  TRIMMED (owner 2026-12-09: «прибрати лишні шрифти, залишити самі топові, та оптимізувати вікно налаштування осд»; «6
  шрифтів» + window «від вибору в пункті 2 має мінятися налаштування в 3»; NOT released): 18 → 6 fonts, one HD + one
  analogue «clarity» per firmware (hdzero-btfl, bf-clarity, inav-hd, inav-clarity, hdzero-ardu, ardu-clarity); the
  PILOT chooses the font (owner «шрифт обирає не станція, а користувач»): «Шрифт» = «Як у польотника» (default) + the 6,
  for the FC OSD and the tiles; amber warning when it is another firmware's font. OSD settings: cards 3+4 → «3 · Вигляд OSD» showing only what card 2 shows (FC:
  font line + colour + outline; tiles: colour + size; both: all), one colour row for both (Авто / white / yellow / green /
  cyan), outline Звичайне / Товще / Темна підкладка; gone: own/red colour, FC opacity, «М’яка тінь», station outline
  switch (tiles always outlined), «Де стоять спочатку», marks' thickness (follows size) and opacity, «Банок в
  акумуляторі» (the FC's cellCount first). Old looks/presets: retired values → defaults (osd_fonts._RETIRED).
  Changelog line: «Налаштування OSD простіші: залишено 6 найкращих шрифтів OSD (стандартно — як у польотника), картка
  «Вигляд OSD» показує лише те, що вибрано в «Що показувати»; плитки станції — тим самим шрифтом OSD.»
  Station tiles in the same OSD font (owner «Плитки станції тим самим шрифтом» → «Шрифт OSD, коротко»): short Latin
  lines (OsdOverlay.osdLine: «16.4V 87%», «ALT 125M», «IP 32MS 0.0%», «CTL 14MS 0.4%»), image://osdtext (the FC's HD set,
  ForceAsynchronousImageLoading; source only after Component.onCompleted, else a deadlock on Python's lock); without
  the provider (tests) the Ukrainian Text as before. Default station colour «Авто» (owner kept «OSD як на польотнику»).
- «НАЛАШТУВАННЯ OSD» REDESIGN (owner 2026-12-10, 5 points; goes with 2.1.14; NOT verified on hardware): live preview
  (the real OsdOverlay at 960×540 scaled, over videoOut's live picture or setup-field.jpg; no drone = setupScreen.sample);
  4 cards «Що показувати / Вигляд / Елементи / Попередження», preset in the header (＋ ⋯); reticle/horizon look and the
  logo are rows of «Елементи». Element registry src/app/osd_elements.py (name, short, group flight/link/power/camera,
  needs → grey reason, shown, style, hint): ELEMENT_NAMES and defaults come from it, new elements = one entry there.
  Source «auto» (default): FC DisplayPort OSD when sent, else tiles. Battery thresholds from the FC by itself
  (flight_alerts.fc_thresholds): MSP 130 cell count + MSP 32 BATTERY_CONFIG warning V/cell (now polled; agent MSP_READS
  +32), MAVLink BATT_LOW_VOLT/BATT_LOW_MAH/BATT_CAPACITY when PARAM_VALUE goes by; Station.alertThresholds = pilot's
  typed («manual», per preset in alerts.manual) > FC's > defaults; «↺ з польотника» = useFcAlert; «Стандартні пороги»
  gone. Test day: MSP 32 on the owner's Betaflight, the preview CPU while the window is open.
- LOGO OVER THE VIDEO (owner 2026-12-09; NOT released): «Налаштування OSD» → card «7 · Логотип»: one PNG (transparency)
  or SVG, the station keeps its own copy (osd_logo.py, ACCOUNT_DATA/osd-logo.json with the picture in base64 →
  station_backup.SERVER_FILES, «Перенесення даних»); a free corner by itself (bottom-right, top-right, bottom-left,
  top-left; never on a station tile or the FC's OSD: DisplayPortScreen.busy), dragged only with «Розставити елементи»
  («Повернути у вільний кут»); size 3–40 % of the width (10 %), opacity 10–100 % (80 %); «на екрані / у записі польоту /
  у трансляції» (default recording + broadcast). Main.qml recordComposite: OsdLogo follows the screen's logo; with
  recording and broadcast wanting it differently two grabs a tick. Changelog line: «Свій логотип на відео: у записі
  польоту, у трансляції або на екрані; станція сама ставить його у вільний кут.»
- WINDOWS NEVER OVERLAP (owner, 2026-12-07, screenshot: the map over the zone; PR #403 merged, NOT released): the
  cause was «Вільне розміщення» allowing overlap. window_layout.py places every flight-screen window (zone, map, camera
  streams): new = top-right then down (zone bottom-right); a drop snaps to edges and neighbours (also while dragging),
  covered windows move aside (dropped right onto one = swap), no room = the drop goes to the nearest free place; resize
  stops at a neighbour (maxWidth); area change / saved overlaps / no room = all smaller together, then tiled.
  «Розкладки вікон» REMOVED (owner 2026-12-09: «просто прибери вікно і все»; NOT released): LayoutsPanel.qml, its
  side-panel tile, saved/ready layouts, «Як минулого разу» and «Вільне розміщення» (free_drop) gone; the station only
  remembers the last session's windows (restoreSession) and places them itself. Changelog line: «Вікно «Розкладки
  вікон» прибрано: станція сама запам’ятовує й розставляє вікна.»
- CAMERA ⚙ FOR UHILES (owner «Б», 2026-12-08; NOT released, goes with the next release; NOT verified on hardware):
  CameraSettingsDialog for our firmware = nothing typed: one status line (cameraAgent.healthFor: link, chip °C,
  CPU, uptime, bitrate + fps; «—» unknown; numbers only for the camera the agent runs on), «Тип підключення»
  Локальна мережа / WireGuard / IPv6 (connectionsRuntime.select, greyed with the reason), read-only «Зв’язок»
  (connectionsRuntime.linksFor: LAN / WireGuard / IPv6 + «Відео зараз іде»), «Польотник» (fcLink.lineFor),
  «Прошивка камери» only as «Оновити прошивку» when camera_prepare says «update» (cameraAdd.update). No ZeroTier,
  «Адреса станції», port or bind for Uhiles; the facts summary drops «ZeroTier немає» for variant uhyliant.
  Official OpenIPC cameras keep their fields. Changelog line (add with the version bump): «Налаштування камери з
  прошивкою Uhiles: без полів для введення — станція показує стан камери, зв’язок, куди йде відео, польотник;
  тип підключення вибирається тут же».
- «ПІДСУМОК ПОЛЬОТУ» REWORKED (owner chose points 1, 2, 4, 6, 7, 2026-12-08; NOT released, goes with the next release):
  flight_verdict.py = the verdict + cause lines (thresholds there): red «Серйозні збої» = >5 s without video (one
  outage or in total), the camera gone/restarted («Камера зникла»: camera_blackbox.cameraEvent → blackBox.noteCamera;
  one the station itself restarted is no failure), failsafe, video never came; amber «Були збої» = any other cause
  line; green = none → the window too (owner 2026-12-11: after EVERY flight ≥ SHORT_FLIGHT_S 20 s, «✓ Політ без
  проблем», no cause lines; the 5-s FlightOkNotice is gone). One line per cause with
  its time, duplicates merged («21:11 — камера зависла і перезапустилась сама (без відео 25 с)»); packet loss only
  when the picture really paused/hid frames (frozenMs/hiddenFrames); flight alerts (sample «alerts», far-from-home
  skipped) and preflight problems (problemFound → notePreflight) are causes too; video lost at the very end while
  known disarmed = not counted (no FC: amber «наприкінці»); the first seconds before any picture are no outage.
  Tiles: тривалість · без відео · кадри · затримка; «Найбільші втрати» and «Де обривався» gone; «⚠ Втрачено» on the
  left, both log buttons kept. Changelog line: «Підсумок польоту: одразу видно, чи все гаразд (зелений / жовтий /
  червоний), справжні причини збоїв із часом, цифри плитками; політ без проблем — лише коротке повідомлення.»
- STATION FIXES FROM «ТЕСТИ 2.1.2» (2026-12-09; NOT released): «Підсумок польоту»: a flight with no video at all =
  «Без відео» its whole length («відео не було весь політ»); a camera restart with no «Камера зникла» in the flight
  (lost before the start, or no agent: camera_blackbox now sees the boot time in camera_pace move on >10 s, reads the
  reason from uh-lastboot) is a red cause; the station's own reboot stays «expected» on the «back» too. Screen stalls:
  the speakers (QAudioSink start ≈0.5 s, writes) live in their own QThread (camera_audio.ThreadedSink); the map's
  Loader is asynchronous and restoreSession tells QML once. FlightBar Starlink hint via id. SSH logins with the agent
  answering: fc_link's SSH reader got «wait» (FC port speed, camera load 12) and logged in every 30 s → now it waits
  for the agent's own uptime/load (≥120 s apart, ≤10 min); camera_photo keeps one login between photos (KeptLogin,
  closed 30 s after the last); every login's journal line names its thread («так · fc-link»).
  Sound: 10 s of pure digital silence (peak ≤4) = «камера шле тишу — мабуть, немає мікрофона», the tile hides, back
  with real sound. That silent Opus costs ≈19 kbit/s on a LAN / ≈43 over WireGuard (50 packets/s of 8 B + headers):
  built 2026-12-10 as Opus DTX (see «SOUND DTX» at the top).
- SMALL FIXES FROM «ТЕСТИ 2.1.3» (NOT released): «Вийти» closes the flight bar's side sheets (Main.qml closeFlightSheets:
  «Обладнання» stayed open on the home screen); FlightOkNotice's click is a TapHandler (no anchors warning in its Row);
  SSH back-off (camera_setup: after the update's reboot the camera refused ~3 logins a second, «1 fails», several
  pollers with their own logins): after a refusal every login to that camera waits its turn, one at a time, 1→2→4→8 s,
  a login it takes clears it, worker threads only. Which poller tried is not proven (no station journal from then):
  look at the camera's logread after the next update.
- FEWER BUTTONS (owner, 2026-12-05; DONE, released in 2.0.49; NOT verified on hardware): the
  flight bar unchanged except «Пульт» left it. «Обладнання» (HardwarePanel) = state only, no buttons; «Пульт» is a
  line whose ▸ opens ControllerPanel (CompactLine.opens). The camera's ⚙ on the home card (CameraSettingsDialog,
  now scrolls) has «Обслуговування»: «Перевірити камеру» (cameraGuard.checkFor), «Підготувати ще раз» (only when
  «Підготовка» has ✗ or preparation failed), «⟳ Перезавантажити камеру» (asks first; cameraGuard.rebootFor: on
  the home screen «no FC data at all» counts as the ground, the UART audit's rule `not_armed`; the flight screen's
  reboot rule unchanged), «Перевірити UART» / «Задати порт вручну…» (fcLink.auditUartsFor / setManualFor, only
  while fcLink.hasFcFor(id) is false); results shown only for that camera (reportFor / uartAuditFor); nothing
  while someone in the group flies it. «Почати політ» / «▶ Політ» wait for «Підготовка камери»
  (cameraPrepare.blockFor: «Готую камеру…» amber / red reason under the card's name; no wait for a camera outside
  the station's network, a build without the agent, and never for a flight controller). At «Почати політ» the
  station runs the daily checks silently (preflight_check.py: 20 s link test, then link «bad», battery <3,5 В/банку
  or <20 %, no GPS fix (not CRSF), Starlink blocked; no FC = no battery/GPS problem); «Передпольотна перевірка»
  opens only on a problem, with a red box of what was found. «✓ Підготовка до польоту» and every «Звіт…» button
  are gone («Зв’язок» keeps only a «Виправлення» line when a safe fix exists; HardwareE2EPanel deleted, the runtime
  stays for FirmwareCenter). «Польотні логи» → tab «Звіти» (ReportsPanel, station_reports.py, DATA/reports, newest
  100): the camera before/after every flashing (network update: firmware_update_session states; adapter/
  programmer: camera_flash «flash» step) with the station's diagnostics, crash reports (DATA/crash-reports), a link
  report after a flight with outages or a silent-check problem. A click opens the file.
  No flight controller = a warning, never a block (owner: «якщо польотника не бачить то попередження»): the home
  card says «⚠ Польотник не видно: політ без телеметрії» while fcLink.hasFcFor(id) is false; «Обладнання» →
  «Польотник» is amber «польотник не видно · політ без телеметрії» until its data were seen in this flight (red
  only when seen and then lost, flightAlerts.telemetrySeen). The silent preflight does not open for it.
- The ⚙ of a camera that is not online (owner, 2026-12-05; NOT released): only «Не в мережі · востаннє бачили HH:MM
  за адресою X» (date when not today; «ще не бачили»), the name, «В архів», «Видалити» (asks; devices.forgetDevice =
  forgotten completely, as from the archive); the rest returns live when it answers. Last seen = every connection
  that answers (connections_runtime → devices.noteSeen: in memory, on disk ≤1×/min, column last_seen_address).
- «Вказати IP» (owner, 2026-12-05, option «Б» after a screen recording; NOT released): «Пристрої» → «Додати
  вручну» shows one action button at a time, never a disabled one: «Перевірити» (Enter too; «Перевіряю…» while
  checking) → after a good check «Додати» with the result once («✓ OpenIPC · платформа · сенсор · прошивка»;
  editing the address goes back) → «✓ Камеру додано на головний екран» once + «Готово» («Підготовка камери» runs
  by itself); an error = red reason + «Спробувати ще раз»; login needed = «Ввести логін». «Закрити» always.
- «Пристрої» window = search + found devices only (owner, 2026-12-05, option «А»; NOT released): the «МОЇ
  ПРИСТРОЇ» section (saved devices, «Відомості», «Зробити активною») left it — saved devices live only on the home
  screen (▶ / ⚙ on the card). Then (owner «А»): only recognised cameras get a card (only «Додати», no «Відомості»);
  routers/PCs fold into «Є ще N пристроїв, не схожих на камеру ▸»; the search frame = one line («Шукаю…» /
  «Знайдено камер: N») + «Шукати ще раз»; no subtitle; «Вказати IP вручну», «Прошити через адаптер» and the
  camera-simulator are small links at the bottom.
- «Пристрої», what was found (owner, 2027-01-01, «повний рядок»; replaces «no technical line» of 2026-12-23): ONE row a camera
  (`found_rows.py`, property `devicesModel.foundRows`): its own code, chip · sensor · firmware, LAN address and «також через
  тунель», its group, the other station on it. Joined by chip serial, then the id on the camera, then the MAC (a MAC joins
  only LAN + tunnel: factory MACs repeat). «у польоті» only when the flight controller says armed: the camera keeps naming a
  station as its pilot after its flight screen is closed, so otherwise «на зв’язку». Unknown = not said.
- "+ Додати камеру" with automatic flashing and built-in checks; camera ⚙ (FC port/baud, plugins later).
- Імовірна зона приземлення: read-only OSD-картка (кнопка в лівій панелі, off за замовчуванням,
  стан зберігається). Оцінка області за виміряним вектором швидкості, вертикальною швидкістю, висотою
  над точкою зльоту й вітром (поки прогноз). На відео — кружечок, що зсувається за напрямком зносу (припущення: камера дивиться вперед, FOV 120°; карта виключена). Лишилося: реальний terrain/AGL, виміряний вітер, модель опору.
  2.1.36: без GPS — «грубий прогноз» з нахилу (#763), хрестик у центрі (#762). DEFERRED (owner «Пізніше», 2026-12-17):
  точний прогноз для Betaflight з GPS — зібрати вектор швидкості з ground speed + course (MSP_RAW_GPS), зараз там завжди грубий.

- «Польоти» window (2026-12-16): one count of breaks — flight_verdict.breaks() — for the badge, tiles and recovery lines;
  what the window shows is flight_journal.py; summary.json has `v` (older ones are recounted from seconds.jsonl once).
- «Відео» and «Звіти» (2026-12-16): video_library.py (first frames cached in <account data>/video-thumbs, disk estimate from the chosen quality);
  station_reports.details()/copyForClaude() (bundle redaction + Windows user name hidden).
- Window resize (owner 2026-12-16): ONLY the video windows, the map and the target zoom window resize, by any edge or
  corner into any shape (the picture fits inside), and only when unlocked (🔒 button, locked by default, per window).
  Edges stick ~10 px to the screen and other windows (window_layout.resize, ResizeHandles.qml); size/place/lock are
  remembered (extra_windows.json per camera; targetLook.zoomW/H/Locked). Data windows are never resizable; no
  double-click reset. Moving is as before (the zoom window still goes to a corner).
- Window outline and shape (owner 2026-12-16, after 2.1.32): locked = no border, only a shadow; unlocked = 1 px line
  under the mouse, fades 2 s after it (WindowEdge.qml). A video window takes its picture's shape after a resize and by
  itself (window_layout.keep_aspect); Shift while resizing keeps a free shape (`free`, remembered). The map stays free;
  the zoom window always fills. NOT verified on hardware: in the owner's screenshot camera 2 had black bands at the
  bottom and right ONLY, which a window of another shape cannot make (it centres the picture); if they remain, they are
  inside the USB camera's picture (the station draws a whole frame of another shape or size correctly, checked here).

- Flight bar, 2026-12-16 (owner): the three state tiles are one size (184×44, narrow 128×44; «(+N)» never cut, the whole
  value at the end of the hint, #711). No banners over the video any more: TopNotes.qml is gone; FlightMessages.qml lists
  what they said (Starlink take-off ban, flight alert incl. «Камера гаряча», link lost/worse/back, held frame, capture hint,
  display gone) and MessageLine.qml in the bar (between the delay graph and «Зв’язок») shows the most serious one with
  «+N»; a click lists all with times. A red message shows the bar even in «Чистий екран». Events/black box unchanged.
  The audio and stream-picture windows open beside their sidebar tile (#708).
- «Графіки потоків» (owner 2026-12-16): a click on the flight bar's delay graph (hand cursor, «Більше графіків») opens
  StreamChartsSheet/StreamChartsPanel: Затримка, Втрати, Швидкість (+ dashed preset targets per camera), Кадри, Starlink
  вниз/вгору (dish history), Пінг дрон/сервер, Температура камери (dashed at camera_temp.EASE_C); 15 min, outage bands.
  link_watch.history gained fps/fps2/target/target2/ping/server/temp (EXTRA); no dish / no temperature = chart hidden.
- Camera 2 window lost its size on re-entry (owner on 2.1.32): the USB device is reported a moment after the flight
  screen opens, so «Камера 2 · USB» is not restored with the session but later. Every window's last place is now kept
  per stream on each change (extra-windows.json «closed») and a late or reconnected window comes back from it (with
  zoom and full screen). Not run in the real app window.
- SMALL SCREEN, what was cut or covered (audit 2026-12-31): two side windows only where each gets its `needWidth` (else the newer
  one); Starlink is one column under 1400 points; a long side window shows its scroll bar while something is below. LEFT: long camera
  names are still cut on the home cards (F7): the compact 370 px card is the owner's (2026-12-16, a test holds it). LEFT: a new window still opens in the top right corner over the OSD
  satellites (owner's corner, 2026-12-10).
