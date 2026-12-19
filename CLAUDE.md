# FPV Uhyliant: notes for AI-assisted development

- Read only the doc relevant to the task: `DEVELOPMENT_GUIDE.md` (code rules), `PRODUCT_UX.md` (screens), `DELIVERY_ROADMAP.md` (plan),
  `docs/REMOTE_OPERATIONS_CONCEPT.md` (decisions); for a topic, the matching file from the index below.
- **Maximum automation is an owner directive for the whole project.** Before adding any field, button or step, apply the
  maximum-automation checklist in `DEVELOPMENT_GUIDE.md`: the station detects, configures and verifies by itself, and asks
  the operator only for what it cannot know.
- **Universality is an owner directive (2026-12-17):** everything must work on any drone with any configuration — detect
  and adapt, never build for the bench drone only; rule in `DEVELOPMENT_GUIDE.md` («Universality rule»).
- The product owner is not a programmer: explain results in simple Ukrainian, show a screenshot for visible UI changes.
- Work on a new branch per change (the old `automation/copilot-autopilot` is gone), open PRs to `main`; merge your own PR only when CI is fully green.
- Checks before a PR: `ruff format src tools && ruff check src tools` and only the tests of the touched files
  (`cd src/app && python -m pytest -q -p no:cacheprovider <files>`); the full suite, `python tools/project_doctor.py` (READY)
  and the QML smoke tests under xvfb run in CI.

## Working economically (owner decision, 2026-11-29)

- Short answers in simple Ukrainian: what was done and what is needed from the owner; no long explanations.
- One screenshot per UI change, not several.
- Run the full checks once, before committing, not after every small step.
- Do not re-ask what is already decided: decisions live in `docs/REMOTE_OPERATIONS_CONCEPT.md`.
- When offering options, mark the recommended one; "роби як радиш" means take it.
- Owner rule (2026-12-01): when anything is unclear, ask first and propose options (how to do it better,
  the recommended one marked); do the work only after the owner agrees.
- A new big topic starts in a new session; keep the open items below current so the next session can start from them.
- Owner rule (2026-12-04): after EVERY new release, make a check list for the owner (an artifact page like
  «Тести 2.0.43»: one line per check, only «так/ні» buttons and a note field, the result copied back as text);
  only what changed in that release plus what is still unchecked from the previous list.

## Економія (owner 2026-12-15)

- Small remarks are batched into ONE session per area (after 3–5 remarks or «запускай»), not one session each.
- UI/text edits on a cheaper model; the strongest model only for network/firmware/on-drone debugging.
- No multi-agent workflows unless the owner asks for an audit.
- A side session reports ONCE (the final report); no «waiting for CI» notes.
- Full test suite only in CI; locally only ruff and the tests of the touched files.
- Read only the doc/notes file relevant to the task (index below), not everything.
- A new coordinator session after every release.
- A screenshot only for visible changes.

## Notes index (`docs/notes/`, moved verbatim from the old «Open items»; read only when the task touches it)

- `releases.md` — release history 2.0.48…2.1.19 newest first: what each contained, run ids, owner test results.
- `starlink-network.md` — Starlink, WireGuard tunnel, uh-meet, TURN relay, fast return after a network change, «Зв’язок»/server windows.
- `groups-accounts.md` — group = WireGuard, one pilot / handover, ZeroTier removal, camera passwords, «Втрачено», licences, distribution.
- `control-fc.md` — «Пульт», control over IP, CRSF/MSP, FC search and data through the agent, FC off the GUI thread.
- `video.md` — presets/«Авто», FEC, smear/frame gate, bitrate/fps, picture, night, sound, zone and target lock, broadcast.
- `osd-ui.md` — OSD fonts/settings/logo, windows layout, flight summary, camera ⚙, «Пристрої», home screen, landing zone.
- `camera-firmware.md` — Uhiles firmware, agent, camera preparation/flash/add, one id, black box, own-firmware plan, UART/CH341A.
- `testing.md` — test day, owner-run tests, virtual camera + CI e2e, flight recorder, not-yet-verified list.
- `code-audit-2026-12-15.md` — station code audit 2.1.26 (flight safety, security, hangs, speed, CI, clean-up), owner page «Аудит коду 2.1.26».
- `misc.md` — PC stays on in flight, code cleanup, ideas the owner does not want, screen stalls, old header rules.

