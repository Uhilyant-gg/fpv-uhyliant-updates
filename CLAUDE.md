# FPV Uhyliant: notes for AI-assisted development

- Read only the doc relevant to the task: `DEVELOPMENT_GUIDE.md` (code rules), `PRODUCT_UX.md` (screens), `DELIVERY_ROADMAP.md` (plan),
  `docs/REMOTE_OPERATIONS_CONCEPT.md` (decisions); for a topic, the matching file from the index below.
- **Maximum automation is an owner directive for the whole project.** Before adding any field, button or step, apply the
  maximum-automation checklist in `DEVELOPMENT_GUIDE.md`: the station detects, configures and verifies by itself, and asks
  the operator only for what it cannot know.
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
- `misc.md` — PC stays on in flight, code cleanup, ideas the owner does not want, screen stalls, old header rules.

## Open items (keep current)

- CURRENT STATE (2026-12-15): RELEASED 2.1.22 («Тести 2.1.22» https://claude.ai/artifact/HyjhzuXfiYpLA5x6RMPCxw; PRs #601–#607: Starlink control buttons, quality line chart, «Обладнання» flat + amber «Пульт», «Підсумок польоту» after every exit, no «Чіткість відео» switch / «Шторка» row in camera ⚙). Link-cutting Starlink buttons (reboot antenna/router, «Тиша в ефірі», ігнорувати GPS) NOT tried on the real dish: owner agreed to test them at the NEXT release. NEXT 2.1.23.
- PREVIOUS (2026-12-12): RELEASED 2.1.21 (run 48899595662; «Тести 2.1.21» https://claude.ai/artifact/VzmiYYCa18Apm5ZQ5ZsFCb;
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

### Still-open owner decisions / TODOs (details in the notes files)

- Waiting for the owner: results of the latest «Тести» page (any unchecked item carries over to the next); live Starlink test day
  (owner powers the drone, Claude runs it); his Cloudflare TURN key (`tools/meet_worker/README_UA.md`) — relay OFF without it.
- Main.qml `dvrRuntime.onStatusChanged` listens for a signal nobody sends (owner decides) — `misc.md`, `osd-ui.md`.
- DEFERRED by the owner («повернемося пізніше»): camera firmware ideas (faster boot, thermal protection, camera black box,
  lower latency, A/B, signed firmware, key wipe, IP failsafe on camera); Herelink as an IP bridge; Raspberry Pi as a device — `misc.md`, `camera-firmware.md`.
- Not decided/started: cloud accounts, paid distribution + firmware licences, group server self-check/action log/backup — `groups-accounts.md`.
- Not built / unverified on hardware: almost everything marked «NOT verified» in the notes; the list is in `testing.md` («Not yet verified»).
- Local checks: Python 3.15 breaks 4 firmware_rediscovery tests (CI uses 3.11); test_route_discovery one test is flaky under load.
