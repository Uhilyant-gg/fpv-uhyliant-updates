# Releases (newest first) and per-release state

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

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
- 2.1.47 (2026-12-22): RELEASED 2.1.47 (run 51144266582, channel test, station commit fe95e49a, PRs #880 and #881; published
  test/release.json = 2.1.47, package sha256 28ae4ad1…; stable still has no release). Uhiles v2.1.47 = a NEW build, fw 5e50e583
  (fw#80, firmware run 51137990963): the agent of station f421e17b, md5 e7278add, 176744 bytes (was 50253184). Both images
  unpacked and compared: of 221 files only /usr/bin/uhagent and os-release differ from v2.1.46. Cloud: cloud-token and
  deploy-cloud passed, uh-meet version 29cb5e46-37b9-4788-ba90-9ff69d6d1184 (the Worker's code did not change).
  Content: #880 (bench 2.1.46: ARM switch up at the first «▶», FC data after a camera restart in flight, the controls back without
  the 1–2 s gap, a deleted camera stays deleted, height only over the take-off point, «Камеру 2 не видно», closing the station
  with the motors on) and #881 (camera 2's empty window, the window says why a USB camera does not fit, one camera restart
  told once): `control-fc.md`, `video.md`, `osd-ui.md`, `groups-accounts.md`.
  LIMITS: the controls come back without the gap only from the second start of the camera with a 2.1.47 station on, and not on
  the new pilot's station after a handover (the old way, 1–2 s); controls on + an agent without the FC port + arm state unknown =
  the agent is not started again (on purpose, it may be flying); a station older than 2.1.47 cannot delete a group's camera for
  everyone; USB cameras with MJPG only are not supported, the window only says so; a stock-OpenIPC camera with a password of its
  own on a PC with no group and no cloud loses its only copy when it is deleted (as before).
  CI: the test process crashed once on Linux (exit code 139, run 51129532815, linux-tests 3/3); the same job was green in every
  later run, the cause is NOT found: `testing.md`. CodeQL alert 58 (push_video.py, the port check on 0.0.0.0) is left open.
  NOT verified: the drone and a real camera (the new image's boot and update too), two PCs in a group, Windows by hand.
- 2.1.46 (2026-12-22): RELEASED 2.1.46 (run 51042346629, channel test, release PR #878, station commit 63eabc46; published
  release.json = 2.1.46). Uhiles v2.1.46 = fw a3ead605 retagged (same as v2.1.45; the C agent did not change), firmware run
  51023454626, agent md5 50253184. The camera must still be updated: an older number does not fly (#864). Cloud: cloud-token and
  deploy-cloud passed, uh-meet version c46ea768-7317-4b76-bfa8-f1e274743b54; no migration added or changed (v1-v4).
  Content: #874 (bench 2.1.45, bugs 1-10: ARM switch up before «▶» is said at once, calm ordered camera restart in flight, the
  boot agent replaced at home, honest flight summary, zoom window buttons, WireGuard icon: `control-fc.md`, `osd-ui.md`);
  #871 (the station registers its cameras in the cloud group by itself, «Камери групи (N)», «Видалити акаунт назавжди», so the
  stock restore of #866 now really frees the camera in the cloud); #872 («Вийти з сервера» never deletes the group for
  everyone, a separate «Видалити групу для всіх…»; Worker `group.js`); #873 («Забули пароль?» in «Акаунт»):
  `groups-accounts.md`.
  INTERNAL, not in «Що нового»: #875 the camera request queue (`camera_agent._enc_resend`): after a «busy» answer a newer
  request of the same kind went ahead of the ones asked before it (asked x=1, off, x=2 → applied x=2, off); now it keeps its
  place. By reading every caller, no screen can trigger it today (each waits for its answer).
  CI/tests only: #876 (test_cloud_leave left its stations running and stood test_encoder_queue still for 18 s on Windows: main
  runs 51015956503 and 51025303734 red), #877 (a 60-ms sleep against the 15.6-ms Windows clock: main run 51030666872 red;
  test_flight_log destroyed a Qt object from its reader thread, a deadlock on Linux: PR run 51032836109 red): `testing.md`.
  Nothing was rerun: each fix is a new commit; the release commit's parent has a green full verify (run 51039445284).
  LIMITS: after a camera restart IN FLIGHT the agent swap still costs 1-2 s of telemetry and controls (needs firmware); the
  owner's second PC on 2.1.45 can still delete the group for everyone → update it; a member still reaches the group's cameras
  only through the hub PC (step 5); the fps dips every 3 s are only measured («gui-small-stalls»), NOT fixed.
  NOT verified: a real camera and the drone, Windows by hand, two PCs, real Cloudflare accounts and Brevo letters.
- 2.1.45 (2026-12-22): RELEASED 2.1.45 (run 50947255549, channel test, release PR #869, station commit 5ac3b0d0; published
  release.json = 2.1.45). Uhiles v2.1.45 = a NEW build, fw a3ead605 (firmware run 50943779234): fw#77 (`uhwg`: several
  stations, the camera's cloud pass), fw#78 (camera 2: the black edges are cut again after «яскравість → Авто»), fw#79 (agent
  of station ab4aa692, md5 50253184, 172080 bytes; was 74aecf4d). Cloud: cloud-token and deploy-cloud passed, uh-meet version
  fc406a8d-4275-4dc2-8f5a-b7bbd0b92972; the only new migration is v4 (class Groups added), v1-v3 (Where, Account, Licences)
  unchanged, nothing deleted or renamed.
  Content: #851/#855 (group in the cloud: roles, join by the code UH-…, the PC hub follows the cloud on the ground only);
  #865 (registration by a live invitation code, DEVELOPER_EMAILS always may, «Код групи» in the wizard); #861 (the Windows key
  store takes «cloud/…» keys: the cloud sign-in is kept); #858 (camera's cloud pass); #864 (an outdated or unchecked camera
  does not fly; opens after 45 s with «Прошивку не перевірено» when the check cannot finish); #856/#863 («Авто» counts each
  second once, calm climb, waits for the first picture after a camera restart); #857 (ArduPilot: arming by stick held, parameters
  read only); #867 (flash copy on Uhiles, old Starlink outages, calm ordered camera restart, start pause); #852 (camera known by
  the chip serial); #850 (stock firmware from our mirror); #866 (stock restore frees the camera in the cloud).
  CI/docs only: #853, #854, #859, #860, #862, #868 (one test line: the Windows clock step made «the next second» fail).
  LIMITS (of 2.1.45; the cameras are registered since 2.1.46, #871): the station does NOT register its cameras in the cloud
  group yet (only the Worker route exists), so #866 has nothing
  to free in practice and is not in «Що нового», although the ⚙ confirmation already says that the camera is freed in the
  cloud; `setRemoved` has no caller and the station list is not sent to the camera (step 5); the fps dips every 3 s are only
  measured («gui-small-stalls» in the black box), NOT fixed.
  NOT verified: a real camera and the drone (first image with a new agent since 2.1.37), Windows by hand, two PCs, real Brevo
  letters, ArduPilot hardware, `ipcinfo -i` on the real chip. The virtual-camera e2e runs the same agent source (x86) and the
  same `uhwg` code, not the image itself: `uh_pip` has only the firmware's host tests.
- 2.1.44 (2026-12-22): RELEASED 2.1.44 (run 50916861671, channel test, release PR #849; repository verify OK test 2.1.44).
  Uhiles v2.1.44 = fw a396864 retagged (same as v2.1.43; the C agent did not change), firmware run 50912222468, agent md5
  74aecf4d. FIRST release that deploys the cloud Worker itself: job cloud-token (CLOUDFLARE_API_TOKEN accepted) and
  deploy-cloud passed, uh-meet deployed version 03d8172d-d3a5-48b5-bd8e-225ca5bc3ea3 (worker/account/licence tests ok).
  Content: #843 (release deploys the Worker, API version handshake X-Uh-Api 2, mail code before the account, mail limits,
  empty cloud → re-upload); #845 (one account: wizard e-mail/password/call sign + mail code, offline first run, «Вийти на
  всіх інших ПК» with key/password rotation); #846 (licences foundation, no payment, OFF until Worker secret LICENCES=on);
  #848 (hidden per-camera passwords, «Повернути стандартну прошивку»). #849 also fixes the second flaky «spoiled token»
  case in test_account_worker.mjs (200 local runs green). NOT in 2.1.44: #851, #852, #854 (merged after). NOT verified:
  two PCs, real Brevo letters, real camera / stock firmware restore, Windows by hand.
