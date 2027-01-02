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

## Scenarios: start here, before any script of your own

`python tools/test_day/scenario.py watch --home` (add `--host CAMERA` for the camera itself): reads only, about a minute, every PC of
the local `pcs.json` over the same time, a report in Ukrainian with good / fault / not checked. Run it before, during and after each
step. `windows` tries the windows of a running trial station, `start --cycles N` starts and closes its own one, `handover` times who
steers while the owner hands the controls over, `virtual --host VCAM` needs no drone. Settings, limits and what stays for the owner's
hands: top of `tools/test_day/README_UA.md`. A check that is missing = add it there with its limit and a test, not a one-off script.
Two PCs: `start` and `windows` only when nobody else is using that PC; nothing of the kind while the owner flies.

## The trial station's windows by commands (not a release: it has no such thing)

A trial station X.Y.Z-rcN lets you open, press, scroll and photograph its own windows by itself, also when they are behind others:
never the owner's mouse or main screen. Build: `gh workflow run trial-build.yml --ref BRANCH -f version=X.Y.Z-rcN`, then the run's artifact.

1. Start it. Its data are its own (`FPV-Uhyliant-Trial` in `LOCALAPPDATA`), its settings (OSD, map, window) too; a clean one for each check =
   another `$env:LOCALAPPDATA` before the program and the commands alike. The first start opens on the second display, or as a window.
   Shared: the cameras' passwords in Windows. `cameraSettings` also starts the agent on that camera (its state only, no controls).
2. `python tools/trial_ctl.py state`, then `items` (`+` may be pressed, `-` may not), `open station:osd`, `press homeThemeToggle`,
   `wheel hardwareScroll 3`, `escape`, `close devices`, `picture file.png`. A wrong name prints the list; exit code 1 = refused, with the reason.
3. It refuses, and must: motors on or not known (also a flight whose flight controller tells nothing, and after a flight left so: until its data say «off» or a person starts the trial station again), this station's radio steering the drone, also disarmed (until the control is switched off or the flight is left), a button of the mouse held, a button under another window, everything that changes the
   drone, the camera, passwords or controls, and offering, accepting or taking over a handover. Refused = the owner does it by hand. Never get it done another way, never widen
   `tools/trial_station/trial_rules.py` in passing.
4. A flight (owner, 2026-12-31): `press cameraFly` opens it, `press flightBarLeave` leaves it. Opening takes up to 15 s: that camera's
   agent is asked first, and it goes on only when its flight controller says «off». Refused with a radio on that PC, when the button leads
   to an update of the camera, when the controller tells nothing (a CRSF-only one never does), and while another station runs on that
   PC. **Never use the trial on a PC whose installed station is flying:** they share its network and ports. Up to rc10 both were also
   one station to the camera, so opening the camera's ⚙ in the trial could take the controls away; from rc11 the trial has the
   agent's keys of its own («PC-trial» on the other screens), proven by tests only, not on a real camera yet.
   The trial keeps its session on the camera after «Вийти» too: close it before the installed station is started there. One trial at a time.
   **No radio may be plugged into that PC while the flight is open:** the station would switch its controls on by itself.
5. The video preset of camera 1 in an open flight (the check of «Авто»): `press flightBarStream1`, then `press flightBarPresetAuto`,
   `flightBarPresetAuto2`, `flightBarPreset6` or `flightBarPreset9`; the answer's `before` names the one a person had set, and it may be
   pressed too: put it back at the end. After a numbered one the list stays open: `escape`.
   Refused while a person's own − / + values or no preset at all are set: they could not be put back; a person chooses a preset first. Not with a radio on that PC: the controls come on by themselves and the test mode shuts.
6. Put back what you switched (theme, folded rows, the flight bar) and close what you opened.
7. `items` and pictures may show addresses, mail, coordinates and names: keep them on this PC, never in the public repository.
