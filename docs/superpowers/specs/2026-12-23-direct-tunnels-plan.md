# Прямі тунелі (крок 5): план

## Коротко для власника

**Що це.** Зараз камера з'єднується з одним комп'ютером групи («ПК групи»), а решта станцій ходять до камери через
нього. Вимкнений ПК групи = політ через інтернет неможливий ні в кого. Після кроку 5 кожна станція має власний захищений тунель
просто до камери.

**Що зміниться для вас**
- «ПК групи» більше не потрібен: ваш ПК можна вимкнути, інші літають. Відео йде найкоротшим шляхом.
- **Група без ролей:** власник і учасники. «Адмін» і «Зробити адміном» зникають. Кожен учасник може з камерами групи все.
  Нових людей погоджує власник.
- **Забрати доступ** у людини або в одного ПК — одна кнопка власника. Камера сама питає хмару: щойно ввімкнулась і має
  інтернет, ще до того, як когось впустить, а далі кожні 2 хв на землі. У польоті — ніколи.
- Біля кожної камери видно: «доступ забрано ✓» або «камера ще не вмикалась».
- Один раз на кожному ПК Windows спитає дозвіл — «Так». Нових кодів і полів немає.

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
3. Хто зламає акаунт Cloudflare, зможе підсунути групі чужу станцію. Захист — двоетапний вхід до релізу.
4. Межа, яку ви прийняли: вилучена людина з дроном у руках і без інтернету доступ зберігає.

**Вирішено вами 23.12.2026.** Старий шлях лишається запасним ще один реліз. ПК, що не з'єднується напряму, ходить старим
шляхом, доки не буде власного сервера. Двоетапний вхід на Cloudflare, GitHub і пошті — до релізу з тунелями. Новий ПК отримує
доступ, коли камера ввімкнена разом зі станцією, яка вже має доступ. **Нових питань до вас немає.**

**Після тунелів.** Камера сама оновлюватиме прошивку з інтернету, коли будуть дві копії прошивки й підпис.

---

