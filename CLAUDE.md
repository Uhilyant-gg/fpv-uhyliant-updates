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

- CURRENT STATE (2026-12-25): RELEASED 2.1.53 (run 51695691770, channel test; station commit dea56106; Uhiles v2.1.53, only a new agent, md5 6bc55d33). Content, limits, bench of 2.1.52,
  PRs: `docs/notes/releases.md`. Owner page «Тести 2.1.53» (new items and the unchecked ones). The rule «release only on his word»
  stands for every next one.
  2.1.52 passed five ARM steps on E3822A without propellers, also the link lost with motors on. NOT verified on the drone: all of
  2.1.53, the new agent too. No flight, one station on, no handover in the air until the ground checks pass.
  ORDER (owner, 2026-12-25, full text at the top of `DELIVERY_ROADMAP.md`): 2.1.53 on the ground, ARM again (new agent) ->
  Starlink on the ground -> 2.1.54 two copies (#894, fw#85) and the fallback recorder that may crash the station -> 2.1.55 direct
  tunnels (#904–#912, fw#87) and cloud security -> FULL audit, the interface too -> full ground check through Starlink -> first
  short flight. Prepared in parallel, released one at a time. Everything is checked thoroughly before the flight (owner).
  DECIDED (owner, 2026-12-24/25): the drone is steered only from the flight screen; the station crashed = no control, a separate
  control process is refused; «Вийти» stops the commands at once; «Тримати» up to 600 s without warnings, the explanation stays.
  In work: camera-ab, tunnels-code. Other boards (#933, #936, fw#92) and new controller protocols: after the first good flight.
  Tunnels: review 6 answered in the drafts, not merged, a ground day with two PCs first (private notes `tunnels-code-11.md`); never #911 without #912. ROLES ARE GOING (owner + members; the camera drops a removed person by the cloud's list).
  Failsafe not noticed by the controller = a WARNING only, never a block (owner). Licences foundation OFF until Worker secret
  LICENCES=on. Daily encrypted copy of the cloud (#892) OFF until the owner's steps (`tools/meet_worker/README_UA.md`). The
  release deploys uh-meet itself. Keep the old worker until all cameras have the new address.
  OWNER-ONLY STEPS (security, he does them himself): 2FA on the mail, GitHub, Cloudflare, Brevo; the `release` environment for
  the secrets; remove `scenario-ci` from the ruleset of `main` (keep `verify`); GitHub private e-mail; the cloud-copy steps.
  KNOWN, NOT FIXED: camera 2 at 5–17 fps for long after power-on at the limit of 12 Mbit/s; the e2e `10г-WG` failed once with 0
  packets, cause not found. Audit leftovers: `docs/notes/testing.md` («AUDIT 2.1.48 LEFTOVERS»); of 2.1.37: D (tests/CI), E
  (uh-meet record encryption, hub key rotation), Ж (tidy-up).
  Later: own server (VPS), first promote-to-stable (release-channel.yml, never run). Far future: `docs/RASPBERRY_RELAY_PLAN_UA.md`.
  After every merge look at the main verify run (the Windows full suite runs on main only), not only the PR's checks.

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
