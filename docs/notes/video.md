# Video: presets, «Авто», losses, picture, camera 2

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order. Split 2026-12-25: «Зона», the target lock and the zoom
window are in `video-target.md`; recording, broadcast and sound in `video-recording.md`.

- A REAL LINK IS RECORDED FOR THE «АВТО» BENCH (2026-12-25; NOT on the camera, NOT through the tunnel, NOT on Starlink; OFF as a
  rule, no UI). `UH_LINK_RECORD=1` before the station starts: `link_recorder.py` writes `link.jsonl.gz` into the flight's folder,
  `tools/link_trace.py` says what the link did and makes the «uhlink 1» traces of `tools/auto_bench`. Send times come from
  Waybeam's «sidecar» (UDP 5602), the agent is unchanged; the age of a command is measured by clock exchanges every 20 ms, because
  the agent's `ageMs` counts from the last command's ARRIVAL and hides a queue. Whatever hangs on the relay's `tape` only puts a
  tuple into a deque. Found with it: today's «Авто» is unstable on a shared drop-oldest queue (LTE): of 12 seeds 6 gave a command
  age p95 of 229–269 ms, 6 of 649–789; compare at least 12 seeds and the whole spread, never one run. What is
  recorded, sizes, the smallest agent change: `docs/LINK_RECORD_UA.md`; `tools/auto_bench` itself is in PR 966. A camera
  restart in a recording is cut into parts (`link_trace.parts`: its clock jumps by more than an exchange can hide); the day:
  `docs/STARLINK_DAY_PLAN_UA.md`.
