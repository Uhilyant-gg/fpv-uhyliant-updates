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
- `roadmap-archive-2026-12-19.md` — the old long DELIVERY_ROADMAP (P0.x stories, E0–E8, P2.6 third-party streams), verbatim.
- `misc.md` — PC stays on in flight, code cleanup, ideas the owner does not want, screen stalls, old header rules.

## Open items (keep current)

- CURRENT STATE (2026-12-23): RELEASED 2.1.48 (run 51182996311, channel test; station commit 989f7c40; Uhiles v2.1.48 = fw
  074af3e2, a new build, agent md5 e7278add as in 2.1.47). What it contains, limits, PRs: `docs/notes/releases.md`. Owner page
  «Тести 2.1.48» (new items and the unchecked ones of «Тести 2.1.47»). NOT verified on Windows by hand, a real camera, the drone,
  two PCs or real Brevo: CI only; its check on the drone waits for the owner to power it.
  Cloud: one account, registration by a live group code (#865), group in the cloud with roles (#851, #855); licences foundation
  OFF until Worker secret LICENCES=on (#846). The release deploys the uh-meet Worker itself (2.1.48 deployed version b705ee73).
  Since 2.1.46 the station registers its cameras in the cloud group by itself, «Видалити акаунт назавжди», «Вийти» never deletes
  a group for everyone, «Забули пароль?» in «Акаунт» (`groups-accounts.md`, «STEP 3, CAMERAS» and the entries around it).
  Not done in the cloud: step 5 (direct tunnels: station list to the camera, `setRemoved`). Design:
  `docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md`. uh-meet moved to the project's
  Cloudflare account: cameras get the new address from the station; keep the old worker until all have it.
  Audit 2.1.37 leftovers: D (tests/CI), E (uh-meet record encryption, hub key rotation), Ж (tidy-up) — not started; Є is
  released in 2.1.45 (#856, #857), not checked on a drone.
  Bench 2.1.47 on the drone (2026-12-22): it never armed or took the controls by itself; three bugs (the camera hung in flight, ARM
  raised during a camera restart went out unguarded, the controls back late: 43 s and 80 s) are fixed in 2.1.48, not checked on
  the drone yet (`control-fc.md`, `camera-firmware.md`; checks in `testing.md`).
  Bench 2.1.44 bug 5 (fps dips every 3 s) is open: read the black box event «gui-small-stalls» of the next flight.
  CI flakes and other drones in CI (no-fc, ArduPilot, old Betaflight + USB camera 2, INAV): done 2026-12-22,
  `docs/notes/testing.md` («CI SPEED AND FLAKES», «OTHER DRONES IN CI»).
  IN WORK (2026-12-23, each in its own session, none merged without the coordinator): the plan of the direct tunnels (docs only);
  the camera update with two copies of the firmware (draft PRs, not merged before the check of 2.1.48 and its own day on the
  drone); the daily private copy of the cloud with a tested restore.
  NEXT: check of 2.1.48 on E3822A; the audit of the station's messages (the owner answers its page first) -> 2.1.49; then the code
  of step 5 (direct tunnels) by its plan. Then (order in `DELIVERY_ROADMAP.md`) own server (VPS), cloud security check, Starlink
  test day, first promote-to-stable (release-channel.yml, never run) -> theme Ж.
  The TURN key is only a fallback, step 5 does not wait for it.

### Still-open owner decisions / TODOs (details in the notes files)

- CLOUD ACCOUNT stage 1 is released (2.1.42); waits for the owner (if not done yet): Brevo account, secrets and
  `npx wrangler deploy` (`tools/meet_worker/README_UA.md`), then a two-PC check (`groups-accounts.md`).
- Waiting for the owner: results of the latest «Тести» page (any unchecked item carries over to the next); live Starlink test day
  (owner powers the drone, Claude runs it); his Cloudflare TURN key (`tools/meet_worker/README_UA.md`) — relay OFF without it.
- Code audit 2.1.26 answered by the owner (2026-12-15): fix batches per `docs/notes/code-audit-2026-12-15.md` («Owner decisions»).
- DEFERRED by the owner («повернемося пізніше»): camera firmware ideas (faster boot, thermal protection, camera black box,
  lower latency, A/B, signed firmware, key wipe, IP failsafe on camera); Herelink as an IP bridge; Raspberry Pi as a device — `misc.md`, `camera-firmware.md`.
- Not decided/started: cloud accounts, paid distribution + firmware licences, group server self-check/action log/backup — `groups-accounts.md`.
- Not built / unverified on hardware: almost everything marked «NOT verified» in the notes; the list is in `testing.md` («Not yet verified»).
- Local checks: CI uses Python 3.11; CI layout, shards and the release gate: `docs/notes/testing.md` («CI SPEED AND FLAKES»).
