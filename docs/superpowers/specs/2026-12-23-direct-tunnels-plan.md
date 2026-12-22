# Прямі тунелі (крок 5): план

## Коротко для власника

**Що це.** Зараз камера з'єднується з одним комп'ютером групи («ПК групи»), а решта станцій ходять до камери через
нього. Вимкнений ПК групи = політ через інтернет неможливий ні в кого. Після кроку 5 кожна станція має власний захищений тунель
просто до камери.

**Що зміниться для вас**
- «ПК групи» більше не потрібен: ваш ПК можна вимкнути, інші літають.
- Відео йде найкоротшим шляхом, без зайвого комп'ютера посередині.
- Вилучений з групи учасник втрачає доступ до камери за хвилину-дві, якщо вона увімкнена й дрон не в польоті. Вимкнена
  камера викине його після вмикання, щойно матиме інтернет.
- Один раз на кожному ПК Windows спитає дозвіл — «Так». Нових кодів, полів і вікон немає.

**Що зникне.** Вікно сервера групи, перевірка «чи відкритий порт сервера групи», приєднання через ПК групи. Керування
групою лишається в «Акаунті».

**Що лишається.** Один пілот, явна передача керування, «забрати» після 10 с тиші. Відео тільки в пілота. Нічого в
польоті не чекає на хмару.

**Як робимо.** Спершу прямі тунелі додаються *поруч* зі старим шляхом: не вийшло напряму — станція сама йде по-старому.
Потім перевірка на дроні з двома ПК. І лише наступним релізом старе прибираємо.

**Ризики**
1. Головний: якщо і ПК, і камера стоять за «закритими» мережами без IPv6, напряму вони можуть не з'єднатися. Сьогодні
   такий ПК рятує відкритий ПК групи. Тому старий шлях прибираємо лише після перевірки ваших справжніх мереж.
2. Камера сьогодні швидко (≈3 с) відновлює зв'язок лише з ПК групи, з іншими станціями — за хвилини. Потрібна нова
   прошивка камери, без неї крок 5 вмикати не можна.
3. Хто зламає акаунт Cloudflare, зможе підсунути групі чужу станцію. Захист — двоетапний вхід (рішення 3).

**Що вирішити вам**

| № | Питання | Рекомендую |
|---|---|---|
| 1 | Тримати старий шлях запасним один реліз? | **Так** |
| 2 | Якщо на перевірці якийсь ПК не з'єднається напряму, що робити? | **Лишити старий шлях, доки не буде власного сервера**, він стане запасним для всіх. Інше: ключ TURN |
| 3 | Двоетапний вхід на Cloudflare, GitHub і пошті до релізу з прямими тунелями? | **Так, обов'язково** |
| 4 | Новий учасник отримає доступ до камери, коли вона увімкнена разом зі станцією, яка вже має доступ. Згода? | **Так**: інакше хмара сама могла б роздавати доступ до дронів |

---

Everything below is for the sessions that write the code. State read: station `da62aefd`, firmware `074af3e` (2.1.48),
2026-12-23. **[U]** = not verified; each has a test or bench line that settles it. Nothing here was run: this is a reading
of the code, plus Cloudflare's documentation fetched on 2026-12-23.

## 0. Where the notes and the code differ (the code wins)

| Note | Code |
|---|---|
| `DELIVERY_ROADMAP.md`: step 5 «needs the TURN key» | Outdated (owner, 2026-12-22): TURN is a fallback, step 5 does not wait for it |
| «The camera can already keep several stations» | True for the list (`uhwg peer`, ≤ 32). **Fast reconnect exists only for the hub**: `lost_now`, `hub_silent` and the DHCP re-ask look at the hub key. Another station is looked up only when its handshake is ≥ 150 s old, at most once in 60 s, one address per look |
| «A removed member is cut off in about a minute» | The camera asks `/v1/cam/<id>/removed` every 120 s, only with a fresh «armed=0» note. **Nobody in the product writes that list**: `setRemoved` in `camera.js` is called only by its test |
| «A camera learns of a removal at its next start» | Not after a week off: the record lapses after 7 days without a write and the answer becomes `removed: []` |
| «The camera drops a removed station by itself» | Only while a fresh note says `armed=0`. **A camera that is switched on with no station connected has no note and drops nothing** |
| «uhwg refuses peer changes while armed» | It trusts one shared note, `/tmp/uh_station`. Every station writes the same file; one that knows no telemetry writes `armed=u`, and `u` lets the change through |
| Research: «the group lives on a PC» | Members, roles and cameras are in the Worker. The PC still serves presets, SSH keys, flash trust, passwords, the flight lock and tunnel addresses |
| `uhwg` accepts up to 4 `address=` lines | Yes, but its peer routes carry no `src`. With two addresses packets may leave with the wrong one and be dropped by the other end **[U]**, proven or refuted in PR 2 |

