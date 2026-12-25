---
name: bench
description: Check a release or a change on the owner's real drone on the bench (no propellers) - what Claude runs and measures alone, what is asked of the owner, where results go.
---

# Bench check on the real drone

Safety, never cut: propellers off, a fan on the camera, nobody else flies this drone now. ARM, motors, the radio, power and
cables are in the owner's hands only, one action per message, and you read the result yourself. The CH341A programmer and any
risky flashing only on his word.

1. Ask him once: power the drone, propellers off. State what you will do and about how long the drone stays on.
2. Evidence before: `python tools/test_day/collect.py --label start` (reads only; the camera's address with `--host`). The commands are in
   `tools/test_day/README_UA.md`.
3. Run what you can alone: the station's own screens, link cuts by script, restarts, recording, the black box
   (`Documents\FPV Uhyliant\Чорна скринька`), the camera's `/metrics` and logs. Measure, do not judge by eye.
4. Then the steps that need his hands, together. Motors last.
5. `collect.py --label end`, compare. Put every setting you changed back.
6. Results: the page «Автоперевірка на дроні» (https://claude.ai/artifact/4X6MEz2bXtT8mkSaL8aQzh; a new group, never over old rows) and
   `docs/notes/testing.md`. Say apart what was measured, what was seen and what was not checked.
7. Every fault found gets its cause and a line in the plan. A fault in the controls stops the next step.
