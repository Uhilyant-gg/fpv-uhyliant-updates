# Current state (2027-01-01)

One page: what is out, what is in work, what waits for whom. Finished things leave it; details are in the notes. Changed by the coordinator
session and by whoever finishes something named here.

## Released

- **2.1.53**, channel «test» (run 51695691770, station dea56106; Uhiles v2.1.53, only a new agent). Content, limits and the bench of
  2.1.52: `docs/notes/releases.md`. Nothing was ever promoted to «stable».
- It passed the ground check and the ARM steps on camera E3822A without propellers, also the link lost with motors on (2026-12-25).
  Not one flight yet. Until the ground checks pass: one station on, no handover in the air.
- «Тести 2.1.53»: done, the owner accepted the bench of 2026-12-25 as the result. Two «no» (the words about the controller's failsafe, the circle
  «2»), both fixed in main. Not seen on the drone yet: those two fixes.

## The order (owner, 2026-12-28; all 12 steps: «NOW» in `DELIVERY_ROADMAP.md`). We are at step 3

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
   Since rc4, in main, none of it on real hardware yet: the radio's first package (swapped sticks told #1007; ARM in words, a new radio, the script
   #1008, #1016), short ARM in the journal (#1009), counters of lost video (#1010), what a stopped screen did (#1011), the crash of rc4 on the slow
   second PC (#1014), the second PC joins the group and says the real reason (#1012), the cloud from 2.1.53 to 2.1.54 and back (#1013).
   Then: the group opens after the first sign-in, a known camera is not «new», no repeated writes to the older cloud (#1019, #1022); faults 1, 7, 8, 10 of rc1 (#1021); the station
   writes the radio's settings itself (#1023); the flight controller's receiver kept awake is in the firmware's main (fw#98).
   Also the frame named before the decoder has it (#1024, #1026), the wheel in «Обладнання» and camera 2's file (#1020).
   Step 1 is in main. On the drone about half was checked with 2.1.54-rc5 (2026-12-28, no serious fault): «RC5 ON THE DRONE» in
   `testing.md`, with the list of what is left. The rest was done with 2.1.54-rc6 (2026-12-30), no serious
   fault: «RC6 ON THE DRONE». Short ARM is in the journal, no packet lost in 2 × 15 min. Left of it: the PC on a cable, the tunnel.
   A night with the virtual camera (next block there): nothing serious; its four small faults are repaired in main (2026-12-29): camera 2's file against packets out of
   order (#1037), the stop at opening and leaving a flight (#1041), the busy video port (#1039), the end of the list in «Обладнання» (#1040, #1044).
   On the real drone too, except the busy port (not tried there); leaving a flight is not clearly faster (0.23–0.27 s).
2. A new trial 2.1.54-rcN on the drone at home: done (rc6). 3. Two PCs, part 1: half done with rc7, rc9 and rc10, see below. 4. Release 2.1.54 on the owner's word. 5. Two PCs, part 2 (direct tunnels, access
   taken away): AFTER the release, a trial cannot do it. 6. 2.1.55 with «Супровід об’єкта» (#987). 7. The second drone (ArduPilot + StabX).
   8. Starlink on the ground. 9. New «Авто»: from 2.1.55 it only records its decisions beside today's, never steers (input: `video.md`). 10. Full audit. 11. Full ground check through Starlink. 12. First short flight.

Step 3, 2.1.54-rc7 on the second PC (2026-12-31; «TWO PCS, PART 1» in `testing.md`): joining the group, one camera on two PCs and one of them closing: good. Two faults:
the station crashes while closing at the second restart of a join (5 of 7; the new one is already there), repaired in #1052 (rc8 = rc7 + it: 0 of 5); after «Пізніше» the home screen had no way to sign in (#1050).
Both confirmed repaired with rc9 (main 817faa95) the same day: 6 restarts of a join without a crash; the owner signed in on a clean PC by the new button.
Since rc9 in main: the audits' repairs of the cloud (#1058, #1059), what a reader sees (#1055), the handover on the ground without a radio (#1056), the controls (#1060, #1061: a takeover after 10 s when the pilot's station
is silent, 30 s when it is online without commands). rc10 has it all and passed on both PCs without a drone («TWO PCS, 2.1.54-rc10» in `testing.md`). The camera agent and the Worker changed: the release's firmware and Worker carry them.
Since rc10 in main: the pilot is who opened the flight, a takeover after 20 s and only with a radio connected (#1070), small screens (#1064, #1065), the test mode opens a flight (#1066), two repairs of
the updates (#1067, #1068), the flight's journal (#1072), a long pause no longer splits a record (#1073), the trial's own agent keys (#1076). **2.1.54-rc11** has it all and stands on both PCs, looked at without a drone («TWO PCS, 2.1.54-rc11» in `testing.md`).
Left before the release, disarmed, rc11 on both PCs (owner, 2027-01-01; the new agent on E3822A allowed by them): «A flies, B starts, restarts, looks, A notices nothing»; then by the owner's hand the
handover and back, the takeover after 20 s, a used and a free e-mail (#1051). The drone: «later» (owner, 2027-01-01).

Before any flight, all open:
- a PC whose MEMORY runs out: repaired (`pc_memory`, `thread_start`), not proven on a real shortage; the one-minute test on a PC nobody uses is left
  («THE PC'S MEMORY RUNS OUT» in `docs/notes/control-fc.md`);
- what the unknown arming flag 25 of the owner's custom controller build means (nothing public; `status` in Betaflight's CLI names it), and which flight mode the switch SC gives (in the middle: not ANGLE);
- ARM off before «Вийти»: after it the ARM switch does not reach the drone;
- the owner's «Авто» limits back to 6 and 1,2 Мбіт/с;
- (not a condition, owner 2026-12-30: leave it alone) the current sensor's reading is false: current and mAh are not to be trusted.

## Open work and its conditions

- The daily encrypted copy of the cloud (#892) is on since 2026-12-28, with the Worker of 2.1.53; the owner's `try` matched 10 of 10. The first run by
  schedule was green (2026-12-29, run 52491278840), but GitHub started it at 09:28 UTC instead of 02:17. Not checked: a restore into a real cloud; where the owner keeps the key file.
- Defender may take the release away too: the programs are not signed, the cloud's guess can change any day. Before publishing scan the release on a PC.
  Blocked again = never got round: the file goes to Microsoft as a false detection, only with the owner's «так». A paid signature: later.
  The installer's new version lines (#1004) are first compiled in the release build.
- The way back from 2.1.54 to 2.1.53 keeps WireGuard (#1019): run 2.1.54 over a minute after connecting first. Not tried with 2.1.53's real setup
  yet. In a trial on PC 1 «Налаштувати WireGuard» is still not pressed: the installed station would lose the group network.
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

- The days with two PCs (part 1 before the release, part 2 after it; the new Worker comes with the release), the second drone, the Starlink day.
- The radio, one at a time: always «USB Serial» without asking (recommended no); steering through the plain joystick mode (recommended: keep refusing).
- Security, he does it himself: 2FA on the mail, GitHub, Cloudflare and Brevo; the `release` environment for the secrets; GitHub private
  e-mail. (Done 2026-12-25: nobody can bypass the ruleset of `main`, only `verify` is required, the Copilot review is off.)
- Optional: the TURN key (a spare way only), `tools/meet_worker/README_UA.md`.

## Decided, not to be asked again

- New «Авто» goes into 2.1.55 and there only records what it would do beside today's «Авто» (2026-12-31); then a ground check through Starlink. Switching it on is a separate decision.
- The viewer's PC in a group also gets video, the thermal camera and sound, after 2.1.54 (2026-12-31). Open, technical: the camera sends more, or the pilot's PC passes it on; measure the camera's load
  and heat first, mind the Starlink uplink.
- «Супровід об’єкта» (#987) stays in 2.1.55, not moved behind the first flight (2026-12-28).
- Steering only from the flight screen; no separate control process; «Вийти» stops the commands at once; «Тримати» up to 600 s without
  warnings (2026-12-24/25).
- A controller that would not notice a lost link = a warning only, never a block.
- The station may write the radio's settings file itself: a full checked copy first, only the needed lines, one button that puts it back (2026-12-28).
  It may be built; nothing is written to the owner's radio before the check with him.
- The switches' actions are one set for every radio: fault H is not a fault, #1025 closed unmerged (2026-12-28).
- Licences are off until the Worker secret `LICENCES=on`. The repository stays public until everything works.
- Later, not now: own server (VPS), the first promotion to stable, Raspberry Pi (`docs/RASPBERRY_RELAY_PLAN_UA.md`), Herelink.

## Known, not fixed

- Two stations on ONE PC share the video port: one left open on its home screen can leave the other with controls and no picture. They also share the WireGuard task (repair for trials: #1077, merged only after 2.1.54).
  So a trial is closed before the installed station starts.
- Camera 2 at 5–17 fps for long after power-on at the limit of 12 Mbit/s.
- The e2e step `10г-WG` failed once with 0 packets, cause not found.
- Small screens (audit 2026-12-31, drawn offscreen only; nothing needed in flight is off the screen): at about 1024 two side windows cut «Відеопотоки» on the right; the reader's strip «Забрати керування»
  covers a part of the battery percent; «Starlink» covers about 60 % of the video; side windows show no scrollbar; long names are cut on the home cards and in «Кому передати керування?». After 2.1.54.
- Audit leftovers: `docs/notes/testing.md` («AUDIT 2.1.48 LEFTOVERS»); of 2.1.37: D (tests/CI), E (record encryption, hub key), Ж (tidy-up).
- Not verified on hardware: the lists in `docs/notes/testing.md`.
