# Testing, test day, virtual camera, flight recorder

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- TWO COPIES OF THE FIRMWARE: HOW IT IS TESTED ON A PC (2026-12-23). Firmware repo, workflow `two-copies`: the real `uhupgrade` under
  busybox, the real boot script under U-Boot v2015.01 (sandbox), a chip that is one file. `tools/test_two_copies.py` = the loader's sectors,
  refusals, an older station; `python3 -m two_copies` = the power goes at every erase and every write, the table is in the job's summary.
  Station: `src/app/test_camera_copies.py`; virtual camera, console «копії так | ні | вимк», «копії версія 0.0-virtual», «копії погана», e2e step
  «two-copies» (part service): asked, updated, confirmed; a new image without video; a camera that cannot.
  NOT verified on a camera: the repaired way back to one copy, a cut during the change and during the way back, a start from the
  loader's built-in settings, the station closed during a trial, an older station, the USB camera after the change. The list of the next
  day on the bench is with the coordinator (`two-copies-with-tunnels.md`).
- TESTS NEVER TOUCH THE PILOT'S FOLDERS EITHER (2026-12-25): with `UH_TEST_DATA` set (`real_data_guard.start`) the station takes
  Documents, Videos (`app_paths.user_folder`) and the pilot's settings (`app_paths.settings`, Windows' registry otherwise) from the
  test's temporary folder; the guard refuses «FPV Uhyliant» in the real Documents and Videos. New code asks `app_paths`, never
  `QStandardPaths` or `QSettings(organization, …)` itself. The registry itself is not guarded (Qt is not seen by the audit hook).
- CAMERA HANG (`mi_sys`): BENCH CHECK (2026-12-22, NOT done; firmware fpv-uhyliant-firmware#82; props off, disarmed, a fan on the
  camera). The port must close many times while the main video plays. On the camera, in a loop: `/api/v1/zone?enabled=1`, then
  `/api/v1/zone?x=5120&y=4300`, 1 s, `/api/v1/zone?enabled=0`, 1 s (put `enabled` back as it was at the end). First 2.1.47, at
  most 10 min: a hang shows as a restart by the watchdog and `u32OutputPortBufCntQuota` in the kernel log; count the cycles.
  Then the new build, three times as many cycles: no restart, no such line, the zone window and «Захват цілі» work as before.
  No hang on 2.1.47 in 10 min = the check says nothing about the fix, the proof stays the code and its test. By hand: «Захват
  цілі» on, flight mode, restart the camera several times and wait 10 s after each return of the video.
- CAMERA 2 SWAPPED: DRONE CHECK (2026-12-22, NOT done; firmware fpv-uhyliant-firmware#81; no props, disarmed; the capture card
  534d:0021 and the thermal camera 32c9:2004). Each time: the picture of the new one by itself within ~5 s, its name and kind in the
  window, ⚙ and «Обладнання», nothing of the old one, no camera restart, the main video and the controls without a gap. (1) Flight
  mode, camera 2 open: card → out → USB camera → out → card. (2) The same without waiting between out and in. (3) Camera 2's
  window closed: swap, then open it. (4) Power on with the USB camera in, then with the card in. (5) The card's brightness set in ⚙:
  after USB camera → card it is back, the USB camera has its own. (6) The card without a signal: named, not «не підтримується».
  Watch the camera's log for `[uh_pip]` lines and «gives …»; whether the socket takes a plug under power at all is seen only here.
- MJPG CAMERA 2: DRONE CHECK (2026-12-22, NOT done; needs the firmware of fpv-uhyliant-firmware#81 and the thermal camera
  32c9:2004; no props). (1) `/api/v1/pip`: `offers` (all sizes and rates; a raw format among them?), `usb.supported` true, kind
  thermal. (2) Picture right: colours, blacks and whites not cut, no shift, the window names the thermal camera. (3) `mjpg.ms` and
  the JPEG's size against the expected 9–12 ms; `mjpg.fps`, `why`, `bad`. (4) CPU %, temperature, main video fps / bitrate / delay and the
  controls' delay: camera 2 closed, then open for ≥ 10 min; none of the main ones may get worse. (5) Load it (zone window, target
  lock, «Максимум»): camera 2 loses frames first, then pauses with «процесор камери…», returns by itself. (6) Pull the USB plug and
  put it back in; restart the camera with it plugged in. (7) The YUYV capture card and, if there is one, a raw thermal core: as before
  (fps, black bands, CPU). (8) A plain webcam with MJPG only (1280x720): half size.
- A CRASH OF THE TEST PROCESS (2026-12-22, CI run 51129532815, linux-tests 3/3, exit code 139): seen once, right after the last
  test of `test_cloud_runtime.py`; the same commit passed the job in the PR and in the next full run, five repeats on Windows
  too. Cause NOT found: pytest keeps fd 2 in a file while a test runs, so the stack was lost with the process.
  `conftest.py` writes it to the real stderr now: when it comes again, read the stack in the job's log.
