# Station code audit 2.1.26 (2026-12-15)

Read-only audit of the station repo at 0e508f7 (2.1.26 + #653): `src/app` (Python + QML), `src/agent/uhagent.c`, `tools`,
`.github/workflows`. Six areas, each finding checked in the code (file:line); "plausible" = traced, not reproduced. Not
re-reported: what `firmware-audit-2026-12-15.md` and audit packs 1–2 fixed; the 2.1.26 hang with «Обладнання» + tracker
(own session). Camera firmware repo: separate session. Owner page: «Аудит коду 2.1.26» (так/ні per item; ids below = page ids).
★ = recommended. Effort S/M/L.

Overall: the core is solid — signed agent frames with rising seq, monotonic failsafe timers on the agent, one pilot decided
by the agent, signed updates + pinned firmware hashes, no `shell=True`, SSH without AutoAddPolicy, almost all network IO off
the GUI thread. The weak spots are edge paths: handover/arm/update gates that treat "unknown" as "ground", group-server
write endpoints without ownership checks, a few GUI-thread calls, and Windows' 15.6 ms timer tick.

## Owner decisions (2026-12-15)

- YES: everything except the four below — A1–A3, A5, A6, A9, A10, B2–B11, C1–C7, D1–D9, E1–E14, F1–F16 (incl. the
  not-★ ones: D5, D7, E5, E8, E10–E12, F7, F8, F11–F16).
- NO: **A4** (update/reboot gates stay as they are), **A7** (MAVLink release), **A8** (heavy preset keys in flight).
- **B1 — partial:** a member MAY replace/remove another camera's hub key, but NOT while that camera is in flight
  (refuse while another node holds the flight lock / camera maybe armed). No ownership check.
- **D6 — changed:** keep the «Пристрої» auto-search, but every 10 s (not 20 s; do not stop after a camera is found).
- F9: fix the DVR toast (listen to `onChanged`), closes the old open decision.

## A. Flight safety

- **A1 ★ high, M — handover ignores the new pilot's switches.** `camera_agent.py:3463-3489` (`_ready_to_steer`,
  `_claim_now`), `:3380-3386`; `src/agent/uhagent.c:2835-2841`. Accept/take only checks that the new controller sends fresh
  channels; ARM switch / throttle / mode are not compared to what the drone flies on. ARM low on the new controller =
  disarm in the air. Fix: refuse accept/take unless the ARM channel (from `fc_switches`) reads armed when the drone is armed
  and throttle/mode are within ~10 % of the pilot's last values (add last channels to the agent status); live "match" hint.
- **A2 ★ high, S — arm block lets go when arm state turns unknown.** `arm_block.py:174-178` (`armed is not False` →
  `holding = False`, channels pass through); `msp_runtime.py:226-227` (armed → None after 3 s without MSP_STATUS). Block
  reasons (link bad, video lost) are exactly when telemetry goes stale: switch up + held low → armed None → real high
  value goes out → may arm without video. Fix: while `holding`, keep holding on None; release only on known armed.
- **A3 ★ medium, S — arm block uses fixed channel 5.** `arm_block.py:15` `ARM_CHANNEL = 4`. Other AUX for ARM = no
  protection and channel 5 (maybe a mode) forced to 1000. Fix: ARM channel/range from `fc_switches`; unknown → block nothing,
  say so in «Обладнання».
- **A4 ★ medium-high, S–M — update/reflash/reboot gates treat "unknown" as ground.** `camera_prepare.py:188-189`
  (`armed() is True`), `camera_reflash.py:212`, `startup_cameras.py:298-303` (`not_armed`: no FC data = ground; used by
  `camera_guard.py:238-239` home ⚙ reboot), `crsf_runtime.py:101` (armed always None with CRSF). «Оновити до X» (#653 main
  button), reflash and ⚙ reboot are blocked only when known armed. Fix: one helper `may_touch_camera(device)` = known
  disarmed OR (agent not steering AND agent reports control 0); use it in all of them.
- **A5 ★ medium (plausible), M — after an in-flight camera reboot a reader station can take the agent.**
  `camera_agent.py:2119-2124, 2194, 2131-2134, 2216-2218`; `uhagent.c:3603`. The reader that reinstalls first becomes slot-0
  pilot of a controls-off agent; the real pilot gets "running" and is locked out → failsafe until landing. Fix: a station
  that was a reader must not install unless known disarmed; or install with control for the last known pilot only.
