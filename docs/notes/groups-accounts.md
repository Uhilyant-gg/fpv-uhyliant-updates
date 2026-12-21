# Groups, accounts, passwords, licences, distribution

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- AUDIT 2.1.37, NETWORK (2026-12-18): the hub's uh-meet id is secret now, a camera listens only to the hub PC and
  the stations, hub key rotation not built (options) — see `starlink-network.md` («NETWORK SECURITY, AUDIT 2.1.37»).
- ONE PILOT IN A GROUP (owner 2026-12-11, «А»; goes with 2.1.16; NOT verified on hardware): the agent keeps one key
  per station (slot 0 = the starting station, config id=/name=; others = files in /tmp/uhagent.keys written by each
  station over its own SSH, read once and deleted); a reader gets the status only (its 1/3/4/5/6 and status settings
  ignored, answers tagged with its own key); type 7 offer (pilot) → type 10 accept (that reader, ≤15 s) or type 8 take
  (only after the pilot said nothing 10 s — the AGENT counts); status lines uh_pilot/uh_reader/uh_offer/uh_changes (no
  VERSION bump). Station: camera_agent reader mode (_join, _role_from, offerTo/acceptOffer/takeOver), never STOP/kill
  another's agent, connections_runtime.video_owner keeps the pilot's video, takeVideo on becoming pilot, session file
  re-owned; ControlHandover.qml strip + 3 windows; «Звіти» kind «control». Video for readers NOT done (goes to the
  pilot only). Test day: two PCs on one camera, handover in the air without props.
  READ-ONLY STATUS FOR A READER (2026-12-11; NOT released, goes with 2.1.17; NOT verified on hardware): the agent
  (uhagent.c fc_wish/fc_slot_wants, per-slot fc_to) sends the flight controller's pieces to EVERY station that asks
  (one number, each tagged with that station's key; a reader's MSP questions are not taken, it hears the answers to the
  pilot's; no VERSION bump, an older agent simply sends a reader nothing). Station: a reader asks for the data in its
  status requests, fc_link takes them from the pilot's agent only (camera_agent.reads_only / reader_link = the port in
  the camera's session file; never a search, scan read or SSH reader there). cameraAgent.readOnly / readOnlyWhy
  («Керує станція «ПК А» (Іван): змінювати камеру й дрон може лише вона.»): presets refused with it (video_presets
  read_only_why), encoder_call refused (night, full frame: no SSH either), Main.qml w.readOnly: preset keys/menu,
  remote switches for pip/ircut/preset/zone, target pick, U key off; the side panel hides Зона/Захват цілі/USB; the
  strip says «Лише перегляд · керує …»; ReadOnlyNotice.qml in the middle (video goes to the pilot only); TopNotes'
  video banners hidden. «Підсумок польоту»: black box samples «reader» are no video outage (flight_verdict
  READ_ONLY_TITLE when the whole flight was read-only; alerts still count). Test day: two PCs, the reader's OSD/battery
  from the pilot's agent.
- «Втрачено» + own camera passwords (owner, 2026-12-05: «роби як радиш»; released in 2.0.48; NOT
  verified on hardware). Flight bar → the camera's preset menu → «⚠ Дрон втрачено…» (confirm): camera_lost.py
  stops the controls over IP (CameraAgent.lost, no SSH), notes the last point (flight_track, else FC lat/lon:
  MGRS + seconds old), archives it (devices.archive: identity['archive'] = by/pc/reason «lost»/at/position/access,
  syncs with the group through identity), closes access in a thread: group network member authorized=false
  (owner directly, member via /v1/camera-node/remove) + the push port forgotten (the router is NOT touched,
  owner 2026-12-05); the archive card shows who/PC/when, MGRS (click copies), access,
  «Закрити доступ» on failure; restoring a lost camera asks first (reflash advice) and gives it a new password;
  «Пристрої» warns when a lost camera answers again. Camera passwords (camera_passwords.py; owner 2026-12-06
  option «Б», replaced «one per camera»; NOT released, NOT verified on hardware): ONE random 20-char password for
  all the owner's cameras, set on the ground — the station's (Credential Manager camera/station: gens, newest
  last, ≤8 kept as logins), in a group the group's (the group server station keeps it sealed in its .keys,
  GET /v1/camera-password for members, synced into camera/group with the network; group cameras get it too);
  camera/<id> = {on: the password on that camera}. Stored before any camera is changed; chpasswd with a login that
  works, then checked. «Втрачено» (camera_lost) = a new password at once (group: POST /v1/camera-password/rotate)
  + every other camera looked at again (camera_prepare 5-minute check: «stale» → changed, never while armed;
  missed = «Обладнання» → «Підготовка» «пароль старий ⟳», changed when it next answers). First setup (claim)
  shows the same shared password. No migration of old per-camera records (owner: dev only). Passwords go only
  into the encrypted 🔒 part of a copy ({station: gens, cameras: on}; restore adds older ones, never replaces); a new password makes an encrypted
  «…-автокопія.fub» by itself (flash drive or Documents); without the account key the home screen shows
  «Нові паролі камер є лише на цьому ПК». To verify on the SSC30KQ: chpasswd/passwd, majestic HTTP login after
  the change. Ideas left: key wipe on the camera after long silence.