Already right and reused: the camera's agent (`uhagent.c`) decides the pilot, the offer and the 10 s takeover by itself.
It never needed the hub, only a path from each station. It also tells every reader the names of the pilot and the
readers (`uh_pilot`, `uh_reader`).

## 1. The design in short

1. **Every station** has a tunnel end with its own key (the one it has now), listens on UDP 51847 and has one peer per
   camera. **Every camera** has one peer per station of its group.
2. **Who gives:** a station that already has access writes the full list onto the camera, on the ground, over the
   camera's own link (`camera_prepare`). **Who takes away:** a station, or the cloud. The cloud can remove a station
   from a camera and never add one (the rule already stated in `camera_pass.py`).
3. **A mailbox at the Worker** replaces «everybody polls everybody»: one request per device per tick, whatever the
   number of peers (section 9).
4. **Two steps:** first direct tunnels beside the hub, then the hub goes. The direct path uses *new* addresses. With the
   same address the camera's more specific direct peer would take the traffic even when that path is dead, and there
   would be no way back through the hub.

## 2. PRs in order

Sizes: S < 300 changed lines, M 300–700, L > 700, tests included. These are estimates.

| # | PR | Repo | Size | Needs | Visible effect alone |
|---|---|---|---|---|---|
| 1 | Worker: mailbox, removals that last | station `tools/meet_worker` | M | «cloud-backup» done with the folder | none, additive |
| 2 | Camera: every station is a first-class peer | firmware | L | «camera-ab» done with the repo | none until a station lists peers |
| 3 | Station: own tunnel end on every PC | station | L | – | one «Так» per PC |
| 4 | Bench: two real stations, one camera, no hub | station `tools/virtual_camera` | M | 2, 3 | CI only |
| 5 | Worker: group data | station `tools/meet_worker` | M | 1 | none, additive |
| 6 | Station: station list on the camera, direct path in use | station | L | 1–5 | direct tunnels on, hub as spare |
| 7 | Station: group data from the cloud | station | L | 5 | group PC off = settings still sync |
| – | **Release A, drone check with two PCs (section 8)** | | | 1–7 | |
| 8 | Hub removal | station | L, mostly deletions | release A passed; owner decision 2 | the windows go |
| – | **Release B, short drone check** | | | 8 | |
| 9 | Worker and firmware: remove what only the hub used | both | S | one release after B | none |

**Parallel:** 1, 2 and 3 touch different files. Then 4 beside 5. PR 6 before 7: both change `group_runtime.py`.
Each merges and can be released alone; prefer releasing 3 together with 6, so the one «Так» brings something.
Firmware PR 2 is tagged before the station PR that pins it, as always.

### PR 1 — Worker: mailbox, removals that last
Files: new `box.js`; `worker.js`, `camera.js`, `group.js`; tests `test_box_worker.mjs` (new, added to
`tools/test_meet_worker.py` and `automated-ota.yml`), `test_camera_worker.mjs`, `test_group_worker.mjs`;
`tools/virtual_camera/meet.py` (the stand-in learns the same call).

- `POST /v1/look/<id>`, body `{rec?, want: [ids ≤ 32]}`, authorised by the token of that id's own record (station) or
  the camera's pass. Answer: `{ip, letters: [{from, rec, at}], removed: [...]}`. In one call the device writes its own
  record, leaves it as a letter for those it wants, and reads the letters for itself.
- A box accepts letters only from ids in its owner's last `want`: a stranger or a removed station cannot fill it. At
  most 32 letters, the newest per sender, valid 1 h. A letter is written to the other box only when the record changed
  or is older than 30 min.