- **A6 ★ low-medium (plausible), S — controls switch on with ARM switch up.** `camera_agent.py:1815-1858` (`auto_reason`,
  `_auto`). Betaflight/ArduPilot usually refuse, INAV etc. unverified. Fix: reason «опустіть тумблер ARM».
- **A7 ★ low-medium (plausible), S — MAVLink "stop" failsafe holds last sticks ~3 s.** `uhagent.c:3657-3666`, `:543-562`.
  ArduPilot keeps RC_CHANNELS_OVERRIDE for `RC_OVERRIDE_TIME` (3 s). Matters for the coming ArduPilot+StabX drone. Fix: on
  FS_STOP send a few overrides with 0 (release) / 0xFFFF.
- **A8 ★ low, S — keyboard/menu preset can rebuild the encoder in flight.** `Main.qml:159-161` → `video_presets.py:984-996`
  (no heavy/armed check; the controller switch path filters heavy, `Main.qml:514`). Fix: refuse heavy presets while maybe armed.
- **A9 low, S — resume seq from PC wall clock.** `camera_agent.py:3676`, epoch from `time.time()` `:2260`. Clock stepped
  back → resumed frames rejected → stays in failsafe after a station crash. Fix: camera-clock epoch from READ_SESSION or max().
- **A10 low, S — one seq counter for control, status and probes.** `camera_agent.py:2385-2389, 2441-2443, 2685`;
  `uhagent.c:2810-2816`. A probe that overtakes drops a control frame (~1 per 5 s, more on slow paths). Fix: separate
  channel-frame seq in the agent (like `zone_seq`).

## B. Security

- **B1 ★ high, M — any group member can replace/remove any camera's WireGuard key on the hub, mid-flight too.**
  `group_server.py:749-760, 776-789` (only `member(node)` checked), `wireguard_hub.py:1027-1034`, `PeerBook.put :131-155`.
  Camera ids are public via `GET /v1/cameras`. Fix: record the adding node per camera; replace/remove only by it or the
  owner; refuse while another node holds the flight lock; journal every change.
- **B2 ★ medium (chain plausible), M — a member can rewrite another camera's host/identity and pin it; TOFU-by-IP then
  sends the station's camera passwords to a rogue SSH.** `group_server.py:687-707` (client `updatedAt` trusted, `:698`),
  `devices.py:730-760`, `camera_setup.py:74-92`, `camera_passwords.py:150-158, 246-264`. Fix: server-side `updatedAt`;
  only adder/owner may change host/identity/streams; never accept those for own cameras; pin host keys per device id; no
  password fallback to an address first trusted in the same session.
- **B3 ★ medium, S–M — RTP port accepts video from any sender.** `rtp_relay.py:708-727, 764-799`. Fake/frozen picture,
  decoder attack surface (LAN/Starlink side, group members via hub). Fix: accept only the expected camera addresses, lock
  to the first valid sender; later HMAC on the stream.
- **B4 ★ medium (low likelihood, huge impact), S–M — release signing key shares a job with unpinned dependencies.**
  `automated-ota.yml:228, 242-251, 272-275`; `src/requirements.txt` ranges. Fix: separate minimal signing job
  (`cryptography==X` with `--require-hashes`), pin all `uses:` to SHAs (esp. `softprops/action-gh-release`), hashed lock file.
- **B5 ★ medium (latent until the TURN key is added), S — uh-meet gives Cloudflare TURN credentials to anyone.**
  `tools/meet_worker/worker.js:84-113, 132-146`. Anyone can mint ids and relay on the owner's bill. Fix: secret held by
  the owner's stations or hub-id allowlist, ttl cap, per-IP rate limit, Cloudflare usage alert.
- **B6 ★ low, S — firmware hash checked, file re-read without re-check (TOCTOU).** `camera_reflash.py:298-300`,
  `camera_flash.py:483-484`, `firmware_download.py:96-127`. Fix: return the checked bytes or re-hash before upload.
- **B7 ★ low, S — virtual-camera test hook live in production, relaxes the firmware pin.** `startup_cameras.py:200-202, 221`,
  `virtual_camera_link.py:52-80`, `firmware_pin.py:119`. Fix: only with a CI/dev env var.