- BENCH 2.1.52, three finds (for 2.1.53; checked off screen only, NOT on the station):
  · The small main video (swapped) has its own black backdrop: the big thermal picture showed through its bars (`mainSmallBackdrop`).
  · «камера на зв’язку: виберіть «…»» only when the camera really answered after the loss (`answerAge` = when its answer came, not
    when it was looked at), and never when «Авто» goes there or the station is moving the video.
  · The window minimised during REC or a broadcast: Windows draws nothing, so the camera 1 picture goes into the file instead
    (`camera_only.py`: 15 a second, the file's size, the mark «вікно згорнуто · лише камера 1»); the OSD and the windows are not in it.
    Made in a thread of its own, once for both: on the screen's thread a picture took 14 ms (up to 41, the first 252). Measured on
    Windows 2026-12-25, a really minimised window, 1920x1080, REC and the broadcast's queue together: 0.2 ms a picture on
    the screen's thread, no hole in the file (longest gap under 0.2 s); a covered window goes on at 30 a second.
- EACH CAMERA KEEPS ITS OWN «АВТО»'S LIMITS (owner 2026-12-25: «не має бути Авто 1 спільне для двох камер, тоді для чого взагалі
  обирати авто 2 для другої камери?»; for 2.1.54, NOTHING of it verified on the drone). Replaces «ONE CHANNEL FOR TWO CAMERAS» of
  2026-12-24 (`th_split`: «Авто»'s rate was both pictures and the spares, the small camera at most ¼), which 2.1.52 and 2.1.53 have.
  - ONE controller (`au_*`), for the TOTAL of what is on «Авто»: between the sum of the lowest limits (under it only camera 2's floor
    of 64) and the sum of the highest. `th_split` divides it from the limits alone, with no memory: each its lowest, then the camera
    on the full screen up to its highest, then the small one. Not enough for both lowest: camera 2 goes down to 64 (5 fps), the
    main video keeps its own. Never paused before both are there. Two controllers (a823c4ca) were tried and dropped: two reviews of
    PR 965 found ten faults, nearly all in how the two told each other of swaps, outages and failures.
  - A swap is only another division: nothing reset or relearned. Heat lowers the total: warm and hot shares are of one camera's highest,
    so the two never send more on a hot chip than one was allowed.
  - Good link: both at their own highest, so 0,3 + 0,2 = 0,5 may go out. Camera 2 takes no more than its picture can use (`full` of
    `/api/v1/pip`: a 256x192 thermal ≈ 0,36 Mbit/s, a 720x576 grabber ≈ 3).
  - Spares («Захист від втрат»): only camera 1 has them (RTP type 99 is never protected), and they stay inside camera 1's part.
  - With two cameras only (one camera, or camera 2 by hand: second for second as before, 600 000 random seconds compared):
    steps down longer where bad seconds follow each other (×0,65, then ×0,55; the total starts higher over the same link; bad seconds
    apart, as with a steady 1 % of loss, step ×0,75 as one camera's), but first
    only to where the small one is at its lowest; steps up ×1,3 while far under the rate that failed; a bad second on the
    quick way back to a proven rate halves (the small one first) and waits 3 clean seconds instead of ending it; again within 10 % of the
    same rate, or a 4th before it climbs again = ended; a second outage on that way does not lower the proven rate;
    a failure older than 10 minutes is forgotten even if lone bad seconds never let the clean ones add up.
  - Nothing proven yet (first start): the middle of camera 1's limits, as with one camera, not of the total's.
  - THE LOSS is both cameras', weighed by packets (`video_presets.link_loss`, station only, to the agent only): with camera 2 big camera 1
    sends about 15 packets a second and an overload was seen late. What the screens show stays camera 1's own.
  - LEFT FOR THE NEW «АВТО» after the Starlink recording: the slow climb after a long weak link, the probes of a rate that failed,
    and the regulator settling about 1 % over the link (under 2 % lost is no reason to step down; the slow reaction worst of all).
  - By simulation: a collapse of 6144/3037 to 250…4000 kbit/s fits in 6–18 s (one shared limit: 6–34); after an outage both are back
    in 5–10 s, also with one bad second anywhere. THE PRICE: a link that carried the old shared limit but not both cameras' highest is
    tried from time to time, 12–36 lossy seconds in 25 minutes where it was none; on a link that never lets the big one reach its
    highest the small one stays at its lowest (lower the big one's limit to give it more); after minutes of a really weak link
    the way back to both highest takes 1–10 minutes (up to 7 with one shared limit, to less), the small one last.
  - Which one is big: bit 3 of the video flags of the pilot's status request (`Main.qml` cameraTwoBig → `second_presets.setBig`), counts
    after 1 s, never saved; a silent station changes nothing. The one that gives lowers first, the other rises 0,5 s later. No encoder
    is opened anew.
  - No new field: camera 1's limits come in the presets table, camera 2's (`amin` / `amax`) are in `/api/v1/pip`, the agent reads
    them there. An older station works as before. Firmware without `cap` (Uhiles up to 2.1.51): the same order by its levels (all,
    half, a quarter, the least). A new station with an older agent: the old sharing until the camera is updated.
  - A step by hand is whole and no part of the total (camera 2 by hand: the main video keeps its own limits). Main by hand + camera 2
    «Авто» (`mc_second`): starts at 300 (inside its limits), ×1,25 every 2 clean seconds, halves at every bad one; a rate that fails for
    over 3 s, or twice right after it came to it, waits 30 clean seconds, then twice as long, up to 240.
  - Camera 2's frames are the firmware's (`uh_usb_stream_cap`): 5 at 64 kbit/s, at most 15 under 200, all of the device from 200 on.
    So 0,1–0,2 is 15–25 fps; it was at 5 because the old sharing gave it 64.
  - The bar's rate of camera 2 is an average of 4 s (`camera_thermal.RATE_S`). Measured 2026-12-25 (2.1.53, LAN): at 64 asked the encoder
    sends about 91 on average, and a whole picture every 2 s made the bar jump 46–160. The camera's part is open (firmware).
  - F12, 158 kbit/s came of 64 asked: such a peak, not the mean. Why 91 and not 64: by reading only. At 5 fps the
    firmware opens the encoder for 25 fps and tells it 64×25/5 = 320 kbit/s, right for ordinary frames, but asks a whole picture every
    2 s (every 10 frames) where the encoder counts on one in 25: up to 2,5 times the whole pictures, not taken off the rate. To
    prove: `kbpsReal` of `/api/v1/pip` at the floor beside a build with `UH_USB_KEY_US` 5 s. At 0,1–0,2 the asked rate is no longer the floor.
  - Kept: a lower limit («Авто 2» 1,2) does not forget the main video's rate proven before; a raised one climbs ×1,25 a second.
  - A RAISED LIMIT TAKES CAMERA 2'S SHARE (trial 2.1.54-rc1, fault 4; NOT repaired, needs the agent). `th_split` divides by the limits
    alone: camera 1's new highest takes the whole total at once and camera 2 stays at its lowest until the total has climbed. Host build,
    clean link, 1229 → 6144 beside 2048: camera 2 goes 2048 → 100 for 4 s, 256 for 2 s, whole after 9 s. Camera 2 on the full screen: no fall.
    Proposal, tried on a copy (all C tests pass): while `au_raise` lasts, `th_two` gives camera 2 no less than it had when the limit was raised
    (never more than its highest, nor under camera 1's lowest); the growth goes to camera 1. The total is the same second for second, the first
    bad second ends it (today's division again). The price: camera 1 climbs 2048, 3072, 4352… instead of 3996 at once. Needs C tests for
    a swap, heat and an outage during the raise, and an independent review.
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

- ONE LIMIT FOR THE FIRST PICTURE AFTER THE PLAYER OPENED AGAIN (2026-12-25, not released, not checked on the drone). A camera that
  never answers the request for a full frame: the first picture came 6.06 s after the join, now 3.04 s (real UDP, FFmpeg, `_put`).
  The relay's hold (JOIN_MAX_S) and the player's «corrupt» pause ran one after the other; the first corrupt pictures after a join now
  wait only for what is left of its 3 s, and a decoder that is behind is not held longer. As before: a full frame ends the wait at
  once; a reference lost in normal play has its own 3 s; when the first packet comes > 0.5 s after the join, the 3 s count
  from it; a later pause or a slow broken full frame moves nothing (review of #982: 3.97–5.97 s, now 3.03).
  A wave learnt within the limit ends with it (was up to 4.43 s); one learnt after it still begins a new 3 s («Тести 2.1.13» item 10). Tests: test_join_limit.py.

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

- «АВТО» ON A RECORDED STARLINK FLIGHT (2026-12-29, no drone, #1042): `python tools/auto_replay.py [starlink-a] [--seconds]` gives
  the agent's own «Авто» (`src/agent/auto_replay.c` includes uhagent.c) a real flight second by second (profiles:
  `starlink-network.md`), with what stands between the link and «Авто» modelled: no ping for 6 s after an outage, no figures
  for 4 s after a video pause. «Авто» itself is unchanged. A replay, not a station: nothing below was seen on a running one.
  TWO THINGS THE LOGS DO NOT SAY, so the replay runs each both ways: (A) is the second the video returns in clean, or does it
  carry the outage's packets as loss? `RtpStats.feed` counts the whole sequence gap as loss (2/5/9 s gap → 80/91/95 %, only a
  jump ≥3000 packets is forgiven), but if the station still says «lost» in that second «Авто» never sees it. (B) does the way
  up live through the outage (camera hears «no video»: the quiet path) or die with it (after 2.2 s «no station»: the lowest at
  once)? A profile knows only drone → pilot.
  RESULT, THE WHOLE FLIGHT, «Авто 1» 100…6144 (run with the way up alive and the gap as loss; A changes nothing here):
  flight a (24 min) 97 % of the time at the lowest 100 kbit/s, mean 134, 19 video pauses, under 30 fps 98 %; flight b
  (6.5 min) 73 % at the lowest, mean 621, 6 pauses, under 30 fps 88 %. With the way up dead too: a the same, b 87 % at the
  lowest. «Авто 2» (100…1216): 93 % / 85 % at the lowest.
  WHY 1, LOSS: 34 % / 46 % of the seconds with a signal lose ≥2 % (mean 11.5 % / 14.3 %, in bursts, at a sender's 1 Mbit/s,
  so not from the channel's width); every such second is «bad», a step down, and the hold after a failed climb only grows.
  Halving the loss changes nothing. The loss taken out (one-off runs, not an option of the tool), time at the lowest a / b:
      way up alive:      return clean 56 % / 0 %,   gap as loss 56 % / 44 %;   jitter out too: 19 % / 0 % and 40 % / 0 %
      way up dead too:   return clean 55 % / 42 %,  gap as loss 55 % / 61 %;   jitter out too: 21 % / 1 % and 52 % / 14 %
  So in flight a delay and jitter hold it low even without loss; in flight b what is left depends on A and B.
  WHY 2, THE RETURN AFTER AN OUTAGE (found by the reviewer): with the gap as loss, `au_quiet_end` starts the quick climb and
  the same `au_second` cancels it (`if (why && !back) au_fast = au_raise = 0`). Outages alone on a link clean between them,
  time near the top a / b (mean kbit/s):
      way up alive, return clean      99 % / 95 %  (6132 / 6029)     way up alive, gap as loss      67 % / 9 %  (5330 / 2190)
      way up dead too, return clean   88 % / 82 %  (5606 / 5285)     way up dead too, gap as loss   16 % / 9 %  (1766 / 916)
  SEEN ON A RUNNING STATION (2026-12-29, same day; the trial station off-screen + the virtual camera, «Авто 1» at 6144,
  a clean link of 2–4 ms, one run, no drone): (A) THE GAP COMES AS LOSS. In the second the video returns the station
  sends lost = 0 and loss 62 % / 75–78 % / 92 % (video-only outage of 2 / 5 / 9 s); `held` is up in that very second but
  is not sent, the ping is hidden for 6 s. «Авто» does not step down on that one second, but its quick climb is cancelled,
  as the replay said. 2 s: no step at all, stays 6144. 5 s (twice the same): «lost» from second 2, one step 6144 → 4608 at
  second 5, then 10 s nothing and +10 % every 10 s: 5056, 5568, 6144 about 31 s after the return. 9 s: 4608 → 3456 → 2624
  in the outage, 3200 after 24 s, 5184 after 70 s. (B) WHAT A CUT BOTH WAYS COSTS (`обрив увімк`, 5 s, twice): the lowest
  100 at once, the return second again 83–85 % loss, then 128 after 11 s, 192 after 21 s, 448 more than a minute later.
  Whether a real Starlink outage cuts the way up too, a virtual camera cannot say: read the camera's reason («no station»
  or «no video») in the first ground test through Starlink (step 8). So of the four lines above the two «gap as loss» ones
  are the real ones, and point (1) below is confirmed as the first thing to build: with it both returns become the quick
  climb. THE BENCH FOR THIS: a station in Windows with the virtual camera in this PC's Linux gets no video by itself (the
  agent sends it to 127.0.0.1, where it sees the station through its made link): a small UDP forwarder in Linux,
  127.0.0.1:port → the PC's address, is needed. Seen by the way, not looked into: another program on UDP 5600 of the PC =
  the station still picks 5600 and shows «camera silent».
  SMALL LIMITS OF THE MODEL (third review, none changes a figure above but the pauses): the station also hides the ping for
  6 s after a frozen picture (`held`), which the replay does not know: 19 pauses in flight a are an upper figure (15 with
  every lossy second taken as held); an outage inside the 4 s after a pause is not looked at.
  LIMIT OF THE REPLAY: a recorded second is as bad at 100 kbit/s as at 6 Mbit/s, so what a lower bitrate would have won is
  not in it; the other system's own «Авто» sat low in the same way and its delay did not get better (7.0 % of seconds over
  200 ms with it, 7.6 % without), which says the same: on this link lowering does not buy anything.
  FOR THE NEW «АВТО» (step 9, not decided, not built): (1) the gap of an outage is not loss: neither the station's figure nor
  the quick climb may take it for one; (2) judge a step down by its result: loss the same after it = not the channel's width,
  stop lowering and go back; (3) loss of this kind is answered by repeating or spare packets, not by bitrate; (4) no video
  pause for loss alone.
  (1) IS BUILT (2026-12-31, no drone): `rtp_relay.Outages`: a silence of 0.5 s and more after at least 1 s of packets coming =
  an outage, what is missing in it goes to `cutPackets`, not to the loss (camera 2 the same; a silence under 0.5 s and a link
  full of holes stay loss; a full frame is still asked). In the agent the first figure after quiet seconds or no station does
  not count its loss (`au_gap`, once in 4 figures), for an older station. Old and new go together both ways.
  Near the top of the time, a / b, outages alone (mean kbit/s):
      way up alive   both old 67 % / 9 % (5330 / 2190)   only the agent new 88 % / 66 % (5917 / 5343)   station new 99 % / 95 % (6132 / 6029)
      way up dead    both old 16 % / 9 % (1766 / 916)    only the agent new 45 % / 30 % (3069 / 2251)   station new 88 % / 82 % (5606 / 5285)
  AFTER THE REVIEW (same day) the station forgives less: only a hole after 5 s without another (1 s when the video begins),
  the rest is loss. Without it a link of 1.1 s on / 0.6 s off (34 % lost) read 0 % on the screen and passed the link test.
  Packets out of place at the edge of an outage (0.1 s) or straying through in it (two bursts at most, 10 s) no longer turn
  it into loss (one was 64-67 %). The pilot sees it apart: «Зв'язок щойно уривався» (link doctor), a warning in the link test, `cutPackets` in the
  black box. A link that collapses into short bursts is loss from its third second on (second review: 0 % for 10 s
  when every burst was a stray). Fewer than 5 packets missing (`link_doctor.CUT_WARN_PACKETS`) are no word to the pilot.
  THE PRICE: in the two flights the outages come in rows, so «Авто» gains less than the figures above, which take every outage as
  told apart. Outages alone of the raw logs through the real counter and agent, 100…6144, mean kbit/s a / b:
      way up alive   old 511 / 1219   only the agent new 829 / 4136    both, as built 4130 / 4583   every hole forgiven 6132 / 6048
      way up dead    old 390 / 795    only the agent new 644 / 2158    both, as built 1122 / 2877   every hole forgiven 5579 / 5262
  One stray instead of two: a alive only 1690. 3 s apart instead of 5: 4451 / 4583, 10 s: 4113 / 4570.
  Left as it is: packets queued over more than 0.1 s at the return still read as loss; holes a little over 5 s apart read 0 %
  (the message, the link test and the black box tell of them).
  THE WHOLE FLIGHTS DO NOT CHANGE BY IT (a: 97 % at the lowest before and after, b: 73 → 72 %): there the ordinary loss holds
  «Авто» down, which is points (2)–(4).
  Guard: `test_agent_auto_replay.py` holds the outages alone, with a new and with an older station; the whole flights are what
  «Авто» does today and are not held.
  (2)–(4) ARE BUILT ON THE BENCH ONLY (2026-12-31, fourth round; no drone, no camera, wired nowhere, off by default): the new
  controller `src/agent/auto_core.c` on `tools/auto_bench`, with both flights as links (losses and delays only). The table, the
  limits and what wiring it needs: `tools/auto_bench/REPORT_UA.md`. In short, medians on seeds not used for tuning, today → new:
      whole flight a, losses the sky's      lowest bitrate 93 → 12 % of the time   68 → 3397 kbit/s   8 → 40 fps
      whole flight b, the same              87 → 15 %                               396 → 2870         9 → 33
      half of the losses made by our own bitrate (the bad case for it)   frozen 13.7 → 14.4 s/min (a), 20.1 → 21.7 (b): STILL WORSE
      (19.2 and 24.9 before the learned ceiling); with other shares and speeds than it was made on: 4–19 % more frozen
      LTE, commands and video on one medium   age of a command p95 1089 → 69 ms, 1144 → 1434 kbit/s, 29 → 28 fps
  THE SMALLER ALTERNATIVE (today's + (1) + lost packets repeated) does not save the whole flights: 58–99 % at the lowest there.
  The bench follows the station's stricter rule of (1) (`outage_back` in sim.c, a test holds it to `rtp_relay.Outages`).
  COMMANDS OLDER ANYWHERE? 33 links, 24 runs each: on 32 never by more than 20 ms (one step of the measure). One is left: a link that
  breaks every second with the commands in the video's own queue, 2 runs of 24 older by 60 ms, 20 fresher by hundreds.
  A LINK THAT KEEPS BREAKING: leaving out the losses of every report with a silence does no measurable harm; the look at the losses now waits
  over a break instead of starting anew, which gained 2–3 % on the working seeds and nothing on the held-out ones.
  So it is NOT to be switched on by the bench alone: first let it reckon in the shadow of today's on the ground through Starlink.
  THE GROUND TEST MUST SAY: do the losses depend on our bitrate (500 against 4000 kbit/s at one place); is the speed read from the
  spread of a frame true with the dish's bursts (without it flight b falls 2870 → 802); is the way up alive in an outage.