## Open items (keep current)

- CURRENT STATE (2026-12-19): RELEASED 2.1.38 (run 50457052582, channel test; Uhiles v2.1.38 = fw a396864, same as v2.1.37,
  agent md5 74aecf4d; PRs #777–#792). 2.1.38 = project audit 2.1.37: video pause ends after FREEZE_MAX_S, video/camera 2
  survive «connection reset» on Windows (#777, #778); «Летіти» cell count never drops in flight (#779); MKV record default
  (#781) but on Windows a recording WITH sound is MP4 (#791, #792: Qt h264_mf gives MKV non-monotonic dts — a MP4 does not
  survive a power cut; real fix = other encoder or sound recorded apart); newer camera firmware → «Оновіть станцію», chip
  read before network flash (#782); stable/test update channels, withdrawn versions, rollback memory (#783); secret uh-meet
  hub id, camera listens only to 10.47.0.0/24 (#784); audit A–Г: FEC reset on a new stream, record sound by arrival time,
  record folder check off the GUI thread (#789), control-loop errors logged (#787), same image not reflashed + image
  downloaded early + adapter checks the chip (#788), update download stops in flight + old packages cleaned (#786).
  «Тести 2.1.38» https://claude.ai/artifact/4AdRAFGpgyihsrzXK5LzbC (carries the whole «Тести 2.1.37» list). NOT verified on
  Windows by hand, a real camera, the drone or a live network — CI only.
  Owner decisions 2026-12-19: control stops on the home screen on purpose; «Летіти» counts to 0 %; camera firmware version
  must equal the station's (no range); SenderLock 0.3 s stays; MP4 with sound on Windows for now.
  Audit leftovers: D (tests/CI), E (uh-meet record encryption, hub key rotation), Є («Авто» counter/jitter, ARMING_RUDDER),
  Ж (tidy-up) not started; `refreshRecordings` still reads the folder on the GUI thread (video.md). Release-gate flake seen:
  `test_camera_agent.py::test_the_ping_is_the_network_s_not_the_read_timer_s` (Windows, passed on rerun).
  NEXT: owner updates station + camera, ticks «Отримувати тестові версії», connects each camera once («Підготовка» updates
  its config); promote-to-stable (release-channel.yml) has never run.
  Earlier releases: docs/notes/releases.md.

### Still-open owner decisions / TODOs (details in the notes files)

- Waiting for the owner: results of the latest «Тести» page (any unchecked item carries over to the next); live Starlink test day
  (owner powers the drone, Claude runs it); his Cloudflare TURN key (`tools/meet_worker/README_UA.md`) — relay OFF without it.
- Code audit 2.1.26 answered by the owner (2026-12-15): fix batches per `docs/notes/code-audit-2026-12-15.md` («Owner decisions»).
- DEFERRED by the owner («повернемося пізніше»): camera firmware ideas (faster boot, thermal protection, camera black box,
  lower latency, A/B, signed firmware, key wipe, IP failsafe on camera); Herelink as an IP bridge; Raspberry Pi as a device — `misc.md`, `camera-firmware.md`.
- PLANNED (owner 2026-12-17), after a ready working version: CI on other configurations — the virtual camera plays other
  drones (no camera 2, UVC camera 2, no FC, older verified firmware, ArduPilot); every change passes at least one.
- Not decided/started: cloud accounts, paid distribution + firmware licences, group server self-check/action log/backup — `groups-accounts.md`.
- Not built / unverified on hardware: almost everything marked «NOT verified» in the notes; the list is in `testing.md` («Not yet verified»).
- Local checks: CI uses Python 3.11; CI layout, shards and the release gate: `docs/notes/testing.md` («CI SPEED AND FLAKES»).