- **B8 ★ low, S — elevated WireGuard setup reads `apply.ps1` and the MSI from user temp.** `wireguard_hub.py:656-661, 438,
  1295-1305`. Same-user swap → SYSTEM. Fix: write/verify the script and Authenticode inside the elevated session.
- **B9 low, S — unbounded network reads.** `updater_engine.py:252-262` (no size cap; hash still checked),
  `starlink_dish.py:334-340, 424-430, ~536-540`. Fix: signed size in manifest; cap dish replies, total deadline.
- **B10 low (plausible), M — uh-meet hub record can be claimed first by anyone with the invite code.** `worker.js:26,
  62-66`, `meet.py:78-80`. DoS only. Fix: token derived from a hub secret / signed records; refresh so it never expires.
- **B11 low (plausible), S — MAVLink listener `udpin:0.0.0.0:14550` accepts fake telemetry (off by default).**
  `mavlink_runtime.py:14-16`. Fix: default to localhost/known FC address, filter by sender/sysid.

## C. Hangs and errors

- **C1 ★ high, S–M — «Вийти з групи» / delete group blocks the GUI up to ~60 s.** `group_runtime.py:236-247, 264-286` →
  `wireguard_hub.py:1197-1202, 989-999, 619-651` (`schtasks` 30 s + `APPLY_WAIT_S` 30 s poll, under `_apply_lock`);
  `group_server.py:293-307` `delete_group` applies synchronously holding the state lock. Fix: worker + signal; `_apply_later`.
- **C2 ★ medium, S — `changePassword` does HTTP on the GUI thread.** `group_runtime.py:975-989` → `group_client.py:19-23`
  (`urlopen` timeout 5 s per step). Fix: worker + signal.
- **C3 ★ medium, S — shutdown: one exception skips the rest; camera STOP blocks ~10 s.** `main.py:167-197`,
  `camera_agent.py:3713-3740`, `camera_setup.py:190, 222-233`. DVR finalize, router ports, keep-awake may be skipped. Fix:
  try/except per step, DVR + ports first, 2–3 s deadline on the camera STOP.
- **C4 ★ medium (plausible), S — video relay thread dies on an unexpected parse exception.** `rtp_relay.py:767-822` (only
  TimeoutError/OSError caught; nothing restarts it). Fix: per-packet catch-all + count; `alive()` for the video watchdog.
- **C5 ★ low, S — console window flashes at every start; netsh output decoded with the wrong code page.**
  `firewall_rule.py:24-36, 42-70` (no `CREATE_NO_WINDOW`, `text=True` = cp1251 vs netsh cp866). Fix: `creationflags`,
  decode `oem`, `errors='replace'`.
- **C6 low, S — MAVLink stop waits 1.5 s on the GUI thread and drops a running QThread.** `mavlink_runtime.py:532-541`.
- **C7 low, S — DVR free-space getters touch the disk every second; `refreshRecordings` crashes on a vanished file.**
  `dvr_runtime.py:276-301, 356-372`. Fix: cache in `_tick`; guard `stat()`.

## D. Speed

- **D1 ★ high, S — control frames uneven: `Event.wait` rounds to Windows' 15.6 ms tick.** `camera_agent.py:1137, 1147`
  (`stop.wait(5 ms)` measured 15.5 ms median, `wait(20 ms)` 31.2 ms on this PC); frames alternate ~15/31 ms instead of 20.
  `frame_pacing.py:105-109` already fixed this for video. No `timeBeginPeriod` in the repo. Fix: `time.sleep` slices +
  `timeBeginPeriod(1)` at start. Verify with `ControlLoop.ticks` / `ctrlAgeMs` in the flight recorder.
- **D2 ★ medium-high, S–M — same tick in the video relay pacer and FEC waits (~+8 ms when smoothing).** `rtp_relay.py:622,
  765`, `video_fec.py:34-35`. Fix: covered mostly by `timeBeginPeriod(1)`; pacer on `time.sleep`.
- **D3 ★ medium, M — agent answers polled every 20 ms on the GUI thread.** `camera_agent.py:1305-1306, 2550`. Fix:
  `QSocketNotifier`/reader thread + queued signal.
- **D4 ★ medium, S — two-OSD mode recomputes tile placement every 500 ms.** `OsdOverlay.qml:267-309`. Fix: cache `steps`;
  recompute on FC-screen/layout change.
