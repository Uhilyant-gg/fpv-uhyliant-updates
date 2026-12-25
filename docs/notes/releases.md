# Releases (newest first) and per-release state

The last six. Older: `docs/archive/RELEASE_HISTORY_2.0.48-2.1.47.md`, before them `docs/archive/RELEASE_HISTORY.md`. When a release is
added, the oldest here moves to the top of that archive.

- 2.1.53 (2026-12-25): RELEASED 2.1.53 (run 51695691770, channel test; station commit dea56106, release PR #955; published test/release.json =
  2.1.53, package sha256 a9dcf985…, 161735572 bytes, downloaded and compared; uh-meet deployed version
  d8946bc4-25c4-479e-81cb-2cc60f41f684; full verify of `main` green at 6aaf2cfd). Owner's word: «так, випускай 2.1.53
  без двох копій» (test channel, without the owner present, once every check is green). Content: #942 (the drone is steered only from the flight
  screen; «Вийти» stops the commands at once), #944 (NEW AGENT: «Тримати» up to 600 s, default 3 s; an older agent holds 10 s at most and the
  station says so), #946 («Без сигналу» says what this controller does, read only while disarmed), #951 (busy PC: the station goes before other
  programs in flight; the control thread's own priority had been refused by Windows from 2.1.32 to 2.1.52), #945 (record and broadcast with
  the window minimised, black bars of the small video, a wrong advice), #949 and #952 (flight bar and small looks by the owner's approved
  mockups, F2 gone), #950 (the camera's pass to the cloud is asked again), #948, #953 (tests never touch the pilot's own folders), #939, #941, #943.
  Uhiles v2.1.53 = a new build, fw 7b085afe (fw#94), only the agent changed (md5 6bc55d33, station 45a94c4a; package 7138707 bytes,
  sha256 a7de1834…).
  BENCH of 2.1.52 on E3822A (2026-12-24/25, no propellers): five ARM steps PASSED: plain ARM; video gone 21 s while armed, controls went on; the
  ARM switch up during the camera's restart, motors stood; the restart with motors on, controls back by themselves, picture after 28 s; the
  camera's network cable out with motors on: after 3 s the controller's own failsafe (set throttle and Horizon, the owner's setting), controls back
  by themselves, the switch stopped the motors at once. Worse than 2.1.51: the video program back in 21 s (was 15–16), a cut of only the
  local network 12 s (was 5). On a PC loaded by other programs the controls were gone 1–3 s, four times.
  #951 MEASURED without a drone (60 s, processor 100 %): longest gap of the control frames 139 -> 30 ms, of the video 958 -> 68 ms; the stalls of
  1–8 s of the bench were NOT reproduced, so whether they are gone is unknown.
  LIMITS / NOT verified on the drone: everything of this release, the new agent too. NOT fixed: camera 2 slow for long after power-on.
  OPEN before the first flight: the fallback recorder of Qt runs inside the station; it crashed once in CI on Linux (exit -11, cause not
  found, `docs/notes/video.md`), and such a crash would take the controls away.
  NOT IN 2.1.53: the camera's two copies (#894, fw#85) -> 2.1.54; the direct tunnels (#904–#912, fw#87) -> 2.1.55; other boards (#933, #936, fw#92).
- 2.1.52 (2026-12-24): RELEASED 2.1.52 (run 51663174523, channel test; station commit c058d0fe, release PR #937; published test/release.json =
  2.1.52, package sha256 ff6796cb…, 161678474 bytes, downloaded and compared; uh-meet deployed version 85d6f84b-bbf8-471c-b990-389f407c442d; verify of `main` green).
  Owner's word: «так, випускай 2.1.52 разом із
  прошивкою камери». Content: station #927 (the crash of 2.1.51: faulthandler no longer reads the other threads' stacks), #928
  (no advice to cut the power unless the drone is surely disarmed), #929 (the record and the broadcast show what the operator
  sees; the map visible to viewers by default), #930 + fw#91 (two cameras in one channel: the one on the full screen first; preset
  faults of the 2.1.51 bench), #931 (all alarms, the most important first), #935 (narrow window: the message in its own row),
  #934 (WARNING ONLY before ARM when the controller would not notice a lost link; the owner refused a block), #913 (programmer:
  driver, the whole chip compared, the saved copy written back), #932 (document). Uhiles v2.1.52 = a new build, fw 221aa097,
  agent md5 466e41cb (package 7137822 bytes, sha256 9dbf7dd4…).
  BENCH before it on E3822A: only the programmer (a test build: Uhiles 2.1.51 written and compared, the day's copy written back).
  LIMITS / NOT verified on the drone: everything else, the new firmware and agent too; the lost link itself was not reproduced in
  SITL or on a drone. NOT fixed: camera 2 at 5–17 fps for long after power-on at the limit of 12 Mbit/s.
  CI: the first full verify of 0a4ecea1 had two failures, green on the re-run of the same commit: `test_rtp_relay.py` (30 ms measured
  as 15 on Windows, the clock's step) and the e2e `10г-WG` (0 packets even by the cable; cause NOT found).
  NOT IN 2.1.52: two copies (#894, fw#85), the direct tunnels (#904–#912, fw#87), other boards (#933, #936, fw#92).
- 2.1.51 (2026-12-24): RELEASED 2.1.51 (run 51568124346, channel test; station commit 0964b81c, release PR #925; published test/release.json = 2.1.51,
  package sha256 95651ea1…, 161644839 bytes; uh-meet deployed version 29f458eb-bf30-45d6-84c5-9f0c32299e9c; verify of `main` green).
  Owner's word for this release:
  «давай випуск версії, нова сесія і далі по плану», and on the untried firmware «Випустити разом» (2026-12-24); the rule
  «release only on his word» stands for every next one. Content: station #922 (map without the blinking strip, a standing
  picture red on «Зв’язок» and «Обладнання» at once, wider state bars, the video delay = the network's part only), #921 (the
  station's own flight recorder: ONE file that opens after a crash; the record in parts is the fallback;
  `dvr_runtime.OWN_RECORDER`), #923 (camera 2 slowed, never paused; the agent brings it back faster after an outage), #924
  (tests only). Uhiles v2.1.51 = a NEW build, fw 23fde7fe (fw#90 and the agent of #923, md5 85c610d2;
  package 7134747 bytes, sha256 791667b1…).
  BENCH of 2.1.50 on E3822A before it (2026-12-24, `bench-2150-auto.md` in the coordinator's notes): the update, 5 of 5 power-ons,
  3 of 3 restarts and 2 of 2 restarts of the video program with the thermal camera alive, 37 min of main video without a collapse,
  cuts of 2/5/15 s; the fault: camera 2 paused 31–63 s after most starts (fixed by fw#90). ARM step 1 (arm, motors, disarm) passed.
  LIMITS / NOT verified on the drone: ALL of fw#90 and the new agent (built and tested offline only; the numbers to beat:
  `testing.md`, «Camera 2 slowed, never paused»), the stop at 100 °C (tests only), the own recorder on a real flight and on a PC
  whose graphics card encodes otherwise than the owner's, #922 by the owner's eye in flight, ARM during an outage of the video,
  during a camera restart and a restart with motors on, two PCs.
  NOT IN 2.1.51: #913 (one real chip write first), the direct tunnels (#904–#912, fw#87: review 4: not ready, being
  fixed in the drafts), two copies (#894, fw#85), the small texts of the bench (camera 2 «не шле відео» in a pause, a sentence twice, `qpDelta`).
- 2.1.50 (2026-12-24): RELEASED 2.1.50 (run 51493324637, channel test; station commit 88f92867, release PR #918; published
  test/release.json = 2.1.50, package sha256 1ebbe2ca…, 161602443 bytes; stable still has no release; uh-meet deployed version
  ac93d133-899b-41ad-9ef5-69797c985a74; firmware run of the tag v2.1.50 green). Owner page «Тести 2.1.50»:
  https://claude.ai/artifact/JiWWmTpadtwnnDqwhPPGha (69 items: new ones + the unchecked of 2.1.49). BEFORE the release the
  Windows full suite on main was red since #915 (not seen then: it runs on pushes to main only): `test_flight_log.py`
  «leaving the flight screen…» — the event-loop tail left by earlier test files took over 3 s in one processEvents() call on the
  runner; the test now drains it first (#919; proven by a diagnostic run on Windows). The real-encoder seam test of #916 failed
  ONCE on main («frames 189 taken 190»), passed on the re-run and in ~70 loaded local runs: cause NOT found (in the tests page).
  RULE from this: after every merge look at the main verify run, not only the PR's checks. Owner's one-time word for
  this release (2026-12-23, late): «давай після всіх зливів автоматично випускай версію. працюй автономно, тести завтра»; the
  rule «release only on his word» stands for every next one. Content: station #909 (flight top bar by the owner's mock-up: one
  cause = one red place, thresholds as he approved), #914 (Starlink icon always in its place, home screen: amber gear instead
  of the «Камеру 2 не видно» line), #907 (summary: camera 2 stopped after working = a calm line), #915 (fixes of the bench of
  the test build 7378eac: camera 2 never vanishes silently, 404 of a restarted video program asked again in 3…96 s, the cause
  decides the red place: radio/FC/camera = «Обладнання», the path = «Зв’язок», one count of breaks in the summary), #916 (the
  record in parts joined into ONE file after the flight, owner's decision «1»; `PART_S` = 60, ON; a crash-safe single file is
  NOT possible with Qt's recorder, it needs the station's own recorder: a separate owner decision), #917 (the text of
  `usb-stream`). Uhiles v2.1.50 = a NEW build, fw 62532b37 (fw#88, fw#89; package 7133214 bytes, sha256 f3db25cc…; the same
  agent md5 72f66105).
  BENCH before it (test build 0.0.0-dev-7378eac = fw#88 only, 2026-12-23, never armed; `bench-2150.md` in the bench session's
  notes): forks 56–72 → 12–16 a second, CPU idle in flight 35 → 60 %, camera 2 median 25 fps, no bitrate collapse in 20 calm
  minutes; faults A (the 5 s silence rule killed the thermal camera 2 of 3 starts), B, C, D, E and the owner's remark on the
  radio: fixed in fw#89 and #915 and NOT run on the drone after that.
  LIMITS / NOT verified: everything of fw#89 on the real camera (the USB status question during a stream, usbfs from Waybeam,
  whether fewer control requests keep the thermal camera alive; why it went silent at power-on with the flight screen open is
  NOT proven); a camera restart and a camera update with a live thermal camera; a device off the bus for 15 min; port reset
  armed; the tones of the top bar; the record in parts on a real flight, a real power cut, a PC with a GPU encoder (measured
  only with the software encoder: seam stall ≤ 12 ms, no late frame), the joined file by eye and ear; a PC whose encoder always
  needs > 0.5 s to start keeps one growing part and is not told. A webcam or capture card that answers on USB and whose stream
  hangs is restarted by the camera only on the ground, 3 times.
  NOT IN 2.1.50: #913 (programmer method: needs one real chip write with the clip first), the direct tunnels (#904–#912, fw#87:
  review 2 fixed in the drafts, 48 ground checks, its own day with two PCs), two copies (#894, fw#85: its own drone day).
- 2.1.49 (2026-12-23): RELEASED 2.1.49 (run 51235704723, channel test; station commit d883c42a, release PR #902; published
  test/release.json = 2.1.49, package sha256 18db3526…, 161553586 bytes; stable still has no release; uh-meet deployed version
  6083dfa7-6d37-4582-982e-dc6be122c425; firmware run of the tag v2.1.49 green). The first run of the new pipeline (#895): the
  release stopped BEFORE publishing on a speed assertion of `test_archive_dialog_qml.py` (search under 1 s) on a slow Windows
  runner; «Re-run failed jobs» of the same run passed and published. Content: the fixes of the full audit of 2.1.48 and of its bench check (owner's answers «yes» to
  59 of 61 items of the page «Аудит 2.1.48»; his one-time word for this release: «після закінчень всіх сесій і злиттів, випускай
  версію сам»). Station PRs: #898 (flight safety: a second station never stops a flown agent, handover compares throttle with
  throttle, «Заборона арму» never starts after ARM went out, one «may this camera be touched» check, per-station armed notes),
  #897 (video: collapse of the bitrate told to the pilot, picture back faster after an outage, camera 2 never frozen as live),
  #893 (security: names as plain text, a station's place bound to its key, «Вийти на всіх інших ПК» to the end, password change
  with the current password or a mail code; the private report stays in the notes folder), #900 (universality: alerts that cannot
  fire are marked, big networks, Windows accounts and scale, plain FC hints), #901 (reliability: rollback of a hung update,
  damaged local database, background jobs restart, record fallback folder; record in parts is BUILT BUT OFF, `dvr_runtime.PART_S`
  = 0, owner's decision in `video.md`), #899 (interface errors E1–E17, superfluous S1–S14 removed), #895 (release pipeline: the
  withdrawn list survives a release, a failed release can be re-run, the pin is compared with the published image), #896 (flash by
  UART/programmer refuses another chip or sensor), #892 (daily encrypted copy of the cloud, OFF until the owner's steps), #891 (the
  plan of the direct tunnels, no roles). Uhiles v2.1.49 = a NEW build, fw 11144071 (fw#84, fw#83, fw#86; package 7122159 bytes,
  sha256 bab2caa0…; agent md5 72f66105, station commit f953ca0c).
  LIMITS: the cause of the bitrate collapse is NOT proven (best-supported: the encoder's rate window as long as the 30 s GOP; the
  vendor driver `mhal.ko` is patched in two instructions to 1 s, proven by disassembly to be the right places, NOT proven to cure
  it); an OLD station (≤ 2.1.48) beside a new one can still stop its agent: every PC of a group must be updated; a 2.1.48 station
  may change the password without the current one for one more release (a letter and a 24 h block of deletion instead); after the
  update every PC asks once for the administrator's permission for the tunnel script; parts of the record are off, so a power cut
  or a crash still loses the whole record; `drone_e2e.run_control` (control/ARM on the other-drone profiles) is an empty hook;
  ArduPilot telemetry streams are still not requested.
  NOT verified: anything on the drone, the real camera (the new image's boot, the patched encoder driver, the USB controller
  restart: FIRST ON THE GROUND), two PCs, Windows by hand, real Cloudflare/Brevo. Bench steps: the reports `fix-*-2149.md` in the
  coordinator's notes folder and each PR's text. First check: ground, no propellers, ARM and motors.
