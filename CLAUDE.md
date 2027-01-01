# FPV Uhyliant: rules for AI-assisted development

Rules only. What is released, what is in work and what waits for the owner: `docs/STATE.md`, read it first. Then only the doc or
notes file of the task (index below), never all of them.

## What never bends

- **Maximum automation** (owner): the station detects, configures and verifies by itself and asks only for what it cannot know.
  Checklist before any new field, button or step: `DEVELOPMENT_GUIDE.md`.
- **Universality** (owner, 2026-12-17): everything works on any drone with any configuration; detect and adapt, never build for the
  bench drone only («Universality rule», `DEVELOPMENT_GUIDE.md`).
- The drone is steered only from the flight screen. ARM, motors and the CH341A programmer: only in the owner's hands, on his word.
- **Коли летить якась станція, ніяка інша не може перебити її відео та керування** (owner, 2026-12-31). The pilot is who opened the
  flight; the drone changes hands only by the pilot's own handover, or by a person's «Забрати керування» with a radio connected after
  20 s without the pilot's commands.
- A station release only on the owner's explicit word for that version. Something of his is unanswered or announced = no merge
  of it and no release: remind him in one line.
- Never push to `main`, never merge past a red check, never skip a test to get green.

## Talking to the owner

- He is not a programmer: short answers in simple Ukrainian, what was done and what is needed from him.
- Unclear = ask first, with options and the recommended one marked, and start after he agrees. «Роби як радиш» = take it. What is
  already decided is not asked again: `docs/STATE.md`, `docs/REMOTE_OPERATIONS_CONCEPT.md`, the notes.
- Process and technical questions are not his: a side session asks the coordinator or takes the recommended option.
- He may be wrong too: check and say so.
- One screenshot per visible change. A finished release or a decision that waits for him = a sound on the PC and a push.

## From a change to main (skill `merge` has the exact steps)

- A branch and one pull request per change, a draft until it is finished. Before every push: `python tools/check_touched.py`
  (formatting, the tests of what was touched, the real camera agent in this PC's Linux). The full suite runs in CI only.
- Controls, camera agent, network, cloud, updates: before the merge somebody who did not write it reviews it (agent `reviewer`). CI does
  not let such a change through without the mark. Texts and looks go without it.
- Finished = `python tools/ci/pr_gate.py go N`: GitHub merges by itself when all is green. Never `gh pr ready` or `gh pr merge` by hand, no
  waiting in a loop. A branch is updated from main only when they conflict.
- **Main is red = only its repair is merged** (label `fix-main`); everything else waits by itself. The Windows full suite runs on main only,
  after the merge: look at it once; red after your change = repairing it is your next step.

## Releases and tests with the owner (skills `release-station`, `tests-page`, `bench`)

- A new release only after his result of the previous «Тести» page, and at most one a day. Exception: an urgent repair.
- Side sessions merge without a version number; the coordinator releases once, when all of them are done.
- After every release the page «Тести X.Y.Z»: «так/ні» and a note, only what Claude cannot check himself, plus what is still unchecked.
- Everything works in the local network first, then remotely.

## Working economically

- These rules and the project's skills win over general plugin skills (Superpowers: brainstorming, plans, worktrees, finishing a branch):
  what is decided is not brainstormed again, a small change needs no written plan. Its `systematic-debugging` is welcome.
- A new big topic = a new session. Small remarks are gathered into one session per area (3–5 remarks or «запускай»).
- Texts and looks on a cheaper model; the strongest one for network, firmware and work on the drone.
- No multi-agent workflows unless the owner asks for an audit. The one reviewer before a merge is not a workflow.
- A side session reports once, at the end.
- **After the third compaction a session hands over**: a short text (done, left, decisions, branches and pull requests, what was not checked) and a
  new session goes on from it (the start hook counts and reminds). The coordinator starts afresh after every release.
- `docs/STATE.md` stays one page: what is finished leaves it, details go to the notes.

## Notes (`docs/notes/`; read only the one the task touches)

- `releases.md` — the last releases: content, run ids, limits, results. Older: `docs/archive/RELEASE_HISTORY_2.0.48-2.1.47.md`.
- `starlink-network.md` — Starlink, WireGuard tunnel, uh-meet, TURN relay, return after a network change, «Зв’язок» and server windows.
- `groups-accounts.md` — groups, handover of the controls, cloud account, camera passwords, «Втрачено», licences, distribution.
- `control-fc.md` — «Пульт», control over IP, CRSF/MSP, search of the flight controller and its data through the agent.
- `video.md` — presets, «Авто», losses, picture, camera 2. `video-target.md` — «Зона», «Супровід об’єкта», zoom window.
  `video-recording.md` — recording, broadcast, sound.
- `osd-ui.md` — OSD, windows, flight summary, camera ⚙, «Пристрої», home screen, landing zone.
- `camera-firmware.md` — Uhiles, agent, preparing and flashing a camera, camera id, black box, UART/CH341A.
- `testing.md` — CI (paths, shards, flakes), virtual camera, test day, flight recorder, what is not verified yet.
- `misc.md` — PC stays on in flight, ideas the owner does not want, screen stalls.
- `code-audit-2026-12-15.md`, `firmware-audit-2026-12-15.md`, `roadmap-archive-2026-12-19.md`, `docs/archive/` — history.