- **D5 medium, M–L — OSD recording/broadcast grabs the screen and converts on the GUI thread.** `Main.qml:1247-1340`,
  `dvr_runtime.py:419`. Fix: convert off-thread; later burn OSD into the encoder.
- **D6 ★ low-medium, S — «Пристрої» page rescans the network every 20 s.** `DevicesPanel.qml:120-126` → `route_discovery.py`.
  Fix: stop after a camera is found / back off to 60 s+.
- **D7 low, S–M — relay ~10 µs/packet in Python (parse repeated).** `rtp_relay.py:795-837`. Matters only at very high bitrate.
- **D8 ★ low, S — event history written to the registry on every event.** `timeline_runtime.py:119-122`. Fix: debounce 1–2 s.
- **D9 ★ low, S — FlightBar history timer runs while hidden.** `FlightBar.qml:147-170`. Fix: `running: root.visible`.
- Info: `low_latency_player.py:200-231` copies every frame (fine at 1080p; zero-copy only if 4K/120 is planned).

## E. Tests and CI

- **E1 ★ high, M — full Windows test suite runs only inside the release.** `verify.yml:44, 206-224`, `automated-ota.yml:42`
  (2.1.26 first release run failed on a Windows-only QML test). Fix: Windows job in `verify.yml` (paths filter) or nightly.
- **E2 ★ high, S — real agent RC/failsafe/handover tests are skipped on Windows silently.** `test_camera_agent.py:30-31`,
  `test_control_handover.py:134, 183`. Fix: loud skip notice; optional zig/WSL build.
- **E3 ★ high, M — timing tests over real UDP + process (75 sleeps in test_camera_agent).** e.g.
  `test_camera_agent.py:262-284`. Fix: `wait_until(cond, deadline)` polling; wider margins.
- **E4 ★ medium, S — no direct tests for `update_package.verify_package` and `firmware_download.verify_download`.** Fix:
  parametrized wrong sha/size/oversize/non-dict/truncated-file-removed tests.
- **E5 medium, M — real WireGuard job lacks peer removal / failure injection.** `verify.yml:127`.
- **E6 ★ medium, S — no `timeout-minutes` on `virtual-camera-e2e`; no `concurrency` cancel in `verify.yml`.**
- **E7 ★ medium, S — `verify.yml` runs on PR and again on push to main.** `verify.yml:3-11`.
- **E8 medium, M — onedir build repeated in 3 workflows without pip cache.** `startup-diagnostics.yml:28-37`,
  `windows-first-run-acceptance.yml`, `automated-ota.yml:104`.
- **E9 ★ low, S — Python drift: local 3.15.2 vs CI/release 3.11; no `.python-version`.** Fix: `.python-version` 3.11,
  `py -3.11` for local checks.
- **E10 low, M — dependency ranges, no lock file** (see B4).
- **E11 low, S — `scenario-ci.yml` duplicates `hardware_simulator_ci` tests without cache.**
- **E12 low, M — sleeps/real sockets in other tests; `free_port` bind-close-reuse race** (`test_camera_agent.py:37-42`).
- **E13 ★ low, S — release does not require the `verify`/e2e checks of the same SHA.** `automated-ota.yml:20`.
- **E14 ★ low, S — stale note.** "Python 3.15 breaks 4 firmware_rediscovery tests" (`CLAUDE.md:70`,
  `camera-firmware.md:37`): no such test file exists; the concurrent.futures tests pass on 3.15.2 (24 + 47 passed).
  `test_route_discovery` passed 3/3 (27 tests); the flaky test is unnamed — likely `PROBE_TIMEOUT` 0.65 s tests under
  load (`route_discovery.py:15`). Fix: drop the 3.15 line; name/stabilise the flaky test with injectable timeouts.

## F. Clean-up

- **F1 ★ high, S–M — stale top-level docs.** `PROJECT_STATE.md/.json` (2026-11-27, "Hardware E2E", 38 %), `HARDWARE_E2E.md`,
  `DELIVERY_ROADMAP.md`, `PRODUCT_UX.md`; `DEVELOPMENT_GUIDE.md:3` still says read PROJECT_STATE. `project_doctor.py:14-15`
  and `project_state.py` (+2 tests) need them → change together. Action: archive, fix README/guide.
