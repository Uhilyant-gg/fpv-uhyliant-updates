# Misc: PC power, code cleanup, ideas not wanted, stalls

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- PC STAYS ON IN FLIGHT (owner 2026-12-10; version 2.1.10; NOT verified on a real sleep/Windows Update restart):
  pc_power.PcPowerRuntime («pcPower», Main.qml pcHoldActive = connected && !setupMode): keep_awake.PowerHold = ONE
  shared SetThreadExecutionState holder, reference-counted by name (broadcast = system only, flight = system + display),
  every call from its own «power-hold» thread; ShutdownBlockReasonCreate «Іде політ» on the main window + a native
  filter (installed only while flying) answering WM_QUERYENDSESSION with FALSE. A FORCED restart cannot be refused;
  active hours / pausing updates need admin (HKLM) → not built; power plan (battery, lid) untouched. Restart pending
  (HKLM …WindowsUpdate\Auto Update\RebootRequired, CBS\RebootPending, read every 60 s) → home banner
  «homeRestartPending». «Обладнання» → «ПК» line. Recorder events pc-hold/pc-release/pc-restart-refused/pc-ending/
  pc-restart-pending. Test day: `powercfg /requests` during a flight, display stays on past its timeout.
- CODE CLEANUP (owner 2026-12-08 «все приймаю» to the 10 audit points; NOT released): merged #436 (CI no longer runs
  the tests twice; unused files/zeroconf gone), #438 (package slimming, tools/slim_package.py: 667 → 398 MB on a copy of
  2.0.65; check map/video/recording/broadcast after the next release), #439 (old release scripts, manual Hardware E2E
  workflow), #440 (4 flaky tests), and release tests running beside the build (proved only by the next release).
  scenario-ci + tools/hardware_simulator* stay: required check in the ruleset (the owner removes it there first).
  6) dead code #576 (−228 lines: 7 Python functions, the home screen's old readiness block, unused QML functions/
  signals), 7) one JSON store #577 (json_store: one lock per file for writes from threads; the last 9 stores moved to
  it, names/formats unchanged), 8) split #579 (14 popups out of Main.qml: 2270 → 1931 lines with #576; main() → 10
  functions) — all merged 2026-12-11, NOT released, no user-visible change. Left: Main.qml's flight page (other sessions
  work there); the DVR toast (`dvrRuntime` onStatusChanged) fixed 2026-12-15 (audit F9: now listens to `onChanged`); test_route_discovery
  test_each_camera_is_reported_the_moment_it_answers is flaky under load. 10) measure start-up, memory, CPU on
  the test day. Changelog line: «Програма стала приблизно на третину меншою, оновлення швидші.»
