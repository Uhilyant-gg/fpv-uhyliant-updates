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