- 2.1.48 (2026-12-22): RELEASED 2.1.48 (run 51182996311, channel test, about 9 min; station commit 989f7c40, PRs #884, #885, #886,
  #887 and the release PR #888; published test/release.json = 2.1.48, package sha256 3b85d48e…, 161367567 bytes; stable still has
  no release). Cloud: the release deployed uh-meet version b705ee73-1b17-4253-99dc-f541011d3fab. Uhiles v2.1.48 = a NEW build, fw
  074af3e2 (fw#82, fw#81; firmware run 51174195052), package 7116088 bytes, sha256 db1b7c81…; the agent is the same as in v2.1.47
  (md5 e7278add, station commit f421e17b). Both images unpacked and compared: of 221 files only /usr/bin/waybeam and os-release
  differ from v2.1.47, the kernel only by its build date.
  Content: #885 (ARM raised while the camera restarts never reaches a drone known disarmed, one known armed or not known gets
  its controls at once; the controls no longer wait for the station's own SSH repair, 43 s on the bench, about 25 s expected);
  #887 (the controls always come back: a lost answer, an agent without the controller's port, «Вийти» → «▶» in the restart, a
  second restart right after the first); #886 (height on the ground, «Очікувано» over a real hang, yellow summary, the
  «Польотник» dot, age of the commands, the error at closing): `control-fc.md`, `osd-ui.md`.
  fw#82 (the camera's hang in flight: a kernel BUG in `mi_sys` when the zone window's port was closed; the count of buffers is
  never 0 now): `camera-firmware.md`. #884 + fw#81 (USB cameras with MJPG only as camera 2; the capture card and the USB camera
  replace each other without a camera restart; «Обладнання» names camera 2's real reason): `video.md`.
  LIMITS, controls: ARM raised in the first second of the camera's silence goes through (it cannot be told from a flying drone's);
  arm state not known before the restart = ARM goes at once (it may be flying); a controller that does not name its ARM switch
  (PX4, CRSF telemetry only) cannot be held; an agent without the port whose speed was already changed in this boot («once»)
  waits for the next camera start. Seen, not fixed: «Заборона арму» may hold ARM on after the picture is back without a word.
  LIMITS, camera: the hang's cause is proven from the driver's code and the crash registers, NOT repeated on the camera; MJPG is
  decoded by the camera's CPU: 10-25 fps expected, fewer or a pause when it is busy or hot, over 720x576 half size; H.264-only USB
  devices are still not supported; what is behind a capture card (thermal or day camera) the pilot names once; a recording running
  through a swap keeps its first name; a raw NV12 device on a halved preset gets its top left quarter.
  NOT verified: a real drone and camera (the new image's boot and update too), a USB plug swapped under power, two PCs, Windows by
  hand. Drone checks: `testing.md` («CAMERA HANG», «CAMERA 2 SWAPPED», «MJPG CAMERA 2»).
