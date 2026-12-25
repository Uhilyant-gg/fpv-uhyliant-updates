# Video, presets, picture, sound, zone and target lock

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- «СУПРОВІД ОБ’ЄКТА» = THE TARGET FUNCTION FOLLOWS MOVING OBJECTS (owner 2026-12-25: new name for «Захват цілі», «має
  вести рухомі об’єкти»; for 2.1.54; NOT released, NOT verified on the drone or on the station's live video). RENAME: every
  user-visible «Захват цілі» / «захват» / «ціль» of the function → «Супровід об’єкта» / «супровід» / «об’єкт» (tile and
  ⚙ in StreamsSidebar.qml, HotkeyList.qml «Відео і супровід», Main.qml, TargetZoom.qml, controller_actions.py, target_look.py
  mode «Вести об’єкт», camera_zone.py info, HardwarePanel.qml); identifiers and the changelog history are as they were;
  «карта захоплення» (capture card) untouched. Line for the release's changelog.json: «„Захват цілі“ тепер „Супровід
  об’єкта“: станція веде об’єкт, на який ви клікнули, також коли він сам рухається (машина, людина), а не лише місце на
  землі. Загублений об’єкт шукає вздовж його руху, у кількох розмірах і поворотах.»
  HOW (option «В», no new setting or button): object_tracker.TargetTracker inside ZoneTrackerRuntime (same thread rules:
  only the tracker's thread touches it; offer() now hands the frame's own luma — a no-copy view of the Y plane — with
  every frame). It runs the ground tracker (zone_tracker.ZoneTracker, unchanged for still ground) and beside it an
  object-sized look taken on the frame's own pixels (thing_size: the smallest blob under the click; Gaussian-weighted
  NCC; prediction = the ground's motion + the object's own; the look renewed in sure frames and anchored to the look at
  the click; hidden = goes on as it moved up to COAST frames, then «шукаю…» and a search along its way at several
  sizes). The station takes the object's place once its look is surely away from the ground point (or the ground
  tracker lost it while the object's look held). ZoneTracker._find_again: each search that does not find the target as
  it was lost also tries one of FIND_TRIES (bigger, smaller, turned ±0.22 rad) and then retakes the look.
  BENCH (tools/target_bench, README_UA.md; before = `was`, origin/main's tracker; after = `obj`): real footage with a
  moving car and a moving drone (two CC BY 3.0 Commons clips, 9 hand-marked segments, `real_clips.json`, found on the
  owner's word «відео знайди в інтернеті, там має рухатися дрон і рухатися об’єкт»): on the object 73 → 95 %, lost
  31 → 0 %. Made-up moving scenes (14 kinds × 4 stills, known truth): on the object 9 → 56 %, lost 9 → 9 %.
  Still ground (56 scenes = 7 kinds × 8 stills): on target 85 → 90 %, lost 9 → 6 %, no scene worse (roll 56 → 75 %,
  vibration 88 → 95 %, approach 74 → 82 %); hover: the mark a little livelier (window shake 0.8 → 1.7 %). Cost a
  frame (median, the bench PC while other cores drew scenes): moving 3.6 → 4.1 ms, still 3.0 → 3.9 ms, p95 6.6 ms; in
  the tracker's own thread, the newest frame only. NOT measured on a weak laptop.
  WEAK: an object under ~6 px of the frame, one that looks like its ground (12 %), the camera following it with
  vibration (29 %), a walker (33 %). Its size is measured once at the click (re-measuring crept by itself).
  NOT MEASURED: VitTrack (option «Б») — no onnxruntime wheel for the dev PC's Python 3.15 and no model file; its
  2026-12-17 numbers on still scenes were worse than the template, so it is not shipped.
  TEST DAY (owner, drone on the ground or in the air): click a walking person and a driving car — the frame and the
  zoom window go with them; a car passing behind a tree is taken up again; a click on plain ground or a roof holds as
  before; the tile and ⚙ read «Супровід об’єкта».
- THE SPARE RECORDER RUNS IN A PROCESS OF ITS OWN, QT'S RECORDER IS GONE (2026-12-25, for 2.1.54; NOT flown, NOT on the drone).
  Up to 2.1.53 a record whose encoder failed went on in Qt's recorder inside the station, and that one can crash its process
  (CI job 159766229047, exit −11; «The crash» below): the end of the controls. Now (`dvr_spare.py` in the station, `recorder_helper.py` in the helper):
  · `DvrRuntime._fall_back` starts `FPV-Uhyliant.exe --recorder-helper` (dispatched first thing in `main.py`: no Qt, window, settings
    or network), sends it the pictures and the sound through its standard input, and it writes the same crash-safe MP4
    (`record_writer.py`, shared with `dvr_own`). First the pictures the failed recorder gave back, so none is lost at that change.
  · Encoders: `h264_mf` (Windows' own, software), then the graphics card's, last FFmpeg's `mpeg4` (LGPL, needs nothing of the
    PC), without those that failed in this record or in their trial. No trial here: Qt's recorder had none either.
  · The helper crashes, is killed, or no picture comes out for 5 s: the next helper with the next encoder and a new file (4 at
    most); the cut file is mended after the record. No encoder left = the record stops: «Запис перервано. Збережено: …».
    Said in flight: «Запис продовжується в новому файлі.»; after it «Запис збережено у двох файлах: …». Black box: `record-fallback`.
  · A helper that is too slow gets fewer pictures (what waits: 180 pictures and 512 MB at most, never over a quarter of the free memory; 10 s after its
    start 60 pictures and 192 MB); the screen's thread only puts a reference in a line.
  · No orphan: the station's end of the pipe is its life, and one step longer than 20 s ends it by a guard outside Python.
    Priority: Windows' ordinary class, below the flying station's. No «program stopped working» window.
  · Why not a second try inside the station: it helps when an encoder says no, not when native code crashes (a driver's access
    violation cannot be caught in Python). THE STATION'S FIRST RECORDER STILL RUNS SUCH CODE INSIDE THE STATION (`dvr_own`: NVENC, AMF,
    Media Foundation; also its trial before REC). `dvr_runtime.OWN_RECORDER = False` puts every record into the helper; not
    decided, not measured in flight.
  · Records are not written in parts any more and the code that wrote them is removed; the join (`dvr_join.py`) stays for parts
    older versions left.
  · The crash: seen again on Linux with Qt's recorder, 1 of 80 and 1 of 240 runs (0 of 1800 on GitHub's runner). Native stack: the main
    thread delivers a posted Qt event (`sendPostedEvents` -> `QGuiApplication::notify`) while the station closes after a record.
    That looks like an object already destroyed; WHICH one is not proven, and it was never seen on Windows.
  · Found on the way, IN THE STATION'S FIRST RECORDER TOO: 17–24 of 40 recorder objects were destroyed on the recorder's own thread,
    which Qt forbids (the same kind of fault; not proven to be that crash). `record_threads.py`: both recorders are kept until their
    threads are gone and are let go on the screen's thread; 0 of 52 now. The encoder itself is
    freed on the recorder's thread (on the screen's it stopped the picture for 40–60 ms at the end of a record; now under 1 ms).
  Measured on the owner's PC, 1080p60, real encoders, test folders, 2026-12-25, quiet PC (later the same day with other programs at 40–80 % CPU:
    hand-over at most 3.7 ms, control beat at most 32 ms, both before and after `record_threads.py`):
  · A picture's hand-over on the screen's thread: median 0.15 ms, at most 0.7 (the first recorder: the same, at most 0.86).
  · The first recorder fails -> the spare one: no picture lost, 17 ms between the files = one ordinary step.
  · The helper crashes or is killed: 19–20 pictures lost, 0.34–0.36 s; all files play. A 4 ms control beat: at most 13.4 ms.
  · The same with 12 busy processes on the 12 threads: hand-over at most 1.1 ms, control beat at most 18.5 ms, screen step at most
    48 ms, 0.53 s lost at a kill; the slow helper left out up to half of the pictures.
  · Memory: the station 273 -> 450 MB during a record, the helper up to 394 MB.
  · The same access violation inside the station (2.1.53's way) ends it with its controls; in the helper the controls go on.
  Tests: `test_dvr_spare.py` (a real access violation, kill, hang, no start, the station killed), `tools/check_spare_recorder.py` (the
  packaged program, in «Windows first-run acceptance» on every PR).
  NOT verified: the whole station with a camera, a real failure of a driver, a weak PC, an antivirus that holds the helper back.
- BENCH 2.1.52, three finds (for 2.1.53; checked off screen only, NOT on the station):
  · The small main video (swapped) has its own black backdrop: the big thermal picture showed through its bars (`mainSmallBackdrop`).
  · «камера на зв’язку: виберіть «…»» only when the camera really answered after the loss (`answerAge` = when its answer came, not
    when it was looked at), and never when «Авто» goes there or the station is moving the video.
  · The window minimised during REC or a broadcast: Windows draws nothing, so the camera 1 picture goes into the file instead
    (`camera_only.py`: 15 a second, the file's size, the mark «вікно згорнуто · лише камера 1»); the OSD and the windows are not in it.
    Made in a thread of its own, once for both: on the screen's thread a picture took 14 ms (up to 41, the first 252). Measured on
    Windows 2026-12-25, a really minimised window, 1920x1080, REC and the broadcast's queue together: 0.2 ms a picture on
    the screen's thread, no hole in the file (longest gap under 0.2 s); a covered window goes on at 30 a second.
- THE RECORDING AND THE BROADCAST SHOW WHAT THE OPERATOR SEES (owner 2026-12-24: «запис і трансляція має показувати те, що бачить
  оператор, приховує тільки системну інформацію»; replaces «what they carry never follows the swap» of 2026-12-16; NOT released, NOT
  verified on the drone). `RecordComposite.qml` (was inside Main.qml): the big picture and the windows in their places, also after a
  swap; the picture size never changes. Hidden always: bars, menus, panels, notices, and of a window its frame, buttons and number
  (`ExtraVideoWindow.recordItem`), of the map its buttons, points panel and notices (`FlightMap.chromeParent`): before, a window's and
  the map's buttons were recorded while the mouse was over it. Kept: «немає сигналу» / «картинка стоїть» and the dimming.
  What each mode shows (broadcast / recording):
  - «Чисте відео»: camera 1's own frames, also after a swap; the broadcast with «Основна + камера 2» also camera 2, as on the screen.
  - «Відео з OSD» / «Вибрати» without windows: the picture that is big (a camera or a stream) + OSD; the MAP big → camera 1 stays big.
    On air camera 2 is big only with «Основна + камера 2».
  - «Усе як на екрані» / «Як на екрані»: everything, also the big picture's wheel zoom, the held target's frame and its zoom
    window (without its buttons). On air camera 2 is always there (its row in the settings is then not used).
    THE MAP ON AIR (owner 2026-12-24, asked whether it stays hidden by default: «ні, типово не прихована»; replaces his «так, ховай
    мапу в трансляції типово» of the same day): shown by default, also on a station updated with no saved choice. «Показувати мапу
    глядачам» (broadcast option `map`, also while on air) off = hidden, big → camera 1 full size. The recording keeps it.
  Recording and broadcast with different contents: each gets only its own layers. Before, the viewers of «Відео з OSD» also got the
  windows and the map while the recording was «Як на екрані».
  Cost (owner's PC, 1920x1080, tools of the test, 60 asked): 47–48 pictures a second before and after, swapped or not; different
  contents 30 + 30 asked = 30 + 30 made, 60 + 30 asked = 39 + 30 (before 48, but one wrong picture for both).
  The screen itself draws 86 times a second then (100 with the recording alone): not below the video.
  Another monitor: camera 1 moved out stays full size with the OSD (FrameMirror into an output of the composite; the whole picture,
  without that window's zoom and target frame); other windows moved out are not in it.
  The flight controller's own OSD may show coordinates if set so there: the station cannot take them out of the picture.
- ONE CHANNEL FOR TWO CAMERAS (owner 2026-12-24: «пріоритет має та камера, яка відкрита на ввесь екран, для маленького вікончка
  потрібно менше бітрейту»; NOTHING of it measured on the drone). Firmware draft: https://github.com/Uhilyant-gg/fpv-uhyliant-firmware/pull/91. «Авто»'s rate is the channel: both pictures and the spares fit in it.
  - Shares (uhagent.c `th_split`): camera 1 big: camera 2 gets min(what it can use, ¼, all over 1200 kbit/s). Camera 2 big: camera 1
    gets 600 kbit/s or half of a smaller channel, camera 2 the rest up to what it can use (`full`: a 256x192 thermal ≈ 0,36 Mbit/s,
    a 720x576 grabber ≈ 3). At its least camera 2 goes on at 64 kbit/s, 5 fps.
  - Which one is big: bit 3 of the video flags of the pilot's status request (`Main.qml` cameraTwoBig → `second_presets.setBig`),
    counts after 1 s, forgotten 3 s after the last one, never saved. A swap moves bitrates only: the one that gives lowers first, the
    other rises 0,5 s later; no encoder is opened anew.
  - The firmware takes `cap=N` beside `level=` (`/api/v1/pip`; unsaved, «Авто» only, gone after 15 s or by a `level=` without it) and
    says `cap` and `full`. No `cap` in its answer (Uhiles up to 2.1.51): the nearest of the levels, coarser.
  - A step by hand is whole. Main by hand + camera 2 «Авто»: camera 2 starts at 300, ×1,25 every 2 clean seconds (≈20 s to 3 Mbit/s),
    halves at EVERY bad second, the first one too; a rate that failed for over 3 s waits 30 s, then twice as long.
  - The bar, the menu and the black box get the main video's real rate (without camera 2's part); the menu of camera 2 shows its figure.
  - A lower limit («Авто 2» 1,2) no longer forgets the rate proven before; a raised one climbs ×1,25 a second up to it, and steps back
    at the first bad second (losses, ping or uneven arrival).
  - NOT claimed: camera 2 at 5–17 fps after a power-on at limit 12 is another matter (the processor), not fixed by this.
  Bench: limits 1, 2, 12; by hand 1,9 and 6; «Авто 2» → «Авто 1»; one power-on; the swap both ways on «Авто» at 2 and 12; what a
  720x576 picture really takes at 64 kbit/s, 5 fps.
- PRESET FAULTS OF THE 2.1.51 BENCH (2026-12-24; NOTHING of it verified on the drone). «Захист від втрат» of «Авто 2» is its own
  (was «Авто 1»'s). Camera 2's choice made while another request is on its way goes with that one's answer (the last one wins); one
  without an answer goes again after 2 s; a refused one does not. «Відеопотоки»: typed numbers stay while the station's data
  comes every second (the limits and the steps' bitrate). The agent counts the two cameras apart (`venc0_bitrate_kbps` the main
  video without the microphone, `venc1_bitrate_kbps` camera 2, RTP type 99): the bar said «втрачається 54 %» with nothing lost. With
  an older agent the bar says nothing of losses while camera 2 plays. NEEDS the new agent in the firmware (`AGENT_COMMIT`, `AGENT_MD5`).
- CAMERA 2 IS SLOWED, NEVER PAUSED (owner 2026-12-24; firmware https://github.com/Uhilyant-gg/fpv-uhyliant-firmware/pull/90,
  a draft; NOTHING of it measured on the drone). Three causes on the bench of 2.1.50:
  1. Processor: the start-up peak (~90 %) faded by 0.2 %/s, so camera 2 stood 36–63 s, or crawled at 5 fps for over 70 s, with half of
     the core free. Now the busiest of the last 4 s counts (30 s once it runs calmly); the floor is 5 fps.
  2. The link's level 0 was a pause. Now 5 fps, 64 kbit/s, the same encoder, a whole picture every 2 s.
  3. The agent waited 10 clean seconds + 5 s a level after an outage. Now it goes back to the level it had, a step every 2 clean
     seconds, once the main video is back at its rate of before; a step down for losses ends that. THE FIRMWARE'S PIN OF THE
     AGENT (`AGENT_COMMIT`, `AGENT_MD5`) IS NOT CHANGED: sync it at the release, else only 1 and 2 work.
  The only stop is an overheated chip, for any USB camera (raw ones had no protection before): MJPG 15 fps from 86 °C, both kinds
  8 fps from 92, stop at 100, back at 96. «slow» (`link`, `cpu`, `heat`, empty) in `/api/v1/pip` marks this firmware; without it
  the station keeps the «пауза» texts, which are true there. An old station with this firmware calls a raw camera's heat stop «слабкий канал».
  Return: the camera remembers the wish for camera 2 over a restart of its video program (/tmp, once in 60 s); an encoder that is
  ahead of the main video's output tries again in 0.5 s (was 30); the station asks every second for up to 60 s while camera 2 is missing.
  Not done (gain / risk): the camera starts camera 2 by itself at power-on (~1–3 s / sends to a station that does not want it);
  USB driver loaded earlier in the boot (~1–2 s / the boot order touches `uh.sh`, busy in fw#85 and fw#87); a smaller picture on a busy
  core (~3 % of the core / the encoder opens anew, a gap); most of camera 1's 23–31 s is the boot itself (`camera-firmware.md`).
- VIDEO FAULTS OF THE 2.1.48 BENCH + AUDIT V1, V2, V4, V7, V8 (2026-12-23, for 2.1.49; firmware
  https://github.com/Uhilyant-gg/fpv-uhyliant-firmware/pull/83; NOTHING of it verified on a real camera).
  BUG 1, main video at 15–50 kbit/s of ~1029 set at full frames, 0 % loss: the cause is NOT PROVEN (closed rate control in the
  encoder). Best supported: the vendor driver makes the rate window as long as the GOP; our 30-s GOP (intra refresh) gives
  25 000 ms, Linux's driver of the same encoder accepts 10–3000 ms, a 1-s GOP gives 1000 ms. The firmware caps it at 1000 ms
  (mhal_vbv.py) and has a guard (uh_rate: QP ceiling + one full frame, `/tmp/uhrate`). TO PROVE IT on 2.1.48: the same
  detailed still scene 40 min with `video0.gopSize` 1 against 30; in a collapse read `rc_records` under /sys.
  The station (`video_starved.py`): under 20 % of the set bitrate for 5 s with frames coming = «Камера шле замало даних…», once,
  in the verdict, the message line, the black box (`starved` each second) and the summary (never green). A black scene looks the
  same to the station, the words say so.
  BUG 2, USB camera silent after a restart (-71): the board has no power switch for USB. The firmware lets the device go before a
  restart and starts the USB controller again, only disarmed (`uhusb`); the bar says «USB-камера не відповідає» until it is back.
  BUG 3, MJPG camera 2 at ~9 fps: pictures a few ms early were refused; one busy second paused it ≥10 s. A window whose picture
  stands still ≥2 s is dimmed and says why (any extra stream). Camera 2 against the main picture: 0–39 ms apart, median ≈6 ms.
  OUTAGES: a decoder waits for the one before it to free the port (≤6 s), and the main player is not opened again while its
  decoder still listens (`keepsWaiting`; packets 2 s without a picture = stuck, opened again); a full frame is asked for until the
  player really decodes; 3000 packets forward (was 512) = a restarted camera, 512 back still is; a network error never ends the
  relay's thread (port taken anew after 20 in a row); a video card failing on the first frame falls back to software.
  DELAY on the bar: the agent's own measure of the chosen way every 5 s, older than 35 s in flight = no number.
  Found, not changed: `test_video_rejoin.py::…clean_picture_back` fails on the owner's PC also without these changes.

- CAMERA 2 SWAPPED: CAPTURE CARD ↔ USB CAMERA (owner 2026-12-22 «камера має працювати і з uvc і з картою захоплення, оприділяти
  автоматично»; NOT released, NOT verified on the drone; firmware fpv-uhyliant-firmware#81, station PR #884). No setting, no button.
  Firmware: his card is 534d:0021 «USB Video»; any 534d / 345f video device is a card now (they only capture), an unknown one is
  known by its BIGGEST raw size (720 or 704 x 576 / 480); 160x120 means a thermal core only as the biggest size.
  `uh_usb_pick`: the pilot's choice while it is there, else the first that gives a picture; the chosen one plugged in later beside
  another is taken by itself. Pulled out = everything known of it is forgotten (the encoder's 30-s retry, the MJPG budget, the
  black bands) and the next look comes at once, then every 2 s; the stream asked for goes on with the next device. A device that is
  there but still starting, or silent, is `usb-stream` and tried again (2 s; a silent one started again after 5, 10, 20, 40 s),
  before it was «not supported» until replugged, or waited for ever; the encoder opens only once the device streams.
  Found on the way: a card pulled out exactly while its buffers were asked for left the old addresses, unmapped a second time (in
  the main video's process); fixed. `tests/test_uh_pip_swap.c` runs uh_pip.c itself with played V4L2 devices and clock (17 cases).
  Station: a camera that had a USB device is asked every 3 s also without one (others 5 s, was 30); the window opens before the
  camera is told hold (it was hold=1, hold=0 at each return). Per device, not per window: the sliders of «Картинка» are shown and
  sent only for the device that is there, this PC's levels are kept as `uh-thermal@vvvv:pppp`; «Обладнання» names the device
  from camera_pip, not from what was read once at the login; `second_camera` remembers the last device («тепер інший…»).
  e2e 12+ (`usb card|mjpg`, `hold` in the virtual camera). NOT automatic: what is behind a card (a thermal or a day camera: a
  card cannot tell, the pilot names it once); H.264-only devices; a recording running through a swap keeps its first name.
- USB CAMERAS WITH MJPG ONLY AS CAMERA 2 (owner 2026-12-22 «Так, додай»; NOT released, NOT verified on the drone; firmware
  Uhilyant-gg/fpv-uhyliant-firmware#81 waits for the coordinator's word, station PR of the same day). The owner's thermal camera
  32c9:2004 «ircam-composite» (REV 0419; also RNDIS network, HID and serial, not used): MJPG 640x512 at 50 fps, read from this
  PC's own OBS log; whether it has other sizes or a raw format is NOT known, the camera now writes it itself (`offers` in
  /api/v1/pip, the camera's log «gives …», the flight's black box event `camera2-mjpg`).
  Numbers (SSC30KQ = one Cortex-A7 core at 800 MHz, no JPEG decoder in hardware; the camera's own compiler, instructions counted
  under qemu, the model checked on the target tracker's known cost: ±25 %): 640x512 4:2:0 = 6 ms at 37 KB a picture, 9 ms at
  80 KB, 4:2:2 at 45 KB 9 ms, 1280x720 at half size 17 ms; + ~3 ms for memory and the move into the encoder. 25 fps = 23–30 % of
  the core, free in flight 30–47 % → expected 10–25 fps. MJPG passed on as it is = 7–16 Mbit/s against ~0.4 of H.265: rejected.
  Way: own baseline decoder `uh_mjpeg_core` (NEON) → NV12 16…235 → the same H.265 encoder (VENC ch2). Every second
  `uh_mjpeg_gov` decides from the core's real load (≤ 85 % with camera 2), a picture's cost and the chip's heat how many pictures
  are decoded: fewer, then a pause (< 5 fps), back by itself slowly; 86 °C → 15 fps, 92 → 8, 100 → pause. Its thread runs at
  nice +10. Starts at 10 fps. Raw formats stay first and go the old way; MJPG over 720x576 = the smallest such size, decoded at
  half (webcam 1280x720 → 640x360); H.264 only = still not supported. Broken, cut, foreign pictures never reach the encoder
  (fuzz under ASan/UBSan, NEON = plain C byte for byte, libjpeg as the judge, all in the firmware's CI).
  Station: `mjpg` {half, fps, ms, bad, why} → «кадрів менше: …» / «пауза — процесор камери зайнятий…» / «…камера гаряча…» apart
  from the link's pause (level 0); an older firmware (no `offers`) → «оновіть прошивку», not «buy another capture card».
  Virtual camera: `usb mjpg [важко|зайнято|жар]`, `usb h264` = the unsupported one; the «inav» drone has an MJPG camera 2.
  ON THE DRONE: check list in `testing.md` («MJPG CAMERA 2: DRONE CHECK»). Seen on the way, not touched: a raw NV12 device on a
  halved preset gets its top left quarter (DIVP scales only YUYV/UYVY).
- CAMERA 2: PICTURES COME, THE WINDOW IS EMPTY (bench 2.1.46, 19:28 and 19:30; released in 2.1.47; NOT checked on the drone). NOT the new
  capture card, NOT the tunnel, NOT new in 2.1.46: 2.1.45 does the same on this PC. The window's loopback port was taken by the
  station itself: (1) `camera_thermal._sock` was never bound, Windows gave it, at the first packet, the port next to the one just
  found free (the player's RTCP port); (2) `push_video.free_loopback_port` checked 0.0.0.0, and Windows lets that pass while
  a socket sits on 127.0.0.1, so camera 2 could get the main relay's sender's own port (main 65488 → camera 2 65490).
  FFmpeg: «bind failed: -10048», told as «Invalid data found when processing input»; the retry asked for the same port all
  flight. Whether it happens depends on which other UDP socket opens in between, so earlier flights were lucky.
  Fixed: the check holds the port exclusively (SO_EXCLUSIVEADDRUSE), the sender is bound first, a taken port → the window gets a
  new one by itself (`ThermalRuntime.renew`, event «camera2-port»); a window that cannot open its stream while pictures come
  is written down («camera2-window»: error, port, whether it is free). `test_camera2_window_frames.py` counts the frames in the
  real window (Windows shows the bug; Linux only the «steal» case). The main video had (1) on 2026-12-11 (`rtp_relay._sender`).
  A USB CAMERA WE CANNOT TAKE (owner's thermal camera 32c9:2004, MJPG only): the window was black (the player counts as playing
  as soon as it opens the address), the reason stood twice in the ⚙. Now `camera_pip.cannotWhy` (unsupported device, a fault, an
  old firmware) is written in the window and once in the ⚙. The landing mark's «+» no longer stands in the middle of an extra
  window without a prediction. MJPG cameras themselves are NOT supported in 2.1.47 (see the entry above).
- BENCH 2.1.44 BUGS 4–6 (2026-12-22; NOT released, NOT verified on hardware): (4) after a camera restart «Авто» took the
  station's wait for the first picture for a bad link (0.6 → 0.4 Mbit/s on a clean LAN) and a quiet step of camera 2
  kept the quick climb back from starting — agent: until the station has seen the video once since «Авто» started,
  quiet seconds only wait (≤ AU_START_GRACE 15 s), any quiet step starts the quick climb back; C test
  `test_restart_waits_for_the_first_picture`. (5) fps dips every 3 s: in the black box each dip is a 56–150 ms late
  screen thread (guiLagMs) right as the 3-s polls of /api/v1/pip and /api/v1/zone answer (55.44, 58.42, 61.42 s…);
  cause on the screen thread not proven — gui_stall now tallies stalls from 60 ms (event «gui-small-stalls»: count,
  period, place) every 30 s; next flight read that event. (6) camera 2 crop lost after brightness max → «Авто»:
  firmware PR Uhilyant-gg/fpv-uhyliant-firmware#78 (bands learnt anew after a picture setting changes).
- AUDIT 2.1.37 THEME Є «Авто» calm (2026-12-22; NOT released, NOT verified on hardware; C unit tests + CI): (1) counter —
  the station numbers each measured second (status request video flags bit 2, number in bits 8–15,
  `camera_agent.set_video_report` / `camera_agent_wire._second_flags`); the agent judges each numbered second once, in
  order (`vp_report_numbered`, queue of 4), a tick with no new second waits one tick; old stations/agents work as before.
  (2) calm climb — the rate «Авто» stepped down FROM (first step of a bad episode) is climbed back to (≥95 % of it)
  only after 60 clean seconds, doubled each repeat failure within 10 min (max 8 min); proven good there opens it;
  reason 13 «канал добрий, але трохи вище нещодавно не тримав — камера чекає». (3) uneven arrival alone needs twice the
  bad seconds; a middle-band second (neither bad nor clean) keeps the bad count instead of clearing it. The way down is
  unchanged (flight safety). Needs a Uhiles tag with this agent. Owner check: «Авто» on a weak link no longer flips
  down/up every ~30 s.

- AUDIT 2.1.37 THEME A «Відео й запис» (NOT released, NOT verified on hardware; tests only): (A1) `video_fec.FecReceiver` forgets held/remembered
  packets and spares of the old stream when the data packets' source id changes (before: only on a ≥JUMP number jump);
  (A2) `dvr_runtime.pushAudio` places sound by the time it CAME (`came_at`, monotonic), not the screen thread's delivery
  time; broadcast `pushAudio` has no timeline (the encoder paces it), left as is; (A3) `DvrRuntime` start/setFolder/openFolder
  check the folder in the disk worker (`_off_gui`); `start()` returns True when the answer comes later (status line);
  `canStart` is false meanwhile. `refreshRecordings` lists the folder in the same worker too (2.1.42).
- КАРТИНКА КАМЕРИ 2 (owner 2026-12-17; NOT released, NOT verified on the drone; firmware PR #72, station usb_picture):
  the USB device's own standard V4L2 controls (firmware uh_usbctl, GET /api/v1/usbctl through the agent: short keys
  br co sa hu sh ga gn bl wba wbt ea ex fa fo zo, [v,min,max,step,def], ≤1000 bytes; set ?br=10&co=auto, ≤64-byte
  paths so the station splits; kept per VID:PID in /etc/uhusbctl.conf, put on again at every open/STREAMON; power
  line 50 Hz by itself, never shown). E3822A card 534d:0021 has only br/co/sa/hu/bl (read 2026-12-17). Station:
  UsbPictureBox in camera 2's ⚙ (rows like CameraPictureBox, «Авто» = device default; wbt/ex/fo rows: «Авто» = the
  device's automatic switch on, a value switches it off), choices per camera+device in usb-picture.json, re-sent when
  the agent comes back or the device changes. Firmware 404 ×3 → «оновіть її до Uhiles X» (universality rule #742, no
  half-working mode). Fallback: br/co/sa the device lacks → this PC's
  video card for camera 2's window only (extra_windows pcBrightness/pcContrast/pcSaturation −100…100, shader
  picture.frag), «Лише на цьому ПК · не в записі». Thermal palette/FFC: later, per model. No preset block in camera
  2's ⚙ any more (owner 2026-12-17 «пресети відео тут не потрібні»: top bar menu only), no «Назва» field either
  («назва теж не потрібна»).
- «КАМЕРА 2 · USB» (owner 2026-12-16, after «Автоперевірка 2.1.31»): no camera PiP at all (firmware #67: compose path,
  corner/size/swap/enabled, the 30-fps cap and the agent's uh_usbpic removed; auto-crop kept, the stream uses it). The
  USB device = the drone's second camera in the side panel («Камера 2 · USB» / «<name> · USB»); no «USB» tile, no
  «Показ». Green tile = the camera SENDS it; window closed / «Вийти» = hold=1 (closed by the pilot is remembered, not
  reopened by itself), opened in flight = hold=0. The main camera always sends in flight. Its ⚙ = the stream window
  (UsbCameraBox: sending/why, «Назва», preset; «Антитуман»), device list only with several. Stream cannot start =
  «не надсилає: <reason>», never composed; an older firmware still composing gets enabled=0 once. Capture follows
  the BIG view: Shift+U swaps, the right click / switch / zoom act on the big camera; on camera 2 the station's own
  tracker (zone_tracker fed by the big view's player, `tracked`), the camera's tracker not asked; a swap releases a
  held target with a line. Right click works in ANY switch position; every switch MOVE wins (mouseMayCapture gone).
- USB VIDEO AS ITS OWN STREAM + «USB-пристрої» (owner 2026-12-16 «варіант 1» + coordinator's points 5–9, decisions
  A/B/C; NOT released; PR station #699, firmware #64; firmware stream verified on E3822A, the rest only in tests/CI):
  Uhiles sends the USB device's picture as a second H.265 (VENC ch2, MI_DIVP crop+NV12 in hardware, RTP type 99,
  GOP 1 s) from ITS OWN socket to the video's address at the video's PORT + 1 (pdelta; never the main port: on
  2026-12-16 15:12 an old station took type 99 on the video port for video → interleaved SSRC, false losses, broken
  picture). Only when the station asks `/api/v1/pip?stream=1&pdelta=N` (not saved). rtp_relay binds push port + 1
  (dual-stack), takes only type 99 from the camera's own address (senders.ip/expected) → on_thermal; type 99 on the
  main port is dropped. station_reach opens port+1 too (UPnP/PCP/NAT-PMP; pdelta = external(p+1) − external(p)),
  relay.punch punches IPv6 from both ports, WireGuard needs nothing, Windows firewall rule is per program.
  Firmware uh_usbdev: every /dev/video* classified (VID/PID table + UVC formats): grabber (YUYV 720×576, black bands
  cropped only there), USB thermal (Y16/GREY, stacked image+temperature rows cut, Y16→8 bit auto contrast, window
  only), USB camera; MJPEG/H.264-only = «не підтримується» (no CPU decode, no passthrough; MJPG since 2026-12-22 decoded, top entry). Presets auto/min/bal/max
  (≈0.4 / 0.15 @10 fps / 0.4 / 1 Mbit/s, scaled to the device's pixels); agent th_level 3→2→1→0(pause) BEFORE the
  main video steps down (decision A), back one level every 5 clean s after 10 s, main encoder gets kbps − the stream's
  full-level kbps (≥ half). Station: «USB-пристрої» in camera ⚙ (ThermalPipBox.qml: list, pick, grabber rename,
  «Окремим вікном»/«У кутку основного відео», preset, real numbers); window/recording named after the device;
  «Обладнання» row (camera_pip.summary), «Зв’язок» bitrate = both; black box `thermal`/`thermalFps`/`thermalKbps`
  + WATCHED events, extraFps without it; DVR/broadcast option `second` (default 0): DVR = own file
  `<main> — <device>.mp4`, broadcast = its window composited (RecordComposite.qml). Capture only on the main video (B).
  E3822A CPU: PiP ~97 % busy (thermal 13–18 fps) → stream+DIVP ~92 % (thermal 22–25 fps); rest = uvcvideo's
  uncached copy (linux-uvc-cached-urbs.patch, NOT hardware-tested).
- ZOOM WINDOW HELD STILL (owner 2026-12-17, 2.1.35 «проблема змазування це тремтіння картинки в вікні зуму, потрібна
  стабілізація»; NOT released, NOT verified on the drone). zoom_steady.py on the tracker thread (≈2–4 ms a frame): the
  ground's motion around the cut from the frame's full-res luma (phase correlation, then Lucas–Kanade similarity: shift +
  roll + scale to ≈0.05 px), the cut carried with the ground, pulled to the tracker's point slowly for small offsets and
  fast for big ones (+ target drift feed-forward), roll/scale relax back to level; frozen + dimmed when the target leaves
  the picture. The window gets the very QVideoFrame on screen and its pose in one GUI step (zone_tracker._zoom_show,
  zoomChanged) — hidden VideoOutput + ShaderEffectSource of a region + PictureEffect `spin` (counter-roll in the shader);
  falls back to the 2.1.35 cut when no pose (stale 0.5 s, point mode, camera tracker). Image only (FC attitude: MSP every
  3.5 s, useless). tools/target_bench (README_UA.md): window shake 7.5 → 2.6 px/refresh, roll 0.29 → 0.08°; vibration
  scene 13.6 → 2.4 px, 1.15 → 0.07°; real GPU window (zoom_window_live.py) vibration 4.75 → 1.48 px. Weak: very dark
  noisy frame (6.1 → 8.5 px). Test day: hover, vibration, banking — the zoom window still, no stale jumps.
- TARGET LOCK V2 (owner 2026-12-17, 2.1.34 «захват погано тримає ціль, картинка в області зуму ривчата і не чітка»,
  his options Б+В+Г; NOT released, NOT verified on the drone). Measured on tools/target_bench (README_UA.md: made-up
  flights over real frames with the true place known, 48 scenes; real clips without truth). RESULT, 2.1.34 → new: on
  target (≤1 % of the width) 57 → 78 %, lost 41 → 24 %, error 1.03 → 0.59 %, zoom-window shake 4.4 → 1.7 % of its width a
  refresh (camera-led 2.1.34, its tracking taken as perfect: 12.1 %, yaw 21 % on target); still weak: roll ±20° (51 %
  lost), a very dark noisy picture (91 %). Real clips: lost 54 → 46 % (fast FPV: the target really leaves the frame),
  shake 2.1 → 1.4 %; the owner's dark-room recording 2.4 → 0.3 %. Б: the STATION follows the
  target on every decoded frame of the big view; the camera is neither armed nor locked while frames reach the station
  (zone_tracker.can_track: a frame within FRAMES_STALE_S 1 s) — frees ~50 % of the camera's CPU (tracker-cpu-2.1.26);
  the camera's tracker only as the fallback (no frames: lock at the held place; frames back: station takes over, camera
  `off`). Gyro prior NOT built: the station gets FC attitude by MSP once per 3.5 s (msp_runtime POLL_LIVE), MAVLink
  ATTITUDE ≤10 Hz with an unknown delay vs the video; the per-frame motion of the target's surroundings already does it
  (yaw 120°/s scene: 97 % on target). Г: the player tells zone_tracker which frame goes on the screen
  (low_latency_player._tell_tracker → zone_tracker.displayed, just before setVideoFrame); the frame on the video and the
  zoom window take THAT frame's place (Places: exact / between skipped frames / ahead ≤ AHEAD_S 50 ms while the tracker
  is still at it); before, the window took the newest place found, one frame ahead of the picture (shake 12.8 % of the
  window per refresh → 2.2 %). Sharp: the cut is copied at the video's own pixels (copySize) and enlarged by
  PictureEffect (Catmull-Rom + CAS as «Чіткість відео»), not a bilinear ×3 copy. zone_tracker: carried by sure
  surroundings RETAKE_AFTER 4 frames while the patch still half matches (≥ RETAKE_SCORE 0.4) within RETAKE_NEAR 2 working
  px of them = the target turned/grew: the patch takes its look there (before: «lost» after 45 frames on a roll or coming
  closer). В: VitTrack (OpenCV zoo, ONNX Runtime DirectML, 3 ms GPU / 3.6 ms CPU) measured and NOT shipped: alone 35 %
  on target / 57 % lost / jitter 10.5 % vs template 68 / 38 / 3.8 (dark-room recording jitter 10 % vs 0.2 %); as the
  template's helper where it is lost: identical to the template on all 48 scenes; ~25 MB of onnxruntime for nothing.
  Kept in tools/target_bench/neural_tracker.py for the owner's flight recordings (option А). Not done: aiming on the
  displayed frame (the tracker starts on the next decoded one, 10–30 ms newer: holding decoded frames could starve the
  hardware decoder). Test day: capture in hover, sharp yaw, roll, approach; the zoom window steady and sharp, ⚙ line
  «ціль веде станція»; camera CPU with the capture on ≈ off.
- ZOOM WINDOW WITH THE CAPTURE (owner 2026-12-16 «при виборі цілі вікно зуму не з'явилося», his choice «Разом із
  захватом»; NOT released, NOT verified on hardware): TargetZoom.qml in the flight screen (and the detached main window)
  opens with every capture (right click or the channel-9 switch) and closes with the release; no toggle, no «Зона»
  trigger/settings/ZoneNotice. A ShaderEffectSource of the main VideoOutput (the decoded frame's own pixels on the GPU,
  the item's own wheel zoom/effect left out, «Антитуман»/«Чіткість» put on again) cropped around zoneTracker.shown:
  follows the target in «Стежити», stays on the point in «Точка». ×3 default, wheel over it ×2…×8 (targetLook.zoom,
  remembered). Corner `auto`: the top corner opposite cameraPip.corner first, then the least covered one (thermal ×100,
  the target, OSD «osd-» tiles, flight bar/side panel/tool buttons/extra windows), re-checked every 1 s with hysteresis;
  a left drag → nearest corner kept (targetLook.zoomCorner) unless the thermal picture is moved under it. Right click
  on it = release (camera_zone.click). In the recording and the broadcast only «як на екрані» since 2026-12-24
  (RecordComposite.qml). Test: test_target_zoom_qml.py.
- CAPTURE REDESIGN (owner 2026-12-16; NOT released, NOT verified on hardware; station PR + firmware PR #58, the
  coordinator pins the new Uhiles): «Зона» removed from the station (window, notice, Z key, settings, autozoom; the
  firmware's PiP window code stays, the station turns it off if found on). Mouse: left = nothing (wheel zoom and drag
  stay), right = capture / release. Channel-9 switch wins: middle = capture at the centre, up = release, down = mouse
  (ControllerActions.mouseMayCapture; no radio = mouse). Setting «Що робить захват» (target-look.json `mode`):
  «Стежити за ціллю» (camera tracker + ROI on it) / «Точка на екрані» (fixed frame, no tracker, ROI there); OSD word
  «Ціль»/«Точка». ROI cause: the encoder refused rects reaching the partial last CTU row (720 not 32-aligned) — fixed
  in firmware; new `pt=1&x&y` place query (older firmware 400 → the station stops sending it). Test day: ROI on the
  drone (status roiOn true), both modes, switch vs mouse.
- CAPTURE WITHOUT ROI (owner E3822A 2026-12-16, 2.1.29 «захват робить перешкоди в районі цілі і не виводить
  зображення»): the stream recorded on the camera (Waybeam record/start into a 64 MB tmpfs), same scene, «Точка» in the
  middle. Any ROI QP change (-2…-6) at 100 kbit/s 10 fps, 1.3 and 3.7 Mbit/s 30 fps: the 256×256 box got 2–5× more
  grain flickering frame to frame (the IMX335's noise indoors, gain 3.6×, 3DNR off) and the rest of the frame stopped
  updating (frame-to-frame change 1.1 → 0.03 at 1.3 Mbit/s): SigmaStar's rate control pays for the box by raising the
  whole frame's QP ~1:1 (Waybeam HISTORY roiQp). Fix: no ROI for the capture. Station: never sends `pt`, a camera with
  roi≠0 saved gets `roi=0` once (with enabled=0&swap=0); ⚙ info lines about «якість у рамці» gone. Firmware: capture QP
  change UH_ZONE_CAP_ROI_QP 0, default roi 0. Verified after (roi=0 on E3822A): frame on = frame off (box grain 0.37 vs
  0.36, rest updates). Shared notes capture-roi-before-after.png.
- FASTER PICTURE AFTER A POWER CYCLE (owner's drone 2026-12-10, 2.1.12: picture 9 s after the camera answered; version
  2.1.13; NOT verified on hardware): the station's agent session stood 20 s after the camera died, so every full-frame
  ask waited for the gone agent (no SSH fallback); the agent came back only ≈7 s later. Now camera_outgoing.set_command
  asks Waybeam for /request/idr in the same login right after the target is taken; camera_agent.encoder_call sends
  /request/idr over SSH at once when the agent has not answered for ANSWER_MAX_AGE (or gave no answer), SSH_IDR_GAP_S
  1 s, ≤6 tries, reset on every status answer. Virtual camera console `кадр на запит` (full frame only when asked);
  e2e 12в uses it with a silent agent and the station's real KeyFrameRequester (≤5 s). Test day: power cycle in flight,
  picture ≤3 s after the camera answers.
- «Захист від втрат» = agent step 4 (owner, 2026-12-05: К1 + В1, «Одразу всі способи»; NOT released, goes with
  the next release; NOT verified on hardware): every control frame goes twice, 5 ms apart (the agent drops the
  copy, counts it). Video: majestic still sends; the agent (protocol v4) watches its outgoing RTP (AF_PACKET +
  BPF, not ZeroTier's port 9993) and sends Reed–Solomon spares per frame from the video's own source port (raw
  socket, plain UDP fallback); the station rebuilds lost packets in rtp_relay (video_fec.FecReceiver), never
  asks again, holds a packet ≤15 ms. The station sends the percent in each status request: 0 with no losses,
  12/18/25 % by the loss (5 s window), down after 10 quiet s, off after 30; the spares come out of the preset's
  bitrate (VideoPresetsRuntime.setReserve), never on top. Per preset «Захист від втрат»: Авто (default, only
  scattered losses) / Увімкнено / Вимкнено. «Авто» (row 1) has the same switch since «Тести 2.0.51» (owner's remark; NOT released): kept with
  the shared limits (_autoLimits["fec"], default Авто), fecMode follows it while «Авто» drives the camera. «Зв’язок» → line «Захист від втрат». Pulled UDP video now goes
  through the station's own RTSP client (rtsp_udp.py, FFmpeg's way only as a fallback), so all four kinds get
  spares and loss figures (link_doctor now sees losses in pull modes too). Checked: WSL (x86 build) copies,
  spares from the same port, CPU 0.5 % at 2 Mbit/s; real H.265 decode with losses. Test day: CPU on the
  SSC30KQ, AF_PACKET/raw sockets in the OpenIPC kernel, majestic's RTSP with our client, real Starlink loss.
- SMEAR UNTIL A FULL FRAME (owner 2026-12-09, 2.1.1 + Uhiles 0.2.10: the whole picture smeared ~10 min, gone at a
  preset switch = a full frame; NOT released): the camera's intra-refresh wave does NOT heal a broken picture (as
  x265 offline). At Waybeam's start after a watchdog reboot it dropped 261 packets itself (/api/v1/transport/status
  transportDrops) and both key frame requests fell into that; FrameGate then let the picture go on after two waves.
  Now rtp_relay.FrameGate: after any damage (broken frame or join) the camera is asked for a full frame at once and
  every KEY_ASK_S 0.5 s until a whole one came (KEY_ASK_MAX_S 30 s); the screen waits for it (≤ FREEZE_MAX_S 1.5 s,
  join ≤ 3 s); HEAL_WAVES gone. test_rtp_relay: asked again until the full frame. Test day: no smear after loss.
- NO PICTURE AFTER «ПОЧАТИ ПОЛІТ» («Тести 2.1.2», 4 of 5 starts stuck 2–5 min at «чекаю повного кадру»; NOT released):
  NOT the encoder or FrameGate (the full frame came ≈0.5 s after each ask). Uhiles' Waybeam sends the microphone's Opus as
  RTP type 98 in the video's stream (video = 97); the pre-flight listener (connections_runtime._drain) learnt the payload
  type from the LAST packet it read, often sound → connections.json pushPayload 98 → the player's SDP named the video 98
  → FFmpeg's RTP demuxer dropped every video packet (it takes one payload type). Started only with audio on (0.2.11).
  Now: push_video.rtp_payload_type never takes 98; a stored 98 is dropped on load; the relay hands the video on with its
  own fixed type (rtp_relay.FORWARD_PAYLOAD, 97 for H.265) and the SDP names that one. test_video_rejoin: the station's
  own start (relay + SDP + FFmpeg, camera with sound) shows the first full frame for a learnt 98/97/none.
  Also: «Мінімум» max QP 48 (the SSC30KQ driver mhal.ko takes CBR QP only in [12, 48]: 51 was refused, «Cbr invalid QP
  set»; 48 = its default, so 720p does NOT hold 100 kbit/s — bench: 640×360 · 10 does; owner to decide the size);
  jitter follows the camera's real clock (Waybeam steps RTP time by the SENSOR's 30-fps frame, at 10 fps its clock runs
  at 1/3: false «Відео приходить нерівно» at 54–57 ms; RtpStats CLOCK_RATE_*). Follow-up: Waybeam's timestamps should
  follow video0.fps (firmware), else the frame pacer/recording see a 3× slow clock at 10 fps.
  Changelog line: «Відео після «Почати політ» з’являється одразу: станція більше не плутає звук камери з відео.»
- REAL FRAMES A SECOND (real SSC30KQ 2026-12-10 on «Максимум»: 5 fps at 1.1 Mbit/s for minutes after a watchdog reboot,
  kernel «AeInit Init Fps = 5», mi_venc Fps_1s 4.99, while Waybeam's video0.fps, fps/live and isp_fps said 30; NOT
  released, NOT verified on hardware): Waybeam set the SENSOR from the saved video0.fps at its start (a start at 5/10 fps
  stuck: live fps changes never touch the sensor). Firmware PR fpv-uhyliant-firmware#35 → image v0.2.15 (to pin): the
  sensor always starts at its mode's most; uh_fps watcher (1 s) kicks the sensor back (MI_SNR_SetFps) and sizes the intra
  refresh to the frames really delivered (≥6 frames a wave), /tmp/uhfps. Agent: reads /proc/mi_modules (mi_venc0 Fps_1s,
  mi_sensor0 fps) + /tmp/uhfps, line «uh_fps real×10 sensor want reason fixes» after the /metrics lines (no protocol
  change); 3 s low → reason: sensor-fixing / sensor-stuck / encoder (the agent re-binds video0.fps want−1→want live,
  ≤2 per rate). Owner 2026-12-10: a preset change and «Авто» left the sensor at 5 (live video0.fps only re-binds
  VPE→VENC), so on an image without the watcher the agent kicks the sensor itself: isp.sensorBin set to a /tmp link to
  the same bin (Waybeam reloads the ISP bin live and calls MI_SNR_SetFps(pad, mode max)), then the old value back
  (≤3 per rate, 15 s apart; the bin from sensor_<name>_mipi in /proc/modules when isp.sensorBin is empty). Never a
  Waybeam restart. Test day: the kick on the SSC30KQ, whether «Картинка»/«Ніч» survive the bin reload. Station: camera_agent «fps» (realFps…), «Обладнання» → «Кам 1»
  amber «камера: 5 к/с замість 30» + reason, the bar's preset label and the camera's health line show the real frames.
  Virtual camera: console `сенсор повільно 5`, e2e step. Test day: Fps_1s/fps columns on the SSC30KQ, the kick, IR rows at
  10 fps. Changelog line: «Станція показує, скільки кадрів камера дає насправді, і чому менше; прошивка Uhiles 0.2.15
  завжди запускає сенсор на повній частоті й сама повертає її.»
- SMEAR WITH 0 % LOSS (owner 2026-12-09 18:08, 2.1.1, «Мінімум» ~1 Mbit/s; NOT released): packets were lost INSIDE
  the PC: rtp_relay forwards to FFmpeg over loopback UDP, FFmpeg's own receive buffer is 384 KB, the station froze
  up to 2.4 s (recorder guiLagMs/decodeMaxMs) → Windows dropped packets nobody counted, the decoder lost its
  reference, no key frame was asked. low_latency_player.DEMUX_OPTIONS buffer_size 16 MB (PLAYER_BUFFER_BYTES).
  test_player_buffer (Windows only): a 2.4 s pause at ≈2 Mbit/s loses packets with 384 KB, none with 16 MB.
  Left: why the station freezes 1-2.4 s (GUI thread) with the camera at 80 °C / «Камера перевантажена».
- CLEAN PICTURE UNDER LOSS (owner chose «А + Г», 2026-12-05; NOT released; NOT verified on hardware). Found on
  the virtual camera: a frame's last packet overtakes the others and the player (reorder_queue_size=0) dropped
  late packets → every frame smeared at 0 % loss while the bar said 0 %; one lost packet spoils the picture
  until the next key frame; FFmpeg never marks such frames. Now: video_fec.FecReceiver always puts packets back
  in order (REORDER_S 10 ms without spares, counted from the gap's last progress); rtp_relay.FrameGate passes
  whole frames only and after an unfilled gap nothing until a whole key frame (≤ FREEZE_MAX_S 1.5 s, then as
  before) → the screen keeps the last clean frame, «⏸ втрати» on the video (linkMonitor.held; such a pause is
  not «lost»), the active camera is asked for a key frame at once (rtp_relay.DAMAGE → key_frame, every ≥0.4 s);
  «Зв’язок»/«Обладнання» say «сховано битих кадрів N (пауза X мс)»; «Захист від втрат» starts at 12 % from the
  first lost packet. Offline (test_clean_video): 1,5 % loss: 0 broken frames (was most); with 12 % spares no
  pauses at 1 %, 15 % paused at 5 % with 25 %. Test day: /request/idr speed on majestic SSC30KQ, reordering on
  Starlink, pause lengths in flight; maybe a shorter GOP / intra refresh (option «Д»).
- VIDEO QUALITY IN MOTION (owner chose «А», 2026-12-06; NOT released; NOT verified on hardware): bench
  tools/video_bench (PR #311, developer tool, never packaged; real CC BY 3.0 FPV clips, x265 like the camera, VMAF
  incl. worst moments; report tools/video_bench/REPORT_UA.md: 720p best from 1 Mbit/s, 30 fps beats 60 below 3–4
  Mbit/s, GOP 0.5 s worse, 1 s ≈ 2 s, intra-refresh halves the peaks, long shutter is the biggest loss, display
  sharpening +1.5…2.5). Display (PR #310): frame pacing frame_pacing.py (buffer 10–30 ms, a late frame shown at
  once, ping 60–500 ms adds nothing) + D3D11VA decoding through PyAV (software fallback). Presets (PR #312, owner
  «А»): 30 fps below 4 Mbit/s, 60 from 4, a full frame every 1 s; «Авто» drops 60→30 with the bitrate under 4
  Mbit/s and goes back to 60 only from 4. «Чіткість відео» (PR #313): CAS sharpening in picture.frag on the GPU,
  switch in the OSD settings, on by default. GPU upscale (owner «Б», PR #314): with «Чіткість відео» a video
  smaller than its window is enlarged by the shader (Catmull-Rom + CAS on the stream's own pixels; VideoZoom.layerSize):
  540p→720p VMAF +8…+11 vs plain stretching; no frame interpolation or painting-in anywhere (owner). «Обладнання» →
  camera line «відеокарта · чіткість ↑» / «процесор» (LowLatencyPlayer.decoder; 1080p60: CPU 5.2 vs 14.5 ms a frame).
  «Авто» default lowest frames 10 (owner: «аж до 10»); bench stage «lowfps» shows the cost (PR #315). Test day: tools/test_day/motion.py (exposure cap, anti-flicker, 3DNR,
  intra-refresh, GOP, 60 fps on the real SSC30KQ; plan section «Відео в русі»); D3D11VA on other video cards;
  CAS GPU cost on a weak laptop. Majestic keys: shared notes video-quality-majestic-keys.md.
- «КАРТИНКА» FOR UHILES (owner 2026-12-09; NOT released, goes with 2.1.0; NOT verified on hardware): camera ⚙ section
  «Картинка» (camera_picture.py, per camera in ACCOUNT_DATA/camera-picture.json, applied live through the agent's
  encoder bridge, sent again whenever the camera's agent comes back; only what differs): brightness/contrast 0..100,
  saturation 0..200 % (SDK 32 = 100 %), each with «Авто»; «Найдовша витримка» Авто/1/120/1/250/1/500/1/1000 (Waybeam
  isp.shutterMaxUs); «Лампи мерехтять» 50/60/off (uh_flicker); 3DNR and WDR Авто/Увімк./Вимк.; «Як у камери» resets.
  Firmware PR fpv-uhyliant-firmware#18 (uh_picture: GET /api/v1/picture, MI_ISP_IQ_* with Waybeam's struct offsets,
  /etc/uhpicture.conf, 2-s watcher) → image v0.2.8; on older images only the shutter and anti-flicker show. Never
  mirror/flip. e2e 10d++. Test day: each control on the SSC30KQ, «Авто» brings the bin's look back, WDR on IMX335.
  Changelog line: «Налаштування камери Uhiles: розділ «Картинка» — яскравість, контраст, насиченість, найдовша
  витримка, захист від мерехтіння ламп 50/60 Гц, шумозаглушення 3DNR і WDR; застосовується одразу і зберігається для
  кожної камери.»
- «НІЧ» = ЧОРНО-БІЛА (Тести 2.1.3 item 9: the filter clicked, the picture stayed colour while the station said
  «чорно-біла»; NOT released, NOT verified on hardware): Uhiles uh_picture got «mono» (ISP MI_ISP_IQ_SetColorToGray,
  kept in /etc/uhpicture.conf; firmware PR fpv-uhyliant-firmware#30 → image v0.2.13, to pin). camera_night: after
  /night/on|off it sends /api/v1/picture?mono=on|off through the agent and says only what the camera confirmed
  (older image: «…ця прошивка камери не робить — оновіть Uhiles»); the remote's channel 10 goes the same way. e2e
  10d++. Test day: grey picture at «Ніч», colour back at «День». Changelog line: ««Ніч» справді робить картинку
  чорно-білою (прошивка Uhiles 0.2.13); станція пише лише те, що камера підтвердила.»
- CAMERA MICROPHONE SOUND (owner 2026-12-09: mandatory; NOT released, goes into 2.1.0; NOT verified on hardware): Uhiles
  (firmware PR #19 → image v0.2.8) has Waybeam send Opus ≈24 kbit/s (FEC, complexity 3) as RTP type 98 in the video's own
  stream (outgoing.audioPort 0: same port, so IPv6/WireGuard/NAT as the video). rtp_relay hands type 98 to camera_audio
  (never to the video's figures/FEC/gate; the agent makes no spares for it); decoded with PyAV, played at once
  (≤40 ms reorder, ≤120 ms queued), muted/volume in camera-audio.json. Flight screen: tile «sound» on the left panel
  (only once the camera sent sound; click/M = on/off, ⚙ = AudioPanel: loudness + meter), «Обладнання» line «Звук».
  DVR: AAC in the same file, silence wherever no sound (Qt's recorder waits for every input). Broadcast: ffmpeg's 2nd
  input over local TCP (s16le, narrow ffmpeg now has demuxer pcm_s16le; an older ffmpeg = the old silent RTMP track),
  sound paced by the pictures sent. Muting is for the speakers only. Virtual camera: tone.opus (build_tone.py), e2e 10c+.
  Test day: is a microphone soldered on the owner's board, CPU of Opus on the SSC30KQ, lip sync. Changelog line (add with
  the version bump): «Звук з мікрофона камери: чути на ПК (M — увімкнути/вимкнути, гучність біля значка звуку), він
  є в записі польоту й у трансляції.»
- CAMERA SOUND HISS (owner on 2.1.31, 2026-12-16: «звук є, але дуже фонить», meter full green at 0 %): measured on
  E3822A (raw RTP Opus caught on the camera): a steady broadband hiss −19 dBFS RMS (70 Hz…2 kHz, a 430 Hz hump, no
  50/100 Hz hum, no DC, 48 kHz mono as expected), Waybeam's audio.volume 80 = +12 dB digital, mi_ai VQE off and
  impossible (no libAPC_LINUX.so in OpenIPC/our image; camera CPU 85–98 %). Station: camera_audio.NoiseCleaner (STFT
  20/10 ms, 60–140 Hz high-pass, learnt noise floor, ≤18 dB down) before speakers/DVR/broadcast: hiss −19 → −32.6
  dBFS, voice 9 dB above it kept within 2 dB, ≈1 % CPU, +10 ms. Meter = RMS of the cleaned sound (was the peak:
  −10 dBFS for the hiss), «перевантаження» when the raw input clips. Firmware: audio.volume 67 (0 dB, +12 dB headroom
  for motors). Electrical vs acoustic NOT told apart (needs the owner: battery vs bench power, motors off).
- CAMERA SOUND GAIN (owner 2026-12-17: «в звук додай підсилення, бо тихо чути»; NOT released, NOT heard on hardware):
  camera_audio.SoundGain in the decode thread, after NoiseCleaner, before speakers/DVR/broadcast. «Авто» (default):
  real sound (> learnt floor +6 dB and > −55 dBFS) brought to −20 dBFS RMS, 0…+24 dB, down 30 dB/s, up 6 dB/s; the
  noise between sounds not raised (gate, 0.3 s hold); by hand 0…+24 dB. Limiter: 2 ms look-ahead, peak ≤ −1 dBFS.
  ≈0.4 % CPU, +2 ms. Saved in camera-audio.json (gainAuto, gainDb); «Авто» off starts from what it found. Window:
  «Звук з камери» → «Підсилення» (slider + «Авто»); the meter is after the gain. Owner checks by ear.
- PRESETS + «АВТО» ON THE CAMERA (owner 2026-12-09, roadmap items 5 and 6, «1 А, 2 Б, 3 А»; NOT released, NOT
  verified on hardware): the agent (src/agent/uhagent.c, vp_*) keeps the station's table (agent type 5: text «id=…,
  lim=minK maxK minF maxF delay reaction, <key>=WxH fps kbps»; /etc/uhpresets.conf, written whole) and takes the
  preset's number in every status request (values 2…10: number 0 none / 1 «Авто» / 2…10 keys 2…9,0 / 11 the pilot's
  own values; loss ×100, jitter, ping, flags, own kbps/fps/W/H); its status answer adds a 19-byte block (flag bit 5:
  table id, number, held size/fps/kbps, encoder kbps after the FEC share, «Авто»'s reason/why/trend). The agent sets
  Waybeam itself (/api/v1/set, reads /api/v1/get once at start), «Авто» = the station's old AutoRegulator in C (no GOP:
  intra refresh), no request 1.5 s → lowest «Авто» bitrate (a hand-picked preset too, back at once). The station
  (video_presets) only stores choices and the table, «ЗАРАЗ» = the agent's block; AutoRegulator/setReserve/encoder_apply
  removed; an agent without the block is replaced on the ground. No firmware change needed (the station puts its agent
  over the image's); the image's own uhagent should be bumped in the firmware repo later. e2e 10d+++. Test day: Waybeam
  /api/v1/get on the SSC30KQ, /etc write on the overlay, «Авто» in flight. SENSOR FPS (real SSC30KQ 2026-12-09: «Авто»
  said 60 к/с, Waybeam clamps to the sensor mode's 30 and kept 60 in waybeam.json; NOT released): the agent reads the
  delivered fps (/api/v1/fps/live, else /metrics/isp isp_fps) at start and after each fps write; fewer = the sensor's
  most for that size (vp_check_fps), video0.fps put back to it, «Авто» and presets capped, the block reports it.
  Virtual camera: console `сенсор 30`. Changelog line: «Пресети відео й «Авто»
  тепер працюють на самій камері: станція передає лише номер пресета, а камера сама знижує бітрейт, коли зв’язок
  поганий або зник.»
- «АВТО» НА КАМЕРІ БЕЗ ДАНИХ СТАНЦІЇ (coordinator 2026-12-15, roadmap «Авто/presets on the camera»; NOT released, NOT
  verified on hardware): «Авто» and presets already ran on the camera (entry above). Gap closed: the station heard but
  with no figures — its video lost (flag bit 1: a congested link passes the small control packets, drops the video) or
  its figures stopped after they had come (window closed, its thread stalled) — used to change nothing. Now the agent
  (uhagent.c AU_QUIET_WAIT 3 s, AU_QUIET_STEP 2 s) steps down by itself one usual step every 2 s to the lowest limits,
  never stops the video (bitrate/frames only, live keys, never the picture size); figures again = the quick climb back
  to the last proven rate. Station silence stays the owner's «1 А» (lowest at once after 2.2 s). Reasons 8 «відео не
  доходить до станції» / 9 «станція не надсилає дані про канал»; the heat easing (uh_heat) is named in «Авто»'s reason
  and card («камера гаряча — бітрейт −25 %, до 30 к/с»). Tests: src/agent/test_auto_loop.c (the agent's own loop on
  the host, sanitizers; test_agent_auto_loop.py), e2e 10d+++ run_auto_no_video. Firmware: AGENT_COMMIT must move to
  this merge. Test day: unplug the PC's video only (block UDP video) in flight — the camera lowers step by step.
  Changelog line: «Камера сама знижує якість крок за кроком, коли відео не доходить до ПК, і пише чому; «Авто» показує,
  коли камера гаряча.»
- LOW BITRATE REALLY LOW (owner 2026-12-09, drone test S5: «0,5 Мбіт/с» sent 1.0–1.2; NOT released, NOT verified on
  hardware): Waybeam floors video0.bitrate at 1000 (VENC_BITRATE_MIN_KBPS, for its SVC-T; ours has none). Firmware PR
  fpv-uhyliant-firmware#27 → image v0.2.11: floor 64, named in /usr/share/uhyliant/venc-min-kbps; an encoder that
  refuses a low rate → Waybeam at 1000 + /tmp/uhvenc-floor. The agent (vp_floor) reads both: older image = 1000;
  video_presets.real_kbps shows the truth. Virtual camera: floor file, console `кодер відмовляє 1000`. Firmware
  AGENT_COMMIT to bump. Test day: real rate at 100/512 in motion, no /tmp/uhvenc-floor.
  100 kbit/s at 720p (owner «А», 2026-12-09, after the bench: shared note low-bitrate-100k-bench.md — 720p holds 100 only
  at ≤10 frames with max QP 51; no other project does 720p at ~100 in motion): bitrate and frames LINKED by one table
  (video_presets.FPS_FOR_KBPS = uhagent.c fps_for_kbps_tab: <200 → 10, <400 → 15, <4096 → 30, else 60): «Авто»'s
  sliders and the preset editor move the pair both ways, the agent's «Авто» never lowers the bitrate without the
  frames; under 512 kbit/s the agent sets video0.max_qp 51 (0 = driver's 48 above). «Авто» lowest 100 · 10 к/с, ladder
  2 «Мінімум» = 100 · 10, 3 = 512. e2e 10d+++. Test day: 100 kbit/s in motion on the SSC30KQ, max_qp live there. Changelog line: «Пресет
  «0,5 Мбіт/с» і найнижчий бітрейт «Авто» тепер справжні: камера з прошивкою Uhiles 0.2.11 шле стільки, скільки
  вибрано (раніше не менше 1 Мбіт/с).»
- «ЗОНА» НА КАМЕРІ (owner 2026-12-10; NOT released, NOT verified on hardware): the camera crops the zone from the
  sensor (IMX335 field 2592 px) with VPE port1 and lays it as a window INTO the main video before encoding (MI_RGN
  handle 8, RGB565; encoder ROI index 7, QP −6): one stream, the zone is in the recording and the broadcast. Firmware
  PR fpv-uhyliant-firmware#33 (uh_zone, GET /api/v1/zone + UDP 127.0.0.1:5771 for the agent's fast path later; image
  v0.2.14, to pin). Station camera_zone.CameraZone (cameraZone): polls /api/v1/zone, the «Зона» tile switches the
  camera's window, its ⚙ = zonePopup (on/off, ×2–8, size 15–50 %, corners; dragged in «Розставити OSD»:
  CameraZoneFrame → place=free; «Поміняти місцями» = the zone full screen, capped at the sensor's own detail ≈2×);
  zone_tracker follows the right-clicked ground and the target goes with its speed (≤5×/s through the agent's
  bridge, sent 0.12 s ahead; the camera extrapolates ≤0.3 s); the camera moves the window aside from the target and the
  USB picture by itself; USB first: «usb-swap»/«usb-priority»/no overlay → the station's own zone window opens by itself
  (extra_windows.zone_elsewhere; an image without the zone = as before). Tracker never matches inside the camera's
  window (mask). e2e 10d++++. BLACK WINDOW on the owner's drone (2026-12-10, 2.1.9 + 0.2.14; fixed in firmware PR
  fpv-uhyliant-firmware#41 → image v0.2.16, to pin; NOT verified on hardware): port1 frames were read by MI_SYS_Mmap per
  plane, the kernel refused every chroma map (logread «MI_SYS_IMPL_Mmap») → nothing drawn; the RGN canvas was taken and
  not given back on that path, then quick resizes → CPU MMU faults (ClientId 0x70) and Waybeam died (not restarted).
  Now uh_zone_planes reads through GetBuf's own mapping (pVirAddr), canvas always given back, 2 s without a picture =
  window off «no-picture» → the station's own zone window (camera_zone PROBLEMS); status pics/picErr. uh_pip's tap had
  the same mapping. Same PR: a new window size is made only after it stood 0.6 s; uhwbwatch (S96) starts a dead Waybeam again (1, 2, 5, then every 10 s, logged); the station's «Зв’язок» says «чекаю, чи камера запустить його знову», after 20 s «…вимкніть і ввімкніть живлення камери» (link_doctor SERVICE_DOWN_LONG_S). Agent type 6 DONE (2.1.14, NOT verified on hardware):
  the target every tracked frame (x, y, vx, vy, flags off; its own sequence, never the controls') → the agent passes it
  at once to uh_zone's UDP 127.0.0.1:5771 (zone= in its config, default the encoder's host); status metrics line
  «uh_zone_fast <fwd> <old>» = camera_zone uses it (first target after a pick still via the bridge for the state), else
  the bridge ≤5×/s. e2e 10d+++++ measures before/after. Firmware: no change; the image's uhagent to bump later. Test day: the detail at 4–8×, CPU/MMA with the USB picture too.
  Changelog line: «Зона тепер у самому відео: камера вирізає вибране місце з повної роздільності сенсора й кладе його
  вікном у той самий потік (видно в записі й трансляції); збільшення, розмір, кут і «Поміняти місцями» — у ⚙ плитки
  «Зона».»
- ONE ZONE WINDOW, ONLY A TARGET, 4 CORNERS (owner 2026-12-10, 2.1.12 + 0.2.16: «вікна призумлювання 2, потрібно
  залишити 1, яке з камери … щоб воно не гуляло по екрану … прибрати щілинки», then 7 decisions; version 2.1.13; NOT
  verified on hardware): the station's own zone window is GONE (zone_elsewhere / setZone / tracker-in-window / overview /
  «no-picture» stand-in removed; the zone is no extraWindows source); a camera that cannot show it (older image, USB
  first, no-picture) → camera_zone mode «problem», the zone ⚙ says why, video untouched. The zone shows ONLY a target:
  right click (cameraZone.aim, nothing while the tile has it off) → hasTarget, the tracker starts (trackingChanged), the
  window opens; tracker lost ≥ LOST_GRACE_S 0.8 s / right click on the window / Esc → clearTarget (off=1); enabling sends
  off=1 too (no stale target). Target under the window: zone_tracker coasts with its speed (COAST_MAX 150 frames), brackets
  keep marking it. Size 20–50 %, zoom ×2–×6, corners only (older camera values corrected once, free → nearest corner).
  Wheel over the window = zoomBy, remote: «zone» switch + «zoneZoom» axis (controller_actions AXES). «Зона» tile in the
  side panel's bottom group (sideZone). Firmware PR fpv-uhyliant-firmware#42 → image v0.2.17 (to pin): never moves aside,
  corners flush, no frame, size/zoom clamped, free → nearest corner. CameraZoneFrame: drag → nearest corner. Virtual camera
  Zone follows 0.2.17. Render: shared notes zone-flush-before-after.png.
  SHARP WINDOW (owner «чітке не замазане»): bench (shared notes zone_sharp_bench.py, real FPV clips, x265 like the
  camera): the window's ROI is what matters — 2 Mbit/s: no ROI VMAF 64, −6 93, −10 98 but the rest of the frame
  68 → 56 → 37; so −6 stays. RGB565 costs ≈1 VMAF. Firmware #42: window drawn every stream frame (≤60), Bayer
  dither in RGB565, status roiOn; ⚙ info says «кодер не дав вікну більше бітів» / «без нових деталей» above native.
  Test day: roiOn on the SSC30KQ (if false the smear is that), the window at 1 Mbit/s.
- TARGET LOCK FIXED (owner's recording 2026-12-10 «ремонтуй захват правою кнопкою»: dark room, one lamp, drone held
  by hand; the zone slid off the clicked box onto the plain lit wall, 14 % of frames on target; NOT released, NOT verified
  on hardware): zone_tracker matches band-passed texture (_bandpass, the lamp's slope out), finds the target's 96 px
  surroundings first (half size) and matches the patch only near where they put it; unsure = carried by them, nothing
  learnt; the patch learns only where its look at the click still matches («template drift»); under the window only the
  surroundings; out of the frame = lost. Replay of the recording: 14 % → 97 % of frames within 8 px.
  Same PR, owner 2026-12-11 rules: capture with the LEFT button (right click on the video does nothing); left click on
  another object = new capture, on the held one (≤3 % of the width, RELEASE_RADIUS) or on the zone window or Esc =
  release; lost inside the frame = amber «шукаю…» with NO time-out; out of the frame (tracker.outside) = «ціль за кадром»
  OUT_S 2 s, back = taken up again, else released; a click on plain ground still captures nothing (LOST_GRACE_S). Box
  (ZoneBrackets): thin corners only, 1.5 px, 60 %, faint dark edge, arms max(4, 15 %), FIXED size = 1 × 1 m at 40 m
  through lensHfovDeg 120 (0.72 % of the width ≈ 14 px at 1920), min 12 px, × the main video's wheel zoom; state label
  beside it. The zone's «Поміняти місцями» removed (camera_zone sends swap=0 once to a camera that kept it). Changelog
  lines (given to the coordinator for 2.1.16): «Захват цілі тепер лівою кнопкою: клік на об’єкт — станція тримає його,
  поки ви не клікнете на нього ще раз (або Esc); клік на інший об’єкт — захоплює його. Ціль загубилась у кадрі — станція
  шукає її скільки треба («шукаю…»); вийшла з кадру — 2 с «ціль за кадром», потім відпускається.»; «Рамка цілі маленька й
  ледь помітна: лише тонкі кутики розміром як ящик 1×1 м з 40 м, не заважає дивитись.»; «Захват тримає ціль і в темному
  приміщенні з лампою, і коли дрон смикається: рамка більше не з’їжджає на освітлену стіну.»; «У вікні зони прибрано
  кнопку «Поміняти місцями».»
- TARGET LOCK FROM THE RADIO (owner 2026-12-15, ONE channel, 3-position switch; NOT verified on hardware): controller_actions
  action «target» («Пульт», channel found by itself from the movement). Owner's words «середина захопити, вверх вимкнути»:
  MIDDLE = capture what is under the screen centre (VideoZoom.pickCentre = a click there, zoom/pan counted, pickEnabled
  rules) on ENTERING it (edge, target_steps); UP = release; DOWN = neutral, changes nothing. The zoom window follows
  «Показувати зону при захваті», not the switch. A flight starting with the switch in the middle captures nothing.
  Tile «Захват цілі»: tiny position word + hint (targetPosition).
  Changelog: «Захват цілі з пульта: один трипозиційний тумблер — посередині захоплює те, що під прицілом, вгору
  відпускає ціль, вниз нічого не міняє; канал станція знаходить сама.»
- «ЗАХВАТ ЦІЛІ» TILE + ⚙ (owner 2026-12-11 «додай кнопку для вмикання функції, налаштування форми захвату та розміру»;
  NOT released, goes with 2.1.16; NOT verified on hardware): target_look.TargetLook («targetLook», ACCOUNT_DATA/
  target-look.json, station-wide): enabled (tile «Захват цілі» under «Зона», key T; off = Main/PrimaryVideoWindow
  pickEnabled false, a held target released via released → camera_zone.clearTarget), shape corners (default) / frame /
  circle / cross / dot (TargetMark.qml, used by ZoneBrackets and the ⚙ preview), size in «ящик N м з 40 м» (0.25–8,
  presets 0,5/1/2/4, default 1; side = N/2/40/tan(60°) of the width, ≥12 px), opacity 20–100 % (60). ⚙ = targetPopup in
  StreamsSidebar, NO preview (owner «живий перегляд не потрібно»: changes show on the video), «Як із заводу». Changelog
  line in 2.1.16.
  ONE TILE (owner 2026-12-11; NOT released, goes with 2.1.17; NOT verified on hardware): the «Зона» tile and zonePopup
  are GONE; targetPopup holds «Показувати зону (збільшення) при захваті» (target_look.zone, default on, Z, the remote's
  «zone» switch; off = camera_zone.setZoneWanted(False): the target is tracked here, only the mark (markOnly), the
  camera's zone switched off and sent no target), the zone's Авто/zoom/size/corner, then the mark: shape, colour
  (target_look.colour green default / white / yellow / cyan / red), size as a slider only, opacity; no «Як із заводу».
  «Біля прицілу не захоплює»: a click within the old RELEASE_RADIUS 3 % of the width (4× the 14-px mark) of the held
  target released it and captured nothing; now only a click on the mark (max(1 %, sideFraction)) releases, and a click
  on a searched («шукаю…») target captures anew. QML passes a centre click (checked with the reticle/horizon shown).
- «ЗОНА» СТЕЖИТЬ ЗА ЗЕМЛЕЮ (owner 2026-12-07; NOT released, NOT verified on hardware): zone_tracker.py follows the
  right-clicked ground in the main video (gray 320 px wide, a 40 px patch, FFT normalised correlation near the
  predicted spot, the patch learns slowly while sure; ≈1.3 ms a frame, own thread, fed by the primary
  LowLatencyPlayer only while the zone window is open; numpy added to requirements). Point leaves the frame / poor
  match → the zone stands on the last good spot, «ціль втрачено», looked for over the whole frame every 3rd frame
  (found again only when ≥0.85 sure). Corner marks └ ┘ ┌ ┐ on the main video (ZoneBrackets.qml, also the second-display
  main and the setup photo; fit/fill via contentRect, the main wheel zoom applied) lie on zoneTracker.shown, which
  the zone window publishes from its own zoom (no lag); amber when lost. Full-screen zone: a small overview of the
  whole frame bottom-right with the zone's rectangle. Test day: real flight footage, CPU on a weak laptop, plain fields/water.
  NO SHAKING WHILE HOVERING (owner 2026-12-08, his recording: the hanging drone sways up to 13 working px a frame
  at «Авто» 10 fps, the zone shook and slid along a door edge by tens of px; NOT released, NOT verified on hardware):
  the zone's cut is the place found in the very frame it shows (places kept by frame time; FrameMirror.mirrored →
  zoneTracker.showFrame; the old 30 Hz notify throttle could drop the last place); SteadyPoint follows the found point
  exactly and holds only within ~3× the match's own error (from the NCC peak: ERROR_K·√((1−score)/curvature) across,
  along = how far the match slides with the same score; ≥16 px = a plain edge, nothing taken along it; among equal
  matches the nearest one wins); the patch learns at the zone's place along an edge. Replay of the recording (points
  without the station OSD): horizontal jerk in the zone 42–46 → 1–3 screen px. Picture: shared notes
  zone-steady-before-after.jpg. Test day: the zone on the owner's drone hovering and in flight.
- PHOTO FROM THE CAMERA IN PLACE OF THE LAST FRAME (owner 2026-12-09; NOT released, goes with 2.1.0; NOT verified on
  hardware): the only place the station keeps a frame is link_monitor's last frame at a video loss. Now the video frame
  shows at once, then camera_photo asks Waybeam's /api/v1/snapshot.jpg (MJPEG channel on the video's VPE port, encodes
  only on request; size = the video's) on the camera's 127.0.0.1:80 through the station's key login (direct-tcpip),
  our firmware only, in a thread; again every 10 s while lost; banner «На екрані — фото з камери · N с тому». Firmware
  PR fw#20 turns snapshot on (q90; image v0.2.8); older images answer 503 = the video frame stays. Test day: MMA memory
  with PiP, the photo's time on the SSC30KQ.
- «ЧІТКІСТЬ ВІДЕО» У ТЕМРЯВІ («Тести 2.1.3» пункт 17, «черв’яки» на стіні в темряві; NOT released, NOT verified on
  hardware): at a gain of ≈85× the sharpening (CAS) doubled the sensor noise (changed pixels off/on: 0.2/1.0 % at
  100 kbit/s, 11.6/17.6 % at 2, 18.9/37.5 % at 4 Mbit/s). camera_gain.py reads the active Uhiles camera's gain from
  Waybeam's /api/v1/ae through the agent (camera_agent.encoder_text, ≤600 B, every 5 s; 404/501 = asked again in
  5 min): sharpening whole up to 8×, none from 64×, log-even between (PictureEffect cas = strength, picture.frag
  scales the CAS weight; the enlarging stays); a line under the switch says why. The switches (4, Basic style: on =
  palette.dark = our grey) are accent-coloured when on. Zoom 1,5× → 1×: NOT the switch (repro on a real
  VideoOutput keeps 1,5×); the owner's remote has «Зум» on channel 16 learnt 1462…2012, an idle 1500 = 1,48×: most likely the
  remote set both (not proven); now every knob step ≥5 % is a recorder event «remote-zoom». NOT done blind (test day): a stronger
  3DNR at high gain (Waybeam's NR3D fields not known), a softer intra refresh at ≤200 kbit/s.
- Video presets are the station's (owner, option «А», 2026-12-05; NOT released): one list (9 slots + «Авто» limits)
  in video-presets.json `_slots`/`_autoLimits`; a camera/stream keeps only its last preset, bitrate, «Авто» and gets
  that preset again on connect (once per run); old per-camera lists migrated (camera seen last). Archive copy fixed:
  snapshot_validation accepts the station's identity notes (typed) and small unknown JSON keys; «Архів пристроїв»
  restore/delete make no automatic copy. «Видалити» from the archive forgets the camera completely (owner, option
  «Б»): record, streams, own password, last presets, addresses, FC port, windows (devices.deviceForgotten → forget()
  in each store); found again it is a new record (it takes the id written on the camera; unknown password →
  «Перепрошийте її»).
- Трансляція відео: окрема вкладка «Трансляція» в налаштуваннях станції; вибір — чисте відео / відео з OSD /
  усе як на екрані, розмір, кадри, бітрейт; будь-яка адреса (rtsp/rtsps/rtmp/rtmps/srt, логін в адресі)
  у сховищі Windows; без другого підключення до камери; повтор кожні 5 с; втрата сигналу з дрона
  не обриває ефір (заставка «Немає сигналу з дрона»); бітрейт сам знижується/повертається;
  Windows не засинає під час ефіру. Резервний сервер не потрібен (рішення власника). Лишилося: перевірити
  на реальному сервері, YouTube/Facebook і SRT.
- TARGET TRACKER ON THE CAMERA (owner 2026-12-15; station #633 + firmware #52; NOT verified on the drone): at a capture
  (click, or the radio's middle position) the station sends only the point and the age of the frame the pilot saw
  (type 6 with a 6th value: `lock=1&x&y&age`, age = LEAD_S + rtt/2); while «Захват цілі» is on it sends `arm=1` every
  1 s (the camera keeps 16 grey frames, so the capture lands on the frame the pilot clicked and is fast-forwarded).
  The camera's uh_zone thread runs uh_track_core (a port of zone_tracker.ZoneTracker, same constants and rules) on
  324-px grey frames of VPE port1 (window on: port1 alternates the whole field / the window's crop, frames told apart by
  8×8 signatures); 10 % CPU token budget; out of the frame 2 s = released on the camera too; `/etc/uhtrack-off`. Each
  tracked frame → `trk s x y q n` → agent → type 0x86 to the pilot's station → camera_zone: the box, «шукаю…»,
  «ціль за кадром» follow the camera; the PC tracker keeps running beside it and leads when the camera refuses (plain
  ground, USB picture took port1) or is silent > 1 s (CAM_STALE_S). Agent metric `uh_zone_fast fwd old trk` (3rd number =
  capability). Zone ⚙ info: «ціль веде камера (процесор N %)». Status JSON `trk {s,x,y,q,cpu,fps,m,e}`.
- CAMERA 2 IN STEP (owner 2026-12-17 «відео з юсб камери відстає», «мета, щоб вони працювали одночасно»): FFmpeg's
  parser held every frame until the next one began (measured: 35.7 ms at 30 fps, 42.4 ms at 25 fps). frame_flush adds an
  access unit delimiter (ts + 1) after each frame on the loopback copy and maps FFmpeg's times back to the camera's;
  camera 2 then decodes at once. stream_sync: main frame capture times from Waybeam's sidecar (UDP 5602, asked only
  while camera 2 plays; LAN/WireGuard only), camera 2's from its RTP time (same CLOCK_MONOTONIC); the faster stream
  waits ≤ 60 ms (2 ms steps), nothing waits when camera 2 is stale (0.25 s), far behind or the sidecar is silent.
  Black box `video-sync`. E3822A bench (LAN): by capture times camera 2 was 41 ms behind (range −1…58) → 0 ms with
  the delimiter (main unchanged: Waybeam's frames already came out at once), sync waits 0–4 ms. NOT seen by the
  timestamps: the analog thermal core + CVBS grabber + USB transfer before DQBUF; firmware PR #71 stamps camera 2
  at uvcvideo's frame start (covers the USB transfer, ≈ a frame), NOT verified on the drone. The rest needs a
  hand-wave test (both cameras see a moving hand) on the owner's test page.
- Two cameras on the flight bar (owner plan 2026-12-16, PR «Два потоки: рядки й графіки»): camera 2 = the USB device's
  own stream (port + 1). Each camera its own preset from its own row; the SAME ladder for both «Авто · 0,1 · 0,3 · 0,6 ·
  1,2 · 2,5 · 4 · 6 Мбіт/с» (main: keys 2…8, keys 9/0 free for own presets, LADDER_VERSION 3; camera 2: second_presets.py,
  each step with that device's own frames/picture, mirrors uh_usbdev.c). Camera 2 «Авто» keeps its frames (smooth over
  sharp): bitrate down, then a smaller picture, then pause; both «Авто» share the link, camera 2 yields first
  (on the camera th_split, th_level). No overload warning (owner correction 2026-12-16). Firmware fw#65
  (k100…k6144, "ladder":true) — older firmware gets its nearest min/bal/max. Camera 2 is BLUE (badge, row, chart
  lines); each row shows its own ping (camera 2 = ping + its jitter beyond the main video's), loss shown when ≥3 %;
  the pulse's big number is gone (graph only); «Зв’язок» has a «Швидкість» chart, all three with camera 2's line.
  NOT verified on the drone. Keys 1…0 with camera 2 on the big screen still do nothing (Main.qml, follow-up).

- Presets «Авто 1 · Авто 2 · 8 steps» (owner 2026-12-17): ONE station-wide set, not tied to a drone or a camera. Key 1
  «Авто 1» (default 0,1…6), key 2 «Авто 2» (default 0,1…1,2), keys 3…0 = 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6 Мбіт/с
  (kbps 100/200/300/600/1024/1946/3482/6144, 1024-based; LADDER_VERSION 4). «Налаштування станції» → «Відеопотоки» ONLY
  edits the set: «Авто 1» and «Авто 2» each with ITS OWN bitrates, ping, reaction and loss protection (owner: not
  shared), a click on a step changes its bitrate
  (frames follow it), «Скинути» = the 8 defaults; no drone tabs, no camera rows, no choice there. Which preset each
  stream runs is chosen only in the flight-bar menu or with keys 1…0 (remembered per camera); each camera picks its own
  frames and picture size. Main camera: the agent has one «Авто», so the station swaps the table's lim= line to the
  chosen «Авто» (any agent). Camera 2: «auto» + amin/amax and the exact step bitrate (k<kbps>) to a firmware that says
  "anyKbps" (Uhiles fw#73); fw#65 gets the nearest of its seven steps, older the nearest of min/bal/max with its own
  «Авто» tuning.
  NOT verified on the drone.

- Bench 2.1.32 fix (2026-12-16): the PC sound output is opened at the flight's start (relay attach), muted or not, in its own thread; unmute opens nothing (first unmute had stood the station 1,1 s). Not verified on hardware.
- FIRST FLIGHT AFTER A CAMERA RESTART (bench 2.1.33, 2026-12-17, E3822A): (1) camera 2 «немає сигналу · відновлюю» all
  flight while its packets came: the window's retry for camera 2 never re-opened the player (extra_windows.reconnect
  returned False → the QML Timer only restarted itself), and the SDP kept one name for every loopback port, so a new
  relay (camera restart) left the player on the old port. Fixed: reconnect = re-open (retry 0.5 s for camera 2), the port
  is in the SDP name (`push-<id>-thermal-<port>.sdp`, the old file removed). A player opened with no packets errors after
  ≈10 s (av open 8 s + read 2 s). (2) main video 4–5 s to the first picture when the flight starts before the station's
  agent runs again on the camera: key frames then only over SSH (a login ≈2.5 s at boot load). A start that could not
  log in at all (camera still booting) now retries in 5 s, not 60 s. Bench after: camera restart → flight ≈30 s later:
  first full frame 0.17 s, camera 2 picture ≈1–2 s. A flight started within ~25 s of a restart/update still waits for the
  agent — fixed after 2.1.33: the camera starts its agent itself at boot (Uhiles S97uhagent, `camera-firmware.md`). Flight summary:
  «камера 2 (USB) без картинки» (amber) from `thermalShownFps` (its window's shown frames) when ≥3 s.
- HOME-SCREEN PAUSE FOR A CAMERA NEVER FLOWN (bench 2.1.34, E3822A, 2026-12-17): no boot config yet and no flight with this
  station → no home agent → 4 Mbit/s on the home screen. Fix (station, camera_agent `_home_follow`): on the home screen any
  station camera whose video arrives becomes the home camera (kept while its video arrives, paused counts); its agent starts
  status only, pauses the video and writes /etc/uhagent.boot. Firmware unchanged: «paused from boot» would break other
  stations and the first picture. Two cameras streaming at once: only one is paused (one agent at a time).

## Recording with sound on Windows = MP4 (2026-12-19)

Default recording is MKV (#781), but on Windows Qt's H.264 encoder (h264_mf, Media Foundation) gives the Matroska muxer frames
with going-back time stamps once a sound track is mixed in («non monotonically increasing dts», file silent/broken; the
Windows CI test `test_the_cameras_sound_goes_into_the_recording` failed on it, also reproduced locally). The same frames in MP4
are fine. So `dvr_runtime.container_options`: Windows + MKV + sound on = the file is recorded as MP4; sound off or other
systems keep MKV. Cost: on Windows a recording with sound is again an MP4 (does not open after a power loss). NOT verified on
the drone/hardware. Own fix later: a different encoder or muxing the audio separately.

## The station's own recorder: one file that opens after a crash (owner 2026-12-24, built, ON; NOT flown)

**What it is.** The flight record is written by the station itself (`dvr_own.py`), not by Qt: ONE file under its final name from
the first second, that opens after a hard crash or a power cut; nothing is joined. The fallback since 2.1.54 is the spare recorder
in a process of its own (first entry of this file), no longer Qt's recorder in parts. Switch: `dvr_runtime.OWN_RECORDER`.
- **The file** (`crash_mp4.py`): FFmpeg's `hybrid_fragmented` MP4 (PyAV, already shipped). While written: a row of 0.5 s
  fragments, each with its own index; closed properly it gets an ordinary index and is an ordinary MP4. The bytes go to a
  disk thread and are forced onto the disk every second. A plain fragmented MP4 was tried and not taken: a cleanly closed file
  stays fragmented for ever and its length in Windows is a fragment short.
- **After a crash** the file plays and seeks as it is, but Windows' engine shows no length, and zeroes at the end (a power
  cut) make that engine stop. So 8 s after the next start its whole packets are copied into an ordinary MP4 of the same name
  and time (`crash_mp4.mend`, in the join's queue, never while recording; nothing encoded again; the cut file stays until the new one is checked): «Запис, що
  обірвався, збережено: …». Found by the kept place of the `mdat` box, so also in the spare folders.
  A power cut can also end the file inside a fragment's index: FFmpeg then refuses the WHOLE file until the station has mended
  it (`readable_end` leaves the broken index out). A killed process does not do that: an index is written in one piece.
- **The encoder** (`own_encoder.py`): `h264_nvenc`, `h264_amf`, `h264_qsv`, `h264_mf`, the first that passes a real trial at
  the record's size: 1.5 times faster than the pictures come, times and order kept, no B-frames, the result decodes back to the
  same pictures. Tried in the background when the video appears (0.2–0.5 s), before REC. One that took the station down in its
  trial is not tried again (`recorder-encoders.json`). libx264 (GPL) is used only off Windows (tests).
- **Threads.** The screen's thread puts a reference in a line; one thread converts, encodes and packs, one writes the disk. The
  line holds at most 90 pictures and 256 MB.
- **When the encoder dies, hangs (3 s) or does not keep up** (the line is full): everything not in the file goes, in order, to
  the spare recorder (up to 2.1.53: Qt's, in parts); the file gets its end. No question; the line after the flight: «Запис збережено у двох файлах: …»; the
  black box: `record-fallback`. Nothing written yet = one file, the spare recorder's. A full or dead disk = the spare folder, as before.
- Another picture size in flight is scaled to the first one's. Sound: AAC on the record's clock.
- **Frame times:** `time.monotonic()` steps 15.6 ms on Windows with Python 3.11, so 2.1.50 and older rounded the pictures' times
  to that. Now a fine clock on the same base (`FineClock`): 16.4–17.0 ms between pictures at 60 fps.
- The thermal file uses the same writer (its H.265 as it comes).

**Measured** (owner's PC, 2026-12-24, release libraries: Python 3.11, PySide6 6.8.3, PyAV 18.1.1; the method of «Record in parts»;
1080p with sound, 40 s each, the installed 2.1.50 station open beside it):

| | own, NVENC 60 | own, AMD 60 | own, Windows' 60 | **Qt (2.1.50) 60** | own, NVENC 30 | **Qt 30** |
|---|---|---|---|---|---|---|
| CPU, % of one core | 28 | 34 | 109 | **119** | 16 | **59** |
| Memory, MB | 249 | 153 | 447 | **406** | 249 | **409** |
| Stall at REC, ms | 8 | 8 | 10 | **33** | 10 | **30** |
| Longest stall after, ms | 10 | 13 | 9 | **12** | 14 | **13** |
| Stalls over 20 ms / dropped frames | 0 / 0 | 0 / 0 | 0 / 0 | **0 / 0** | 0 / 0 | **0 / 0** |
| Taken / in the file | 2400 / 2400 | 2400 / 2400 | 2400 / 2400 | **2394 / 2392** | 1199 / 1199 | **1198 / 1198** |
| Picture, mean / worst dB | 48.7 / 38.7 | 51.9 / 39.7 | 45.3 / 38.1 | **42.7 / 41.9** | — | — |
| Mbit/s | 5.6 | 11.6 | 6.2 | **10.1** | 5.2 | **5.1** |

(The CPU includes the test's own source, about 9 %.)
- **Hard kill** at 1080p60: 3 s: 0.48 s lost, 7 s: 0.40, 12 s: 0.27 (NVENC), 5 s: 0.42 (Windows' encoder); every picture up to
  there once, at its time. A power cut adds up to a second (the forced writes): about 1.5–2 s, by design, not measured.
- **Failures** at 1080p60 (30 for the first): encoder dies, hangs, is slow, never opens: no picture lost or doubled
  (210/210, 419/419, 479/479, 418/418), sound in step within a few ms; ONE stall of 33–43 ms (53 at 60 fps) when Qt's encoder is
  made in flight, 0–3 display frames; memory up to 810 MB for a moment.
- Length: 85 s at 60 fps: 5099 / 5099, memory 250 → 256 MB. A 40 min file at 60 fps (144 000 pictures, 882 MB, made of repeated
  packets): closed in 0.04 s, mended after a cut in 6 s.
- Windows' media engine: right length, exact seeks, sound (a finished file and a mended one).

**Tests:** `test_dvr_own.py` (real encoder: kill, cuts and zeroes, dying/slow/hanging encoder, full disk, formats, thermal file),
`test_dvr_recording_qt.py` (both recorders).
**NOT proven:** a real flight; a real power cut; the camera's picture with the whole station running; Intel's encoder (none here:
its trial simply fails); a real record longer than 85 s; the players by eye and ear. Ground check: `testing.md`.

## Record in parts: parts while flying, ONE file after the flight (owner 2026-12-23; the fallback in 2.1.52–2.1.53; NOT WRITTEN since 2.1.54)

**Decision.** The owner chose option «1» of three: parts while flying, JOINED into one file after the flight. Right after
that he asked for the simplest thing, his words: «можна так зробити, щоб просто зберігала на обриві станції ?» — one file
that is simply whole after a crash, no parts. That was checked first (2026-12-24) and **cannot be done with the recorder the
station ships** (Qt's `QMediaRecorder`), measured on the owner's PC by killing the recording process hard at 3, 7 and 12 s:
- MP4 (and MOV, the same writer): never opens after a kill (3 of 3). Its index is written at the end; Qt gives its writer one
  option only (`movflags=negative_cts_offsets`), so a fragmented MP4 cannot be asked for.
- MKV: opens after a kill with every frame up to about the last second, but Qt offers no H.264 for it (MPEG-1/2/4 part 2 and
  MJPEG only; H.264 asked for is ignored): an old software codec for the whole flight. Not taken.
- AVI: opens after a kill with H.264, but the sound track loses its times (the last sound packet stood at 0.01 s of an
  11 s file) and AVI keeps no real frame times. Not taken.
A single crash-safe file needs the station's OWN recorder (PyAV: `h264_mf`/GPU encoder, fragmented MP4): the libraries are
shipped, but it replaces the recording engine (frame conversion, encoder choice per GPU, load in flight). NOT built; a
separate decision. What is built gives the pilot the same thing to look at: one file.

**The two ways, side by side.** Parts + join (built): a crash or power cut costs at most the last minute; the pilot sees one
file, and after a crash one file at the next start; cost: a second copy on the disk for a few seconds after the flight.
Own recorder with a fragmented MP4 (not built): a crash would cost 1–2 s and nothing would be joined; risk: a new encoder
path in flight on every PC, not proven anywhere.

**What was built** (HISTORY: the writing of parts, `PART_S` and `_offer_next` are removed; only the join and `joinLeftovers` remain):
- While recording: parts of 60 s in `<record name>.parts` beside where the record will be (`0001.mp4`, `0002.mp4`, …,
  `parts.jsonl` = each part's first frame on the record's clock, written to the disk at once). The folder holds no file of
  the record until it is whole. Why 60 s: a cut loses a minute at most; every seam runs a second encoder for under a second.
- The seam (no frame twice, none lost, nothing re-encoded): the next part's encoder is started ahead and gets the same
  frames as the part before. Qt refuses frames while an encoder starts (8 frames on CI's Linux): those frames are KEPT
  (`_offer_next`, at most 90 frames and 96 MB) and sent in order, 3 at a time, with their own times, so a part holds every frame from
  its first one, which is a key frame. The join keeps of the part before only the frames older than the next part's first
  frame and goes on from that key frame. Later parts keep the picture size of the record's first frame (a size change in
  flight would make parts that cannot be joined).
- The join (`dvr_join.py`, PyAV = the FFmpeg libraries already shipped for the thermal file; no program, no new
  dependency): packets copied, times moved to the record's clock; the new file is written inside the parts folder, opened
  again and checked (frame count, length, size), gets the time of the last part, moves to its name, and only then the
  parts go. One part = only a rename. Runs in its own thread at Windows background priority, never while a recording
  runs; a new recording cancels it (the half-made file goes, the parts stay) and it is done again after that recording.
  Given up after 15 min. Closing the station waits for it 20 s at most.
- Not joined (the parts stay, nothing is lost, a line says so): no room for a second copy (sum of the parts + 50 MB;
  tried again after the next record and at the next start), frames stored out of order (B-frames), another codec, size or
  sound format between parts, a joined file that fails the check, a timeout. Parts whose header differs but whose size
  is the same are joined (H.264: the part's SPS/PPS go in front of its key frames).
- After a crash or a power cut: 8 s after the next start `joinLeftovers` finds parts folders in the recordings folder,
  the spare folders and the settings' list `dvr/unjoined` and joins what is whole. A part cut by the crash has no index
  and does not open: it is left out and removed (it cannot be repaired by copying), and the line says «Остання хвилина не
  збереглася».
- The record moved to a spare folder (disk full or gone): it is a record of its own there; each folder gets one file.
- What the pilot sees: nothing new. «Запис збирається в один файл…» then «Запис збережено: …» after a flight of more than
  a minute; in «Польотні логи → Відео» a record still in parts is one line: «запис збирається…» or «запис у N частинах»
  with «Відкрити папку» (no «Видалити»). No setting, no question.
- Readers of recordings, checked: the video list and disk figure (`video_library.scan`: parts counted and listed), the
  flight summary's videos and the black box links (`flight_journal.videos`: by the file's name and time; the joined file
  keeps the flight's time), the thermal file (`current_path()` = the file the record will be, so it lies beside it),
  «Запис» settings and the free-disk checks (unchanged: they look at the folder). The thermal file itself is still one
  file written to the end (a crash loses it): not in this work.

**Measured** (owner's PC, 2026-12-24): 20 parts of 61 s, 1080p30, 12 Mbit/s with sound = 1838 MB joined to one 1807 MB
file of 1201 s in 6.2 s at background priority (3.9 s at normal). Real encoder (`h264_mf`): key frame every 1.4 s, no
B-frames, no refused frame at a seam here.
**Seam cost** (owner's PC, 2026-12-24, real Qt recorder, 1080p frames through `QVideoSink` + `LatestFrame`, 5 min, 23
seams, against one file): longest screen-thread stall at a seam 12.0 ms at 60 fps and 6.9 ms at 30 fps (none over 20 ms;
the only long stall, 120–150 ms, is the START of any record, with or without parts); no display frame dropped or late;
every frame taken is in the file (17991 / 17991); record's code per frame 0.06 ms at a seam against 0.04 ms; the encoder's
CPU about doubles for the 0.15 s of a seam (337 % of one core against 183 % at 60 fps; this PC encodes in software, a GPU
encoder is not measured); +250 MB of memory for a moment. A second encoder that starts slowly (5 s) or never: the part goes
on, no frame lost; the 24–36 ms stall found there is fixed (kept frames bounded to 96 MB, sent 3 at a time, freed off the
screen's thread): 6 ms after. An encoder that is always too slow to start = the record stays one part (as unsafe as 2.1.48),
silently. Windows' media engine opens the joined file, gives the right length and decodes pictures at every seam; the
player by eye is the ground check.
**Tests:** `test_dvr_join.py` (seam by frame times and pictures, sound through seams, interrupted join, timeout, crash,
no room, disk full while joining, failed check, B-frames, sizes, headers), `test_dvr_runtime.py` (the end of the file),
`test_dvr_recording_qt.py::test_real_parts_joined_are_one_file_with_every_frame_once_at_its_time` (real encoder and join).
**NOT proven:** a real flight; a real power cut; 60 fps 1080p from the camera through a seam on the flight PC (two
encoders for a moment); the sound's step at a seam by ear (under 1/20 s by the times); a GPU encoder that writes
B-frames (then the record stays in parts and says so); the standard Windows player on a joined file (same writer as
today's file). Ground check: `testing.md`, «Record in parts».