- One request = one Durable Object request, plus one per letter written. The limit is counted inside the device's own
  object, in memory. Today's `cam-ip` limit of 120/h **per internet address** would lock out several cameras behind one
  router.
- `removed` entries are `{wg, ssh}`, kept without the 7-day lapse until the station is a member again (≤ 200, oldest
  dropped). `group.js` writes them on every way out: `remove`, leave, group deletion, account deletion, a camera leaving
  the group, and `unstation` (one PC of an account; the action exists). The group's own `removed` gets the WireGuard key
  (today only `node` and `account`).
- `/v1/turn/<id>` also serves a signed-in member of a group, not only `TURN_HUBS`; with no TURN key it answers 501 as now.
- Old calls stay unchanged for 2.1.48 stations and older cameras; `/removed` keeps answering plain keys (the camera's
  script parses exactly that), the `{wg, ssh}` pairs go only into the new call.

### PR 2 — Camera (`uhwg`, `uhguard`, `uhnetwatch`, `uhkeys`)
May be split in two (2a = the first five points, 2b = the rest).

- **Liveness per station.** A peer whose heartbeat was flowing and stopped for 3 s is «lost»; the fast search then runs
  for it exactly as for the hub today. The rx counters of all peers come from the one `wg show` per second already made.
- **Search order for a lost station:** its last working address, its LAN addresses when it is `near()`, IPv6, then IPv4;
  every address in one pass, not one per look.
- **DHCP re-ask** when *every* station is silent and there is no gateway (today: hub silent).
- **Mailbox ticks** by state, never by the number of peers: 3 s in the first minute after a start or a loss, 10 s up to
  5 min, 30 s up to 1 h, then 60 s; 60 s while a station is connected. No answer = keep trying the known addresses.
- **Source address:** `ip route replace <peer>/32 dev wg0 src <address of the same network>`. The old 10.47 address stays
  *first* in the config, so an older firmware after a rollback still talks to the hub.
- **`uhwg apply`:** config and whole peer list in one stdin, applied at once. The previous state is kept and comes back
  by itself if the station that wrote it has no handshake within 120 s. A converted camera can so never cut itself off.
  Refused while armed. If the drone is armed inside those 120 s (over the LAN, say), the return waits for disarming.
- **Removal removes everything of that station:** the peer, its SSH key (through `uhkeys`), its agent key.
- **Removal without a pilot.** Allowed with a fresh `armed=0` and no fresh `armed=1`, and also when no station has been
  connected since the camera's start or for 10 min, unless the flight controller itself says «armed». Without this a
  camera switched on alone keeps a removed station.
- **Armed notes per station:** `/tmp/uh_station.d/<station>`. Any fresh `armed=1` wins, `u` never hides it. The old
  single file is still read. PR 2 also checks whether the agent can give the flight controller's own armed state; if so,
  that is used first **[U]**.
- `uhwg status` prints `api=2` and one line per station (handshake age, rx, address). The station recognises the
  capability by this, never by a version number.
- Tests: the firmware repo's `uhwg` tests plus the bench of PR 4 run with `--uhwg PATH`.

Dependency on «camera-ab»: its design keeps `/etc` in the part shared by both copies, so an older firmware must be able
to read what a newer one wrote. That holds: same file formats, one more `address=` line, peers unchanged.

### PR 3 — Station: own tunnel end on every PC
Files: `wireguard_hub.py` (`ELEVATED_SCRIPT`, `APPLY_SCRIPT`, member mode); new `direct_address.py` (pure) and
`direct_tunnels.py` (the peers of this station); `station_reach.py`; tests `test_wireguard_hub.py`,
`test_direct_address.py`, `test_direct_tunnels.py`, `test_station_reach.py`.

- **All script changes of step 5 are in this PR**: any change of either script gives a new `SCRIPT_VERSION`, hence one
  more «Так».
- The request file gets `self <address>` and `cam <key> <address> [endpoint]` lines. The tunnel has both addresses, always
  listens on 51847, and carries camera peers beside the hub peer.
- The new network is set as the interface's prefix. `wg syncconf` changes peers but does not add Windows routes, so
  per-peer routes would be missing.
