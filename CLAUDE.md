# FPV Uhyliant: notes for AI-assisted development

- Read `DEVELOPMENT_GUIDE.md`, `PRODUCT_UX.md`, `DELIVERY_ROADMAP.md` and `docs/REMOTE_OPERATIONS_CONCEPT.md` before changing code.
- **Maximum automation is an owner directive for the whole project.** Before adding any field, button or step, apply the
  maximum-automation checklist in `DEVELOPMENT_GUIDE.md`: the station detects, configures and verifies by itself, and asks
  the operator only for what it cannot know.
- The product owner is not a programmer: explain results in simple Ukrainian, show screenshots of UI changes.
- Work on a new branch per change (the old `automation/copilot-autopilot` is gone), open PRs to `main`; merge your own PR only when CI is fully green.
- Checks before a PR: `ruff format src tools && ruff check src tools`, `cd src/app && python -m pytest -q -p no:cacheprovider .`,
  `python tools/project_doctor.py` (READY), and the QML smoke tests under xvfb.

## Working economically (owner decision, 2026-11-29)

- Short answers in simple Ukrainian: what was done and what is needed from the owner; no long explanations.
- One screenshot per UI change, not several.
- Run the full checks once, before committing, not after every small step.
- Do not re-ask what is already decided: decisions live in `docs/REMOTE_OPERATIONS_CONCEPT.md`.
- When offering options, mark the recommended one; "роби як радиш" means take it.
- Owner rule (2026-12-01): when anything is unclear, ask first and propose options (how to do it better,
  the recommended one marked); do the work only after the owner agrees.
- A new big topic starts in a new session; keep the open items below current so the next session can start from them.
- Owner rule (2026-12-04): after EVERY new release, make a check list for the owner (an artifact page like
  «Тести 2.0.43»: one line per check, only «так/ні» buttons and a note field, the result copied back as text);
  only what changed in that release plus what is still unchecked from the previous list.

## Open items (keep current)

