# Current state (2026-12-28)

One page: what is out, what is in work, what waits for whom. Finished things leave it; details are in the notes. Changed by the coordinator
session and by whoever finishes something named here.

## Released

- **2.1.53**, channel «test» (run 51695691770, station dea56106; Uhiles v2.1.53, only a new agent). Content, limits and the bench of
  2.1.52: `docs/notes/releases.md`. Nothing was ever promoted to «stable».
- It passed the ground check and the ARM steps on camera E3822A without propellers, also the link lost with motors on (2026-12-25).
  Not one flight yet. Until the ground checks pass: one station on, no handover in the air.
- «Тести 2.1.53»: done, the owner accepted the bench of 2026-12-25 as the result. Two «no» (the words about the controller's failsafe, the circle
  «2»), both fixed in main. Not seen on the drone yet: those two fixes.

## The order (owner, 2026-12-25; full text at the top of `DELIVERY_ROADMAP.md`)

1. **2.1.54**, all of it checked in the local network first. In main: bench fixes, the spare recorder, two copies of the firmware (#894), direct
   tunnels (#912, holds #904–#911), own limits of «Авто» per camera (#965), the end of «Тримати» does not come back (#958), the password
   rule (#976), the hold after a handover (#979), the first picture within 3 s (#982). Firmware main has everything too (fw#96, the new agent
   fw#97). The short repeat of the two copies passed on E3822A (2026-12-25); that camera runs Uhiles 2.1.54-rc2 now.
   Drone checks in the LAN, 2026-12-26, both at the end of `docs/notes/testing.md`: 2.1.54-rc1, ARM steps too, faults 1–11; 2.1.54-rc2, disarmed:
   the deaf receiver (#991) and the busy PC (#992) confirmed repaired, new faults A–E. Since then: A repaired (#997), C and D (test mode,
   #999), the new picture in the settings (#998); E stays shut on purpose; B explained, the test mode's own pictures, not the station (#1002). The PC
   without memory: the station keeps its pages (#1001) and «Почати політ» goes on when Windows gives no thread (#1003).
   rc3 was taken away by Windows Defender during its drone check (a guess, `Bearfoos.A!ml`). Now the programs carry name, publisher and version, and
   Defender scans every build (#1004). 2.1.54-rc4 with all this passed on the drone
   (2026-12-28): C and B's pictures repaired, a new TX16S MK3 set up, the controls heard at 98 % of the processor. New faults F–K, end of `testing.md`.
   Left: repair of what is open, with the first package for the radio (see «Waits for the owner») → ground day with two PCs → full check at home → release on the owner's word.
   «Супровід об’єкта» (#987) is merged right after this release, for 2.1.55.
2. Starlink on the ground, the link recorded (#968). 3. New «Авто» and presets (#966), only if better on that recording.
4. Full audit, the interface too. 5. Full ground check through Starlink. 6. First short flight.

Before any flight, all open:
- a PC whose MEMORY runs out: repaired (`pc_memory`, `thread_start`), not proven on a real shortage; the one-minute test on a PC nobody uses is left
  («THE PC'S MEMORY RUNS OUT» in `docs/notes/control-fc.md`);
- what the unknown arming flag 25 of the owner's custom controller build means, and which flight mode the switch SC gives (in the middle: not ANGLE);
- ARM off before «Вийти»: after it the ARM switch does not reach the drone;
- the owner's «Авто» limits back to 6 and 1,2 Мбіт/с.

## Open work and its conditions

- Defender may take the release away too: the programs are not signed, the cloud's guess can change any day. Before publishing scan the release on a PC.
  Blocked again = never got round: the file goes to Microsoft as a false detection, only with the owner's «так». A paid signature: later.
  The installer's new version lines (#1004) are first compiled in the release build.
- Tunnels: in main, no real camera, second PC or real cloud yet. Groups have no roles: an owner and members; the camera drops a removed
  person by the cloud's list. With the release the Worker is deployed too, and the group's server PC is updated FIRST: a station of 2.1.53 cannot
  read its group from then on. Each PC asks for one Windows «Так».
- A trial firmware is built by hand («Run workflow» in the firmware repository, version `X.Y.Z-rcN`): the camera reads `0.0.0-dev` as older and
  refuses it. A trial build is never published.
- After every merge into the firmware main move `tools/ci/firmware_ref.txt` to its new commit: CI checks the station against that one only.
- «Супровід об’єкта» (moving targets): its own session works on it.
- #962 (every record in a helper process): measured, equal on a free PC, loses up to 10 % of the frames on a fully busy one. Not for 2.1.54.
- 60 fps: the camera gives 60,1 (processor about 80 %, +1 °C with a fan), the station showed them unevenly (1–53). Cause open, not for 2.1.54.
- Other boards and cameras (#933, #936, fw#92) and new controller protocols: after the first good flight.
- Keep the old uh-meet worker until every camera has the new address.

## Waits for the owner

- The radio: the first package of the audit (swapped sticks are told, «Вимкніть ARM», hints for a new radio), and may the station write the settings of
  the radio itself (backup and undo; 2 steps instead of 5).
- The day with two PCs, the Starlink day.
- Security, he does it himself: 2FA on the mail, GitHub, Cloudflare and Brevo; the `release` environment for the secrets; GitHub private
  e-mail. (Done 2026-12-25: nobody can bypass the ruleset of `main`, only `verify` is required, the Copilot review is off.)
- Optional: the TURN key (a spare way only), the daily encrypted copy of the cloud (#892), both in `tools/meet_worker/README_UA.md`.

## Decided, not to be asked again

- Steering only from the flight screen; no separate control process; «Вийти» stops the commands at once; «Тримати» up to 600 s without
  warnings (2026-12-24/25).
- A controller that would not notice a lost link = a warning only, never a block.
- Licences are off until the Worker secret `LICENCES=on`. The repository stays public until everything works.
- Later, not now: own server (VPS), the first promotion to stable, Raspberry Pi (`docs/RASPBERRY_RELAY_PLAN_UA.md`), Herelink.

## Known, not fixed

- Camera 2 at 5–17 fps for long after power-on at the limit of 12 Mbit/s.
- The e2e step `10г-WG` failed once with 0 packets, cause not found.
- Audit leftovers: `docs/notes/testing.md` («AUDIT 2.1.48 LEFTOVERS»); of 2.1.37: D (tests/CI), E (record encryption, hub key), Ж (tidy-up).
- Not verified on hardware: the lists in `docs/notes/testing.md`.
