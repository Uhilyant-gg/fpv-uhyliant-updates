# Current state (2026-12-25)

One page: what is out, what is in work, what waits for whom. Finished things leave it; details are in the notes. Changed by the coordinator
session and by whoever finishes something named here.

## Released

- **2.1.53**, channel «test» (run 51695691770, station dea56106; Uhiles v2.1.53, only a new agent). Content, limits and the bench of
  2.1.52: `docs/notes/releases.md`. Nothing was ever promoted to «stable».
- It passed the ground check and the ARM steps on camera E3822A without propellers, also the link lost with motors on (2026-12-25).
  Not one flight yet. Until the ground checks pass: one station on, no handover in the air.
- Owner page «Тести 2.1.53»: his result decides when 2.1.54 may go out.

## The order (owner, 2026-12-25; full text at the top of `DELIVERY_ROADMAP.md`)

1. **2.1.54**, all of it checked in the local network first: bench fixes and the spare recorder, two copies of the firmware (#894, fw#85, fw#95),
   direct tunnels (#904–#912, fw#87), own limits of «Авто» per camera (#965), the end of «Тримати» does not come back (#958), the
   camera does not restart itself in the air (fw#96).
2. Starlink on the ground, the link recorded (#968). 3. New «Авто» and presets (#966), only if better on that recording.
4. Full audit, the interface too. 5. Full ground check through Starlink. 6. First short flight.

Before any flight: the owner's «Авто» limits back to 6 and 1,2 Мбіт/с.

## Open work and its conditions

- Tunnels: the answers to review 6 are in the drafts; a ground day with two PCs first. Never #911 without #912. Groups have no roles: an owner and
  members; the camera drops a removed person by the cloud's list.
- «Супровід об’єкта» (moving targets): its own session works on it.
- #962 (every record in a helper process): not measured, not for 2.1.54.
- Other boards and cameras (#933, #936, fw#92) and new controller protocols: after the first good flight.
- Keep the old uh-meet worker until every camera has the new address.

## Waits for the owner

- The result of «Тести 2.1.53»; the day with the drone, the day with two PCs, the Starlink day.
- Security, he does it himself: 2FA on the mail, GitHub, Cloudflare and Brevo; the `release` environment for the secrets; GitHub private
  e-mail; the ruleset of `main`: take the apps out of the bypass list, take out `scenario-ci` (keep `verify`), switch off the Copilot review.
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
