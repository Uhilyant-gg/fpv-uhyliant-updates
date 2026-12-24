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

- CURRENT STATE (2026-12-24): RELEASED 2.1.50 (run 51493324637, channel test; station commit 88f92867; Uhiles v2.1.50 = fw
  62532b37, a new build, the same agent md5 72f66105). Content, limits, PRs: `docs/notes/releases.md`. Owner page «Тести 2.1.50»
  (new items and the unchecked ones of 2.1.49). The owner let this ONE release go out at night without him («після всіх зливів
  автоматично випускай»); the rule «release only on his word» stands for every next one.
  2.1.50 = the flight top bar by his mock-up, the fixes of the bench of the test build 7378eac (thermal camera never stopped,
  camera 2 never vanishes silently, an end to the USB search), the record in parts joined into one file after the flight.
  NOT verified on the drone: everything of fw#89 and #915 (made after the bench), the record in parts on a real flight.
  FIRST CHECK of 2.1.50: on the ground, no propellers: update the camera (E3822A sits on the TEST build 0.0.0-dev-7378eac),
  then power the drone off and on (the thermal camera is deaf until then), then the page's first groups; ARM and motors and the
  two-PC group are still unchecked since 2.1.49: until then one station on, no handover in the air.
  Cloud: one account, group in the cloud; ROLES ARE GOING (owner + members; the camera drops a removed person by the cloud's
  list): step 5, drafts #904–#912 + fw#87, review 2 fixed in the drafts (private `tunnels-review-2.md`, `tunnels-code-5.md` in
  the coordinator's notes folder), 48 ground checks, nothing merged. Licences foundation OFF until Worker secret LICENCES=on.
  Daily encrypted copy of the cloud (#892) OFF until the owner's steps (`tools/meet_worker/README_UA.md`). The release deploys
  uh-meet itself (2.1.50: version ac93d133). Keep the old worker until all cameras have the new address.
  OPEN OWNER DECISIONS: a crash-safe single record file needs the station's own recorder (Qt's cannot: `video.md`, «Record in
  parts»); the answers of the page «Аудит повідомлень 2.1.47»; three choices of #915 and two limits of the tunnels fixes told to
  him on 2026-12-24 (no answer yet).
  OWNER-ONLY STEPS (security, he does them himself): 2FA on the mail, GitHub, Cloudflare, Brevo; the `release` environment for
  the secrets; remove `scenario-ci` from the ruleset of `main` (keep `verify`); GitHub private e-mail; the cloud-copy steps.
  NOT IN 2.1.50: #913 (programmer method: the driver fix and safer writes; needs ONE real chip write with the clip, 15 min of
  the owner's hands, before merge); the camera update with two copies (drafts #894 and fw#85: the way back to one copy locked
  the camera on the bench, repaired in the draft in the simulator only; its own drone day with the programmer near);
  second-wave findings of the audit (`docs/notes/testing.md`, «AUDIT 2.1.48 LEFTOVERS»).
  Audit 2.1.37 leftovers: D (tests/CI), E (uh-meet record encryption, hub key rotation), Ж (tidy-up) — not started.
  NEXT: check of 2.1.50 on E3822A (ground, then ARM, two PCs) -> one chip write for #913 -> the direct tunnels' ground day
  (two PCs) -> the camera's two copies. Then (order in `DELIVERY_ROADMAP.md`) own server (VPS), cloud security check, Starlink
  test day, first promote-to-stable (release-channel.yml, never run) -> theme Ж.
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