- SCREEN STALLS NAMED (2.1.1 on the owner's drone 2026-12-09: 70 stalls ≥100 ms an hour, up to 2.4 s, clustered;
  NOT released): gui_stall.py — a 50 ms beat on the screen's thread, a watcher samples its Python stack while the
  beat is ≥300 ms late → recorder event «gui-stall» (stack, heldMs = all Python held, gcMs, CPU per thread) and from
  1 s a crash report «stall» (≤20 a run). Cause not proven yet (shared note gui-freeze-watch.md: two kinds — GIL/
  process held, and the screen waiting at low CPU; 12-07 reports caught it in Thread.start). Next flight: read them.
  Тести 2.1.3 (NOT released): start 1.0 s (devices.noteSeen's UPDATE → its own writer thread, flushSeen), «Вийти»
  1.4 s (camera_features._close waited for a login's lock → _close_soon in a thread, sessions made after kept),
  route_discovery.system_routes 0.4–2.5 s (discoverOpenIPC plans its targets in the DiscoveryWorker).
  test_gui_stall_start_exit: each made 1 s slow and watched by StallWatch — old code 1.0 s stalls, now none.
- WHOLE-PYTHON STALLS ≈1 s (2.1.32–2.1.33 bench, 2026-12-17): «увесь Python стояв ≈1 с» at random moments (t=248, 317,
  469 s; once at t=1.5 together with the sound start — NOT caused by the sound: audio open/decode/psutil probed, none
  holds the GIL that long here), only in flights of the camera «Термал + звук». The watch could not see who held it;
  gui_stall.HolderDump (2.1.34, faulthandler.dump_traceback_later) was REMOVED (2026-12-17): it crashed the station
  12:23:27 (WER: python311.dll+0x259cc4 = traceback.c:1262, thread started by faulthandler.c — the watchdog reads every
  thread's stack without the GIL; a thread starting/ending meanwhile = access violation; reproduced on 3.11.18 3/3 in
  seconds, 3.15 survives; the «Not Responding» ≈80 s after was Windows writing a 2.4 GB full dump to
  %LOCALAPPDATA%\CrashDumps). fatal.log's «camera_audio.py 745 _take» was only where the screen stood, not the cause;
  crash reports now start with a line saying which thread died (crash_report.fatal_summary). Who holds the GIL: read
  «процесор: …» (per-thread CPU). Never use dump_traceback_later in the running station (test guards it). The 12:23
  stalls themselves: MainThread busy 0.4–1.3 s CPU (_state_look, _apply_ground, telemetry_fields.update) — open. Also: NoiseCleaner (numpy import ≈0.3 s)
  is made by the decoding thread, not on the screen at the flight's start.
- STATION CRASH OF 2.1.51 (owner's drone, 2026-12-24 19:09:45, python311.dll+0x259cf3), cause proven from the dump: a program that
  reads the screen (computer use, a screen reader, the touch keyboard…) asks Qt's window for its accessibility object
  (WM_GETOBJECT → qwindows.dll → UiaReturnRawElementProvider → CoCreateInstance); inside a sent message COM may not call out, so
  rpcrt4 raises 0x8001010d and handles it itself. faulthandler sees every exception first and, with all_threads=True, read the
  other threads' stacks without the GIL → a second fault → the end. One chance per run of the station (only the first query
  raises). Reproduced on 3.11 with a real Qt window and busy threads: 3 deaths of 4, with all_threads=False 0 of 4. Rule: in the running station
  faulthandler only with all_threads=False (test guards it). A report now has the dead thread's stack and the library+offset from
  Windows' own journal, not the other threads' stacks. Trap: ctypes catches the second fault («access violation» OSError),
  so a ctypes repro «survives» unless that text is counted.
- NOT wanted (owner, 2026-12-04, R2 Defense ideas; the wanted ones were done in 2.0.43): replay player, B/W
  mode, observer mode, push-to-talk.
- Herelink as an IP bridge (owner, 2026-12-04): LATER, the owner returns to it; recorded in
  docs/REMOTE_OPERATIONS_CONCEPT.md («Herelink as an IP bridge»). Two air units 1.1 (owner has them), one in
  the ground role; a new connection kind; check the HDMI streams and bandwidth on the units first.
- Raspberry Pi (owner, 2026-12-04): NOT now. Later the same way as cameras (option 1): one «Пристрої» list,
  the station tells a camera from a Pi by itself, installs our agent, checks what is attached.

## Old header rules replaced on 2026-12-15

- Read `DEVELOPMENT_GUIDE.md`, `PRODUCT_UX.md`, `DELIVERY_ROADMAP.md` and `docs/REMOTE_OPERATIONS_CONCEPT.md` before changing code.
- Checks before a PR: `ruff format src tools && ruff check src tools`, `cd src/app && python -m pytest -q -p no:cacheprovider .`,
  `python tools/project_doctor.py` (READY), and the QML smoke tests under xvfb.

## «Чи все готово?» on the home screen: removed (2026-12-20)

Owner decision (home screen audit 2.8): the block is gone for good. Removed: `HomeDashboard` (`backend.py`), `home_dashboard.py`,
`next_best_action.py`, `next_action_presentation.py`, `station_health.py`, `ControllerRuntime.evidence()`, the context name
`homeDashboard` and their tests. `device_health.py` / `unified_health.py` stay (the device cards use them).

The first-run acceptance contract no longer depends on it. `main.py` now writes the stages `launch`, `restore`, `discovery`,
`window-visible`, `devices` (no `health`, no `next-action`). `startup_acceptance.py` / `first_run_acceptance.py` accept when: all
stages are present and `ok`, the window is visible and appeared within 10 s (`windowElapsedMs`), the device list is shown (empty is
fine), no raw technical text (traceback, errno, …) in a failed stage, no manual configuration. The packaged check in
`.github/workflows/windows-first-run-acceptance.yml` checks the same (window visible, empty device list, network suppressed, no
technical message). The old «one primary action / recovery action» rules went with the block.

## Reliability fixes of the station audit 2.1.48 (2026-12-23, for 2.1.49)

Findings: `audit-2148-station.md` (S1-S18, P1-P5, L1-L18). What the code does now, and what is NOT done.

- **Update sources.** `updater_engine.SOURCES` = the releases repository only (page, then raw); this repository's old
  addresses are gone (its page still serves a stale 2.0.31).
- **Update and rollback (S1, S14, S15, L7).** `launcher.py`: a new version is given up after 45 s without a new start stage or
  120 s in all (monotonic clock), the program and its children are ended and WAITED for, the renames are tried for 20 s;
  «rollback wanted» is written first, so a power cut ends in the old version; `app/current` missing = the previous version is put
  back and it is not «failed». A folder that stays held: one message, tried again at the next start. `update_switch.py` (used by
  `update_helper.py`): «pending» is written BEFORE the renames, each rename tried 10 s, a folder in use leaves all as it was and
  the helper says so once; the package stays ready and is not downloaded again (`updater_engine.ready_on_disk`). The installed
  station changes its working folder to its data folder (`main.leave_program_folder`), so what it opens no longer holds
  `app/current`.
- **Local database (S2, S3).** `station_db.py`: `station.db` missing, empty or damaged = set aside as `station.db.damaged-<time>`
  (3 kept), the last good copy `station.db.good` (made at every healthy start) takes its place, one message on the home screen.
  The mark `station.db.unsynced` lives until the next cloud sync: `cloud_station.trusted_state` then forgets the sync's memory of
  this server's cameras, so the cloud's cameras come back and nothing is deleted on other PCs. The same when 2+ known cameras are
  all gone at once, and for a settings file that is missing or damaged (a damaged one is never sent).
  Limit: a pilot who deletes ALL (2+) cameras while offline gets them back at the next sync; deleting one by one online works.
- **Background jobs (S4-S6, S8, S9, S11).** `job_faults.note(job, error)`: black box event «job-fault» + `job-faults.log` in the
  data folder (same fault at most once a minute). Group sync / join, WireGuard set-up and every `gui_offload.Worker` job tell it;
  the MAVLink reader starts again by itself (2 s, doubled to 30 s).
- **Recording (V5, V6, S17).** `dvr_runtime.py`: the chosen folder, else the system video folder, else `…\FPV-Uhyliant\recordings`
  — at the start and when the disk fills or the file stops growing for 20 s while frames go in (new file opened first, the old one
  finished); one message. A flight stays ONE MP4 file (a power cut loses the whole record, as before);
  from 2026-12-24 it is written in parts of 60 s and joined into one file after the flight: `video.md`, «Record in parts». `flight_recorder`: a write error moves the record to `…\FPV-Uhyliant\black-box-spare\<flight>`
  and the summary window says so.
- **Screen thread (P1-P3).** `extra_windows._camera_data()` reads hand out the kept entry without copying (callers must not change
  it; `sure=True` gives a copy); camera 2 changes are told only when `windows`/`sources` really differ (and nothing else was told since); `devices.seenAll()` is one pass. A kept answer of `presence` was
  tried and REMOVED: the screen reads a changed value BEFORE any Python slot of the same signal runs, so a kept answer
  can never be forgotten in time — never cache a QML-read property and clear it from its own notify signal.
- **Small (S13, S16, L11, L13, L16).** `json_store`: readers take the file's lock, a refused replace/read is tried 4 more times;
  `startup_harness` and the logs never stop the start on a full disk; daily copies ignore copies «from the future»;
  `startup-stages.jsonl` (2 MB), `updater.log` (512 KB), `snapshot-*.fub` (20) and `staging/failed` are cleaned; reports are read
  in a thread at the start.
- **NOT done, with the reason.** P4 (`sys.setswitchinterval`): changes the timing of every thread, the control one too — a bench
  trial first. P5 (SQLite off the screen's thread): tried for the active camera, an existing test showed the ordering fault
  (archive / delete / cloud merge write the same flag); needs ONE writer queue for all of `devices.py` (size M). S7 (`fc_link.py`)
  is in another session's file. S10: decided with the direct tunnels. S12 (previous copy of settings files): a `.bak` would bring
  back files the station deleted on purpose (an account, keys) — needs a list of who deletes what. S18, L17, L18 and L1-L10,
  L12, L14, L15: not touched.
