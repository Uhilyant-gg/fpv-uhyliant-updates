# Groups, accounts, passwords, licences, distribution

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- FIRST SIGN-IN ON A PC AND THE CAMERAS OF THE GROUP (2026-12-28, for 2.1.54; checked against the local Worker, the new one and
  that of 2.1.53, NOT on two real PCs): the station opened the first server by its id, so «Локально» as a rule.
  `camera_home.choose_server`: the group with the most cameras of this account; the cloud does not say = the local server
  with cameras, else the newest group; a PC with cameras ADDED on it keeps its local server (one the search only heard counts not). Chosen only at the first
  sign-in (`CloudRuntime._arrive`), so the person's later choice stays. The network of the group is still joined as before.
  `group/mine` of the new Worker names the account's own cameras by group and `cameras` = all keys of them; the old one says
  neither, there the station reads every group. A Worker that is not deployed yet therefore only costs one more request a group.
  WHERE A CAMERA BELONGS: `CameraHome.place` (context property `cameraHome`): «Пристрої» says «Знайдено камеру групи» or
  «Знайдено вашу камеру» with the group's name, never «нова». `CameraAdd.belongs`: such a camera with a foreign, forged or changed
  mark is refused with the reason, no reflash is offered. Way out: delete it from the group (then only the account knows it, and it may be flashed), or the adapter. One that refuses the
  password is asked for it (it may have been reset), with the same words. A camera with no mark or another firmware may still be
  flashed. A group lists a camera by its CHIP: what the search heard is kept in the record as `seenChip`, a hint for this only
  (`chip` stays what the camera itself told preparation). Other pilots' cameras of a group that is not open are known only
  after this PC has opened that group once (`CloudRuntime.keep_group`): the new `mine` names the own ones only, on purpose.

