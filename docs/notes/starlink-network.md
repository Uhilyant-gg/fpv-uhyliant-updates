# Starlink, network, tunnel, relay, «Зв’язок» windows

Moved verbatim from CLAUDE.md «Open items» (2026-12-15). Order = old order.

- AUDIT 2.1.37 THEME Е «ЗАХИСТ» — DEFERRED (owner 2026-12-19, «Відкласти»; nothing built): (a) encrypting uh-meet records:
  the worker adds the public IP in clear, the hub id is already secret (2.1.38) and a camera's id is known only to its hub,
  a stolen camera already holds the hub's key and endpoint, so the gain is small; the better cure = GET only with a
  Bearer token (worker + redeploy + firmware uhwg curl header = separate firmware release, camera version = station).
  (b) «Новий ключ хаба» (option А): hub.key is made by the SYSTEM script, so a new key = new SCRIPT_VERSION (one «Так» per
  PC) + every camera prepared again on the LAN + new invitation codes; station-only, no firmware change. Recommended:
  leave now (В), do А when there is a reason (invitation code leaked, camera stolen); Б (auto rotation) stays risky.
- NETWORK SECURITY, AUDIT 2.1.37 (2026-12-18; NOT released, NOT verified on a live network; owner «Роби все необхідне»):
  (1) uh-meet: a GET needs no token and the hub's id was sha256(hub public key) — that key is in every invitation
  code, so whoever once saw a code could read the group PC's public/LAN addresses (and, with a relay, its cameras'
  ids) for good. Now the hub's id is SECRET: meet.hub_id_for(public key, write token) (the token must be kept in
  Credential Manager, else the older id), cameras get it as meet_hub= (uhwg takes any id: NO firmware change, NO
  worker redeploy; a live key, no link restart), members' cameras through the server (info «meetHub», /v1/camera-wg).
  Transition: «Підготовка» reads the camera's config first and tells the hub which id it holds (camera_config has=,
  members: body «meetHas»; kept in wireguard-peers.json «meet»); the hub publishes under the older id too while any
  camera holds it or is not known (WireGuardHub._legacy_meet), then stops (that record lapses on the worker in 7
  days). A member's station older than this change never says → the older id stays published until it updates.
  TURN_HUBS (when the owner sets the TURN key): `python tools\meet_hub_id.py` now prints «secret,old» — both go in.
  Not done (needs firmware + worker): encrypting the records themselves; a camera's own id is still sha256(its key),
  known only to its hub. (2) wireguard_hub «allowed=10.47.0.0/16» was the CAMERA's side; the hub already pins every
  peer to its own /32 (APPLY_SCRIPT), removed/«Втрачено» peers leave by syncconf at once. Narrowed: a camera now
  takes only 10.47.0.0/24 (hub PC + stations), never another camera (CAMERA_ALLOWED; written without a link restart,
  counts from the camera's next start: LAZY_KEYS). Left: a member station still reaches the whole /16 (it flies the
  group's cameras; narrowing = a new SYSTEM script = one more «Так» on every PC), the hub forwards between peers
  unfiltered. Hub key CANNOT be rotated now (made once by SYSTEM, hub.key); options for the owner: А (recommended,
  when needed) «Новий ключ хаба» = new key + every camera prepared again on the LAN + members join again with a new
  code; Б rotate automatically while all cameras are reachable (two keys cannot live on one WireGuard port: risky);
  В leave. (3) rtp_relay.SenderLock SWITCH_S 0.3 s LEFT AS IT IS: the camera's own addresses always win the lock
  back, a stranger gets in only while the camera is silent ≥0.3 s; any longer wait delays the legitimate return of a
  camera that restarted with a new address (LAN DHCP, «Адреса станції» behind Starlink) — the owner's «fast return»;
  inside the tunnel the only other senders are group members, who may take control anyway. A real cure = signed
  video (firmware), not built.
- ONE HUB, SEVERAL STATIONS OF ONE PC (review of #1076, 2026-12-31; NOT released, tests only, no real tunnel): the SYSTEM task takes a
  station's list whole, so a trial with its own (empty) camera book took a flown drone's peer off the installed station's hub about 5 s
  after its start. Now a hub set up by a trial says so in `state\version.txt`: «<SCRIPT_VERSION>-trial-<hash of its data folder>»
  (`wireguard_hub.trial_mark`), and a station uses only the hub with its own mark. The installed station's version stays bare, so
  its hubs, older ones too, work on without a new «Так»; SCRIPT_VERSION is unchanged. A trial beside it has no WireGuard until
  «Налаштувати WireGuard» is pressed there (then the installed one loses the hub until it is set up again from it). A hub that a trial
  up to rc10 set up has no mark: it counts as the installed station's, the new trial asks again. All released stations of a PC (two
  Windows accounts) have one mark.
  A station started by hand with another LOCALAPPDATA is marked like a trial. Over a trial's hub, or one closed to its Windows account,
  the installed station too sets up only after a press (`kept`); over an older released one's by itself, as before. A station that
  flies over the hub writes `request\flying-<hash of its data folder>` every heartbeat (fresh for 15 s): a setup from any other station
  of the PC waits for its landing. A flight over the tunnel (not over the LAN) also holds the lists of a station in another Windows
  account (same mark, other book), said in `message`; who flew first over the hub is never held, and a list held only for the other
  station goes as soon as that one landed. A station whose hub was taken shows it within about 3 s, does not close the port and does not talk to its cameras at their
  tunnel addresses (10.47/16, 10.64/12: maybe another's drone). KNOWN LIMITS: 2.1.54 and older write no sign (the text says to land
  first); a camera opened but silent from the start counts as a flight over the tunnel, so it holds the
  other account's lists until its view is closed; with nobody flying, a station of another account that starts
  still replaces the list, and the first one's goes again only when something in it changes (as on main before; idea: send it when a
  flight over the tunnel begins); a flight opened while Windows already asks «Так» for another station's setup is cut (the scripts would have to change).