Everything below is for the sessions that write the code. State read: station `770a5b0c` (with the security fixes of
#893), firmware `074af3e` (2.1.48), 2026-12-23. **[U]** = not verified; each has a test or bench line that settles it.
Nothing here was run: this is a reading of the code, plus Cloudflare's documentation fetched on 2026-12-23.

## 0. Where the notes and the code differ (the code wins)

| Note | Code |
|---|---|
| `DELIVERY_ROADMAP.md`: step 5 «needs the TURN key» | Outdated (owner, 2026-12-22): TURN is a fallback, step 5 does not wait for it |
| «The camera can already keep several stations» | True for the list (`uhwg peer`, ≤ 32). **Fast reconnect exists only for the hub**: `lost_now`, `hub_silent` and the DHCP re-ask look at the hub key. Another station is looked up only when its handshake is ≥ 150 s old, at most once in 60 s, one address per look |
| «A removed member is cut off in about a minute» | The camera asks `/v1/cam/<id>/removed` every 120 s, only with a fresh «armed=0» note. **Nobody in the product writes that list**: `setRemoved` in `camera.js` is called only by its test |
| «A camera learns of a removal at its next start» | Not after a week off: the record lapses after 7 days without a write and the answer becomes `removed: []` |
| «The camera drops a removed station by itself» | Only while a fresh note says `armed=0`: **a camera switched on with no station connected drops nothing**. And only the tunnel peer: the SSH key stays, and the agent has no way to forget a control slot |
| «uhwg refuses peer changes while armed» | It trusts one shared note, `/tmp/uh_station`; a station that knows no telemetry can write `armed=u` over the pilot's `armed=1`. One note per station comes with 2.1.49 (station #898, firmware #84; both open when this was written) |
| – | **The agent does not know whether the drone is armed**: it passes the flight controller's data on without reading that bit |
| Research: «the group lives on a PC» | Members, roles and cameras are in the Worker. The PC still serves presets, SSH keys, flash trust, passwords, the flight lock and tunnel addresses |
| `uhwg` accepts up to 4 `address=` lines | Yes, but its peer routes carry no `src`. With two addresses packets may leave with the wrong one and be dropped by the other end **[U]**, proven or refuted in PR 2 |

Already right and reused:
- The camera's agent (`uhagent.c`) decides the pilot, the offer and the 10 s takeover by itself. It never needed the
  hub, only a path from each station. It also tells every reader the names of the pilot and the readers (`uh_pilot`, `uh_reader`).
- Since #893 a station's place in the group (`node`) is the first 10 hex of the sha256 of its WireGuard key, and the
  Worker refuses a place that is taken or does not fit the key. Step 5 uses `node` as the station's **one name**
  everywhere on the camera: peer, SSH key, control slot, note.

## 1. The design in short

1. **Every station** has a tunnel end with its own key (the one it has now), listens on UDP 51847 and has one peer per
   camera. **Every camera** has one peer per station of its group.
2. **Who gives:** a station that already has access writes the full list onto the camera, on the ground, over the
   camera's own link (`camera_prepare`). **Who takes away:** the camera itself, by asking the cloud (section 4). The cloud
   can remove a station from a camera and never add one (the rule already stated in `camera_pass.py`).
3. **No roles** (owner, 2026-12-23). A group = the owner and members. Every member may do everything with the group's
   cameras. Who is in the group is the owner's alone.
4. **A mailbox at the Worker** replaces «everybody polls everybody»: one request per device per tick, whatever the
   number of peers (section 9).
5. **Two steps:** first direct tunnels beside the hub, then the hub goes. The direct path uses *new* addresses. With the
   same address the camera's more specific direct peer would take the traffic even when that path is dead, and there
   would be no way back through the hub.

## 2. PRs in order

Sizes: S < 300 changed lines, M 300–700, L > 700, tests included. These are estimates.

| # | PR | Repo | Size | Needs | Visible effect alone |
|---|---|---|---|---|---|
| 1 | Worker: mailbox, the camera bound to its record, who has to go | station `tools/meet_worker` | M | «cloud-backup» (#892) merged | none, additive |
| 2 | Camera: every station first-class, asks the cloud before it admits | firmware | L | fixes of 2.1.49 (#84); «camera-ab» rebased or done | none until a station lists peers |
| 3 | Agent: knows «armed», forgets a station, a key of its own per start | station `src/agent` | M | #898 | none |
| 4 | Station: own tunnel end on every PC | station | L | – | one «Так» per PC |
| 5 | Bench: two real stations, one camera, no hub | station `tools/virtual_camera` | M | 2, 3, 4 | CI only |
| 6 | Worker: group without roles, group data | station `tools/meet_worker` | M | 1 | old stations stop seeing admins |
| 7 | Station: station list on the camera, direct path in use | station | L | 1–6 | direct tunnels on, hub as spare |
| 8 | Station: group without roles, «доступ забрано ✓» | station | M | 6, 7 | the owner's button and the lines per camera |
| 9 | Station: group data from the cloud | station | L | 6 | group PC off = settings still sync |
| – | **Release A, drone check with two PCs (section 8)** | | | 1–9 | |
| 10 | Hub removal | station | L, mostly deletions | release A passed on the owner's networks | the windows go |
| – | **Release B, short drone check** | | | 10 | |
| 11 | Worker and firmware: remove what only the hub used | both | S | one release after B | none |

**Parallel:** 1, 2, 3 and 4 touch different files. Then 5 beside 6. 7, 8 and 9 one after another: all change
`group_runtime.py`. **1, 2, 3, 6, 7 and 8 ship in one release:** a direct tunnel without a working removal must never reach a
user. 4 goes with them, so the one «Так» brings something. The agent (3) is built first, then firmware PR 2 is tagged with
it, then the station PR that pins the firmware.

### PR 1 — Worker: mailbox, the camera bound to its record, who has to go
Files: new `box.js`; `worker.js`, `camera.js`, `group.js`; `backup.js` of #892 (every new stored key is listed there,
or the daily copy leaves it out); tests `test_box_worker.mjs` (new, added to `tools/test_meet_worker.py` and
`automated-ota.yml`), `test_camera_worker.mjs`, `test_group_worker.mjs`; `tools/virtual_camera/meet.py` (the stand-in
learns the same call).

- **An id that proves itself.** `id = sha256("uh-meet-hub-2\n" + secret + "\n" + public key)`, first 32 hex: the hub's rule
  since 2.1.38 (`meet.hub_id_for`), now for every station and every camera. The device sends its secret and its public
  key; the Worker works the id out and refuses any other. Nobody can take a record by knowing its id, and a WireGuard key
  no longer tells where its owner is.
- **The camera makes its secret itself** and never gives it away: a file of its own, `box.token` (as built, PR 2;
  accepted 2026-12-23). `meet.token` stays untouched for the older `/v1/where` calls, where the Worker keeps the first token
  it saw for an id: a new secret there would lock the camera out of its own old record, which the hub path of release A
  still needs. `meet.token` goes together with those calls in PR 11. The second secret, the pass that a
  station makes and puts on the camera (`cloud.token`, `camera_pass.py`), is dropped: one thing less, and nothing for the
  first caller to pin.
- **The camera's entry in a group is bound to the real camera.** `camera` answers with a one-time word (10 min). The
  station writes it on the camera over the camera's own link, the camera sends it in its next look, and only then does
  the entry get the camera's id and key. An entry no camera has confirmed blocks nobody and lapses. The serial number
  and the MACs only help to recognise a camera; they no longer decide whose it is. Entries of 2.1.48 are confirmed at the
  next preparation, without a question. A confirmed camera passes to another account only when its own account lets it go, as now.
- `POST /v1/look/<id>`, body `{key, rec?, want: [ids ≤ 32], word?, have?: [nodes]}`. Answer: `{ip, letters: [{from, rec,
  at}], gone?: [nodes]}`. In one call the device writes its own record, leaves it as a letter for those it wants, and
  reads the letters for itself.
- **`gone` replaces `setRemoved()`**, which nothing calls and which kept a copy that lapsed after 7 days. The camera says
  which stations it has (`have`), the Worker compares them with the group *at that moment* and answers which are no
  longer in it. No second list, no time limit, no way out of a group that somebody forgot to report: removal of a person or
  a PC, leaving, account deletion, a camera moved to another group and a station added past the cloud are all the same
  case. `setRemoved()` and `PUT …/removed` go.
  - A camera in no group (taken out, group deleted): its own account's stations stay, the others go. The Worker
    keeps that list with the camera at the moment it leaves.
  - Group not readable, or everybody would have to go: no `gone` at all. A fault at the Worker must not empty the cameras.
  - What the camera last said (`have`, time) is kept with its entry: that is the confirmation the station shows.
- A box accepts letters only from ids in its owner's last `want`: a stranger or a removed station cannot fill it. At
  most 32 letters, the newest per sender, valid 1 h. A letter is written to the other box only when the record changed
  or is older than 30 min.
- One request = one Durable Object request, plus one per letter written, plus one group read when `have` is sent. The
  limit is counted inside the device's own object, in memory. Today's `cam-ip` limit of 120/h **per network** would lock
  out several cameras behind one router.
- `/v1/turn/<id>` also serves a signed-in member of a group, not only `TURN_HUBS`; with no TURN key it answers 501 as now.
  As built: only the accounts whose e-mail the owner names in the Worker secret `TURN_ACCOUNTS` (anybody can make an
  account and a group; the relay is paid by the owner). Empty list = no account relays. The relay itself for direct
  peers is not built yet (section 6).
- What a camera says it keeps is written into the group at once when the list only lost somebody, otherwise at most
  once a minute.
- Old calls stay for one release for 2.1.48/2.1.49 stations and older cameras.

### PR 2 — Camera (`uhwg`, `uhguard`, `uhnetwatch`, `uhkeys`, `S42uhwg`, `S50dropbear`, `S97uhagent`)
May be split in two: 2a = tunnels, 2b = access.

**2a, tunnels**
- **Liveness per station.** A peer whose heartbeat was flowing and stopped for 3 s is «lost»; the fast search then runs
  for it exactly as for the hub today. The rx counters of all peers come from the one `wg show` per second already made.
- **Search order for a lost station:** its last working address, its LAN addresses when it is `near()`, IPv6, then IPv4;
  every address in one pass, not one per look.
- **DHCP re-ask** when *every* station is silent and there is no gateway (today: hub silent).
- **Mailbox ticks** by state, never by the number of peers: 3 s in the first minute after a start or a loss, 10 s up to
  5 min, 30 s up to 1 h, then 60 s; 60 s while a station is connected. No answer = keep trying the known addresses.
- **Source address:** `ip route replace <peer>/32 dev wg0 src <address of the same network>`. The old 10.47 address stays
  *first* in the config, so an older firmware after a rollback still talks to the hub.
- **`uhwg apply`:** config, whole peer list and SSH keys in one stdin, applied at once. The previous state is kept and
  comes back by itself if the station that wrote it has no handshake within 120 s. A converted camera can so never cut
  itself off. Refused while armed. If the drone is armed inside those 120 s (over the LAN, say), the return waits for disarming.
- `uhwg status` prints `api=2` and one line per station (handshake age, rx, address). The station recognises the
  capability by this, never by a version number.

**2b, access**
- **One name per station.** `node` is the comment of its SSH key (`uh-<node>`, which `uhkeys remove` already takes), the id
  of its control slot and of its note (`/tmp/uh_station.<id>`, the contract of 2.1.49). The files keep their formats, so an
  older firmware reads them after a rollback.
- **Taking away is one act:** tunnel peer, SSH key with its open sessions, control slot (PR 3), its note, and
  `/etc/uhagent.boot` when that station wrote it. Then the camera looks again at once, so the ✓ comes in seconds. The
  camera makes a new secret (`box.token`) at the next preparation (the removed person could have read the old one), and
  the camera's password changes as now. dropbear does not tell whose session is whose, so after a removal **every** open
  SSH session is closed (the other stations log in again by themselves); on the ground only, like the removal itself.
- **At power-on the camera asks before it admits.** The question runs beside the rest of the start. Until the door opens there
  are no station peers in the tunnel, no SSH and no agent slot. The door opens at the first of:
  - the cloud answered and `gone` was carried out;
  - there is no gateway or no address: no internet to ask over (the limit the owner accepted);
  - 10 s after there is a gateway and the cloud is still silent. A closed cloud must not ground the drone;
  - **the camera restarted in flight:** at once, without asking. Two signs, either is enough: the flight controller says
    «armed» (PR 3), or the mark `/etc/uhyliant/flying`, written when the drone is armed and deleted when it is disarmed (two
    small writes a flight).
  As built, the mark and its cost (review of 2026-12-23):
  - With the mark present the camera is «not on the ground» for everything: nobody is asked about, nobody is taken
    away and no station's change (`apply`, `peer set`, a restart of the tunnel) is carried out, whatever the notes say.
    So a restart in flight and a lost pilot link change nothing on the camera.
  - A drone whose «armed» cannot be asked (video only, no flight controller on the camera's UART): the flight is «a
    pilot holds the controls» (the agent's line `fly=1` in `/tmp/uhagent.armed`). Flown by its own radio, such a drone
    has no mark: after a restart in the air the door asks the cloud (1–10 s, never more than 30 s), and only a station
    that was removed can lose its access then.
  - The mark goes when the flight controller says «disarmed», when the pilot who held the controls lets go, or 10 min
    after the last positive word (a power cut while armed leaves the mark: at the next power-on the door opens unasked
    and changes wait up to 10 min; a removed station is taken away at the first look after that).
  - The mark could not be written (full or read-only `/etc`): logged once, `uhwg status` says `flying=unsaved`, tried
    again every turn; the running camera refuses changes all the same, only a restart in that flight asks the cloud.
  - A wrong clock at power-on fails the cloud's certificate: the look is tried again every 3 s inside the door's 10 s;
    with no time server reachable the door opens after 10 s and the removal waits for the first station that logs in
    (it sets the clock).
  - An apply that changes the camera's link is kept when its writer shows up: a handshake after it, packets from it, or
    its `uhwg kept <node>` over SSH (a station that reaches the camera only through the hub: **PR 7 must call it**).
    It is taken back only on the ground; after a restart the wait starts again.
- **Then every 2 min on the ground; every 10 s until the first answer.** Never armed, never in flight.
  «On the ground» = the flight controller says «disarmed»; if it cannot be asked, no fresh note says `armed=1` or `u`. The flight
  controller's own word goes before the notes *for taking away only*; for every change made by a station any fresh
  `armed=1` still refuses. Armed while the cloud was answering: nothing is done, asked again after landing.
- Is the start slower? The agent starts late in the boot anyway, so with internet the door should be open by then **[U]**:
  bench items 16, 17 and 18. As built: SSH and the boot agent wait for the door, also on a camera whose station list was
  written by 2.1.48/2.1.49 (`uhwg peer set`); a camera with no list waits for nothing. The init scripts open the door
  themselves after 30 s, whatever the watch does.
- Tests: the firmware repo's `uhwg` tests plus the bench of PR 5 run with `--uhwg PATH`.

Dependency on «camera-ab»: its design keeps `/etc` in the part shared by both copies, so an older firmware must be able
to read what a newer one wrote. That holds: same file formats, one more `address=` line, peers unchanged.

### PR 3 — Agent (`src/agent/uhagent.c`, `camera_agent*.py`)
- **Armed state of the flight controller**, from the data the agent already carries: MSP (`MSP_STATUS_EX`, INAV's own
  message) and the MAVLink heartbeat, read by type so any drone works. Unknown is a normal answer (no FC, CRSF only). One
  line in the status and `/tmp/uhagent.armed` for `uhwg`. Which bit it is on each firmware is **[U]**: `virtual-camera-drones`.
- **Forgetting a station:** a file `gone=<node>` in `keys_dir` frees that slot at once, also slot 0, never the pilot's
  while armed. A freed key is refused at the next packet.
- **Every start signs with a key of its own.** The start's number is already in the status answer (`uh_take`), and the key
  derived from it already exists for taking the controls (`take_key`). Now everything after the first hello uses such a
  key, and the hello itself changes nothing on the camera: a request recorded before a restart is worthless after it. Cost: one
  round trip at the first contact after a camera restart. A 2.1.48 station keeps the old way for one release (the agent
  tells by the boot file).
- Tests: the agent's own (Linux, real binary), `test_camera_agent*.py`, handover, first flight after a restart.

### PR 4 — Station: own tunnel end on every PC
Files: `wireguard_hub.py` (`ELEVATED_SCRIPT`, `APPLY_SCRIPT`, member mode); new `direct_address.py` (pure) and
`direct_tunnels.py` (the peers of this station); `station_reach.py`; tests `test_wireguard_hub.py`,
`test_direct_address.py`, `test_direct_tunnels.py`, `test_station_reach.py`.

- **All script changes of step 5 are in this PR**: any change of either script gives a new `SCRIPT_VERSION`, hence one
  more «Так».
- **The rights of the tunnel's folder on Windows** (`ProgramData\FPV-Uhyliant\wireguard`), in the same script:
  links in the path are refused; ownership and all rights are set from nothing, not added to what is there; a key found in a
  folder that administrators did not make is thrown away and made anew; the script's own state goes to a folder only SYSTEM
  writes and the user reads, `request` stays the only one the user writes.
- The request file gets `self <address>` and `cam <key> <address> [endpoint]` lines. The tunnel has both addresses, always
  listens on 51847, and carries camera peers beside the hub peer.
- The new network is set as the interface's prefix. `wg syncconf` changes peers but does not add Windows routes, so
  per-peer routes would be missing.
- The firewall rule for TCP 47600 moves into `APPLY_SCRIPT`: opened while the PC is a hub, removed when it is not. PR 10
  then needs no further «Так».
- A member stops being passive: rendezvous, heartbeat, search for a silent camera and the relay return early for
  `_member()` today.
- **Two PCs behind one router** both want 51847 outside. `PortOpener.open` asks for that one port and reports a
  `holder`. New: when another PC holds it, ask for 51848 and so on, and publish the port really given.
- A changed tunnel address re-creates the Windows tunnel (seconds without a link): never while a drone is flown.

### PR 5 — Bench
`tools/virtual_camera/net_move.py`: two station namespaces with their own keys and routers, the real `uhwg`, no hub.
Scenarios in section 8. `rootfs.py`: the pinned commit moves to PR 2. That folder belongs to «camera-ab» until it is done.

### PR 6 — Worker: group without roles, group data
`group.js`, `test_group_worker.mjs`.

- **Only `owner` and member.** A stored `admin` reads as a member; old stations are told `pilot`, a word they know.
  `role` is refused. Invitation code, joining requests, removing a person or a PC, handing the group over, deleting it: the owner.
  Taking a camera out of the group: the owner or the camera's own account. When the owner leaves, the group goes to the member who has been
  in it the longest.
- **A PC that was taken off stays off.** Its key gets no place again until the owner allows it, and the next *new* PC of that
  account waits for the owner's approval once (normally an account's new PC needs none). The other PCs of the account are not touched.
- **What a member sees** (as #893 has it, with the admins gone): others' call signs and `node`; others' e-mail and `wgKey` only the
  owner, and until release B the hub's account.
- **What a station needs for a direct tunnel, and where it gets it:**

| What | From | For whom |
|---|---|---|
| The camera's key, rendezvous id, address | camera entry (`wg`, `meet`, `address`), confirmed by the camera itself | every member: enough for its own tunnel |
| Its own address | computed from its own key (section 3) | itself |
| Other stations' keys | **not needed** for its own tunnel | – |
| The list to write onto a camera: `node`, WireGuard key, SSH key, rendezvous id, address of each station | new `POST /v1/group/<id>/access {camera}` → `{ver, stations}`, no names, no e-mails | a member's station, for a camera of this group, only when it prepares it |

  Plainly: `access` does give a member the public keys of the other stations, and `node` tells whose they are. That is
  harmless now: a place cannot be taken with somebody else's key (#893), the key no longer leads to an address (PR 1), and
  a member logged in to a camera sees the same list there. It stays out of the ordinary group answer because nothing
  else needs it. Rejected: only the owner's PC writes lists (a new PC would wait for the owner), and the cloud giving
  the list to the camera (then the cloud could let somebody in).
- Station entry: `v` (version), `seen` (day), `address`, `flash` (public lines). Camera entry: `rec` (name and type for
  members). Group: `settings` (`presets.json`, `video-presets.json`), `passwords` (per camera; readable by the server, scheme
  «Б», the same as the account's copy today) and `flight` (advisory). Members read them through the existing `GET /v1/group/<id>?since=`.

**As built (additions to the text above; `group.js` and `box.js` headers are the reference):**

- `access` answers `{ver, stations, hub: {node, ssh} | null}`: the group server's PC is the hub's end on a camera, never a
  station line, so its SSH key comes apart. The `hub` action takes `ssh`, `meet`, `v` and `saw` (the password generation the
  server has *seen*; `applied` stays the one it has *reached*) and refuses a key or place that is another member's station.
- `removed` entries carry `name`, `callsign`, `gen`; `barred` entries carry `name`, `callsign` (owner's view) and keep what the
  PC was, so `allow {approve: true}` on a barred PC puts it back as it was, with nothing asked of that PC. `allow
  {approve: false}` on a waiting PC bars it. `unstation` bars only with `bar: true` (an older station's call only removes).
  `station {known: true}` only says a station again and never puts one back.
- **Which PC calls (owner 2026-12-24: old station versions are not served in a group).** A station sends
  `X-Uh-Station: <node>.<its mailbox secret>` with every group call; the cloud checks it against the `meet` that station
  said. Every read of a group, `access` and `data` need it. No header at all: 403 `update` for everything but the list of
  one's groups, making a group, leaving one and freeing the account's own camera (`release`). Joining sends it too, with
  the station's SSH key and mailbox, so the accepted PC reads the group at once. A header that does not prove a station: 403 `station` with `state`
  (`new`: its entry has no mailbox yet, it says it with `station {known: true}` and reads again: so a PC updated to
  this version is back in its group with nothing typed, on the ground; the group server's PC says it with `hub`, also
  for a group just made (`none`); `other`; `none`), or 403 `barred` with `state` for an account one of whose PCs the
  owner took off.
- A station's mailbox and SSH key, once said, change only by a call that proves that very station (the group server's
  the same). The first word of a PC of an account with a barred PC waits for the owner («Нові ПК чекають дозволу»).
- There is no `group.direct` any more: every station in a group knows the tunnels. A camera is written the tunnel way
  when its firmware has them (`uhwg status` `api=2`), the way before otherwise.
- **«Ask now».** When a station leaves a group in any way, the cloud marks the mailboxes of the group's cameras; a look
  that does not say what the camera holds is answered `ask: true` until one that does. The camera, on the ground, then
  says what it holds in its next look and is told who goes; with a station connected it looks every 10 s on the ground
  (60 s in a flight, where the mark speeds nothing up). The stations of the group help: one that sees a new removal
  (the group is read every 5 s by the group's PC and every 10 s by the others, on the ground) runs `uhwg look` on
  every camera it reaches (`camera_prepare.hurry`). The camera obeys only the cloud's answer.
- **Keys with no station's name.** A camera of a cloud group that has at least one named station key keeps only named
  ones (`uhkeys named`, at a look on the ground; the open sessions are closed once).
- **The agent knows a station's place in the group** (`node=` in its config, in a reader's key file and in the boot
  file): the camera names who goes by that place (`gone=<node>`), the agent's own id of a station is another one.
- **The camera's look** carries `have` (who has a tunnel end: stations and the group's server, by key), `keys` (whose SSH key
  it holds by name), `old` (SSH keys with no name) and `fly`. The cloud keeps it as `said` and answers `gone` only when `fly`
  is not set and somebody with a tunnel end stays: the group's server counts, so the only member PC of a two-PC group can go.
- Limits: changes are counted per account (300 an hour); reading (`access`, `GET`) is not; the owner's `remove`, `unstation`
  and `allow` are never refused.
- `said.after` is the time of the latest removal the camera's word was heard after: the station's line for a removed PC
  goes by it (`after >= removal.at`), not by the second of `at`.
- 403 `barred` says where that PC stands: `barred` (the owner took its access: it leaves by itself, and comes back by
  itself when the owner gives the access back), `held` (another PC of that account: it asks for its place by itself
  with `station`, no password), `waiting` (asked, the owner decides).
- `access` answers `ownN`, the number of the asking station's direct address, so that two stations with the same key
  number do not take one address on a camera.
- A one-time word nobody said is deleted by its alarm a minute after its ten; a mailbox nobody looked into for 30 days is
  emptied, a camera's never.

### PR 7 — Station: the list on the camera, the direct path in use
`camera_prepare.py` (`_peers_step` takes over `_keys_step` and `_pass_step`), `camera_pass.py` (mostly deleted),
`cloud_groups.py`, `cloud_cameras.py`, `meet.py`, `connections_runtime.py`, `key_rotation.py`, `camera_lost.py`; the tests of each.

- `_peers_step` compares the camera's list with `access` and writes only a difference. A PC with an old copy of
  the group can write somebody back; the camera's next look takes them off again.
- `cloud_cameras.py` puts the one-time word on the camera (PR 1).
- After every `uhwg apply` the station that wrote it confirms with `uhwg kept <its node>` over the same or the next
  SSH session (PR 2 keeps the change by a handshake or packets too, but a station behind the hub gives neither of its
  own). The hub PC's key is the hub's peer and is never listed as a direct station (one key = one WireGuard peer).
- A record may carry `"in": <port>`: the tunnel's own port on the PC when the router gave another one outside. The
  camera uses `in` for the PC's IPv6 and home addresses and `port` for the public one (PR 2, PR 4).
- «Через WireGuard» stays one connection kind in the UI with two hosts under it: direct while its handshake is fresh,
  else the hub. The video target follows (`_video_target` uses `own_address()` of the same network). In flight the host
  changes only when the present one is silent, by the rules `link_auto` has now.
- `WG_NETWORK` in `connections_runtime.py` becomes both networks.
- One line in the camera's journal and on the home screen when a new station got access: «Нова станція отримала
  доступ: …».
- «Вийти на всіх інших ПК» needs nothing of its own any more: those PCs leave the group (#893), the cameras drop them.
- Direct mode is switched on by itself when the camera says `api=2` and every station of the group seen in the last 14
  days reports a version that knows it. Reason: section 7.

**As built after review 5 (2026-12-24), replaces what differs in the review-4 text below:**

- Rule (2) has no exception: an account's key stays on the cameras that belong to that account whatever the group's
  owner does. «Забрати доступ» takes a PC's own key only; a person's own camera stays that person's and leaves the
  group with him, his account's key on it. The owner's line for such a camera says: «це камера пілота «…», ключ його
  акаунта лишається на ній».
- Rule (4): for a camera the group is whole only once the account of the camera's owner has said its account key.
- The cloud remembers as many names of an account key from before as a station keeps keys (`OLD_KEYS` in group.js,
  `key_history.KEEP`; a test compares them). The record of a PC that was taken out keeps every such name, and «Вийти
  на всіх інших ПК» marks its records like the removal of one PC: the line is never «✓» while any of them opens a camera.
- What only the owner does (decide, remove, owner, delete, code, allow, service), taking another PC or another
  person's camera out: from a PC that proved it is in the group, or right after the account's password was typed
  (10 minutes). From a PC in the group nothing is asked.
- A station's first word about itself after the update from a station before the tunnels: said by that PC itself, with
  nothing asked. Only while a PC of the same account is taken out of the group is it taken right after the password
  alone («Після оновлення цей ПК має назватися групі…»). The same for the first mailbox of the group's server.
- The group's server that said its mailbox is spoken for by that PC alone (its address, what it has applied and seen).
- The text about a lost server PC adds: its access ends only when the camera was on the network and the new group
  prepared it again.
- The table's further rows run on the camera's real scripts too: `test_camera_list_real.py`, the tests after the table.
- A member's station learns the server's addresses from the group's cloud too (the server says them there at every
  move): a server that moved while the member's program was closed is found at its start. A learned address is next in
  turn after the one in use; the tunnel is pointed at it at once only when the server was not heard yet (the program
  just started) and the station is on the ground. One missed check, a flight or an armed drone never turn the tunnel:
  the usual change after three missed checks does. The same for an address found in the rendezvous (PR 4) while flying
  (audit 2.1.48, S10; review 6).
- While a PC of an account is taken out of the group and the account has not closed its other sessions («Вийти на
  всіх інших ПК»), leaving the group and taking the account's camera out of it need a PC that proves itself or the
  password just typed, like the owner's acts. With no PC taken out nothing is asked.
- A PC taken out under the cloud of a station before the tunnels has its line in «Доступ забрано» too: «ще
  відкривається ключем вашого акаунта» until «Вийти на всіх інших ПК» was done after the update.
- A WireGuard set up by a station before the direct tunnels is set up again once (one «Так» of Windows): its scripts
  know no end of the PC's own. The rule of 2.1.52 for versions that work the same stays (`COMPATIBLE_VERSIONS`).

**As built after review 4 (2026-12-24), replaces what differs in the review-3 text below:**

- Three kinds of SSH key on a camera, four rules, no rule per event: (1) a PC's own key is there exactly while that PC
  is a station of the group or its server; (2) ONE account key per ACCOUNT in a group (kept on the member, not on a
  PC), wanted on the cameras that belong to that account; (3) an account key from before leaves a camera only once
  the camera itself says it holds the new one; (4) a key with no station's name stays until the group is whole and
  the writer's own key is on the camera, and the last login is never removed.
- Taking a PC of one's own account out removes that PC's own key only. Its line in «Доступ забрано» is never «✓»
  while the account's key that PC knows is on a camera; it names the step that ends it («Акаунт» → «Вийти на всіх
  інших ПК»; that step asks for the old and a new password, so it is not one click from the row).
- A new PC of an account that is already in the group, and a PC that was taken out, get a place only right after
  the account's password was typed on that PC (a session not older than 10 minutes).
- The group's server: never a PC that was taken out or whose access was taken away; its mailbox and SSH key change
  only by the server PC's own proven call. A server PC that lost its key store has no way back: the group is deleted
  and made anew (the screen says so).
- «Вийти на всіх інших ПК» pressed while the group's server is the account's other PC says that this PC keeps its
  access and what to do if it is lost; it never says «done» for it.
- The change of keys reaches a camera with station lists as a station list (every PC keeps its own key). A station's
  list drops a key that bears a station's or an account's name and is not wanted, also on a camera with no internet.
- The count of reads from one network refuses reads only, never a change.
- A PC that was taken out while its program is closed is cut from the server's tunnel at the server PC's next read:
  within 5 s when a station is at work there, else within a minute; the row shows «ПК групи ще не забрав…» until then.
- One table of key kinds × events is one test: `test_camera_list_real.py::test_the_table_of_keys_and_events` (the real
  cloud, the camera's real scripts, sh and BusyBox).

**As built after review 3 (2026-12-24), replaces what differs above:**

- Two SSH keys. Each PC has its OWN key (`station/pc-ssh-key`, made on that PC, never in the cloud account): a camera
  with station lists holds it under the station's name. The ACCOUNT's key (the same on every PC of an account) stays
  for cameras without lists, and as the way back into the account's own cameras: the cloud gives it to a camera of that
  account under a name of its own (`access.own`), so a PC set up anew signs in and gets in. On anybody else's camera a PC
  has its own key only. A PC of the account that another PC took out of the group: the account key it knew stops being
  a way back until it is made anew («Вийти на всіх інших ПК»).
- Logins are only added until the cloud says the group is whole (`whole`: every PC of it and its server said its own
  key) AND the writer's own named key is already on the camera; the camera drops keys with no name by the same word, and
  never its last login. So no step, and no power cut between steps, leaves the rightful owner outside.
- The person whose PC is the group's server cannot be removed, leave or delete the account while others are in the
  group (the cloud refuses with a text): the group is deleted for everybody and made anew. A camera-side rule that ends
  the server PC's access is not built.
- Reads of the group: the server's PC every 5 s only while another station is at work on its hub, else every 60 s; any
  other PC every 60 s and at once after its own click. The camera's own look is unchanged.
- One PC given back opens nothing for another: a new PC of that account waits for the owner while any PC of it is «забрано».

### PR 8 — Station: group without roles, «доступ забрано ✓»
`cloud_groups.py`, `group_runtime.py`, `ServerPanel.qml`, `AccountPanel.qml` (all text through `PlainText.qml`);
`test_cloud_groups.py`, `test_cloud_ui_qml.py`. One screenshot for the owner.

- Gone: «Зробити адміном», «Зробити пілотом», `ROLE_TEXT`, `manager`, every «власник або адмін». Stays: «Передати групу».
- The owner sees one button on a person and one on each PC: «Забрати доступ». It works at once, also while somebody
  flies: whoever is in the air keeps the camera until disarming.
- Under it, a line per camera of the group, until every one is done:

| Line | When |
|---|---|
| «доступ забрано ✓» | the camera itself said, after the removal, that it no longer has the station |
| «камера ще не вмикалась» | no word from the camera since the removal |
| «забере після посадки» | the camera is online but armed. A third line, added by this plan: the second one would be untrue then |

- While the hub exists, the same line for the group PC (`applied` of #893): «ПК групи ще не вмикався».

### PR 9 — Station: group data from the cloud
`group_runtime.py`, `group_sync.py`, `settings_sync.py`, `camera_passwords.py`, `station_ssh_key.py`, `flash_mark.py`,
`startup_*.py`. The transport changes; the merge logic (`GroupSync`, `RemovedCameras`) stays. With no internet the last
copy on this PC is used.

### PR 10 — Hub removal: what still depends on it, what replaces it

| Goes | Used today for | Replaced by |
|---|---|---|
| `group_server.py` `/v1/group/settings` | group presets | group record `settings` (PR 6, PR 9) |
| `/v1/me/settings`, `/v1/me/station`, `/v1/me/password` | personal settings, station name | account cloud and station entry; anything not there yet moves in PR 9 |
| `/v1/ssh-keys` | who may log in to a camera | `access` (PR 6), written by `_peers_step` |
| `/v1/flash` | whose flash mark is trusted | station entry `flash` |
| `/v1/camera-password`, `/rotate` | one password of a group camera | group record `passwords` |
| `/v1/cameras`, `/remove` | cameras for members | camera entry `rec` |
| `/v1/flight` (45 s lock) | «Летить» and ▶ blocked | the camera's agent names the pilot; `flight` in the cloud is only a hint (section 5) |
| `/v1/camera-wg`, `/remove`, `/v1/wg/station` | tunnel addresses | computed addresses (section 3) |
| `/v1/join`, lobby 10.46.0.2, `invite_code.py` («W…» codes), `WireGuardJoin`, `CloudJoin` waiting for the hub | joining | cloud invitation code (exists) |
| `GroupReach.qml`, the group port check, `serverPing` in `FlightBar` | «is the group PC reachable» | each station's own port check in «Зв'язок»; no group window |
| `hub_probe.py` | outside check of the hub port | kept, aimed at this station's own port |
| `PeerBook`, forwarding, member mode | hub | `direct_tunnels.py` |

`station_reach.py` stays (it uses `wireguard_hub.send_from_outside`, which moves). `ServerPanel.qml` keeps members and
the code, loses the server part. `leave_view` in `cloud_groups.py`, `FirstRunWizard`, `ConnectionCheck`,
`InstructionsPanel` and `HomePanel` lose the «ПК групи» wording; `view` in `group.js` loses the hub's account. The camera
is converted with `uhwg apply` at the next preparation: hub lines out, the former hub PC becomes an ordinary peer (until
then `uhwg peer add` refuses the hub's key).
**Lost for good:** old «W…» codes, the group server's local database, and presets that were never synced to the cloud. PR 10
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

**The camera's station list:** made by any station of the group that has SSH access, from `access` (PR 6), at
`camera_prepare`: on the ground, disarmed, over the camera's own link. **Authorisation:** SSH key on the camera to add;
to take away, the camera's own question to the Worker, signed with the camera's own secret.

## 4. Members, PCs, cameras

| Event | At once | Later |
|---|---|---|
| **New member** | approved by the owner in the cloud; their PC computes its address and peers | first time the camera is on, disarmed, together with a station that has access: list and SSH key written. Then the new PC works alone |
| **Second PC, same account** | sign-in, joins without approval (except after a PC of that account was taken off, PR 6) | same as a new member |
| **A person removed** | cloud refuses them; every online station of the group drops them | camera on and disarmed: ≤ 2 min. Armed: after disarming. Then the camera password is changed, as now |
| **One PC removed** | the same for that `node` only; the person's other PCs go on | the same |
| **…and the camera is off** | «камера ще не вмикалась», without a time limit | camera on with internet: gone **before** anybody is let in. Without internet: it opens by its old list and asks every 10 s; first answer on the ground = gone |
| **Camera to another group** | old group's cloud entry gone | next look: stations of *other* accounts go, the owner's PCs stay. The new group's are written at the next preparation. Its address stays unless it clashes |
| **«Втрачено»** | every station drops the camera at once (today only the hub had to); cloud entry marked lost; password rotated | on next contact the camera wipes `wg.key`, `meet.token`, `box.token`, config, peers, as now |
| **Stock restore** | tunnel and list go with the firmware; station clears the camera's `wg`, `meet`, `address` in the cloud, others drop the peer | Uhiles again = new key, new secret, new address, normal preparation |
| **Member leaves / group deleted** | as «removed», for all their PCs / all other accounts | |

**What removal cannot do** (accepted by the owner): somebody with the drone in hand and no internet keeps the access. The
same if they connect in the seconds before the first answer and arm: they stay until disarming. And whoever had root on
the camera could have left something behind; only flashing it from scratch answers that. Not to be proposed again: «pilots
only fly», signed passes, roles.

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
  controls in the queue. The size of that with 7 readers is **[U]**, measured in PR 5.

## 6. When something breaks

**No step of a flight waits for the cloud.** The cloud only helps two sides find each other *again*, beside the attempts
on known addresses.

| Case | What happens |
|---|---|
| Short loss | WireGuard has no session to lose; traffic goes on |
| Camera's address changes in flight | its next packet comes from the new address, WireGuard follows; no cloud needed unless the station is closed to it |
| Station's address changes | same, the other way: the station sends first. The camera also tries the last addresses, LAN, and its letters |
| Both change, or both closed | both send at once after the letters arrive. Target ≤ 10 s with the cloud, as the hub does today; bench in PR 5 |
| Both behind closed IPv4, no IPv6 | no direct path. Release A: through the hub. Release B: relay if a TURN key exists, otherwise a plain sentence saying why and what helps (IPv6 or an open port on either side). Later: own server |
| **Camera restarts in flight** | the door opens at once, the cloud is not asked (PR 2) |
| Same LAN | the LAN kind as now; the tunnel also takes LAN addresses first |
| Cloud down | connected stations fly on. A camera just switched on opens after 10 s. New connections: last known addresses and LAN. Group changes wait |
| Owner's PC off | nothing for others, except that a *new* PC waits for a station with access, and new people wait for the owner |
| Free limit used up | same as «cloud down» until 00:00 UTC |
| Failsafe, landing | the flight controller's, unchanged |

## 7. Today's groups and cameras

- **Update to release A:** one «Так» per PC. The camera needs Uhiles with `api=2` (offered on the ground, as every
  update). At the next preparation it gets the second address and the list. Nothing to re-create, no new code to enter.

| Mix | Behaviour |
|---|---|
| New station, old camera firmware | hub path as today; a removal reaches that camera as today, through the hub and the next preparation |
| New camera firmware, 2.1.48 stations | hub config unchanged, works as today |
| Group with a PC on a version before the tunnels | (owner 2026-12-24) not served: the cloud gives it no group (`update`). It goes on with the copy on its disk and with the cameras it has; nothing of the group reaches it or comes from it until it is updated, then it is back by itself |
| Group that has admins | they become members by themselves; an old station shows them as «пілот», its «Зробити адміном» is refused |
| Group PC still 2.1.48, members new | hub path; members' new tunnel ends keep the old hub peer |
| Release B, camera with old firmware | only the former group PC reaches it over the internet (its key and port are the same); it, or anybody on the LAN, updates the camera |
| Release B, station 2.1.48 | cannot join over the hub any more. `minVersion` in the signed update manifest (`updater_engine.updateRequired`) stops it from flying with an old set-up; the coordinator sets it at release B |

- **The way back in release A:** none needed in most cases, the hub path is still there and is used by itself. Station
  back to the version before: works, asks «Так» once. Camera back to the older copy (A/B): the hub address is first in the config.
- **The way back in release B:** the previous station version plus one preparation of each camera over the LAN. That is
  why B comes only after A has flown.

## 8. Tests

### Without the drone
- **Worker** (`test_*_worker.mjs`, `test_cloud_groups.py`, `test_cloud_leave.py` over `serve_local.mjs`): letters only
  from `want`; an id that does not fit secret and key is refused; an entry without the camera's word blocks nobody; every way
  out of a group ends in `gone`, also after a simulated 30 days; `gone` never empties a camera and is absent when the
  group cannot be read; one PC taken off, the person's other PC stays, the same PC with a new key waits for the
  owner; a member sees no other's e-mail or `wgKey` in the group answer; `access` only for a camera of one's own group;
  a stored admin has a member's rights; the limit is per camera, not per address; two cameras with the same address get different ones.
- **`uhwg`** in the firmware repo: `apply` returns by itself, and not while armed; a station's change while any fresh note says
  armed = refused; `u` from a second station does not hide `armed=1`; taking away clears peer, SSH key, slot and boot file;
  the door: answer, no gateway, silent cloud (10 s), the «flying» mark, and nobody gets in before; flight controller «disarmed» against
  a note that says «armed»; an old config is read.
- **Agent:** armed or not on every flight-controller kind; a forgotten slot is refused; a packet recorded before a restart
  changes nothing after it, also before any station has spoken.
- **`virtual-camera-net`** (namespaces, real WireGuard, real `uhwg`, coturn), new scenarios with stations A and B:
  A and B connected at once; A moves, back in ≤ 10 s, B not interrupted; the camera moves, both back; A off, B not
  interrupted; two PCs behind one router; both ends Starlink-like; both closed IPv4 = honest failure without TURN, works
  with it; the rendezvous killed in the middle of traffic; packets leave with the right source address; B removed while
  armed, then disarmed; B removed while the camera is off, B hammering it during the start; the camera restarted while armed;
  coexistence: direct path cut, hub path takes over.
- **`virtual-camera-e2e`**: `run_ours_stations` writes a real list; `run_ours_handover` with two tunnels instead of two
  LAN clients; «Втрачено», group change, stock restore clean the list. **`virtual-camera-drones`** runs the same on the
  other drone profiles (no FC, ArduPilot, old Betaflight, INAV).
- **Windows** (`windows-full-suite`, on `main` only): the text of the scripts and requests; the folder's rights in a scratch
  folder as an ordinary user (made beforehand, link in the path). The real tunnel service with two addresses is not run in
  CI: **[U]** until the bench.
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
9. Armed: take PC 2 off the group. It stays until disarming («забере після посадки»), then is gone in ≤ 2 min: ✓.
10. Camera off, take PC 2 off: «камера ще не вмикалась». Camera on with PC 2 trying all the time: it never gets in, ✓. Time noted.
11. Block `uh-meet` on the pilot's router in flight: nothing changes. Start with it blocked, same LAN: works.
12. Both PCs behind the same router: both connect.
13. Camera and PC 2 both on Starlink: connects over IPv6? Together with the wired pair this decides whether PR 10 may start.
14. Load of the camera's processor with two stations and the 60 s mailbox tick, compared with 2.1.48.
15. Let PC 2 back in: approval by the owner, then as item 2. Black box and journal of both PCs saved.
16. Armed: power the **camera** off and on. Seconds to video and sticks, against 2.1.48: not slower.
17. Time from power-on to «▶ possible»: with internet, with the router's internet off, without a router; against 2.1.48.
18. The door, measured on the camera (`logread`, the lines of `uhwg`): seconds from power-on until SSH answers and until
    the agent answers, in four cases, each against 2.1.49 on the same camera. Expected: with internet 1–3 s after the
    network is up; the cloud blocked on the router: 10 s; no route at all (cable straight into the PC): 5 s; restarted
    armed: at once. Never more than 30 s. Also: the camera's clock at power-on (a wrong clock fails the cloud's
    certificate, which must end as «the cloud is silent», 10 s).
19. Armed (no propellers): `uhwg status` says `flying=yes`; restart the camera: nobody is asked (`logread`), every
    station is back; disarm: the mark is gone within 3 s and the next look is in ≤ 2 min.
20. A camera with no flight controller on its UART, controls held from the station: the same as 19 with «hold the
    controls / let go» in place of arm / disarm.
21. Two PCs behind one router, both with a tunnel: the second one's record shows another outside port; the camera at
    home reaches both.
22. A PC with a company or VPN network inside 10.0.0.0/8: «Зв’язок» says so in one sentence.

Repeat 1, 3 and 5 on the ArduPilot drone. After release B: 1, 3, 5, 7, 10, 16.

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

**With the mailbox** (station: 20 s while in use, 60 s idle, 2 s for up to 5 min while searching; camera: PR 2). «Who has
to go» travels in the camera's ordinary look, so it costs no Worker request, only one group read every 2 min on the ground:

| 5 PCs + 10 cameras | Worker requests/day | Object requests/day |
|---|---|---|
| Ordinary: PCs 8 h, cameras 2 h | look 7,200 + 2,400, group 2,400, account 2,400 = **14,400** | 7,200 + 2,400 + 600 + 7,200 + 2,400 = **19,800** |
| All idle around the clock | 7,200 + 14,400 + 7,200 + 7,200 = **36,000** | 7,200 + 14,400 + 7,200 + 21,600 + 7,200 = **57,600** |
| All around the clock, PCs in use | 21,600 + 14,400 + 7,200 + 7,200 = **50,400** | 21,600 + 14,400 + 7,200 + 21,600 + 7,200 = **72,000** |

A group read by a station costs 3 object requests (session, limit, group), an account read 1; read from `worker.js`,
`group.js` and `account.js` before #893 and to be counted again in PR 1. Letters add hundreds, a 5-minute search 150 per
side, `access` one call per preparation. Rows written stay below about 10,000: mostly the group limit counter, one row per
request. **[U]**: the GB-s figure, to be read on the dashboard after release A, and what the daily backup of #892 adds. The
three-fold cost of a group read can go (no `limited` for a signed-in member) if ever needed. Paid plan: not needed at this size.

**After review 3:** the reads of a group are counted in memory, not in a stored counter; the paces are those of «As built
after review 3» (PR 7). 5 PCs around the clock then read the group 4 × 1,440 + 1,440 (server PC, nobody at work on its hub)
= 7,200 times a day instead of about 52,000; with a station at work on the hub all day the server PC alone adds up to
17,280. When the daily limit is hit, group reads fail until 00:00 UTC: a flight in progress goes on (tunnel, video and
controls need no cloud); finding a camera again after its address changed needs the mailbox (`/v1/look`, `/v1/where`),
which fails with it; removals wait.

TURN: Cloudflare's pages say 1,000 GB a month are free, then $0.05/GB, but its overview page reads as if that held only
together with its SFU. Not needed for this plan.

## 10. Risks

| Severity | Risk | What the plan does |
|---|---|---|
| **High** | Pairs that work today only through the open group PC lose the internet path (both closed, IPv4 only) | release A keeps the hub; bench item 13; the owner's decision: the hub stays until the own server for a PC that cannot connect |
| **High** | The camera cuts itself off by a bad list or config | `uhwg apply` returns by itself in 120 s; LAN stays; never while armed; `gone` never empties the list |
| **High** | The door at power-on keeps the pilot out after a restart **in flight** | two independent signs open it at once; 10 s at the very worst; bench item 16 is a gate for release A |
| **High** | A change on an armed drone through the wrong note | per-station notes, any `armed=1` wins for changes; the flight controller's own word for removal |
| Medium | Reconnect with several stations slower than with one hub | PR 5 measures before PR 7 is merged; ≤ 10 s is the gate |
| Medium | Load of the camera's single core | one `wg show`, one HTTPS request a minute in flight; bench item 14 |
| Medium | Windows: two addresses, fixed port, no added routes | prefix on the interface; bench item 1 |
| Medium | Two PCs behind one router | another outside port, published; bench item 12 |
| Low | Address clash, VPN over 10.64/12 | section 3 |
| Low | Free limit used up | flights go on; section 9 |

**Security, plainly**
- **Stolen PC, not yet removed:** can do what its owner can: fly, log in to the group's cameras. After «Забрати доступ» or
  «Вийти на всіх інших ПК»: ≤ 2 min for a camera that is on and disarmed, before anybody is let in for one that was off. While
  it had access it had root on the camera and could have left something behind. The same is true today.
- **Any member** has root on the group's cameras (owner's decision, 2026-12-23), so a member can also lie in the
  camera's name: hide a station or take the camera into a group of their own. Removal protects against somebody who *was* a
  member, not against one who still is.
- **Stolen account (mail and password):** the cameras' passwords and settings, and a PC of its own that a
  station of the group will write onto the cameras at the next preparation. New: a line in the camera's journal and on the home
  screen when a new station gets access (PR 7). No extra step.
- **Stolen Cloudflare account:** cannot put a key on a camera directly. It can insert a station into a group record, and
  an honest station will then write it (today: the same through the hub). It can read everything stored under scheme «Б»,
  take stations off cameras on the ground (never the last one), and stop the rendezvous. It cannot touch a flight in progress, because
  the camera refuses changes while armed. Protection: two-step sign-in before release A.
- **Stolen camera:** holds public keys and rendezvous ids of the group's stations, and can reach their tunnel ends. Every
  station drops it at «Втрачено». Better than today: no forwarding, so it no longer reaches other PCs through the hub.
- **Removed member:** the camera's id they know leads to its internet address while the old `GET /v1/where` exists. The
  id made from the camera's key stays the same after a new secret (it changes only with a new key), so this holds until
  PR 11 closes that call, not «until the next preparation».

## 11. Dependencies, order of start, owner decisions

- **Start:** the owner allowed the code to start beside the fixes of 2.1.49, not after them (2026-12-23); none of it goes
  into 2.1.49.
- PR 1 waits for #892 («cloud-backup»): its Durable Object migration is v5, step 5 adds no class. PR 2 waits for firmware
  #84, PR 3 for #898. PRs 2 and 5 share the firmware repo and `tools/virtual_camera` with «camera-ab» (#894, firmware #85): the
  coordinator says who goes first. Step 5 does **not** need two copies of the firmware on the camera; with them the way
  back is safer.
- Release A waits for the two-step sign-in; PR 10 for the results of release A.

| # | Decided by the owner, 2026-12-23 | Where |
|---|---|---|
| 1 | The hub stays as a spare for one release | release A, PR 10 |
| 2 | A PC that cannot connect directly keeps the hub until the own server exists | PR 10 does not start before that is known (bench item 13) |
| 3 | Two-step sign-in on Cloudflare, GitHub, mail before release A | gate of release A |
| 4 | A new PC gets access when the camera is on together with a station that has it | PR 7 |
| 5 | No roles; one button of the owner for a person or one PC; the camera asks the cloud before it admits anyone | PR 1, 2, 3, 6, 8 |

**From the audit of 2.1.48, built here:** the camera's cloud record bound to the real camera — PR 1 (Worker), PR 2 (secret,
word), PR 7 (station); removal that really reaches the camera (`setRemoved()`) — PR 1, PR 2; requests recorded before a restart — PR 3;
the tunnel folder's rights on Windows — PR 4; a member that cannot find a hub whose address changed — PR 4 and the mailbox.

**Chosen in this plan, not asked:** only the owner approves new people (the admins who could are gone); the third line «забере
після посадки»; a camera opens after 10 s of a silent cloud; after a PC was taken off, that account's next new PC needs one approval.

**After the tunnels, not here:** the camera updates itself from the internet, once there are two firmware copies and signed
firmware: background download into the spare copy, switched at the next power-on, never armed, never ahead of the station's version.
