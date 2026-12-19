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

- CURRENT STATE (2026-12-18): RELEASED 2.1.37 (run 50249195539; Uhiles v2.1.37 = fw a396864 (fw#75 camera rests while
  paused, fw#76 agent); agent e3b83e76, md5 74aecf4d; PRs #767–#775). 2.1.37 = camera rests on the home screen + main video
  waits ≤15 ms for camera 2 + sound start without stall (#770); in-flight camera restart D–G: camera 2 back in seconds, own ⚙
  reboot not an alarm, true camera-2 outage in the summary, «Авто» ignores the boot (#773); hardware rows name every yellow/red
  cause + «Температура» (#772), no scroll jump (#774); mini-map black strip (#771); landing card hysteresis, «Авто» limits
  check (#768); network icons only show state, zoom window like other windows (#769); main-thread GC, e2e segfault (#767).
  «Тести 2.1.37» https://claude.ai/artifact/PJhPBvdXJA2FZn1ChwQMPb (carries all unchecked of 2.1.36). Remote over mobile
  internet does not connect (CGNAT, no IPv6, relay off): owner may enable IPv6 on the phone APN or give the Cloudflare key.
  Open: GUI stalls 1–2.5 s; target lock in very dark frames; option А after test flights; Betaflight GPS landing deferred.
  Audit 2.1.37 network batch (NOT released): secret uh-meet hub id, cameras listen only to hub + stations; hub key
  rotation = owner's choice — `docs/notes/starlink-network.md` (top).
  On main, not released (audit 2.1.37): a camera on a NEWER Uhiles says «Оновіть станцію» (never a wipe); the network
  flash asks the camera its chip and refuses an unknown one — `camera-firmware.md`. Owner to decide: firmware
  compatibility range instead of the exact pin (options in that note / the session report).
  NEXT: owner updates station + camera; Claude reruns bench rows (radio, restart, broadcast) and the 2.1.37 «c» rows.
  Earlier releases: docs/notes/releases.md.

### Still-open owner decisions / TODOs (details in the notes files)

- Waiting for the owner: results of the latest «Тести» page (any unchecked item carries over to the next); live Starlink test day
  (owner powers the drone, Claude runs it); his Cloudflare TURN key (`tools/meet_worker/README_UA.md`) — relay OFF without it.
- Update channels (2026-12-19, in main after 2.1.37, not released yet): stable/test channels, withdrawn versions, rollback
  memory - `docs/notes/releases.md` («UPDATE CHANNELS»). Owner after the next release: tick «Отримувати тестові версії» on
  his station, then run «promote-to-stable» for a tested build (workflow `release-channel.yml`, never run yet).
- Code audit 2.1.26 answered by the owner (2026-12-15): fix batches per `docs/notes/code-audit-2026-12-15.md` («Owner decisions»).
- DEFERRED by the owner («повернемося пізніше»): camera firmware ideas (faster boot, thermal protection, camera black box,
  lower latency, A/B, signed firmware, key wipe, IP failsafe on camera); Herelink as an IP bridge; Raspberry Pi as a device — `misc.md`, `camera-firmware.md`.
- PLANNED (owner 2026-12-17), after a ready working version: CI on other configurations — the virtual camera plays other
  drones (no camera 2, UVC camera 2, no FC, older verified firmware, ArduPilot); every change passes at least one.
- Not decided/started: cloud accounts, paid distribution + firmware licences, group server self-check/action log/backup — `groups-accounts.md`.
- Not built / unverified on hardware: almost everything marked «NOT verified» in the notes; the list is in `testing.md` («Not yet verified»).
- Local checks: CI uses Python 3.11; CI layout, shards and the release gate: `docs/notes/testing.md` («CI SPEED AND FLAKES»).