- «ПОЗИЦІЯ» AND «ПОЛОЖЕННЯ АНТЕНИ» (owner 2.1.31; NOT released): header = starlink_dish.position_state (coordinates and
  their PositionSource: 4/8 GPS, 5 Starlink satellites; σ>30 m «приблизна»), never the dish's GPS fix. The dish says its
  azimuth in −180…180° (now 0…360: negative read «—» while the heading came from it) and roll ≈±180° facing up (now its
  lean; −160° also blocked dish-tilt mount learning). The owner's dish on 2026-12-16 had «Ігнорувати GPS» ON.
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
- PC CHANGES NETWORK → CAMERA FINDS IT (owner «2 зараз, 1 потім», 2026-12-07; released in 2.0.64, NOT verified on hardware):
  rendezvous «uh-meet» = the owner's Cloudflare Worker (tools/meet_worker/worker.js, KV binding MEET; deployed at
  uh-meet.uhyliant.workers.dev — subdomain renamed from the owner's name 2026-12-08; kept out of the source anyway: release writes src/app/agent/meet.url from the repo variable MEET_URL,
  FPV_MEET_URL overrides; none = off). meet.py: the hub publishes id = sha256(hub WG pubkey)[:32] → {v, port 51847,
  v6, lan} (worker adds the public IP) on a change, else every 6 h (token in Credential Manager station/meet-hub-token; a failed read is never answered with a new token: no id, no record and no camera config until a read succeeds, audit 2026-12-31);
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
- VIDEO OVER «WIREGUARD» (owner's drone 2026-12-10, 2.1.3 + Uhiles 0.2.12: «відео так і не з’явилось»; firmware fix released in 2.1.4, NOT verified on hardware):
  NOT hairpin NAT and NOT MTU (pings 64…1450 B through the tunnel pass). Waybeam kept a CONNECTED UDP socket and the
  station points it at the tunnel live: Linux keeps the source address of the first connect() (the camera's LAN), the
  hub drops a packet whose source is not the camera's tunnel address. Firmware PR fpv-uhyliant-firmware#31 → image
  v0.2.13 (in 2.1.4): outgoing.connectedUdp false + maxPayloadSize 1360 (whole in wg0's 1420, the agent's spares too;
  waybeam-image.conf), uhwg tries the PC's LAN address first when it answers ARP on the camera's own network. Station:
  the virtual camera models connectedUdp/maxPayloadSize; e2e 10г-WG (wg_video.py) = a REAL tunnel in a network
  namespace (sudo, wireguard-tools): LAN → tunnel live, whole packets at 1420, still video at MTU 1280, old Waybeam = 0.
  Test day: the WireGuard type on the SSC30KQ, /proc/net/udp, `uhwg status`.
- SSH LOGIN EVERY 6 S IN FLIGHT (real camera 2026-12-09, 2.1.0; NOT released): the cause was the Starlink dish poll
  (starlink_runtime, every 3 s through the camera's SSH): no dish at 192.168.100.1 → 5-s channel timeout → the working
  session thrown away → a new login each time. Not fc_link (FC data came through the agent). Now a dish failure keeps
  a live session; no dish seen since the flight screen opened = asked once in 30 s. e2e 11г: 60 s with the agent, ≤1 login.
- PC CHANGES NETWORK → CAMERA OFFLINE (owner 2026-12-07, after moving the PC to Starlink): the camera's uhwg knows
  only the PC's old public + LAN addresses. Owner chose «2 now, 1 later»: a rendezvous on Cloudflare (owner's own
  account, Worker; records signed by the station key, no API token) — the station publishes where it is (STUN-seen
  endpoint, IPv6, LAN), the camera reads it when its handshake is stale, both punch at once; no relay yet (option 1 =
  + relay, later). Starlink/SIM are CGNAT: direct only when punching works; the station must say so otherwise.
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
- Starlink на польотному екрані: стан і затримка в польотній панелі, дві OSD-плитки (стан, якість),
  червоний банер «ЗЛІТ ЗАБОРОНЕНО» під час оновлення/перезавантаження антени (відсотки — від антени).
  Це локальна готовність станції; фізичний ARM з пульта не блокується. Окремий майбутній епік:
  пульт у режимі джойстика → канали → камера (потребує заліза й safety-контракту). Аудит UART: «Обладнання» → «Перевірити UART» (read-only: що на кожному порту камери, чи видно RC-вхід CRSF).
- «Мапа неба» (2026-12-16): the map stands still, drone nose-up; the arrow = «Кут до носа» (dish heading − drone heading, plus = right of the nose), words under the map.
- A REAL FLIGHT THROUGH STARLINK, SOMEBODY ELSE'S SYSTEM (logs from the owner, 2026-12-29; flights of 24 and 6.5 min, fast and
  high, on the ground too). Measured from its 25 Hz datagrams drone → pilot (never repeated): outages (a second with nothing)
  34 in 24 min and 14 in 6.5 min, 6–12 % of the time, longest 7–9 s, also on the ground; the dish said «connected, signal 100,
  drop 0» all through them, so the dish's own figures do not warn. No tie to the dish's tilt or to speed, no clear 15 s
  rhythm. Between the outages: loss 11.5–14.3 % on average, in bursts (54–66 % of the seconds lose nothing), delay 25–36 ms
  usual, p90 of the seconds 196 ms (24 min flight) and 74 ms (the short one), a second's average up to 0.45 s (single packets
  up to 0.7 s in the raw log), jitter (RFC 3550) 13–14 ms usual, p99 56–69. The way up (control) had no repeats and no
  failsafe. Its video got through whole only by repeating a tenth to a fifth of the bytes. Not in the logs: glass-to-glass
  delay, picture quality, how much the link could carry. Field meanings are read from their names.
  PROFILES: `tools/virtual_camera/profiles/starlink-a.json`, `-b.json`: four numbers a second (outage, loss, delay, jitter),
  nothing of the place or the terminal; made by `tools/virtual_camera/starlink.py` from a log (a new log:
  `python -m virtual_camera.starlink <log> <profile>` in `tools/`). Virtual camera: `профіль starlink-a` plays it on top of the
  video link (a cut, a scenario, `відео втрати 5` keep working beside it). Our «Авто» on them: `video.md`.
