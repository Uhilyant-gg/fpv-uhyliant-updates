# FPV Uhyliant — delivery roadmap (state: 2.1.44, 2026-12-22)

Authoritative: current `main`, `CLAUDE.md` (open items) and `docs/notes/` (details per topic). The old long roadmap is kept
verbatim in `docs/notes/roadmap-archive-2026-12-19.md` (P0.x stories, E0–E8, P1/P2 ideas, P2.6 third-party streams).

## Rules that stay
- UX-first, maximum automation, zero config; works on any drone (universality rule in `DEVELOPMENT_GUIDE.md`).
- CI is software evidence, never hardware evidence. Nothing is «works» until the owner's «Тести» page or a bench run says so.
- Loop: audit `main` -> biggest real pain -> small vertical slice -> tests -> PR -> merge only on green CI.
- Report the measures apart: repository software / packaged app / physical hardware / production release. No single «%».

## Where we are (2.1.44, channel «test»)
- Done, covered by CI only: station (flight screen, OSD, health/next action, devices, backups, timeline, recording, broadcast,
  Starlink window), camera agent + Uhiles firmware (v2.1.44), control over IP, FEC video sender, WireGuard group + uh-meet,
  update channels stable/test with withdrawn versions and rollback memory, virtual camera + e2e in CI; one cloud account,
  hidden per-camera passwords, licences foundation (OFF), the release deploys the uh-meet Worker itself (list in
  `docs/notes/releases.md`).
- NOT verified on a real camera / drone / live network / Windows by hand: everything in `docs/notes/testing.md`
  «Not yet verified».
- Physical OpenIPC hardware E2E (old E0/P0.7) stays release-blocking for hardware claims.

## NOW: the order after 2.1.52 (owner, 2026-12-24; goes before the stages below)
Prepared in parallel, released one at a time: one drone, so two risky firmware changes never go in one release.
1. DONE 2026-12-25 on 2.1.52: ground check, ARM by steps, the loss of the link with motors on (no propellers). Again, shorter, on
   2.1.53 (released 2026-12-25 with the ready fixes only, owner's word): its camera agent is new.
2. Starlink on the ground with the tunnel the station already has: the drone on its own Starlink, the PC on another
   internet, no propellers. Finding each other, delay, losses, return after an outage and an antenna restart, and what the
   flight controller does when Starlink goes away with motors on. Never tried before, not even on the ground.
3. 2.1.54 = the camera's two copies (#894, fw#85), after a bench day with the programmer near (move to two copies, a spoilt
   update, a power cut in the middle of a write, back to one copy), plus the fixes found on 2.1.53 and the
   fallback recorder of Qt, which may crash the whole station (`docs/notes/video.md`). If the bench fails, they
   wait and the tunnels go next.
   With it the audit leftovers of 2.1.48: S7 (controller data lost after a quick leave), S12 (settings files after a power
   cut), S18 (group server keys), L18 (a hung background queue), the flaky tests (`docs/notes/testing.md`).
4. 2.1.55 = direct tunnels (#904-#912, fw#87), with what step 2 showed, after a repeated code review and the ground day
   with two PCs. With them S10 and the cloud security: record encryption, hub key rotation.
5. A FULL audit of the code that will fly (owner, 2026-12-24: everything is checked thoroughly before the flight): controls,
   loss of the link, station and camera failures, video, firmware, network, cloud, security; the serious findings fixed.
6. A full ground check through Starlink of exactly that version: the whole owner's test page, a long run, every kind of loss
   of the link with motors on (no propellers). Any later change of code = the touched checks again.
7. The first short flight, only when 1-6 have passed and no serious finding is open.
Audits of the interface (owner, 2026-12-24), two of them: right after 2.1.52 every screen, window and message of the station
(readable in flight, nothing covered or cut off at any window size and Windows scale, every button does what it says, wrong or
repeated texts, fewest steps, the approved mockups in `docs/design/windows-concept`), the fixes in 2.1.53 and the next ones; and once
more within the full audit of step 5, on the version that will fly.
Decided (owner, 2026-12-24): the drone is steered only from the flight screen; no control in a process of its own.
After the first good flight: other camera chips, Raspberry Pi, new flight controller protocols (`docs/FC_PROTOCOLS_ANALYSIS_UA.md`).

## Next, in this order (owner plan «План проєкту», approved 2026-12-22)
Owner page: https://claude.ai/artifact/W6jKhQg85a2Qonr2jkV9BR. A big release is followed by a drone check before the
next step.

Stage 1 — release and bench
1. 2.1.44 released (run 50916861671).
2. Bench check on camera E3822A.
3. Bench check on the owner's second drone (ArduPilot + StabX, already here), incl. OSD «тримає точку».
4. Stock firmware mirror (#850) and camera id = chip serial (#852) — merged.

Stage 2 — groups and network
1. Groups in the cloud (step 3) and uhwg multi-peer (step 4).
2. DONE: 2.1.45 released and checked on the drone (2026-12-22); its bugs are fixed in 2.1.46. A short recheck of 2.1.46 on the
   drone BEFORE step 5.
3. Step 5: direct tunnels (needs the owner's Cloudflare TURN key, `tools/meet_worker/README_UA.md`).
4. Own VPS server.
5. Security check of the new cloud code + daily cloud backup with a tested restore.
6. Step 6: Starlink test day.

Stage 3 — reliability
1. DONE 2026-12-22 (#854): flaky tests (map loader, packaged first run, e2e sound silence).
2. DONE 2026-12-22 (#860): CI on other drone configurations (virtual camera plays: no FC, ArduPilot only, older
   Betaflight + UVC camera 2, INAV; an older Uhiles is the bench e2e's 10f); every PR passes one, main all.
3. Dry run of `promote-to-stable` (`release-channel.yml`, never run yet).
4. Plain-password check in CI.
5. Audit leftovers Є, Ж, D; uh-meet record encryption and hub key rotation.

Stage 4 — camera before stable
1. A/B update (design merged, #853).
2. Signed firmware, key wipe, thermal protection check, faster boot, lower latency, camera black box
   (`docs/notes/camera-firmware.md`).
3. Ends with a full audit.

Stage 5 — first stable release.

Stage 6 — licences on (payment after ФОП), project protection.

## Deferred (after stable only)
- Herelink as an IP bridge; Raspberry Pi as a device (`misc.md`).
- Additional third-party video streams (archive, P2.6).
- Далеке майбутнє (owner 2026-12-24): relay on a Raspberry Pi, on the ground and on a carrier drone; HDMI and other video sources,
  control through an ELRS module, Walksnail Ascent — `docs/RASPBERRY_RELAY_PLAN_UA.md`.

## Release readiness
Production release only when software, packaged-app and physical evidence gates are all met; keep signed manifest/package
integrity and atomic rollback.
