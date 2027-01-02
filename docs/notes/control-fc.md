# Control over IP, flight controller, CRSF/MSP, agent FC data

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- THE STATION SETS THE RADIO ITSELF (owner 2026-12-28; `radio_settings.py`, `radio_drive.py`, `radio_setup.py`, guide «Пульт» in `InstructionsPanel.qml`).
  NOT ONE REAL RADIO YET. While an EdgeTX radio is connected as «USB Storage (SD)» the station, after the script, writes USB-VCP = LUA and one
  global function (ON · Lua Script · uhpult) into `RADIO/radio.yml`: 2 steps instead of 5. The 3 others appear only with a reason.
  * ALLOWED: EdgeTX 2.11.4-2.11.9 and 2.12.1-2.12.6 (the same lines, order, checksum and spare file in the source of each; x.y.0 is out, a
    test build says the same number), boards whose firmware has a USB serial port (`BOARDS`; X7, X9, X-Lite, T8, T12, TX12, Commando 8 have none).
    A new version: read its source, add it to `VERSIONS`.
  * ANYTHING ELSE = nothing written, the reason and the manual steps: a wrong checksum, an unknown line, VCP used for something else, LUA on another
    port, no free slot, a uhpult function that is off, Global Functions off, little room, two radios, a card Windows gives no number for.
  * THE WAY: RADIO and MODELS copied to `%LOCALAPPDATA%/FPV-Uhyliant/radio-backups/<number>` and compared; the pilot's file put as the radio's own
    spare (`radio_new.yml`); the new file written under a temporary name, read back past Windows' memory, renamed, read again; the card ejected.
    The old checksum stays and `manuallyEdited: 1` tells the radio to take the file. A cut file WITH that mark is accepted with settings lost:
    never write straight into `radio.yml`. The spare never has the mark: EdgeTX before 2.11.9 / 2.12.6 saves such a spare with a wrong checksum
    and loses everything at the start after next (read in the source).
  * THE UNDO (one button, only while the radio is there as a drive): the very same file if the radio has not read ours yet, otherwise only our lines are
    taken out of the file as it is NOW, so later changes stay. It works for the change it was offered for, never for another radio. The script file
    stays on the card, and the station does not set that radio up again by itself, also when the pilot took the settings away on the radio.
    `radio_error.yml` = the radio refused our file: the whole old file is offered only while the sticks have EdgeTX's empty calibration
    (1023 / 1008 / 1008), never over a new one; then `before.yml` in the copies is the only way back.
  * LIMITS: a second radio with a copied card has the same volume number and looks like the first one calibrated anew: manual steps with the words
    «після станції ці налаштування змінили». An older file named `radio_new.yml` on the card is replaced.
  * PROVEN with EdgeTX's own reader and writer (POCKET, 2.11.4 and 2.12.6, built on the PC): our file and the undo file are accepted, calibration and
    switches the same; missing, empty, cut or refused `radio.yml` = the spare is taken, byte for byte. ONLY READ: every other version and board,
    the colour radios (TX16S) too. NOT TRIED: a real card, the eject, Windows' calls on a removable drive.
  * THE CHECK ON A REAL RADIO, in this order, propellers off, the drone without power; stop at the first difference:
    1. Write down the EdgeTX version; photos of SYS → Hardware (calibration, USB-VCP) and Global Functions.
    2. «USB Storage», the station CLOSED: copy the whole card to the PC by hand, compare it. This copy, not the station's, is the way back.
    3. A radio nobody flies, or an SD card copied for the test, goes first; the owner's own radio last.
    4. The station open, «Інструкції» → «Пульт»: connect as storage. Expected: «Пульт налаштовано», the drive gone from Windows by itself.
    5. Before unplugging: the station's copy in `radio-backups` is the same as the one of point 2 (RADIO, MODELS).
    6. Unplug, switch the radio off and on: no warning, no «calibrate»; compare with the photos: only USB-VCP and one function are new;
       the sticks and every switch in the channel monitor. No `radio_error.yml` on the card.
    7. «USB Serial»: all channels in «Пульт».
    8. Storage again: nothing is written («✓», the button is there). Change the volume on the radio, storage again, press the button, off and on:
       USB-VCP and the function as on the photos, the volume stays changed.
    9. Storage again: nothing written, manual steps «повернуто, як було».
    10. Only after all that, on the test card: the cable pulled during «Не відключайте кабель», the radio must start with its calibration.
- CROSSED STICKS ARE TOLD (radio audit 2026-12-28, fault 1; `stick_axes.py`). `rc_readback` accepts the four sticks in any order, so a radio with another
  channel order flew with every line green. Now one stick moved alone is looked for in the controller's own channels; two answers at least 3 s apart = a red
  line «Летіти небезпечно · крен і рискання переплутані» in «Обладнання». A warning only, on the ground only: it never touches the controls. The stick seen
  on its own axis takes it back. Betaflight / INAV: MSP_RC is always roll, pitch, yaw, throttle. ArduPilot: only the yaw (RCMAP_YAW); roll, pitch and
  throttle need three more parameters in the agent's list (`MAV_PARAMS`, firmware). Anything else, CRSF alone, a joystick or an old script: nothing is said.
  LIMITS: over MSP the station gets new channels only every 3.5 s, so it is found surely only when each stick is moved for about 6 s with the others
  still (simulated: half of the time in 18 s, at most 54 s; quick flicks or a «slow» set on the radio may stay unnamed; answers over 2 s old may rarely name a wrong pair: 5 of 120 simulated runs); quick checks of 1.5 s per stick may miss it. «Nothing said» is not «checked and right».