- JOIN OF A SECOND PC HUNG 15 MINUTES (2026-12-28, second PC with rc4; the repair is NOT checked on two real PCs): the trial
  station was started from a .cmd with a `ProgramData` of its own; the elevated setup and the SYSTEM task write to the folder
  Windows itself names, so the station never saw the hub that was set up and working. `wireguard_hub.program_data()` asks
  Windows, never the environment: a trial station with its own `ProgramData` therefore uses the PC's REAL tunnel. A setup that
  ended with no hub to be seen is said at once (`UNSEEN_TEXT`), every join gives the hub's own reason (`why_not_ready`).
  Report state «place» (`CloudJoin`) = the account is in the group already and only the group's server PC can give this PC an
  address; «чекає схвалення власника» is written only when the owner was really asked (`server.asked`).
  A join asks again by itself only for what passes (`PASSES`: no internet, a busy cloud); every other refusal ends it with its reason.
  ANOTHER VERSION'S HUB (PC 1: 2.1.53 installed beside a trial): no station writes its list to a hub that is not `installed()` for
  it (`_send`). A trial (`-rc`, development) never sets such a hub up by itself: it says whose it is, and only «Налаштувати
  WireGuard», or «Спробувати ще» after that text, does it; the other station then loses the group network for good.
  `request\hub.pub`, `state.txt` or `version.txt` = a station of 2.1.53 or older set the hub up LAST (ours clears «request»).
  WAY BACK to 2.1.53 (repaired 2026-12-28; proven with 2.1.53's own parsing on temporary folders, NOT with its real elevated setup):
  2.1.53's setup stops (exit 12) at a `peers.txt` with `id`, `self` or `cam` lines. 60 s after the SYSTEM task has answered for a list
  those lines are taken out of it (`_make_plain`). NEVER delete the file: a setup or a late run of the task then makes a bare hub
  (no lobby, no peers, no member's place). A station closed
  within that minute leaves the lines; the next start takes them out (`WindowsHub.tidy`, only of a list the task has answered
  for, on a hub this station can use). Still to check on a spare PC: 2.1.54, then the
  setup of 2.1.53, «WireGuard налаштовано» and the tunnel up.
  A released station updates an older hub as before (one «Так»). NOT guarded: two stations with the SAME script version share one
  hub and each writes its whole list; do not run both in a flight.

- AN OLDER WORKER USED UP ITS HOUR (2026-12-28, reproduced on the Worker of dea56106 run locally, one hour in fast motion, two PCs):
  it keeps no `ssh`, `meet`, `v` of a station, 2.1.54 saw them missing at every read and said them again: 553 `hub` + 46 `station`
  writes, «too many» from minute 46, and then reads were refused as well. `CloudGroup._unsaid`: the same words once an hour
  (`EXTRAS_EVERY_S`) until the cloud shows them; changed words at once. After it: 1 + 1 writes, no refusal.

- NAMES, PLACES IN A GROUP, PASSWORD (2026-12-23, for 2.1.49; NOT checked on real Cloudflare or two PCs):
  NAMES: every text in QML is `PlainText {` (a bare `Text {` fails `test_qml_plain_text.py`; own markup is listed there);
  a name on a button, a list row or a hint has a `PlainText` / `HoverHint` of its own. `plain_names.py`, the group's server
  and the worker (`group.js` clean) take markup, control and direction signs out of names.
  PLACE: a station's node is made from its WireGuard key; the worker, the hub plan and the group's server take no other and
  none that another member has (409 taken); another key for a station in flight waits until it lands. Pilots do not see the
  others' e-mails and station keys (the owner, admins and the server's account do). Removing a pilot changes the code.
  «ВИЙТИ НА ВСІХ ІНШИХ ПК» and a new password by letter: the cloud first takes the account's other stations off its groups
  (`keep` = this PC), the group's server says `applied` once they are off its network, then `key_rotation` changes the keys
  and passwords (at the latest after 45 s; then «Акаунт» says which group's PC did not answer, and they change once more by
  themselves). Nothing in flight. The account's own other PC returns to the group by itself once the new password is typed.
  PASSWORD: a new one needs the current one or the letter's code; deleting the account sends a letter. Limits count by network
  (IPv6 /64, `limits.js`). Cloud API 3; since #976 every station, an older one too, needs the current
  password or the letter's code (works once the Worker of 2.1.54 is deployed). A hub before 2.1.49 never says `applied`: «Акаунт» keeps saying so until it updates.

- A DELETED CAMERA CAME BACK (bench 2.1.46, released in 2.1.47; two PCs NOT checked): the group server kept its record and gave it back at
  the next sync. Now the server remembers what was deleted (`group_server`, last 200) and refuses old copies; only a camera
  added or prepared anew returns. The station that added it or the group's owner deletes it for everyone, another pilot only
  from their own list; a deletion made offline is finished at the next sync; a camera that is flown is never deleted.
  Stations before 2.1.47 cannot delete for everyone and cannot say «anew»; their old copy is refused.
  PASSWORD: «Видалити» forgets this PC's copy; the group server's and the cloud's copies stay and are not rotated away. Uhiles
  is entered with the station's SSH key anyway. LEFT (as before): a stock-OpenIPC camera with a password of its own on a PC with
  no group and no cloud loses its only copy when it is deleted. Tests `test_camera_removed.py`.
- AUDIT 2.1.37, NETWORK (2026-12-18): the hub's uh-meet id is secret now, a camera listens only to the hub PC and
  the stations, hub key rotation not built (options) — see `starlink-network.md` («NETWORK SECURITY, AUDIT 2.1.37»).
- ONE PILOT IN A GROUP (owner 2026-12-11, «А»; goes with 2.1.16; NOT verified on hardware): the agent keeps one key
  per station (slot 0 = the starting station, config id=/name=; others = files in /tmp/uhagent.keys written by each
  station over its own SSH, read once and deleted); a reader gets the status only (its 1/3/4/5/6 and status settings
  ignored, answers tagged with its own key); type 7 offer (pilot) → type 10 accept (that reader, ≤15 s) or type 8 take
  (only after the pilot's station was silent, or on the line without sending channels, for 20 s, and only with a radio that
  works, the owner's choice of 2026-12-31, why: `control-fc.md` — the AGENT counts; before 2.1.54 any packet of the pilot's counted, so
  a station on the line whose radio was off kept the drone for ever; new line «uh_steer <ms>», an old agent does not
  say it and an old station does not read it: then as before). A pilot who never steered through THIS agent (a radio of
  its own, the setup pages, the status-only boot agent, an agent restarted in flight) is measured by the whole silence of
  the station, and «uh_steer» is not said. The pilot reads «дрон може забрати інша станція», also inside the red line.
  LEFT: a long «Тримати» on ArduPilot over CRSF looks like a healthy receiver to the reader, so its station offers no
  takeover until the hold ends; a pilot whose radio is silent for 20 s in the air may lose the drone (on purpose, M2);
  status lines uh_pilot/uh_reader/uh_offer/uh_changes (no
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
  strip says «Лише перегляд · керує … · відео, тепловізор і звук ідуть лише їй» (nothing in the middle since 2026-12-31); TopNotes'
  video banners hidden. «Підсумок польоту»: black box samples «reader» are no video outage (flight_verdict
  READ_ONLY_TITLE when the whole flight was read-only; alerts still count). Test day: two PCs, the reader's OSD/battery
  from the pilot's agent.
  NO VIDEO IS NO ALARM FOR A READER (two real PCs, 2026-12-31, trial 2.1.54-rc9; repair checked by tests only, NOT on two
  PCs yet): the reader had a red bar «Відео немає 120 с», red «Обладнання», a photo from the pilot's camera every 10 s in
  place of ReadOnlyNotice, «Відео зникло» in the black box. link_monitor.expected (= not camera_agent.video_elsewhere) →
  linkMonitor.videoElsewhere: no loss, no photo, no re-opening; bar «Лише перегляд · відео йде станції, що керує». Red for
  a reader = the camera itself silent 3 s (linkPanel cameraRed, camera_agent.reader_watch), battery and other alerts. A new
  pilot opens the video at once and has the 8 s of a start before «Відео немає»; ARM is held until its first frame (zone
  «arriving»). video_elsewhere is wider than video_mine: also the tries with the boot key and the wait for the pilot's
  agent after a camera restart; reader_watch alarms in all of them, else a dead camera looks calm (found by the review). The notice goes by the frames: over UDP
  the player says «playing» while it only waits.
  THE PILOT IS WHO OPENED THE FLIGHT, AND NOBODY BREAKS IT (owner 2026-12-31; needs the camera agent of 2.1.54; NOT on the drone yet).
  Before, the pilot was whoever's station started the agent: PC 1 sat at home as «the pilot», PC 2 opened the flight and had no video.
  And a station that restarted wrote its own address into the camera and took the picture of the flying one (37 s). Now: type 9 «my
  flight is open» (`_open_say`, with the status requests); the agent gives the drone only when the pilot's station is on its home
  screen, the controls are off and the drone is disarmed (`pilot_home`; no controller at all counts too), first one wins; the
  controls then come by `_auto` as in any flight. A pilot closed straight from its flight screen counts as gone home after 20 s of silence,
  only with a drone KNOWN disarmed. A Betaflight / INAV only answers questions and a pilot at home asks none: the station whose flight
  is open asks itself (`_may_ask`), or the drone is never known as disarmed. The video: before a push the station reads «pilot=» in /tmp/uhagent.armed
  (`camera_outgoing.guard`, code 6 = «foreign»; asked again every 5 s for 40 s, then every minute), and the agent puts the pilot's address back within 1–2 s when an older station
  moved it (`follow_kept`). The status-only agent of the image (after a camera restart, before its controls are
  taken) knows who flies only from the station's word «my flight is open» (status request, bit 3) or a pilot change
  (`boot_unknown`): until then it names no pilot, and for 120 s neither moves nor pauses the video.
  A reader that joins anew after a silence asks with its former key too (`_former_ask`): the agent may have made it the
  pilot, and takes no other key for its pilot. LIMITS: a station before 2.1.54 never says «my flight is open», so while it flies
  on the image's agent without the controls through it (the drone's own radio) its video is not put back, and in the first
  120 s its change of path does not move the video;
  a station whose program restarts before it heard that it became the pilot gets no answer until another station gets the
  drone or the camera restarts (the former key is not kept on disk); a pilot who opened the flight but did not prepare the
  camera waits ~20 s for its controls after a camera restart in the air, as after any handover (the image's agent knows
  only the key of who prepared it); a pilot whose answers were lost has no spare packets, may get the lowest video
  level, and its video address is not put back, until the first answer reaches it (the hold and the controls go on); arm state not known with a controller there (CRSF only) = no opening over a pilot at home, today's
  rules; «Адреса станції» (port 0) is not put back by the agent; an agent before 2.1.54 knows none of it.
  A trial station (from rc11) is another station than the installed one of the same PC: `trial_main.another_station` gives its agent
  secrets of its own (session, boot key, resume secret; others for another data folder) and the name «PC-trial»; before, they were
  one to the camera and one could take the flying one's session. Shared on purpose: the cameras' passwords, SSH keys, the place in the group. Changing
  between the two on one camera rewrites its boot config, as between two PCs. The keys stay in Windows' store after the trial's folder is deleted. Tests only
  (`tools/test_trial_own_keys.py`), NOT on a real camera.
  A restart that the group or the cloud asks for says why on the screen, any page, 4 s before (`main.RESTART_WHY`, `RestartNotice.qml`).
  Thermal and sound do not reach a reader either (the notice says all three). The camera-features questions over SSH every
  10 s came from the same «loss» (link_doctor → camera_features.ask_lost) and stop with it. NOT repaired, another cause:
  camera_zone / camera_pip / camera_picture / camera_refresh ask by their own timers whoever flies, and the agent answers a
  reader no encoder request (type 4): 111 × /zone and /pip in 5.5 min, all «без відповіді». Place: camera_agent.encoder*.
- «Втрачено» + own camera passwords (owner, 2026-12-05: «роби як радиш»; released in 2.0.48; NOT
  verified on hardware). Flight bar → the camera's preset menu → «⚠ Дрон втрачено…» (confirm): camera_lost.py
  stops the controls over IP (CameraAgent.lost, no SSH), notes the last point (flight_track, else FC lat/lon:
  MGRS + seconds old), archives it (devices.archive: identity['archive'] = by/pc/reason «lost»/at/position/access,
  syncs with the group through identity), closes access in a thread: group network member authorized=false
  (owner directly, member via /v1/camera-node/remove) + the push port forgotten (the router is NOT touched,
  owner 2026-12-05); the archive card shows who/PC/when, MGRS (click copies), access,
  «Закрити доступ» on failure; restoring a lost camera asks first (reflash advice) and gives it a new password;
  «Пристрої» warns when a lost camera answers again. Camera passwords (SUPERSEDED 2026-12-21 by «HIDDEN PASSWORD PER
  CAMERA» below; camera_passwords.py; owner 2026-12-06 option «Б», replaced «one per camera»; NOT released, NOT verified on hardware): ONE random 20-char password for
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
- LICENCE FOUNDATION built 2026-12-21 (PR «Ліцензії: основа»; NOT released, NOT checked on a real camera or the real
  Cloudflare): Worker `licence.js` (ledger, bindings, developer API, prices) + `payments.js` (stub provider);
  station `licences.py`, `LicenceLine.qml` («Ліцензії: N» in «Акаунт»), `DeveloperPanel.qml` (developer only),
  the line under «Камеру буде прошито…» (CameraAddDialog), the gate right before writing in camera_reflash /
  camera_flash. Off until the owner sets the Worker secrets DEVELOPER_EMAILS and LICENCES=on (README_UA.md).
  Tests: `test_licence_worker.mjs`, `test_licences.py` (grant → flash −1 → re-flash free → take back against
  serve_local), `test_licence_ui_qml.py`. Waits: ФОП + monobank acquiring for payment, the camera ticket check.
- Proposed, not agreed: group server status card with self-check, group action log, group server
  backup to a file.
- CLOUD ACCOUNT, stage 1 (released in 2.1.42, NOT verified on real Cloudflare / Brevo / two PCs): spec
  `docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md`, plan `docs/superpowers/plans/2026-12-21-cloud-account.md`.
  Worker `uh-meet` (`account.js`), station `cloud_api/doc/station/runtime.py`, UI `CloudSignIn/CloudBlock.qml`;
  tests run the real worker locally (`serve_local.mjs`, fixture `local_cloud`). Owner steps: `tools/meet_worker/README_UA.md`
  «Хмарний акаунт». Limits: cameras of a server go to the cloud only while the station works on that server; e-mail of a
  linked account is read-only; no «delete the cloud account»; (step 2: a second account joins the cloud after the switch). Stages 2 (roles) and 3 (group server wizard) not started.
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
- PLAN STEP 2 «ОДИН АКАУНТ» (2026-12-21, after step 1 / PR #843; not released): one account = e-mail + password + call
  sign, in the cloud by itself — no «Увімкнути хмару» / «Вимкнути на цьому ПК», no second password. Wizard: «Вітання» →
  «Акаунт» (Пошта, Пароль with 👁, Позивний; no repeat, no station name — that is in «Сервери») → «Пошта» (the letter's
  code; «Пізніше» allowed) → «Готово»; «У мене вже є акаунт» = sign-in as before. An e-mail that already has a cloud
  account with the same password is simply joined (no letter). OFFLINE FIRST RUN: the profile is made and the station
  works; the password waits in Credential Manager (`cloud/pending-<person>`, with when the letter went) until the cloud is
  reached, every sync retries quietly; the code is then asked by a quiet home-screen line (`homeCloudNote`, from
  `cloudAccount.note`) and in «Акаунт»; a restart within 30 min sends no second letter. Another password in the cloud /
  closed address: retries stop, the password is asked in «Акаунт». «＋ Додати акаунт»: that account joins after the
  station switches to it (`joinLater`). «ВИЙТИ НА ВСІХ ІНШИХ ПК» in «Акаунт» (current + new password; not in flight;
  needs the cloud online): the Worker's `password` call ends every other session (they ask the new password), then
  `key_rotation.py` makes new station SSH and flash-mark keys (old ones kept as logins in key_history) and a new random
  cameras' password (the owner's own one is cleared: the other PCs knew it; synced as `secret:camera-own` with `p: ""`).
  `camera_prepare` reaches each camera on the ground (never armed): Uhiles gets its station-key list written without the
  old key (an old key of this account named in the group's list is never written back), its flash mark re-signed with
  the new key; other firmware gets the new password. Cameras not reached yet are listed in «Акаунт»
  (`key-rotation.json`, kept on the PC that pressed it). Limits: a group camera waits for the group server's list; in a
  group whose password comes from the group server the camera password is the group owner's to change; old keys stay in
  key_history (cameras no longer take them). Tests: `test_cloud_runtime.py` (two PCs on `serve_local.mjs`: offline first
  run, joining, «Вийти на всіх інших ПК»), `test_key_rotation.py`, `test_cloud_ui_qml.py`. NOT verified on Windows by
  hand, real Cloudflare/Brevo, a real camera.
- A SIGN-OUT WHOSE ANSWER WAS LOST (audit M2, for 2.1.54; checked on the local Worker only): `key_rotation.expect` notes it
  (`unsure`: account, time, never a password) before the request. The old session or old password still works = nothing was
  done (unless the cloud ended that session, or the password was set anew by a letter: then it was); the new password works = the station reads its groups (`cloud_groups.unfinished`) and changes the keys after their
  servers, once, on the ground. What the key store refuses (`again`) is tried again by itself, only that part: a second change
  of what did change would push the older keys out of the 8 kept. Worker: `dropOthers` names a group again while its server
  is behind; `release` stops at any refusal; a new group is made before the account's list names it; wrong keys at a password
  confirmation count for each session. Left on purpose: a PC taken out of the group keeps its account session until the
  password changes (the account cannot tell which session is that PC's); claiming a camera nobody claimed by its number (it
  opens nothing, and a proof could refuse the owner's own camera).
- HIDDEN PASSWORD PER CAMERA (owner 2026-12-21; replaces «Б» one-for-all and «Задати свій»; not released, NOT verified
  on hardware): `camera_passwords.py` makes a random 20-char password for EVERY camera (`camera/<id>` in Credential
  Manager: `gens` newest last ≤8 kept as logins, `on` = the one on the camera + `onAt`, `login` = typed once in
  «Додавання камери»). Never shown, typed or copied: «Акаунт» has one line «Паролі камер — окремі для кожної камери,
  керує станція» (+ how many still wait); «Задати свій», `setOwnPassword`, `camera/own`, the home banner's «Задати
  пароль» are gone. Only exception: the one-time claim on the official firmware's first-setup page (a person must type
  it there; Uhiles is flashed right after and takes the station key only). Uhiles cameras: key only, no password.
  The old shared `camera/station` / group `gens` / `camera/own` stay older logins; a camera still on one gets its own on
  the ground (`own_state` «stale» → `ensure_now`). Changes, always stored first, put on the camera only on the ground:
  «Втрачено» = a new one for THAT camera only (`rotate_camera`; the others keep theirs, no recheck of other cameras);
  restore from the archive = a new one too; «Вийти на всіх інших ПК» = every camera (`rotate_all`; in a group the
  owner's server rotates the group cameras, a member leaves them to the owner); a station removed from a group
  (`group_server.remove`, also via remove_pilot) = the server gives every group camera a new one. Group: the server
  keeps `keys.cameraPassword = {gens: old shared, cams: {id: gens}}` sealed; stations POST `/v1/camera-password`
  `{propose: {id: gens}}` at each sync (the first one heard is kept), `/v1/camera-password/rotate {camera}`; stations
  store it in `camera/group.cams`. Cloud: `secret:camera-on:<id> = {gens, on, onAt, login}` merged (union by `at`,
  newest `on` wins); a camera new on a PC gets its secret at the next pass 3 s later (`cloud_runtime`: full pull after
  devices arrive). 🔒 copy: `{station, cameras: {id: {gens, on}}}` (old `{id: on}` still read). «Повернути стандартну
  прошивку» drops the camera's `on` (`flashed_stock`). Tests: `test_camera_passwords.py`, `test_cloud_runtime.py`,
  `test_flash_mark.py` (group server), `test_camera_lost.py`, `test_key_rotation.py`; e2e `run_hidden_passwords`
  (virtual camera: two ids → two passwords, a second «PC» logs in, a new one on the ground).
- PLAN STEP 4 — CAMERA KNOWS EACH STATION + ITS OWN CLOUD PASS (2026-12-22; built, NOT released, NOT verified on a
  real camera). Firmware `uhwg` (fpv-uhyliant-firmware PR #77): `/etc/uhyliant/wg.peers` = one peer per station
  («<key> <ip/32> <meet id|-> <endpoint|->»), `uhwg peer list|add|del|set` act at once and are kept; the hub stays as it
  is; a config with no hub (step 5) and up to 4 `address=` are accepted; a station with a stale handshake is looked up
  in the rendezvous (≤ every 60 s); `uhwg token set|hash|clear` = the camera's pass (`/etc/uhyliant/cloud.token`); every
  120 s, ONLY with a fresh station note armed=0, the camera asks `GET /v1/cam/<camera meet id>/removed` and drops those
  stations itself (never the hub). A fresh note armed=1 refuses every `peer`/`token` change (exit 3). `uhwg clear`
  («Втрачено») wipes stations and pass. `uhwg status`' handshake/rx/endpoint are now the hub's (were the first peer's).
  Worker `tools/meet_worker/camera.js` (own file; storage = the `Where` class under «cam:<id>», no migration):
  `PUT /v1/cam/<id>/pass` (first pass pins; a new one needs `{"old"}`), `GET|PUT /v1/cam/<id>/removed` (that pass
  only), `setRemoved(env, id, keys)` for the group object (step 3/5, server side). Station: `camera_pass.py`; the pass
  is kept in the camera's record of `camera_passwords` (`pass`, `passAt`, `passOld`; to the account with
  `secret:camera-on:<id>`, newer wins), made anew with every camera-password change; `camera_prepare._pass_step` puts
  it on the camera only when it has none or this account's earlier one («other» = someone else's camera, left alone,
  looked at every 30 min), pins it in the cloud, retries every 5 min while offline. The peer LIST is not sent yet (step
  5 gives it: `camera_pass.peers_command`). E2E: `run_ours_stations` (virtual camera, real uhwg). Firmware needs the
  tag of the next station release (camera tag = station version).
- STEP 3 «ГРУПИ В ХМАРІ» BUILT (2026-12-22, option «А» step 1; NOT verified on Windows, a real hub or two PCs — CI only):
  Worker `tools/meet_worker/group.js` (+`test_group_worker.mjs`): group/account-list/camera/code objects, roles owner/
  admin/pilot, code `UH-XXXX-XXXX-XXXX` + approval, a new PC of a member joins without approval, remove/leave → stations
  into `removed` + `passwordGen`+1, hand over (owner → admin), delete group, reserved `service` address, camera = one
  account + one group, `POST /v1/account/delete` (group → admin / oldest member / deleted). Station `cloud_groups.py`:
  the hub station makes its cloud group by itself and FOLLOWS it every 20 s (admit approved stations, publish hub key/
  addresses, remove gone stations, rotate camera passwords) only while idle and never a station holding a flight lock
  (it waits until landing); a member joins with the UH code (`CloudJoin`, no lobby); «Налаштування сервера» shows roles,
  «Зробити адміном», «Передати групу» (asked twice), removal asked first; a removed member is told, leaves by hand.
  Cameras in the group and deleting the account: done, next entry. Legacy lobby members of an existing hub are dropped
  at the first follow (dev only). Step 5 (direct tunnels, removing group_server/lobby/WireGuardJoin/GroupReach) not started.
- «ЗАБУЛИ ПАРОЛЬ?» IN «АКАУНТ» (2026-12-22, bench 2.1.45; released in 2.1.46, NOT checked with real letters, real Cloudflare,
  two PCs): beside «Змінити пароль», where the current password is asked, and where the cloud asks the password (one such
  button at a time). A press sends the letter at once; then one row, code + new password (`CloudBlock.qml`).
  `cloud_runtime.forgotPassword` / `newPassword` / `cancelForgotten`; no Worker change. The CLOUD decides which letter:
  `signup` first, and «exists» → `forgot`; so an account in the cloud is reset (data stays), one only on this PC (or lost
  by the cloud) is registered with the new password. The station's own password changes only after the cloud took the code;
  no internet → «пароль не змінено», the code and what was typed stay for another try. Other PCs then ask for the new one.
  Refused in flight, without an e-mail, and when the e-mail of an account outside the cloud was changed after its password
  (`account.email_changed_since_password`): else anybody at this PC could write his own e-mail and get in.
  The cloud sends ≤3 letters/h per kind and does not say when it sent none: the text names the limit, the last code holds.
  The first letter's code line now says that it only confirms the e-mail and the password stays the one typed.
  Tests: `test_cloud_runtime.py` («forgotten»), `test_cloud_ui_qml.py`.
- STEP 3, CAMERAS IN THE CLOUD GROUP + «ВИДАЛИТИ АКАУНТ НАЗАВЖДИ» (2026-12-22; released in 2.1.46, NOT verified on
  Windows by hand, real Cloudflare, two PCs or a camera: tests against the real Worker run locally).
  `cloud_cameras.py`, no button: after every read of the group (20 s) and every change of the cameras the station
  compares its cameras with the group's list in the cloud and does the ONE thing missing, then looks again. So a camera
  just prepared, a group just made/joined, cameras from before, no internet, signed out and a restart are one case.
  Kept per account in `cloud-cameras.json` ({cameras, leave, refused}). Only while `station_idle` (never armed, recording,
  flashing, adding); it never touches a camera, and flying never waits for it.
  Which cameras: network, `ready`, prepared with a flash mark (`prepared.flash`), not archived. WHOSE: the action CLAIMS
  the camera for the caller, so only one's own is sent: the group server's `addedNode` → the account of that station in
  the cloud group (`node_account`, `is_mine`); before the server names it only a camera with no `groupAddedBy`.
  Leaving: «Прибрати пристрій»/«Втрачено»/«Видалити» → `uncamera` (it stays bound to its account = anti-theft, a restore
  from the archive puts it back); stock firmware → `release` (free for anyone). Taken out on another PC or by the group's
  owner → not put back until prepared anew. An older record of the same camera (shared keys) never takes the live one out.
  Refusals, in «Налаштування сервера» under «Камери групи (N)», in words, always with «Літати можна як завжди»: `owned`,
  `in group` (NOT moved by itself: two PCs would fight over it), `full` (100); asked again every 30 min.
  Every member sees «Камери групи (N)»: name · whose. The ⚙ confirmation of the stock restore had one hard-coded promise;
  now `camera_release.note_for` says what is true for this camera (own in a group / own in none / another's, with the
  call sign / unknown to the cloud = nothing said).
  Worker: a refused `camera` (`full`, `too many`) left the camera's record saying «in this group», so no group could take
  it → unclaimed now; the answer has `id` (its one id). The station works with the old Worker too; live with the release.
  «Прибрати» a server from the list also leaves its cloud group (`removeServer`), else its cameras stayed «in another».
  ACCOUNT: in the cloud there are two items at the bottom of «Акаунт»: «Прибрати з цього ПК…» (the old one; the cloud
  account stays) and «Видалити акаунт назавжди…» (what is erased, the password again → `cloud_runtime.deleteAccount` →
  `POST /v1/account/delete`; this PC lets the account go only after the cloud did). Licences are by e-mail, not touched.
  STILL MISSING UNTIL STEP 5: a member reaches the group's cameras only through the hub PC (its records, addresses,
  passwords, «Летить»); hub off = the member sees the cloud list and cannot fly over the internet. After the hub's owner
  hands the group over or deletes the account, the network does not move to another PC.
  Tests: `test_cloud_cameras.py`, `test_cloud_groups.py`, `test_cloud_runtime.py`, `test_cloud_ui_qml.py`,
  `test_camera_release.py`, `test_release_worker.mjs`.
- «ВИЙТИ» NEVER DELETES A GROUP FOR EVERYONE (2026-12-22; released in 2.1.46, NOT verified on real Cloudflare or two PCs:
  tests of two and three stations over the real Worker run locally, `test_cloud_leave.py`). Reproduced before the fix: after
  a hand-over the new owner's «Вийти з сервера» deleted the cloud group; so did the owner's SECOND PC (it joins his own group
  in mode `member`), with no hand-over at all. Cause: the words came from `account.mode`, the action from the cloud role.
  Now both come from one place, `cloud_groups.leave_view` (by the cloud's record: role, `hub.account`, who else is in it):
  owner whose account has the hub PC (also on his other PC) → «Видалити сервер групи», «зникне для всіх»; owner without
  the hub → «Вийти з сервера», the group goes to an admin, else to its oldest member (the question names him), and apart
  «Видалити групу для всіх…»; a former owner → «Вийти», and that the group's network on this PC stops; alone → it is gone.
  «✕» in the list of servers asks the same (`askLeave` reads the cloud first; before, an owner there was refused silently and
  stayed the owner of a group he could not see). The cloud first: no answer / signed out / refused → nothing changes on
  the PC either and the window says why (`leaveError`); never in flight, also when it begins while the cloud answers.
  Worker (no migration): `leave` by an owner hands the group over (`heir`, the same as on account deletion) or, with nobody
  left, deletes it; `delete` needs `{everyone: true}`, else from an owner whose account has no hub it is only `leave` (so a
  2.1.45 station does no harm after a hand-over). NOT covered for 2.1.45: the owner's second PC there still deletes (the
  cloud cannot tell it from the server PC) → update it. A new station with the old Worker: an owner is refused, nothing changes.
- «ПОВЕРНУТИ СТАНДАРТНУ ПРОШИВКУ» FREES THE CAMERA IN THE CLOUD (2026-12-22; CI only, NOT on a real camera/Cloudflare):
  Worker `POST /v1/group/release {cameras}` — only the camera's own account: out of its group (version+log as
  `uncamera`), its `c:`/`a:` records gone; anyone else 403 «owned»; a repeat is harmless (`test_release_worker.mjs`).
  ONE CAMERA ID: a camera is known by several keys (chip serial first, then MACs, `licences.camera_hashes`, #852); the
  `camera` action takes `{camera, aliases}` and the cloud ties every key to the id it was FIRST seen by, so a camera seen
  by its MAC (older station) and later by its chip is the same camera on every PC. Station `camera_release.py`: called
  by `camera_reflash` only after the stock image is written; offline/signed out → `DATA/camera-release.json`, sent at
  the next sign-in/start; Uhiles back from the same account (network or adapter flash) drops it. A non-owner is told in
  the result and, when the cloud group shows the camera as another account's, already in the confirmation. Licence
  binding unchanged. Known limit: a camera already on stock that its owner never released can be freed only by putting
  Uhiles back from the owner's account and restoring again (no workaround by design).
- CLOUD COPY EVERY DAY + RESTORE (2026-12-23, owner approved; OFF until the owner's steps, NOT run on real Cloudflare or
  GitHub). Owner steps and restore: `tools/meet_worker/README_UA.md` «Резервна копія хмари» (one command
  `node backup_setup.mjs`). A PRIVATE repo (`fpv-uhyliant-cloud-copies`) pulls at 02:17 UTC (`backup_repo/`): lists
  object ids by Cloudflare's REST API (read-only token), the Worker (`backup.js`, DO `Backup`, migration `v5`) answers
  only ciphertext (RSA+AES-GCM, signed seal; private key only in the owner's file), kept as releases (14 daily + 8
  weekly); red run = GitHub's letter; the Worker writes to `DEVELOPER_EMAILS` when off (Mondays) or 3 days without a
  copy. Restore `backup_tool.mjs restore` into an EMPTY database only (route off without the temporary secret
  `RESTORE_TOKEN`), `try` = the same into memory on the PC. RULES FOR LATER WORK: a new Durable Object class or a new
  kind of stored key must be added to `backup.js` (`KINDS`, `durable`) or it is not copied (`test_backup_worker.mjs`
  checks the classes; counters `hits:*` and codes are left out on purpose, `account.unproven` and `hub.applied` go with
  their records); names of accounts/groups/cameras/codes are worked out from the data, a `Where` object records its
  own (`keepName`). Limits: a camera pass not used since this deploy has no name yet (restorable only into the same
  Cloudflare account); after a restore stations take the copy's older data for what they had not changed (a station fix
  would be «cloud version went back → keep mine»); sessions are not restored; if stations re-created accounts before the
  restore, the full restore refuses.
- RESEARCH «POINT 8»: THE GROUP IN THE CLOUD, NO GROUP SERVER ON A PC/VPS (2026-12-21; research only, nothing built;
  the 8-point account concept the owner approved that day is in the spec, section «Погоджена концепція»).
  **Answer: yes, feasible — fully for membership/roles/invites/passwords, and for the network if each station becomes
  its own tunnel end and the camera keeps one WireGuard peer per station (a firmware change).**
  What the group PC does today and what replaces it:
  | Today (group PC) | Code | Without a group PC |
  |---|---|---|
  | members, e-mail+password (PBKDF2), join request → owner approves, remove pilot/station, station names | `group_server.py` `request/decide/remove_pilot/remove` | a «Group» Durable Object in `uh-meet` next to `account.js`; who = the cloud account's session; roles owner/admin/pilot |
  | invite code «W…» (hub key, ≤4 addresses, 80-bit secret) + WireGuard lobby 10.46.0.2 | `invite_code.py`, `group_client.WireGuardJoin`, hub `set_lobby` | a short code checked by the Worker over HTTPS; no lobby, no reach check before «Створити групу» |
  | group settings, drone/video presets, personal settings | `/v1/group/settings`, `/v1/me/settings`, `group_sync.py` | group settings in the Group object; personal ones already in the account (stage 1) |
  | camera list «додав», «Летить: <who>» lock, key journal | `/v1/cameras`, `/v1/flight`, `_key_journal` | the Group object (lock = a record with a time-out; the camera agent stays the real authority) |
  | group camera password (gens, sealed in `.keys`), rotate on «Втрачено» | `/v1/camera-password[/rotate]` | the Group object (readable, as scheme «Б» already accepted); the change on each camera stays a station job (`camera_prepare` «stale» check) |
  | stations' SSH keys, flash trust | `/v1/ssh-keys`, `/v1/flash` | the Group object |
  | WireGuard hub: one key (SYSTEM), every camera and member station is its peer, it forwards camera → hub PC → member | `wireguard_hub.py` | **every station is its own tunnel end** (a lone station already is); the camera has one peer per station of its group(s) |
  | rendezvous: the hub publishes its place, the camera looks it up, both punch | `meet.py`, firmware `uhwg` | the same, per station (every station publishes; the camera looks up the stations it has) |
  | TURN relay for CGNAT on both ends, outside check | `turn_relay.py`, `hub_probe.py` | the same code, run by every station for its own link |
  | handover, one pilot, reader status | camera agent `uhagent` (per-station key slots), `camera_agent.py` | unchanged: it never needed the hub, only a path to the camera |
  Firmware: `uhwg` today sets ONE peer (`hub_key`, `endpoint`, `allowed=10.47.0.0/24`). Kernel WireGuard takes many;
  needed: `peer=<key> <its /32> <meet id>` lines (≈1 firmware PR, Uhiles release). Addresses: the Worker hands out
  unique ones (stations 10.48.x.y, cameras 10.49.x.y), so a station in two groups never collides.
  Who changes a camera's peer list: ADDING — only a station over its existing tunnel/SSH (`uhwg set`), as today;
  REMOVING — also the camera itself: at every look-up it reads «peers removed» from the Worker (the Worker can only
  take a peer away, never add one, so a broken Cloudflare account can ground a camera but not open it).
  What is lost: (1) creating/joining a group needs internet (flying does not: the station keeps a local copy of the
  group, its cameras and passwords; LAN flights work offline as now); (2) the «own server on a VPS/Мій ПК» idea and the
  stage-3 wizard — dropped, that is the gain; (3) a removed member is cut off when each camera next looks up (≈1 min)
  or a station touches it, not at once as on a hub (cameras switched off then: at their next boot, before any flight);
  (4) group data sits readable in Cloudflare (already accepted with scheme «Б»).
  What is gained: no PC must stay on for the group (today the hub PC asleep = every member grounded); member video goes
  camera → its pilot directly, not through a hub PC on another ISP (less delay, one hop fewer to fail); no UPnP/router
  step for a group; one service for accounts, groups, rendezvous and TURN.
  Risks: (a) Cloudflare free tier — Workers and Durable Objects about 100 000 requests a day each (check the current
  page before building); a group of 5 PCs + 10 cameras looking every 30 s ≈ 43 000 → look-ups only while a link is
  stale, sync on change (WebSocket with hibernation), not by a timer; TURN has a free monthly allowance, 4 Mbit/s video
  ≈ 1.8 GB/h. (b) Cloud down: flights in progress go on (the tunnel is direct); a camera whose IP changed cannot be
  found again until it is back (the same as today: the hub uses uh-meet too) — LAN and «Адреса станції» still work;
  joins, approvals, removals and rotations wait. Rule: no step of a flight ever waits for the Worker. (c) Every
  station behind CGNAT (Starlink without IPv6, SIM) now needs its own reachability or TURN — today only the hub PC
  did; Starlink gives public IPv6, so mostly direct; TURN covers the rest (needs the owner's TURN key). (d) The camera
  keeps a link to several stations: only stations whose rendezvous record is fresh get keepalives.
  Size: about 8 station/worker PRs + 1 firmware PR — Worker Group object + tests (2), station groups through the cloud
  with roles/invite/approval UI (2), per-station tunnel end for group cameras + peer adding/removing (2), removal of
  `group_server.py`/lobby/`WireGuardJoin`/`GroupReach` (1), CI e2e: two stations + virtual camera with two peers +
  local Worker (1); firmware `uhwg` many peers + «removed» look-up (1). The old plan's stages 2–3 were 5 PRs plus a VPS.
  Options: **А (recommended)** = all of the above, in two steps: first groups in the cloud while the PC hub still
  carries the network (stations then need no group server; works with today's firmware), then per-station tunnels
  (firmware) and the hub goes. Б = stop after step 1: the cloud for groups, one PC keeps being the network hub (less
  work, but the hub PC must stay on and reachable, extra delay). В = the old plan (group server on «Мій ПК»/VPS +
  wizard): most work, the owner runs a server.
  OPTIONAL «СВІЙ СЕРВЕР» (asked by the coordinator 2026-12-21; default stays: the group in the cloud, nothing to rent).
  For a group owner who does not want the group in Cloudflare: the SAME group service on his VPS, the station only
  points that group to another address. How: the Worker code runs outside Cloudflare on `workerd` (Cloudflare's
  open-source runtime; Durable Objects with storage on the VPS disk) — the repo already runs the real worker locally
  (`serve_local.mjs`); HTTPS by Caddy (free certificate), TURN by coturn (already in CI), rendezvous on the same
  service. Accounts stay in Cloudflare; only the group's records (members, roles, cameras, group camera password,
  rendezvous of its stations/cameras) live on the VPS. The address goes inside the invite code, so members do nothing.
  Cost for the owner: a VPS ≈ 4–6 €/month, a domain or a free DNS name; the station installs it over SSH (password not
  kept). Size: ≈3 PRs (VPS package + SSH install, a per-group «service address» in the station and the firmware look-up,
  CI e2e against a second local service) + upkeep: two places to update at every release, his VPS = his security.
  What he gets: Cloudflare (the project's account) never sees that group's data. What he loses: the VPS down = that
  group cannot be joined/changed and its cameras cannot be re-found after an IP change; updates of the VPS are his.
  **Recommendation: not in v1.** Build v1 so that the group service address is a field of each group (in the invite
  code and the camera's config; default = `uh-meet`): this costs nothing now and keeps «свій сервер» a ≈3-PR add-on
  later, if a real group asks for it. Not building it at all saves the PRs and the release upkeep; the owner's
  «simplify» rule favours waiting.
