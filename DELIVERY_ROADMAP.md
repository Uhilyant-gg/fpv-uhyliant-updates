# FPV Uhyliant — delivery roadmap (state: 2.1.38, 2026-12-19)

Authoritative: current `main`, `CLAUDE.md` (open items) and `docs/notes/` (details per topic). The old long roadmap is kept
verbatim in `docs/notes/roadmap-archive-2026-12-19.md` (P0.x stories, E0–E8, P1/P2 ideas, P2.6 third-party streams).

## Rules that stay
- UX-first, maximum automation, zero config; works on any drone (universality rule in `DEVELOPMENT_GUIDE.md`).
- CI is software evidence, never hardware evidence. Nothing is «works» until the owner's «Тести» page or a bench run says so.
- Loop: audit `main` -> biggest real pain -> small vertical slice -> tests -> PR -> merge only on green CI.
- Report the measures apart: repository software / packaged app / physical hardware / production release. No single «%».

## Where we are (2.1.38, channel «test»)
- Done, covered by CI only: station (flight screen, OSD, health/next action, devices, backups, timeline, recording, broadcast,
  Starlink window), camera agent + Uhiles firmware (v2.1.38), control over IP, FEC video sender, WireGuard group + uh-meet,
  update channels stable/test with withdrawn versions and rollback memory, virtual camera + e2e in CI.
- Project audit 2.1.37: themes A–Г and Д-fixes released in 2.1.38 (list in `docs/notes/releases.md`).
- NOT verified on a real camera / drone / live network / Windows by hand: everything in `docs/notes/testing.md`
  «Not yet verified» (incl. the 2.1.38 list: channel switch, MKV after power cut, «Оновіть станцію», secret hub id,
  video after «connection reset», FEC reset, update pause in flight).
- Physical OpenIPC hardware E2E (old E0/P0.7) stays release-blocking for hardware claims.

## Next, in this order
1. Bring camera E3822A back onto the network (owner + Claude, bench).
2. Cloudflare TURN key from the owner (`tools/meet_worker/README_UA.md`) — relay is OFF without it.
3. Test day: owner updates station + camera, ticks «Отримувати тестові версії», runs «Тести 2.1.38»; live Starlink test.
4. First `promote-to-stable` (`release-channel.yml`, never run yet).
5. DONE 2026-12-22: CI on other drone configurations (virtual camera plays: no FC, ArduPilot only, older Betaflight +
   UVC camera 2, INAV; an older Uhiles is the bench e2e's 10f); every PR passes one, main all (`docs/notes/testing.md`).
6. Audit 2.1.37 themes Є («Авто» counter/jitter, ARMING_RUDDER) and Ж (tidy-up; docs part done), then D (tests/CI).

## Deferred (owner: «повернемося пізніше»)
- E5 WireGuard test; theme Е (uh-meet record encryption, hub key rotation).
- Camera firmware ideas: faster boot, thermal protection, camera black box, lower latency, A/B, signed firmware, key wipe
  (`docs/notes/camera-firmware.md`). Herelink as IP bridge; Raspberry Pi as a device (`misc.md`).
- Cloud accounts, paid distribution + firmware licences, group server self-check/backup (`groups-accounts.md`).
- Additional third-party video streams (archive, P2.6).

## Release readiness
Production release only when software, packaged-app and physical evidence gates are all met; keep signed manifest/package
integrity and atomic rollback.