- A NEW RADIO, WORDS AND LOOKS (radio package, second part, #1008, 2026-12-28; only simulated; `controller_serial.py`, `controller_actions.py`,
  `radio_setup.py`, both windows' QML). Nothing about when the controls come on, what is sent, or ARM has changed.
  * ARM IN WORDS: never «опустіть / вгору», always «вимкніть ARM тумблером на пульті». EdgeTX: a switch up is −100 %, so a direction told
    some pilots to arm. `test_control_off.py` looks through every text of the station.
  * A PORT WITHOUT OUR FRAMES: the USB id is the same for a radio and an STM32 flight controller, so the words are «якщо це пульт, він
    підключений, але ще не налаштований: …» with the settings and «Як налаштувати пульт». No guess «це польотник».
  * FOREIGN DATA ON A PORT (radio in CLI, a flight controller): looked at again after 7 s, for 0.5 s (the first time 2 s), only while «Пульт» or «Інструкції» is open
    (`setWatched`), otherwise after 60 s, counted from when the port was let go: a flight controller's port should rarely be opened.
  * A GAMEPAD no longer hides the radio's own problem («лише джойстик» + what to do on the radio); it does not tick step 4 either.
  * TWO DEVICES: while the radio is read and a window is open, the ports are listed every 5 s in one long-lived thread
    (`PortLister`: begun by the first such window with `start_new_thread`, which does not wait; the next windows only wake it; the quit ends it); the card says which port is read and which one is not used. The other port is never opened. LIMIT: two radios that are both joysticks are not told.
  * THE THREAD THAT READS THE STICKS (`poll()`) starts no thread and waits for none: `Thread.start()` waits until the new thread runs, a slow start
    of 1.5 s was 1.5 s without channels (found by the review of #1008; the second PC, 2026-12-28: `Thread.start()` held
    the screen 1.45 s and 5.24 s in the first 20 s). The joystick's reader is begun at the station's start for the same reason. Without pyserial the same lister of the open window (`PortLister`) finds the port: never `diagnosis()` (screen).
  * AFTER A PAUSE of the radio (> 0.3 s) the port that gave our frames last is opened first, then a port that has just come, then the others: a foreign
    device on an earlier port was held for 2 s instead. Our port is opened again once per pause without waiting for the general look (2 s), so
    several short pauses in a row cost nothing extra. A LONGER PAUSE: our radio's port stays open (opened anew every 10 s) for
    as long as it is plugged in and silent, and the other ports are tried one at a time BESIDE it; the first that gives our frames is the radio. Before
    #1008 a pause over ~2.3 s cost up to 10 s more, depending on the phase. Unplugged, or sending other data = a port like any other. PRICE: another
    program cannot open the port of a radio whose script was switched off, until the radio is plugged in again or the station closes.
  * THE THREAD STOOD STILL (> 0.2 s): what waited in ANY port open since before is dropped (`_Line.read`), also one that gave no frame yet, one
    tried beside a quiet radio, one just plugged in: frames 1.9-3.1 s old came as new, an ARM lowered since could show as raised for up to 0.3 s. A
    port just opened counts too: the thread may stand after pyserial emptied it (price: about one frame after a slow opening). If our frames were
    dropped (`_Line.ours`), the port is known as our radio's from then on: a script that pauses after them is read at once when it sends again, not
    left alone for 10 s. Beside a quiet radio such a port is listened to for 10 s, not 2 (price, needs three ports: a third one that really sends
    waits up to 10 s instead of 1-2). OPEN until a real radio shows it: whether one read empties all that the driver and the radio hold.
  * SEVERAL PORTS WITHOUT OUR FRAMES: what was wrong is kept per port and one is told: the last good one, then `TOLD_FIRST` (busy, error, silent,
    crsf, foreign), so the words do not change by turns; a port that is gone is forgotten at the next look.
  * THE SCRIPT (`radio_setup.py`): the drives and the copying run in one long-lived thread (as `PortLister`; the quit ends it), a cable pulled after
    the renaming = «запис не підтверджено», not «не записано»; Qt is touched by the screen's thread only. A temporary
    file is flushed and read back, then takes the name, and is read again; a refused write is tried 5 times, 2 s apart, then waits for the radio
    to be plugged in again. The tick stays when the radio leaves the storage mode, until the station closes, and speaks of «пульт, який ви підключали як
    флешку»: which radio is plugged in later cannot be known. LIMIT: the reading back may come from Windows' memory, after the flush.
- THE DEAF CRSF RECEIVER (trial 2.1.54-rc1, 2026-12-26, 10:04:38–10:26:56: no command heard, healed by itself). CAUSE, in Betaflight itself:
  `crsfDataReceive()` (`rx/crsf.c`; read in 4.2.11, 4.3.2, 4.4.3, 4.5.1, 4.5.2, 4.5.4, 2025.12.5; fixed in its `master`) knows a new frame by the time
  since the last one's first byte, in SIGNED 32-bit µs. Noise whose length byte is 0 or 1, then a line silent for over 35.8 min (2^31 µs): the time
  reads as negative, every byte is dropped until 71.6 min (2^32 µs) after the noise, and the same half of every next 71.6 min while the line stays silent.
  Restarts of the camera do not help, power off and on does. Proof: the real 4.5.4 function with a simulated clock does exactly this; the
  minute it healed, less two periods, falls inside the 26 s in which the camera got its power; the controls were first switched on at 10:04, 13 min into the deaf
  half; two restarts of the camera in it changed nothing. NOT proven: what made the noise (most likely the camera's pin at power-on; nothing records it).
  REPEATED on the real drone the same evening: deaf at the first controls an hour after power-on, healed to the second as predicted. The PC's load had no part in it.
  FIX: the boot scan's holding process writes one zero byte to the receiver input at once and then every 5 min, with or without a station (`sc_wake`,
  `uhagent.c`; `test_crsf_receiver_awake.py`). Its price: Betaflight counts the byte as an unfinished frame and at the third in a row (controls
  off, every 15 min) sets that UART up again, so the first control frame may be lost; right before a frame it costs one, rarely two. It reaches a camera only with a firmware that has this agent: Uhiles 2.1.54-rc2 and later. An older one: controls on within 35 min of
  power-on, or power off and on. LIMITS: only the port the scan named (`rc=`), so not another firmware's camera; a camera that starts anew inside the deaf half
  cannot end it. CONFIRMED on the drone with rc2 (disarmed, 2026-12-26): no controls for 40 min 40 s after power-on, heard by the first reading 20 s after they
  were switched on, all sticks right.
- BUSY PC (bench 2.1.52, 2026-12-25 00:00–00:05: all of Python stood up to 6.2 s, video gone up to 7 s, controls 1–3 s, four times).
  Found: `fine_timer.raise_this_thread` never worked on a real Windows (2.1.32–2.1.52: the thread's handle cut to 32 bits, error 6;
  its test used a fake kernel32). Now: that is fixed; the whole process is «above normal» without power throttling from «Почати
  політ» to «Вийти» (`pc_priority`, through `pc_power.setFlying`); the recorder has `pcCpuPct`, `pcFreeMb`, `pageFaults`, the stall
  report «увесь ПК: процесор …, вільної пам’яті …». Measure: `tools/virtual_camera/busy_pc.py` (about a minute of full load; never
  while a drone is flown or tested). Run once (owner's
  yes), 2x15 s each, 48 busy processes: control frames, longest gap 129 / 139 ms before, 20 / 30 ms after; over 50 ms 24 / 25 times
  before, never after; video, longest gap 527 / 958 ms before, 68 / 62 ms after. The stalls of 1–8 s themselves were NOT
  reproduced (memory was not loaded): the new figures of the PC will tell the next time.
- BUSY PC, THE STALLS OF SECONDS (fault 6 of 2.1.54-rc1, 2026-12-26). Cause: «Мережа ПК» read the PC's adapters every 5 s of a flight through
  `psutil.net_if_stats()`. It keeps Python's lock while a Windows service answers, and that service waits for the processor behind the
  other programs: 11 ms on a calm PC, up to 3.9 s with 36 busy processes. All of Python stands: controls, video, radio, screen. No priority
  of the station helps, because it is not the station that waits for the processor. Now `pc_adapters.read()` asks Windows through ctypes,
  which gives the lock back (longest hold 3–12 ms under the same load; the asking thread itself waits up to 0.23 s, so never ask on the
  screen's thread). A test forbids psutil's network calls in the station.
  The whole station with the virtual camera, about 17 s of full load. Before (two runs, 36 busy processes): longest gap of the control
  loop 0.8 / 3.4 s, of the video 1.2 / 3.5 s, camera's answer up to 1.4 / 3.9 s old. After (36, then 48): control 0.08 / 0.08 s,
  video 0.15 / 0.09 s at 30 fps, answer up to 0.45 / 0.48 s, «answering» never lost.
  CONFIRMED on the drone (2.1.54-rc2, 36 busy processes, twice 45 s): 12–16 fps of 15, longest video gap 0.24 s, answer at most 21 ms old. Whether the
  controller heard every command then was not measured. NOT repaired: in the same record, 12:32:45–12:33:10, the PC's free memory fell to 0.7–350 MB, Windows took
  the station's memory away (887 → 202 MB) and Python stood while it was read back from the disk: next entry.
  `busy_pc.py` runs only parts of the station, without «Мережа ПК», and so never showed this fault.
- THE PC'S MEMORY RUNS OUT (rc1 above). REPAIR BY MICROSOFT'S PROMISE, NOT PROVEN on a PC really out of memory. From «Почати політ» to «Вийти» the
  process has a HARD minimum working set (`pc_memory`, through `pc_power.setFlying`): Windows «will not» take it below. A soft one (the
  ordinary call) promises nothing when memory is short. No administrator. It follows what the station uses + 128 MB, every 2 s, at most a
  quarter of the PC's memory; a refusal (1450) = a smaller step, recorded:
  the start in `pc-hold` (`memory`: `keptMb`, `error`; -1 = could not ask, -2 = no thread), every later change as an event `pc-memory`.
  Measured on one process (Windows 11, 16 GB): the call 0.02–0.2 ms; a maximum below what the process has empties it AT ONCE (302 → 3 MB with Windows' default), so
  the maximum is always the whole memory, also in giving back. Not taken: `VirtualLock` (every block by itself, new ones not), memory
  priority (cannot go above the normal one everybody has).
  WHY NOT PROVEN: `busy_pc.py --hogs 0 --trim-s 1.7` empties the station's own process, 119 → 3 MB, seven times in 12 s: control at most 22 ms, video 34 ms, the
  same with the repair. So losing the pages costs nothing while they are still in the PC's memory; the seconds are the disk alone, and only a PC
  really out of memory reads from it. And an emptying on purpose (`EmptyWorkingSet`, «memory cleaners») goes past a hard minimum.
  THE TEST THAT WOULD PROVE IT, not run: a PC where nobody works, its owner's word, no drone, no station open, about a minute:
  `python tools/virtual_camera/busy_pc.py --hogs 0.25 --eat-mb 32000 --leave-mb 100 --seconds 25 --variants priority,flight` (`--eat-mb` = twice the PC's memory).
  `priority` = as rc2, `flight` = the repair. Proven if in `priority` `stationMb` falls and `control` / `video` `maxMs` grow, and in `flight` they do not.
  If `priority` does not fall either, the memory was not short enough: it says nothing.
- ONE NAME, «ФЕЙЛСЕЙВ ДРОНА» (owner 2026-12-25, bench 2.1.53). Under «Без сигналу», for every controller: «Спрацює фейлсейв
  дрона.» No action, throttle or seconds: Betaflight's «Land» is no landing, his drone climbs on it. The reading of what the
  controller does (#946: MSP 75, FS_LONG_ACTN, FS_ACTION, Q_ENABLE) is removed; the three stay in the list of parameters, its order
  is agreed with the agent. The warning about a controller that would not notice the loss stays, it never blocks.
- NO ANSWER FROM THE CAMERA IS NOT «THE CONTROLS ARE LOST» (bench 2.1.53, F10: only camera → PC was cut, the drone flew by the sticks).
  The bar, the message line, «Пульт» and «Обладнання» say «немає відповіді від камери: невідомо, чи …»; red stays, ARM as before.
- THE CONTROLS LATE AFTER A CAMERA'S START (bench 2.1.53, F2: 12–15 s). Every SSH step to a camera younger than 120 s takes a turn of
  0.5 s; the agent's start waited among a dozen side questions, and the camera's own agent, already answering, was not asked. Now
  `camera_pace.first(host)`: the start's steps go first, the others wait (15 s at most); an agent that answers makes the start
  needless (`_repair_not_needed`). NOT measured on the drone.
- WHEN MAY THE DRONE BE TAKEN (owner's choice 2026-12-31; needs the camera agent of 2.1.54; NOT tried on the drone): the pilot's
  station wholly silent, or on the line but no channels taken from it (radio unplugged or dead, «Вийти» in the air) = 20 s in both cases
  (it was 10 and 30 s for some hours). Who takes it needs a radio: the agent wants channels of theirs not older than 1 s (`ch_ms`). One rule in two places: `pilot_left` in uhagent.c (`takeover_ms`)
  and `taken_by_time` in camera_agent_wire.py (`TAKEOVER_S`, `TAKEOVER_IDLE_S`). The agent decides; the station
  only counts for its texts. An agent before 2.1.54 says no «uh_steer» and knows its own 10 s of silence alone: the station then speaks
  of nothing else.
- «ТРИМАТИ» UP TO 600 s (owner 2026-12-24: «600»; the default 3 s and the saved values stay). Needs a new camera firmware. NOT
  tried on the drone.
  * Agent: `hold_of` in uhagent.c. The old field (value 11, `hold_ms=`) never carries more than 10 s, the longer time goes in value
    13 (0.1 s; value 12 = 0 without a port) and `hold_long_ms=`; an older agent does not look there. It counts only while the old
    field is at 10 s and it is ≤ 600 s; a number out of range or unreadable = the shorter time. `uh_hold <ms>` in the status = the time in use.
  * An older agent holds 10 s at most: the station says so under the choice (`holdNote`), in plain text.
  * The pilot's text under the choice is the owner's, the same for every number; no warning, question or colour (his decision).
  * The hold and the takeover: another station of the group may take the drone although the hold goes on, after 20 s without
    the pilot's commands (see «WHEN MAY THE DRONE BE TAKEN»).
    THE HOLD IS THE TIME OF THE PILOT WHOSE STICKS THEY ARE: the new pilot's own time comes in its claim (types 8 and 10, two
    values) and counts from its first channels; an older station says none = 3 s at most (and not over the former pilot's) until its
    first full request. The former pilot's kept sticks live for his own hold, neither longer nor cut by the new one's.
  * The hold and ARM: the last sticks include the ARM switch. A drone on the ground with ARM up keeps its motors on for the whole
    hold; the ARM guard of the station works only once the station is back.
  * The same agent now also passes MSP 75 (FAILSAFE_CONFIG) and FS_LONG_ACTN / FS_ACTION / Q_ENABLE: read only.
- CONTROL ONLY FROM THE FLIGHT SCREEN (owner 2026-12-24: «головне правило - керування тільки в польотному екрані, якщо станція
  вилетіла то ніякого керування»; «після «Вийти» припиняти команди одразу», also with «Тримати»). NOT tried on the drone. It
  replaces the rule of 2026-12-17 (frames from the home screen while the drone is known armed).
  * `_frames_allowed`: only while that camera's flight screen is open, whatever the arm state.
  * `_leave_control`: leaving (home or another camera) switches the control bit off at once; the request goes every 0.1 s until the
    agent confirms (5 s at most), then 2x/s as ever with the same bit. The agent then writes NOTHING to the controller (no neutral,
    no zeros) and drops its queue: the flight controller sees a lost signal. A confirmed quit of the station: `_off_at_close`.
  * Back in the flight screen, the drone left maybe in the air: on again at once (`_back_in_flight`), the first frame = the sticks as
    they are now, ARM guarded as ever. Left on the ground: the usual switch-on.
  * Unchanged: a lost link and a crashed station (the hold goes on as chosen), the station reopened in flight, the handover.
  * An agent that cannot switch (`switchable` false, control=1): no more frames, but «Тримати» runs to its end there; the question
    before leaving says so. On the known ground it is started again without the controls.

- A WARNING WHERE THE CONTROLLER WOULD NOT NOTICE THE LOSS (2026-12-24, for 2.1.52; station + a new agent; read in the
  firmwares' sources, NOT tried in a SITL or on a drone; `fc_failsafe.py` has every source, tests `test_fc_failsafe.py`,
  `drone_e2e.run_control`):
  * OWNER'S DECISION 2026-12-24 (page «Не давати керувати, якщо польотник не захистить дрон після втрати зв’язку?»: «НІ»,
    «лише попередження»): the controls are never refused, delayed or switched off for it. Do not propose the refusal again.
  * RED before ARM (controls on, drone known disarmed; «Обладнання» says «Летіти небезпечно · …», the message line what happens
    and what to change): Betaflight < 2026.6.1 with the MSP OVERRIDE mode assigned (also always on) and the channels by MSP;
    ArduCopter / Rover with FS_THR_ENABLE = 0; ArduPlane with THR_FAILSAFE other than 1 (its sticks go to the centre, but it
    does not come back). ArduPilot also when the channels go to its CRSF input. Changed in the controller = the line goes.
  * Not that fault: INAV (its MSP RC OVERRIDE looks at the age), PX4 from 1.12.
  * AMBER «Невідомо, чи помітить польотник втрату зв’язку»: an older agent refuses the two new parameters, the controller does
    not answer, an unknown firmware, a mode 50 without a range (perhaps linked). While it is still being asked
    (≤ `ARM_MAP_WAIT_S`) «Обладнання» says «Перевіряю обладнання…»; the controls are on already.
  * In flight or with the armed state unknown: no line of it. A real «Керування втрачено» is never hidden by it.
  * Agent: `FS_THR_ENABLE`, `THR_FAILSAFE` at the END of `MAV_PARAMS` (= `fc_switches.MAV_PARAM_NAMES`); reads only.
  LEFT: PX4 ≤ 1.11 with NAV_RCL_ACT = 0; ArduSub (always amber).
- AUDIT 2.1.48, FLIGHT SAFETY (2026-12-23, for 2.1.49; station + agent; NOT verified on a drone or two PCs; tests named per item):
  * F1 + F2, A SECOND STATION NEVER STOPS AN AGENT THAT FLIES OR MAY FLY (`test_agent_guard.py`, `test_agent_guard_shell.py`,
    e2e «12п» `stranger_station`). «Could not read the session» is its own result (looked at again), never «nobody here».
    `agent_guard` is asked in the same shell command as every kill and start; it ends it with foreign / armed / starting. A parked
    agent its own station took back is marked in use (`unpark_command`, the controls wait ≤ 3 s for it). A parked one is replaced
    only after its station is silent ≥ 90 s (10 s on the known ground for a reader).
  * U1, THE HANDOVER compares throttle with throttle (`arm_block.drone_throttle`): MSP_RC is always roll, pitch, YAW, THROTTLE;
    MAVLink RC_CHANNELS is in the radio's own order (`ControllerActions.throttleChannel`).
    ON THE GROUND ONLY ARM COUNTS (2026-12-31, two PCs, 2.1.54-rc9; not on hardware yet): with no pilot's radio the read-back is the
    controller's own start value (Betaflight / INAV source: 1500 on every AUX, ARM off; ArduPilot 0), which a two-position switch never
    meets, so nobody could take the drone. KNOWN disarmed: modes are not compared, ARM on is always refused, also when the read-back
    says ARM on (Betaflight keeps the last pilot's switches after a lost link; the station said «увімкніть ARM» there). Why not «only
    when the pilot gives no channels»: the reader cannot see that. A «disarmed» > 1.5 s older than the channels = not known. Read-back
    and arm state disagree on ARM = wait for an arm state 1.1 s newer (`_arm_unsettled`, INAV stops the motors up to 1 s after the switch: the pilot may be arming or disarming this moment). ARM switch
    not named yet (`fcSwitchesKnown`, ArduPilot: up to a minute on a reader) or never (MODE_RANGES refused, PX4): every AUX not named is compared,
    nothing read back = refused on the ground, not known in the air (PX4 with no receiver, a controller that sends RC_CHANNELS_RAW only, which nothing here decodes;
    main took it blind). OPEN: decode RC_CHANNELS_RAW; Betaflight over MAVLink not checked. «Every AUX low = take it» was tried and is wrong: ARM may be on at the low end, and a radio sends unused channels as 1500.
    MAVLink's `rcChannelsAt` was always None until 2026-12-31 (`_rc_at` now): every rule by the age of the channels was dead on ArduPilot.
    WHO MAY TAKE THE DRONE (`arm_block.handover_why`; every row is played from raw bytes in `test_handover_table.py`). «ARM named» =
    `fcArmNamed`, said by the reader that knows the protocol, not «the whole list came».
    IN THE AIR (motors on or not known; coordinator, 2027-01-01, fifth to seventh review of PR 1085), every switch in this order:
    1. Read, and in another place than ours. «Прийняти»: NO. «Забрати»: NO too while an end of a switch (988 / 2012) is the drone's place (`can_be_set`),
       whatever the function is called (seventh review: a question let «стоп моторів», DISARM, interlock, parachute, KILLSWITCH through; a list of
       dangerous functions would miss the next one). ONE QUESTION when we send 1480-1520 (no such switch on this radio, or it stands in the
       middle: the text says to set it first), when the drone holds a place no end reaches, or never had the channel. Every question BEGINS with «Мотори можуть
       зупинитися, і дрон упаде»; only the flight modes' channel with no other function on it speaks of the mode alone. ARM is stricter: 1500 is no
       «no switch» for a Betaflight / INAV, and «as the drone» is on or off. The place named is always the drone's («у дрона внизу (988), у вас вгорі
       (2012)»), never «up», «down» or «switch ARM on» by what a function means: a switch may be reversed (RCn_REVERSED), and the station does not
       know. ArduPilot's ARM with OUR switch in the middle = the same as the drone's: `do_aux_function_armdisarm` does nothing on MIDDLE
       (4.0.7, 4.6.3, Rover 4.5.7), reversed too. The drone in the middle and ours high = «Прийняти» no, «Забрати» a question: reversed, high stops the motors.
    2. «Disarmed» was the last word, under 60 s ago, and this radio's ARM (named, or what may be it, not as the drone's) could start the motors: NO
       for both, never a question.
    3. Something is not known (a channel never seen, a name not read, no channels, no arm state, ARM read low): «Прийняти» NO, the pilot flies on;
       «Забрати» ONE QUESTION (`arm_block.Ask`): each such channel, its function, the drone's place or «невідомо», ours, what ARM may do, the
       flight mode now. Names still coming: «зачекайте», 5 s at most. «Прийняти» passes where all that was read is equal and only the name of ARM is missing.
    The second press counts for the same question, camera and kind, with every switch of both radios within 25 µs of where it stood, 1-15 s after the first;
    a question about the throttle: as long as ours is not over 100 µs further from the drone's than at that press (`Ask.gap`; nearer or trembling = the same);
    the window closed or «Ні» = asked anew (`_ask_key`, `_same_ask`, `forgetAsked`).
    PLACES (`_same_place`): three for an ArduPilot's named function (1200, 1800), six for its mode channel, both where a function stands on it too; 25 µs
    over an edge is the same place. A slider (`slide`, `ARDU_SLIDERS`) AND within 100 µs: every value between moves something. Looked up in ArduPilot master,
    Copter 4.0-4.6, Plane, Rover, Sub (who reads `find_channel_for_option` by its value, not `read_3pos_switch`): 200-220, 45 winch, 32 interlock (a
    helicopter's rotor speed with H_RSC_MODE 1), a script's 300-315; an option without a name here counts as one too. OPEN: what has no
    RCn_OPTION at all is not seen: Copter's knob on channel 6 (TUNE, up to 4.6), Plane's ICE_START_CHAN up to 4.5, a script that reads a channel by its number. Betaflight / INAV with its list: the same SET OF MODES is on (`onUs`, each mode's own range), however far
    apart. Nobody said what is there (PX4, list refused, ARM may be linked): by every one of those edges and PX4's six the same, AND within 100 µs, as
    main. The throttle and the ground: 100 µs. Two places called alike («вгорі» / «вгорі») are shown with their µs. Our switch already past 1225 / 1775
    toward the end that is the drone's place = maybe a radio with short end points: «Забрати» asks there, a refusal would never end.
    THE PILOT IS GONE, NO RECEIVER: an ArduPilot does not go to zeros. `RC_Channels::read_input()` returns when there is neither a receiver's frame nor a
    new override, so RC_CHANNELS repeats his last values for ever (read in Copter 4.0.7, 4.5.7, 4.6.0, Plane 4.5.7, Rover 4.5.7); zeros come only for
    a channel its receiver does not have, or after an override of 0 on 4.0. For the switches that is the truth, they stand there. For the
    throttle it depends: copter and rover with FS_THR_ENABLE 0 fly on with it; with another value the failsafe acts and it counts no more; a plane cuts it
    after 1 s in every case, but with THR_FAILSAFE 0 / 2 stays in its mode. The station knows that the values are old by rcReceived 0 and an agent neither active nor holding.
    A question, not a refusal: the drone flies without a pilot, and a stick set to the mark costs time.
    «THE DRONE HAS» = `arm_block.stands`: the value read now, else the last real one (800–2200) of this start of this controller (`rcHeld`, MAVLink),
    else never seen. ArduPilot's RC_Channel::read_3pos_switch / read_6pos_switch refuse a value outside (800, 2200) (4.0: 900) and read_aux returns:
    the switch keeps its place after the last pilot's overrides end (3 s; «Забрати» comes after 20 s). No channels for 3 s (Betaflight / INAV 8 s, `MSP_RC_HELD_S`: MSP_RC is asked once in 3.5 s and one answer may be lost) = nothing is known,
    also afterwards; the controller's clock against ours tells a restart inside a gap. `read_mode_switch` sets a mode only when the place CHANGES
    (4.0.7, 4.6.3): an equal place leaves a failsafe's RTL on. FLTMODEn are not read, so the question names the present mode and the place only.

    | Controller, how ARM is known | Motors | What this station saw | Answer |
    |---|---|---|---|
    | any, ARM named | off (≤ 1.5 s older than the channels) | - | ARM (PREARM too) low: yes, modes not compared. ARM up: no |
    | ArduPilot, all 16 RCn_OPTION read, none is ARM | off | - | yes (the stick arms it) |
    | ArduPilot, options still coming | off | - | an AUX not named, raised here or on the drone = as the drone's, else no (none came yet: every AUX) |
    | ArduPilot, any other RCn_OPTION on a switch | off | - | drone shows it raised: in the same place (low / middle / high); else low |
    | Betaflight / INAV, the list has no ARM switch, or Betaflight's ARM may also follow a linked mode | off | - | every AUX but the ARM switch as the drone's |
    | list refused, PX4 | off | channels shown | every AUX as the drone's; no channels = no |
    | ARM named | on | ARM read up | ARM, modes and throttle as the drone's |
    | any, a flight mode on the ARM switch too (`modeToo`) | on or not known | ARM read up | that switch as the drone's, not only «on» |
    | any, ARM named | on | ARM read low, why was not seen (a failsafe's own value, joined later, a gap) | not known |
    | ArduPilot | on, ARM read low | «disarmed» → «armed» with ARM low all the time, no gap > 2.5 s (`rcSinceArmed`) | armed by the stick: ARM low, the rest as the drone's |
    | Betaflight / INAV with no sure ARM; list refused; PX4; ArduPilot, options still coming | on or not known | every AUX as the drone's, one of them up | «Прийняти» yes, «Забрати» question |
    | the same | on or not known | an AUX apart, or never seen | «Прийняти» no; «Забрати» no while this radio can set it so, else a question |
    | the same | on or not known | every AUX low, or never seen | not known |
    | Betaflight / INAV, the list not here yet | on or not known | - | not known: it comes, or is refused, within seconds |
    | ArduPilot, a switch of the list | on or not known | never seen with a value | not known |
    | any | on or not known | «Забрати» while the agent is still active / holds («Тримати» > 10 s) | the throttle as the drone's too |
    | ArduPilot without a receiver, FS_THR_ENABLE 0, THR_FAILSAFE 0 / 2, or not read | on or not known | «Забрати», nobody steers, our throttle > 100 µs from the last one shown | question |
    | any | not known | - | as with the motors on, and «Забрати» is a question; the last word «off» ≤ 60 s ago and ARM up: no |
    | any | on or not known | no channels for 3 s (MSP 8 s), or the data are another camera's drone | not known |
    | Betaflight / INAV | off | - | throttle below 1050 too (INAV `fixed_wing_auto_arm` + MOTORSTOP arms by it from `min_check` on, 1100 by default) |
    | ArduPilot, all read, no ARM switch | on, armed by the stick | - | the modes named in the list as the drone's, for «Прийняти» the throttle too |

    THE PILOT'S OWN FRAMES (same test file, ArduPilot's bytes; the rest in `test_arm_after_restart.py`): his radio away >= 1 s and back with ARM up =
    nothing goes until ARM is seen down when the drone is surely disarmed (`_raised_in_gap`; PREARM alone does not count), at once when armed or not
    known; an old hold of «Заборона арму» ends with the controls (`_ban_forget`): taken again in the air, ARM goes as it is.
    Other functions act without ARM (ICE starter, turtle arms by the throttle, parachute, a relay on the ignition) and the new radio's first frame flips them.
    Betaflight's linked ARM is an empty slot of MSP_MODE_RANGES with
    id 0, the same bytes as an unused slot; `msp_arm_named` takes one standing before a used slot for a link.
    OPEN: PX4 WITHOUT A RECEIVER ON THE GROUND CANNOT BE HANDED OVER (it shows neither switches nor channels; main took it blind);
    Betaflight / INAV with no sure ARM switch and 1500 read back on every AUX: a two-position switch cannot meet it, a dead end without the
    pilot's radio; on the ground an ArduPilot function on a channel the new radio has no switch for (it sends 1500), or read back in the middle: refused, as on main; in the air a radio with no ARM switch at all against a Betaflight / INAV ARM that is on: refused, its first frame would stop the motors; PX4 in the air, or any list refused: nothing reads up = ARM reads low, maybe a failsafe's own value, so an AUX apart is a question, not an advice; PX4 that tells 8 channels against a radio of 16: «Прийняти» no; every switch low = «Прийняти» no, «Забрати» always asks; a claim lost on the way needs another press; INAV with
    `min_check` under 1050 or REVERSIBLE_MOTORS (low = the middle) may still arm by the throttle; «Опустіть газ» before the station has learned the
    stick order of a TAER radio (a few full throttle strokes teach it), and always with a reversed throttle output, a dead end;
    an engine switch set by ICE_START_CHAN (older ArduPlane) or a plain pass-through output (SERVOn_FUNCTION)
    is not read, as on main; turtle as one of FLTMODEn (not read, the mode switch is not compared on the ground; its motors need the throttle raised); a function
    whose LOW acts (gripper release) still fires at the handover; a link in the very last slot (CLI) beside an ARM switch looks unused (MSP_MODE_RANGES_EXTRA, 238, is not read); an
    ArduPilot without a receiver sends chancount 0 with real values: they are read; for «Прийняти» (PR 1092, `_without_receiver`) only once every switch and the mode
    channel is named (FLTMODE_CH 0: refused), and then a raised function must stand as the pilot's on the ground too. An ArduPilot's 16 channels are kept whatever chancount says: it counts only the receiver's
    (`rcReceived`), a switch above them counts in the air too. On the ground «Забрати» takes only the receiver's own channels for switches: what the last pilot
    sent over IP is not. A radio with no switch on a channel sends 1500 there for ever: «Прийняти» stays refused when the drone has that switch elsewhere; «Прийняти» is also refused
    when the new radio gives a named channel the drone never had: hand over from the ground, or «Забрати»; the last value read
    while the receiver was in its failsafe counts as the switch's place; an ArduPilot that never answers
    all RCn_OPTION and shows no channels stays refused on the ground, with the reason and the channels to switch low (PR 1085); a reversed ArduPilot ARM switch (RCn_REVERSED + RC_OPTIONS
    ALLOW_SWITCH_REV) is not known: in the air it comes right by itself, on the ground «ARM low» is asked of it too, as on main; armed by the stick and joined in flight: a question;
    `_arm_guard` and `ArmHold.apply` use the raw `armed is False`, the handover the fresh one: no fault while the state is shown (ARM up with a stale
    «disarmed» is refused before, a hold starts only by `_still_disarmed`); once it was gone the old word still held the drone just taken: `_claim_now` forgets it. NOT PLAYED in the virtual camera: named switches
    and a pilot with no radio (its controller answers no RCn_OPTION), unit tests only. Motors ON or not known: the hint never says «switch ARM off»,
    whatever the read-back shows (failsafe may show ARM low). TAKE-OVER: the pilot silent, nobody asked a Betaflight / INAV, its state was gone (3 s arm, 8 s channels) before
    the 10 s: «Забрати» was always refused. Now a reader asks itself after 3.5 s (`_may_ask`), the agent takes its read-only questions after
    TAKEOVER_MS / 6 (`pilot_quiet`; also from beside an idle pilot that still asks, so nothing goes stale before the 20 s): needs the new agent on the camera, an older one drops them. In the air nothing else
    changed but the words: up to 3 switches at once with both values.
  * F3, «ЗАБОРОНА АРМУ» starts no hold after a frame that may have armed the drone until a «disarmed» ≥ 2 s newer
    (`_still_disarmed`, telemetry `armedAt`; `test_arm_hold_start.py`).
  * F4 + F5 + F9 + F11, «MAY THIS CAMERA BE TOUCHED?» = `camera_touch.CameraTouch` (own arm state, the group's flights, the notes
    of every station on the camera): preparation, re-key, tunnel, update, stock restore, reboot. Every station writes
    `/tmp/uh_station.<id>`, and the old `/tmp/uh_station` for older firmware (never over another station's fresh armed=1).
    A restart of the station (account, group) waits for «disarmed» and then comes by itself (`test_camera_touch.py`).
  * F7, a former reader gets no controls by itself after a camera restart: «Вийти» and «Почати політ» again. F8, a member is not
    removed and a group not deleted while they fly; the text names who flies (`test_group_flying.py`).
  * The camera's own refusals (`uhwg` exit 3 armed, 4 no room) are said in «Обладнання» and tried again later.
  * F6, SLOW PORT (agent; its md5 changes): a frame is written only when at most one is on its way, the queue is emptied on
    stop; the station refuses the controls on a port too slow for its protocol (`test_agent_slow_port.py`).
  * U4 + F13, the drone's own receiver: MSP RSSI counts to 1023; RADIO_STATUS is no receiver; ArduPilot without RSSI is known by
    SYS_STATUS «RC receiver healthy» + its channels. LIMIT: a receiver without RSSI over MSP is not seen. U8, a controller only on
    CRSF: a plain line that a UART with MSP or MAVLink is needed (`test_own_receiver.py`).
  * F12, radio frames that waited in the USB buffer during a stall > 0.2 s are dropped. F14, Alt+F4 at home with an armed drone asks.
  LEFT: a group of this PC that is not the active one is removed without knowing who flies in it; «Видалити акаунт назавжди»
  does not ask who flies; a reboot the pilot confirmed in flight goes on as before.
- CONTROLS AUDIT 2026-12-31, repairs S1, S2, S3, M1 (tests only, no hardware): rows of the table «WHO MAY TAKE THE DRONE» and the paragraph under it.
  KNOWN LIMITS: an ARM switch never named (PX4, MODE_RANGES refused, ArduPilot in its first minute) is not held after a radio gap: an unknown
  switch held could keep a flying drone in its failsafe. An ArduPilot
  too old for RCn_OPTION never completes its list: always the question in the air, unless its start was seen. ARM up and refused for > 4 s, then armed without the switch moved, its data and the radio both gone in that very moment: held
  until the controller says «armed» (`_still_disarmed`).
  «Заборона арму» (`ArmHold.apply`) still counts PREARM as ARM: the ban over, ARM down and PREARM left up = the hold stays until
  PREARM is lowered (ground only, older than these repairs); the hint names PREARM then (`only_prearm`), nothing arms by itself.
  A Betaflight that names PREARM but no ARM range of its own (ARM linked to another mode): «Заборона арму» holds PREARM low, without which
  nothing arms (`arm_block.may_arm`). It starts only on the sure ground, so with PREARM already up it does not start (ARM may have come
  at any moment since, and the same switch may carry a mode of a flying drone); during a ban
  «Обладнання» and the flight bar then say what is held and «Не вмикайте ARM» instead of «станція тримає ARM» (`arm_block.hold_note`; also
  when no ARM switch is known at all).
- BENCH 2.1.47 FIXES, CONTROLS (2026-12-22, for 2.1.48; station only; NOT verified on a real drone; tests
  `test_arm_after_restart.py`, `test_camera_agent_boot.py` (end), `test_agent_take.py` (real agent + serial line)):
  * ARM RAISED WHILE THE CAMERA RESTARTS (bug 2, safety). `camera_agent._arm_guard`, one look for every way the controls come
    back (signed request, the station's own agent, SSH repair, after a hang, the new pilot after a handover, a station opened
    again). The station remembers the controller's last word on ARM (`_arm_word`) and since when frames with ARM up went out:
    (a) known disarmed before, ARM up now → no frame goes, red «вимкніть ARM на пульті» at once (also while the camera is still
        away, before any controller data), the switch down → the controls go on by themselves. No time limit;
    (b) known armed → the first frame goes at once with ARM;
    (c) not known (controller data gone > 5 s before the restart, station just started, ARM raised in the last seconds before
        the camera went silent) → at once with ARM, nothing said. Why: a held frame leaves a flying drone in its failsafe
        and «вимкніть ARM» would make the pilot stop the motors in the air; on the ground the pilot raised the switch
        himself and the controller's own protection is still there.
    The controller says «armed» → any hold ends at that moment. ARM raised while the camera is silent ≥ `ARM_QUIET_S` (1 s) is
    held from the first frame on, also when only the link was gone. The journal says which case it was («агент: керування
    повертається, ARM на пульті увімкнено: …»).
    LIMITS: ARM raised in the first second of the silence counts as (c) (the frame may have been taken); a controller that
    does not name its ARM switch (PX4, CRSF telemetry only) cannot be held.
    That evening ARM was most probably held low by «Заборона арму» (`ArmHold`: the picture was gone before the arm state
    was), not only by Betaflight; it does not help when the picture is back before the controls (43 s way) — there ARM went out.
  * THE FAST WAY WAS SKIPPED (bug 3; cause proven by the recorder and a test): the station's own repair over SSH starts after
    `SILENT_S` (20 s), the camera's agent answered 2 s later, `_controls_back` did nothing while `_busy`. Now the repair is given
    up while it has not changed anything on the camera (`Repair.begin/drop`), and the camera's agent is asked.
  * FOUND ON THE WAY: a repair that failed while the camera's own agent answered was never tried again for a drone known armed or
    not known (that agent is not silent) — the controls did not come back until landing. Now `_ensure` / `_ask_status` look again.
  * «Польотник не бере канали» is not said while only the camera's own status agent runs (it gives the channels to nobody).
  * FOUND BY THE REVIEW OF #885 (same tests; all reproduced first):
    - THE CONTROLS NEVER CAME BACK when the camera's agent took them, or the station's own one started, and the answer was lost
      with the link: it ran with a key the station did not know, «running» = left alone for ever. Now a start with kill=False
      that finds an agent there reads its session file (`READ_SESSION`): this station's own with another key → the controls go
      on through it (`_take_found`), nothing is stopped; another station's, the same key, no file → left alone as before. A
      start that broke off with the controls on is tried again in 5 s, not 60. Real agent on a pseudo-terminal: 6 s. The
      new agent's session file goes to `SESSION_NEXT` and gets its name only in START, after the kill: a link that breaks in
      between leaves the running agent findable.
    - AN AGENT WITHOUT THE CONTROLLER'S PORT IN THE AIR (the port had to wait, «young»): the controls waited for the landing. Now
      it is started again with the port as soon as it may be, armed or not known too, only when the station's record AND the
      agent's own status say it has no port (`_steers_nothing`: nobody steers, so nothing is interrupted). An agent with a
      port is never restarted in the air; not more often than `PORT_RETRY_S` (15 s). ARM raised while that agent runs is held
      as during the restart itself (`_no_port` in `_unheard`): nothing it is sent reaches the controller. LEFT: «once» (that port's speed was already changed in this boot) still waits for
      the next camera start.
    - «Вийти» then «▶» during the restart uses the same word on ARM: known armed = at once (was up to 3 s late), known
      disarmed with ARM raised at home = held and said (it went out after 3 s).
    - THE CAMERA GOES AWAY AGAIN before the controls are fully back (the hang a few seconds after the video, 2.1.47): (a), (b),
      (c) hold at every point (agent answered, asked, taken, first frame, own start under way; 60 cases, 6 with the real agent).
      One hole closed: the controls back, the controller's data silent > 5 s → «disarmed» was forgotten and an ARM raised in
      the second restart went out. Now the word stays while the camera takes this station's frames and none since could have
      armed the drone (`_arm_clean`: switch down, and for ArduPilot ARMING_RUDDER read and the yaw stick not at its arming
      end). No such frames going (home, no radio) → not known after 5 s, as before.
    - A hold is always said, also when the controller shows an RSSI / LQ (`own_receiver`).
    - The new pilot's note on the camera («owner») no longer ends another work's `_busy`; every new key comes with its own first
      number in one step (`_new_key`).
- BENCH 2.1.46 FIXES (2026-12-22, released in 2.1.47; NOT verified on hardware; tests `test_control_off.py`, `test_msp_runtime.py`,
  `test_fc_link.py`, `test_fc_switches.py`, `test_agent_take.py`, `test_camera_agent_boot.py`):
  * ARM SWITCH UP AT THE FIRST «▶»: the station asked which switch is ARM only 14 s into the usual round, so the controls came
    on with the switch up. `msp_runtime.POLL_FIRST` (MODE_RANGES, FC_VARIANT) is asked first at every start of a stream;
    ArduPilot's RCn_OPTION are asked first too (`fc_link.PARAM_ORDER`), a partial list is never taken for the whole.
  * FC DATA AFTER A CAMERA RESTART IN FLIGHT come back at the port known before; a new scan is read beside it. «Обладнання» says
    «чекаю дані польотника» until they are there, never «усе працює».
  * NO 1–2 s GAP AFTER A CAMERA RESTART IN FLIGHT (the owner's addition; needs Uhiles 2.1.47): the agent the image starts at
    boot takes the controls itself. Packet type 11 (`camera_agent_wire.build_take`, `uhagent.c take_request`): only with
    `take=1` in /etc/uhagent.boot, signed with that camera's own boot key, naming the random number of this very start
    (status line `uh_take`), ONE request looked at per start; the port only as the boot scan holds it at that speed; a fresh key
    is derived, the controls stay off until the usual status bit. No answer in 1 s, an older image, a refusal → the station
    starts its own agent over SSH, as before. `S97uhagent` is NOT changed (its comment «never has the controls» is out of
    date). Works from the second start on: the 2.1.47 station must have written the boot config once. Measured with the real
    agent on a pseudo-terminal: the sticks are back 0.12 s after the agent started. After a handover the new pilot's station
    recovers the old way (its key is not the camera's boot key).
  * (Was LEFT, changed for 2.1.48: controls on, the agent without an FC port, the arm state unknown → `_steers_nothing` above.)
- BENCH 2.1.45 FIXES (2026-12-22, released in 2.1.46; NOT verified on hardware; tests `test_control_off.py`,
  `test_control_notice.py`, `test_flight_verdict.py`):
  * CONTROLS OFF ARE NEVER GREEN: `camera_agent.controlOff` {key, level, text, brief, todo} = the radio is fine, but the
    drone does not listen to it and the pilot can change that. ARM switch up before «▶» = red in the message line,
    «Обладнання» («Летіти не можна · вимкніть ARM на пульті») and the flight bar until the switch is lowered; then the
    controls come by themselves. The guard is stricter, not weaker: the last known switch map of the camera is kept, and the
    first frame waits for the map (≤ `ARM_MAP_WAIT_S`, MSP/MAVLink only) or for the ARM state (≤ `ARM_LOOK_S`); a drone
    known armed gets its controls at once.
  * AN ORDERED CAMERA RESTART IN FLIGHT is calm (`control_notice` «calm», `link_doctor` code `camera-restart`), as at home.
    A camera not back after `camera_journal.RESTART_CALM_S` (120 s) = the real red alarm, as before.
  * THE BOOT AGENT (status only, control=0) is replaced by the switchable one AT HOME, with nothing flown; in flight the
    controls are then switched on in the running agent, no 1–2 s gap. LEFT: after a restart IN FLIGHT the camera boots with
    the boot agent, so the swap (1–2 s without telemetry) is still there; it needs firmware: the boot agent accepts the
    controls key itself, or hands the open FC port over to the new agent.
  * AT HOME «керування вимкнено» is the right state: level "off", no «потрібна увага», step ③ grey.
  * SUMMARY: «мотори вимкнулись у повітрі» only with evidence (`flight_alerts.DisarmWatch`: height over the take-off point
    from a barometer or GPS); no sensor = only «Мотори вимкнено (disarm)». The time without video at the end is always
    said; unplugged after a landing = neutral, for both cameras alike. A stop under 50 ms is not «картинка зупинялась».
    `flight_log.SUMMARY_VERSION` 3: old flights are recounted when opened.
  * DONE (#880, #886): on MSP drones with GPS the height no longer comes in turn from MSP_RAW_GPS (above the sea) and
    MSP_ALTITUDE (above the take-off point); the GPS one serves only a controller without a height of its own.

- AUDIT 2.1.37, topic «Керування» (2026-12-19, in main, not released): failures the control loop swallowed are logged now
  (`rate_log.RateLog`: the first of each kind at once, then one line per 10 s with a count): a failed `ControlLoop` tick,
  a control frame / its copy not sent (`camera_agent.control_log`), MAVLink bytes not forwarded, FC scan/search errors
  (`fc_link.fc_log`). Behaviour unchanged. Tests: `test_rate_log.py`. NOT verified on hardware.

- «ПУЛЬТ» REWORKED (owner 2026-12-10, items 2–8; item 1 failsafe test NOT approved; goes with 2.1.15; NOT verified on
  hardware): fc_switches.py reads the FC's own ARM / mode switches (MSP_MODE_RANGES 34 polled now and then — added to
  the agent's MSP_READS, uhagent.c too; ArduPilot FLTMODE_CH / RCn_OPTION from PARAM_VALUE as they go by) → telemetry
  «fcSwitches»; controller_actions refuses them («Канал 5 — ARM польотника»), takes an action off one once (recorder
  event remote-unassigned), labels channels; conflicts + fixConflict, «Призначити» on a used switch → offer/acceptOffer;
  live (position + effect); status_line on top. ControllerPanel: status line → «Керування дроном» (failsafe unfolded)
  → switches → channels; stick wizard only for a joystick. «День / Ніч / Клацнути» → camera ⚙ (cameraNight.setNightFor /
  unstickFor). Test day: MSP 34 on the owner's Betaflight (K5 = ARM shown), INAV ids.
  NO CONTROL SWITCH (owner 2026-12-10 «прибери тумблер повністю скрізь»; NOT released, NOT verified on hardware):
  camera_agent._auto (with every status request) switches the controls on by itself when auto_reason() is "": our
  script, a FC port, the drone KNOWN disarmed (unknown = wait), no own receiver heard (own_receiver: RSSI/LQ); a failed
  start waits AUTO_RETRY_S. The session (key, device, port, epoch) is kept in Credential Manager (VAULT_KEY); a station
  that closed/crashed with the controls on and maybe armed does NOTHING on the camera (no STOP/FORGET) and at its next
  start _adopt takes them back at once with the stored key (seq past the old one: ms since the key's epoch), ADOPT_S 3 s
  to answer, else left alone; ground close = STOP + key deleted. cameraAgent.state = «Керування пультом: …» («Пульт»,
  «Обладнання» → «Дрон»). setEnabled stays internal (tests). Joystick: no control (only our script), said in the line.
- «ТЕСТИ 2.1.3» FIXES (2026-12-10, version 2.1.4; NOT verified on hardware): FC port speed gated by the CPU busy %
  (/proc/stat twice 0.5 s apart, fc_link.BUSY_CPU 70, camera_calm), NEVER loadavg (12–13 at rest on the SSC30KQ: D-state
  MI threads; the port stayed 9600 → no FC, no control); the reader retries at once when a young camera settles. Video
  start: CameraAgent starts the agent at once on a new active camera; /request/idr over SSH (≤3, 3 s apart) while the
  agent does not answer (test: 0.4 s). Stream ⚙ «Камера» block gets the camera's id (extraWindows.mainDeviceId), not the
  stream's uuid; a reason line when it cannot show (camera_picture.reason). «Керування» says why it cannot switch on
  (cameraAgent.blockReason). «Тримати» failsafe time typed in seconds (0.5–10, default 3, «Як із заводу»): config
  hold_ms + status request value 11 (agent flag bit 6 holdLive, taken live); the firmware image's uhagent to bump.
  No microphone = every piece ≤ −48 dBFS for 10 s (the board's empty input is noise, not zeros), level shown in the text
  — test day: the real level on the owner's board.
  Third hang (01:03:11, during the SSH reader's `stty -F /dev/ttyS3` READ under Betaflight's stream; port bench
  2026-12-10: ~1 open in 10 hangs under the stream, ttyS1 0/20): the station never opens a port only to read its speed
  (known in this boot = /tmp/uh-fc-speed or /tmp/uh-uart-boot: untouched; else ONE open, calm camera, once per port a
  boot); while the agent answers the SSH reader never logs in; fc-link's reader command is in camera_journal.
  FC AUTO-SCAN ON THE CAMERA (owner 2026-12-10: «підключаєш будь-який польотник, камера сканує і зберігає»; NOT
  verified on hardware): `uhagent --scan-fc --hold` (src/agent/uhagent.c sc_*) run by Uhiles 0.2.14's S00uhfc at
  boot (S94uhfc holds Waybeam ≤20 s): every UART but the console opened ONCE (speeds by termios/termios2 on that fd,
  then held open, never read); saved /etc/uhfc.conf that answers = quick (<1 s), else 115200, 57600, 420000, 230400,
  416666, 38400, 19200, 9600, listen first (≥8 unknown bytes = a stream, never written), quiet ports get only MSP
  API/FC_VARIANT + MAVLink REQUEST_MESSAGE; MSP/MAVLink/CRSF/LTM/SmartPort; each change begin/end in PROBE_LOG first,
  a «begin» of another boot = hung → /etc/uhfc.avoid + hung= once. Result /tmp/uhfc.state. The station (fc_link
  SCAN_COMMAND/parse_scan/scan_link) only reads it on a camera that has S00uhfc (no search, no speed change; again
  after the camera restarted, from the agent's uptime), «Польотник» line says «камера знайшла сама» / why not /
  «Перезапустіть камеру…» when a scanned FC sends nothing. Manual port stays the fallback. Kernel fix (its own firmware PR,
  linux-ms-uart-busy.patch, ms_uart.c: divisor/LCR were written unlocked with RX IRQ on, a busy DesignWare UART
  ignores them, an RX IRQ with DLAB set spins forever; now lock + IER off + MCR loopback, LCR read back). Tests:
  test_fc_scan.py (ptys, 30 boots, resets mid-scan; Linux only), e2e step 11/12а (Betaflight 115200 + MAVLink 57600
  found after a boot). Test day: ≥30 boots on the SSC30KQ with the FC (owner's OK first), 200 opens under the stream.
  Changelog line (with the version bump that pins Uhiles 0.2.14): «Польотник камера знаходить сама: підключіть будь-який
  (Betaflight, INAV, ArduPilot, PX4, ELRS/CRSF) — під час ввімкнення камера перевіряє свої порти на всіх звичних
  швидкостях, запам’ятовує знайдений і наступного разу бере його менш ніж за секунду; станція лише показує
  результат («Обладнання» → «Польотник»). Інший польотник — перезапустіть камеру.»
- CONTROL OVER CRSF (owner 2026-12-10: «на польотнику режим crsf, тож камера має автоматично це виявити і посилати
  сигнал crsf. на камері задіяно 2 порта»; version 2.1.8; NOT verified on hardware: the test session, props off, owner's
  OK). Owner's drone: Betaflight MSP on ttyS3 115200, its CRSF receiver input on ttyS2 420000 (the scan saw its CRSF
  telemetry). Scan (uhagent.c sc_*): «rc=<port> <speed> CRSF» in /tmp/uhfc.state and /etc/uhfc.conf («rc=none» when
  none); a CRSF port carrying 0x16/0x14 = a receiver's OUTPUT (variant RX), never driven; a conf without «rc=» (older
  scanner) = one full scan; quick boots check the saved rc port too (listen only). Agent: config rc_port/rc_baud/
  rc_protocol; CRSF RC_CHANNELS_PACKED 50 Hz (µs → 992 + (µs−1500)·8/5, 172…1811, unsent channels 992), same failsafe
  (stop / hold / values), the port's speed only CHECKED (±3 %, ioctl), never set; at another speed nothing is written
  (status flag bit 7 «rcBad»); fc flags bit 7 = CRSF. Station: fc_link.scan_rc (also an old scan's «found=… CRSF -»),
  link["rc"], camera_agent.rc_of/rc_route: «керування йде · через CRSF (ttyS2)», MSP RX hint only for MSP, a CRSF
  hint for CRSF, «Обладнання» FC line «· приймач CRSF: ttyS2». Virtual camera: FakeCrsfRx on ttyS4 (console «crsf
  увімк»), e2e 12б. Known limit: a CRSF wire added later while the saved FC still answers is found only after the
  conf changes (quick boot). Firmware repo: the image's own uhagent to bump (the station puts its build over it).
- CRSF CONTROL REALLY CRSF (owner's drone 2026-12-10, 2.1.9 + Uhiles 0.2.14: «Пульт» said «через MSP (ttyS3) · ⚠
  польотник не бере канали» while the camera's /etc/uhfc.conf had rc=/dev/ttyS2 420000 CRSF; version 2.1.11; NOT verified
  on hardware). Cause: the station's fc-link.json kept ttyS3 MSP from its own OLD SSH search (no «scan» record), and the
  camera's scan was re-read only after a restart of a camera whose scan had been read before → the link never got «rc»,
  the agent's config had no rc_port. Now fc_link.refreshScan (read-only `cat` of /tmp/uhfc.state, every 2 s check, ≥10 s
  apart, only while the agent answers, never with a port set by hand): reads the scan for such a record and after every
  camera restart (agent uptime); no scanner = «scanAbsent» (the old find stays, no search). camera_agent: a new rc
  restarts the agent on the KNOWN ground also with the controls on; «Пульт» shows the RUNNING agent's route; fc_ready
  ignores rc (FC data go on). Agent (uhagent.c make_raw): tcsetattr only when the line is not raw, NEVER on a port in
  the scan's /tmp/uh-uart-boot (config held=); a held port not raw = unused (rcBad / speedBad). The scanner keeps
  holding its ports for the whole boot (hand-off = two fds on one tty, no driver start-up, no line change). e2e 12в:
  old record → refreshScan → CRSF frames on ttyS4, MSP «BTFL» through the agent meanwhile, no speed change on the held
  ports. Changelog in 2.1.11. Test day: the safety test (props off, owner's OK): «через CRSF (ttyS2)», «польотник
  приймає канали ✓».
- FC DATA OFF THE GUI THREAD (owner, 2026-12-07, «А» + «Б» after the station froze for 6 s under a Betaflight
  streaming its OSD; NOT released, goes into 2.0.63; NOT verified on hardware): fc_link parses MSP/CRSF in its reader
  thread (serial: serial_telemetry.BackgroundFeed), the readers tell the screen from the GUI thread ≤10×/s, MAVLink ≤20×/s;
  QML reads telemetryRuntime.fields (telemetry_fields.TelemetryFields: one property + signal per value, fired only
  on a real change; router ≤20×/s); the FC OSD is one picture «image://fcosd/<frame>/<rrggbb>/<outline>» drawn in Qt's
  image-loading thread (Image.asynchronous), told ≤15×/s and only when its text changed. test_telemetry_fields: GUI
  never waits >50 ms under a 2 s stream (measured 8 ms). Test day: the owner's drone with its OSD stream.
- FC SEARCH ON EVERY SPEED (for 2.0.63; NOT verified on hardware): the camera's UART driver (OpenIPC ms_uart.c)
  reprograms clock/divisor/DMA only when a port's speed CHANGES, unguarded against RX — the suspected hang. fc_link.survey:
  never ttyS0; listen first without writing (own speed, then 115200); an unknown stream is never switched (the line
  says «задайте швидкість вручну»); quiet ports asked at every speed, a 1 s listen right before each change (data →
  no change), old speed back; every change logged before it is made in /etc/uhyliant-fc-probe.log (boot id), a
  change the camera hung on is saved («avoid») and never sent again. Virtual camera: speed-aware lines, a quiet
  Betaflight on ttyS3 at 57600. Plan for the controlled bench test: shared note fc-multibaud-safe.md.
- FC DATA THROUGH THE AGENT (owner «запускай», 2026-12-07; NOT released, NOT verified on hardware): agent protocol
  v5. The agent's config carries the found FC port/speed/protocol also in status-only mode (the station's START runs
  `stty` at the found speed first; the agent NEVER changes a speed and does not read a port at another speed). While
  fc_link asks (status request value 2, bit 0) the agent reads the UART and sends tagged numbered pieces (type 0x84,
  ≤1200 B, flushed every 10 ms) to the station; camera_agent.FcOrder puts them in order (holds 50 ms) and feeds
  fc_link's parsers in an «fc-agent» thread. MSP polls go as type 4 (command ids; agent and station keep the same
  read-only list, the agent builds the frame); MAVLink/CRSF only read. The port is let go 3 s after the station stops
  asking. Fallback to the SSH `cat` reader: older agent / none / agent silent 8 s / a configurator on the PC (port
  bridge writes). A FC found later → agent restarted with the port, only when disarmed. «Обладнання» FC line ends
  «· через агента камери». WSL bench at 11.5 KB/s: SSH (dropbear+cat) 2.6 % vs agent +0.9 % of one x86 core. Test
  day: CPU on the SSC30KQ with Betaflight's OSD stream, OSD smoothness, MSP polls answered.

- TELEMETRY AND CONTROL FIRST (owner 2026-12-16, «телеметрія має мати максимальний пріоритет і відвалюватись остання»;
  NOT released): agent socket DSCP EF + SO_PRIORITY 6 (pfifo_fast band 0 on the camera's eth0; main video band 1,
  camera 2 band 2 via fw uh_thermal SO_PRIORITY 1/CS1), agent main thread nice −10 (helpers 0), control socket drained
  before the FEC spares (burst 16). «Авто» last step: at the lowest limits 3 steps in a row on losses/ping → main video
  paused 2 s (Waybeam live outgoing.enabled, mark /tmp/uhvideo.paused, IDR on return, reason 12). Station: control
  thread THREAD_PRIORITY_HIGHEST, agent socket EF (Windows drops IP_TOS without a QoS policy; station→camera is only
  RC/status). Limits: no `tc` on the camera; inside WireGuard the kernel zeroes DSCP/priority (wg0 noqueue, one flow):
  there only «Авто» + the pause protect telemetry; the Starlink dish's own queue ignores our marks. Bench
  tools/virtual_camera/net_priority.py (CI): 4 Mbit/s link, 8 Mbit/s video — before: telemetry p50 1648 / p95 2240 ms,
  62 % arrived; control p95 2286 ms, 57 %; after: telemetry p95 1 ms, 100 %; control p95 19 ms (agent tick), 94 %.
  E3822A (LAN, CPU ~85 %, 84–85 °C, status RTT, no FC): before p50 1.5 / p95 5.7 / max 11 ms, after 1.5 / 5.6 / 11 ms
  (no CPU starvation at normal load; no stress test: chip at the 85 °C limit). NOT verified: pause on the real camera
  in flight, a saturated Starlink uplink.

- Bench 2.1.32 (2026-12-16): the station's own camera update/reboot opens a window (`camera_journal.restart_begins/ends`, all addresses of the camera) in which «Камера зникла» is not told; it closes when the camera is back, or 240 s after the operation. UART/programmer flashing is not covered.
- «5Б»: `control_notice.py` puts «Керування з пульта ввімкнено · COM19» / вимкнено / втрачено in the flight message line, events and the black box.
- Audit 2.1.37, theme Є (station only, NOT released): the pilot's offer / cancel of the handover is sent again (≤1/s, a cancel for 5 s) while the agent's newer status disagrees (`_offer_repeat`); ArduPilot `ARMING_RUDDER` is read from PARAM_VALUE as it goes by and «Готовність до зльоту» says «Арм стіком» (amber) when it is 1/2, because «Заборона арму» holds only the ARM switch. Still needs the firmware + a bench: «Авто» measurement counter and jitter band — `docs/notes/video.md`.
- Audit 2.1.37 Є, part 2 (2026-12-22; NOT released, NOT verified on a drone; CI only): the station READS ArduPilot's
  parameters itself (they only «went by» before, so on a plain ArduPilot nothing was known): `fc_switches.MAV_PARAM_NAMES`
  (FLTMODE_CH, ARMING_RUDDER, RCMAP_YAW, BATT_*, RC1–16_OPTION, RC1–16_REVERSED) through the agent — type-4 ids
  0x100+index, the agent writes PARAM_REQUEST_READ by name (target 0/0), nothing else on a MAVLink port; 8 a second, the
  whole list, then again every 60 s (`fc_link._ask_params`); older agents refuse the ids. «Заборона арму» now also holds
  the rudder stick (`ArmHold`, telemetry `rudderArm`): drone KNOWN disarmed + a critical reason → yaw ≤ 1800 µs (≥ 1200
  reversed), the arming gesture needs > ~1945; held on after the block until the stick comes back; armed = never touched.
  Not covered: PX4 MAN_ARM_GESTURE (PX4 not supported), Betaflight/INAV (no stick arming in current firmware), a pilot
  flying from his own radio (nothing goes through the station).