- CURRENT STATE (2026-12-12): RELEASED 2.1.21 (run 48899595662; «Тести 2.1.21» https://claude.ai/artifact/VzmiYYCa18Apm5ZQ5ZsFCb;
  Uhiles v0.2.22 pinned; PRs #592–#599, fw #46/#47). 2.1.20 = WireGuard tunnel no longer restarted at station start (#592).
  2.1.21 = Starlink: real dish state (fw 2026.11 dropped field 1006), dish outage log in «Підсумок польоту», PC-side dish,
  FEC up on dish loss, read-only menu (#594); camera search every 2 s, «Авто» ignores ≤1.5 s handovers (#595); uhguard 15 min
  + agent requests = station present (#596, fw #46); Cloudflare TURN relay (#597, fw #47; OFF without the owner's TURN key —
  the owner does NOT want to give a card for now); tunnel back 2–3 s after a network change on the bench
  (tools/virtual_camera/net_move.py, CI) (#599). OWNER'S LINKS: main = wired ISP, WHITE IPv4, no IPv6; backup = a second
  Starlink (IPv6); drone on its own Starlink; never mobile internet. Hotspot test 2026-12-11: no direct path (both CGNAT).
  Bench autotest 2.1.20 (https://claude.ai/artifact/4X6MEz2bXtT8mkSaL8aQzh): 26 так / 1 ні (fixed) / 11 wait (radio 17–20,
  35–38; daylight 12, 21) — owner: the rest at the next release. FC channel 5 (ARM) stuck at 1675 from the last radio session.
  NEXT: live test — drone on Starlink, PC on wired ISP (UPnP on), then PC → backup Starlink without props. NEXT 2.1.22.
- STARLINK BUTTONS (owner's «так» on the Starlink menu, 2026-12-11; NOT released; live trials on the owner's dish
  2026-12-12, firmware 2026.11): starlink_control.StarlinkControl (starlinkDish.control) + StarlinkControls.qml in the
  Starlink window: «Перезавантажити антену» (M11), «Тиша в ефірі» (M24, inhibit_rf), «Ігнорувати GPS» (M23), «Скинути
  мапу неба» (M20), «Відкладати оновлення на 3 дні» (M15), «Танення снігу» (M18), and through the Starlink ROUTER next
  to that dish (192.168.1.1:9001; the dish answers ping/speed test «Unimplemented»): «Тест швидкості» (M21, ≈30 с),
  «Пінг» (M22: 1.1.1.1 + 8.8.8.8; the TCP/UDP port test has no answer in the protos — not built), «Перезавантажити
  роутер» (M12; hidden for a Mini). Which dish: written, or picked when there are two; risky ones ask first («1–2 хв
  без зв’язку, дрон піде у failsafe», «цей ПК теж залишиться без інтернету», «ДРОН У ПОВІТРІ!» while armed / maybe
  armed; «тиша» on the drone's dish: cannot be undone from the station). TRIED on the real dish: ping + speed test
  (router) OK, clear sky map OK, inhibit_gps(false) / inhibit_rf(false) accepted (no change), dish_set_config
  PERMISSION_DENIED without a Starlink login (the station learns it by sending the CURRENT value when the window
  opens, then greys M15/M18 with the reason). NOT tried (cut the link; the owner's OK through the coordinator first):
  dish reboot, router reboot, «тиша» ON, «ігнорувати GPS» ON. Recorder events starlink-command(-done). Tests:
  test_starlink_control.py (fake dish + router, real TCP gRPC-Web, requests byte for byte as the protos say).
- PREVIOUS STATE (2026-12-11, late): RELEASED 2.1.19 (run 48858593893; PR #590). Checked by Claude on the owner's drone over
  Starlink (one router) with 2.1.18: video at once after a camera power-on, 5 min home screen without a reboot, 5× start/exit,
  3 min 29–31 fps 0 % loss. 2.1.19 fixes: camera_agent reads answers via QSocketNotifier (the 20-ms timer phase was added to
  the ping: 12–21 ms shown vs 1 ms real); camera_guard remembers the last flown camera on disk (camera-guard.json) so a
  restarted/updated station tells it «station here» at once (uhguard rebooted it 80 s after the 2.1.18 update). Owner's
  page «Тести 2.1.19» (see the artifact list). NEXT 2.1.20. Firmware TODO from 2.1.18 still open.
- RELAY FOR CGNAT ON BOTH ENDS (owner «А» 2026-12-11, proposal 11; station side NOT released, NOT verified on hardware):
  turn_relay.py — the hub PC takes a Cloudflare TURN relay address R (credentials from uh-meet POST /v1/turn/<hub id>
  with {"ttl": 43200}; worker.js takes ttl 60…86400, the OWNER redeploys it with the TURN key) and bridges it to its
  WireGuard (hub endpoint for the camera = 127.0.0.1:<bridge>; ChannelData; permission = the camera's public IPv4 from
  its uh-meet record). The camera needs no TURN client: its WireGuard sends to R, read from the hub's record
  «relay»: {<camera meet id>: "ip:port"} (firmware uhwg: last candidate — after fw PR #46). wireguard_hub: a camera that
  published but stayed silent RELAY_AFTER_S 20 s → relay (meet looked at every 5 s meanwhile); dropped when the PC
  moves network, the camera answers directly, or nothing came through it for 60 s; relay-on/relay-off recorder events.
  «Зв’язок»: amber «через ретранслятор Cloudflare · до нього N мс»; no key → «Налаштування сервера» line +
  «Як поставити ключ» (README_UA.md on GitHub), meetReason NO_TURN_TEXT. CI: virtual-camera-e2e step
  tools/virtual_camera/test_relay_nat.py (netns, both ends behind nft masquerade fully-random, real coturn + kernel
  WireGuard: direct fails, relay 3 s handshake, 4 Mbit/s 0 % loss). Test day: Windows WireGuard to/from 127.0.0.1,
  Cloudflare TURN delay, PC on the phone hotspot + drone on Starlink.
- FAST RETURN AFTER A NETWORK CHANGE (owner 2026-12-11 «максимально швидке з’єднання після зміни IP»; goes with 2.1.21
  + Uhiles 0.2.22 pinned; NOT verified on hardware): station NET_EVERY_MS / LOST_LOOK_MS 1 s, meet.FAST_EVERY_S 1,
  LOST_AFTER_S 3 counted from the agent's REAL last answer (was fresh-window + 4 s ≈ 6–7 s), the camera's IPv6 tried
  first (camera_endpoints), a silent camera looked for every second for FAST_S after the station starts (Starlink↔
  Starlink: the first tunnel never came up at the minute's pace), a PC move during a busy look published right after
  it (_meet_again), RELAY_AFTER_S 10. Bench tools/virtual_camera/net_move.py (netns, real kernel WireGuard, the real
  WireGuardHub + uhwg, nft routers white/white4/starlink/starlink4, coturn; CI step test_net_move.py): see the PR for
  the before/after seconds. Owner's real links: wired provider with a WHITE IPv4 and no IPv6 (main), backup Starlink
  (IPv6); the relay stays off without the TURN key (owner does not want a card in Cloudflare yet).
- PREVIOUS STATE (2026-12-11, 19:55): RELEASED 2.1.18 (run 48840264708; «Тести 2.1.18»
  https://claude.ai/artifact/HoYDwyrp1G2npptGQHV92W, carries all of 2.1.17's page; PR #588). Owner: STARLINK = TOP PRIORITY
  now. Found on the owner's drone (PC and drone on ONE Starlink router, 192.168.1.x, no CGNAT issue): (1) rtp_relay took
  the local port the video player needed → «Не вдалося підключитися до пристрою», minutes of «чекаю повного кадру»;
  now it never takes the player's port; (2) camera_guard wrote /tmp/uh_station only for activeId, so on the home screen
  Uhiles' uhguard (REBOOT_S 180) rebooted the camera 3 min after «Вийти»; now the last flown camera is told too.
  FIRMWARE TODO: uhguard 180 s vs the station's 15 min (make 15 min), and treat the station agent's requests as presence.
  Measured after the fix: 28–30 fps, 0 % loss, ping 1.3 ms. NEXT 2.1.19.
- PREVIOUS STATE (2026-12-11, evening): RELEASED 2.1.17 (run 48824103470; «Тести 2.1.17»
  https://claude.ai/artifact/B8NTn7sDPTv2TgJnmUtpVp, carries every unchecked item of 2.1.16 and earlier; PRs #576–#586):
  reader station «Лише перегляд» (#581); no radio = grey «Керування пультом» (#580); exact ping clock (Windows 15.6 ms
  tick made LAN ping jump 1↔16 ms and the agent switch LAN/WireGuard), the flight bar shows the network ping to the camera
  (green <100 / amber <200 / red), the screen-delay estimate only in «Зв’язок», small latency tooltip (#582); ONE tile
  «Захват цілі» with the zone settings + «Показувати зону при захваті» + frame colour, size slider only, no «Як із заводу»,
  capture next to the reticle fixed (#585); presets «Скинути» with a question, IR-cut «Клацнути» removed (#584); handover
  test crash cause fixed (#578: os._exit with live QML on PySide6 6.8.3); code cleanup 6/7/8 done (#576/#577/#579/#583).
  Owner: «Чіткість відео» stays in the camera ⚙. Still waiting for the owner's results of any «Тести» page. NEXT 2.1.18.
  Left from cleanup: Main.qml `dvrRuntime.onStatusChanged` listens for a signal nobody sends (owner to decide).
- PREVIOUS STATE (2026-12-11): RELEASED 2.1.16 (run 48777680799; «Тести 2.1.16» https://claude.ai/artifact/K27kr72qYd6THJUMLk44zh,
  carries every unchecked item of 2.1.15/2.1.14; PRs #548–#574): reopened station with the drone armed → its flight
  screen opens by itself, the drone stays in failsafe (0 control frames) until that screen shows (owner «А» + «failsafe
  до польотного екрана»); group control handover (one pilot, «Передати», takeover after 10 s silence counted by the
  camera; owner «А»); the camera calls the station after an outage (agent protocol still 5; the Uhiles image's own
  /usr/bin/uhagent should be updated in the next firmware); agent resume after a station restart (#563); chaos e2e
  (CI job virtual-camera-chaos, 11 scenarios) + recovery times in «Підсумок польоту» (shown after EVERY flight, owner «Б»);
  OSD styles Кутки/HUD/Кільця/Класичний (only the station's OSD, never what the FC draws); Ukrainian station OSD;
  target lock = LEFT click, fixed 1 m@40 m box, «Захват цілі» tile + ⚙; latency graph; GPS grey without module/fix;
  corner windows flush. Owner decisions: NO station watchdog/auto-restart (PR #566 closed); the map window does NOT
  close by an outside click/Esc (by design, «так і залиш»); StabX «тримає точку» OSD status when the ArduPilot drone
  arrives. FIXED (NOT released): test_control_handover_qml's 0xC0000005 after «ok» = the test's own os._exit with
  the QML engine alive after find() had PySide wrap QML's popup items; PySide6 6.8.3 (the pinned one; local 6.12 never
  crashed) crashes in the libraries' exit teardown. #573's TerminateProcess never ran (ctypes passed the -1 pseudo-handle
  as a 32-bit int). The test now deletes window + engine first like main.py; #574's tolerance gone; QML tests ending in
  os._exit run on windows-latest in verify.yml. The station's own exit (main.py deletes QML first) ends 0 on 6.8.3.
  Local repro: a Python 3.11 venv with PySide6==6.8.3. Read-only status for non-pilot stations: DONE (see «ONE PILOT IN
  A GROUP»; NOT released, goes with 2.1.17). NEXT VERSION 2.1.17.
- PREVIOUS STATE (2026-12-10, late evening; newest first, older lines below may say «NOT released» for work that is now
  in 2.1.14/2.1.15): RELEASED 2.1.14 (run 48633122086; «Тести 2.1.14» https://claude.ai/artifact/MaY9bwYY94CfhaakTLq58o)
  and 2.1.15 (run 48649212907, PRs #538–#547: camera ⚙ numbers/buttons; server + account windows with the outside port
  check via Cloudflare TURN + UPnP/PCP/NAT-PMP; map ⚙ layers/dimming/full trail/no Esri placeholders; flight top/side
  bars + clean screen + keys; GPS «А+Б+Starlink»; grey haze at 0 % loss fixed (decoder is_corrupt → key frame); OSD on
  a grid; simpler OSD warnings; every window closes by an outside click/Esc; «Пульт» without the IP-control switch).
  NEXT VERSION: 2.1.16. Open PRs: only old draft #219 (cloud accounts WIP, leave it). WAITING FOR THE OWNER: results of
  «Тести 2.1.15» (none yet for 2.1.13/2.1.14 either); a bench run on the powered drone without props (Claude runs it
  with PC access, the owner only powers the drone); later a Starlink check with his dish (incl. whether the dish gives
  get_location); his Cloudflare TURN key for the outside port check (tools/meet_worker/README_UA.md: wrangler secret
  put TURN_KEY_ID / TURN_KEY_API_TOKEN, wrangler deploy — he types the keys himself); whether the dark picture was a
  stuck IR-cut filter (camera AE at max, the filter clicked 5×; told to press «День» in camera ⚙ and look at the lens).
  DEFERRED by the owner («повернемося пізніше»): camera firmware ideas — faster boot, thermal protection, camera black
  box, lower latency, A/B, signed firmware, key wipe, IP failsafe on the camera.
- RELEASED 2026-12-10 (test channel; NOT verified on hardware): 2.1.3 (Uhiles v0.2.12), 2.1.4 (v0.2.13: «Ніч» ч/б,
  WireGuard video fix, «Тримати» in seconds, stream ⚙ «Камера» block), 2.1.5 (v0.2.14, PR #500, firmware #38: FC auto-scan
  S00uhfc #497, ms_uart hang fix, sensor full rate + real fps #499, zone on the camera #498, «Чіткість» in the dark #495,
  WireGuard e2e #493). Items below marked «NOT released» from these PRs are in those releases. Check list «Тести 2.1.5»:
  https://claude.ai/artifact/SRcG65UtwiSWLtkXpdrMMo (carries 2.1.4's). The test session «Тести 2.1.2 на дроні власника»
  (branch claude/sad-davinci-94966d, reports ЗВІТ_ТЕСТИ_*.md) waits for the owner's «увімкнув» to update and run it.
  SOUND DTX (owner 2026-12-10: «вимикається сам і вмикається сам, якщо є звук»; NOT verified on hardware): firmware
  PR fpv-uhyliant-firmware#39 (OPUS_SET_DTX 4016 + Waybeam skips ≤2-byte frames, RTP time moves on, seq unbroken) →
  image v0.2.15 (to pin): silence ≈1.6 kbit/s with headers instead of 19–43, sound back from its first 20 ms. Station
  needed no change (pauses ≤0.4 s < PLAYING_S, no seq gap; DVR/broadcast fill silence); test_camera_audio real-DTX test,
  virtual camera clip beeps 2 s + empty input 4 s with DTX, e2e 10c+ (silence < 3 kbit/s, back < 1 s). Changelog line
  (with the pin): «Звук камери без мікрофона чи в тиші майже не займає канал (≈2 кбіт/с замість 19–43): прошивка
  Uhiles 0.2.15 сама вимикає передачу тиші й одразу вмикає, щойно є звук.»
  2.1.6 (station only): the encoder bridge is single-flight on the camera (503 «busy» to an overlap), so
  camera_agent queues encoder requests (one in flight per camera, «busy» re-sent ≤5× 150 ms apart, a newer queued one
  with the same path + keys replaces the older): the «Зона» tile's target + «enabled=1» at once never came on before.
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
- «ЗВ’ЯЗОК» WINDOW REWORKED (owner 2026-12-10, all 6 points; version 2.1.14; NOT verified on hardware): top line
  (ConnectionCheck.headline: worst link's reason → station action / what the pilot does, «Усе гаразд · LAN · 12 мс»);
  link_autofix.LinkAutoFix («linkAutoFix»: firewall asked ONCE a run, ground only, after udp_check's real block — admin
  «Так» said once; «Адреса станції» lost → station_reach.recheck ≤1/min; WireGuard lost → hub checkReach + meetTick
  ≤30 s; PC moved / camera_follow done = said; recorder events autofix-*; never select() / router on «Втрачено»);
  link_watch.LinkWatch («linkWatch»: 1 Hz, 60 s loss/delay/kbps with levels + worseAt, trend «зв’язок погіршується»:
  last-4 median ≥ first-4 + rise and 3 of 4 above halfway, held 5 s → amber bar); outages one line ▸ list; per-link
  hover hints; old charts under «Більше графіків». Test day: does the auto firewall prompt land well on the ground.
- «НАЛАШТУВАННЯ СЕРВЕРА» (owner 2026-12-10, all 8 points; version 2.1.15; NOT verified on hardware): one status line
  on top («✓ Дрони з’єднуються через інтернет» / «⚠ Лише локальна мережа: …»), the hub's port CHECKED FROM OUTSIDE:
  hub_probe sends a real WireGuard handshake from a Cloudflare TURN relay to <public IP>:51847 with the station's own
  «probe» peer (wireguard_hub.PROBE_IP 10.47.255.254, key in Credential Manager station/wg-probe-key); TURN credentials
  from uh-meet POST /v1/turn/<id> (only the record's owner). OWNER STEP: a TURN key in Cloudflare + `wrangler secret put
  TURN_KEY_ID / TURN_KEY_API_TOKEN` + deploy (tools/meet_worker/README_UA.md); without it «ззовні ще не перевірено».
  States open/public/upnp/closed/closed-mapped/closed-public/manual/cgnat/double-nat/ipv6; re-checked every 45 s while
  not OK, 10 min when OK, at once after a network change. Port opened by UPnP → PCP → NAT-PMP (station_reach.PortOpener),
  lease 1 h renewed at each check, given back at exit (WireGuardHub.shutdown). Not OK: «Відкрити налаштування роутера»
  (gateway in the browser) + folded «▸ Як це зробити»; CGNAT never advises forwarding. Station list = station name ·
  pilot (owner's record had no stationName; members POST /v1/me/station on a rename). «Новий код» beside the copy
  button, asks first; window as tall as its content; «Видалити сервер групи…» set apart. Real WireGuard answers the
  probe (WSL + CI test_hub_probe UH_REAL_WG=1). Test day: the probe on the owner's router, Cloudflare TURN to his IP.
  Same PR: «Адреса станції»'s video port checked from outside the same way (station_reach._outside_next: the hub's TURN
  credentials, WireGuardHub.send_from_outside sends «UHUDP<nonce>» to <public IP>:<port>, the video port's listener sees
  it; 45 s while closed, 10 min open, at once after a network change; a port forwarded by hand = green even when the
  router refuses UPnP). Needs a hub on this PC (else not checked). verdict gives gateway/steps/outside (connections_runtime
  _static_link) for the camera ⚙ (CameraSettingsDialog, another session); never switches the type. Shared
  station_reach.forward_steps. «Акаунт»: e-mail lower case everywhere (account/group_server normalise on load), saved
  by itself (no «Зберегти»), camera_passwords.coverage «стоїть на N з M», dataTransfer.lockedCopy + saveLockedCopy,
  «Видалити акаунт» apart.
- FASTER PICTURE AFTER A POWER CYCLE (owner's drone 2026-12-10, 2.1.12: picture 9 s after the camera answered; version
  2.1.13; NOT verified on hardware): the station's agent session stood 20 s after the camera died, so every full-frame
  ask waited for the gone agent (no SSH fallback); the agent came back only ≈7 s later. Now camera_outgoing.set_command
  asks Waybeam for /request/idr in the same login right after the target is taken; camera_agent.encoder_call sends
  /request/idr over SSH at once when the agent has not answered for ANSWER_MAX_AGE (or gave no answer), SSH_IDR_GAP_S
  1 s, ≤6 tries, reset on every status answer. Virtual camera console `кадр на запит` (full frame only when asked);
  e2e 12в uses it with a silent agent and the station's real KeyFrameRequester (≤5 s). Test day: power cycle in flight,
  picture ≤3 s after the camera answers.
- PC STAYS ON IN FLIGHT (owner 2026-12-10; version 2.1.10; NOT verified on a real sleep/Windows Update restart):
  pc_power.PcPowerRuntime («pcPower», Main.qml pcHoldActive = connected && !setupMode): keep_awake.PowerHold = ONE
  shared SetThreadExecutionState holder, reference-counted by name (broadcast = system only, flight = system + display),
  every call from its own «power-hold» thread; ShutdownBlockReasonCreate «Іде політ» on the main window + a native
  filter (installed only while flying) answering WM_QUERYENDSESSION with FALSE. A FORCED restart cannot be refused;
  active hours / pausing updates need admin (HKLM) → not built; power plan (battery, lid) untouched. Restart pending
  (HKLM …WindowsUpdate\Auto Update\RebootRequired, CBS\RebootPending, read every 60 s) → home banner
  «homeRestartPending». «Обладнання» → «ПК» line. Recorder events pc-hold/pc-release/pc-restart-refused/pc-ending/
  pc-restart-pending. Test day: `powercfg /requests` during a flight, display stays on past its timeout.
- CODE CLEANUP (owner 2026-12-08 «все приймаю» to the 10 audit points; NOT released): merged #436 (CI no longer runs
  the tests twice; unused files/zeroconf gone), #438 (package slimming, tools/slim_package.py: 667 → 398 MB on a copy of
  2.0.65; check map/video/recording/broadcast after the next release), #439 (old release scripts, manual Hardware E2E
  workflow), #440 (4 flaky tests), and release tests running beside the build (proved only by the next release).
  scenario-ci + tools/hardware_simulator* stay: required check in the ruleset (the owner removes it there first).
  6) dead code #576 (−228 lines: 7 Python functions, the home screen's old readiness block, unused QML functions/
  signals), 7) one JSON store #577 (json_store: one lock per file for writes from threads; the last 9 stores moved to
  it, names/formats unchanged), 8) split #579 (14 popups out of Main.qml: 2270 → 1931 lines with #576; main() → 10
  functions) — all merged 2026-12-11, NOT released, no user-visible change. Left: Main.qml's flight page (other sessions
  work there); Main.qml's `Connections { target: dvrRuntime; onStatusChanged }` listens for a signal DvrRuntime lacks
  (its notice never shows — a fix changes behaviour, owner's call); test_route_discovery
  test_each_camera_is_reported_the_moment_it_answers is flaky under load. 10) measure start-up, memory, CPU on
  the test day. Changelog line: «Програма стала приблизно на третину меншою, оновлення швидші.»
- TESTING (owner, 2026-12-05: «ти сам проводитимеш всі тести»; «день тестів я призначу сам»): the owner gives
  access to his PC (Remote Control: Claude app → Settings → Claude Code → Remote Control, a folder there; then
  list_computer_folders + request_computer_folder) and Claude runs the tests itself: the station, its logs, the
  network/firewall/WireGuard, the camera, delay and CPU; the owner only connects the hardware. The owner sets the
  test day. Crash reports (owner chose this over a «send» button): crash_report.py writes DATA/crash-reports
  (errors incl. background threads, hard crashes via faulthandler reported at the next start, abnormal exit,
  QML errors once each, a frozen screen ≥5 s with every thread's stack; sanitised; newest 50) — read them there.
  Possibly missed (2026-12-05, to check with PC access): hardware decoding through PyAV (D3D11VA) without
  GStreamer; GStreamer compared on the owner's PC with the FEC work (not chosen earlier only because of Windows
  packaging); Windows sleep/update reboot during a flight (only the broadcast keeps it awake); a unique strong
  password per camera set by the station; FC compatibility across Betaflight/INAV/ArduPilot versions.
- TEST DAY (2026-12-05; plan + kit ready, date NOT set — waiting for the owner's answer on the page): plan
  docs/TEST_DAY_PLAN_UA.md, owner page https://claude.ai/artifact/4VnsSWA1XQVssdKKXTFkfu (2 days ≈ 12 h: day 1 LAN
  bench → video/latency → Windows; day 2 FC + controls over IP without props → SIM/Starlink/WireGuard/IPv6/broadcast →
  UART/CH341A flashing last; flight with props later). Kit tools/test_day (collect.py, read-only, no secrets in files,
  CI step on the virtual camera; clock.html for glass-to-glass): run `collect.py --label <step> --host <ip>` at every step.
- VIRTUAL CAMERA (owner chose option «А», 2026-12-05; a developer tool in tools/virtual_camera, NOT in the
  station; how-to for the owner: docs/VIRTUAL_CAMERA_UA.md). A fake OpenIPC SSC30KQ in WSL/Linux (root: ports 22,
  80, 554, chroot): Ubuntu's ordinary busybox in a chroot runs the station's SSH commands for real (NOT
  busybox-static: it is «standalone» and would run its own reboot/chpasswd instead of the stand-ins — a guard stops
  the camera then); stand-ins for cli (2-level /etc/majestic.yaml), ipcinfo, fw_printenv, chpasswd/passwd (the
  password's salted PBKDF2 hash in /etc/shadow, stored by the tool), majestic (killall -1 = reload), reboot/poweroff, ifconfig/ifup/ifdown; majestic web API
  (config.json, POST config with 400 for bad values, /request/idr, /night/*, /metrics, status.cgi); RTSP (UDP/TCP)
  + outgoing push from its own clip tools/virtual_camera/flight.h265 (build_clip.py; NEVER the decode probe: its
  timing square flashed white on the simulator's screen, 2026-12-05); our agent's x86-64 build (tools/build_agent.py --x86 →
  build/uhagent-x86_64) runs in place of the ARM build the station puts there (start-stop-daemon stand-in), UDP
  5770 passes through a lossy link to it on 15770; a Betaflight MSP responder on a pty bound as /dev/ttyS2; loss/
  delay/jitter for video and control; power off/on runs the init scripts (S01uhforget), factory reset (12345, id
  gone; «повністю» = new SSH key). Start on the owner's PC: `powershell -ExecutionPolicy Bypass -File
  tools\virtual_camera\start.ps1 [-Fresh]` (WSL Ubuntu, python3-paramiko; state in /var/lib/uh-virtual-camera;
  control console in the window, also http://<ip>:8099/vcam/state|cmd). The WSL subnet is never swept by a search:
  the camera is added by hand by the address it prints. End-to-end check: `python tools/virtual_camera/e2e.py
  --host <ip>` (47 checks: search → «треба прошити» → «Прошити по мережі» (sysupgrade -n stand-in: wiped like
  -Fresh, new SSH key, same MAC) → «Підготовка камери» with the station's mark → presets → no broken frame at 2 % loss → video incl. loss and push → agent → FC found →
  controls incl. 20 % loss → «Втрачено» → power off/on → reset); CI job «virtual-camera-e2e» (sudo on ubuntu) runs
  it on every PR. Run it before each release. Found while building it (check on the real SSC30KQ): the search's
  RTSP probe lists the stream only when the camera closes the connection after «Connection: close».
  Matched to the owner's real camera (read-only snapshot 2026-12-07; NOT released): /etc/majestic.yaml EMPTY (majestic
  on its defaults, saves only changes; `cli -g` exit 1 for defaults), majestic API from 127.0.0.1 without login
  (config.json, config.schema.json, /api/v1/set), `ipcinfo -c` = «ssc33x», Buildroot os-release (VIRTUAL pin now
  «lite»), split-layout U-Boot env, sysupgrade v1.0.91 help. STATION FIX: camera_fpv set NOTHING on an empty yaml
  (all «missing») → majestic_config reads majestic's running settings over SSH (wget 127.0.0.1/api/v1/config.json),
  sets via cli or /api/v1/set; camera_inspect/camera_features fill default keys the same way; the chip from
  `fw_printenv -n soc` first. Test day: config.json/api/v1/set without login on 127.0.0.1, yaml-cli -s on an empty file.
- «Камера-симулятор» and the «Сценарії» panel REMOVED from the station (owner, 2026-12-07, «Б»: «далі будемо тестити
  тільки на справжньому обладнанні»): the virtual camera stays ONLY as a developer CI check (tools/virtual_camera,
  job virtual-camera-e2e; virtual_camera_link keeps test_package/fetch_state for the e2e). New features are verified
  on the real camera; a virtual-camera stand-in is optional.
- Agent step 1 (owner chose it first in the NEXT TOPIC session, 2026-12-05; released in 2.0.48): the
  station asks the agent's status 2×/s (was 1×/s) and counts the control frames the camera took against those it
  sent (camera_agent.control_loss, ≈5 s window); new OSD element «ipControl» «Керування по IP» (on by default,
  only while «Керування дроном через станцію» is on): «КЕР 14 мс · 0,4%» = how long ago the camera got the last
  control frame + lost control frames; amber ≥100 ms / ≥1 %, red ≥300 ms / ≥5 %, «КЕР: FAILSAFE», «КЕР: зв’язку
  немає, тримаю», «КЕР: камера не відповідає» (no answer 1.5 s). The simulation shows it (follows the link
  scenarios; setEnabled does nothing while simulating). No protocol change (agent v2 already answered age/frames).
  PR #266 merged. Then the camera's report (owner chose «агент завжди, керування окремо», 2026-12-05): the station
  starts the agent (status only, control=0, no FC port in its config) by itself on every connected camera
  (CameraAgent._ensure every 5 s; an agent already running there is killed/replaced only when the drone is known
  disarmed, else left alone and looked at again in 30 s; no answer 20 s → started again); control on/off = the
  agent restarted with control=1/0 and a fresh key; the station quits → STOP (FORGET only with control on and
  maybe armed). Agent protocol v3: the status answer adds control, chip temperature (`temp_cmd`, ipcinfo --temp
  every 5 s), load (/proc/loadavg), uptime and majestic's /metrics lines with «venc» (read on the camera from
  127.0.0.1:80 every 1 s, ≤700 bytes) — in a thread, the 50 Hz loop never waits. The station: camera_metrics takes
  the bitrate from the agent (no /metrics HTTP polling while it is fresh, 3 s), camera_features takes tempC/load,
  «Обладнання» → «Камера» → line «Агент камери» («працює · відповідь N мс» / «не відповідає» / «ставлю на
  камеру…»). Checked: the real agent (x86-64 musl build) in WSL: status only writes nothing to the UART, temp
  and /metrics arrive; control writes. NOT verified on the SSC30KQ (ipcinfo output, /metrics names, CPU cost).
  FC link in the report: not done (the agent would have to read the FC UART that msposd/telemetry already read).
  Left of step 1: presets by number, key login. Local Python 3.15 breaks 4 firmware_rediscovery tests (lazy
  import in concurrent.futures) — not our code; CI runs 3.11. Local agent check: zig cc -target
  x86_64-linux-musl, run in WSL Ubuntu (no gcc there).
- «Захист від втрат» = agent step 4 (owner, 2026-12-05: К1 + В1, «Одразу всі способи»; NOT released, goes with
  the next release; NOT verified on hardware): every control frame goes twice, 5 ms apart (the agent drops the
  copy, counts it). Video: majestic still sends; the agent (protocol v4) watches its outgoing RTP (AF_PACKET +
  BPF, not ZeroTier's port 9993) and sends Reed–Solomon spares per frame from the video's own source port (raw
  socket, plain UDP fallback); the station rebuilds lost packets in rtp_relay (video_fec.FecReceiver), never
  asks again, holds a packet ≤15 ms. The station sends the percent in each status request: 0 with no losses,
  12/18/25 % by the loss (5 s window), down after 10 quiet s, off after 30; the spares come out of the preset's
  bitrate (VideoPresetsRuntime.setReserve), never on top. Per preset «Захист від втрат»: Авто (default, only
  scattered losses) / Увімкнено / Вимкнено. «Авто» (row 1) has the same switch since «Тести 2.0.51» (owner's remark; NOT released): kept with
  the shared limits (_autoLimits["fec"], default Авто), fecMode follows it while «Авто» drives the camera. «Зв’язок» → line «Захист від втрат». Pulled UDP video now goes
  through the station's own RTSP client (rtsp_udp.py, FFmpeg's way only as a fallback), so all four kinds get
  spares and loss figures (link_doctor now sees losses in pull modes too). Checked: WSL (x86 build) copies,
  spares from the same port, CPU 0.5 % at 2 Mbit/s; real H.265 decode with losses. Test day: CPU on the
  SSC30KQ, AF_PACKET/raw sockets in the OpenIPC kernel, majestic's RTSP with our client, real Starlink loss.
- SMEAR UNTIL A FULL FRAME (owner 2026-12-09, 2.1.1 + Uhiles 0.2.10: the whole picture smeared ~10 min, gone at a
  preset switch = a full frame; NOT released): the camera's intra-refresh wave does NOT heal a broken picture (as
  x265 offline). At Waybeam's start after a watchdog reboot it dropped 261 packets itself (/api/v1/transport/status
  transportDrops) and both key frame requests fell into that; FrameGate then let the picture go on after two waves.
  Now rtp_relay.FrameGate: after any damage (broken frame or join) the camera is asked for a full frame at once and
  every KEY_ASK_S 0.5 s until a whole one came (KEY_ASK_MAX_S 30 s); the screen waits for it (≤ FREEZE_MAX_S 1.5 s,
  join ≤ 3 s); HEAL_WAVES gone. test_rtp_relay: asked again until the full frame. Test day: no smear after loss.
- NO PICTURE AFTER «ПОЧАТИ ПОЛІТ» («Тести 2.1.2», 4 of 5 starts stuck 2–5 min at «чекаю повного кадру»; NOT released):
  NOT the encoder or FrameGate (the full frame came ≈0.5 s after each ask). Uhiles' Waybeam sends the microphone's Opus as
  RTP type 98 in the video's stream (video = 97); the pre-flight listener (connections_runtime._drain) learnt the payload
  type from the LAST packet it read, often sound → connections.json pushPayload 98 → the player's SDP named the video 98
  → FFmpeg's RTP demuxer dropped every video packet (it takes one payload type). Started only with audio on (0.2.11).
  Now: push_video.rtp_payload_type never takes 98; a stored 98 is dropped on load; the relay hands the video on with its
  own fixed type (rtp_relay.FORWARD_PAYLOAD, 97 for H.265) and the SDP names that one. test_video_rejoin: the station's
  own start (relay + SDP + FFmpeg, camera with sound) shows the first full frame for a learnt 98/97/none.
  Also: «Мінімум» max QP 48 (the SSC30KQ driver mhal.ko takes CBR QP only in [12, 48]: 51 was refused, «Cbr invalid QP
  set»; 48 = its default, so 720p does NOT hold 100 kbit/s — bench: 640×360 · 10 does; owner to decide the size);
  jitter follows the camera's real clock (Waybeam steps RTP time by the SENSOR's 30-fps frame, at 10 fps its clock runs
  at 1/3: false «Відео приходить нерівно» at 54–57 ms; RtpStats CLOCK_RATE_*). Follow-up: Waybeam's timestamps should
  follow video0.fps (firmware), else the frame pacer/recording see a 3× slow clock at 10 fps.
  Changelog line: «Відео після «Почати політ» з’являється одразу: станція більше не плутає звук камери з відео.»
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
- REAL FRAMES A SECOND (real SSC30KQ 2026-12-10 on «Максимум»: 5 fps at 1.1 Mbit/s for minutes after a watchdog reboot,
  kernel «AeInit Init Fps = 5», mi_venc Fps_1s 4.99, while Waybeam's video0.fps, fps/live and isp_fps said 30; NOT
  released, NOT verified on hardware): Waybeam set the SENSOR from the saved video0.fps at its start (a start at 5/10 fps
  stuck: live fps changes never touch the sensor). Firmware PR fpv-uhyliant-firmware#35 → image v0.2.15 (to pin): the
  sensor always starts at its mode's most; uh_fps watcher (1 s) kicks the sensor back (MI_SNR_SetFps) and sizes the intra
  refresh to the frames really delivered (≥6 frames a wave), /tmp/uhfps. Agent: reads /proc/mi_modules (mi_venc0 Fps_1s,
  mi_sensor0 fps) + /tmp/uhfps, line «uh_fps real×10 sensor want reason fixes» after the /metrics lines (no protocol
  change); 3 s low → reason: sensor-fixing / sensor-stuck / encoder (the agent re-binds video0.fps want−1→want live,
  ≤2 per rate). Owner 2026-12-10: a preset change and «Авто» left the sensor at 5 (live video0.fps only re-binds
  VPE→VENC), so on an image without the watcher the agent kicks the sensor itself: isp.sensorBin set to a /tmp link to
  the same bin (Waybeam reloads the ISP bin live and calls MI_SNR_SetFps(pad, mode max)), then the old value back
  (≤3 per rate, 15 s apart; the bin from sensor_<name>_mipi in /proc/modules when isp.sensorBin is empty). Never a
  Waybeam restart. Test day: the kick on the SSC30KQ, whether «Картинка»/«Ніч» survive the bin reload. Station: camera_agent «fps» (realFps…), «Обладнання» → «Кам 1»
  amber «камера: 5 к/с замість 30» + reason, the bar's preset label and the camera's health line show the real frames.
  Virtual camera: console `сенсор повільно 5`, e2e step. Test day: Fps_1s/fps columns on the SSC30KQ, the kick, IR rows at
  10 fps. Changelog line: «Станція показує, скільки кадрів камера дає насправді, і чому менше; прошивка Uhiles 0.2.15
  завжди запускає сенсор на повній частоті й сама повертає її.»
- SMEAR WITH 0 % LOSS (owner 2026-12-09 18:08, 2.1.1, «Мінімум» ~1 Mbit/s; NOT released): packets were lost INSIDE
  the PC: rtp_relay forwards to FFmpeg over loopback UDP, FFmpeg's own receive buffer is 384 KB, the station froze
  up to 2.4 s (recorder guiLagMs/decodeMaxMs) → Windows dropped packets nobody counted, the decoder lost its
  reference, no key frame was asked. low_latency_player.DEMUX_OPTIONS buffer_size 16 MB (PLAYER_BUFFER_BYTES).
  test_player_buffer (Windows only): a 2.4 s pause at ≈2 Mbit/s loses packets with 384 KB, none with 16 MB.
  Left: why the station freezes 1-2.4 s (GUI thread) with the camera at 80 °C / «Камера перевантажена».
- CLEAN PICTURE UNDER LOSS (owner chose «А + Г», 2026-12-05; NOT released; NOT verified on hardware). Found on
  the virtual camera: a frame's last packet overtakes the others and the player (reorder_queue_size=0) dropped
  late packets → every frame smeared at 0 % loss while the bar said 0 %; one lost packet spoils the picture
  until the next key frame; FFmpeg never marks such frames. Now: video_fec.FecReceiver always puts packets back
  in order (REORDER_S 10 ms without spares, counted from the gap's last progress); rtp_relay.FrameGate passes
  whole frames only and after an unfilled gap nothing until a whole key frame (≤ FREEZE_MAX_S 1.5 s, then as
  before) → the screen keeps the last clean frame, «⏸ втрати» on the video (linkMonitor.held; such a pause is
  not «lost»), the active camera is asked for a key frame at once (rtp_relay.DAMAGE → key_frame, every ≥0.4 s);
  «Зв’язок»/«Обладнання» say «сховано битих кадрів N (пауза X мс)»; «Захист від втрат» starts at 12 % from the
  first lost packet. Offline (test_clean_video): 1,5 % loss: 0 broken frames (was most); with 12 % spares no
  pauses at 1 %, 15 % paused at 5 % with 25 %. Test day: /request/idr speed on majestic SSC30KQ, reordering on
  Starlink, pause lengths in flight; maybe a shorter GOP / intra refresh (option «Д»).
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
- The camera forgets the operator at power-off (owner chose option «А», 2026-12-05; released in 2.0.48;
  NOT verified on the SSC30KQ): camera_guard also installs /etc/init.d/S01uhforget (before the network and
  majestic): the station's video address deleted. What stays: the camera's own password. The inspector reads it
  every 5 s; when the camera forgot it the station writes it again at once (control_host). «Перевірити камеру» has
  the line «Забування після вимкнення». Video choice stays manual before the flight (owner, 2026-12-05); the router
  is never touched by «Втрачено».
- «Підготовка камери» (owner chose «А», then «пристрої з агентом автоматично додаються на головний екран»,
  2026-12-05; released in 2.0.48; NOT verified on hardware): camera_prepare.py, every 10 s and on
  devices.changed, for every saved camera (deviceGroup 01, not archived, private host) without
  identity['prepared'].v == 1, never while known armed: own password (camera_passwords.ensure_now; skipped while
  the station is in a group: password = «group»), the agent's program (left alone while an agent runs), guard +
  S01uhforget; checks md5s; devices.mark_prepared → onboardingState ready (home screen) + rtsp 554 /stream=0
  when no stream. Failure → «Пристрої» says it, retry in 60 s. A search keeps the station's notes (archive,
  archiveHistory, prepared, groupAddedBy) and never changes an archived camera; another firmware build drops
  «prepared» (prepared again, new password through the factory login). The flash panel says «✓ Камеру знайдено:
  X · підготовлено, камера на головному екрані». Simplified (owner «+так», 2026-12-05): only «Підготовка» installs anything (camera_passwords has no
  timer of its own; camera_guard only starts a stopped guard and notes station/arm state); a camera with its own
  password is never tried with the factory 12345; every 5 min a prepared camera is checked with its own password
  (refused = reset/reflashed → prepared again); preparation checks the video (RTSP DESCRIBE /stream=0) before the
  home screen («Камера не віддає відео»); «Обладнання» → «Камера» → line «Підготовка» (пароль/агент/сторож/
  забування/відео ✓) + «Підготувати ще раз». Group cameras get the group's password (see camera passwords).
- «Налаштування польотного екрана» replaces the simulation (owner, 2026-12-05, option «А»: plan «так»,
  Starlink = fake dish on the virtual camera, background = a real drone photo «Поле з дрона», public domain USDA,
  tools/build_setup_background.py → setup-field*.jpg; NOT released): PR 1 done — sample values stand still (no
  flight, no tour/pause, no teaching video; the mp4s are no longer packaged); no panel over the video (owner,
  option «А»): the normal flight bar with «OSD, пресети, пороги» (in place of «⚠ Втрачено») and «⏏ Вийти», a small
  note «Налаштування екрана — дрона немає» in the bottom-right corner; the warning buttons are gone. ALL simulation
  removed (owner «також повністю прибрати всі симуляції звідси», PR #292): setup_sim.py, simulation.py (the
  Simulated mixin of 17 data sources), demo_track.py gone; setup_screen.py gives only still OSD sample numbers (no
  position: no map/track); the bar, «Зв’язок», «Обладнання», sound, REC/LIVE show the real state. Kept: the photo
  and the layout windows (extraWindows demo: Кам 1 / тепловізор as still photos). PR 2 done (owner chose
  «Віртуальний на MAVLink»): the virtual camera's flight controller (fakefc.py) speaks MAVLink 2 like ArduCopter
  (heartbeat/mode, battery, GPS, position, attitude, home, RC; takes the agent's RC_CHANNELS_OVERRIDE) and flies;
  12 scenarios (scenarios.py; console `сценарій <key> [вимк]`, /vcam/state «scenarios», «virtual»: true):
  політ, втрати відео 5 %, обрив 10 с, затримка 300 мс, втрати керування 20 %, батарея, без GPS, далеко,
  failsafe (RTL home, lands), дисарм (falls), перегрів 90 °C, камера вимкнулась 20 с; «Втрачено» = the real
  button. The station (virtual_camera_link.py) asks only the active camera on a private IPv4, port 8099, every
  2 s / 30 s; a purple «ВІРТУАЛЬНА КАМЕРА · Сценарії» panel on the flight screen only then. e2e 43 checks.
  LATER: Betaflight over MSP lacks home distance, battery %/cells and FAILSAFE in the station (MSP 106/108/
  109/130/STATUS flags). Next: PR 3 fake Starlink dish in the virtual camera (station must find a dish not only
  at 192.168.100.1). The OSD horizon (pitch 0, centre) does not lie on the photo's horizon (≈28 % from the top).
- VIDEO QUALITY IN MOTION (owner chose «А», 2026-12-06; NOT released; NOT verified on hardware): bench
  tools/video_bench (PR #311, developer tool, never packaged; real CC BY 3.0 FPV clips, x265 like the camera, VMAF
  incl. worst moments; report tools/video_bench/REPORT_UA.md: 720p best from 1 Mbit/s, 30 fps beats 60 below 3–4
  Mbit/s, GOP 0.5 s worse, 1 s ≈ 2 s, intra-refresh halves the peaks, long shutter is the biggest loss, display
  sharpening +1.5…2.5). Display (PR #310): frame pacing frame_pacing.py (buffer 10–30 ms, a late frame shown at
  once, ping 60–500 ms adds nothing) + D3D11VA decoding through PyAV (software fallback). Presets (PR #312, owner
  «А»): 30 fps below 4 Mbit/s, 60 from 4, a full frame every 1 s; «Авто» drops 60→30 with the bitrate under 4
  Mbit/s and goes back to 60 only from 4. «Чіткість відео» (PR #313): CAS sharpening in picture.frag on the GPU,
  switch in the OSD settings, on by default. GPU upscale (owner «Б», PR #314): with «Чіткість відео» a video
  smaller than its window is enlarged by the shader (Catmull-Rom + CAS on the stream's own pixels; VideoZoom.layerSize):
  540p→720p VMAF +8…+11 vs plain stretching; no frame interpolation or painting-in anywhere (owner). «Обладнання» →
  camera line «відеокарта · чіткість ↑» / «процесор» (LowLatencyPlayer.decoder; 1080p60: CPU 5.2 vs 14.5 ms a frame).
  «Авто» default lowest frames 10 (owner: «аж до 10»); bench stage «lowfps» shows the cost (PR #315). Test day: tools/test_day/motion.py (exposure cap, anti-flicker, 3DNR,
  intra-refresh, GOP, 60 fps on the real SSC30KQ; plan section «Відео в русі»); D3D11VA on other video cards;
  CAS GPU cost on a weak laptop. Majestic keys: shared notes video-quality-majestic-keys.md.
- ONLY UHILES (owner 2026-12-08: «видаляй … офіційну прошивку, залиш тільки нашу»; NOT released, NOT verified on
  hardware): the station works only with Uhiles. Gone: «Офіційна OpenIPC» in «Додати» and its pin (firmware_pin = OWN
  only; release_ok/update_for take only UHYLIANT_VERSION), the Majestic runtime (camera_fpv, majestic_config,
  camera_audio + «Звук», the second stream / USB-encoder switching, «Прошивка камери» centre and its update session,
  openipc_upgrade, hardware_e2e, tools/firmware_compare), the guard/forget install (they are in the image: only checked).
  Kept only to flash Uhiles from another firmware: search (setupRequired, chip/sensor from /metrics), the claim on
  /setup.html (camera_add phase claim, station password), network sysupgrade -n with the token (camera_refind),
  UART/CH341A (both now write uh_keys + uh_id into U-Boot with the boot settings; firmware_download.FirmwareDownload
  fetches only the pinned Uhiles image). Any non-Uhiles camera → «needs-flash» → «Пристрої» → «Додати» = ONE question
  «Камеру буде прошито прошивкою Uhiles з нуля…». Pinned + «Оновити» by one press as before (older Uhiles stays on the
  home screen, sysupgrade without -n). Camera ⚙ = the Uhiles view only. Leftovers removed (owner «запускай в
  роботу», 2026-12-09, PR 3): presets only through the agent (no cli/SSH, no majestic HTTP, no USB thermal, one
  stream; «ЗАРАЗ» = what the camera confirmed, no read-back), camera_metrics = the agent's report only, key frame/
  IR-cut only through the agent, rtsp_udp + pulled video gone, camera_outgoing = waybeam.json only (codec read there),
  connections_runtime treats every camera as Uhiles (SSH probe port, always pushed, no «ours» note). KEPT (owner «А»,
  2026-12-09): «Адреса станції» for Uhiles (static/bind/UPnP). Still there: camera_passwords' password on the camera
  (own_state/ensure_now, rotation after «Втрачено») — tied to the claim password; the IR-cut pins read with majestic's
  cli (no source on Uhiles: the firmware session gives one). The network flash writes no «Звіти» before/after report any more (adapter
  flashing still does). Virtual camera: the official mode stays only as the factory state; e2e = claim → network flash
  to Uhiles → the rest on Uhiles. Changelog line (add with the version bump): «Станція працює лише з прошивкою Uhiles:
  камеру з іншою прошивкою (і з офіційною OpenIPC) «Додати» прошиває Uhiles — по мережі або через адаптер; вибору
  «Офіційна OpenIPC», звуку камери й «Центру прошивки» більше немає.»
- OWN FIRMWARE (owner, 2026-12-06; decisions taken; built only after the current PRs → release → test day): plan
  docs/OWN_FIRMWARE_PLAN_UA.md, owner page https://claude.ai/artifact/NpFy5pjnGXFJHKRfngd27s. Owner chose: straight
  to Waybeam, NO Majestic stage (1Б); password + station key + WireGuard via U-Boot env at flash, no person (3А);
  separate repo fpv-uhyliant-firmware (4А), images in public fpv-uhyliant-releases (5А); A/B two firmware copies with a
  U-Boot change, adapter recovery documented (6Б); 16 MB only (7А); FEC ours vs Waybeam's on the bench (8А); NO rented
  relay for now: group PC behind CGNAT without IPv6 = no internet flights, the station says so (9); NO ZeroTier in our
  build, WireGuard only, group PC = hub, drone dials out (10Б). Waybeam lacks RTSP/temp/bitrate metric/night: push
  only, the agent bridges its 127.0.0.1 HTTP API. OPEN: «Пароль до камери має знати тільки розробник» — the owner is
  asked what it means (placeholder in «Безпека»). Phases Ф0…Ф3 + ФW ≈ 3–4 months to internet flights.
- ZEROTIER REMOVED (owner 2026-12-08: «видаляй повністю ZeroTier зі станції»): no ZeroTier anywhere (PC install, controller, group networks, camera build, «Зв’язок»/«Обладнання» lines, the «ZeroTier» connection kind — «cloud» is now «Через WireGuard», our firmware only); groups are WireGuard only, the group PC is the hub, every station↔station call goes over it; «Передати сервер» (ZeroTier only) is gone; no migration of old groups. Changelog line (add with the version bump): «ZeroTier прибрано зі станції: група працює лише через WireGuard (ПК групи — хаб); групу, створену на ZeroTier, треба створити знову.»
- «КАРТИНКА» FOR UHILES (owner 2026-12-09; NOT released, goes with 2.1.0; NOT verified on hardware): camera ⚙ section
  «Картинка» (camera_picture.py, per camera in ACCOUNT_DATA/camera-picture.json, applied live through the agent's
  encoder bridge, sent again whenever the camera's agent comes back; only what differs): brightness/contrast 0..100,
  saturation 0..200 % (SDK 32 = 100 %), each with «Авто»; «Найдовша витримка» Авто/1/120/1/250/1/500/1/1000 (Waybeam
  isp.shutterMaxUs); «Лампи мерехтять» 50/60/off (uh_flicker); 3DNR and WDR Авто/Увімк./Вимк.; «Як у камери» resets.
  Firmware PR fpv-uhyliant-firmware#18 (uh_picture: GET /api/v1/picture, MI_ISP_IQ_* with Waybeam's struct offsets,
  /etc/uhpicture.conf, 2-s watcher) → image v0.2.8; on older images only the shutter and anti-flicker show. Never
  mirror/flip. e2e 10d++. Test day: each control on the SSC30KQ, «Авто» brings the bin's look back, WDR on IMX335.
  Changelog line: «Налаштування камери Uhiles: розділ «Картинка» — яскравість, контраст, насиченість, найдовша
  витримка, захист від мерехтіння ламп 50/60 Гц, шумозаглушення 3DNR і WDR; застосовується одразу і зберігається для
  кожної камери.»
- «НІЧ» = ЧОРНО-БІЛА (Тести 2.1.3 item 9: the filter clicked, the picture stayed colour while the station said
  «чорно-біла»; NOT released, NOT verified on hardware): Uhiles uh_picture got «mono» (ISP MI_ISP_IQ_SetColorToGray,
  kept in /etc/uhpicture.conf; firmware PR fpv-uhyliant-firmware#30 → image v0.2.13, to pin). camera_night: after
  /night/on|off it sends /api/v1/picture?mono=on|off through the agent and says only what the camera confirmed
  (older image: «…ця прошивка камери не робить — оновіть Uhiles»); the remote's channel 10 goes the same way. e2e
  10d++. Test day: grey picture at «Ніч», colour back at «День». Changelog line: ««Ніч» справді робить картинку
  чорно-білою (прошивка Uhiles 0.2.13); станція пише лише те, що камера підтвердила.»
- CAMERA MICROPHONE SOUND (owner 2026-12-09: mandatory; NOT released, goes into 2.1.0; NOT verified on hardware): Uhiles
  (firmware PR #19 → image v0.2.8) has Waybeam send Opus ≈24 kbit/s (FEC, complexity 3) as RTP type 98 in the video's own
  stream (outgoing.audioPort 0: same port, so IPv6/WireGuard/NAT as the video). rtp_relay hands type 98 to camera_audio
  (never to the video's figures/FEC/gate; the agent makes no spares for it); decoded with PyAV, played at once
  (≤40 ms reorder, ≤120 ms queued), muted/volume in camera-audio.json. Flight screen: tile «sound» on the left panel
  (only once the camera sent sound; click/M = on/off, ⚙ = AudioPanel: loudness + meter), «Обладнання» line «Звук».
  DVR: AAC in the same file, silence wherever no sound (Qt's recorder waits for every input). Broadcast: ffmpeg's 2nd
  input over local TCP (s16le, narrow ffmpeg now has demuxer pcm_s16le; an older ffmpeg = the old silent RTMP track),
  sound paced by the pictures sent. Muting is for the speakers only. Virtual camera: tone.opus (build_tone.py), e2e 10c+.
  Test day: is a microphone soldered on the owner's board, CPU of Opus on the SSC30KQ, lip sync. Changelog line (add with
  the version bump): «Звук з мікрофона камери: чути на ПК (M — увімкнути/вимкнути, гучність біля значка звуку), він
  є в записі польоту й у трансляції.»
- PRESETS + «АВТО» ON THE CAMERA (owner 2026-12-09, roadmap items 5 and 6, «1 А, 2 Б, 3 А»; NOT released, NOT
  verified on hardware): the agent (src/agent/uhagent.c, vp_*) keeps the station's table (agent type 5: text «id=…,
  lim=minK maxK minF maxF delay reaction, <key>=WxH fps kbps»; /etc/uhpresets.conf, written whole) and takes the
  preset's number in every status request (values 2…10: number 0 none / 1 «Авто» / 2…10 keys 2…9,0 / 11 the pilot's
  own values; loss ×100, jitter, ping, flags, own kbps/fps/W/H); its status answer adds a 19-byte block (flag bit 5:
  table id, number, held size/fps/kbps, encoder kbps after the FEC share, «Авто»'s reason/why/trend). The agent sets
  Waybeam itself (/api/v1/set, reads /api/v1/get once at start), «Авто» = the station's old AutoRegulator in C (no GOP:
  intra refresh), no request 1.5 s → lowest «Авто» bitrate (a hand-picked preset too, back at once). The station
  (video_presets) only stores choices and the table, «ЗАРАЗ» = the agent's block; AutoRegulator/setReserve/encoder_apply
  removed; an agent without the block is replaced on the ground. No firmware change needed (the station puts its agent
  over the image's); the image's own uhagent should be bumped in the firmware repo later. e2e 10d+++. Test day: Waybeam
  /api/v1/get on the SSC30KQ, /etc write on the overlay, «Авто» in flight. SENSOR FPS (real SSC30KQ 2026-12-09: «Авто»
  said 60 к/с, Waybeam clamps to the sensor mode's 30 and kept 60 in waybeam.json; NOT released): the agent reads the
  delivered fps (/api/v1/fps/live, else /metrics/isp isp_fps) at start and after each fps write; fewer = the sensor's
  most for that size (vp_check_fps), video0.fps put back to it, «Авто» and presets capped, the block reports it.
  Virtual camera: console `сенсор 30`. Changelog line: «Пресети відео й «Авто»
  тепер працюють на самій камері: станція передає лише номер пресета, а камера сама знижує бітрейт, коли зв’язок
  поганий або зник.»
- LOW BITRATE REALLY LOW (owner 2026-12-09, drone test S5: «0,5 Мбіт/с» sent 1.0–1.2; NOT released, NOT verified on
  hardware): Waybeam floors video0.bitrate at 1000 (VENC_BITRATE_MIN_KBPS, for its SVC-T; ours has none). Firmware PR
  fpv-uhyliant-firmware#27 → image v0.2.11: floor 64, named in /usr/share/uhyliant/venc-min-kbps; an encoder that
  refuses a low rate → Waybeam at 1000 + /tmp/uhvenc-floor. The agent (vp_floor) reads both: older image = 1000;
  video_presets.real_kbps shows the truth. Virtual camera: floor file, console `кодер відмовляє 1000`. Firmware
  AGENT_COMMIT to bump. Test day: real rate at 100/512 in motion, no /tmp/uhvenc-floor.
  100 kbit/s at 720p (owner «А», 2026-12-09, after the bench: shared note low-bitrate-100k-bench.md — 720p holds 100 only
  at ≤10 frames with max QP 51; no other project does 720p at ~100 in motion): bitrate and frames LINKED by one table
  (video_presets.FPS_FOR_KBPS = uhagent.c fps_for_kbps_tab: <200 → 10, <400 → 15, <4096 → 30, else 60): «Авто»'s
  sliders and the preset editor move the pair both ways, the agent's «Авто» never lowers the bitrate without the
  frames; under 512 kbit/s the agent sets video0.max_qp 51 (0 = driver's 48 above). «Авто» lowest 100 · 10 к/с, ladder
  2 «Мінімум» = 100 · 10, 3 = 512. e2e 10d+++. Test day: 100 kbit/s in motion on the SSC30KQ, max_qp live there. Changelog line: «Пресет
  «0,5 Мбіт/с» і найнижчий бітрейт «Авто» тепер справжні: камера з прошивкою Uhiles 0.2.11 шле стільки, скільки
  вибрано (раніше не менше 1 Мбіт/с).»
- Release history 2.0.34…2.0.47 (what each release contained, the owner's test results) is in
  `docs/archive/RELEASE_HISTORY.md`; read it only when a question needs it. Still open from there: the map
  arrow vs trail mismatch in the simulation (2.0.45, not reproduced; maybe ask the owner for a screen
  recording); unchecked items of earlier check lists carry over into each new «Тести» page.
- GROUP = WIREGUARD (owner 2026-12-07/08; NOT verified on hardware): «Створити групу» checks reachability (wireguardHub.checkGroupReach: public IPv4 / IPv6 / UPnP of UDP 51847; GroupReach.qml warns, never blocks); invite code «W…» (hub key, ≤4 addresses, 80-bit secret; lobby 10.46.0.2 reaches only /v1/join); a member station (group_client.WireGuardJoin) gets 10.47.0.n, member id = sha256(key)[:10]; «Зв’язок» line «WireGuard групи» (TCP to 10.47.0.1 every 15 s, 3 misses → next address). Not done: moving a WireGuard group's server, a member offline while the group PC's public address changed (needs a new code). Test day: the lobby and the join between two PCs over the internet, Windows firewall for TCP 47600 on the tunnel.
- PC CHANGES NETWORK → CAMERA FINDS IT (owner «2 зараз, 1 потім», 2026-12-07; released in 2.0.64, NOT verified on hardware):
  rendezvous «uh-meet» = the owner's Cloudflare Worker (tools/meet_worker/worker.js, KV binding MEET; deployed at
  uh-meet.uhyliant.workers.dev — subdomain renamed from the owner's name 2026-12-08; kept out of the source anyway: release writes src/app/agent/meet.url from the repo variable MEET_URL,
  FPV_MEET_URL overrides; none = off). meet.py: the hub publishes id = sha256(hub WG pubkey)[:32] → {v, port 51847,
  v6, lan} (worker adds the public IP) on a change, else every 6 h (token in Credential Manager station/meet-hub-token);
  every minute a camera peer that does not answer (TCP knock :22 over the tunnel) gets its record read (≤30 s) and
  its public IP:51848 written as the hub peer's Endpoint (+ keepalive) → both sides send at once. APPLY_SCRIPT takes
  «peer <key> <ip> [endpoint]» → SCRIPT_VERSION changed: the hub PC is set up again once (one «Так»). Camera
  (firmware PR #11, uhwg): listen=51848, meet=, meet_hub= in wg.conf (an older uhwg refuses them → «Підготовка»
  writes the plain config), own meet.token, PUT via curl (small CA list), on a stale handshake GETs the hub's record
  and tries it first. «Зв’язок»: wireguardHub.meetReason (e.g. «ПК за сірою адресою (Starlink/SIM): пряме з’єднання
  з камерою не вдалося»). e2e 10g: the real uhwg (pinned commit in tools/virtual_camera/rootfs.py UHWG_COMMIT) with
  wg/ip stand-ins + a meet stand-in. LATER: option 1 = a relay (Cloudflare TURN) for two strict NATs. Needs image
  v0.2.4 pinned. Test: PC on Starlink, camera at home.
- VIDEO AFTER THE PC CHANGED NETWORK (real camera 2026-12-08, 2.0.64 + v0.2.4; NOT released, NOT verified on hardware):
  the camera found the PC through uh-meet, WireGuard and MSP worked, but /etc/waybeam.json said udp://<PC's new public
  IP>:5600 → no video. Cause: while «Підготовка» prepared the camera again (after «Оновити») its «prepared» note was
  gone, so connections_runtime took it for an official camera and wrote «Адреса станції». Owner (2026-12-08): the
  PILOT chooses the type (LAN / «Адреса станції» / WireGuard), the station NEVER switches by itself; a change of type
  or of the PC's network reaches the camera in ≤10 s, in flight too. Now: our firmware is remembered (connections.json
  «ours», oursFor; camera_agent too); target = the chosen type only (static = public IP, cloud = own tunnel address,
  local = lan_for); select() / pcNetworkChanged write at once even in flight (_urgent); a camera of ours without video
  is re-checked once a minute. wireguard_hub: the PC's network (LAN IP, IPv6, gateway IP/MAC via iphlpapi) looked at
  every 2 s → networkChanged + meet publish at once (KV write only on a real change) + silent cameras' records read
  every 2 s for 60 s (meet.FAST_*); a 1-s heartbeat UDP to each camera's tunnel address (port 9). Firmware PR #14
  (uhwg/fast-reconnect, image v0.2.5): watch every 1 s, lost = the heartbeat's bytes stop 3 s (a link that never had
  it: handshake only, as before), then the rendezvous every 2 s, each address 3 s, for 60 s. e2e 10g+/10g++ measure
  the seconds. uh-meet moved from KV (~60 s to be seen elsewhere) to a Durable Object (owner «А»; tools/meet_worker
  wrangler.toml, same API/address; the OWNER deploys: `cd tools\meet_worker; npx wrangler deploy`; station and
  firmware still work with the old KV worker, only slower). Image v0.2.6 pinned (uhwg fast return #14 + IPv6 #15).
  Image v0.2.10 pinned (2026-12-09; v0.2.9 = same code built with the old number 0.2.8, never pinned): fw#21 network
  watchdog uhnetwatch (dead 1 min → network restarted, 2 min → reboot; never in an update or armed), last 3 boot logs,
  uhmac (MAC from the chip serial when U-Boot has none), fw#22 the station's agent @3703e23 (#457 presets on the camera).
  Image v0.2.8 pinned (2026-12-09): fw#17 IR-cut pins (uhircut), #18 picture settings, #19 microphone (Opus in the
  video stream), #20 snapshot; the firmware's own uhagent is still 4ba45bb (the station puts its own build over it).
  Image v0.2.7 pinned (fw#16, 2026-12-08, owner «А»): the camera's cable moved to another router (home → Starlink)
  without a power cycle → uhwg watch sees carrier 0→1, udhcpc USR2+USR1 (none → a new one -b), the new lease (hook
  default.script.d/uhwg) → PUT to uh-meet at once + keepalive; hub silent 30 s + gateway silent → DHCP again (≤2 min).
  Static eth0 never touched. e2e 10g++++ (udhcpc stand-in in the virtual camera; this PC's network never touched).
  «IPv6» TYPE (owner «Увімкни ipv6», 2026-12-08; NOT released, NOT verified on hardware): for our firmware the «Адреса
  камери» slot is «IPv6»: video udp://[PC public IPv6]:port (re-read every 1 s, written at once in flight), agent +
  settings to the camera's global IPv6 (ip -6 addr), greyed with a reason when a side has none; receivers dual-stack;
  a packet from the video port to the camera every 5 s opens routers' IPv6 firewalls. e2e 10g+++. Test day: inbound
  UDP/SSH to the camera through Starlink's/the router's IPv6 firewall.
- FC DATA OFF THE GUI THREAD (owner, 2026-12-07, «А» + «Б» after the station froze for 6 s under a Betaflight
  streaming its OSD; NOT released, goes into 2.0.63; NOT verified on hardware): fc_link parses MSP/CRSF in its reader
  thread (serial: serial_telemetry.BackgroundFeed), the readers tell the screen from the GUI thread ≤10×/s, MAVLink ≤20×/s;
  QML reads telemetryRuntime.fields (telemetry_fields.TelemetryFields: one property + signal per value, fired only
  on a real change; router ≤20×/s); the FC OSD is one picture «image://fcosd/<frame>/<rrggbb>/<outline>» drawn in Qt's
  image-loading thread (Image.asynchronous), told ≤15×/s and only when its text changed. test_telemetry_fields: GUI
  never waits >50 ms under a 2 s stream (measured 8 ms). Test day: the owner's drone with its OSD stream.
- «ЧОРНА СКРИНЬКА» КАМЕРИ (owner «А + Б», 2026-12-07, after the SSC30KQ hung 3× with no ping until a power cycle; NOT
  released, NOT verified on hardware): camera_journal.py = per-camera ring (50) of every station action (CameraShell
  login/run/put incl. UART probes with port+baud, the agent's start, live video settings through the agent; a repeated
  action keeps one line with its count; secrets hidden); camera_blackbox.py: an agent that answered goes silent 10 s
  → TCP knock on port 22 (no login) → «Камера зникла» in «Звіти» (last 20 actions, seconds before the loss, last
  state from the agent); when it answers: «повернулась через N с, uptime M с» + /tmp/uh-lastboot.log after a restart
  (our firmware, fpv-uhyliant-firmware PR #6: pstore/ramoops at 0x25000000 + reset reason + pmsg log + flash copy
  1×/min, and the hardware WATCHDOG armed 15 s — it was inactive: nobody held it without Majestic), else logread.
  Not in the ring yet: fc_link's MSP/MAVLink reader start (its own exec_command; PR #380 was open there).
- «ЗОНА» НА КАМЕРІ (owner 2026-12-10; NOT released, NOT verified on hardware): the camera crops the zone from the
  sensor (IMX335 field 2592 px) with VPE port1 and lays it as a window INTO the main video before encoding (MI_RGN
  handle 8, RGB565; encoder ROI index 7, QP −6): one stream, the zone is in the recording and the broadcast. Firmware
  PR fpv-uhyliant-firmware#33 (uh_zone, GET /api/v1/zone + UDP 127.0.0.1:5771 for the agent's fast path later; image
  v0.2.14, to pin). Station camera_zone.CameraZone (cameraZone): polls /api/v1/zone, the «Зона» tile switches the
  camera's window, its ⚙ = zonePopup (on/off, ×2–8, size 15–50 %, corners; dragged in «Розставити OSD»:
  CameraZoneFrame → place=free; «Поміняти місцями» = the zone full screen, capped at the sensor's own detail ≈2×);
  zone_tracker follows the right-clicked ground and the target goes with its speed (≤5×/s through the agent's
  bridge, sent 0.12 s ahead; the camera extrapolates ≤0.3 s); the camera moves the window aside from the target and the
  USB picture by itself; USB first: «usb-swap»/«usb-priority»/no overlay → the station's own zone window opens by itself
  (extra_windows.zone_elsewhere; an image without the zone = as before). Tracker never matches inside the camera's
  window (mask). e2e 10d++++. BLACK WINDOW on the owner's drone (2026-12-10, 2.1.9 + 0.2.14; fixed in firmware PR
  fpv-uhyliant-firmware#41 → image v0.2.16, to pin; NOT verified on hardware): port1 frames were read by MI_SYS_Mmap per
  plane, the kernel refused every chroma map (logread «MI_SYS_IMPL_Mmap») → nothing drawn; the RGN canvas was taken and
  not given back on that path, then quick resizes → CPU MMU faults (ClientId 0x70) and Waybeam died (not restarted).
  Now uh_zone_planes reads through GetBuf's own mapping (pVirAddr), canvas always given back, 2 s without a picture =
  window off «no-picture» → the station's own zone window (camera_zone PROBLEMS); status pics/picErr. uh_pip's tap had
  the same mapping. Same PR: a new window size is made only after it stood 0.6 s; uhwbwatch (S96) starts a dead Waybeam again (1, 2, 5, then every 10 s, logged); the station's «Зв’язок» says «чекаю, чи камера запустить його знову», after 20 s «…вимкніть і ввімкніть живлення камери» (link_doctor SERVICE_DOWN_LONG_S). Agent type 6 DONE (2.1.14, NOT verified on hardware):
  the target every tracked frame (x, y, vx, vy, flags off; its own sequence, never the controls') → the agent passes it
  at once to uh_zone's UDP 127.0.0.1:5771 (zone= in its config, default the encoder's host); status metrics line
  «uh_zone_fast <fwd> <old>» = camera_zone uses it (first target after a pick still via the bridge for the state), else
  the bridge ≤5×/s. e2e 10d+++++ measures before/after. Firmware: no change; the image's uhagent to bump later. Test day: the detail at 4–8×, CPU/MMA with the USB picture too.
  Changelog line: «Зона тепер у самому відео: камера вирізає вибране місце з повної роздільності сенсора й кладе його
  вікном у той самий потік (видно в записі й трансляції); збільшення, розмір, кут і «Поміняти місцями» — у ⚙ плитки
  «Зона».»
- ONE ZONE WINDOW, ONLY A TARGET, 4 CORNERS (owner 2026-12-10, 2.1.12 + 0.2.16: «вікна призумлювання 2, потрібно
  залишити 1, яке з камери … щоб воно не гуляло по екрану … прибрати щілинки», then 7 decisions; version 2.1.13; NOT
  verified on hardware): the station's own zone window is GONE (zone_elsewhere / setZone / tracker-in-window / overview /
  «no-picture» stand-in removed; the zone is no extraWindows source); a camera that cannot show it (older image, USB
  first, no-picture) → camera_zone mode «problem», the zone ⚙ says why, video untouched. The zone shows ONLY a target:
  right click (cameraZone.aim, nothing while the tile has it off) → hasTarget, the tracker starts (trackingChanged), the
  window opens; tracker lost ≥ LOST_GRACE_S 0.8 s / right click on the window / Esc → clearTarget (off=1); enabling sends
  off=1 too (no stale target). Target under the window: zone_tracker coasts with its speed (COAST_MAX 150 frames), brackets
  keep marking it. Size 20–50 %, zoom ×2–×6, corners only (older camera values corrected once, free → nearest corner).
  Wheel over the window = zoomBy, remote: «zone» switch + «zoneZoom» axis (controller_actions AXES). «Зона» tile in the
  side panel's bottom group (sideZone). Firmware PR fpv-uhyliant-firmware#42 → image v0.2.17 (to pin): never moves aside,
  corners flush, no frame, size/zoom clamped, free → nearest corner. CameraZoneFrame: drag → nearest corner. Virtual camera
  Zone follows 0.2.17. Render: shared notes zone-flush-before-after.png.
  SHARP WINDOW (owner «чітке не замазане»): bench (shared notes zone_sharp_bench.py, real FPV clips, x265 like the
  camera): the window's ROI is what matters — 2 Mbit/s: no ROI VMAF 64, −6 93, −10 98 but the rest of the frame
  68 → 56 → 37; so −6 stays. RGB565 costs ≈1 VMAF. Firmware #42: window drawn every stream frame (≤60), Bayer
  dither in RGB565, status roiOn; ⚙ info says «кодер не дав вікну більше бітів» / «без нових деталей» above native.
  Test day: roiOn on the SSC30KQ (if false the smear is that), the window at 1 Mbit/s.
- TARGET LOCK FIXED (owner's recording 2026-12-10 «ремонтуй захват правою кнопкою»: dark room, one lamp, drone held
  by hand; the zone slid off the clicked box onto the plain lit wall, 14 % of frames on target; NOT released, NOT verified
  on hardware): zone_tracker matches band-passed texture (_bandpass, the lamp's slope out), finds the target's 96 px
  surroundings first (half size) and matches the patch only near where they put it; unsure = carried by them, nothing
  learnt; the patch learns only where its look at the click still matches («template drift»); under the window only the
  surroundings; out of the frame = lost. Replay of the recording: 14 % → 97 % of frames within 8 px.
  Same PR, owner 2026-12-11 rules: capture with the LEFT button (right click on the video does nothing); left click on
  another object = new capture, on the held one (≤3 % of the width, RELEASE_RADIUS) or on the zone window or Esc =
  release; lost inside the frame = amber «шукаю…» with NO time-out; out of the frame (tracker.outside) = «ціль за кадром»
  OUT_S 2 s, back = taken up again, else released; a click on plain ground still captures nothing (LOST_GRACE_S). Box
  (ZoneBrackets): thin corners only, 1.5 px, 60 %, faint dark edge, arms max(4, 15 %), FIXED size = 1 × 1 m at 40 m
  through lensHfovDeg 120 (0.72 % of the width ≈ 14 px at 1920), min 12 px, × the main video's wheel zoom; state label
  beside it. The zone's «Поміняти місцями» removed (camera_zone sends swap=0 once to a camera that kept it). Changelog
  lines (given to the coordinator for 2.1.16): «Захват цілі тепер лівою кнопкою: клік на об’єкт — станція тримає його,
  поки ви не клікнете на нього ще раз (або Esc); клік на інший об’єкт — захоплює його. Ціль загубилась у кадрі — станція
  шукає її скільки треба («шукаю…»); вийшла з кадру — 2 с «ціль за кадром», потім відпускається.»; «Рамка цілі маленька й
  ледь помітна: лише тонкі кутики розміром як ящик 1×1 м з 40 м, не заважає дивитись.»; «Захват тримає ціль і в темному
  приміщенні з лампою, і коли дрон смикається: рамка більше не з’їжджає на освітлену стіну.»; «У вікні зони прибрано
  кнопку «Поміняти місцями».»
- «ЗАХВАТ ЦІЛІ» TILE + ⚙ (owner 2026-12-11 «додай кнопку для вмикання функції, налаштування форми захвату та розміру»;
  NOT released, goes with 2.1.16; NOT verified on hardware): target_look.TargetLook («targetLook», ACCOUNT_DATA/
  target-look.json, station-wide): enabled (tile «Захват цілі» under «Зона», key T; off = Main/PrimaryVideoWindow
  pickEnabled false, a held target released via released → camera_zone.clearTarget), shape corners (default) / frame /
  circle / cross / dot (TargetMark.qml, used by ZoneBrackets and the ⚙ preview), size in «ящик N м з 40 м» (0.25–8,
  presets 0,5/1/2/4, default 1; side = N/2/40/tan(60°) of the width, ≥12 px), opacity 20–100 % (60). ⚙ = targetPopup in
  StreamsSidebar, NO preview (owner «живий перегляд не потрібно»: changes show on the video), «Як із заводу». Changelog
  line in 2.1.16.
  ONE TILE (owner 2026-12-11; NOT released, goes with 2.1.17; NOT verified on hardware): the «Зона» tile and zonePopup
  are GONE; targetPopup holds «Показувати зону (збільшення) при захваті» (target_look.zone, default on, Z, the remote's
  «zone» switch; off = camera_zone.setZoneWanted(False): the target is tracked here, only the mark (markOnly), the
  camera's zone switched off and sent no target), the zone's Авто/zoom/size/corner, then the mark: shape, colour
  (target_look.colour green default / white / yellow / cyan / red), size as a slider only, opacity; no «Як із заводу».
  «Біля прицілу не захоплює»: a click within the old RELEASE_RADIUS 3 % of the width (4× the 14-px mark) of the held
  target released it and captured nothing; now only a click on the mark (max(1 %, sideFraction)) releases, and a click
  on a searched («шукаю…») target captures anew. QML passes a centre click (checked with the reticle/horizon shown).
- «ЗОНА» СТЕЖИТЬ ЗА ЗЕМЛЕЮ (owner 2026-12-07; NOT released, NOT verified on hardware): zone_tracker.py follows the
  right-clicked ground in the main video (gray 320 px wide, a 40 px patch, FFT normalised correlation near the
  predicted spot, the patch learns slowly while sure; ≈1.3 ms a frame, own thread, fed by the primary
  LowLatencyPlayer only while the zone window is open; numpy added to requirements). Point leaves the frame / poor
  match → the zone stands on the last good spot, «ціль втрачено», looked for over the whole frame every 3rd frame
  (found again only when ≥0.85 sure). Corner marks └ ┘ ┌ ┐ on the main video (ZoneBrackets.qml, also the second-display
  main and the setup photo; fit/fill via contentRect, the main wheel zoom applied) lie on zoneTracker.shown, which
  the zone window publishes from its own zoom (no lag); amber when lost. Full-screen zone: a small overview of the
  whole frame bottom-right with the zone's rectangle. Test day: real flight footage, CPU on a weak laptop, plain fields/water.
  NO SHAKING WHILE HOVERING (owner 2026-12-08, his recording: the hanging drone sways up to 13 working px a frame
  at «Авто» 10 fps, the zone shook and slid along a door edge by tens of px; NOT released, NOT verified on hardware):
  the zone's cut is the place found in the very frame it shows (places kept by frame time; FrameMirror.mirrored →
  zoneTracker.showFrame; the old 30 Hz notify throttle could drop the last place); SteadyPoint follows the found point
  exactly and holds only within ~3× the match's own error (from the NCC peak: ERROR_K·√((1−score)/curvature) across,
  along = how far the match slides with the same score; ≥16 px = a plain edge, nothing taken along it; among equal
  matches the nearest one wins); the patch learns at the zone's place along an edge. Replay of the recording (points
  without the station OSD): horizontal jerk in the zone 42–46 → 1–3 screen px. Picture: shared notes
  zone-steady-before-after.jpg. Test day: the zone on the owner's drone hovering and in flight.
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
- FC OSD ON THE WHOLE VIDEO (owner, 2026-12-07: «завжди осд на ввесь екран», no switch; NOT released, NOT verified on
  hardware): OsdOverlay.fcArea = the visible picture of its videoItem (VideoOutput contentRect / Image painted box, mapped;
  the whole overlay without video); the DisplayPort grid (any canvas) covers it edge to edge, the picture is drawn with
  cells of the video's shape («image://fcosd/<frame>/<colour>/<outline>/<cell shape ‰>», osd_displayport.cell_width),
  characters keep their shape centred in a cell. «Що показувати» = exactly three (owner): «OSD як на польотнику» (fc) /
  «OSD польотника + OSD станції» (both) / «Тільки OSD станції» (station); the old «Лише OSD у відео» (video) becomes fc.
  In «both» the station's corner tiles can lie over the FC's corner elements (both now reach the edges).
- FC OSD = REAL OSD FONTS (owner 2026-12-08: the TTF look-alikes of 2.0.65 rejected, «прибери відображення, та виправ
  шрифти», «А» + «якісні цифрові шрифти»; NOT released, goes with the next release; NOT verified on the drone). Every
  cell is the glyph of its code (page × 256 + code) from a glyph sheet (osd_fonts.py; DisplayPortScreen keeps codes,
  ``lines`` still uses osd_symbols). Built in (tools/build_osd_fonts.py, pinned commits + SHA-256, fonts/LICENSES.md):
  HD = the HDZero goggles' own BTFL/INAV/ARDU sheets 24×36 + 36×54 (MIT; BMP→PNG same pixels, grey 127 transparent)
  + INAV's own HD font (inav-configurator resources/osd/digital, GPL; per-glyph PNGs composed by the build tool,
  default HD for INAV);
  analogue = Betaflight / INAV (512) / ArduPilot .mcm unchanged (GPL-3.0, GPL-3.0.txt). Checked and NOT used:
  msp-osd and ArduPilot's Walksnail packs = SNEAKY_FPV designs (permission for those projects only); Betaflight has no
  HD font of its own. «Автоматично» (default)
  = the controller's firmware (MSP_FC_VARIANT, fcOsd.variant), HD set on a grid wider than 30 columns; the sheet
  nearest to the cell's screen height (address part 6, steps of 6 px), .mcm pixels enlarged whole. Colour «Як у
  шрифті» (default) / white…red / own = multiply tint; outline «Як у шрифті» / thicker black / shadow / dark box;
  opacity. Card 3 has no preview and NO loading of own fonts (owner «не потрібно кнопку», PR #429's loader removed);
  a built-in font for another FC than the connected one: amber «Цей шрифт для …, а польотник — …». Address
  «image://fcosd/<frame>/<rrggbb | font>/<outline>/<cell ‰>/<font>/<cell px>». Changelog line for the release: «OSD польотника малюється справжніми шрифтами OSD, як в
  окулярах: HD-шрифти HDZero і INAV, шрифти Betaflight / INAV / ArduPilot; шрифт підбирається під польотник сам.»
  TRIMMED (owner 2026-12-09: «прибрати лишні шрифти, залишити самі топові, та оптимізувати вікно налаштування осд»; «6
  шрифтів» + window «від вибору в пункті 2 має мінятися налаштування в 3»; NOT released): 18 → 6 fonts, one HD + one
  analogue «clarity» per firmware (hdzero-btfl, bf-clarity, inav-hd, inav-clarity, hdzero-ardu, ardu-clarity); the
  PILOT chooses the font (owner «шрифт обирає не станція, а користувач»): «Шрифт» = «Як у польотника» (default) + the 6,
  for the FC OSD and the tiles; amber warning when it is another firmware's font. OSD settings: cards 3+4 → «3 · Вигляд OSD» showing only what card 2 shows (FC:
  font line + colour + outline; tiles: colour + size; both: all), one colour row for both (Авто / white / yellow / green /
  cyan), outline Звичайне / Товще / Темна підкладка; gone: own/red colour, FC opacity, «М’яка тінь», station outline
  switch (tiles always outlined), «Де стоять спочатку», marks' thickness (follows size) and opacity, «Банок в
  акумуляторі» (the FC's cellCount first). Old looks/presets: retired values → defaults (osd_fonts._RETIRED).
  Changelog line: «Налаштування OSD простіші: залишено 6 найкращих шрифтів OSD (стандартно — як у польотника), картка
  «Вигляд OSD» показує лише те, що вибрано в «Що показувати»; плитки станції — тим самим шрифтом OSD.»
  Station tiles in the same OSD font (owner «Плитки станції тим самим шрифтом» → «Шрифт OSD, коротко»): short Latin
  lines (OsdOverlay.osdLine: «16.4V 87%», «ALT 125M», «IP 32MS 0.0%», «CTL 14MS 0.4%»), image://osdtext (the FC's HD set,
  ForceAsynchronousImageLoading; source only after Component.onCompleted, else a deadlock on Python's lock); without
  the provider (tests) the Ukrainian Text as before. Default station colour «Авто» (owner kept «OSD як на польотнику»).
- «НАЛАШТУВАННЯ OSD» REDESIGN (owner 2026-12-10, 5 points; goes with 2.1.14; NOT verified on hardware): live preview
  (the real OsdOverlay at 960×540 scaled, over videoOut's live picture or setup-field.jpg; no drone = setupScreen.sample);
  4 cards «Що показувати / Вигляд / Елементи / Попередження», preset in the header (＋ ⋯); reticle/horizon look and the
  logo are rows of «Елементи». Element registry src/app/osd_elements.py (name, short, group flight/link/power/camera,
  needs → grey reason, shown, style, hint): ELEMENT_NAMES and defaults come from it, new elements = one entry there.
  Source «auto» (default): FC DisplayPort OSD when sent, else tiles. Battery thresholds from the FC by itself
  (flight_alerts.fc_thresholds): MSP 130 cell count + MSP 32 BATTERY_CONFIG warning V/cell (now polled; agent MSP_READS
  +32), MAVLink BATT_LOW_VOLT/BATT_LOW_MAH/BATT_CAPACITY when PARAM_VALUE goes by; Station.alertThresholds = pilot's
  typed («manual», per preset in alerts.manual) > FC's > defaults; «↺ з польотника» = useFcAlert; «Стандартні пороги»
  gone. Test day: MSP 32 on the owner's Betaflight, the preview CPU while the window is open.
- LOGO OVER THE VIDEO (owner 2026-12-09; NOT released): «Налаштування OSD» → card «7 · Логотип»: one PNG (transparency)
  or SVG, the station keeps its own copy (osd_logo.py, ACCOUNT_DATA/osd-logo.json with the picture in base64 →
  station_backup.SERVER_FILES, «Перенесення даних»); a free corner by itself (bottom-right, top-right, bottom-left,
  top-left; never on a station tile or the FC's OSD: DisplayPortScreen.busy), dragged only with «Розставити елементи»
  («Повернути у вільний кут»); size 3–40 % of the width (10 %), opacity 10–100 % (80 %); «на екрані / у записі польоту /
  у трансляції» (default recording + broadcast). Main.qml recordComposite: OsdLogo follows the screen's logo; with
  recording and broadcast wanting it differently two grabs a tick. Changelog line: «Свій логотип на відео: у записі
  польоту, у трансляції або на екрані; станція сама ставить його у вільний кут.»
- WINDOWS NEVER OVERLAP (owner, 2026-12-07, screenshot: the map over the zone; PR #403 merged, NOT released): the
  cause was «Вільне розміщення» allowing overlap. window_layout.py places every flight-screen window (zone, map, camera
  streams): new = top-right then down (zone bottom-right); a drop snaps to edges and neighbours (also while dragging),
  covered windows move aside (dropped right onto one = swap), no room = the drop goes to the nearest free place; resize
  stops at a neighbour (maxWidth); area change / saved overlaps / no room = all smaller together, then tiled.
  «Розкладки вікон» REMOVED (owner 2026-12-09: «просто прибери вікно і все»; NOT released): LayoutsPanel.qml, its
  side-panel tile, saved/ready layouts, «Як минулого разу» and «Вільне розміщення» (free_drop) gone; the station only
  remembers the last session's windows (restoreSession) and places them itself. Changelog line: «Вікно «Розкладки
  вікон» прибрано: станція сама запам’ятовує й розставляє вікна.»
- OUR FIRMWARE IS «Uhiles» (owner, 2026-12-08; NOT released, goes with the next release): every text the operator
  sees says «Uhiles» («Uhiles 0.2.5 · перевірена», «Uhiles (тестова)» / «Офіційна OpenIPC» in «Додати», «Є нова прошивка
  Uhiles v0.2.5 · Оновити»: firmware_pin.OWN_NAME, update_for label). Firmware v0.2.5 (fpv-uhyliant-firmware #13):
  os-release NAME=Uhiles / PRETTY_NAME «Uhiles <version>», login banner, package uhiles.ssc30kq-nor-split.tgz. The
  identifiers stay: BUILD_OPTION/variant «uhyliant», UHYLIANT_VERSION, /etc/uhyliant*, U-Boot uh_* — a camera on v0.2.4
  is still ours and gets «Оновити». Changelog lines for new releases say «Uhiles» (old entries left as they were).
- CAMERA ⚙ FOR UHILES (owner «Б», 2026-12-08; NOT released, goes with the next release; NOT verified on hardware):
  CameraSettingsDialog for our firmware = nothing typed: one status line (cameraAgent.healthFor: link, chip °C,
  CPU, uptime, bitrate + fps; «—» unknown; numbers only for the camera the agent runs on), «Тип підключення»
  Локальна мережа / WireGuard / IPv6 (connectionsRuntime.select, greyed with the reason), read-only «Зв’язок»
  (connectionsRuntime.linksFor: LAN / WireGuard / IPv6 + «Відео зараз іде»), «Польотник» (fcLink.lineFor),
  «Прошивка камери» only as «Оновити прошивку» when camera_prepare says «update» (cameraAdd.update). No ZeroTier,
  «Адреса станції», port or bind for Uhiles; the facts summary drops «ZeroTier немає» for variant uhyliant.
  Official OpenIPC cameras keep their fields. Changelog line (add with the version bump): «Налаштування камери з
  прошивкою Uhiles: без полів для введення — станція показує стан камери, зв’язок, куди йде відео, польотник;
  тип підключення вибирається тут же».
- «ПІДСУМОК ПОЛЬОТУ» REWORKED (owner chose points 1, 2, 4, 6, 7, 2026-12-08; NOT released, goes with the next release):
  flight_verdict.py = the verdict + cause lines (thresholds there): red «Серйозні збої» = >5 s without video (one
  outage or in total), the camera gone/restarted («Камера зникла»: camera_blackbox.cameraEvent → blackBox.noteCamera;
  one the station itself restarted is no failure), failsafe, video never came; amber «Були збої» = any other cause
  line; green = none → the window too (owner 2026-12-11: after EVERY flight ≥ SHORT_FLIGHT_S 20 s, «✓ Політ без
  проблем», no cause lines; the 5-s FlightOkNotice is gone). One line per cause with
  its time, duplicates merged («21:11 — камера зависла і перезапустилась сама (без відео 25 с)»); packet loss only
  when the picture really paused/hid frames (frozenMs/hiddenFrames); flight alerts (sample «alerts», far-from-home
  skipped) and preflight problems (problemFound → notePreflight) are causes too; video lost at the very end while
  known disarmed = not counted (no FC: amber «наприкінці»); the first seconds before any picture are no outage.
  Tiles: тривалість · без відео · кадри · затримка; «Найбільші втрати» and «Де обривався» gone; «⚠ Втрачено» on the
  left, both log buttons kept. Changelog line: «Підсумок польоту: одразу видно, чи все гаразд (зелений / жовтий /
  червоний), справжні причини збоїв із часом, цифри плитками; політ без проблем — лише коротке повідомлення.»
- FULL FLIGHT RECORDER (owner «А», 2026-12-08; NOT released, goes with the next release; NOT verified on hardware):
  flight_recorder.py writes recorder.jsonl.gz into the flight's black box folder (flight_log, «Чорна скринька»; from
  «Почати політ» to «Вийти»): 10×/s fast values (fps, lost, held, control age/loss/state, agent RTT, radio channel
  age, armed, battery V/cell/%/A, attitude, RSSI/LQ, decode ms/max/late frames from low_latency_player.PRIMARY_STATS),
  1×/s slow ones (loss/jitter/kbps/hidden/frozen, FEC lost/rebuilt from video_fec.last_window, ping, verdict, link
  type, preset, arm block, camera temp/load/CPU/uptime/venc kbps from camera_agent.report_for, PC network, Starlink,
  GPS, station CPU/RAM/threads via psutil, GUI lag); only changed fields per line, a whole sample every 10 s; events
  from any thread (flight_recorder.event: camera_journal actions, crash reports, video target written, PC network
  changed, uh-meet look-ups, every black box event). GUI thread only queues a dict; JSON+gzip in its own thread,
  flushed every 2 s. Measured: ≈21 KB a minute, writer 0.27 s CPU per 10 min. After the flight: Графік.html
  (flight_chart: lanes, outages red, held amber, events) + camera-logs/ (camera_logs: logread, uh-lastboot, FC probe
  log, dmesg, state; read-only, 6 tries 30 s apart). «Підсумок польоту»: «Відкрити графік», «Показати файл».
  Detail kept for the newest 50 flights / ≤500 MB (prune_detail), summaries as before (200).
  FIXES (drone tests 2026-12-09; NOT released): a camera that vanished (camera_blackbox) is a red cause even in the
  trailing outage while disarmed («…і до кінця польоту не повернулась» when no camera-back); an outage with the station's
  own GUI stall ≥1 s around it (1-s samples now carry guiLagMs = the recorder's max, else a late 1-s sample) and not much
  longer than the stall = «станція на ПК підвисла на N с»; camera-logs tries every known address of the camera (control
  host, WireGuard, record, last seen; README lists them); «Зв’язок» «Обривів за політ» = the link doctor's list length.
- PHOTO FROM THE CAMERA IN PLACE OF THE LAST FRAME (owner 2026-12-09; NOT released, goes with 2.1.0; NOT verified on
  hardware): the only place the station keeps a frame is link_monitor's last frame at a video loss. Now the video frame
  shows at once, then camera_photo asks Waybeam's /api/v1/snapshot.jpg (MJPEG channel on the video's VPE port, encodes
  only on request; size = the video's) on the camera's 127.0.0.1:80 through the station's key login (direct-tcpip),
  our firmware only, in a thread; again every 10 s while lost; banner «На екрані — фото з камери · N с тому». Firmware
  PR fw#20 turns snapshot on (q90; image v0.2.8); older images answer 503 = the video frame stays. Test day: MMA memory
  with PiP, the photo's time on the SSC30KQ.
- SCREEN STALLS NAMED (2.1.1 on the owner's drone 2026-12-09: 70 stalls ≥100 ms an hour, up to 2.4 s, clustered;
  NOT released): gui_stall.py — a 50 ms beat on the screen's thread, a watcher samples its Python stack while the
  beat is ≥300 ms late → recorder event «gui-stall» (stack, heldMs = all Python held, gcMs, CPU per thread) and from
  1 s a crash report «stall» (≤20 a run). Cause not proven yet (shared note gui-freeze-watch.md: two kinds — GIL/
  process held, and the screen waiting at low CPU; 12-07 reports caught it in Thread.start). Next flight: read them.
  Тести 2.1.3 (NOT released): start 1.0 s (devices.noteSeen's UPDATE → its own writer thread, flushSeen), «Вийти»
  1.4 s (camera_features._close waited for a login's lock → _close_soon in a thread, sessions made after kept),
  route_discovery.system_routes 0.4–2.5 s (discoverOpenIPC plans its targets in the DiscoveryWorker).
  test_gui_stall_start_exit: each made 1 s slow and watched by StallWatch — old code 1.0 s stalls, now none.
- STATION FIXES FROM «ТЕСТИ 2.1.2» (2026-12-09; NOT released): «Підсумок польоту»: a flight with no video at all =
  «Без відео» its whole length («відео не було весь політ»); a camera restart with no «Камера зникла» in the flight
  (lost before the start, or no agent: camera_blackbox now sees the boot time in camera_pace move on >10 s, reads the
  reason from uh-lastboot) is a red cause; the station's own reboot stays «expected» on the «back» too. Screen stalls:
  the speakers (QAudioSink start ≈0.5 s, writes) live in their own QThread (camera_audio.ThreadedSink); the map's
  Loader is asynchronous and restoreSession tells QML once. FlightBar Starlink hint via id. SSH logins with the agent
  answering: fc_link's SSH reader got «wait» (FC port speed, camera load 12) and logged in every 30 s → now it waits
  for the agent's own uptime/load (≥120 s apart, ≤10 min); camera_photo keeps one login between photos (KeptLogin,
  closed 30 s after the last); every login's journal line names its thread («так · fc-link»).
  Sound: 10 s of pure digital silence (peak ≤4) = «камера шле тишу — мабуть, немає мікрофона», the tile hides, back
  with real sound. That silent Opus costs ≈19 kbit/s on a LAN / ≈43 over WireGuard (50 packets/s of 8 B + headers):
  built 2026-12-10 as Opus DTX (see «SOUND DTX» at the top).
- VIDEO OVER «WIREGUARD» (owner's drone 2026-12-10, 2.1.3 + Uhiles 0.2.12: «відео так і не з’явилось»; firmware fix released in 2.1.4, NOT verified on hardware):
  NOT hairpin NAT and NOT MTU (pings 64…1450 B through the tunnel pass). Waybeam kept a CONNECTED UDP socket and the
  station points it at the tunnel live: Linux keeps the source address of the first connect() (the camera's LAN), the
  hub drops a packet whose source is not the camera's tunnel address. Firmware PR fpv-uhyliant-firmware#31 → image
  v0.2.13 (in 2.1.4): outgoing.connectedUdp false + maxPayloadSize 1360 (whole in wg0's 1420, the agent's spares too;
  waybeam-image.conf), uhwg tries the PC's LAN address first when it answers ARP on the camera's own network. Station:
  the virtual camera models connectedUdp/maxPayloadSize; e2e 10г-WG (wg_video.py) = a REAL tunnel in a network
  namespace (sudo, wireguard-tools): LAN → tunnel live, whole packets at 1420, still video at MTU 1280, old Waybeam = 0.
  Test day: the WireGuard type on the SSC30KQ, /proc/net/udp, `uhwg status`.
- «ЧІТКІСТЬ ВІДЕО» У ТЕМРЯВІ («Тести 2.1.3» пункт 17, «черв’яки» на стіні в темряві; NOT released, NOT verified on
  hardware): at a gain of ≈85× the sharpening (CAS) doubled the sensor noise (changed pixels off/on: 0.2/1.0 % at
  100 kbit/s, 11.6/17.6 % at 2, 18.9/37.5 % at 4 Mbit/s). camera_gain.py reads the active Uhiles camera's gain from
  Waybeam's /api/v1/ae through the agent (camera_agent.encoder_text, ≤600 B, every 5 s; 404/501 = asked again in
  5 min): sharpening whole up to 8×, none from 64×, log-even between (PictureEffect cas = strength, picture.frag
  scales the CAS weight; the enlarging stays); a line under the switch says why. The switches (4, Basic style: on =
  palette.dark = our grey) are accent-coloured when on. Zoom 1,5× → 1×: NOT the switch (repro on a real
  VideoOutput keeps 1,5×); the owner's remote has «Зум» on channel 16 learnt 1462…2012, an idle 1500 = 1,48×: most likely the
  remote set both (not proven); now every knob step ≥5 % is a recorder event «remote-zoom». NOT done blind (test day): a stronger
  3DNR at high gain (Waybeam's NR3D fields not known), a softer intra refresh at ≤200 kbit/s.
- SMALL FIXES FROM «ТЕСТИ 2.1.3» (NOT released): «Вийти» closes the flight bar's side sheets (Main.qml closeFlightSheets:
  «Обладнання» stayed open on the home screen); FlightOkNotice's click is a TapHandler (no anchors warning in its Row);
  SSH back-off (camera_setup: after the update's reboot the camera refused ~3 logins a second, «1 fails», several
  pollers with their own logins): after a refusal every login to that camera waits its turn, one at a time, 1→2→4→8 s,
  a login it takes clears it, worker threads only. Which poller tried is not proven (no station journal from then):
  look at the camera's logread after the next update.
- SSH LOGIN EVERY 6 S IN FLIGHT (real camera 2026-12-09, 2.1.0; NOT released): the cause was the Starlink dish poll
  (starlink_runtime, every 3 s through the camera's SSH): no dish at 192.168.100.1 → 5-s channel timeout → the working
  session thrown away → a new login each time. Not fc_link (FC data came through the agent). Now a dish failure keeps
  a live session; no dish seen since the flight screen opened = asked once in 30 s. e2e 11г: 60 s with the agent, ≤1 login.
- 2.0.65 (2026-12-08): released to the test channel on the owner's «при можливості випускай збірку» (PRs #416–#425):
  our firmware named «Uhiles», v0.2.6 pinned (fw#14 uhwg finds the PC in seconds after its network changed, fw#15
  IPv6 as a kernel module + Waybeam video over IPv6); our camera pushes video to the connection type the pilot chose
  (LAN / WireGuard / IPv6, no automatic switching; e2e: type change 1.3–1.5 s, PC network change 3.3 s); uh-meet on
  a SQLite Durable Object (owner deployed it with wrangler from his main Cloudflare account; a second account on
  another e-mail exists, wrangler had logged into it first); FC OSD font/colour/outline/opacity; windows and settings
  remembered across sessions; «Зона» steady while hovering; «Втрачено» in «Підсумок польоту»; preset name on the
  stream row; «Мапа». NOT verified on hardware: all of it (IPv6 module + wireguard.ko symbols, router/Starlink IPv6
  firewall for incoming UDP/SSH to the camera, ≤10 s on the real drone).
- AFTER 2.0.65 ON THE REAL CAMERA (2026-12-08; NOT released, goes with the next release): a camera on the home screen
  never leaves it by itself: camera_prepare turns needs-flash/needs-claim into «elsewhere» («шукаю її») unless the
  camera is proven the same (its id, a MAC it told, or for a setup page a MAC seen at that address only), and follows
  it to the one other address where the PC sees its MAC; a search never gives a record of our firmware to another
  firmware family by an old MAC (attach_macs drops a MAC seen at two addresses); route_discovery recognises «Uhiles»
  (only SSH: dropbear banner → station-key login reading os-release, /etc/uhyliant-id, soc/sensor; OURS_PROBE set in
  main.py) in the search and «Вказати IP», its id moves the record to the new address. SSH knocks: an address where the
  agent answers is never knocked (connections_runtime: else every 30 s, camera_journal.Knocks; wireguard_hub meet: else one knock per look;
  sim: 24 → 4 a minute, 0 with the agent); our camera's inspector logs in every 60 s while its agent answers (was 5 s);
  a gateway MAC that SendARP could not read is no «PC moved» (it kept the hub in 2-s mode). The station always starts
  on the home screen (active camera cleared at start). «Передпольотна перевірка» window removed: the silent checks' problems
  show on the bar's «Зв’язок»/«Обладнання» (preflight_check group/level, rechecked every 3 s). «Заборона арму» (owner: «при критичних
  помилках заборона арму і червоний значок біля обладнання»): arm_block.py — critical = preflight level "problem"
  (battery, link bad, Starlink), «Підготовка» blocking the active camera, video lost; «Обладнання» red «ARM заборонено:
  …»; with control over IP the agent's frames keep channel 5 (AUX1) low while the drone is KNOWN disarmed, held until the
  pilot lowers the switch (no arm by itself when the block lifts), an armed drone never touched. NOT verified on the
  virtual camera (fakefc) yet; an ARM on another AUX channel is not covered. Then (21:11 + 21:13 on the real camera: it vanished
  right after the agent's (re)start `stty -F /dev/ttyS3 115200 …` both times, the second at «Керування дроном через
  станцію» on; NOT verified on hardware): the agent's start READS the FC port's speed first and changes it only when it
  differs (fc_link.speed_once, noted begin/end in PROBE_LOG like a search); agent config control=2 (every status-only
  start with an MSP/MAVLink port): the controls are switched on/off by bit 1 of the signed status request (status flag
  bit 4 «switchable»), no restart, no SSH (a changed failsafe or an older agent = the old restart); the agent keeps the
  FC port OPEN once opened (no open/close every 3 s), MSP questions only while the data are asked. Fewer camera calls
  while the agent answers: guard note 60 s (was 20), camera_features 60 s (was 15), intra/status 60 s once known,
  picture-in-picture 30 s without a USB camera and 5 min after a 404. The control switch always shows the agent's real
  state (binding restored), «Камера не на зв’язку» of the IR-cut leaves after 8 s. The agent change is in this repo
  (src/agent/uhagent.c; the station puts its own build over the firmware's /usr/bin/uhagent): the firmware image should
  carry the new agent too (firmware repo). The video target
  public → WireGuard → LAN at 21:11:17/21:11:38/21:12:01 matched three type choices (the code writes the public
  address only with «Адреса станції» chosen): not a station switch, unless the owner says he did not click. RtpStats: a new sender
  address (WireGuard → LAN) or a sequence jump ≥3000 is a restart, not loss. Real camera: check the knocks in its log,
  the search finding it at a new DHCP address, the WG→LAN switch in the preflight.
- 2.0.64 (2026-12-08): released to the test channel (PRs #392–#414, run 47983026224 green; check list page «Тести
  2.0.64»: https://claude.ai/artifact/F4omBje37ogSXN7oJAzyLG — only what the owner alone sees: OSD, zone corners,
  flicker; Claude checks the rest on the owner's drone): firmware v0.2.4 pinned (uh-meet rendezvous; v0.2.3 intra refresh instead
  of a full frame every second, 50 Hz anti-flicker), agent answers read without control (presets/«Авто» apply again),
  FC data through the agent (protocol v5, no SSH `cat`), 12S voltage, FC OSD full frame + 3 modes, «Зона» tracks the
  ground point + corner brackets, main video «На весь екран»/«Вписати/Заповнити», windows never overlap (free placement
  kept), map points removed by right click, static-IP chip no longer blinks. Claude tests it on the owner's drone.
- PC CHANGES NETWORK → CAMERA OFFLINE (owner 2026-12-07, after moving the PC to Starlink): the camera's uhwg knows
  only the PC's old public + LAN addresses. Owner chose «2 now, 1 later»: a rendezvous on Cloudflare (owner's own
  account, Worker; records signed by the station key, no API token) — the station publishes where it is (STUN-seen
  endpoint, IPv6, LAN), the camera reads it when its handshake is stale, both punch at once; no relay yet (option 1 =
  + relay, later). Starlink/SIM are CGNAT: direct only when punching works; the station must say so otherwise.
- 2.0.63 (2026-12-07): released to the test channel on the owner's «працюй автономно» (PRs #379–#390; firmware v0.2.1
  pinned: pstore last-boot log + watchdog): FC parsing off the GUI thread + per-value signals (#387), memory leak of
  queued video frames fixed (#383), safe multi-baud FC search (#386: ttyS0 never, streaming ports only listened to,
  every speed change logged on the camera first), FC OSD symbols/horizon/blink/HD (#389), «Обладнання» rows for our
  firmware (#381), «Камера зникла» black box (#382), «Є нова прошивка · Оновити» (#385, flight blocked until updated,
  update without -n). The owner told Claude to update his station, test it and fix bugs autonomously.
- 2.0.62 (2026-12-07): released to the test channel (PRs #373–#377): reminder button «Задати пароль»; «Додавання
  камери» asks the camera's password when none known works (option «Б»: typed one only to log in, kept as
  camera/<id> login, then replaced by the station's/owner's; «Не знаю пароль» = reset/adapter advice); our firmware:
  key-only SSH (no password tries, refused login not retried for 15 s), agent started from /usr/bin/uhagent
  (status only), no LAN calls to port 80, no ZeroTier warning; Betaflight found by itself (ttyS3 115200 on the
  owner's drone; never switches speed on a port that answered). Real camera 2026-12-07 (owner's drone, v0.2.0
  at 192.168.0.9): web UI is 127.0.0.1 only (by design); camera hung once at 15:46 during a UART probe at 57600
  or a Waybeam live/set outgoing switch (cause unknown); video stutter = 1 Hz key frames of ~1.7 KB with
  qpDelta -12 (session ours-video-stutter, test of qp_delta 0 waits for the owner). NOT verified on the camera.
- 2.0.60 (2026-12-07): RELEASED to the test channel (run 47780653494 green; check list page «Тести 2.0.60»:
  https://claude.ai/artifact/1Q9bRCJDhuYV8yWvrHM3mn, carries every item of 2.0.59). #363: the real SSC30KQ refused our
  v0.2.0 over the network: U-Boot's saved bootargs say `mtdparts=…,${rootmtd}(rootfs),…` and sysupgrade v1.0.91 cannot
  size a variable inside the list («cannot turn into the split one … Nothing was written») → camera_reflash
  spell_out_layout writes the sizes in (only when equal to /proc/cmdline, read back, put back if sysupgrade refuses);
  the virtual camera refuses the same way and binds a real-like /proc/cmdline. #365/#366 (session group-net-choice):
  «Мережа групи» ZeroTier or WireGuard when creating a group (the station checks reachability and marks what works),
  switching an existing group in the server settings. NOT verified on hardware: the flash with the fix, WireGuard groups.
- 2.0.59 (2026-12-07): RELEASED to the test channel (PR #361, run 47727816233 green; check list page «Тести 2.0.59»:
  https://claude.ai/artifact/MewyJDJM1Mh76DWwKsvuRX, carries every item of 2.0.58 — no owner result yet). The WHOLE
  own-firmware plan the owner asked for before this release: our image v0.2.0 pinned (#358: IR-cut via the agent #352,
  picture-in-picture with a UVC/capture-card camera composed on the camera #355 + firmware #4, tile «USB»: on/off, swap,
  size 15–50 %), WireGuard (#356 hub on the group PC, key made and kept by a SYSTEM task in ProgramData — told the owner,
  recommended to keep; #360 group members fly through the hub; station↔station stays ZeroTier), wheel zoom + area
  window (#350), ours on the LAN (#349), virtual camera «our firmware» mode (#353). Also #359: the real camera's
  /etc/majestic.yaml is EMPTY (majestic on built-in defaults) → «Підготовка» used to set nothing; now majestic_config
  reads 127.0.0.1/api/v1/config.json, sets via cli or /api/v1/set; chip from `fw_printenv -n soc` (ipcinfo -c says
  «ssc33x»). Simulator removed from the station (#357, owner «Б»: virtual camera = developer CI check only). Rule
  (owner «Прибери чергу злиття»): never update a PR branch from main unless CONFLICTING — the ruleset is not strict.
  NOT verified on hardware: all of 2.0.59 (v0.2.0 flash, IR-cut pins, PiP CPU, WireGuard over the internet and Windows
  forwarding, config.json without login).
- 2.0.58 (2026-12-07): RELEASED to the test channel (PR #348, run 47716129000 green; check list page «Тести 2.0.58»:
  https://claude.ai/artifact/YVGGXAwTtZAa81nUDXrA2W, carries the unchecked 2.0.57 items): network flash on the real
  SSC30KQ fixed (#347: 2.6.12.05-lite refuses --kernel/--rootfs in its split layout → `sysupgrade --archive=<tgz> -n
  --force_ver -z`, a refusal shown at once with the camera's reason); «Додати» asks EVERY time «Наша (тестова)» /
  «Офіційна OpenIPC» (owner: never remembered; the only place to choose firmware); home screen only for a ready camera;
  unknown password → reset on the camera's page; search skips WSL adapters by name and shows a camera at once; one
  station per user (single_instance.py). Owner 2026-12-07: «працюй автономно поки не доробиться наша прошивка, а тоді
  випускай нову версію з нашою прошивкою» — «доробилась» = the WHOLE own-firmware plan (WireGuard, picture-in-picture
  with a USB/UVC camera: one stream, small picture top-right, swap/on-off/SIZE from the station, IR-cut «шторка», wheel
  zoom = station enlarges the received video, area window = cut by the station, invisible frame, toggled on the side
  panel), then release to the TEST channel after the virtual camera passes (real camera = test day). The own-firmware
  session (queue in its shared note own-firmware-roadmap.md) says when all is merged with green CI.
- 2.0.56 (2026-12-06): RELEASED to the test channel on «випускай» (PR #326, run 47684522621 green, 12.5 min with
  the ffmpeg cache still empty on main; next releases ≈8 min: ffmpeg/pip cached, 7-Zip, LZMA threads, #324; check list
  page «Тести 2.0.56»: https://claude.ai/artifact/NdswNtnutTBsbMWpJe5zLC, carries 2.0.55 items 2 and 6–55; owner's
  2.0.55 result: 4 «так», «ні» = FPV-Uhyliant-Launcher.exe.old flagged as a trojan): the real SSC30KQ read as «-TEMP»
  (status page «chip-temp»/«Network» taken as chip/firmware) → labels must stand alone and look like a chip/version,
  else /metrics (#323); the .old launcher deleted at every start (#323); «✕» deletes a server not active without
  moving to it (own group: networks deleted; shared network kept; no restart) + «other display» on the flight bar (#325).
  ZeroTier: the owner thought it was off (only the tray UI was closed; the service runs from boot) — maybe say so in
  the status line. NOT verified: the camera's add/flash on the real SSC30KQ, ✕ with several groups, two monitors.
- 2.0.55 (2026-12-06): RELEASED to the test channel on «випускай» (PR #321, run 47678942332 green; check list page
  «Тести 2.0.55»: https://claude.ai/artifact/LZkppmW25XDAER4pgiKypm, carries every item of 2.0.54): Windows Defender
  quarantined the one-file launcher after 2.0.54 (false alarm) → launcher/helper now onedir with a bootloader compiled
  from source, copied back from app\current by tool_refresh (comes back by itself), the helper starts the station
  directly when the launcher is blocked (#318); the real camera recognised (chip from /metrics «openipc-ssc30kq», sensor
  from isp.sensorConfig, #319); found-device description in «Пристрої» (#320). The owner may still submit the launcher
  to Microsoft as a false positive. NOT verified: the sensor read under the camera's login on the real SSC30KQ.
- 2.0.54 (2026-12-06): RELEASED to the test channel (owner: «автоматично продовжуй роботу аж до випуску і випусти»;
  PR #309, run 47670637330 green after #317 (first run failed: D3D11VA open error on GitHub's Windows without a video card, now falls back to software at once); check list page «Тести 2.0.54»: https://claude.ai/artifact/C6s6zVHCYkpLyMTtQNra4j, carries every item of 2.0.53 — the
  owner's results of 2.0.52/2.0.53 never came): «Зв’язок» chain #303, station address follows the PC #304, camera by
  MAC #305, real UDP test + «Дозволити» #306, real Wi-Fi/cable/ZeroTier reason + ZeroTier rejoins #308, «Пристрої»
  #298, offline ⚙ #300, archive #301, panels side by side #302, group fix #307 (own invite code refused; leaving a
  server never leaves a network another saved server uses; the group's own station rejoins its main network every
  30 s — the owner's whole ZeroTier config was lost on 2026-12-05 by deleting a duplicate, all servers then deleted
  by the owner), video: even frame pacing + D3D11VA decoding with CPU fallback #310, quality bench + test-day
  motion.py #311/#315, presets 30 fps ≤4 Mbit/s / 60 above, key frame every 1 s, «Авто» down to 10 fps #312/#314,
  «Чіткість відео» GPU sharpen/upscale on by default (no interpolation, owner «Б») #313/#314. NOT verified on
  hardware: all of it (D3D11VA on Intel/AMD laptops, upscale load, presets on the SSC30KQ, busybox nc, UPnP).
- 2.0.53 (2026-12-05): RELEASED to the test channel on «випускай» (PR #295, run 47562091636 green; public
  manifest = 2.0.53; check list page «Тести 2.0.53»: https://claude.ai/artifact/Qm7HN1ywJkkAvxWh6tBoFD,
  carries every unchecked item of 2.0.52 and 2.0.51): #294 «Додавання камери» one window, #292 setup screen
  without the panel and any simulation; #293 «Камера-симулятор» (developer PC only, not in the package).
  The old hand-started virtual camera in Ubuntu-26.04 (172.20.131.76) was stopped and its state deleted
  (owner, 2026-12-05); the simulator now lives in the WSL distro «Uhyliant-Camera».
- 2.0.52 (2026-12-05): RELEASED to the test channel on «випускай» (PR #290, run 47552043491 green; public
  manifest = 2.0.52; check list page «Тести 2.0.52»: https://claude.ai/artifact/7qfogRK7CsR3Gx11SaGayL):
  #283 «Захист від втрат» in «Авто», #284 «Вказати IP», #285 station-wide video presets + archive copy fix +
  delete forgets the camera, #286 trusted only when flashed by us/our group, #287 clean picture under loss,
  #288 «Налаштування польотного екрана», #289 «Сценарії» with the virtual camera. Project plan (owner doc):
  https://claude.ai/artifact/ErTtEUwqamjPJ1xw82mXV4. Next: the owner's result of «Тести 2.0.52».
- 2.0.48 (2026-12-05): RELEASED to the test channel on «випускай» (PR #268, run 47506564298 green; public
  manifest = 2.0.48; check list page «Тести 2.0.48»): crash reports, agent always on + OSD «Керування по IP»,
  «Втрачено», own camera passwords, forget at power-off, «Підготовка камери». Next: the owner's result.
- FEWER BUTTONS (owner, 2026-12-05; DONE, released in 2.0.49; NOT verified on hardware): the
  flight bar unchanged except «Пульт» left it. «Обладнання» (HardwarePanel) = state only, no buttons; «Пульт» is a
  line whose ▸ opens ControllerPanel (CompactLine.opens). The camera's ⚙ on the home card (CameraSettingsDialog,
  now scrolls) has «Обслуговування»: «Перевірити камеру» (cameraGuard.checkFor), «Підготувати ще раз» (only when
  «Підготовка» has ✗ or preparation failed), «⟳ Перезавантажити камеру» (asks first; cameraGuard.rebootFor: on
  the home screen «no FC data at all» counts as the ground, the UART audit's rule `not_armed`; the flight screen's
  reboot rule unchanged), «Перевірити UART» / «Задати порт вручну…» (fcLink.auditUartsFor / setManualFor, only
  while fcLink.hasFcFor(id) is false); results shown only for that camera (reportFor / uartAuditFor); nothing
  while someone in the group flies it. «Почати політ» / «▶ Політ» wait for «Підготовка камери»
  (cameraPrepare.blockFor: «Готую камеру…» amber / red reason under the card's name; no wait for a camera outside
  the station's network, a build without the agent, and never for a flight controller). At «Почати політ» the
  station runs the daily checks silently (preflight_check.py: 20 s link test, then link «bad», battery <3,5 В/банку
  or <20 %, no GPS fix (not CRSF), Starlink blocked; no FC = no battery/GPS problem); «Передпольотна перевірка»
  opens only on a problem, with a red box of what was found. «✓ Підготовка до польоту» and every «Звіт…» button
  are gone («Зв’язок» keeps only a «Виправлення» line when a safe fix exists; HardwareE2EPanel deleted, the runtime
  stays for FirmwareCenter). «Польотні логи» → tab «Звіти» (ReportsPanel, station_reports.py, DATA/reports, newest
  100): the camera before/after every flashing (network update: firmware_update_session states; adapter/
  programmer: camera_flash «flash» step) with the station's diagnostics, crash reports (DATA/crash-reports), a link
  report after a flight with outages or a silent-check problem. A click opens the file.
  No flight controller = a warning, never a block (owner: «якщо польотника не бачить то попередження»): the home
  card says «⚠ Польотник не видно: політ без телеметрії» while fcLink.hasFcFor(id) is false; «Обладнання» →
  «Польотник» is amber «польотник не видно · політ без телеметрії» until its data were seen in this flight (red
  only when seen and then lost, flightAlerts.telemetrySeen). The silent preflight does not open for it.
- ONE CAMERA = ONE ID (owner chose option 1, 2026-12-05; NOT released, goes with the next release; NOT verified
  on hardware): camera_identity.py. «Підготовка камери» writes the station's device id onto the camera
  (/etc/uhyliant-id, overlay: kept across reboots, gone after a reflash; read back → prepared['id']) and notes
  every interface's MAC (identity['mac'] = eth0, ['macs'] = all; replaces what a search saw); cameras prepared
  before (2.0.48) get only the id + MAC (no VERSION bump, not prepared again); an id not written never keeps a
  camera off the home screen (tried again in 60 s). A search reads each camera's MAC from this PC's neighbour
  table (`arp -a` / /proc/net/arp, no login, its own thread) and matches a saved camera by id → MAC → IP (IP
  only when the MAC belongs to no other saved camera and the record's known MACs do not contradict it): a new DHCP
  address keeps the record (host updated), swapped addresses are not mixed up, an archived camera is found but
  never changed. Preparation reads the id first (own logins + every saved camera's own password): another saved
  camera's id = the two records swap addresses (devices.take_host), nothing written; an id from another station
  (outside a group) on a record not prepared here and without its own password = this record takes that id
  (devices.adopt_id: devices + streams); a short-code clash is said on the ⚙ («⚠ Такий самий ID має камера…»),
  never renamed. To verify on the SSC30KQ: /etc writable and kept, /sys/class/net MACs, whether a UART/programmer
  reflash keeps ethaddr (else the MAC changes at every boot and only the id/IP match). Not done: a camera behind a
  router / over ZeroTier has no neighbour entry (matched by IP, then fixed by preparation's id check).
- CAMERA MUST BE FLASHED BY US (owner, 2026-12-05: «ключ кожної станції», «станція передає прошивку», a removed
  station's cameras stay in the group; NOT released, NOT verified on hardware): flash_mark.py. Every station has an
  Ed25519 key (Credential Manager station/flash-key); a full flash (camera_reflash: firmware sent to /tmp, `sysupgrade
  --kernel --rootfs -n --force_ver`; camera_flash UART/programmer, the UART path now also erases rootfs_data) is noted
  as pending (MAC); the wiped camera then gets a signed mark /etc/uhyliant-flash (pub, group, time, MACs) before
  anything else. camera_prepare prepares only own/group marks (cameras prepared in 2.0.48+ without a mark: one
  reflash); otherwise the camera goes to «Пристрої» → «Додати» («Додавання камери», below).
  Group: /v1/flash shares public keys + registered marks (removed member: key out, its marks stay). To verify on the
  SSC30KQ: sysupgrade's --kernel/--rootfs/-n/--force_ver, /tmp space for ~10 MB, the wipe removing /etc/*. Later:
  the station key in the encrypted copy («Перенесення даних»), else a new PC must reflash every camera.
- «ДОДАВАННЯ КАМЕРИ» (owner chose «А» + «Б», 2026-12-05; NOT released, NOT verified on hardware): a search never
  puts a camera on the home screen: new / deleted / lost-trust cameras are «found» in «Пристрої» → «Знайдено нову
  камеру» + «Додати» (also «Вказати IP»). camera_add.py + CameraAddDialog.qml: check → ONE question «Камеру буде
  прошито з нуля…» only when not trusted → network flash (no network way: CameraFlashPanel in the same window, it
  goes on when the camera is found) → preparation (home shows it «adding», «Готую камеру…») → video → home; failure
  = reason + ONE action, camera back to «found». camera_prepare prepares by itself only ready/adding cameras
  (drive() for the window). FlashNeededBox deleted. Option «Б» (real catalog): OpenIPC's real manifest (schema 1:
  builds → «chip_variant», no sensor/SHA-256, files on GitHub) is now read: newest build, SHA-256 from GitHub's
  release API; SSC30KQ gets «lite» (no «fpv» build there; the «split» firmware.bin is cut into kernel + rootfs).
  Test day: «lite» on the SSC30KQ (16 MB NOR; rootfs 5.9 MB does not fit an 8 MB chip), sysupgrade with it. The
  virtual camera offers its own test firmware (/vcam/firmware.tgz; station takes it only from that camera).
- Video presets are the station's (owner, option «А», 2026-12-05; NOT released): one list (9 slots + «Авто» limits)
  in video-presets.json `_slots`/`_autoLimits`; a camera/stream keeps only its last preset, bitrate, «Авто» and gets
  that preset again on connect (once per run); old per-camera lists migrated (camera seen last). Archive copy fixed:
  snapshot_validation accepts the station's identity notes (typed) and small unknown JSON keys; «Архів пристроїв»
  restore/delete make no automatic copy. «Видалити» from the archive forgets the camera completely (owner, option
  «Б»): record, streams, own password, last presets, addresses, FC port, windows (devices.deviceForgotten → forget()
  in each store); found again it is a new record (it takes the id written on the camera; unknown password →
  «Перепрошийте її»).
- «Тести 2.0.49» remarks (owner, 2026-12-05; 3 of 24 «так»; released in 2.0.50): «Обладнання» → «Пульт» has a
  visible «Налаштувати» before its ▸ (only this line; CompactLine.beforeArrow keeps the ▸ in one column); every
  OSD element in the OSD settings has a hover hint (what it shows, amber/red, where the data come from);
  «⚠ Дрон втрачено…» left the preset menu: a red «⚠ Втрачено» beside «⏏ Вийти» on the flight bar, same
  confirmation.
- «Тести 2.0.50» remarks (owner, 2026-12-05; 6 of 24 «так»; fixed, NOT released): «Обладнання» → «Пульт»:
  «Налаштувати» opens ControllerPanel, the ▸ / a click on the line unfolds (CompactLine.foldable) how the radio
  is connected (uhpult script / joystick / not seen), how many channels and the assigned switches (the channels
  are read only while unfolded, controllerActions.setWatching); the simulation's «⚠ Втрачено» asks the same
  «Дрон втрачено?» first, the demonstration only after «Так, втрачено», nothing archived; the group wizard's
  «Мережа» keeps «Далі» disabled while groupServer.status is creating/joining/moving (joining is set at once
  when a join starts). The next «Тести 2.0.51» page carries the unchecked items of «Тести 2.0.50»: 7–11, 14,
  15, 17–24.
- The ⚙ of a camera that is not online (owner, 2026-12-05; NOT released): only «Не в мережі · востаннє бачили HH:MM
  за адресою X» (date when not today; «ще не бачили»), the name, «В архів», «Видалити» (asks; devices.forgetDevice =
  forgotten completely, as from the archive); the rest returns live when it answers. Last seen = every connection
  that answers (connections_runtime → devices.noteSeen: in memory, on disk ≤1×/min, column last_seen_address).
- «Вказати IP» (owner, 2026-12-05, option «Б» after a screen recording; NOT released): «Пристрої» → «Додати
  вручну» shows one action button at a time, never a disabled one: «Перевірити» (Enter too; «Перевіряю…» while
  checking) → after a good check «Додати» with the result once («✓ OpenIPC · платформа · сенсор · прошивка»;
  editing the address goes back) → «✓ Камеру додано на головний екран» once + «Готово» («Підготовка камери» runs
  by itself); an error = red reason + «Спробувати ще раз»; login needed = «Ввести логін». «Закрити» always.
- «Зв’язок» = a chain (owner chose «В», 2026-12-05; NOT released): ConnectionCheck.qml builds Дрон → Камера → channel
  (named by the station: Локальна мережа / Starlink / WireGuard / «SIM / інтернет», never «не вибрано») → Інтернет
  (hidden on a LAN) → ПК, each green/amber/red/grey with its reason; «Станція: …» line (what it does); a click unfolds
  the link's numbers (DNS ping, IPv6, «Захист від втрат», Starlink, delay + «Виміряти точно»); the bar = worst link
  except «Дрон» (that is «Обладнання»'s). Removed (owner «передавай»): «Виправлення» on the flight screen, «DNS-пінг»
  button (now every 30 s by itself, Main.qml dnsPingTimer), «Затримка відео» line, no search in flight; pcNetwork runs
  the whole flight. Network scenarios analysed (PC sleep/Windows Update, PC or camera IP change, firewall UDP, ZeroTier
  down, VPN, CGNAT, two adapters): table sent to the owner, his choice pending before building them.
- «IPv6» check (owner, 2026-12-05 «включи»; NOT released): «Зв’язок» has a line «IPv6» (only shows):
  ipv6_check.py — the PC's public IPv6 (UDP route trick, nothing sent), internet over IPv6 (the same public
  resolvers as «Інтернет ПК»), the camera's public IPv6 (camera_inspect facts) and a direct TCP path to it
  (554/22/80); every 30 s while the window is open. Green «прямий шлях працює», amber «закритий (роутер або
  оператор)». On the owner's PC on 2026-12-05: no IPv6. For the test day: look at it on the owner's SIM cards
  and routers. Own link without ZeroTier (owner asked, 2026-12-05): idea recorded, not decided: a rendezvous
  server + direct IPv6/hole punching through the camera agent + relay fallback + proven crypto (WireGuard/Noise);
  first step = this check, then direct IPv6 camera↔station.
- NEXT TOPIC (owner, 2026-12-05: «переходимо до прошивки камери, агента, безпеки при втраті дрона і тому
  подібне»): start in a NEW session. Camera firmware (flashing verified on the real SSC30KQ), the camera agent
  (P0.12: step 1 status stream + the age of the last control frame on the OSD; step 4 FEC / packet repeat — both
  agreed 2026-12-05), safety when the drone is lost (failsafe over IP, the camera guard). Ask the owner first.
  Left from the simulation agents (changing them changes the real station, owner's OK needed): the Starlink row
  in «Зв’язок» stays green during a dish update; the real dish says «на зв’язку» during an obstruction/update so
  the OSD tile and «Зв’язок» row show nothing wrong; Main.qml `Connections { target: dvrRuntime;
  onStatusChanged }` listens for a signal the recorder does not have (the recording notice probably never
  shows); the bar's Mbit/s hint says «втрат немає» at 6 % loss (counts only <90 % arriving); «Обладнання»'s
  dot ignores battery/GPS; «Живлення» uses fixed limits, not the OSD preset's; opening «Трансляція» settings in
  the simulation could clear the real saved address.
- Camera agent (owner chose option A on 2026-12-03; DELIVERY_ROADMAP.md P0.12; STARTED in 2.0.39 with the
  drone's controls over IP, see 2.0.39 item 7): our small C program on the camera over official OpenIPC, installed by the
  station over SSH; 1) status stream + presets by number + key login, 2) «Авто» on the camera, 3) move the
  remaining SSH work to it. Meanwhile keep fixing the station (СК) from the owner's remarks.
- Decided for later (owner, 2026-12-02), with our firmware patches (newest OpenIPC + our add-ons, not done
  yet): presets stored on the camera itself, the station sends only the preset's number and the camera
  applies everything at once; «Авто» can then run on the camera (faster, independent of the link to the
  station). Also from the research: /api/v1/config.json gives every key with its range (learn limits from
  the firmware), /metrics (no login) gives venc0_bitrate_kbps and isp_* for the real values on the bar,
  bitrate 0 = «Автоматично» in builds from 2026-10 (show it as «Авто (камера)»), night mode via /night/*.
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
- NOT wanted (owner, 2026-12-04, R2 Defense ideas; the wanted ones were done in 2.0.43): replay player, B/W
  mode, observer mode, push-to-talk.
- Herelink as an IP bridge (owner, 2026-12-04): LATER, the owner returns to it; recorded in
  docs/REMOTE_OPERATIONS_CONCEPT.md («Herelink as an IP bridge»). Two air units 1.1 (owner has them), one in
  the ground role; a new connection kind; check the HDMI streams and bandwidth on the units first.
- Raspberry Pi (owner, 2026-12-04): NOT now. Later the same way as cameras (option 1): one «Пристрої» list,
  the station tells a camera from a Pi by itself, installs our agent, checks what is attached.
- «Пристрої» window = search + found devices only (owner, 2026-12-05, option «А»; NOT released): the «МОЇ
  ПРИСТРОЇ» section (saved devices, «Відомості», «Зробити активною») left it — saved devices live only on the home
  screen (▶ / ⚙ on the card). Then (owner «А»): only recognised cameras get a card (only «Додати», no «Відомості»);
  routers/PCs fold into «Є ще N пристроїв, не схожих на камеру ▸»; the search frame = one line («Шукаю…» /
  «Знайдено камер: N») + «Шукати ще раз»; no subtitle; «Вказати IP вручну», «Прошити через адаптер» and the
  camera-simulator are small links at the bottom.
- Camera flashing beyond the network (owner, 2026-12-04: BOTH ways, for first-timers; any adapter, the
  instructions use the most common; SSC30KQ only): BUILT, NOT verified on hardware. «Сервіс» → «Прошивка
  камери» → «Прошити через адаптер або програматор» (CameraFlashPanel.qml, camera_flash.py): one step at a
  time with drawn pictures; the station checks each step. UART (uboot_console.py, pyserial): finds the adapter
  by itself, stops U-Boot by sending Ctrl-C/Enter/Esc at power-on (vendor prompt «Anjoy #»), reads `sf probe 0`
  and `printenv`, gives the camera an address next to the PC's and pings it, saves boot+env (0x50000) via
  `md.b`, serves uImage/rootfs from its own TFTP (tftp_server.py) and writes them (nor_layout.py: 16 MiB =
  kernel 3 MiB @0x50000, rootfs 10 MiB @0x350000; 8 MiB = 2/5 MiB @0x50000/0x250000), each part CRC32-checked
  in RAM and after read-back, then setenv bootargs (the camera's own LX_MEM / mma_heap kept — stops if
  missing) + bootcmd, saveenv, reset. Programmer (ch341a.py): WinUSB via pyusb+libusb-package or WCH's own
  driver via CH341DLL (CH341StreamSPI4); JEDEC check, reads the whole chip twice and saves it, composes the
  image (the camera's own boot loader kept, env rebuilt with CRC), writes only changed 64 KiB blocks and reads
  each back. Firmware: the official OpenIPC fpv package for ssc30kq/imx335 (acquisition.fetch_package, SHA-256).
  The owner's reference guide (R2D2 PDF): UART pads RX1/TX1 on the back near SPEAKER/MIC, CP2102 «USB TO TTL»,
  CH341A jumper 1-2, «25xx» slot, chip notch = pin 1, WCH driver. Open: verify on the owner's camera; Windows
  firewall for TFTP (port 69); auto-adding the camera after flashing; licences later.
- Firmware licences (owner's idea, 2026-12-04; draft concept recorded, details later): the operator buys
  licences in the station, the balance is shown there, one licence is spent when our firmware is installed
  on a device, no licence = no flashing. Draft written to docs/REMOTE_OPERATIONS_CONCEPT.md («Firmware
  licences»), to be detailed later. Depends on cloud accounts. Open: price model, payment provider,
  offline stock, legal side (OpenIPC is open source: licence our add-ons, not OpenIPC itself).
- Proposed, not agreed: group server status card with self-check, group action log, group server
  backup to a file.
- Cloud accounts (decided, not started): Cloudflare Worker for accounts, sign-in on another PC pulls the
  account's servers and settings, password recovery by e-mail through Brevo (verified sender, no domain
  for now). The owner creates the Cloudflare and Brevo accounts; keys only through the secure form.
- "+ Додати камеру" with automatic flashing and built-in checks; camera ⚙ (FC port/baud, plugins later).
- Starlink на польотному екрані: стан і затримка в польотній панелі, дві OSD-плитки (стан, якість),
  червоний банер «ЗЛІТ ЗАБОРОНЕНО» під час оновлення/перезавантаження антени (відсотки — від антени).
  Це локальна готовність станції; фізичний ARM з пульта не блокується. Окремий майбутній епік:
  пульт у режимі джойстика → канали → камера (потребує заліза й safety-контракту). Аудит UART: «Обладнання» → «Перевірити UART» (read-only: що на кожному порту камери, чи видно RC-вхід CRSF).
- Трансляція відео: окрема вкладка «Трансляція» в налаштуваннях станції; вибір — чисте відео / відео з OSD /
  усе як на екрані, розмір, кадри, бітрейт; будь-яка адреса (rtsp/rtsps/rtmp/rtmps/srt, логін в адресі)
  у сховищі Windows; без другого підключення до камери; повтор кожні 5 с; втрата сигналу з дрона
  не обриває ефір (заставка «Немає сигналу з дрона»); бітрейт сам знижується/повертається;
  Windows не засинає під час ефіру. Резервний сервер не потрібен (рішення власника). Лишилося: перевірити
  на реальному сервері, YouTube/Facebook і SRT.
- Імовірна зона приземлення: read-only OSD-картка (кнопка в лівій панелі, off за замовчуванням,
  стан зберігається). Оцінка області за виміряним вектором швидкості, вертикальною швидкістю, висотою
  над точкою зльоту й вітром (поки прогноз). На відео — кружечок, що зсувається за напрямком зносу (припущення: камера дивиться вперед, FOV 120°; карта виключена). Лишилося: реальний terrain/AGL, виміряний вітер, модель опору.
- Not yet verified on real hardware: «Перенесення даних» (save to a flash drive, restore on another PC, restart),
  firewall, composed
  recording performance, the account key in Windows Credential Manager, the video broadcast to a real
  media server, YouTube/Facebook and SRT, and the probable landing area against real flight data.