- **F2 ★ high, M — release history in four places.** `changelog.py` (150 KB), `docs/notes/releases.md`,
  `docs/archive/RELEASE_HISTORY.md`, `docs/release-notes/` (33 files, stops at 2.0.47), `releases/*/CHANGELOG.md`. Keep
  `changelog.py` (as JSON data, F12) + `releases.md`.
- **F3 ★ medium, S — `releases/2.0.0…2.0.31` frozen copy (89 files).** Real releases live in the public releases repo;
  check `automated-ota.yml:246` does not commit back, then delete + `.gitignore`.
- **F4 low, S — `test/README.md` says 1.5.1;** channel folders are used by `publish-manifests.yml` (keep). Check
  `test/release.unsigned.json`.
- **F5 ★ low, S — stray `osd-settings-new.png` in the root** (no references).
- **F6 ★ medium, S — two `sign_release.py`** (`tools/` unused, `src/release-tools/` used by CI, different CLI).
- **F7 medium, S–M — ~20 functions used only by tests** (e.g. `camera_inspect.inspect_camera`, `ui_preferences.load_theme`,
  `video_fec.spares_for`, `settings_presets.save_settings`). Delete with their tests after a check.
- **F8 medium, M — 46 `@Slot`/`@Property` never used by QML or Python** (e.g. `devices.addDevice`, `video_presets.setAuto`,
  `group_runtime.leaveAllServers`, `camera_agent.resetHold`). Plausible; some may be planned hooks.
- **F9 ★ low, S — `Main.qml:551-560` listens to `dvrRuntime.onStatusChanged`, which never fires** (`status` notifies
  `changed`) → DVR notice toast never shows. Open owner decision; recommend: listen to `onChanged`.
- **F10 ★ low, S — `cameraPasswords` registered twice** in `startup_context.py:29, 90`.
- **F11 medium, M — numeric helpers copied 15+ times** (`_number` ×6, `_num` ×6, `_clamp` ×4, `_finite_number` ×3).
- **F12 medium, S–M — `changelog.py` = 150 KB of data in code.** Move `HISTORY` to JSON (+ `--add-data`).
- **F13 medium, L — split `camera_agent.py` (3740 lines)**: protocol helpers (1–456), `FcOrder`+`ControlLoop`, CameraAgent
  by topic; test file likewise. Do when next touched.
- **F14 medium, L each — other oversized files**: `tools/virtual_camera/e2e.py` 2810, `Main.qml` 1991, `wireguard_hub.py`
  1979, `fc_link.py` 1527, `connections_runtime.py` 1433, `OsdOverlay.qml` 1363, `video_presets.py` 1296, `HomePanel.qml`
  1194. Split opportunistically.
- **F15 low, S — 11 MB demo videos in `src/app/demo/`** (not shipped; only `tools/build_decode_probe.py`). Move to `tools/assets`.
- **F16 low, S — `docs/superpowers/specs/…` lone doc** → `docs/notes` or archive.

Checked and OK (not findings): no orphan QML or Python modules; every QML→Python member exists except F9; no feature flags,
no TODO debt; no `continue-on-error`; handover/takeover tests exist; agent failsafe timers monotonic and clamped; station
never replays stale channels (≤0.2 s); controller unplug → nothing sent → failsafe ~0.7 s; GUI freeze does not stop control;
capture switch edge-triggered with baseline; self-update and firmware download signature/hash checks; group server bound to
the hub address and firewall; secrets in Credential Manager; no worker thread touches Qt objects; bounded buffers.

## Suggested batches (after the owner's так/ні)

1. Flight safety: A1–A3, A5, A6, A9, A10 (+ E2/E3 tests for them) — strongest model, agent + station.
2. Group server / network security: B1 (flight-lock only), B2, B3, B5, B10, B11 — strongest model.
3. Hangs + timer: C1–C5, D1, D2, D3 — strongest model (timing).
4. CI/release hardening: B4, B6–B9, E1, E4, E6, E7, E9, E13 — cheaper model.
5. Clean-up: F1–F16, E14, D4, D6 (10 s), D8, D9 (+ D5, D7, E5, E8, E10–E12 where they fit) — cheaper model.

- **Тема Г «Оновлення» (2026-12-19):** завантаження пакета зупиняється, коли починається політ (`Updater.setFlying`), і само
  поновлюється після польоту; старі пакети чистяться (`prune_updates`: лишається готовий, пакет поточної версії і 1 найновіший ≤30 днів).