- WORKFLOW RULES IN CI (owner 2026-12-25, «Аудит робочого процесу»: https://claude.ai/artifact/FagJveFWQwn9opsUJSqLSq; #969).
  Measured before: 174 pull requests in 7 days, 122 of 240 runs on drafts, about 55 runner minutes a run, jobs up to 18 min in the queue; the
  Copilot review had been empty since #500 («insufficient remaining quota»); main red for almost 4 h in the night of 24.12 while three
  others were merged. Now:
  · DRAFT: only `linux-tests`, and its last job is called `draft-check`: no green `verify` on a draft's commit, so nothing can be merged on
    it. «Ready for review» starts the full run. A run by hand on a branch ends as `branch-check` for the same reason.
  · THE WAY TO MAIN: `pr_gate.py go N` (both rules, then ready + GitHub's automatic merge). It refuses a draft whose commit has an old green
    `verify`: the new one appears only at the run's end, and until then GitHub would merge on the old one.
  · `packaged-first-run` is not a required check (a path filter: a change of notes has none), so `verify` waits for it and is red with it.
  · REVIEW: controls, camera agent, network, cloud, updates (RISKY in `tools/ci/pr_gate.py`) need the line «Незалежна перевірка: …» in
    the pull request, written by `pr_gate.py reviewed N` after the agent `reviewer`. It is a fingerprint of the risky part (git patch-id): a new
    commit there asks again, even a changed indentation; a merge of main does not. A reminder, not a proof: whoever edits the pull request can write it.
  · RED MAIN: the last step of `verify` is red while main's last finished verify or package check is red, except with the label `fix-main`.
    `main-recovered.yml` checks the waiting ones again when main is green. No answer from GitHub = a warning, not a stop.
  · `python tools/check_touched.py`: ruff, the tests that name a changed file, and for the agent all seven files with the real agent in WSL
    (Ubuntu-26.04), 2.5 min on the owner's PC. Every process there has its own network and /tmp (`unshare`): side by side without that, the
    fixed ports and /tmp/uh_* files of the tests met and 5 of 271 failed.
  · A hanging test: its stack goes to the real stderr now (it was lost in pytest's capture, four silent runs on 23.12); the summary names
    failed tests on Windows too (`-rsfE`).
- CI SPEED AND FLAKES (owner 2026-12-16: a release in 30-40 min, not 1.5 h). verify.yml: job `changes` decides the path;
  the full path runs `linux-tests` (3 shards), `windows-full-suite` (3 shards, not on PRs), `virtual-camera-net`
  (WireGuard/TURN/net_move/net_priority benches), `virtual-camera-e2e` (station vs the virtual camera) in two parts, three
  `virtual-camera-chaos` parts, `windows-pairing-secret-store`. SHORT PATH (2026-12-22): a change of only the release files
  (VERSION.json, version.py, changelog.json, firmware_pin.py) and the notes (.md and pictures under docs/, CLAUDE.md) since
  a green FULL verify runs only `release-light` (ruff, the version/changelog/pin tests, the search for private keys,
  project_doctor; check_release_pin with the agent md5 only when a release file is among them: between releases the agent
  is ahead of the pin). Several such commits in a row stand on the full one under them when each between is green and the
  WHOLE diff from it is light (release_policy.light_base, ≤10 commits down). Anything else among them (a script, html or
  json in docs/, PRODUCT_UX.md, DEVELOPMENT_GUIDE.md, DELIVERY_ROADMAP.md, a README beside code) = the full matrix; a moved
  file counts by its old name too. Why it is safe: every job of the full matrix deletes docs/ and CLAUDE.md first, so a
  test that begins to read them is red in its own PR. The job `verify` at the end is the one
  status (branch protection, E13). E13 (automated-ota.yml `verified-source`, tools/release_gate.py + release_policy.gate):
  a full green verify of the release commit, OR the same light_base rule + green light job. Shards:
  tools/ci/ci_pytest.py (`-p ci_pytest`, UH_SHARD=i/N; files split by tools/ci/test_durations.json; refresh it from the
  `test-durations-*` artifacts with `python tools/ci/ci_pytest.py merge linux|windows <files>`). Flaky safety net:
  pytest-rerunfailures, ONLY `@pytest.mark.flaky(reruns=1)` tests (test_dvr_recording_qt mp4, test_net_priority), each
  rerun a warning + job-summary line (tools/ci/rerun_summary.py). Flakes fixed 2026-12-16: dvr mp4 (stopped after 45
  frames offered, not 45 taken: Media Foundation started late, nothing recorded), home_connection_qml (8-s «checking»
  window of real time ran out on a slow runner), net_priority (2-ms socket timeout made the station's sendto time out on
  the saturated link; now non-blocking as camera_agent), route_discovery (one test reached the real 192.168.0.x).
  Flakes fixed 2026-12-22 (#854): window_clicks_stay_qml «the map is there» (the map's Loader is asynchronous; waited a
  fixed 0.6 s, now waits for the map), packaged-first-run over 10 s (the whole runner 4-5x slower at once; now up to
  three launches, the budget met by the fastest, any other rejection fails at once), virtual-camera-e2e «тиша»
  (`втрачено: 1`: the kernel dropped a sound packet when the receive socket overflowed with video while the script did
  SSH/imports; now 8 MB buffer + drain before measuring). camera_update_card_qml «60 s timeout»: no failed run in the
  logs, not reproduced. encoder_queue (windows 3/3, runs 51015956503 and 51025303734; first taken for a slow runner,
  wrongly): test_cloud_leave left its stations running, their 20-s «read the group» timers fired in a later test's event
  loop and asked a stopped local worker on the main thread (run_async=False, tests only), 2 s each on Windows = 18 s; the
  stations are switched off after each test now (6 of 8 diagnostic runs stood still before). A test that builds a
  runtime with timers and run_async=False must stop them. control_off «not known = not held for ever» (windows 2/3, run
  51030666872): a 60-ms sleep against a 50-ms limit reads as 46.9 ms on Python 3.11's 15.6-ms Windows clock (1 run in
  10); the start time is moved back instead. flight_log «reads the journal off the gui thread» (linux 2/3, run
  51032836109: stood 180 s, the watchdog ended the process with no stack in the log): the reader thread of an earlier test held
  the last reference to its BlackBoxRuntime, so ~QObject ran in that thread (has Qt's lock, wants the GIL) while the main
  thread connected a signal (has the GIL, wants Qt's lock); on Linux 13 crashes + 1 hang in 143 stress runs, 0 in 138 with the
  fix (the tests join the thread first) and 0 in 276 with one runtime for the whole run, as the station has. A test that lets
  a QObject go must first join the threads that hold it. Seen in logs, not fixed (each once or twice): rtp_relay «held for the smoothing delay»,
  flight_bar_panels_qml «labelFor is not a function» (12-19/12-21).
  E2E PARTS (2026-12-22): e2e.py is a PLAN of steps, each in exactly one part, «flight» (video, flight controller,
  controls) or «service» (a minute without SSH logins, power off/on, network change, «Оновити», «Втрачено», passwords); only what both stand on (find,
  flash, prepare, video address, agent) runs in both. A new step without its line in PLAN fails test_ci_workflow.py. By
  hand e2e.py runs all in one go (`--part` for one). The log is live now, with the seconds of every step at the end.
  MEASURED 2026-12-22 (16 full runs before; PR #889 after, runner time without queues). Before: a PR 9-9.5 min, up to 14 with
  other sessions' runs beside it (GitHub gives 20 jobs at once; a PR takes 13, main 19); e2e 522 s, chaos 408 and 382,
  linux 2/3 326 (max 362), windows 2/3 318 (max 381). First run after: 6 min 55 s; e2e 388 + 258, chaos 319 / 302 / 269, all
  256 checks of the e2e there (28 of the preparation twice). Then the minute without logins moved to «service» and the
  durations table refreshed (48 files were unknown to it: shards of 215 / 299 / 261 s of tests, by the new table about 258
  each): 6 min 34 s, the longest linux 1/3 and 2/3 334, chaos 329, e2e 325 + 324. The next longest are all alike now: a
  further split would only spend runners. Refresh it when one shard is a minute longer than another. Notes alone or with a release: about 2 min
  (2.1.46's light runs: 2 min 9 s on the PR, 1 min 47 s on main) instead of 9.
  EVEN SHARDS 2026-12-28 (#1033): `src/app` and `tools` were planned apart though one job runs them one after the other, and
  shard 1's own steps (the station's list on a camera…; 24 runs: 191-309 s, median 236) were not counted. Now one plan for
  both folders (`ci_pytest.py`), those steps as `UH_SHARD_OWN_S` (measure again when such a step is added or grows), and
  `test_durations.json` = the median of several runs (one slow machine does not shift it). Measured, whole jobs: linux 1/3
  914-1015 s and the others 417-604 (five runs before) → 663 / 616 / 609 (run 52384339342, the only one so far). No job was added.
  The new grouping showed an order fault at once (main red, run 52389773927): test_dvr_own.py encoded on the main thread, and
  after any QGuiApplication there Windows' encoder refuses it («COM must not be in STA mode»). The tests encode on a thread of
  their own now, as the station does. A new grouping = run the Windows suite on the branch by hand (`gh workflow run verify.yml
  --ref BRANCH`) before the merge: pull requests do not run it.
  Flake fixed with it: test_agent_take «the station with the key gets the controls» (run 51182840981): the test came first
  in its shard, the freshly built agent started cold, 0.3 s after its start the one request went to a port nobody had yet.
  Reproduced with an agent started 0.4 s late (the same line, the same error); that the runner was that slow is the likely
  cause, not measured. The agent's tests now wait for its port (udp_ports.wait_listening) before their pause.
  Access violation in test_wireguard_hub «a member asking…» at processEvents (windows 3/3, run 51820498076, 2026-12-25): test_dvr_spare
  (new in #957) ended with a plain gc.enable(), so conftest's «no automatic collection» was off for the rest of the shard; a
  StarlinkRuntime with its 3-s timer freed in a worker = the same crash at the same line, 4 of 4 with a thread that allocates, 0 of 4
  without that test and 0 of 4 with the fix. Which object and thread it was in that CI run is not known. conftest now fails a test
  that leaves the collection on. The station is not touched: main_thread_gc keeps it off there.
  Flakes fixed 2026-12-25 (four tests, the station untouched): camera_agent «a silent agent is started again» (windows 3/3 of run
  51820498076: only an «F» among the dots, the process crashed before the summary; its place in the shard is this test's): it stood
  exactly on SILENT_S, and with the clock not moved the rounding of (t + 1) - (SILENT_S + 1) decided (untouched test, clock
  frozen at 511.334 s: fails). video_rejoin «the camera is asked»: copies side by side took each other's ports (one got two
  videos, one none, one could not open), and a decoder 0.2 s late got «not hidden» from the relay for the wave's pictures; the
  player's second question (FFmpeg's «corrupt» mark, _put) hides them, the test did not ask it. rtp_relay «the player can always take
  its ports» (linux 3/3, run 51818152910): the test's own camera or relay socket on the player's port, 65 of 300 000 tries on
  Linux = 0.2 % of runs; the holder in that CI run is not known. dvr_spare «crashes» / «killed from outside»: faulthandler._read_null
  is gone in Python 3.15; now a real read of address 0. Found on the way: the first
  picture 6 s after a join nobody answered, not 3 (repaired: video.md, «ONE LIMIT»).
  Flakes fixed 2026-12-28 (tests only). HANGS (zone_tracker, run 51802489368; osd_displayport «blinking», run 52321713683): the same
  lock as flight_log above, one step earlier: `Thread.run` ends with `del self._target`, and when that is the last reference to a
  QObject's method, ~QObject runs in the finishing thread. On CI's own versions (3.11.18, PySide6 6.8.3; run 52379530005) a small
  script stood still 12 times of 12 with the stacks of both logs, 0 of 12 when the main thread lets the target go; with 3.14 / 6.10
  it does not hang, so do not look for it on this PC. That those two runs were this very lock is concluded from the stacks. conftest
  now keeps what every `threading.Thread` ran (not `_thread.start_new_thread`) and lets it go on the main thread after the test (test_thread_targets.py). It hides such a fault of the station too: a test about
  where the station's own object dies takes the fixture `threads_let_go_themselves`.
  TIMES that were the machine's, not the code's: agent tests (agent_start, agent_take, control_handover, camera_agent) gave a real
  process 0.5-1 s to answer; an answer now has 5 s (udp_ports.ANSWER_S) and a silence is waited out on purpose (`assert_silent`).
  control_handover also wrote a reader's key in two steps, so the agent could read half of it and delete it; now whole at once, as
  the station does. wireguard_hub «scripts parse» had 30 s for two starts of PowerShell; one start now, 170 s for a hang
  only (the watchdog does not look at a module's fixture).
  dvr_runtime (closing) and agent_start (switching off) count the seconds the code ASKED to wait, not the ones that passed; what
  such a clock cannot see (another kind of wait, an agent that confirms late) is measured for real, the best of a few.
  RULE for a new test: where an answer is right, wait for it generously; where silence is right, wait a fixed time; where a
  limit is what is tested, give the code a clock of the test's own, or bound it by the moments the test itself knows
  (asked before, answered after). Then break the code on purpose: the review found five tests that had become too kind.
  RELEASE GUARD kept: `source-checks` runs test for test what windows-full-suite ran for the commit (2.1.47: 3412 passed,
  83 skipped, both), plus compileall and the MAVLink self-test on Windows. Taking it out saves nothing: 5 min BESIDE the
  6-min `windows` build. And on the short path it is the only Windows run of the release commit itself.
- RELEASE PIPELINE (audit 2.1.48 part 7, 2026-12-23; none of it has run in a real release yet: the next one is the first).
  `release_channels.py release-check` (before the build and again before publishing): refuses a withdrawn or already
  published version, one not newer than the channel's, or a tag on another commit; a tag on the SAME commit is accepted,
  so a release that failed after the tag is run again with «Re-run failed jobs» (a new dispatch only while main has not
  moved). The withdrawn list: `releases/withdrawn.json` in the releases repository, carried into every new manifest.
  `check_release_pin.py --published` downloads the pinned image and its manifest.json and compares sha256, size, agent
  md5 (release, short path, linux-tests 1/3). Any completed red verify run of the commit (nightly and manual too; not a
  cancelled one) stops the release: re-run its failed jobs. `version.py` / `firmware_pin.py` take the short path only when
  just assigned literal values and comments changed. `automated-ota.yml`: one release at a time; only its publishing job
  shares `release-channel` with promote/withdraw (GitHub keeps ONE waiting job per group: a second dispatch cancels the
  first waiting one). `release-channel.yml` input `dry_run` = everything but the push. Before the first promote to stable
  the owner turns on «Отримувати тестові версії» in «Оновлення», or his station stops getting test releases.
- OTHER DRONES IN CI (owner plan 2026-12-17, universality): tools/virtual_camera/drones.py profiles (bench, no-fc,
  ardupilot, betaflight-old-uvc = Betaflight 4.3.2 + CRSF + USB camera 2, inav); the camera's console «дрон <профіль>»
  / `--drone`. drone_e2e.py: add → Uhiles → prepare (bring_up_ours, shared with e2e.py), then video, agent, the
  camera's own FC scan + the station's reading of it, FC data through the agent, camera 2 present/absent. verify.yml
  job `virtual-camera-drones` (matrix from `changes`): a PR runs ONE profile in turn (PR number), main/nightly/manual
  run all; ~2 min each, in parallel, below the longest jobs, so no extra wall time.
- OTHER DRONES IN CI: WHAT THE STATION SHOWS AND WARNS (2026-12-23, audit 2.1.48): each other profile has "shows" in
  drones.py (the controller's line, where the cell count comes from, which warning switches must be marked «не
  спрацює») and drone_e2e.run_shows checks it with the station's own readers (mavlink_runtime / msp_runtime over the
  bytes that came through the agent, flight_alerts.unavailable / evaluate_alerts, fc_link.scan_reason); the same
  judgement runs without the camera in test_drones.py. The virtual MSP controllers answer only who they are (no
  voltage, mode, position), so for them all three data warnings are «не спрацює» — true for that fake, not for a
  real Betaflight. NOT there yet: control, ARM, switches, arm hold, channels, failsafe on the other profiles —
  the hook is drone_e2e.run_control + profile["control"] (None), filled by the control session.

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
- Not yet verified, added with 2.1.38 (state 2026-12-19; nothing here is checked until the owner's «Тести» page or a bench run
  says so; details in releases.md «2.1.38»): stable/test channel switch and the first «promote-to-stable» (workflow never
  run; not tried on Windows or against the real releases repository); withdrawn version and «after rollback the same version
  is not offered» on a real update; «Оновіть станцію» on a camera with a newer Uhiles, and the network flash refusing an
  unknown chip, on a real camera; the secret hub id and «camera listens only to the group PC and stations» on a real group
  with the tunnel; recording to MKV (power loss mid-recording) and the sound-on-Windows MP4 exception; video after a
  «connection reset» (Windows, mode «IPv6»); «⏸ втрати» pause end; the update download pausing in flight; FEC reset on a
  new stream and audio by arrival time on a real drone. Covered only by CI (not hardware): manifest signature check
  (#780), recording tests on Windows (#791/#792).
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
  - FC (failsafe.py, read only, 15 s): not armed, flags RXLOSS THROTTLE ARMSWITCH, ARM channel max still 1675 (no radio
    frame since the FC started: see «Channel 5» of 2.1.25 below; the FC itself blocks arming).
  - Live remote test NOT done: no wired ISP at the owner's place for now (owner 2026-12-15 «поки немає дротового інтернету»).
- Audit package 2 (2026-12-15), only on the drone: heat easing thresholds (warm the camera on the ground, see the OSD
  line and the bitrate drop, then cool); SSH still reachable over the cable and the tunnel after DHCP/tunnel changes
  (uhssh restarts the listener), NOT over a Wi-Fi dongle; «Втрачено» on a camera that answers wipes its WireGuard key
  (the tunnel drops, the archive card says «ключ WireGuard на камері стерто»); a second group station gets its login
  on a group camera after a preparation, and loses it after «Видалити зі групи»; the hardened agent (static PIE) runs.
- DRONE CHECK 2.1.25 + RADIO (Claude, 2026-12-15 16:03–16:50; no props (owner confirmed), EdgeTX radio on USB (COM19,
  uhpult.lua), PC and drone on the Starlink router's LAN). Bench page https://claude.ai/artifact/4X6MEz2bXtT8mkSaL8aQzh
  (rows 17–20, 35–38 now filled, new rows 50–63). Fixes: PR #639.
  - Station 2.1.24 → 2.1.25 by its own «Перезапустити й оновити» (≈20 s); camera by «Оновити до 2.1.25» (passed 12 s,
    written 19 s, restart 1 min 12 s, ready). os-release UHYLIANT_VERSION=2.1.25; /rom/usr/bin/uhagent = the station's
    uhagent-armv7 byte for byte (md5 bc11425b…, 163 624 B) — the 2.1.24 finding is fixed in the image.
  - BUG (fixed in #639): right after the update the image's FC scanner (`uhagent --scan-fc --hold`, S00uhfc) was started
    from the OLD 2.1.24 copy on the jffs2 overlay and keeps it mapped; DROP_OVERLAY_AGENT removed the overlay file but
    /usr/bin/uhagent still read as the old program (dentry pinned, link count 0), so the station «put» its build, `mv`
    failed, again every minute (uhagent.new, 160 KB on flash each time) and NO agent started («польотник не видно»).
    A camera restart cured it (overlay empty → image's agent). #639: then the image's agent runs from /rom this boot,
    nothing is written, AGENT.new removed. Firmware-side option (not done): S00uhfc drops an overlay uhagent before the
    scanner starts. One-time per camera updated from ≤2.1.24.
  - After the restart: firstframe=15 s (was 33 s after the 2.1.24 update boot).
  - Channel 5 «stuck at 1675»: NOT a fault. With the radio on, the FC sees ch5 = 989 (off) / 2012 (on); 1675 is
    Betaflight's own start value for a switch (one step of 25 µs below the ARM range from 1700): no radio frame came since it
    started. Not a held value, not a stuck switch. Nothing for the owner to change.
  - Control over IP (5-min MSP_RC record, failsafe.py, read-only): all 4 sticks 989…2012; ARM switch 989→2012 at 79.9 s,
    FC armed 0.1 s later, disarmed 1.8 s after; ch6/7/9/10 three positions; no RXLOSS at any time. FC switches read:
    K5 = ARM, K6 = ANGLE. Radio dropped once for ~1 min (station: «Пульт не видно», COM19 present; came back by itself
    after SKIP_S 60 s) — cause not found (likely the radio's script screen); watch it.
  - BUG (fixed in #639): «Обладнання» tile click only outlined the tile, no line opened (Tile's own «group» property
    shadowed the card's id → selGroup ""), so «Пульт → Налаштувати» was unreachable in flight. Also HomePanel.qml:850
    `failedUpdate is not defined` (crash-reports screen-error).
  - BUG (fixed in #639): «Захват цілі» on ch9 learnt as 988…1500 («Призначити» ends at the first clear move, down →
    middle) → middle read as «up» = release, capture never came (owner: «працює навпаки»; his radio is NOT reversed).
    Switches now take their whole travel round the radio centre (saved files heal at load). «Призначити» listens until a
    switch moves (was 10 s). Live check on the installed 2.1.25 with the saved file patched by hand to 988…2012.
  - Windows: «Зв’язок» (до екрана 41 мс, 30 к/с, 0 % втрат, 5-min chart), «Starlink» (100 %, 25 мс, 31 Вт, sky 0.6 %,
    self-test «помилка» = the dish), «Налаштування OSD» (live preview) — all live. «Обладнання» with the radio: ПК green
    (Пульт є, Керування є); Дрон yellow only for the dish's self-test.
  - Video 10 min 49 s (Авто 4.2–4.4 Mbit/s, 30 fps): 0 s without video, latency max 12 ms; camera uptime grew, uhwbwatch
    restarts=0, frozen=0. «Телеметрію втрачено» ×27 and «зникали дані польотника» in that flight = my failsafe.py reading
    ttyS3 at the same time, not a station fault. Owner «постійна втрата телеметрії» checked over all 2.1.25 flights
    (seconds.jsonl fcOk): gaps only 16:11–16:14 (agent not started after the update, #639) and exactly inside my reader's
    runs (16:27:25–16:32:42, 16:43:01–16:44:24; it and the agent share the UART); outside them 0 gaps in ≈15 min. No
    FC/network/heat/radio link. failsafe.py now says so when it starts.
  - Heat: camera 79–80 °C at 30 fps, kbps steady; easing starts at 90 °C (not reached). «Камера гаряча: 80 °C» logged 17×
    in 11 min (temp flips 79↔80, no hysteresis in flight_alerts) — noisy summary, to tidy later.
  - NOT tested: camera stepping quality down when video does not reach the PC (no admin on the PC for a firewall/limit,
    no tc/iptables on the camera); «Втрачено» (wipes keys) only checked by code + files: wg.key, meet.token, wg.conf,
    /usr/bin/uhwg present, camera_lost.WIPE command in place.
- DRONE CHECK 2.1.26 (Claude, 2026-12-15 20:33–21:05; no props, EdgeTX radio on USB, PC and drone on the Starlink router's
  LAN; page «Тести 2.1.26» https://claude.ai/artifact/LZVcpab43T1XZ4mX14h86Z items 1–12). Fix: PR #654.
  - Station 2.1.25 → 2.1.26 by itself (download over Starlink ≈3 min, restart ≈20 s). Camera card: compact «↑ 2.1.26» in the
    icons row; update passed 11 s, written 19 s, restart 1 min 14 s, ready (≈2 min). /usr/bin/uhagent = /rom = pin md5
    6042136b, overlay empty; firstframe=34 s. Agent started by itself ≈30 s after boot, FC seen with no camera restart
    (#639 ✓); fcOk false only the first 13 s of the flight, then 0 gaps in 14.5 min.
  - TRACKER CPU — NOT within budget (firmware): with «Захват цілі» on, the station arms the camera every ARM_S=1 s → uh_zone
    worker (waybeam tid, user time) costs ≈50 % of the core: camera CPU 96–100 % (recorder camCpu median 98 %) vs 46 % with
    the capture off and 64 % on 2.1.25. /api/v1/zone meanwhile says trk.cpu 0.0 / fps 0 (the armed history work is not
    counted nor budgeted). With a target held: trk.cpu 8–11 %, trk.fps ≈2, zone window fps 0.6–6, zone worker cpu ≈39 %.
    Encoder held 30 fps; station banner «Камера перевантажена» all flight. Details: shared note tracker-cpu-2.1.26.md.
    /etc/uhtrack-off not tried (needs a Waybeam restart).
  - Capture switch K9: «Призначити» waits >30 s ✓; middle captured the motor under the crosshair, the box followed it while
    the owner turned the drone, release worked, no camera hang (uptime grew). BUG (fixed in #654): EdgeTX switch UP = 988 µs
    and the station called it «вниз» (so «вгору — відпустити» was the physical down); position() now takes the low end as up.
  - Windows: «Пульт» 15 Гц, 12 мс, через CRSF (ttyS2), dots move; «Обладнання» compact, tiles open their windows; «Зв’язок»
    compact (its chain shows «Дрон: чекаю відео» yellow while video plays — the overload state, wording to check); Starlink
    compact, sky map reset cleared at once; clicks/wheel inside windows over video did not capture or zoom; flight started at
    ×1 (K16 at rest shown «1,5×», video not zoomed); «Перед польотом» ticked itself; camera ⚙ compact, «Прошивка Uhiles 2.1.26».
  - Compass from Starlink: heading 299° «курс: Starlink», dish azimuth «—» (heading from the dish's attitude); turning NOT
    tested — owner: «зараз не міні старлінк», moved to a later test.

- AUDIT 2.1.48 LEFTOVERS (2026-12-23, after the release of 2.1.49; nothing here is started).
  For the audit of 2.1.53: 22 `QTimer.singleShot(…, self.method)` in `src/app` (camera_agent, camera_prepare, fc_link, wireguard_hub,
  camera_pip and others) fire after their object was closed or deleted; #939 fixed the group's own ones.
  Flakes of these nights, causes and fixes (2026-12-24). FOUND in a log or by an experiment: `test_control_handover.py` («the agent
  reads a station's key and deletes it»: the killed agent still held the port, now waited for); `test_rtp_relay.py` (30 ms read
  as 15: `time.monotonic` steps by 15.6 ms on Windows, now the relay's own clock and the full 30 ms); `test_group_runtime.py`
  before `test_no_gui_blocking.py` (a runtime's `QTimer.singleShot(0, self.syncNow)` outlived the runtime and did HTTP in the later test; #939). INFERRED, not reproduced: e2e
  10г-WG «handshake, then 0 packets even by the cable» (udev gives a new veth another MAC after the first packets; the same
  symptom was made by hand in a namespace; the benches now set the MACs, and at 0 packets the bench prints the sender's count,
  neighbours, routes and counters); `test_osd_tiles_font_qml.py` 0xC0000005 (the teardown known from
  `test_control_handover_qml.py`). `test_archive_dialog_qml.py`: no flake, the search
  itself took 0.8-1.2 s of the screen's thread (every letter built all visible rows anew), fixed in #939.
  `test_flight_log.py` has 15 s since #901..#938. `test_video_rejoin.py` passed on the owner's PC (7 of 7). OPEN: exit code 139
  around `test_cloud_leave`/`test_cloud_runtime` (seen on a branch of the tunnels), no cause found.
  Other drones: `drone_e2e.run_control` is an empty hook (no control/ARM assertions for no-fc, ArduPilot, INAV, old Betaflight);
  ArduPilot telemetry streams are never requested; a controller plugged after the camera started needs a camera restart.
  Release pipeline: findings R5, R7, R9, R17 of the audit are open. Station: P4, P5, S10 (reasons in the text of #901).
  S7, S12, S18, L17, L18 fixed 2026-12-24: an SSH login that ends after the flight is closed by its own thread; the settings
  files of `json_store.KEPT` have a second copy (`<name>.copy`, the SAME content flushed to the disk by a worker, so a deleted
  account or key is gone from both; damaged = kept as `.damaged-<time>` + the copy + one message); a failed read of Credential
  Manager is «unread», never «no keys»; `gui_offload` gives up a job after 180 s and goes on; `closing_notice.py` shows a window
  when closing takes over 1 s. Found on the way: the archive's search stood the screen for 0.7-1.2 s with 200 cameras (QML reads
  a list property of Python again for every element; `devices.archivedList`), and two `QTimer.singleShot(…, self.syncNow)` of the
  group outlived it (now its own timers; other modules still have such calls). A real power cut and a real sleeping Credential Manager were not tried, only simulated. The short CI path measured 3 min 32 s.
  DRONE CHECKS OF 2.1.49 (page «Тести 2.1.49»): 40 min of a still detailed scene with the bitrate read from the black box and
  `/tmp/uhrate` on the camera (is the collapse gone with the 1 s rate window?); three camera restarts with the USB thermal
  camera (ON THE GROUND only: the USB controller is restarted by vendor code, read `dmesg`); 10 power cuts 3-15 s after power-on;
  start with no internet; ARM and motors; video cut at the moment of ARM; two PCs: the second station never stops a flown
  agent, handover by throttle, a viewer never becomes the pilot by itself.

## The station's own recorder: ground check before the first flight with it (2026-12-24, NOT checked on the drone)

On the ground, no propellers, the camera's picture on the screen (`video.md`, «The station's own recorder»):
1. Record 3–4 minutes with sound and stop. Expected: «Запис збережено: …» at once (nothing is joined), ONE file; it plays in
   the standard Windows player and VLC, seek works, the length is the recorded time, the sound is in step.
2. Record 2 minutes and end the station with the Task Manager («Зняти завдання»). BEFORE starting it again open the file:
   it plays up to the last 1–2 seconds (the Windows player shows no length yet). Start the station: in about 10 s «Запис, що
   обірвався, збережено: …»; now the length is right too.
3. Watch fps and delay on the OSD while a record starts, runs and stops: no dip.
4. The thermal window on: its file lies beside the main one and also plays after step 2.
5. A record of «все як на екрані» (content «screen»): one file, the picture is right.
6. Since 2.1.54 a failed encoder's record goes on in a second «FPV-Uhyliant.exe» (`video.md`, first entry). It cannot be provoked by
   hand; if the Task Manager shows one during a record, end the SMALL one: the video and the controls go on, the station says
   «Запис продовжується в новому файлі.» and starts another.
If a flight gives «Запис збережено у двох файлах», the encoder failed in flight: the black box event `record-fallback` says
which and why.

## Record in parts: ground check before the first flight with it (2026-12-24; NOT NEEDED since 2.1.54: nothing writes parts)

On the ground, no propellers, the camera's picture on the screen:
1. Record 3–4 minutes and stop. Expected: «Запис збирається в один файл…», then «Запис збережено: …»; ONE file in the
   folder, no `.parts` folder; it plays in the standard Windows player and VLC, seek works, the length is the recorded
   time, the sound is in step. Look at the picture at 1:00, 2:00, 3:00: no jump, no repeated moment, no click in the sound.
2. Watch the flight screen at each full minute of a record (fps and delay on the OSD): no dip while the next part starts.
3. Record 2–3 minutes and end the station with the Task Manager («Зняти завдання»), start it again. Expected in about
   10 s: «Запис відновлено: …» and one file that holds all but the last minute.
4. Start a new record right after stopping a long one: REC starts at once; both become one file each after it.
5. The thermal window on: its file lies beside the main one, with the same name start.

## Camera 2 slowed, never paused: ground check with the numbers to beat (2026-12-24)

Needs a test build with fw#90 AND the new agent. On the ground, no propellers, the thermal camera's window open, a fan on the camera.
Read the times from the black box as `return-times.txt` of the 2.1.50 bench did. «Expected» is calculated, not measured.

| Check | 2.1.50, measured | Expected |
|---|---|---|
| Power off/on, 5 times | camera 1 in 23–31 s, camera 2 in 26–38 s; paused 45–63 s in 3 of 5, ~5 fps in the other 2 | camera 2 not later than before, 0 s of pause, 20+ fps within 30 s of its first picture |
| Camera restart, 3 times | camera 2 in 27–29 s; paused 36 s and 40+ s, ~5 fps once | the same |
| Video program killed, 2 times | camera 1 in 16 s, camera 2 in 21 and 32 s | camera 2 within 3 s of camera 1 |
| Cut 2 s | both in 1 s | the same |
| Cut 5 s | both in 4 s, then a pause of 31+ s | no pause |
| Cut 15 s | camera 1 in 14–15 s, camera 2 in 26–30 s | camera 2 within 3 s of camera 1 (5 fps), full within 15 s |
| Main video through all of it | median 1057 kbit/s, 0 lost | not less |

Also: no line «paused» in the camera's log except «the chip is overheated»; the texts say «кадрів менше: …», never «пауза», and the
row is not amber for it; the summary has no fault for a slowed camera 2. A capture card instead of the thermal camera: the same cuts.
Not on the bench: the stop at 100 °C (tests only).

## Trial 2.1.54-rc1 on the drone, local network (2026-12-26; E3822A with the thermal camera, no propellers)

Station a9e242c7 (= main but for the version and the firmware pin), Uhiles 2.1.54-rc1. The owner worked on the same PC, its processor often at
100 %: frame rates and pauses of that day say little about a free PC.

**Before any flight.** From 10:04 to at least 10:17 the flight controller heard no commands (RXLOSS); by 11:02 it did again, with no restart of
the camera and none seen of the controller. It did not come back after a power cycle (one try). Cause found the same day: Betaflight's own
receiver code after 35.8 min of silence, repaired in the camera agent; `control-fc.md`, «The deaf CRSF receiver». Exact: 10:04:38–10:26:56.

PASS without ARM, measured: a two-way cut of 15 s, disarmed, «Тримати» 3 s (commands end about 3 s after the last frame heard, the controller says RXLOSS,
commands again within 1 s of the return); a one-way cut camera → PC (commands never stop, the station says «невідомо», not «втрачено»); power off/on
(controls and video back in 91 s, thermal 2 s later); «Вийти» disarmed (the control port silent within 1 s); «Вийти» while recording (the file whole);
records of 28–170 s and short REC presses; a 77 min record with the map (main file whole, sound unbroken); own limits of «Авто» for camera 2; rejoin (picture 1–2 s,
thermal 3 s, controls 1 s).
PASS, seen: minimise and back on the same display, map and zoom window open, colours at every entry, no stale notes in «Пульт».

FAULTS (1, 2, 3, 7, 8 and 10 repaired since, not yet seen on the drone: in place or «Repaired after rc1» below):
1. After one start (11:35) the whole first flight, 3 min 15 s, had no camera temperature, processor, Starlink, heading or position, and
   «Обладнання» said «Перевіряю обладнання…»; video, controls and the controller's data were fine. The camera refused 19 logins of the station, one
   try each, every 15–20 s; the next flight had everything at once. Cause not found; #988 was in the build. Suspect, unproven: `dish_shell` got one login only
   (`camera_passwords.shell_logins`, the branch for a camera not known as ours). `dish_shell` has no test.
2. The wheel in «Обладнання» with «Камера» unfolded still jumps back; the scroll bar works. REPAIRED for 2.1.54, not looked at on the station.
   Any refresh that changed the content's height in the middle of the wheel's glide put the window back to the place of a moment before
   (`restoreY`), and Qt itself ends the glide at such a change. Now the place comes back only after a collapse really took it, and the height
   waits for the end of the glide. The test turns a real wheel. LOOK: «Камера» unfolded, wheel down and up for 20 s with the camera on.
3. The thermal camera's file is shorter than the main one by the time the camera was away (126 s of 77 min): out of step after it.
   REPAIRED for 2.1.54, not seen on the drone: `video-recording.md`, «The second file in step».
   LOOK: REC, the camera's power off for a minute and on, a minute more, stop: the same moment at the same time in both files.
4. Camera 2 falls to 100 kbit/s for up to 10 s while camera 1 climbs after its limit was raised. Cause proven in the real agent's code
   (host build), NOT repaired, it needs the agent: `video.md`, «A raised limit takes camera 2's share».
5. Small: the preset button's hint covers two rows of its open list; «1 разів»; «Втрачається 91,5 % пакетів» for 5 s after a cut; single battery readings of
   47.4–50.9 V at 46.9 V; the black box has the start of «Дрон не слухає пульт», not its end.
Also: that 77 min record has 138 picture gaps over 0.5 s (max 1.6 s) and «Вийти» once stood the screen for 1.1 s, both with the PC's processor full.

WITH THE OWNER'S HANDS (12:09–13:16, a free PC for all but the thermal step; ARM, sticks and power only by the owner):
- Five quiet minutes on a free PC: 14.7–15.0 fps, no stall. PASS.
- Sticks, ARM down: all four 989–2012 at the controller, the other channels still, no RXLOSS (605 answers). PASS.
- Two-way cut of 15 s with motors on, «Тримати» 3 s, twice. Controls as designed both times: commands end after 3–4 s, back 0.5–1 s after the return.
  The first time faults 7 and 8 below; the second time picture and words came 1–1.5 s after the return. Three disarmed cuts in between: picture within about 1 s.
- «Вийти» with motors on, «Тримати» 30 s: the last byte to the controller less than 0.5 s after the flight record's end, then nothing for 12.8 s until the battery
  was out. While recording the same (12.6 s of silence), both files whole with sound. PASS. The moment of the click itself is not logged.
- The thermal camera without power for 15 min: the camera never restarted. After the first plug-in a picture for seconds, then USB errors; four port starts did not
  help and the station rightly asked for power off and on. After the second plug-in a picture in 6 s, steady. Bad contact or a hung module: not told apart.
- Afterwards: «Тримати» back to 3 s, no blocked routes and none of the bench's files on the camera, chip 68–69 °C.

FAULTS of the hand steps (6, 7, 8 and 10 repaired afterwards, 9 and 11 not):
6. **Before any flight.** With the PC's processor at 100 % (another program's 8 workers) the main video fell to 1–4 fps, the screen stood up to 2.0 s, and the
   station had no answer from the camera for up to 2.9 s; ping stayed at 3 ms with no loss. The station already runs above normal priority. Whether the drone missed
   commands then was not measured. Repaired after this check (`pc_adapters`), not yet seen on the drone: `control-fc.md`, «BUSY PC», with what is left (memory).
7. After the first armed cut the picture came about 4 s later than the controls (once in 5 cuts of that hour). The path went LAN ↔ tunnel three times in 0.55 s and no direct
   request for a key frame went out, only the one over SSH. Probable, from the code: `_idr_direct` refuses when its host is not the agent session's host.
8. After the same cut a false «Дрон не слухає пульт» while the drone obeyed. The bench's own reader was taking the controller's answers from the agent; in the cuts without it, not seen.
   `TakesJudge` (`rc_readback.py`) takes an old read-back as evidence, so lost controller data and a moved switch could give the same in flight.
9. The red line outlives the return of the controls by 1–2 s (the owner saw it too).
10. The Starlink icon was grey for 11 min 40 s while the dish answered. After a return over the tunnel the station asked for a login at the tunnel address with a password
    every ~16 s and was refused; the key worked at the LAN address. Gone after leaving and entering the flight. A remote flight always uses the tunnel address: not checked.
11. Small: «Камера перезапустилась сама» after the battery was unplugged.

**Repaired after rc1 (2026-12-28): faults 1, 7, 8, 10.** Each has a test that failed before; none is checked on the drone yet.
- 1 and 10, one cause: the station did not know whose the address was, so the tools with one shell (`shell_opener`, was `dish_shell`) offered a
  password to a camera that takes only the key. Two ways into it. The tunnel address was known only from the agent's answers (10, and the
  second part of 1); now `ConnectionsRuntime.device_at` believes them for 30 s and knows both tunnel addresses. And the search that runs at
  every start finds one camera twice, LAN and tunnel, and each answer moved the record's address (`_follow`), so the LAN address belonged to
  nobody until the search ended; now a tunnel answer never takes the record from the LAN one. That the search caused the first minute of
  flight 1 is inferred: it began 35 s after the start, but the record's address of that moment is not logged. An address of no record now
  gets the key first, and a refused login's line in the journal names the thread that asked.
- 7: as suspected. The asker named the LAN address, the session was at the tunnel one, `_idr_direct` refused. Any address of the same camera
  now asks its agent on the path in use. Not changed: the path itself may still go to and fro within a second after a return (`_heard_hello`
  moves again at once).
- 8: as suspected. Now each answer of the controller counts once, against the frames sent in the second before it came, and answers that
  stop say nothing. A controller that followed and stopped taking the channels is told as fast as before (about 5 s after the switch moved; a lost
  answer waits for the next one). After a switch-on or a cut (the camera silent over 1.3 s) two wrong answers are needed, as the first may still
  show the failsafe: with MSP's 3.5 s round that is up to 7.5 s instead of about 4.5 s.
- Left as it is: a search whose login at the LAN address fails while the one in the tunnel goes through still moves the record to the tunnel
  address until the next search (the key goes first there now). With 20–30 % of status answers lost, a true «не слухає» with MSP's slow round may take
  20–40 s (simulated); a cut under 1.3 s with moving sticks may still, rarely, give a false one.
- Look at in the next trial: temperature, processor and Starlink within 20 s of a flight begun right after the station's start; the same 1 min
  after a return over the tunnel (block the LAN); no «вхід не прийнято» in the black box; after a two-way cut of 15 s with motors on, the line
  «агент → повний кадр (напряму)» and the picture within 1.5 s of the controls; no «Дрон не слухає пульт» after it, also with a free switch (not ARM)
  moved during the cut.

KNOW BEFORE FLYING: without commands this controller stayed armed at about half throttle for at least 13 s. That is no fault: its фейлсейв дрона is long and climbs by the
owner's own setting. But after «Вийти» the ARM switch no longer reaches the drone and cannot stop the motors: ARM off first, then «Вийти».

NOT CHECKED: a weak link and both cameras on «Авто 1»; the spare recorder's helper killed; the camera's video program killed; the red radio alarm with a thermal
fault; the words in the armed exit and restart dialogs; broadcast; two PCs; Starlink and any remote link.

BACKGROUND CONTROL OF THE STATION'S WINDOW (for the test mode of the trial build): a picture of the window and the list of its buttons with their names work
while the window is behind others. Input does not: «Пізніше» (by place and by element) and «Світла тема», the Escape key and the wheel were
all refused, «only accepts real mouse input». So the test mode must offer every step itself; four inputs of the home screen were tried, all of one kind, the
rest of the buttons were not. Without a name in that list: the account button, «Зберегти копію», «Додати пристрій», four on the camera's card.

## Trial 2.1.54-rc2 on the drone, local network (2026-12-26, 17:50–21:41; E3822A with the thermal camera, no propellers, never armed)

PASS, measured:
- The deaf receiver (#991). First repeated on the real drone with the old agent (power ≈17:28:50, first controls 18:29:33): RXLOSS while ≈1300 B/s went
  to the controller, healed at 18:40:25, the second that was predicted. Then the fix: power off and on with rc2 (≈20:50:28), no control frame for 40 min 40 s (the UART
  counter showed the wake bytes only), controls on at 21:31:08. The first reading, 20 s later, had no RXLOSS and the right channels; the station never warned.
- Sticks after that, ARM down: all four 989–2012, the other channels still, no RXLOSS (510 answers).
- The PC's processor at 100 % (36 workers, #992), 44 s and again 45 s while recording: 12–16 fps (limit 15), longest video gap 0.24 s, camera's answer at most
  21 ms old, screen late by at most 134 ms, nothing lost. In rc1: 1–4 fps, stalls to 2–3 s.
- 40 min in the flight screen with the radio: median 15 fps, longest gap 0.25 s, nothing lost, 72 °C.
- Recording 7 min 19 s: both files decode without an error, lengths differ by 0.8 s, longest gap 0.20 / 0.33 s, the sound's 0.02 s.
- The radio's cable out: said at once. «Вийти» three times without a stall; the station closed in 2.2 s. The installed station's files and settings unchanged.
- Test mode (#993), disarmed, on the home screen and in a flight without the radio: opened 12 kinds of windows with live data, refused REC, LIVE, «Вийти», the side stream and
  target, the camera's update and start, quitting.

FAULTS, none fixed (A and B are the station's, C–E only the trial build's):
A. REPAIRED afterwards. After the camera's update a false «Камера не віддає відео»; «Спробувати ще раз» was ready in 4 s. The station asks `pidof waybeam` once (`camera_prepare.py`),
   and Waybeam starts about 15 s after the camera boots. Now, not yet seen on the drone: asked again
   until the camera is 60 s old (12 s when it has been up longer), and the button and the result say «-rc2».
B. Two stops of the screen of about 1 s (18:26:33, 18:29:33) on a calm PC. EXPLAINED, no fault of the station: the late second half of C. The first `grabWindow` of a run costs nothing later,
   each next one leaves one stop of ~1 s that is paid when the window draws its NEXT frame, and a still home screen draws none until something on it changes. Pictures of the home screen: 17:52:27 (the first, free), 17:52:42,
   18:25:32, 18:27:00; stops: 17:52:43, 18:26:33 (as «Спробувати ще раз» was used), 18:29:33 (▶, the flight opened). The 17 stall reports of 20:08–20:11 (not 19) are 17 pictures, each stop ~1.1 s after its picture.
   Shown again with the station from the source (Qt 6.8.3, second display, no camera): two `grabWindow`, 16 s without a frame, then opening the settings stood 1015 ms; the same without pictures or with the repaired `picture` (#999): no stop over 250 ms.
   `src/` has no `grabWindow`, so a release cannot do this. Not checked: that the camera's update window also draws no frame for 61 s, and a repeat on the drone.
   A run writes at most 20 stall reports: that run reached the limit, later stops of it would not be in the reports.
C. Each `picture` of the test mode stops the screen for 0.4–0.8 s and again for about 1.1 s (`grabWindow`): three pictures, three stall reports; six windows without, none. REPAIRED: the window's next frame is taken and the PNG is made in another thread; Qt 6.8.3 on the second display: no pause over 25 ms (before ~600 and ~1000 ms). Not checked with live video on the drone.
D. `escape` answers «ok» but leaves the hotkeys, station settings, OSD settings and flights windows open; `close NAME` works. A person's Esc key was not checked. REPAIRED: the key did nothing while the station was not the active program; now the window is closed as the key does, and «не закрилося» is said when it stays. A person's Esc in the active station closes all four (checked): no fault of the station.
E. After the radio was in use the test mode stays shut for the rest of that flight although the controller says disarmed. Safe, but inconvenient. LEFT SHUT ON PURPOSE: the radio may start the motors at any moment and data are up to 3 s old. The refusal and `state` («why») now say so; it returns when the control is switched off or the flight is left.
Small: the update's button and result say «2.1.54» without «rc2»; opening «Дані» of the settings stopped the screen for 0.37 s, «Польоти» for 0.35 s.

Not a fault: full stick moves opened Betaflight's own menu in the OSD (flag CMS, no ARM while it is open; gone after power off).

NOT CHECKED: whether the controller heard every command during the full load (it was deaf in most of that time); the moment of the first command heard after 40 min; a PC
whose memory runs out; motors; two PCs; Starlink and any remote link.

## Trials 2.1.54-rc3 and rc4 (2026-12-26/27)

rc3 (main 74967390) passed without the drone; on the drone, 23:32, Windows Defender put its exe into quarantine about half a minute after the start
(`Trojan:Win32/Bearfoos.A!ml`): not a crash of the station. Nothing was restored or allowed. Of the drone only the card, the 3 ms network and 39 °C were seen.
A likely false guess, not proven: rc1, rc2 and the installed 2.1.53 scan clean; the exe was unsigned and had no name, publisher or version.

rc4 = main fc8dbfe6 + only the firmware pin (Uhiles 2.1.54-rc2, no flashing needed); run 52026287341; sha256 of the exe 486b6d6b…6540. Without the drone:
- Defender on the owner's PC, cloud on: whole folder clean, nothing taken away in three runs of at most 2 min each. One day's answer, no promise.
- Three starts; windows station, OSD, flights, hotkeys, what's new, instructions, account, devices opened and closed by `escape`; closes in 0.5 s, code 0.
- One stop of the screen, 1.87 s, 10 s after the FIRST start of the new copy: Windows did not begin a new thread. Not at starts 2 and 3; the cause not proven.
FOUND in rc3, not repaired, also in the release: every start shows the window on the main screen before it moves to the saved one (`Main.qml` visible before
`window_memory.restore`); «Інструкції» stopped the screen for 1.2 s once (`radio_setup.scan()` on the screen's thread; REPAIRED since: a thread of its own).

Trial 2.1.54-rc4 ON THE DRONE, local network (2026-12-28, 12:57–13:37; E3822A with the thermal camera, Uhiles 2.1.54-rc2, no propellers; radio: a brand-new
RadioMaster TX16S MK3, EdgeTX 2.12.6). One start of 40 min; Defender took nothing (0 events); closed in 1.5 s, code 0.
- Video, 31 min: 15 fps in the middle, latency 6 ms in the middle and 45 ms at most, never lost, longest freeze 83 ms, thermal 24 fps, chip 59–62 °C.
- C and the pictures of B confirmed repaired: three pictures and all windows during live video, no stall report (rc2: about 1 s each).
- Radio set up from nothing by the station's steps: the station wrote the script, USB-VCP and the global function were set by hand; the script works on the MK3.
- All four sticks reach the controller on the right axes, 989–2012 (yaw up to 1994).
- Processor at 98 % (36 busy processes): 25 s of the right stick in circles were heard as evenly as without load (looked at about 10 times a second, so a
  single lost frame would not be seen); the camera got the last frame at most 23 ms ago, lost frames at most 0.4 %. Then the stick was let go.
- Test mode: with the radio in use it refuses and says why; back at once after «Вийти». E is confirmed as meant.
- MOTORS RAN TWICE, by the radio's switch, not by a test: 13:28:17 for 0.5 s and 13:35:03 for 1 s (a second flight of 8 s). No fault of the station.
FOUND:
- F. «Опустіть тумблер ARM» is the wrong way round on this radio: ARM = switch SF, no reverse, so UP is off and DOWN is on. Better «Вимкніть ARM». REPAIRED, see below.
- G. A new radio is told «можливо, це польотник»; the tick «Скрипт уже на пульті» goes when the radio leaves the storage mode. REPAIRED, see below.
- H. Actions kept from the old radio act on the new one: channel 9 (here switch SE, «MODES») starts the target action. The owner, 2026-12-28: stays so, one set for all
  radios (#1025 closed unmerged; its branch `claude/radio-own-actions-2` is kept).
- I. An ARM shorter than a second was missing from `events.jsonl` (13:28:17, 0.46 s); `recorder.jsonl.gz` had it. Cause: the journal compared «armed» only once a
  second; a visit under 20 s with only such an ARM was even deleted as «never armed». Repaired (`armed_changes.py`): the thread that reads the controller notes
  every change with its time, the journal writes it with the length. Limit: MSP is asked every 0.5 s and a MAVLink heartbeat comes about once a second, so an ARM
  between two answers is never heard. Proven by tests only; at the next trial compare one short ARM with the recorder.
- J. Lost video packets for single seconds, 1.4–14 %: 8 seconds of 31 min (13:11 twice, 13:13 twice, 13:21, 13:23, 13:24 twice). CAUSE NOT PROVEN; what the record says:
  - Real, not a counting fault: both counters of the relay agree every time, frames were hidden and full frames asked for. They are FEW packets, 1–4 and once 12: the
    stream was only about 0.3 Mbit/s (70–130 packets a second), so one packet is about 1 %.
  - All while the station reached the camera through the WireGuard tunnel (both ends in one LAN, the PC on Wi-Fi): 9 such seconds in 33 min (one of them on
    2026-12-26), 0 in 5 h of the direct path; the direct path had 8 real outages (117–399 packets) instead. The video's own way was NOT recorded, only the
    station's address of the camera (`pcNetText`), and the day and scene differ: a sign, not proof.
  - At 13:24:05 the main video lost 12 packets and the thermal one none (worked out from `linkLossPct`): perhaps a burst cut, not a link that was away. Whether
    they went in a row is not recorded. At 13:11:43 the thermal video lost packets too.
  - Not it: the PC's load (7–35 %), the screen, pictures and windows, the chip's heat (58–62 °C), a full receive buffer (the relay's socket keeps about 3000 unread
    packets, some 20 s), WireGuard's own queues on the camera (128 and 1024 packets), its new key every 2 min. The higher bitrate in those seconds is mostly the
    full frame asked for after the loss. All 8 fell into the time with control on (0 in the first 10 min without): could be chance (5–14 %).
  - Open: the camera before its tunnel, the way between (Wi-Fi), or the PC's tunnel. The record had no counter of any of them. New in the record: `videoPackets`,
    `lostRun`, `lostInFrame`, `lostGapMs`, `relayRefused`, `relayFailed`, `relayCopies`, `videoVia` (the way the video itself came).
  - NEXT TRIAL, by Claude, only reading: (1) one preset and scene, 30 min through the tunnel and 30 min direct, control on and off in each; (2) once a second with
    the time: on the camera `/proc/net/dev` (packets, drops, errors sent by the tunnel and by the network card) and `Udp:` of `/proc/net/snmp` (`SndbufErrors`), on
    the PC `Get-NetAdapterStatistics` (unicast packets received by the tunnel). Tunnel sent by the camera minus tunnel received by the PC grows at a loss = lost on
    the way or in the PC's tunnel; it does not grow = lost in the camera before the tunnel OR in the PC after it (firewall, the station: `relayRefused` and
    `relayFailed` show a part of that). Windows does not count what a full UDP buffer drops (tried: 195 of 200 dropped, its counters stayed 0), so its zeros
    prove nothing.
- K. Two stops (0.31 and 0.30 s, 2 s apart) in the first 7 s of the second flight. What stood: the screen's thread, inside Qt or Windows, not in our Python;
  decoding and the controls went on. Cause NOT proven: not repeated by two flights in one run with the virtual camera and camera 2, nor in the other recorded
  flights. No sign of: Python held, garbage collection, a full PC, paging. Excluded: a press on a native window's title buttons (it does stop the thread while held, but no
  separate window was open). The recording could not say whether the thread worked or waited (`busy` starts only at 300 ms). Now each stop has `screenCpuMs`
  and `inputAgoMs` (`gui_stall.py`). Next trial: open the second flight without closing the station, once touching nothing for 10 s and once clicking as
  usual, then read `gui-stall`: time near the length = drawing or QML, near zero = Windows or the graphics driver; `inputAgoMs` under the length = a click.
- `tools/test_day/failsafe.py` named an arming flag wrongly: this controller is a custom Betaflight 4.5.4 («SyneVyr», 27 flags instead of 26). Bit 26 is the ARM
  switch; bit 25 is always set while disarmed, unknown, and does NOT keep the motors from starting. Never count on it. REPAIRED: the last flag is the ARM switch, a flag it does not know is
  «невідомий прапорець 25».
- SC in the middle = the controller gets 1500 on channel 6 and ANGLE (1700–2100) is off. To be decided before the flight.
- Windows of the test mode at 13:01 vanished once by themselves; not repeated in three tries, perhaps a person's mouse.
A separate audit of the radio connection (code only): `radio-audit.md` in the notes folder of the sessions; its worst find: swapped sticks are not noticed,
because `rc_readback` accepts the four sticks in any order.

Swapped sticks are told now (`stick_axes.py`, `control-fc.md`); only simulated. ON THE REAL RADIO, disarmed, no propellers, to check: the right order, each stick
moved for 6 s alone, then two together = no line; roll and yaw swapped on a COPY of the model, each moved for 6–10 s = «крен і рискання переплутані»; the right
model again, roll moved = the line goes.

CRASH of rc4 on the second PC (2026-12-28, 15:33, about 32 s after its first start there, no drone): `python311.dll+0x311ca`, access violation. CAUSE FOUND:
- `decode_probe` (once per version and PC, 20 s after the start, no video playing) gives up after 12 s and drops its `LowLatencyPlayer`. On a slow PC the
  decoder's thread was still busy and held the last reference, so the Python side of the player died in that thread while the screen's thread was just
  delivering its last signal (`_ended`): PySide asks an object that is not there (NULL), `PyObject_GetAttrString` reads address 8.
- Reproduced here with the real player and the real probe, with the trial's own python311.dll at exactly that address (2 of 2 runs), 3.11.18 4 of 4, the probe 3 of 3;
  after the repair 0 crashes in all of them. That it was the probe in the crashed run itself is concluded from the times and the address: there is no dump.
- IN EVERY RELEASE SINCE 2.0.44, not only in the trial: a slow PC, the first starts of a new version, no camera video at that moment. The players of the
  screens are made by QML and end another way.
- Repaired: `main_thread_gc.freed_on_screen` (the player dies on the screen's thread only). A new QObject that Python makes and its own threads hold needs it too.
- Beside it, the same kind: a camera search whose result came before its QThread had ended was destroyed running («QThread: Destroyed while thread is still
  running», the station ends). Reproduced only with a loaded lock, never seen at the owner's; held now until it has ended.
- A crash report has a `trail` now: the threads that came and went and the messages of the last seconds (`crash-reports/trail.log`). Threads made by
  `gui_offload.spawn` have no name in it.
- The screen stood 5.2 s and 1.4 s in `Thread.start()` (licences, the trial's driver): `gui_offload.spawn` now.
- The station's own errors never reached the flight recorder and its chart (`write` passed `kind` twice, the error was swallowed): no «Помилка станції» in
  a flight before this says nothing. Repaired.
- NOT CHECKED: the repaired station on that slow PC itself.

THE STATION COULD STOP FOR GOOD (2026-12-29, found while the hanging tests were studied; never seen in a flight). A Qt object with a child of its own connected
to its own method (`QTimer(self)`) that ends in a worker while the screen's thread is in `connect`: each waits for the other's lock, all Python stands, the control too.
- The station's own objects of this shape are guarded or live as long as the station. The hole was the watching threads: the frame of the screen they looked at
  kept its variables alive, and those ended in the watching thread. Repaired: `main_thread_gc.stacks`, the only way to ask where another thread stands.
- Windows, Python 3.11.9, the watcher in a tight loop, an object of this shape made again and again: `gui_stall` before 2 of 2 stopped, after 0 of 2;
  `gui_offload` before 2 of 2, after 0 of 2; no object ended in a worker after. `crash_report` did not stop before either, by luck: it also held its own frame, a cycle
  that only the screen's collector ends (without its own frame 2 of 2 stopped).
- With the station's real pace (a look every 50 ms, only while the screen is late) it never stopped in the trial: a rare thing, not measured how rare.
- The frames looked at are held until the screen goes on: a long stall is read ever more rarely (`LOOKS_EACH`), and at the end `main_thread_gc.close()` lets
  them go before the Qt application ends.
- A new class of this shape used outside the start of the station fails `test_main_thread_gc.py`; the test says what to do.

The radio package, second part (#1008; F, G and more; `control-fc.md`, «A NEW RADIO»); only simulated. ON THE REAL RADIO, disarmed, no propellers, to check:
- the radio with USB-VCP not on LUA: «Пульт» says it is connected but not set up yet; set to LUA with the window open = read within about 10 s;
- the script deleted from the card, the radio as a drive with «Інструкції» open: written by itself; the radio unplugged: the tick stays with the words
  «на пульті, який ви підключали як флешку»; the file on the card is whole after unplugging without «eject»;
- a gamepad and the radio without the script together: the radio's problem is shown; the radio and a USB flight controller (or a second radio) together:
  the port that is read is named, the sticks go on evenly;
- ARM on before «▶» (motors cannot start, by the owner only): the words «вимкніть ARM на пульті».

J, both ways to the camera measured at once (2026-12-28, 15:59–16:19; PC on Wi-Fi 5 GHz, camera on the cable; echo packets of 1200 bytes, about 3 Mbit/s each way,
no flight, no radio): direct 191 of 378469 not answered within 1 s, tunnel 198 of 378058, nearly all in the same 40 s on both. The tunnel's own counters show that those
answers did reach the PC: late or lost inside the PC, not on the way (for the direct way there is no such counter). The PC was busy with tests then: likely, not
proven. So the tunnel lost practically nothing with an EVEN flow; real video goes in bursts, so J stays unexplained. NEXT: a flight on the bench through the
tunnel with the counters of #1010. The camera meanwhile: 57–58 °C, processor 47 %; signing in after a restart worked.
A trial cannot use the tunnel of PC 1: its hub is of the installed 2.1.53. It is not set up again, the installed station needs it.

TRIAL 2.1.54-rc5 (2026-12-28) = main b580fc08 + only the firmware pin (Uhiles 2.1.54-rc2, no flashing; the agent is the same, md5 3d478109); run 52374553575,
sha256 of the exe 7b4ffd8f…524c, in `trial-2.1.54-rc1\app-rc5` on PC 1. On the drone: the next block. Without the drone, own empty data, only the DELL touched, rc4 running beside it:
- Defender: the folder clean, nothing taken away in four runs of at most 2 min (the last left standing a few minutes). One day's answer, no promise.
- Four starts, the test mode answers in 6–7 s; station, its page «Пульт», OSD, flights, hotkeys, what's new, instructions, account, devices, «Обладнання» open and
  close by `escape`; theme there and back; closes in 0.7–1.2 s, code 0; no stall report.
- FOUND: closing the window in «Налаштування екрана» asked «Мотори увімкнено…» with no drone: it read that page's sample numbers. Old, not in rc5; repaired in #1029.
- NOT CHECKED: the wheel in «Обладнання» (#1020: without a drone everything fits, nothing to scroll); everything with a camera, a radio, a second PC.

RC5 ON THE DRONE (2026-12-28, 22:34–23:07; E3822A with the thermal camera, Uhiles 2.1.54-rc2, local network, no propellers, never armed). About half of the plan:
the owner went to sleep, the rest is «NEXT TIME» below.
- Measured, PASS: #1020, the camera's power off for 48 s while recording: picture back 57 s after it went, the recording did not stop, files 652.2 and 652.3 s, both
  readable; the same moment in both within 0.02–0.12 s before and after the cut. The thermal file keeps a hole of 61 s, the main file fills it.
- Measured, PASS: roll, pitch, yaw, throttle, each alone, on channels 1–4 of the controller, 989–2012; ARM's channel 989 all the time. Commands: age at the station
  median 32 ms, one maximum 282 ms (over 200 ms is not sent; not looked at why).
- #1020, the wheel in «Обладнання»: ONLY IN PART. A small window, 9 s, «Камера» FOLDED: down to the end and back, only 31 px to scroll, no jump. The fault was with
  «Камера» unfolded: still not looked at on the station.
- Start against end (`collect.py`): every camera check good both times; chip 32 → 63 °C, camera processor 49 → 76 %, agent 1.3 → 3.2 % (at the start no video was
  asked for). The only camera setting that differs is the video being sent.
- Not explained: two holes of 1.2 s in the thermal file (at 186 and 200 s; a guess: the thermal camera's own calibration); two screen stops of 304 and 433 ms at opening the
  flight; 15 fps on «Авто 1» at about 0.3 Mbit/s, not looked at why.
- J, the DIRECT way, lost packets too, so it is not only the tunnel; and with the controls OFF, so not only the controls. Flight 1 (24 min): 22:41:49 (4.6 %, controls
  «off» in that second), 22:42:03 (3.3 %), 22:48:28 (1 packet), 23:00:13 (0.9 %, the radio's cable was out). Flight 2, controls off, counters once a second, 4 min of the planned 15:
  23:03:23 (3 packets in a row, gap 222 ms), 23:04:26 (2, gap 96 ms). In those 4 min the camera's network card sent 42025 packets with 0 errors and 0 drops,
  `SndbufErrors` 0: no sign of a loss in the camera. Left: the way (PC on Wi-Fi) or the PC (69–70 % busy in both seconds, but 98.7 % at others without a loss). NOT proven.
- Current sensor, settings only read: source ADC, scale 104, offset −500, voltage source 2; 12.4–14.0 A with the motors off (21 readings). By the controller's own
  formula that is about 135 mV standing on its input at rest (1 mV is about 0.1 A): the false part comes in there, not from the station. Wire, sensor or the
  controller's input: not told apart.
- `tools/test_day/failsafe.py` and any other question to the controller past the station make the station say «Дані польотника втрачено»: not a fault.
What was left here was done on 2026-12-30: «RC6 ON THE DRONE».

WITH THE VIRTUAL CAMERA, NO DRONE (2026-12-28, night). The station from the SOURCE of main, not the built rc5; the camera in this PC's Linux, so no Wi-Fi and no real
camera: it judges the station and the PC, nothing else.
- The wheel in «Обладнання», «Камера» unfolded, PASS: 108 notches over 0–772 px without a step back; the same with the list's height changed on purpose under the wheel.
  FOUND, small: standing at the very END, when a refresh leaves the list a few px shorter, it stays about 270 px higher until the next notch (`HardwarePanel.qml`,
  `lookY`: the kept place is given back only when the list is at least as long as before; it should go to the nearer of the two). Seen only with the made-up height.
  REPAIRED in #1040 and #1044 (the list's own pull to the end is no longer taken for the pilot's place).
- The screen stops of 0.3–0.4 s, EXPLAINED: the station's own work on the screen's thread when a flight opens or closes. Opening 225–266 ms, leaving 219–427 ms (6 of 8
  over 300 ms, the PC busy), in `devices.setActive` / `clearActive` → `changed` + `streamsChanged`; the 304 ms on the drone stood in the same `setActive`. A quiet flight:
  no gap over 48 ms in 5 s. REPAIRED in #1041 (the same work was done twice): opening 153–255 → 99–127 ms, leaving 168–197 → 65–95 ms, the PC partly busy.
  Left: single stops after the opening (Qt draws the page; the flight controller's first data in `telemetry_fields.update`, up to 0.5 s).
- The link stands and then gives everything at once (three recordings: 7.8, 7.7 and 4.2 s): the main file is whole and as long as the real time, 0 broken pictures, times
  never go back, the stop is one hole in it. Picture back within 2–4 s. Camera 2's file, 7.7 s: in step after it (28.78 against 28.79 s), a hole of 7.7 s, then about 175
  pictures squeezed into 0.6 s; 4.2 s: no hole at all. For camera 2's two files the test first put its packets in order, see the next line.
- FOUND: camera 2's FILE cannot take packets out of order (`camera_thermal.Depacketizer`): one of them throws away everything up to the next key frame. The virtual camera
  swaps them all the time (a known thing of it, `video.md`) and the file got 2 pictures in 30 s, none in 12 s; put in order first: 706 and 620 pictures, about 25 a second.
  The main video has such an ordering (`video_fec.FecReceiver`), camera 2 has not. A lost packet does the same, up to 1 s. On the drone the file was nearly whole; its two
  holes of 1.2 s may be this, not proven. REPAIRED in #1037, the same virtual camera, 15 s of recording with over 350 packets out of order: before 0 pictures and no file, after 369 (15.0 s).
- Does the PC lose packets by itself: NO in 26 s quiet and 26 s with 9 busy processes: about 11 700 and 11 600 packets sent, 0 % lost, Windows' own UDP errors 0. So the losses
  of J point to the way (Wi-Fi) more than to the PC; not proven, the PC's cable at the drone would tell.
- FOUND, small: when another program holds the video's port (5600; here another test station), the station still shows video but without its receiver: the loss counters
  stand at 0 and broken pictures are not hidden, and it says nothing. `push_video.free_port` asks only the station's own list.
  REPAIRED in #1039: a new camera gets the next free pair (5602 held: 5604, nothing to the other program; before: 5602 and the video went there). A port already kept
  for a camera stays, and the flight's journal says so (`video-port`). A program that takes the port during a flight still takes the picture without a word.
  On the real camera: «RC6 ON THE DRONE»; #1039 is still not seen there.
- To repeat it with camera 2, three traps: a second station on this PC may hold 5600 (give the camera its own port in `connections.json`); the recording of camera 2 is off by
  default (`dvr/second`); the virtual camera passes the control frames on from 127.0.0.1, so the agent «follows» the video to the camera itself and
  every picture ends after a second: `CameraAgent._follow_port` was made to give 0 in the test. A flight under `SHORT_FLIGHT_S` keeps no journal. Power-cycle the camera between
  runs: a killed station stays its pilot.
Not possible at home with this trial: a link that stands over 5 s and then gives everything at once; #1021 and J through the tunnel (PC 1's hub is of the installed station).

TRIAL 2.1.54-rc6 (2026-12-29) = main 5c1fad8b + only the firmware pin (Uhiles 2.1.54-rc2, as on the drone, no flashing); run 52516194087; branch trial/2.1.54-rc6 is never
merged. The full Windows run of that main, 52516149364: green. On the drone on 2026-12-30: «RC6 ON THE DRONE» below.
- Without a drone, own empty data, only the DELL touched, PASS: Defender on the build machine and here; four starts, the three timed ones 4.2–4.4 s to the first answer;
  13 windows open and close by `escape`; theme there and back; closing in the screen setup no longer asks about motors (#1029); closes in 0.8–0.9 s, code 0; no stall report.
  Seen, not looked into: with empty data and no devices the home page says «Нові паролі камер ще не в копії даних».
- The four repairs TOGETHER, the station from the SOURCE of the same code (not the built rc6), the virtual camera, the PC busy with another session's tests:
  - #1041, four rounds: opening 91–117 ms, leaving 106–145 ms, but the FIRST leaving 453 ms (a stop of 480 ms; one time, not looked at why). So leaving was slower than the
    65–95 ms measured for the repair alone. The double click on «Політ» was not tried.
  - #1039, PASS: 5600 held by another program: the camera got 5602, the other program 0 packets, the receiver works (its counters go).
  - #1040, #1044, PASS: «Камера» unfolded, 0–781 and 0–652 px, no step back; standing at the very end for 8 s, the list does not move.
  - #1037, PASS: a file of 491 pictures in 20.1 s, the longest hole 0.6 s; the main file beside it 606 pictures, 20.2 s.
    In a 12 s capture the packets came out of their order at 678 places and left the queue in order at all of them.
- The BUILT rc6, own empty data, on the main monitor (moved by its own `windowScreen`), the virtual camera running and 5600 held by another program:
  - the four repairs are NOT CHECKED on the built program. The trial refuses every step on the way, and rightly: an address by hand (`devicesManual`), adding a camera, starting a
    flight, recording; «Обладнання» opens only in a flight. The search does not find the virtual camera: the station leaves WSL's adapter out of it.
  - What was measured instead, by a question to the window every 2 ms: the screen setup, which is not a flight (no camera, no video), opens with a stop of 48–59 ms
    and is left with 51–59 ms (3 and 4 times); 15 windows open and close, the longest stop 195 ms («Станція» on the page of OSD), 153 ms (its page of streams), the rest up to 103 ms.
- A TRAP OF THE VIRTUAL CAMERA, not a fault of the station: in some starts camera 2 has no file at all, with 25 pictures a second in the window's figures and no word why. The virtual
  camera makes 25 out of its clip's 30 by leaving out every sixth picture (`Camera._second_outgoing`), and the clip has a key frame every 30: in one phase of six ALL key
  frames are left out, and a file begins only at one. Measured, its USB taken out and put back 9 times:
  4 times no key picture came in 5 s and there was no file, 5 times 5 came and there was one. No file = start the station again before looking for a fault; to repair in the virtual camera.

RC6 ON THE DRONE (2026-12-30, 09:59–11:21; E3822A with the thermal camera, Uhiles 2.1.54-rc2, the drone's own Wi-Fi, no propellers, no fan). The journals and the black
box of three flights, a question to the window for its stops, the counters of the camera and of the PC once a second. No serious fault.
- I (#1009), PASS: one ARM by the owner's hand. The recorder: on for 0.44 s; the journal has both lines, on and off («близько 0,5 с»). One time only.
- J direct, controls OFF, 10:03:42–10:20:19: about 34 600 video packets, 0 lost; to the end of that flight (47 min) no loss either. Controls ON, 10:52:27–11:08:32: about
  34 500, 0 lost; age of the controls median 13, p99 20, longest 22 ms. Network and UDP errors 0 on both sides. The losses of 2026-12-28 did not come back, so their
  cause stays UNKNOWN: the PC was on Wi-Fi both times and was never tried on a cable.
- #1037, PASS as far as seen: recording of both cameras, 72.43 and 72.37 s, both decode whole, no holes, times never go back. Whether packets came out of order here was not counted.
- The double click on «Політ», PASS: one flight.
- #1040, #1044, PASS: «Камера» unfolded, 0–359 px, no step back, stands at the end for 8 s. FOUND, small: 6 of 55 notches sent by command did not move the list, 4 of
  them the first after turning round at an end; not looked at why, not tried with a real wheel.
  Later, virtual camera: Windows' own wheel messages 49 of 49 moved it, commands alone 49 of 49; only a notch right after switching between the two was lost, probably
  because a command's time runs ahead of the clock and Qt drops an event that is not later than the last. The 6 of the drone are not explained; no sign of it with a real wheel.
- #1041, NOT clearly better on the real drone: opening 111–163 ms (two or three stops in a row), leaving 231 and 268 ms (219–427 before the repair, with another camera and
  load). Nothing reached 300 ms.
- FOUND, small: with a flight open the screen stands 70–206 ms about every 5 minutes, always at second 55 (10:05:55, 10:10:55 … 11:10:55); no video lost.
  CAUSE: the look at the camera every 5 minutes (`camera_prepare._wg_done`; repeated while the pass is not in the cloud) wrote the same record twice and each time told
  the whole screen. Virtual camera, the look made every 5 s, 6 looks each: the window stood 43–61 ms at every look before, 0 after, also when only
  the time of the look (`peers.at`, a station with its own tunnel) changes. A real change still costs one stop (102 ms). Not checked on the drone yet. In a group of
  several PCs the other PC heard of every look too (about every 30 minutes, every 5 while the cloud is not ready): since 2026-12-31 it keeps the time of the look and
  tells nobody (`devices._only_looked_at`). Checked by tests only, not on two PCs yet.
- CI 2026-12-31 (PR 1049), chaos a1 red once: «3 control frames before the flight screen», while the station itself had counted 0. The check took the moment of the flight screen
  from the status file with 0.5 s of slack; now the station writes the moment itself (`flownAt`) and there is no slack. That it was only late to say so is likely, not proven
  for that run: a1 and a3 now print how late.
- `collect.py` start against end: every camera check good both times, chip 42 → 62 °C (66 at most), camera processor 44.5 → 56.1 %, agent 1.2 → 1.4 %. The only camera
  setting that differs is where the video goes. Still 15 fps on «Авто 1» at about 0.31 Mbit/s.
- NOT CHECKED: #1039 on a real camera (it needs the camera removed from the station and added again); the PC on a cable; anything through the tunnel; the sensor's wire (hidden).

TWO PCS, PART 1, 2.1.54-rc7 (2026-12-31, 09:46–10:16; rc7 = main d5c4336e + the firmware pin, run 52924461897, never merged). The second PC (slow, Windows 11) with rc7, over SSH;
the group's server = the INSTALLED 2.1.53 on PC 1; the cloud as deployed (2.1.53's Worker); E3822A, Uhiles 2.1.54-rc2, home Wi-Fi. No flight, no radio, no ARM. No fault in the controls seen, but they were not tried.
- The same 2424 files on both PCs, Defender on. Joining the group with a COPY of data signed in on 2026-12-28: 7 of 7 came to the second restart, no password, nothing pressed.
  The group's camera on the home screen was looked at in 2 of them and was there; four were ended by force just after the restart, one was not looked at. The PC had its tunnel address already, so the FIRST getting of an address was seen only with rc6 the same morning (26 s after the server's station was started).
  Server's station off for the first 35 s: the second PC waits and joins by itself (once; the words «Чекаємо на її ПК-сервер» were seen with rc6 only).
- FAULT, repaired in #1052: the station crashes while it closes at the SECOND of the two restarts of a join: 5 of 7 (the first restart 0 of 7). Qt6Core.dll 6.8.3, 0xc0000409, offset 0x267a8, data 7
  (what Qt's abort gives). The new process was there each time (watched further in 2 of the 5: it goes on), so the pilot hardly sees it; the crash reports of the station do not show it, only Windows' own log.
  The process that crashes was told to restart 1–2 s after its window was there and lived 13–15 s. Cause: a running QThread destroyed at the end
  (`main.still_working` did not ask `MavlinkWorker` and `camera_audio`; which of the two it was here, nobody saw). rc8 = rc7 + the first commit of #1052, 2026-12-31 10:24–10:33, the same joins: 0 of 5,
  10 restarts without a crash. Its second commit (the process ends by `TerminateProcess`: `os._exit` could hang while a sound output opens) was made after rc8; in a built program with rc9, below. Not the crash of rc4 (#1014: python311.dll, 0xc0000005).
- The camera's window open on both PCs, live data on both; PC 1's station (rc7, no account) closed: the same agent (its pid), the second PC goes on. Once. `collect.py` «two-pcs-rc7»: all good, 65–68 °C,
  camera processor 59 %, agent 1.5 %. No station for 15 min: the camera restarts by itself (`uhguard`), as designed.
- Screen stops of 1 s and more on the second PC while joining: no report in the 3 joins that ran on after the restart; rc6 had two, 1.76 s (`group_runtime._start_join`) and 1.94 s (`connections_runtime._auto_setup`), both in a
  thread's start. Shorter ones were not looked at.
- FAULT, repaired in #1050 after rc7 was built, not seen on a PC yet: after «Пізніше», Esc or a click beside the welcome window nothing on the home screen leads to «У мене вже є акаунт»: the list of accounts has only
  «＋ Додати акаунт», which makes a NEW one (`FirstRunWizard.qml`, `addMode`). Starting the station again brings the window back. The owner met it.
- On the virtual camera, from the SOURCE of the same main (e2e step 12п, CI run 52922967159, green), not on the drone: a second station only reads; the handover within a tick, the controls never stop;
  no taking while the pilot talks; after 10 s of silence (20 s since) the first one takes them back; the same agent all along.
- NOT CHECKED: the clean first sign-in on a PC without an account (nobody typed the password); a flight on two PCs, the reader's data, the handover, back, and the takeover on the drone
  (the trial refuses these buttons by command, rightly); #1048 (no stop every 5 minutes) and #1049 (the other PC's look) in a flight; the repair #1014: with rc6 the decoder's check was quick
  (17 ms), so the slow way that crashed rc4 was not taken; a PC that is new to the group; PC 1's own station as a rc7 server.
- To repeat: a station cannot be closed over SSH, so it is ended by force and the next start says «abnormal exit»: not a fault. A trial's welcome window is only there with empty data.

TWO PCS, PART 1, 2.1.54-rc9 (2026-12-31, 10:50–11:40; rc9 = main 817faa95 (#1050, #1051, #1052 in it) + the firmware pin, run 52934780446, never merged). The same two PCs, server and camera; no flight, no ARM.
- The full Windows suite of 817faa95 is green. The second PC: 2424 files the same. PC 1, clean data: Defender finds nothing, 13 windows open and close, closed at 0, 0.3, 1.2 and 2.5 s after its window: code 0 each time.
- #1052 in a built program: 3 joins with the signed-in copy, 6 restarts, 0 crashes in Windows' log, the old process gone within 0.5 s.
- #1050 on a PC: the owner signed in by «У мене вже є акаунт» on clean data. The station restarted by itself, 0 crashes; the group came with the account. «Сервер групи не відповідає» at first, because the server's station on PC 1
  was not running; started again, and the camera was on the home screen within about a minute. Why PC 1's station had ended is not known: no crash in Windows' log, no report. The camera's window on the second PC: live data.
- PC 1's installed 2.1.53 restarted by itself 13 s after its start and the old process stayed in memory (no window, about 1 GB, no ports): 2.1.53 has none of #1052. Whether it is the same hang nobody proved.
- NOT CHECKED: a used e-mail and a free one in the built program (#1051, only tests); a flight on two PCs, the handover, back and the takeover on the drone (the trial refuses them by command; the owner's hand);
  #1048 and #1049 in a flight; the slow way of #1014; a PC new to the group; PC 1's own station as a server with the new version.

TWO PCS, 2.1.54-rc10, WITHOUT A DRONE (2026-12-31, afternoon; rc10 = main 5a320c6d (#1055–#1061 in it) + the firmware pin (Uhiles 2.1.54-rc2), run 52981460385, never merged).
The same two PCs, the installed station of PC 1 as the group's server. The drone was off: no camera, no flight, no controls.
- main after #1060 and after #1061: every run green, the full Windows suite too. The second PC: 2424 files the same. PC 1: Defender finds nothing.
- PC 1, clean data: 15 windows and the theme good, starts 8.4–10.4 s, closes in 0.8–1.1 s, code 0. The second PC, signed-in data: all windows good, code 0, the group's camera is there with the
  window; the window after 12.3 s at the median (rc9: 12.4; one start over SSH 17.3, a fault by the check's limit: that PC is slow, not rc10).
- Restarts of a join: 5 joins, 14 restarts, 0 crashes, the old process gone within 0.6 s. A join from old data now restarts THREE times (about +20, +75, +90 s), then quiet for 40 s. NOT new in rc10: rc9 on
  the same data does the same. What is newer in the cloud, in the group and in the account comes in portions, each with its own restart. Data that are up to date: no restart. Fewer restarts = an idea for later.
- FOUND, small, once each on PC 1, not repeated: the screen stood 3.2 s soon after a start (`write_text_atomic` read the file it had just written, for its copy, on the screen's thread) and 0.9 s at opening
  «Польоти». 169 changes of the theme afterwards: 205 ms at most. A repair for later: take the text it has instead of reading the file.
- The check `start` said «the window did not close» on clean data: the check's own fault (the first-run wizard opened over it), repaired with these notes. The check `handover` knows both times now, 10 and 30 s.
- rc10 is the first trial whose camera agent is not the one of the firmware on E3822A: the station puts its own there at the first connection. NOT CHECKED yet. An installed 2.1.53 that opens a flight on that camera puts
  the old agent back: during the check both PCs run rc10, and PC 1's installed station is only the group's server.
- NOT CHECKED, needs the drone and the owner's hand: a flight on both PCs, the handover and back (also without a radio on one PC, #1056), the takeover after 10 s of silence and after 30 s without commands
  (#1061), the radio's pause and the switches at a handover (#1060), what a reader is told (#1055); a used and a free e-mail (#1051). Not on the real cloud: #1059, two new steps of the release workflow.

TWO PCS, 2.1.54-rc11, WITHOUT A DRONE (2027-01-01, night; rc11 = main 6be77ec7 (#1070, #1076 in it) + the firmware pin (Uhiles 2.1.54-rc2, as on E3822A, no flashing), run 53041278372, branch never
merged; sha256 of the exe 7eb2ae52…724f). Only a start and a look: no drone, no flight, no radio.
- PC 2: 2424 files compared, started on a copy of rc10's data, signed in, no crash. Its real screen: 1536 points of 1920, so the scale is 1.25 as planned (#1064), the home screen is whole.
- PC 1: the first start failed, «QML root object failed to load»: Windows could not load `qtquickcontrols2basicstyleimplplugin.dll`, «The filename or extension is too long». The folder's fault (its path was 252
  characters long, in the notes folder), not the program's: the same files in `Desktop\FPV-Uhyliant\trial-2.1.54-rc11` start well. Keep a trial in a short folder.
- PC 1 is to have rc11 too (owner, 2027-01-01). Beside the installed 2.1.53 a trial has no group network, and no MAVLink while the installed one is open (it holds UDP 127.0.0.1:14550). Never «Спробувати ще» or
  «Налаштувати WireGuard» in it. The mixed pair 2.1.53 + 2.1.54 on the real drone is therefore NOT planned: tests and the virtual camera only.
- Seen on PC 1: «Камера проходить перевірку» on the home screen when the camera is simply not reached, or the group network is missing: the words do not name the real reason. Not repaired.
- NOT EXPLAINED: rc10 on PC 1 was gone at about 17:09:47 on 2026-12-31 without a crash event in Windows.
- Flaky under load, once each: `test_record_composite_qml.py::test_the_target_zoom_shows_its_picture_and_label_on_the_screen_and_in_the_recording` (hung), `test_push_listener_qt.py`.
- NOT CHECKED: everything that needs the drone (the list of rc10 above, with 20 s in both cases of a takeover in place of 10 and 30), the new agent on a real camera, the trial's own keys on a real camera (#1076), #1070 on two real PCs.

ASK THE NEXT DRONE CHECK, new since rc4 (the local network part: done, above; left is the camera through the tunnel):
- #1020: a link stall over 5 s while recording
  (simulated: those pictures of camera 2 are squeezed into a flash, worse than before; confirmed = repair in 2.1.55). Leftovers: `video-recording.md`.
- #1021: temperature, processor, Starlink, heading and position after a return through the tunnel; how soon the picture is back; no false «Дрон не слухає пульт».
- #1024, #1026: frame names, only by tests so far. Camera 2 with a doubled first packet and a stalled thread may be one frame off until its stream restarts.
- #1010: the counters of lost video on a flight on the bench through the tunnel (J).
- NOT in this check (owner, 2026-12-28): arming flag 25 over USB and the mode of the switch SC; both stay before the first flight, as in the roadmap.
- #1008, #1016, #1023, the radio: the ten points in `control-fc.md`, first on a radio that is not flown or on a test card.

CI, main red on 2026-12-28 (first full Windows run after #1008, #1012, #1014, #1016): only `test_a_stall_just_over_the_limit_…`, a fault of the test, not of the
station: Windows counts processor time in ticks of 15.6 ms, so 0.31 s of it can pass in 0.298 s. Repaired in #1017.
FAILED ONCE by timing, cause not looked for; again = a real investigation: `test_the_station_that_quits_in_the_air_switches_the_real_agent_off[False]`,
`test_closing_the_station_does_not_wait_for_a_long_join_the_next_start_does_it`.
Main red at 8426d210 (run 52363643743): two `test_wireguard_hub.py::test_powershell_scripts_parse`, each PowerShell start over its 60 s; here the same call takes
0.3 s, that whole shard was twice as slow as usual, and the next run was green with the same code. A slow runner, not the station.
`test_group_worker.mjs:108` (403 for 200, run 52366419359): a real fault of the cloud, one group code in 1024 (its own first letters «UH», typed without the
prefix); the station always sends the prefix. Repaired in #1028, works in the cloud from its next deployment.
NOT EXPLAINED, FAILED ONCE (#1028, linux 2/3, run job 161982196401): 10 of the 17 tests of `test_agent_take.py`, mostly the first ones: the real agent, alive, gave no
status answer within 0.5 s, for about 70 s of the run; #1028 does not touch the agent, five other runs of that hour were green. Tried here in Linux: 10 runs of 8
of these tests on one processor with 0, 1, 4 and 10 busy loops beside: all passed, so a busy processor alone is not it. Nothing in the agent's main loop was found
that waits so long (read once, not proven). Again = a real investigation, first with the agent's stderr and the time of its answer in the failure text.

CURRENT SENSOR OF E3822A (flight records of 2026-12-22…28, read 2026-12-28): the reading is FALSE, on some days grossly. Motors off, medians by day: 2–3 A,
7–8 A (12-22), 5 A and 12 A (12-23), 1,8–2,5 A (12-23 evening to 12-26), 13 A falling to 6,7 A within one flight (12-28).
- Not a real load: at 12,3 A the pack lost 0,31 V in 178 min, at 2,3 A 0,35 V in 165 min, much the same place of the curve; 12 A at 49 V would be about 590 W.
- Not the station: the controller's own mAh, summed by it, agrees with its current in the flights where mAh was not reset.
- Armed at idle (8 readings of 12-26) 1,7–2,4 A, the same as disarmed: a weak sign that it does not feel the motors at all. Whether 2 A is true: unknown.
- The zero moves, so one new offset in the controller would not hold. SUPPOSED: a loose or absent sensor wire, or a wrong input; not looked at.
- What it touches here: the OSD's current and «спожито». «Скільки ще летіти» goes by the voltage on this controller, because MSP brings no percent
  (`flight_time_left.py`); a controller that gives a percent AND such a sensor would get a wrong time: not repaired, no warning about it.
- Its settings are read («RC5 ON THE DRONE» above). The wire is hidden. OWNER, 2026-12-30: leave it alone, do not look further, do not ask; not a condition of the first
  flight. Current and mAh are not to be trusted.

ARMING FLAG 25: searched 2026-12-28, no public trace of the build «SyneVyr» or of a flag put before ARM_SWITCH. Only the controller can name it: `status` in
Betaflight's CLI prints the names from the firmware itself. By the owner on USB, no battery; leaving the CLI restarts the controller; nothing is saved.

STILL NOT CHECKED: A (after a camera update) only at the next update of the camera; a PC whose memory runs out; what is left of two PCs (above); Starlink and any remote link.