- The firewall rule for TCP 47600 moves into `APPLY_SCRIPT`: opened while the PC is a hub, removed when it is not. PR 8
  then needs no further «Так».
- A member stops being passive: rendezvous, heartbeat, search for a silent camera and the relay return early for
  `_member()` today.
- **Two PCs behind one router** both want 51847 outside. `PortOpener.open` asks for that one port and reports a
  `holder`. New: when another PC holds it, ask for 51848 and so on, and publish the port really given.
- A changed tunnel address re-creates the Windows tunnel (seconds without a link): never while a drone is flown.

### PR 4 — Bench
`tools/virtual_camera/net_move.py`: two station namespaces with their own keys and routers, the real `uhwg`, no hub.
Scenarios in section 8. `rootfs.py`: the pinned commit moves to PR 2. That folder belongs to «camera-ab» until it is done.

### PR 5 — Worker: group data
`group.js`, `test_group_worker.mjs`. A station entry gets `v` (version), `seen` (day), `address`, `ssh`, `flash` (public lines); a
camera entry gets `wg`, `meet`, `address`, `rec` (name and type for members); the group gets `settings`
(`presets.json`, `video-presets.json`), `passwords` (per camera; readable by the server, scheme «Б», the same as the
account's copy today) and `flight` (advisory). Members read them through the existing `GET /v1/group/<id>?since=`.

### PR 6 — Station: the list on the camera, the direct path in use
`camera_prepare.py` (`_peers_step` beside `_keys_step` and `_pass_step`), `camera_pass.py`, `cloud_groups.py`,
`cloud_cameras.py`, `meet.py`, `connections_runtime.py`, `key_rotation.py`, `camera_lost.py`; the tests of each.

- `_peers_step` compares the camera's list with the group's and writes only a difference.
- «Через WireGuard» stays one connection kind in the UI with two hosts under it: direct while its handshake is fresh,
  else the hub. The video target follows (`_video_target` uses `own_address()` of the same network). In flight the host
  changes only when the present one is silent, by the rules `link_auto` has now.
- `WG_NETWORK` in `connections_runtime.py` becomes both networks.
- One line in the camera's journal and on the home screen when a new station got access: «Нова станція отримала
  доступ: …».
- «Вийти на всіх інших ПК» also takes the other PCs' WireGuard keys away (today: SSH and flash keys and passwords only).
- Direct mode is switched on by itself when the camera says `api=2` and every station of the group seen in the last 14
  days reports a version that knows it. Reason: section 7.

### PR 7 — Station: group data from the cloud
`group_runtime.py`, `group_sync.py`, `settings_sync.py`, `camera_passwords.py`, `station_ssh_key.py`, `flash_mark.py`,
`startup_*.py`. The transport changes; the merge logic (`GroupSync`, `RemovedCameras`) stays. With no internet the last
copy on this PC is used.

### PR 8 — Hub removal: what still depends on it, what replaces it

| Goes | Used today for | Replaced by |
|---|---|---|
| `group_server.py` `/v1/group/settings` | group presets | group record `settings` (PR 5, 7) |
| `/v1/me/settings`, `/v1/me/station`, `/v1/me/password` | personal settings, station name | account cloud and station entry; anything not there yet moves in PR 7 |
| `/v1/ssh-keys` | who may log in to a camera | station entry `ssh`; written by `_keys_step` as now |
| `/v1/flash` | whose flash mark is trusted | station entry `flash` |
| `/v1/camera-password`, `/rotate` | one password of a group camera | group record `passwords` |
| `/v1/cameras`, `/remove` | cameras for members | camera entry `rec` and the group's removal list |
| `/v1/flight` (45 s lock) | «Летить» and ▶ blocked | the camera's agent names the pilot; `flight` in the cloud is only a hint (section 5) |
| `/v1/camera-wg`, `/remove`, `/v1/wg/station` | tunnel addresses | computed addresses (section 3) |
| `/v1/join`, lobby 10.46.0.2, `invite_code.py` («W…» codes), `WireGuardJoin`, `CloudJoin` waiting for the hub | joining | cloud invitation code (exists) |
| `GroupReach.qml`, the group port check, `serverPing` in `FlightBar` | «is the group PC reachable» | each station's own port check in «Зв'язок»; no group window |
| `hub_probe.py` | outside check of the hub port | kept, aimed at this station's own port |
| `PeerBook`, forwarding, member mode | hub | `direct_tunnels.py` |

`station_reach.py` stays (it uses `wireguard_hub.send_from_outside`, which moves). `ServerPanel.qml` keeps members and
the code, loses the server part. `heir`/`leave_view` in `cloud_groups.py`, `FirstRunWizard`, `ConnectionCheck`,
`InstructionsPanel` and `HomePanel` lose the «ПК групи» wording. The camera is converted with `uhwg apply` at the next
preparation: hub lines out, the former hub PC becomes an ordinary peer (until then `uhwg peer add` refuses the hub's key).
**Lost for good:** old «W…» codes, the group server's local database, and presets that were never synced to the cloud. PR 8
uploads the last local copy once if the cloud has none.

## 3. Addresses

- `10.64.0.0/12`, outside today's 10.46 and 10.47 and outside Starlink's 100.64/10. Stations: 10.64.0.0/13. Cameras:
  10.72.0.0/13. Always /32 per peer.
- The address is computed from the device's public key and a counter `n` (0 normally):
  `first 19 bits of sha256("uh-addr" + key + n)`. No server, no list, works on a field without internet, and is the same
  on every PC.
- **Clashes.** Two groups never meet: a camera is in one group at most (`claimCamera`), and a station needs unique
  addresses only among its own cameras. Inside a group or for one station with several groups, the chance among 10
  cameras is about 0.009 %, among 100 about 0.9 %. The Worker sees both and gives the later one `n + 1`; its value wins
  and is applied on the ground. Offline, the station refuses the second camera's *tunnel* and keeps using it over the LAN.
- IPv6 inside the tunnel would make clashes impossible, but `uhwg`, the Windows script and the station's checks accept
  only IPv4. Not worth it.
- **[U]** A PC with a company VPN that covers 10.64/12: the tunnel may lose the route. The station then has no direct
  handshake and uses the hub (release A) or says so (release B).

**The camera's station list:** made by any station of the group that has SSH access, from the group record, at
`camera_prepare`: on the ground, disarmed, over the camera's own link. **Authorisation:** SSH key on the camera to add;
the camera's pass plus the Worker's record to remove.

## 4. Members, PCs, cameras

| Event | At once | Later |
|---|---|---|
| **New member** | approved in the cloud; their PC computes its address and peers | first time the camera is on, disarmed, together with a station that has access: list and SSH key written. Then the new PC works alone |
| **Second PC, same account** | sign-in, joins without approval (as now) | same as a new member |
| **Member removed** | cloud refuses them; every online station of the group drops them; `removed` set for every camera | camera on and disarmed: ≤ 60 s. Armed: after disarming. Then the camera password is changed, as now |
| **…and the camera is off** | recorded without a time limit | after power-on and internet, first look. In between the removed station could still connect: seconds with internet, unlimited without. The next contact with any station of the group cleans it too |
| **Camera to another group** | old group's cloud entry gone; stations of *other* accounts go to `removed`; the owner's PCs stay | the new group's stations are written at the next preparation. Its address stays unless it clashes |
| **«Втрачено»** | every station drops the camera at once (today only the hub had to); cloud entry marked lost; password rotated | on next contact the camera wipes `wg.key`, `meet.token`, config, peers, pass, as now |
| **Stock restore** | tunnel and list go with the firmware; station clears the camera's `wg`, `meet`, `address` in the cloud, others drop the peer | Uhiles again = new key, new address, normal preparation |
| **Member leaves / group deleted** | as «removed», for all their PCs / all other accounts | |

Limits, now three different ones: agent 8 stations at once, `uhwg` 32 peers, Worker 50 members × 10 PCs. When a group has
more than 32 stations, the list holds the 32 seen most recently and says so in the journal. 8 at once is enough.

## 5. One pilot, handover, observers

- **Unchanged and without a hub:** the agent holds the pilot slot, takes the offer (15 s), the accept, and the takeover
  after 10 s of the pilot's silence.
- The condition is that the other station is *already connected*. So every station that has the camera open keeps its
  tunnel alive with the 1 s heartbeat, and the camera keeps it as a live peer (PR 2). A station opened in the middle of a
  flight gets in within about 60 s in the worst case, usually at once.
- **▶ on a second PC:** today blocked by the hub's flight lock. New: the agent itself answers «pilot is …», and the
  station becomes a reader. If the agent cannot be reached, there is nobody to take the control from through it. The
  cloud's `flight` note (start, stop, refresh every 5 min, valid 10 min) fills «Летить» on the home screen of PCs with
  no tunnel yet; it never blocks ▶.
- **Observers:** status and flight-controller data, no video, no control, as today («observer mode» was rejected by the
  owner). **One video stream**, always to the pilot; at a handover `takeVideo` moves it. The camera's uplink on Starlink
  therefore does not grow with the number of stations, except the readers' data and heartbeats, which stay behind the
  controls in the queue. The size of that with 7 readers is **[U]**, measured in PR 4.

## 6. When something breaks

**No step of a flight waits for the cloud.** The cloud only helps two sides find each other *again*, beside the attempts
on known addresses.

| Case | What happens |
|---|---|
| Short loss | WireGuard has no session to lose; traffic goes on |
| Camera's address changes in flight | its next packet comes from the new address, WireGuard follows; no cloud needed unless the station is closed to it |
| Station's address changes | same, the other way: the station sends first. The camera also tries the last addresses, LAN, and its letters |
| Both change, or both closed | both send at once after the letters arrive. Target ≤ 10 s with the cloud, as the hub does today; bench in PR 4 |
| Both behind closed IPv4, no IPv6 | no direct path. Release A: through the hub. Release B: relay if a TURN key exists, otherwise a plain sentence saying why and what helps (IPv6 or an open port on either side). Later: own server |
| Same LAN | the LAN kind as now; the tunnel also takes LAN addresses first |
| Cloud down | connected stations fly on. New connections: last known addresses and LAN. Group changes wait |
| Owner's PC off | nothing for others, except that a *new* PC waits for a station with access |
| Free limit used up | same as «cloud down» until 00:00 UTC |
| Failsafe, landing | the flight controller's, unchanged |

## 7. Today's groups and cameras

- **Update to release A:** one «Так» per PC. The camera needs Uhiles with `api=2` (offered on the ground, as every
  update). At the next preparation it gets the second address and the list. Nothing to re-create, no new code to enter.

| Mix | Behaviour |
|---|---|
| New station, old camera firmware | hub path as today |
| New camera firmware, 2.1.48 stations | hub config unchanged, works as today |
| Group with a 2.1.48 PC | direct stays off for the group. Reason: `_wireguard_step` of an old station writes the config back when it differs, and the two would overwrite each other at every preparation. A PC unseen for 14 days does not count |
| Group PC still 2.1.48, members new | hub path; members' new tunnel ends keep the old hub peer |
| Release B, camera with old firmware | only the former group PC reaches it over the internet (its key and port are the same); it, or anybody on the LAN, updates the camera |
| Release B, station 2.1.48 | cannot join over the hub any more. `minVersion` in the signed update manifest (`updater_engine.updateRequired`) stops it from flying with an old set-up; the coordinator sets it at release B |

- **The way back in release A:** none needed in most cases, the hub path is still there and is used by itself. Station
  back to 2.1.48: works, asks «Так» once. Camera back to the older copy (A/B): the hub address is first in the config.
- **The way back in release B:** the previous station version plus one preparation of each camera over the LAN. That is
  why B comes only after A has flown.

## 8. Tests

### Without the drone
- **Worker** (`test_*_worker.mjs`, `test_cloud_groups.py`, `test_cloud_leave.py` over `serve_local.mjs`): letters only
  from `want`; a removal still there after a simulated 30 days; every way out of a group fills `removed`; the limit is
  per camera, not per address; two cameras with the same address get different ones.
- **`uhwg`** in the firmware repo: `apply` returns by itself, and not while armed; removal while any fresh note says armed = refused;
  `u` from a second station does not hide `armed=1`; an old config is read.
- **`virtual-camera-net`** (namespaces, real WireGuard, real `uhwg`, coturn), new scenarios with stations A and B:
  A and B connected at once; A moves, back in ≤ 10 s, B not interrupted; the camera moves, both back; A off, B not
  interrupted; two PCs behind one router; both ends Starlink-like; both closed IPv4 = honest failure without TURN, works
  with it; the rendezvous killed in the middle of traffic; packets leave with the right source address; B removed while
  armed, then disarmed; coexistence: direct path cut, hub path takes over.
- **`virtual-camera-e2e`**: `run_ours_stations` writes a real list; `run_ours_handover` with two tunnels instead of two
  LAN clients; «Втрачено», group change, stock restore clean the list. **`virtual-camera-drones`** runs the same on the
  other drone profiles (no FC, ArduPilot, old Betaflight, INAV).
- **Windows** (`windows-full-suite`, on `main` only): the text of the scripts and requests. The real tunnel service with
  two addresses is not run in CI: **[U]** until the bench.
- `test_ci_workflow.py` learns every new test file; no new CI job.

### On the drone: two PCs, no propellers, only the owner arms
PC 1 = the present group PC. PC 2 = a second account in the group. Two different networks (wired and Starlink).

1. Update both PCs: one «Так» each; the camera updates; old flight path works.
2. PC 2 gets access by itself while PC 1 and the camera are on. Time noted.
3. PC 1 **off**. PC 2: ▶, video, sticks, data. The main check of step 5.
4. Delay and losses, direct against hub, same place.
5. Both on: PC 1 flies, PC 2 watches. Offer, accept: control and video move. And back.
6. Unplug the pilot's network: PC 2 takes over after 10 s, video follows.
7. Armed: change the PC's network (wired ↔ Starlink). Seconds until video and sticks are back.
8. Armed: restart the camera's router. The same.
9. Armed: remove PC 2 from the group. It stays until disarming, then is gone in ≤ 2 min.
10. Camera off, remove PC 2, camera on: PC 2 cannot connect. Time noted.
11. Block `uh-meet` on the pilot's router in flight: nothing changes. Start with it blocked, same LAN: works.
12. Both PCs behind the same router: both connect.
13. Camera and PC 2 both on Starlink: connects over IPv6? This answers owner decision 2.
14. Load of the camera's processor with two stations and the 60 s mailbox tick, compared with 2.1.48.
15. Black box and journal of both PCs saved.

Repeat 1, 3 and 5 on the ArduPilot drone. After release B: 1, 3, 5, 7, 10.

## 9. Cloudflare's free tier

Limits read on 2026-12-23 in Cloudflare's documentation ([Workers](https://developers.cloudflare.com/workers/platform/limits/),
[Durable Objects](https://developers.cloudflare.com/durable-objects/platform/pricing/)): Workers 100,000 requests a day,
reset at 00:00 UTC, 10 ms of processor time each. Durable Objects 100,000 requests, 5 M rows read and 100,000 rows written
a day, 13,000 GB-s, 5 GB. Past a limit requests fail. The paid plan starts at $5 a month with 10 M Worker and 1 M object
requests included.

**Today's look-ups, if merely switched on for every PC** (5 PCs open around the clock, 10 cameras off): one look-up per
silent camera per minute = 72,000, plus `/v1/ip` 7,200, group 7,200, account 7,200 = **93,600 Worker requests a day**.
The other way round, cameras on and PCs asleep: 1,440 a day per camera per sleeping PC = 57,600 for 4 PCs. Too close;
hence the mailbox.

**With the mailbox** (station: 20 s while in use, 60 s idle, 2 s for up to 5 min while searching; camera: PR 2):

| 5 PCs + 10 cameras | Worker requests/day | Object requests/day |
|---|---|---|
| Ordinary: PCs 8 h, cameras 2 h | look 7,200 + 2,400, group 2,400, account 2,400 = **14,400** | 7,200 + 2,400 + 7,200 + 2,400 = **19,200** |
| All idle around the clock | 7,200 + 14,400 + 7,200 + 7,200 = **36,000** | 7,200 + 14,400 + 21,600 + 7,200 = **50,400** |
| All around the clock, PCs in use | 21,600 + 14,400 + 7,200 + 7,200 = **50,400** | 21,600 + 14,400 + 21,600 + 7,200 = **64,800** |

A group read costs 3 object requests (session, limit, group), an account read 1; read from `worker.js`, `group.js` and
`account.js`. Letters add hundreds, a 5-minute search 150 per side. Rows written stay below about 10,000: mostly the
group limit counter, one row per request. **[U]**: the GB-s figure, to be read on the dashboard after release A, and what
the daily backup of «cloud-backup» adds. The three-fold cost of a group read can go (no `limited` for a signed-in member)
if ever needed. Paid plan: not needed at this size.

TURN: Cloudflare's pages say 1,000 GB a month are free, then $0.05/GB, but its overview page reads as if that held only
together with its SFU. Not needed for this plan.

## 10. Risks

| Severity | Risk | What the plan does |
|---|---|---|
| **High** | Pairs that work today only through the open group PC lose the internet path (both closed, IPv4 only) | release A keeps the hub; bench item 13; owner decision 2 gates PR 8 |
| **High** | The camera cuts itself off by a bad list or config | `uhwg apply` returns by itself in 120 s; LAN and SSH stay; never while armed |
| **High** | A change on an armed drone through the wrong note | per-station notes, any `armed=1` wins; FC state if available |
| Medium | Reconnect with several stations slower than with one hub | PR 4 measures before PR 6 is merged; ≤ 10 s is the gate |
| Medium | Load of the camera's single core | one `wg show`, one HTTPS request a minute in flight; bench item 14 |
| Medium | Windows: two addresses, fixed port, no added routes | prefix on the interface; bench item 1 |
| Medium | Two PCs behind one router | another outside port, published; bench item 12 |
| Low | Address clash, VPN over 10.64/12 | section 3 |
| Low | Free limit used up | flights go on; section 9 |

**Security, plainly**
- **Stolen PC, not yet removed:** can do what its owner can: fly, log in to the group's cameras. After «Вийти на всіх
  інших ПК» or removal: ≤ 60 s for a camera that is on and disarmed. While it had access it had root on the camera and
  could have left something behind; only flashing the camera from scratch answers that. The same is true today.
- **Stolen account (mail and password):** the cameras' passwords and settings, and a PC of its own that the owner's
  station will write onto the cameras at the next preparation. New: a line in the camera's journal and on the home
  screen when a new station gets access (PR 6). No extra step.
- **Stolen Cloudflare account:** cannot put a key on a camera directly. It can insert a station into a group record, and
  an honest station will then write it (today: the same through the hub). It can read everything stored under scheme «Б»,
  remove stations from cameras on the ground, and stop the rendezvous. It cannot touch a flight in progress, because the
  camera refuses changes while armed. Protection: two-step sign-in before release A. Later, with signed firmware on the
  camera, a list signed by the owner's station could close it; not in step 5.
- **Stolen camera:** holds public keys and rendezvous ids of the group's stations, and can reach their tunnel ends. Every
  station drops it at «Втрачено». Better than today: no forwarding, so it no longer reaches other PCs through the hub.
- **Removed member** still knows the camera's rendezvous id and can see its internet address while the old `GET /v1/where`
  exists. PR 9 closes that call to anyone not in `want`.

## 11. Dependencies, order of start, owner decisions

- The code starts only after 2.1.48 has passed on the drone.
- PR 1 waits for «cloud-backup» to leave `tools/meet_worker`, and tells it about the new fields (`letters`, `removed`,
  group data) so that the backup holds the last two. PRs 2 and 4 wait for «camera-ab» to leave the firmware repo and
  `tools/virtual_camera`. Step 5 does **not** need two copies of the firmware on the camera; with them the way back is
  safer.
- Release A waits for owner decision 3; PR 8 for the results of release A and owner decision 2.

| # | Decision | Recommended | If not |
|---|---|---|---|
| 1 | Hub as a spare for one release | yes | one release less, no way back in the air |
| 2 | A PC that cannot connect directly | keep the hub until the own server exists, then the server is the spare | TURN key; or accept that this pair needs IPv6 or an open port |
| 3 | Two-step sign-in on Cloudflare, GitHub, mail before release A | yes | a stolen password is a way to the drones |
| 4 | A new PC waits for the camera to be on together with a station that has access | yes | the cloud could hand out access to drones |