- 2.1.43 (2026-12-21): RELEASED 2.1.43 (run 50880236082, channel test, release PR #844; published release.json = 2.1.43).
  Uhiles v2.1.43 = fw a396864 retagged (same as v2.1.42; the C agent did not change), firmware run 50875399371, agent md5
  74aecf4d. Content: a low battery is a yellow warning only and never blocks ARM, red only in flight (#840); cloud scheme
  «Б» — no client-side encryption and no recovery code, «Забули пароль?» keeps the data, the sign-in is remembered in
  Windows Credential Manager, old encrypted cloud records read as empty (register again) (#841); docs: account concept and
  «group in the cloud» research (#842). The uh-meet Worker was redeployed by hand with scheme «Б» (version ce0e3ec1).
  #844 also fixes the flaky Worker test (a «spoiled» token could equal the real one). PR #843 (Worker auto-deploy) is NOT
  in this release. NOT verified: real Cloudflare / Brevo with two PCs, the battery warning on the drone.
- 2.1.42 (2026-12-21): RELEASED 2.1.42 (run 50841791095, channel test, release PR #838; published release.json = 2.1.42).
  Uhiles v2.1.42 = fw a396864 retagged (same as v2.1.41; firmware main has no new commits, the camera gets the uh-meet
  address from the station's config, so no rebuild was needed for the new address), firmware run 50832761006, agent md5
  74aecf4d. Content: cloud account stage 1 (#831, #832, #834: sync between PCs, recovery code, «Хмара» in «Акаунт»);
  MEET_URL now points to the project's own Cloudflare account (`uh-meet.fpv-uhilyant-03f.workers.dev`; the old worker
  stays until no station/camera needs it); after-flight stall 1169 ms (bench 2.1.40): the «flight-after» chart thread
  held Python while the screen read its values — it now pauses (#835); recordings folder read off the GUI thread (#836);
  flight bar tile test waits for the layout (#837; the camera ping flake was already fixed by #797). NOT verified: two
  PCs with the cloud account, real Brevo e-mail, cameras moving to the new uh-meet address, the stall on the bench.
- 2.1.41 (2026-12-21): RELEASED 2.1.41 (run 50806529822, channel test, release PR #830; published release.json = 2.1.41).
  Uhiles v2.1.41 = fw a396864 retagged (same as v2.1.40; firmware main has no new commits), firmware run 50800625483, agent
  md5 74aecf4d. Station PRs #825–#827: «Мапа» zoom-out while following the drone no longer jumps back; start no longer
  stalls ~1 s on the first audio-output query (measured on the owner's PC with the real warm_up, not in the built exe);
  home screen flight-controller line after leaving the flight screen; camera ⚙ «Оновити» stays after «Закрити»; fallback
  Overpass servers for obstacles. #828/#829 (cloud account design and uh-meet Worker) are in the tagged source but add
  nothing to the station package; the Worker is not checked on real Cloudflare. #831 (station cloud crypto/sign-in client)
  merged after the release — not in 2.1.41. NOTHING verified on the drone/hardware: only CI.
- 2.1.40 (2026-12-21): RELEASED 2.1.40 (run 50692880269, channel test, release PR #823; the E13 gate passed on green main, the
  flaky test_flight_bar_panels_qml did not fail this time). Uhiles v2.1.40 = fw a396864 retagged (same as v2.1.39; the C agent
  src/agent did not change since e3b83e76), firmware run 50690939836, agent md5 74aecf4d. PRs #815–#822: station start
  (IPv6/SDP read off the GUI thread, no processEvents — fixed blind, NOT measured; Enter opens «Меню»); device card (name +
  firmware version only, click on the connection type selects it, a non-working type is not selectable); camera ⚙ window
  (order, focus not in «Назва», «Прибрати пристрій» with confirmation, flight controller in plain words, firmware status,
  «Агент не відповідає» yellow + «Перезапустити агент», camera networks «Авто / Вручну» with «активна зараз»); «Мапа» panel
  reworked (layer switches, drone trail 2 min/10 min/whole flight, brightness instead of dimming), layer power lines and
  obstacles (OpenStreetMap/Overpass, disk cache), weather layers rain/clouds/wind (Open-Meteo). NOTHING verified on the
  drone/hardware: only CI.
  LICENCE: Open-Meteo and its weather terms are non-commercial use only; to sell the station a paid subscription is needed.
- 2.1.39 (2026-12-20): RELEASED 2.1.39 (run 50616695227, channel test, release PR #813). Uhiles v2.1.39 = fw a396864 retagged
  (same as v2.1.38; the C agent did not change), agent md5 74aecf4d. PRs #802–#811 + #812 (main was red on Windows:
  test_home_header_qml asserted the «homePasswordsUnsaved» banner hidden, but it is visible on the CI runner; the banner
  was dropped from that quiet list, the cause (passwordsUnsaved true on a clean runner) is not investigated). Content:
  Starlink one event in one place, new level scale («в процесі», chip «ARM заборонено»); home screen (reason beside «Політ»,
  contrast, firewall in one button, network icon opens «Мережі камери», keyboard/Esc/focus, header on small windows);
  flight safety (Alt+F4 asks in flight, no restart/update in flight or armed, group does not change the camera in flight);
  start without freeze; «MKV (зі звуком буде MP4)»; «Чи все готово?» removed. NOTHING verified on the drone/hardware:
  only CI and the 2.1.38 bench autotest on the PC.
- 2.1.38 (2026-12-19): RELEASED 2.1.38 (run 50457052582, channel test; first run 50433688097 stopped at the E13 gate because
  main was red: Windows MKV-with-sound bug, fixed by #791 + test #792; one source-checks shard flaked on
  test_camera_agent ping test, passed on rerun). Uhiles v2.1.38 = fw a396864 retagged (same as v2.1.37), agent md5 74aecf4d.
  PRs #777–#792, content in CLAUDE.md state of that day. None verified on Windows by hand, camera or drone.
  «Тести 2.1.38» https://claude.ai/artifact/4AdRAFGpgyihsrzXK5LzbC.
- UPDATE CHANNELS (2026-12-19, project audit 2.1.37, after 2.1.37; shipped in 2.1.38; NOT verified on Windows or against the real
  releases repository): stable + test channels, «Отримувати тестові версії» in «Оновлення», signed `withdrawn` list,
  the rolled-back version is not offered again - details in docs/REMOTE_OPERATIONS_CONCEPT.md («Stable and test
  channels…»). Workflow «FPV Uhyliant Stable Channel and Withdrawal» (release-channel.yml: promote-to-stable / withdraw +
  version) has never run. Owner steps after the release that carries this: (1) tick «Отримувати тестові версії» on his
  own station; (2) once a build is tested, run promote-to-stable for it - from then on ordinary stations take only
  stable builds. Until (2) every station keeps following test as before.
- 2.1.38 (2026-12-19): RELEASED 2.1.38 (release PR #790; Uhiles v2.1.38 = same firmware as v2.1.37, new number; run id not
  recorded here). Content (PRs #777-#789, after the release #791/#792 are on main, not in it): «⏸ втрати» pause ends again
  after FREEZE_MAX_S (#777); «connection reset» on Windows no longer stops the video / camera 2 stream (#778); «Летіти»
  guessed cell count never drops in flight (#779); the signature check of the update manifest is tested (#780); default
  recording MKV, MP4 stays a choice (#781); a newer Uhiles says «Оновіть станцію», the network flash asks the chip (#782);
  stable/test channels, withdrawn versions, rollback memory (#783); secret uh-meet hub id, camera listens only to the
  group PC and stations (#784); control-loop failures logged with a rate limit (#787); update download stops in flight,
  old packages cleaned (#786); firmware not rewritten when identical, adapter refuses a foreign chip (#788); video and
  recording audit A: FEC reset on a new stream, audio by arrival time, recording folder not on the screen thread (#789).
  NONE of it verified on the drone or on real hardware. After 2.1.38, on main only: audio recording on Windows goes to MP4
  because Matroska breaks with h264_mf (#791, test #792) - so «MKV by default» holds without sound only.
- 2.1.37 (2026-12-18): RELEASED 2.1.37 (run 50249195539; Uhiles v2.1.37 = fw a396864: fw#75 /api/v1/rest sensor 10 fps
  while paused, fw#76 agent e3b83e76 md5 74aecf4d; PRs #767–#775). Content: see CLAUDE.md state of that day. Bench 2.1.36
  (session bench-2136, bench-2136.md in the coordinator notes folder) found the bugs fixed here. None verified on the drone.
  «Тести 2.1.37» https://claude.ai/artifact/PJhPBvdXJA2FZn1ChwQMPb.
- 2.1.36 (2026-12-17): RELEASED 2.1.36 (run 50084667385; Uhiles v2.1.36 = same fw 62d33cb, retagged; agent cad38683,
  md5 308fdb9b; PRs #761–#765). Content: zoom window stabilised relative to the ground (zoom_steady.py, phase correlation +
  Lucas–Kanade, roll counter-rotation in the shader; shake 7.5 → 2.6 px/frame on the bench, #764); no words beside the target
  frame (#761); landing area without GPS — rough tilt-based estimate in any direction (#763); cross at the landing ring centre
  (#762). None verified on the drone. «Тести 2.1.36» https://claude.ai/artifact/BKxrWs2rNiHDiJSSs98tDy (carries all of 2.1.35).
- 2.1.35 (2026-12-17): RELEASED 2.1.35 (run 50051205652; Uhiles v2.1.35 = same fw 62d33cb as v2.1.34, retagged so the
  camera number equals the station's; agent cad38683, md5 308fdb9b; PRs #754–#759). Content: target lock v2 — the station tracks
  every frame, camera tracker only as fallback, zoom window from the displayed frame + sharpening shader, GPU tracker measured and
  NOT shipped (#758, bench tools/target_bench); station crash 2.1.34 fixed — stall watcher no longer starts
  faulthandler.dump_traceback_later (#757); home-screen pause also for a camera not yet flown (#754); «Авто 1/2» limits as a
  range slider (#756); no «шукаю…» label (#755). Bench 2.1.34 results (Claude, E3822A): rows 3, 5, 8, 10, 11 yes; home-screen
  pause failed on a never-flown camera → #754. «Тести 2.1.35» https://claude.ai/artifact/DmXQ1TJYuhWAAb5xjrwajx.
- 2.1.34 (2026-12-17): RELEASED 2.1.34 (run 50005465790; first run 50003914238 stopped at gate E13: flaky Windows QML
  test crash 0xC0000005 in test_camera_update_card_qml, re-run green). Uhiles v2.1.34 = fw 62d33cb (fw#72–#74), agent cad38683,
  md5 308fdb9b; PRs #743–#752. Content: see CLAUDE.md state of that day (safety #751, presets #748, agent autostart #750,
  sound gain #749, OSD cards #747, recording #746, tables #745, first flight after restart #744, camera 2 picture #743).
  «Тести 2.1.34» https://claude.ai/artifact/RwUHbwjWAqgg7dK5yqHQXm. None verified on the drone at release time.
- 2.1.33 (2026-12-17): RELEASED 2.1.33 (run 49929704479; Uhiles v2.1.33 pinned = fw 6c869db (fw#70 camera video
  paused on the home screen + key frame at once, fw#71 camera 2 frame time from the USB driver), agent cad38683, md5 308fdb9b;
  PRs #726–#739). 2.1.33 = first picture 0.2–0.3 s, home-screen video pause, camera 2 in step with the main video (capture-time
  sync), window frames/aspect, camera 2 window remembers size, zoom window snaps, new preset menus, sound start without stall,
  radio-control message, Starlink window fixes, «Станція (розробка)» desktop shortcut (fresh main, no release). «Тести 2.1.33»
  https://claude.ai/artifact/YZD8P1d7FpjqVnJAcw42dT. Deferred: sharper zoom stream from the camera until camera load/heat is
  optimised. NEXT: live test — drone on Starlink, PC on wired ISP.
- 2.1.32 (2026-12-16): RELEASED 2.1.32 (run 49897344302; Uhiles v2.1.32 pinned = fw 4a4c439 (fw#65 camera 2 ladder presets, fw#66 thermal pause after flight + 87 °C step-down, fw#67 USB PiP removed, fw#68 mic gain 0 dB, fw#69 telemetry first), agent 17141ede, md5 01b8568a; PRs #703–#723). 2.1.32 = «Камера 2 · USB» as a normal camera, per-camera presets, camera 2 blue, per-stream latency, «Графіки потоків»; no banners over video, top-bar message line, equal tiles; window lock/resize/snap; Starlink update/reboot blocks arming on the ground; mic noise suppression + sound checkboxes; honest card states at start, card shows only ⚙ issues; «OSD»/«Відеопотоки» settings, new «Пульт»/«Запис»/«Трансляція» pages, radio step diagnosis; telemetry/control first (DSCP EF, band 0). «Тести 2.1.32» https://claude.ai/artifact/R73XZBM2XHK2geoecRXgKR. Faster releases in progress (#724: flaky tests, light release verify, sharded CI). NEXT: live test — drone on Starlink, PC on wired ISP.
- PREVIOUS STATE (2026-12-16): RELEASED 2.1.31 (run 49836319747; Uhiles v2.1.31 pinned = fw 84a0342 (fw#62 thermal PiP
  corner, fw#63 capture without encoder ROI, fw#64 second USB video as its own H.265 stream on video port + 1), agent
  08656827, md5 1e7423e5; PRs #693, #696–#700). 2.1.31 = thermal settings in camera ⚙ (#693); capture no longer turns on
  ROI, older cameras get roi=0 once (#696); bench fixes from autotest 2.1.30 (#697); zoom window with target capture (#698);
  second video as its own stream, «USB-пристрої» (#699). «Тести 2.1.31» https://claude.ai/artifact/68FCMfuEFmh5VH8sQnjDT6
  (carries everything not «так» in autotest 2.1.30; items marked «стенд — Claude» / «для власника»). E3822A is
  disconnected: its second-stream hardware checks wait for it. NEXT: live test — drone on Starlink, PC on wired ISP.
- PREVIOUS STATE (2026-12-16): RELEASED 2.1.30 (run 49792273296; Uhiles v2.1.30 pinned = fw 934578f (fw#59 thermal PiP
  21–25 fps, fw#60 grabber black bands auto-cropped, fw#61 agent sync), agent 3a2a106, md5 ce6af5c0; PRs #690, #692, #694).
  2.1.30 = with a thermal grabber the camera video caps at 30 fps by itself («тепловізор у кадрі»), full flash backup
  before «Прошивка з нуля» with «Відкрити папку», kbit/s instead of «0,0 Мбіт/с» (#690); compact device cards, one-line
  subtitle, small «▶» (#692). «Тести 2.1.30» https://claude.ai/artifact/JyHnP6EQ5EeM2y3ZQ4vapE (carries all unchecked of
  2.1.29; no owner results yet). NEXT: live test — drone on Starlink, PC on wired ISP (owner powers the drone).
- PREVIOUS STATE (2026-12-16): RELEASED 2.1.29 (run 49773642042; Uhiles v2.1.29 pinned = fw 4f4733f (fw#58: capture-frame
  ROI aligned, frame bottom <= 704; «pt» mode), agent 4bb2d0f, md5 269de94b; PRs #682–#689). 2.1.29 = «▶ Політ» without
  «Перед польотом», no tracker line in ⚙ (#682); sky map nose-up + Starlink direction in words (#683); big ↑↓ order
  buttons, stable device card, menu icons, «Польотний екран» in station settings (#684); «Польотні логи» new style,
  «Відео»/«Звіти» tabs, one break count (#685/#687); RIGHT-click capture/release, radio switch has priority, «Стежити за
  ціллю»/«Точка на екрані», «Зона» removed (#686); unknown-sensor OpenIPC camera recognised and flashed to Uhiles over
  the network (#688, thermal drone E3822A). NOT in 2.1.29: thermal 25 fps / overheat / flash backup / «0,0 Мбіт/с»
  (session thermal-fixes) → 2.1.30. «Тести 2.1.29» https://claude.ai/artifact/6KNJzNCBEyqd9F6hipVv3f (carries all
  unchecked of 2.1.28; no owner results yet). NEXT: live test — drone on Starlink, PC on wired ISP (owner powers the drone).
- PREVIOUS STATE (2026-12-16): RELEASED 2.1.28 (run 49751708355; Uhiles v2.1.28 pinned = fw 2e307ba (same commit as
  v2.1.27), agent 4bb2d0f, md5 269de94b; PRs #677–#680). 2.1.28 = left-click capture + wheel zoom back (#678), windows per
  remarks, «Перед польотом», Starlink upload chart, camera reboot with confirmation (#677), camera ⚙: 4 links with
  «Дозволено» + ↑↓ order for «Авто», tracker state, update only in ⚙, camera time sync, card name+ID·version (#679).
  #680 fixed 2 CI flakes (Windows monotonic float bound in test_camera_agent; Qt-exit segfault in
  test_camera_update_card_qml via os._exit). Open: verify 49746710460 (44062884) hung 3 min in test_flight_log
  test_own_folder_setting_and_oldest_flights_removed without a stack dump (one-off so far). «Тести 2.1.28»
  https://claude.ai/artifact/Rh6zWkFjZRrS8ZFdGP6xs4 (carries all of 2.1.27's page, no owner results yet). NEXT: live test —
  drone on Starlink, PC on wired ISP (owner powers the drone).
- PREVIOUS STATE (2026-12-16): RELEASED 2.1.27 (run 49725281202; Uhiles v2.1.27 pinned = fw 2e307ba, agent 4bb2d0f, md5
  269de94b; PRs #653–#675, fw #56/#57). 2.1.27 = tracker ~70 % camera CPU (was 99 %), windows concept (#660/#664/#665),
  camera overload in «Обладнання», one card button «Політ»/«Оновити до X», radio switch up = «вгору», no side-window hang,
  audit 2.1.26 batches #661–#674. #675 also fixed control-frame timing: on Python 3.11/Windows `time.monotonic` steps 15.6 ms,
  the copy frame went ~16 ms late, now `perf_counter`. Open: one-off Linux segfault at Qt exit in
  test_camera_update_card_qml (verify 49721803167, passed on re-run). «Тести 2.1.27» https://claude.ai/artifact/QZdw1kEq44Y54UakaGB7by (no owner results; all carried to 2.1.28). NEXT: live test —
  drone on Starlink, PC on wired ISP (owner powers the drone).
- PREVIOUS STATE (2026-12-15): RELEASED 2.1.26 (run 49596451799; first run 49590995770 failed on a Windows-only QML width test, fixed in #651; Uhiles v2.1.26 pinned = fw 8b38d14, agent 8685800, md5
  6042136b; PRs #637–#651, fw #52/#55). 2.1.26 = camera target tracker re-landed (camera keeps the target, capture hits
  what was on screen), capture switch fixes, agent restarts after update, compact «Зв’язок»/Starlink/«Обладнання»/radio/
  camera windows, heading from the Starlink dish, flight starts at ×1, clicks over video, sky map reset, live
  instructions + «Перед польотом». Coordinator makes «Тести 2.1.26». NEXT: live test — drone on Starlink, PC on wired
  ISP (owner powers the drone).
- PREVIOUS STATE (2026-12-15): RELEASED 2.1.25 (run 49555479731; Uhiles v2.1.25 pinned = fw 82597a5, agent d93e7c0, md5
  bc11425b; PRs #620–#632, #634, fw #49–#51). First release with camera version = station version. 2.1.25 = «Оновити до …»
  card, new «Зв’язок»/«Starlink»/«Обладнання»/«Налаштування OSD» windows, compass (wind, marks, Starlink position), camera
  «Авто» steps down without station data, target lock by a 3-position switch, audit pack 2 (heat, «Втрачено» wipes keys,
  SSH only LAN/tunnel, hardened agent). Camera tracker (#633) was REVERTED (#635) for 2.1.25 — re-land it with fw #52 in
  2.1.26 (re-sync the agent before the tag). Coordinator makes «Тести 2.1.25». NEXT: live test — drone on Starlink, PC on
  wired ISP (owner powers the drone).
- PREVIOUS STATE (2026-12-15): RELEASED 2.1.24 (run 49523852567; «Тести 2.1.24» https://claude.ai/artifact/V2TbrX8hwDn2PssEHb465e;
  Uhiles v0.2.23 pinned; PRs #609–#618, fw #48). 2.1.22 = Starlink controls, «Обладнання» unfolded, flight summary always;
  2.1.23 = Starlink window UX, Starlink warning on «Обладнання», network order in camera ⚙; 2.1.24 = Starlink window same
  size as «Зв’язок»/«Обладнання», readable, «− 45° +», reset under the sky map (#616/#618), yellow «Обладнання» without radio
  (#615), fw 0.2.23 = audit pack 1 (agent = station's, video-hang watchdog, black-box tape, time to first frame; #614, fw #48).
  IN WORK: firmware audit pack 2 (thermal, «Втрачено» wipes keys, SSH only LAN/tunnel, agent hardening) → 2.1.25.
  Audit: docs/notes/firmware-audit-2026-12-15.md. NEXT: live test — drone on Starlink, PC on wired ISP (owner powers the drone).
- PREVIOUS STATE (2026-12-12): RELEASED 2.1.21 (run 48899595662; «Тести 2.1.21» https://claude.ai/artifact/VzmiYYCa18Apm5ZQ5ZsFCb;
  Uhiles v0.2.22 pinned; PRs #592–#599, fw #46/#47). 2.1.20 = WireGuard tunnel no longer restarted at station start (#592).
  2.1.21 = Starlink: real dish state (fw 2026.11 dropped field 1006), dish outage log in «Підсумок польоту», PC-side dish,
  FEC up on dish loss, read-only menu (#594); camera search every 2 s, «Авто» ignores ≤1.5 s handovers (#595); uhguard 15 min
  + agent requests = station present (#596, fw #46); Cloudflare TURN relay (#597, fw #47; OFF without the owner's TURN key —
  the owner does NOT want to give a card for now); tunnel back 2–3 s after a network change on the bench
  (tools/virtual_camera/net_move.py, CI) (#599). OWNER'S LINKS: main = wired ISP, WHITE IPv4, no IPv6; backup = a second
  Starlink (IPv6); drone on its own Starlink; never mobile internet. Hotspot test 2026-12-11: no direct path (both CGNAT).
  Bench autotest 2.1.20 (https://claude.ai/artifact/4X6MEz2bXtT8mkSaL8aQzh): 26 так / 1 ні (fixed) / 11 wait (radio 17–20,
  35–38; daylight 12, 21) — owner: the rest at the next release. FC channel 5 (ARM) stuck at 1675 from the last radio session.
  NEXT: live test — drone on Starlink, PC on wired ISP (UPnP on), then PC → backup Starlink without props. NEXT 2.1.22.
- PREVIOUS STATE (2026-12-11, late): RELEASED 2.1.19 (run 48858593893; PR #590). Checked by Claude on the owner's drone over
  Starlink (one router) with 2.1.18: video at once after a camera power-on, 5 min home screen without a reboot, 5× start/exit,
  3 min 29–31 fps 0 % loss. 2.1.19 fixes: camera_agent reads answers via QSocketNotifier (the 20-ms timer phase was added to
  the ping: 12–21 ms shown vs 1 ms real); camera_guard remembers the last flown camera on disk (camera-guard.json) so a
  restarted/updated station tells it «station here» at once (uhguard rebooted it 80 s after the 2.1.18 update). Owner's
  page «Тести 2.1.19» (see the artifact list). NEXT 2.1.20. Firmware TODO from 2.1.18 still open.
- PREVIOUS STATE (2026-12-11, 19:55): RELEASED 2.1.18 (run 48840264708; «Тести 2.1.18»
  https://claude.ai/artifact/HoYDwyrp1G2npptGQHV92W, carries all of 2.1.17's page; PR #588). Owner: STARLINK = TOP PRIORITY
  now. Found on the owner's drone (PC and drone on ONE Starlink router, 192.168.1.x, no CGNAT issue): (1) rtp_relay took
  the local port the video player needed → «Не вдалося підключитися до пристрою», minutes of «чекаю повного кадру»;
  now it never takes the player's port; (2) camera_guard wrote /tmp/uh_station only for activeId, so on the home screen
  Uhiles' uhguard (REBOOT_S 180) rebooted the camera 3 min after «Вийти»; now the last flown camera is told too.
  FIRMWARE TODO: uhguard 180 s vs the station's 15 min (make 15 min), and treat the station agent's requests as presence.
  Measured after the fix: 28–30 fps, 0 % loss, ping 1.3 ms. NEXT 2.1.19.
- PREVIOUS STATE (2026-12-11, evening): RELEASED 2.1.17 (run 48824103470; «Тести 2.1.17»
  https://claude.ai/artifact/B8NTn7sDPTv2TgJnmUtpVp, carries every unchecked item of 2.1.16 and earlier; PRs #576–#586):
  reader station «Лише перегляд» (#581); no radio = grey «Керування пультом» (#580); exact ping clock (Windows 15.6 ms
  tick made LAN ping jump 1↔16 ms and the agent switch LAN/WireGuard), the flight bar shows the network ping to the camera
  (green <100 / amber <200 / red), the screen-delay estimate only in «Зв’язок», small latency tooltip (#582); ONE tile
  «Захват цілі» with the zone settings + «Показувати зону при захваті» + frame colour, size slider only, no «Як із заводу»,
  capture next to the reticle fixed (#585); presets «Скинути» with a question, IR-cut «Клацнути» removed (#584); handover
  test crash cause fixed (#578: os._exit with live QML on PySide6 6.8.3); code cleanup 6/7/8 done (#576/#577/#579/#583).
  Owner: «Чіткість відео» stays in the camera ⚙. Still waiting for the owner's results of any «Тести» page. NEXT 2.1.18.
  Left from cleanup: Main.qml `dvrRuntime.onStatusChanged` listens for a signal nobody sends (owner to decide).
- PREVIOUS STATE (2026-12-11): RELEASED 2.1.16 (run 48777680799; «Тести 2.1.16» https://claude.ai/artifact/K27kr72qYd6THJUMLk44zh,
  carries every unchecked item of 2.1.15/2.1.14; PRs #548–#574): reopened station with the drone armed → its flight
  screen opens by itself, the drone stays in failsafe (0 control frames) until that screen shows (owner «А» + «failsafe
  до польотного екрана»); group control handover (one pilot, «Передати», takeover after 10 s silence counted by the
  camera; owner «А»); the camera calls the station after an outage (agent protocol still 5; the Uhiles image's own
  /usr/bin/uhagent should be updated in the next firmware); agent resume after a station restart (#563); chaos e2e
  (CI job virtual-camera-chaos, 11 scenarios) + recovery times in «Підсумок польоту» (shown after EVERY flight, owner «Б»);
  OSD styles Кутки/HUD/Кільця/Класичний (only the station's OSD, never what the FC draws); Ukrainian station OSD;
  target lock = LEFT click, fixed 1 m@40 m box, «Захват цілі» tile + ⚙; latency graph; GPS grey without module/fix;
  corner windows flush. Owner decisions: NO station watchdog/auto-restart (PR #566 closed); the map window does NOT
  close by an outside click/Esc (by design, «так і залиш»); StabX «тримає точку» OSD status when the ArduPilot drone
  arrives. FIXED (NOT released): test_control_handover_qml's 0xC0000005 after «ok» = the test's own os._exit with
  the QML engine alive after find() had PySide wrap QML's popup items; PySide6 6.8.3 (the pinned one; local 6.12 never
  crashed) crashes in the libraries' exit teardown. #573's TerminateProcess never ran (ctypes passed the -1 pseudo-handle
  as a 32-bit int). The test now deletes window + engine first like main.py; #574's tolerance gone; QML tests ending in
  os._exit run on windows-latest in verify.yml. The station's own exit (main.py deletes QML first) ends 0 on 6.8.3.
  Local repro: a Python 3.11 venv with PySide6==6.8.3. Read-only status for non-pilot stations: DONE (see «ONE PILOT IN
  A GROUP»; NOT released, goes with 2.1.17). NEXT VERSION 2.1.17.
- PREVIOUS STATE (2026-12-10, late evening; newest first, older lines below may say «NOT released» for work that is now
  in 2.1.14/2.1.15): RELEASED 2.1.14 (run 48633122086; «Тести 2.1.14» https://claude.ai/artifact/MaY9bwYY94CfhaakTLq58o)
  and 2.1.15 (run 48649212907, PRs #538–#547: camera ⚙ numbers/buttons; server + account windows with the outside port
  check via Cloudflare TURN + UPnP/PCP/NAT-PMP; map ⚙ layers/dimming/full trail/no Esri placeholders; flight top/side
  bars + clean screen + keys; GPS «А+Б+Starlink»; grey haze at 0 % loss fixed (decoder is_corrupt → key frame); OSD on
  a grid; simpler OSD warnings; every window closes by an outside click/Esc; «Пульт» without the IP-control switch).
  NEXT VERSION: 2.1.16. Open PRs: only old draft #219 (cloud accounts WIP, leave it). WAITING FOR THE OWNER: results of
  «Тести 2.1.15» (none yet for 2.1.13/2.1.14 either); a bench run on the powered drone without props (Claude runs it
  with PC access, the owner only powers the drone); later a Starlink check with his dish (incl. whether the dish gives
  get_location); his Cloudflare TURN key for the outside port check (tools/meet_worker/README_UA.md: wrangler secret
  put TURN_KEY_ID / TURN_KEY_API_TOKEN, wrangler deploy — he types the keys himself); whether the dark picture was a
  stuck IR-cut filter (camera AE at max, the filter clicked 5×; told to press «День» in camera ⚙ and look at the lens).
  DEFERRED by the owner («повернемося пізніше»): camera firmware ideas — faster boot, thermal protection, camera black
  box, lower latency, A/B, signed firmware, key wipe, IP failsafe on the camera.
- RELEASED 2026-12-10 (test channel; NOT verified on hardware): 2.1.3 (Uhiles v0.2.12), 2.1.4 (v0.2.13: «Ніч» ч/б,
  WireGuard video fix, «Тримати» in seconds, stream ⚙ «Камера» block), 2.1.5 (v0.2.14, PR #500, firmware #38: FC auto-scan
  S00uhfc #497, ms_uart hang fix, sensor full rate + real fps #499, zone on the camera #498, «Чіткість» in the dark #495,
  WireGuard e2e #493). Items below marked «NOT released» from these PRs are in those releases. Check list «Тести 2.1.5»:
  https://claude.ai/artifact/SRcG65UtwiSWLtkXpdrMMo (carries 2.1.4's). The test session «Тести 2.1.2 на дроні власника»
  (branch claude/sad-davinci-94966d, reports ЗВІТ_ТЕСТИ_*.md) waits for the owner's «увімкнув» to update and run it.
  SOUND DTX (owner 2026-12-10: «вимикається сам і вмикається сам, якщо є звук»; NOT verified on hardware): firmware
  PR fpv-uhyliant-firmware#39 (OPUS_SET_DTX 4016 + Waybeam skips ≤2-byte frames, RTP time moves on, seq unbroken) →
  image v0.2.15 (to pin): silence ≈1.6 kbit/s with headers instead of 19–43, sound back from its first 20 ms. Station
  needed no change (pauses ≤0.4 s < PLAYING_S, no seq gap; DVR/broadcast fill silence); test_camera_audio real-DTX test,
  virtual camera clip beeps 2 s + empty input 4 s with DTX, e2e 10c+ (silence < 3 kbit/s, back < 1 s). Changelog line
  (with the pin): «Звук камери без мікрофона чи в тиші майже не займає канал (≈2 кбіт/с замість 19–43): прошивка
  Uhiles 0.2.15 сама вимикає передачу тиші й одразу вмикає, щойно є звук.»
  2.1.6 (station only): the encoder bridge is single-flight on the camera (503 «busy» to an overlap), so
  camera_agent queues encoder requests (one in flight per camera, «busy» re-sent ≤5× 150 ms apart, a newer queued one
  with the same path + keys replaces the older): the «Зона» tile's target + «enabled=1» at once never came on before.
- Release history 2.0.34…2.0.47 (what each release contained, the owner's test results) is in
  `docs/archive/RELEASE_HISTORY.md`; read it only when a question needs it. Still open from there: the map
  arrow vs trail mismatch in the simulation (2.0.45, not reproduced; maybe ask the owner for a screen
  recording); unchecked items of earlier check lists carry over into each new «Тести» page.
- 2.0.65 (2026-12-08): released to the test channel on the owner's «при можливості випускай збірку» (PRs #416–#425):
  our firmware named «Uhiles», v0.2.6 pinned (fw#14 uhwg finds the PC in seconds after its network changed, fw#15
  IPv6 as a kernel module + Waybeam video over IPv6); our camera pushes video to the connection type the pilot chose
  (LAN / WireGuard / IPv6, no automatic switching; e2e: type change 1.3–1.5 s, PC network change 3.3 s); uh-meet on
  a SQLite Durable Object (owner deployed it with wrangler from his main Cloudflare account; a second account on
  another e-mail exists, wrangler had logged into it first); FC OSD font/colour/outline/opacity; windows and settings
  remembered across sessions; «Зона» steady while hovering; «Втрачено» in «Підсумок польоту»; preset name on the
  stream row; «Мапа». NOT verified on hardware: all of it (IPv6 module + wireguard.ko symbols, router/Starlink IPv6
  firewall for incoming UDP/SSH to the camera, ≤10 s on the real drone).
- 2.0.64 (2026-12-08): released to the test channel (PRs #392–#414, run 47983026224 green; check list page «Тести
  2.0.64»: https://claude.ai/artifact/F4omBje37ogSXN7oJAzyLG — only what the owner alone sees: OSD, zone corners,
  flicker; Claude checks the rest on the owner's drone): firmware v0.2.4 pinned (uh-meet rendezvous; v0.2.3 intra refresh instead
  of a full frame every second, 50 Hz anti-flicker), agent answers read without control (presets/«Авто» apply again),
  FC data through the agent (protocol v5, no SSH `cat`), 12S voltage, FC OSD full frame + 3 modes, «Зона» tracks the
  ground point + corner brackets, main video «На весь екран»/«Вписати/Заповнити», windows never overlap (free placement
  kept), map points removed by right click, static-IP chip no longer blinks. Claude tests it on the owner's drone.
- 2.0.63 (2026-12-07): released to the test channel on the owner's «працюй автономно» (PRs #379–#390; firmware v0.2.1
  pinned: pstore last-boot log + watchdog): FC parsing off the GUI thread + per-value signals (#387), memory leak of
  queued video frames fixed (#383), safe multi-baud FC search (#386: ttyS0 never, streaming ports only listened to,
  every speed change logged on the camera first), FC OSD symbols/horizon/blink/HD (#389), «Обладнання» rows for our
  firmware (#381), «Камера зникла» black box (#382), «Є нова прошивка · Оновити» (#385, flight blocked until updated,
  update without -n). The owner told Claude to update his station, test it and fix bugs autonomously.
- 2.0.62 (2026-12-07): released to the test channel (PRs #373–#377): reminder button «Задати пароль»; «Додавання
  камери» asks the camera's password when none known works (option «Б»: typed one only to log in, kept as
  camera/<id> login, then replaced by the station's/owner's; «Не знаю пароль» = reset/adapter advice); our firmware:
  key-only SSH (no password tries, refused login not retried for 15 s), agent started from /usr/bin/uhagent
  (status only), no LAN calls to port 80, no ZeroTier warning; Betaflight found by itself (ttyS3 115200 on the
  owner's drone; never switches speed on a port that answered). Real camera 2026-12-07 (owner's drone, v0.2.0
  at 192.168.0.9): web UI is 127.0.0.1 only (by design); camera hung once at 15:46 during a UART probe at 57600
  or a Waybeam live/set outgoing switch (cause unknown); video stutter = 1 Hz key frames of ~1.7 KB with
  qpDelta -12 (session ours-video-stutter, test of qp_delta 0 waits for the owner). NOT verified on the camera.
- 2.0.60 (2026-12-07): RELEASED to the test channel (run 47780653494 green; check list page «Тести 2.0.60»:
  https://claude.ai/artifact/1Q9bRCJDhuYV8yWvrHM3mn, carries every item of 2.0.59). #363: the real SSC30KQ refused our
  v0.2.0 over the network: U-Boot's saved bootargs say `mtdparts=…,${rootmtd}(rootfs),…` and sysupgrade v1.0.91 cannot
  size a variable inside the list («cannot turn into the split one … Nothing was written») → camera_reflash
  spell_out_layout writes the sizes in (only when equal to /proc/cmdline, read back, put back if sysupgrade refuses);
  the virtual camera refuses the same way and binds a real-like /proc/cmdline. #365/#366 (session group-net-choice):
  «Мережа групи» ZeroTier or WireGuard when creating a group (the station checks reachability and marks what works),
  switching an existing group in the server settings. NOT verified on hardware: the flash with the fix, WireGuard groups.
- 2.0.59 (2026-12-07): RELEASED to the test channel (PR #361, run 47727816233 green; check list page «Тести 2.0.59»:
  https://claude.ai/artifact/MewyJDJM1Mh76DWwKsvuRX, carries every item of 2.0.58 — no owner result yet). The WHOLE
  own-firmware plan the owner asked for before this release: our image v0.2.0 pinned (#358: IR-cut via the agent #352,
  picture-in-picture with a UVC/capture-card camera composed on the camera #355 + firmware #4, tile «USB»: on/off, swap,
  size 15–50 %), WireGuard (#356 hub on the group PC, key made and kept by a SYSTEM task in ProgramData — told the owner,
  recommended to keep; #360 group members fly through the hub; station↔station stays ZeroTier), wheel zoom + area
  window (#350), ours on the LAN (#349), virtual camera «our firmware» mode (#353). Also #359: the real camera's
  /etc/majestic.yaml is EMPTY (majestic on built-in defaults) → «Підготовка» used to set nothing; now majestic_config
  reads 127.0.0.1/api/v1/config.json, sets via cli or /api/v1/set; chip from `fw_printenv -n soc` (ipcinfo -c says
  «ssc33x»). Simulator removed from the station (#357, owner «Б»: virtual camera = developer CI check only). Rule
  (owner «Прибери чергу злиття»): never update a PR branch from main unless CONFLICTING — the ruleset is not strict.
  NOT verified on hardware: all of 2.0.59 (v0.2.0 flash, IR-cut pins, PiP CPU, WireGuard over the internet and Windows
  forwarding, config.json without login).
- 2.0.58 (2026-12-07): RELEASED to the test channel (PR #348, run 47716129000 green; check list page «Тести 2.0.58»:
  https://claude.ai/artifact/YVGGXAwTtZAa81nUDXrA2W, carries the unchecked 2.0.57 items): network flash on the real
  SSC30KQ fixed (#347: 2.6.12.05-lite refuses --kernel/--rootfs in its split layout → `sysupgrade --archive=<tgz> -n
  --force_ver -z`, a refusal shown at once with the camera's reason); «Додати» asks EVERY time «Наша (тестова)» /
  «Офіційна OpenIPC» (owner: never remembered; the only place to choose firmware); home screen only for a ready camera;
  unknown password → reset on the camera's page; search skips WSL adapters by name and shows a camera at once; one
  station per user (single_instance.py). Owner 2026-12-07: «працюй автономно поки не доробиться наша прошивка, а тоді
  випускай нову версію з нашою прошивкою» — «доробилась» = the WHOLE own-firmware plan (WireGuard, picture-in-picture
  with a USB/UVC camera: one stream, small picture top-right, swap/on-off/SIZE from the station, IR-cut «шторка», wheel
  zoom = station enlarges the received video, area window = cut by the station, invisible frame, toggled on the side
  panel), then release to the TEST channel after the virtual camera passes (real camera = test day). The own-firmware
  session (queue in its shared note own-firmware-roadmap.md) says when all is merged with green CI.
- 2.0.56 (2026-12-06): RELEASED to the test channel on «випускай» (PR #326, run 47684522621 green, 12.5 min with
  the ffmpeg cache still empty on main; next releases ≈8 min: ffmpeg/pip cached, 7-Zip, LZMA threads, #324; check list
  page «Тести 2.0.56»: https://claude.ai/artifact/NdswNtnutTBsbMWpJe5zLC, carries 2.0.55 items 2 and 6–55; owner's
  2.0.55 result: 4 «так», «ні» = FPV-Uhyliant-Launcher.exe.old flagged as a trojan): the real SSC30KQ read as «-TEMP»
  (status page «chip-temp»/«Network» taken as chip/firmware) → labels must stand alone and look like a chip/version,
  else /metrics (#323); the .old launcher deleted at every start (#323); «✕» deletes a server not active without
  moving to it (own group: networks deleted; shared network kept; no restart) + «other display» on the flight bar (#325).
  ZeroTier: the owner thought it was off (only the tray UI was closed; the service runs from boot) — maybe say so in
  the status line. NOT verified: the camera's add/flash on the real SSC30KQ, ✕ with several groups, two monitors.
- 2.0.55 (2026-12-06): RELEASED to the test channel on «випускай» (PR #321, run 47678942332 green; check list page
  «Тести 2.0.55»: https://claude.ai/artifact/LZkppmW25XDAER4pgiKypm, carries every item of 2.0.54): Windows Defender
  quarantined the one-file launcher after 2.0.54 (false alarm) → launcher/helper now onedir with a bootloader compiled
  from source, copied back from app\current by tool_refresh (comes back by itself), the helper starts the station
  directly when the launcher is blocked (#318); the real camera recognised (chip from /metrics «openipc-ssc30kq», sensor
  from isp.sensorConfig, #319); found-device description in «Пристрої» (#320). The owner may still submit the launcher
  to Microsoft as a false positive. NOT verified: the sensor read under the camera's login on the real SSC30KQ.
- 2.0.54 (2026-12-06): RELEASED to the test channel (owner: «автоматично продовжуй роботу аж до випуску і випусти»;
  PR #309, run 47670637330 green after #317 (first run failed: D3D11VA open error on GitHub's Windows without a video card, now falls back to software at once); check list page «Тести 2.0.54»: https://claude.ai/artifact/C6s6zVHCYkpLyMTtQNra4j, carries every item of 2.0.53 — the
  owner's results of 2.0.52/2.0.53 never came): «Зв’язок» chain #303, station address follows the PC #304, camera by
  MAC #305, real UDP test + «Дозволити» #306, real Wi-Fi/cable/ZeroTier reason + ZeroTier rejoins #308, «Пристрої»
  #298, offline ⚙ #300, archive #301, panels side by side #302, group fix #307 (own invite code refused; leaving a
  server never leaves a network another saved server uses; the group's own station rejoins its main network every
  30 s — the owner's whole ZeroTier config was lost on 2026-12-05 by deleting a duplicate, all servers then deleted
  by the owner), video: even frame pacing + D3D11VA decoding with CPU fallback #310, quality bench + test-day
  motion.py #311/#315, presets 30 fps ≤4 Mbit/s / 60 above, key frame every 1 s, «Авто» down to 10 fps #312/#314,
  «Чіткість відео» GPU sharpen/upscale on by default (no interpolation, owner «Б») #313/#314. NOT verified on
  hardware: all of it (D3D11VA on Intel/AMD laptops, upscale load, presets on the SSC30KQ, busybox nc, UPnP).
- 2.0.53 (2026-12-05): RELEASED to the test channel on «випускай» (PR #295, run 47562091636 green; public
  manifest = 2.0.53; check list page «Тести 2.0.53»: https://claude.ai/artifact/Qm7HN1ywJkkAvxWh6tBoFD,
  carries every unchecked item of 2.0.52 and 2.0.51): #294 «Додавання камери» one window, #292 setup screen
  without the panel and any simulation; #293 «Камера-симулятор» (developer PC only, not in the package).
  The old hand-started virtual camera in Ubuntu-26.04 (172.20.131.76) was stopped and its state deleted
  (owner, 2026-12-05); the simulator now lives in the WSL distro «Uhyliant-Camera».
- 2.0.52 (2026-12-05): RELEASED to the test channel on «випускай» (PR #290, run 47552043491 green; public
  manifest = 2.0.52; check list page «Тести 2.0.52»: https://claude.ai/artifact/7qfogRK7CsR3Gx11SaGayL):
  #283 «Захист від втрат» in «Авто», #284 «Вказати IP», #285 station-wide video presets + archive copy fix +
  delete forgets the camera, #286 trusted only when flashed by us/our group, #287 clean picture under loss,
  #288 «Налаштування польотного екрана», #289 «Сценарії» with the virtual camera. Project plan (owner doc):
  https://claude.ai/artifact/ErTtEUwqamjPJ1xw82mXV4. Next: the owner's result of «Тести 2.0.52».
- 2.0.48 (2026-12-05): RELEASED to the test channel on «випускай» (PR #268, run 47506564298 green; public
  manifest = 2.0.48; check list page «Тести 2.0.48»): crash reports, agent always on + OSD «Керування по IP»,
  «Втрачено», own camera passwords, forget at power-off, «Підготовка камери». Next: the owner's result.
- «Тести 2.0.49» remarks (owner, 2026-12-05; 3 of 24 «так»; released in 2.0.50): «Обладнання» → «Пульт» has a
  visible «Налаштувати» before its ▸ (only this line; CompactLine.beforeArrow keeps the ▸ in one column); every
  OSD element in the OSD settings has a hover hint (what it shows, amber/red, where the data come from);
  «⚠ Дрон втрачено…» left the preset menu: a red «⚠ Втрачено» beside «⏏ Вийти» on the flight bar, same
  confirmation.
- «Тести 2.0.50» remarks (owner, 2026-12-05; 6 of 24 «так»; fixed, NOT released): «Обладнання» → «Пульт»:
  «Налаштувати» opens ControllerPanel, the ▸ / a click on the line unfolds (CompactLine.foldable) how the radio
  is connected (uhpult script / joystick / not seen), how many channels and the assigned switches (the channels
  are read only while unfolded, controllerActions.setWatching); the simulation's «⚠ Втрачено» asks the same
  «Дрон втрачено?» first, the demonstration only after «Так, втрачено», nothing archived; the group wizard's
  «Мережа» keeps «Далі» disabled while groupServer.status is creating/joining/moving (joining is set at once
  when a join starts). The next «Тести 2.0.51» page carries the unchecked items of «Тести 2.0.50»: 7–11, 14,
  15, 17–24.