- ZEROTIER REMOVED (owner 2026-12-08: «видаляй повністю ZeroTier зі станції»): no ZeroTier anywhere (PC install, controller, group networks, camera build, «Зв’язок»/«Обладнання» lines, the «ZeroTier» connection kind — «cloud» is now «Через WireGuard», our firmware only); groups are WireGuard only, the group PC is the hub, every station↔station call goes over it; «Передати сервер» (ZeroTier only) is gone; no migration of old groups. Changelog line (add with the version bump): «ZeroTier прибрано зі станції: група працює лише через WireGuard (ПК групи — хаб); групу, створену на ZeroTier, треба створити знову.»
- GROUP = WIREGUARD (owner 2026-12-07/08; NOT verified on hardware): «Створити групу» checks reachability (wireguardHub.checkGroupReach: public IPv4 / IPv6 / UPnP of UDP 51847; GroupReach.qml warns, never blocks); invite code «W…» (hub key, ≤4 addresses, 80-bit secret; lobby 10.46.0.2 reaches only /v1/join); a member station (group_client.WireGuardJoin) gets 10.47.0.n, member id = sha256(key)[:10]; «Зв’язок» line «WireGuard групи» (TCP to 10.47.0.1 every 15 s, 3 misses → next address). Not done: moving a WireGuard group's server, a member offline while the group PC's public address changed (needs a new code). Test day: the lobby and the join between two PCs over the internet, Windows firewall for TCP 47600 on the tunnel.
- Paid distribution / anti-copying (2026-12-01): the owner decided to KEEP this repo public for now
  (a private repo would cost Actions minutes — Windows counts double over the free 2000 min — and CodeQL
  / secret scanning). Done anyway (PR #240): updates are served from the public repo
  «Uhilyant-gg/fpv-uhyliant-releases» (secret RELEASES_REPO_TOKEN, Pages on main / root): the signed
  manifest points its download there, the pipeline uploads the package there and pushes
  <channel>/release.json to it, the station reads it first. Since 2.0.32 (main is protected by the
  ruleset «ЗАХИСТ», GitHub Actions is not a bypass actor — owner's choice) the release does NOT commit the
  manifest here any more, only pushes the tag; the old address here stays at 2.0.31, so a station on
  2.0.31 installs 2.0.32 by hand once (the owner did / does), then updates come from the public repo.
  So the repo can go private later without breaking updates (a station must first run a version
  ≥ the next release, or install that one by hand). Agreed to add: a LICENSE «власницьке ПЗ, усі права
  захищено» (legal protection only; a public repo cannot be protected technically). Later, if the
  product goes paid: make this repo private, a per-station licence key tied to the PC (cloud account),
  harden the built app. Branch protection on main is still owner-only (Settings → Rules → «ЗАХИСТ»).
- Firmware licences (owner's idea, 2026-12-04; draft concept recorded, details later): the operator buys
  licences in the station, the balance is shown there, one licence is spent when our firmware is installed
  on a device, no licence = no flashing. Draft written to docs/REMOTE_OPERATIONS_CONCEPT.md («Firmware
  licences»), to be detailed later. Depends on cloud accounts. Open: price model, payment provider,
  offline stock, legal side (OpenIPC is open source: licence our add-ons, not OpenIPC itself).
- Proposed, not agreed: group server status card with self-check, group action log, group server
  backup to a file.
- CLOUD ACCOUNT, stage 1 (released in 2.1.42, NOT verified on real Cloudflare / Brevo / two PCs): spec
  `docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md`, plan `docs/superpowers/plans/2026-12-21-cloud-account.md`.
  Worker `uh-meet` (`account.js`), station `cloud_api/doc/station/runtime.py`, UI `CloudSignIn/CloudBlock.qml`;
  tests run the real worker locally (`serve_local.mjs`, fixture `local_cloud`). Owner steps: `tools/meet_worker/README_UA.md`
  «Хмарний акаунт». Limits: cameras of a server go to the cloud only while the station works on that server; e-mail of a
  linked account is read-only; no «delete the cloud account»; adding a second account on one PC does not turn the cloud on
  by itself. Stages 2 (roles) and 3 (group server wizard) not started.
- CLOUD SCHEME «Б» (owner 2026-12-21, after 2.1.42; replaces «А»): no encryption on the PC, no recovery code; the Worker
  keeps the data as plain JSON (camera passwords included — the owner accepted that a broken Cloudflare account exposes
  them). «Забули пароль?» = mail code + new password, data intact even with no PC left. Each PC keeps only the session
  token in Windows Credential Manager. The server still never sees the password (scrypt `authKey` from the PC). No
  migration: an old encrypted record reads as empty; re-register if needed. NEEDS `npx wrangler deploy` by the owner
  (manual, `tools/meet_worker/README_UA.md`), otherwise the old Worker refuses the new station. NOT verified on real
  Cloudflare / Brevo / two PCs.
- CLOUD PLAN STEP 1 «хмара сама себе обслуговує» (2026-12-21, after 2.1.42): the release deploys `uh-meet` itself
  (`automated-ota.yml` jobs `cloud-token` — checked first, before the Windows build — and `deploy-cloud` before
  `sign-publish`; repo secrets `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID`, missing = red release; owner steps in
  README_UA «Ключ Cloudflare для випуску»). API handshake: header `X-Uh-Api` (station `cloud_api.API` = 2; none = 1);
  the Worker serves the current and previous, older → 426 «update» («Оновіть станцію»); API 1 can no longer register.
  Registration: `signup` mails a code, `register` needs it (no account/session without a confirmed address); UI
  «Код із листа» in «Хмара» and on the wizard's «Готово». Letters a day: 70 resets + 30 sign-ups (separate shares);
  per e-mail 3 letters/h per kind, 20 register/reset tries/h; per address as before (+signup 10/h). A session of an
  account the cloud lost → 401 «gone»: the station asks its password, re-registers by the letter's code and pushes its
  whole copy. NOT verified on real Cloudflare / Brevo; the deploy job never run yet.
