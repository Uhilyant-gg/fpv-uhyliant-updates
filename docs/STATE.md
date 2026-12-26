# Current state (2026-12-26)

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
   fw#97). The short repeat of the two copies passed on E3822A (2026-12-25); that camera runs Uhiles 2.1.54-rc1 since then.
   Drone check of 2.1.54-rc1 (LAN, 2026-12-26): done, ARM steps too; faults 1–11 and what was not checked are at the end of
   `docs/notes/testing.md`. Left: repair of those faults → ground day with two PCs → full check at home → release on the owner's word.
2. Starlink on the ground, the link recorded (#968). 3. New «Авто» and presets (#966), only if better on that recording.
4. Full audit, the interface too. 5. Full ground check through Starlink. 6. First short flight.

Before any flight, all open:
- the RXLOSS of 2026-12-26: cause found (Betaflight goes deaf after 35.8 min without commands), repaired in the camera agent, in no firmware yet: the
  firmware needs this agent, then one check on the drone, disarmed: 40 min after power-on without a flight, the sticks must be heard at once.
  Until then: controls on within 35 min of power-on, or power off and on (`docs/notes/control-fc.md`);
- a PC with its processor at 100 %: the cause is found and repaired (`pc_adapters`, «BUSY PC» in `control-fc.md`), measured on the
  virtual camera only: repeat on the drone. A PC whose MEMORY runs out still stops the station: not reproduced, not repaired;
- the owner's «Авто» limits back to 6 and 1,2 Мбіт/с.

## Open work and its conditions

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
