# FPV Uhyliant — delivery roadmap (plan of 2026-12-28)

The order of work. What is true today: `docs/STATE.md`; details per topic: `docs/notes/`. The old long roadmap is kept
verbatim in `docs/notes/roadmap-archive-2026-12-19.md` (P0.x stories, E0–E8, P1/P2 ideas, P2.6 third-party streams).

## Rules that stay
- UX-first, maximum automation, zero config; works on any drone (universality rule in `DEVELOPMENT_GUIDE.md`).
- CI is software evidence, never hardware evidence. Nothing is «works» until the owner's «Тести» page or a bench run says so.
- Loop: audit `main` -> biggest real pain -> small vertical slice -> tests -> PR -> merge only on green CI.
- Report the measures apart: repository software / packaged app / physical hardware / production release. No single «%».

## NOW: from 2.1.54 to the first flight (owner, 2026-12-28, after an audit of the plan)
«First everything works perfectly in the local network, then remotely» (owner). One drone: hardware checks one at a time, code in parallel.
A step starts when the one before it is done; code of a later step may be written earlier, but is not merged earlier.

1. **Finish the code of 2.1.54.**
   - The group: opens after sign-in, a known camera is not «new», no repeated writes to the cloud; the way back to 2.1.53 keeps WireGuard on the PC.
   - The radio: the station writes its settings file (full checked copy, one button back); then the old radio's actions do not act on a new one (H).
   - Four faults of the first trial that the plan had lost (`docs/notes/testing.md`, rc1): 1 (a whole flight without temperature, Starlink and
     position), 7 (picture 4 s later than the controls after a cut), 8 (false «Дрон не слухає пульт»), 10 (Starlink's data gone for
     11 min after a return over the tunnel; a remote flight always uses the tunnel).
   - fw#98 merged, the firmware pin moved. Its agent is what the camera already runs as 2.1.54-rc2.
2. **A new trial 2.1.54-rcN.** Defender's scan, the checks without the drone, then on the drone at home, ARM without propellers too: the four faults, the
   radio's packages on the real radio, one short ARM in the journal, lost packets (J) and stops of the screen (K) with the new counters, a
   camera update (A; only on the owner's word). Why the current sensor says 5–14 A with the motors off.
3. **Two PCs, part 1**, in the local network on the cloud as it is: joining, a camera opened by both, handing the controls over, the repaired station on the slow PC.
4. **Release 2.1.54**, on the owner's word for it. Before it: the daily copy of the cloud is on and tried, or the owner says to go without; the way back
   to 2.1.53 tried; Defender's scan of the built files. The release deploys the new Worker; the group's server PC is updated FIRST.
5. **Two PCs, part 2**, right after the release: direct tunnels, access taken away. Not before it: a trial cannot use the first PC's tunnel (it
   belongs to the installed station) and the new Worker is needed. A serious fault = an urgent repair, or back by `tools/meet_worker/README_UA.md`.
6. **2.1.55** at home: «Супровід об’єкта» (#987), the small faults left from rc1 (4: camera 2's share; 5, 9, 11), what part 2 found. A short check of what changed.
7. **The second drone** (ArduPilot + StabX) at home: found, set up, video, controls, telemetry, what StabX reports. Finds of it = repaired before step 8.
8. **Starlink on the ground**, no propellers: finding each other, delay, losses, return after an outage and an antenna restart, what the controller does
   when Starlink goes away with motors on, the tunnels. The link is recorded (#968).
9. **«Авто» and presets** (owner, 2026-12-25: decided only on the real link): the new «Авто» (#966, simulator only) against today's and fixed bitrates on
   that recording. Switched on only if it wins on picture quality, delay, frames and quick adapting, and the pilot's commands are never later than
   today. Until then the eight fixed presets stay. The owner's idea to weigh then: every preset is «Авто» with its own highest bitrate («до 2 Мбіт/с»).
10. **A FULL audit** of the code that will fly (owner, 2026-12-24): controls, loss of the link, station and camera failures, video, firmware, network,
    cloud, security (record encryption, hub key rotation, S10) and the interface (every screen, window and message: readable in flight, nothing
    covered or cut off at any size and scale, every button does what it says, fewest steps, the mockups in `docs/design/windows-concept`). Serious
    findings are repaired; from here only repairs are merged.
11. **A full ground check through Starlink of exactly that version**: the whole test page, a long run, every kind of loss of the link with motors on (no
    propellers). Any later change of code = the touched checks again.
12. **The first short flight**, only when 1–11 have passed and no serious finding is open.

Before the flight, whatever the step: a PC without memory proven (the one-minute test on a PC nobody uses); arming flag 25 of the owner's controller
understood; the flight mode of the switch SC decided (in the middle: not ANGLE); the owner's «Авто» limits back to 6 and 1,2 Мбіт/с; ARM off before
«Вийти»; the current sensor explained.
Decided (owner, 2026-12-24): the drone is steered only from the flight screen; no control in a process of its own.

## After the first good flight
1. Other camera chips and boards (#933, #936, fw#92), Raspberry Pi as a device, new flight controller protocols (`docs/FC_PROTOCOLS_ANALYSIS_UA.md`).
2. Before the first stable release: signed firmware, key wipe, thermal protection check, faster boot, lower latency, camera black box
   (`docs/notes/camera-firmware.md`); a dry run of `promote-to-stable` (`release-channel.yml`, never run yet); a plain-password check in CI; audit
   leftovers Є, Ж, D; own VPS server; a full audit at the end.
3. The first stable release.
4. Licences on (payment after ФОП), project protection.

Done of the plan of 2026-12-22 (https://claude.ai/artifact/W6jKhQg85a2Qonr2jkV9BR): stages 1–2 but for the second drone, the VPS and the Starlink day (above),
two copies of the firmware, flaky tests (#854), CI on other drones (#860), the interface audit after 2.1.52.

## Deferred (after stable only)
- Herelink as an IP bridge; Raspberry Pi as a device (`misc.md`).
- Additional third-party video streams (archive, P2.6).
- Далеке майбутнє (owner 2026-12-24): relay on a Raspberry Pi, on the ground and on a carrier drone; HDMI and other video sources,
  control through an ELRS module, Walksnail Ascent — `docs/RASPBERRY_RELAY_PLAN_UA.md`.

## Release readiness
Production release only when software, packaged-app and physical evidence gates are all met; keep signed manifest/package
integrity and atomic rollback.
