# Remote operations: agreed concept

This records decisions agreed with the product owner, so later work builds on them.
"Done" marks what is in the station today; everything else is planned.

**ZeroTier removed (owner, 2026-12-08):** the station has no ZeroTier any more. Groups are WireGuard only (the group
PC is the hub; members and Uhiles cameras are its clients); every ZeroTier part below is history, kept for the
reasons behind later decisions.

## Hardware path
- OpenIPC camera (mainly SigmaStar SSC30KQ; other models possible).
- The flight controller is wired to the camera (MAVLink or CRSF/MSP, chosen automatically or by the
  technician from the camera's settings preset). There is no ELRS receiver on the drone.
- Starlink Mini on the drone is the main link. The station may also be on Starlink; the station's
  Starlink is not managed by the app.
- All processing (telemetry parsing, map, wind) runs on the PC, not on the camera.

## Accounts and access
- A local account on the station (name and password) works without internet or a server. It moves
  to another PC as a password-encrypted file; later it can be linked to the cloud with the same identity.
- **All participants have equal rights to a camera.** Whoever first adds a camera shares it with other
  accounts; everyone with access can share it further, archive and restore it. There are no roles.
- Archive: anyone with access can archive and restore. Not while someone is flying the camera.
  Who archived or restored and when is logged. An archived camera fully loses access to the server.
  *Done locally:* archive, restore, delete only from the archive (with confirmation), kept in backups.
- «Втрачено» (owner, 2026-12-05): one press with a confirmation in the camera's menu on the flight bar. The
  controls over IP stop, the last point (MGRS) is noted, the camera goes to the archive with «втрачено», who,
  which PC and when (the group sees it), it is taken out of the group’s network and its video port
  stops being listened to (the router is not touched); the station never logs into it again. Taking it back asks first and advises reflashing; it gets a
  new password. A lost camera that answers again is shown in «Пристрої» as a warning.
- Every camera has its own password set by the station (Windows Credential Manager, the 🔒 part of copies,
  an encrypted copy made by itself when a password changes). Group cameras keep theirs until sharing passwords
  in the group is decided.
- The camera forgets the operator at power-off (owner, 2026-12-05): only its ZeroTier identity and network and
  its own password stay; the station's address for the video and ZeroTier's memory of the other side are gone
  after every power-off, and the station writes the address again through ZeroTier after each connection. The
  group server's ZeroTier address stays in the network ID: a group server on a rented server (later) removes it.
- «Підготовка камери» (owner, 2026-12-05): right after flashing (any way) the station prepares the camera by
  itself — its own password, our agent's program, the guard and «forget at power-off» — checks them and puts the
  camera on the home screen. Official OpenIPC stays; cameras flashed elsewhere are prepared the same way when the
  station finds them; a reflashed camera is prepared again.

## Connections
- Names and order (owner, 2026-12-04, option 3 after the R2 Defense «routes»; no automatic choice): «Локальна
  мережа» → «Адреса камери» (the camera's own internet address, IPv6/Starlink) → «Адреса станції» (the PC's
  white address, the camera sends to it) → «Через ZeroTier» (works almost always, a bit slower); each with a
  tooltip saying when it works.
- Before flying, the pilot picks a connection type on the camera card; "Fly" lights up only for a
  type that is reachable right now. *Done:* Local, Static IP/DDNS, ZeroTier, Starlink IPv6 with live
  status probed every 5 s; the video uses the chosen address.
- **Static IP** = the pilot's public ("white") IPv4 from the provider. Starlink gives the drone a shared
  CGNAT IPv4, so the station cannot reach the camera over IPv4; instead the camera sends RTP video to
  the pilot's address. *Done (station):* each camera gets its own UDP port (5600, 5602, ...); the card
  shows "waiting for camera" / "camera sends" from incoming packets; the ports are freed for the player
  while flying; "Bind to this network" finds the public address, detects a grey (CGNAT) address and
  forwards the port on the router via UPnP (or says which port to forward manually); the player opens
  the stream through a local SDP file (RTP payload type 97 for H.265, 96 for H.264).
  *Done (camera):* as soon as the camera answers on the station's local network and the address is known,
  the station configures the camera itself over SSH (majestic `outgoing.server`/`outgoing.enabled`, reload),
  reads its codec, remembers that it is configured and re-applies it when the address or port changes.
  Login tries the session password, then the OpenIPC factory password, and asks only if both fail.
  The camera's SSH host key is remembered on first use; a different key later is refused. The RTP payload
  type is learnt from the packets that arrive. Tapping "Static IP" on a card without an address binds
  the network automatically.
- Cloud = **ZeroTier** (ready-made service instead of an own server). One ZeroTier network per camera:
  sharing = authorizing a PC in that network, revoking = deauthorizing it, archive = deauthorizing
  the camera. Addresses never need syncing: a camera's address follows from the network and node IDs
  (RFC4193). *Done:* local ZeroTier service status, the PC's node ID, joining the camera's network,
  direct/relayed path and latency on the card.
  - Equal rights with ZeroTier: everyone who shares a camera needs permission to manage its network
    (a shared controller account/organization, or a self-hosted controller such as ztnet). To decide.
- Reading the camera instead of typing (*done*): whenever a camera is reachable (local network or ZeroTier)
  the station reads over SSH, with read-only commands, its ZeroTier node and network IDs, its public IPv6,
  firmware variant/version, flash size and free space. ZeroTier IDs fill in by themselves unless a person
  entered other values; the Starlink IPv6 is taken only when the camera is seen through ZeroTier (in the
  field, so the address is Starlink's). Read at once when the camera appears and then every 5 seconds over one
  SSH session that stays open; never in flight (the session is closed before the flight); a failed login is
  retried after a minute.
- Camera firmware: official OpenIPC plus selected add-ons installed during or after flashing:
  ZeroTier, a flight-controller bridge (raw bytes to/from the network), settings sync, watchdog.
  The station checks over SSH whether an add-on fits (firmware variant, flash size, free space).

## Flight control over Starlink
- Control is taken automatically and never taken away by the station; the flight controller has its
  own failsafe for link loss.

## Starlink dish readings and the sky map (owner, 2026-12-02)
- The Starlink panel shows everything the dish reports over its local API, read-only, «—» for what it
  does not report: link (signal above noise / weak / weak for long, latency, ↓/↑, loss, sky blocked),
  the dish's GPS (valid, satellites; coordinates, accuracy and altitude only while Starlink gives the
  position), where the dish looks (azimuth, elevation), the software update (state, progress, reboot,
  version). OSD tile «Starlink: сигнал і GPS антени» (off by default).
- The sky map from the dish (dish_get_obstruction_map, asked every 30 s and when the panel opens):
  centre = straight up, circle edge = horizon; blue clear, yellow weaker, red blocked, empty not seen yet.
- The dish's angle to the drone's nose (owner, 2026-12-02): found by the station in level flight (≥ 5 m/s,
  roll/pitch ≤ 25°) from the dish's azimuth against the GPS direction of travel (the flight controller's
  heading only without GPS speed: the drone may have no compass, which is the main reason for this angle), ~40 agreeing readings; kept per camera; a typed angle wins until «Визначати автоматично».
  The map arrow takes the flight controller's heading only once it matches the GPS direction of travel
  (≥ 80 % of the last readings within 25°, owner's option 1), else the dish's heading, the unchecked
  flight-controller heading only as the last resort.
  It turns the sky map so the nose is up (drone silhouette, «ніс/хвіст/ліво/право») and gives the map
  arrow a heading from the dish when the flight controller gives none. Assumes the sky map is in the
  dish's own frame and the dish's azimuth turns with the drone — to verify on the owner's dish.
- The dish's own attitude (owner, 2026-12-02; newer firmware: ned2dish_quaternion 1049, alignment_stats
  1027): azimuth, pitch, roll, tilt and how sure the dish is, in the panel. The heading for the map
  arrow comes from it (only while the dish is sure), else from the older boresight azimuth. The protos do
  not say which way the quaternion turns: both readings are learned in flight and the one that follows
  the drone is kept with the angle. Without the flight controller's roll/pitch, «level flight» uses the
  dish's. The sky map turns by the drone's heading when the dish says it is north-up (frame 1), else by
  the mount angle.
- Not taken over from other Starlink programs: switching the dish's GPS and sending MAVLink out (owner's choice).
- Field numbers follow the public SpaceX.API.Device protos; not yet verified on the owner's dish.

## Starlink updates and the local take-off ban (owner decision, 2026-11-30)

The station reads the dish's software-update status (`software_update_stats`: state, progress,
requires-reboot, `swupdate_reboot_ready`) together with the dish's own state and uptime.

- While the dish updates, the flight bar shows «Оновлення Starlink NN%» (the percentage comes from
  the dish; nothing is invented if the dish reports none) and a red banner «ЗЛІТ ЗАБОРОНЕНО: …».
- When the dish says a reboot is required, or the update is faulted, the same red ban stays, even
  while the dish is offline during the reboot.
- A dish that boots or reports a very young uptime, or whose software version changed, is treated
  as updating/rebooting; the ban clears by itself after 60 seconds of a stable connected state.
- Two Starlink OSD tiles (off by default, enabled in OSD settings and kept in presets): state with
  latency, and quality (obstruction, loss, downlink/uplink). During an update the state tile shows
  the update instead.
- This is a local advisory and a station-readiness block. The project has no RC transmitter path, so
  the station cannot physically prevent arming from the pilot's radio; the ban means «the station
  says not ready» and is visible to the pilot. A real RC-channel lock, and a controller-as-joystick
  control path to the camera, is a separate future safety epic with explicit hardware, failsafe and
  flight-test requirements; it is not implemented and must not be added inside this status feature.

## Link-loss diagnosis (agreed 2026-11-28)

The pilot must see at once where the chain camera → Starlink → internet → pilot's PC → decoder broke,
in plain words, and the station fixes what it can by itself.
1. Stream analysis on the PC: packets arriving, loss, jitter, bitrate, packets without frames.
2. Internet check on the pilot's PC.
3. Starlink dish data: outage causes, obstruction map, position and heading (also for the map).
4. Camera health from a firmware helper: CPU temperature and load, video service, real bitrate.
5. Video vs telemetry: video gone but telemetry alive means the camera, not the network.
   Done with the flight controller read through the camera: when the video is gone but its data
   still comes through the camera, the banner says "Зв’язок з камерою є (дані польотника надходять),
   але відео немає" instead of blaming the link.
6. The banner names the cause ("Пропав інтернет на ПК пілота", "Starlink: перешкода в небі", ...).
7. Automatic bitrate reduction on a weak link: **a separate video-stream preset** the pilot chooses,
   not always on.
8. Flight black box: every flight writes its own log with all details into **a separate folder**
   (its own setting, like the DVR folder); a short summary after landing.
   Done: `<black box folder>/<date_time camera>/` holds `flight.json` (camera, link), `seconds.jsonl`
   (video, link, Starlink, flight controller, preset every second), `events.jsonl`, `summary.json`
   and `Підсумок.txt`; after a flight of 20 s or more the pilot sees the summary. Up to 2 GB of flights (`flight_keep.py`).
   "Журнал польотів" in the home menu lists every flight newest first, grouped by day (сьогодні,
   вчора, date), with duration and dropouts at a glance; a click shows its summary and events.
9. A 20-second link test in Preflight before take-off.
   Done: starts by itself when Preflight opens; checks once a second whether the camera answers and
   how fast, and on the flight screen also frames, dropouts and packet loss; then says "можна
   летіти" / "зверніть увагу" / "краще не летіти" with advice (e.g. the "Авто" preset).
Order: 1+2+6, then 3, then 4+5 with telemetry forwarding, then 8+9, then 7 on real hardware.
Picture after a dropout: majestic has no documented "send a keyframe now" request (its endpoints
list and wiki name none; SIGUSR1 is reserved), so the station relies on short keyframe intervals in
its presets (0.5 s up to 2 Mbit/s, 1 s above): the picture returns within ~0.5–1 s after the link.
To try on a camera: whether an IDR request exists in the installed build.

## Video presets, streams and controls (agreed 2026-11-28)
- Flight menu holds only what is needed in the air; every other setting lives in the home menu.
- The pilot sees the stream itself: codec, size, frame rate, real bitrate, loss, how often a full
  frame comes, and what the camera is set to.
- Video presets belong to each camera and change the camera's own settings, in flight too.
- Bitrate is controlled per stream: by presets and by a quick change on the flight bar.
- «Авто» is a mode of its own, not a choice among the presets (owner, 2026-12-03): for each camera the
  station moves the bitrate (small steps), the frames and the full-frame interval by itself within the
  pilot's limits (highest/lowest bitrate, most/fewest frames, the ping to the drone as on the bar,
  reaction slow/normal/fast), the same limits for all cameras; the picture size and the codec never
  change in it. A bad link: the bitrate down first, then the frames; a good link: the frames back first,
  then the bitrate. The presets window shows «AUTO» (sliders) and «ЗАРАЗ» (each camera: mode, what it
  is set to, why, what comes in). With the camera agent (P0.12) «Авто» also gets FEC and packet repeat
  («weak link modes»): RTSP from majestic has neither. No AV1: the SSC30KQ encodes H.264/H.265 only.
  «Захист від втрат» (owner, 2026-12-05): spare packets per frame from the camera agent, inside the
  preset's bitrate (never on top of it), none while nothing is lost; per preset Авто (only scattered losses,
  default) / Увімкнено / Вимкнено; nothing re-requested, no queue, a packet waits ≤15 ms. Every control
  frame goes twice, 5 ms apart.
- Presets and «Авто» live ON THE CAMERA (owner, 2026-12-09, roadmap items 5 and 6; answers «1 А, 2 Б, 3 А»):
  the station gives the camera's agent the table (nine presets + «Авто»'s limits, kept in /etc/uhpresets.conf)
  and then only the preset's NUMBER, in every status request (2×/s). «Авто» runs in the agent once a second on
  the station's figures (losses, uneven arrival, ping), sent in the same requests. No request for 1.5 s:
  «Авто» goes to its lowest bitrate at once and climbs back the usual way (1 А); a preset chosen by hand is
  lowered the same way and comes back at once when the station is heard (2 Б). The FEC share comes out of the
  bitrate on the camera. An agent without presets takes none; the station replaces it on the ground (3 А).
- PC keyboard: key 1 turns on "Auto"; keys 2…0 switch the camera presets, 2 is the weakest link,
  up to 0. Choosing a preset by hand turns Auto off.
- A controller channel swaps the streams (main ↔ additional).
- The presets are built by the station (owner's choice, 2026-11-28): for each of nine bitrates the
  largest picture that still gets enough data per pixel to stay free of blocks, never below 30 fps
  and 60 fps as soon as the bitrate carries it; an even (CBR) stream; a short full-frame interval on
  weak links. The pilot may edit any preset and rebuild them all.
- Starlink on the drone carried at most ~6 Mbit/s in the owner's tests and works reliably up to
  ~2.5 Mbit/s: the ladder runs 0.5–6 Mbit/s with most steps at or below 2.5.
- A stream that is not shown is paused so it spends no bitrate.
- Windows: at the start of a flight only the main stream is shown. Layouts are switched by the
  pilot (flight bar, keys, click on the small window); the small window is dragged to a corner and
  resized by the pilot. The station never moves or arranges windows by itself. No second controller
  switch for layouts; the existing one swaps the streams.
- Additional windows (agreed 2026-11-28): a left side panel of the flight screen holds one icon per
  additional stream (a click opens its window, another closes it and stops the stream) and a layouts
  button. Up to three windows. On a window, small buttons appear while the mouse is over it: swap
  with the main video, full screen, to another display (only when one is connected), close; the
  window is moved by dragging and resized from its bottom-left corner; a click on its picture swaps
  it with the main video. Layout presets: "only the main video", "as last time", and arrangements
  the pilot saved; nothing opens unless the pilot presses it.
  Windows over the main video never lie over each other: a dropped or enlarged window stops next to
  its neighbour, shrinks if it must, or stays where it was.
- Delay target: at most 150 ms from the camera to the pilot's screen. A small smoothing buffer on
  the PC is allowed inside that budget.
- Additional camera (thermal) on the camera's USB through UVC or a capture card: first tried on the
  official OpenIPC firmware, without a custom build. Picture-in-picture made on the camera to save
  bitrate comes after the separate stream works.
- Side panel without captions (agreed 2026-11-28): video streams at the top (only those present),
  sound, map and layouts at the bottom; square tiles with an icon of the source (camera,
  USB, thermal, map, sound) and its number (1 is the main video); the window of a stream carries
  the same icon and number. The name, what a click does and the settings (⚙ in the corner under the
  mouse, or the right button) appear under the mouse.
- Streams appear by themselves (agreed 2026-11-28): every 15 s, also in flight, the station asks the
  camera over SSH whether its second stream (video1) is on and whether a USB video device is
  plugged in; present streams show up on the side panel, gone ones disappear (their settings stay).
- USB video is encoded by the camera itself (majestic `usbcam.codec: transcode`, RTSP `/stream=3`).
  Only firmware with the `usbcam` keys can do it (per the OpenIPC wiki: Goke gk7205v200/v500 OTG
  builds); there the station switches it on by itself while the drone is not armed (it restarts the
  camera's video for a moment). On other cameras the hardware panel says why there is no USB stream.
  Still to verify on hardware: the RTSP path and the bitrate control of the USB stream.
- Sound from the camera's microphone: majestic Lite/Ultimate only (the FPV build has no audio).
  The station plays `/audio.alaw` (64 kbit/s at 8 kHz; falls back to `/audio.pcm`) with at most
  ~120 ms buffered, mutes with M or the "Звук" tile (a muted sound is not fetched, no bitrate), and
  sets the camera's microphone (on/off, sensitivity, 8/16/48 kHz) from the sound panel.

- One preset list for all the camera's streams (owner, 2026-12-03): the «Пресети відео» window has no
  stream tabs (Кам 1 / Кам 2); it only sets the presets and the limits of «Авто», both shared. The pilot
  picks a preset for each camera on the flight bar beside its number. The thermal camera (USB capture
  card) takes a preset as it is when the card gives its size and frames; a bigger size than the card gives
  becomes the largest it does give (owner, 2026-12-03: the real size, not the preset's), frames up to the
  preset's; a preset over 3 Mbit/s is greyed in its menu with an orange ⚠ and a hint why.

- Zoom (owner, 2026-12-03): the mouse wheel zooms the video window under the mouse, towards the point
  under the cursor (1…8×, the station's screen only: the camera, the OSD and the recording are not
  changed); a «3,1× ✕» mark under the picture goes back to the whole picture. The IR-cut filter
  («шторка») of the camera: to be agreed (a stuck filter gives a black-and-white picture).

- Streams from other sources (deferred, 2026-11-28): later features may need other RTSP streams or
  streams from third-party services; the side panel and the stream list stay open for that. The
  proposal ("+" tile, a link, checked automatically, shown only while reachable) is kept in
  DELIVERY_ROADMAP.md, P2.6.

## Flight controller through the camera (agreed 2026-11-28)
- Found by the station itself while the drone is not armed: it lists the camera's serial ports (not
  the console), tries 115200/57600/230400/460800/921600/420000 for about a second each and names the
  protocol only from packets with a correct checksum: MAVLink (sent by itself; HEARTBEAT tells
  ArduPilot/PX4), MSP (answers one "which flight controller?" question: Betaflight/INAV/ArduPilot),
  CRSF. Remembered per camera; port/speed/protocol can be set by hand ("Авто" by default) in
  "Обладнання".
- Brought over the station's own SSH session to the camera (encrypted, the station's networks only):
  nothing is installed on the camera and no port is opened there (mavfwd's command input, which runs
  text as root, is never used). MAVLink goes to the station's MAVLink reader on UDP 127.0.0.1:14550,
  MSP (polled with read-only requests) and CRSF to their readers; the telemetry source switches to it.
- To verify on hardware: busybox stty/timeout/od on the camera, which UART the flight controller is on.
- UART audit (owner request, 2026-11-30): "Обладнання" → «Перевірити UART» gives a read-only report of
  every camera serial port: camera model/architecture/memory, then for each port what answers —
  MAVLink, MSP (Betaflight/INAV) or CRSF — and a verdict whether a separate RC input is visible.
  It pauses the flight-controller stream for a few seconds, never runs while armed, sends no RC
  frames (only the same short MSP "which controller are you?" question as normal detection) and
  never touches the camera console port. This report is the prerequisite for any future
  controller-as-joystick control path: with two UARTs one is telemetry/OSD and the other must be the
  CRSF RC input; failsafe stays entirely on the flight controller (no CRSF frames → its own failsafe).

## Map and wind
- Satellite base map (Esri World Imagery); download a selected area in advance, or automatically
  around the drone. Orientation: north-up, track-up or follow the drone. Picture-in-picture (movable,
  resizable) or a separate window. Points by MGRS coordinates.
- Position source selectable: flight-controller GPS or Starlink.
- Wind: forecast for the drone's point and altitude; arrow and speed on the map; no wind warnings.

Done (2026-11-28): the drone on the map from the flight controller's GPS (MAVLink, MSP, CRSF):
an arrow along the heading, the trail it flew, the home point and a line home; "follow" (off by
itself when the pilot pans), north-up or course-up; zoom with the mouse wheel or the touchpad over
the map window (around the pointer, or around the drone while following). MGRS points: typed in
the map's ⚑ panel or put by a right click, kept between flights; the drone's own MGRS in the corner.
Wind: Open-Meteo forecast at the drone's point (rounded to ~5 km before it leaves the PC) for the
level nearest to its height (10/80/120/180 m): an arrow to where it blows, speed and gusts on the
map, no warnings; also written to the black box. The map tile cache path comes from the station
(the old file:// replace broke on Windows).
Map kept on the PC (agreed 2026-11-28): a map server on 127.0.0.1 answers the map from its own
folder (`map-tiles/<z>/<x>/<y>.jpg`) and fetches a missing tile once from Esri; while flying it also
fetches ahead the area around the drone (about 1-2 km in detail up to zoom 17, 15 km overview, ~300
tiles, ~6 MB) and, when the drone is 1 km further, the new tiles only. Nothing kept is fetched again;
the folder is capped at 1.5 GB (least used tiles go first). No bulk download of whole regions: only
what the pilot flies over, at a viewer's pace. Each map window starts following the drone.
The Starlink position as a second source is prepared for its return (owner, 2026-11-28): since May
2026 the dish no longer gives its location over the local gRPC API, but the station still asks it
(get_location, every 10 min while refused, every 30 s once it answers). When it answers and the
flight controller has no GPS, the map shows the drone from it (a ring instead of an arrow, marked
"Позиція з антени Starlink"); the map tiles ahead and the wind (10 m level) use it too.

## Broadcasting the camera's video (owner decisions, 2026-11-30, revised 2026-12-01)

- "Трансляція" is its own tab in the station settings. The pilot chooses what goes on air:
  **clean video** (the camera picture only), **video with OSD** (the main stream and the station
  OSD) or **everything as on screen** (the main stream, the OSD and every extra video window), and
  the size (as is / 1080p / 720p / 480p), frames (60 / 30 / 25) and bitrate (4 / 2.5 / 1.2 Mbit/s).
- Any address: rtsp://, rtsps://, rtmp://, rtmps:// (YouTube, Facebook, Telegram) or srt://, with a
  login and password inside the address where the server needs one. The address is a secret: it is
  kept in Windows Credential Manager, never in plain settings, and shown only masked (password,
  RTMP stream key and SRT options hidden). It is passed to the bundled ffmpeg on its command line,
  which only programs of the same Windows user can read; it is never logged or shown in an error.
- A broadcast never opens a second connection to the camera, so it adds no traffic on the drone
  link: the clean picture comes from the main player's frames; the OSD and full-screen pictures come
  from the flight-screen composition shared with recording. Every picture is encoded, so that:
- Lost drone signal never stops a broadcast (owner decision, 2026-12-01): viewers see a "НЕМАЄ
  СИГНАЛУ З ДРОНА" card with the time since the loss, and the camera picture comes back by itself.
  A broadcast started before there is video goes on air with the same card. (The earlier byte-for-byte
  republishing of pushed RTP, `rtp_broadcast.py`, was no longer used and was removed in the 2026-12 cleanup: it could not show the card.)
- Encoding is the station's own narrow ffmpeg (`.github/actions/build-ffmpeg`, LGPL, built in CI):
  raw-video input, the Media Foundation H.264 encoder, AAC for a silent audio track (RTMP services
  expect one), RTSP/MPEG-TS/FLV muxers, TCP/UDP/TLS (Windows Schannel), RTMP/RTMPS and SRT (libsrt).
  Frames go out at a steady rate; the last picture repeats when the source is slower.
- «◉ LIVE» next to REC starts and stops it. Once started it keeps going on its own: a dropped server
  is retried every 5 s for as long as LIVE is on; lost video shows the no-signal card;
  only the pilot stops it, or a failure that waiting cannot fix (a wrong address, no encoder). The
  button shows "◉ …" while connecting or retrying, and "◉ LIVE mm:ss" when on air.
- The bitrate follows the uplink (owner decision, 2026-12-01; `broadcast_bitrate.py`): when fewer
  than 80% of the frames get through for 5 s, the broadcast restarts at 60% of the bitrate (never
  below 0.6 Mbit/s); after 10 steady seconds it goes one step back up, never above the pilot's
  choice, and stays lower for 30 seconds if a step up fails at once (owner: 10 s and 30 s). Each change restarts the
  encoder (a few seconds for viewers) and is shown on the flight bar.
- While LIVE is on, Windows is asked not to sleep (`keep_awake.py`, `SetThreadExecutionState`);
  the request is given back when the broadcast stops. A backup server is not wanted (owner).
- Recording and broadcasting stay independent: one never starts the other.
- To verify on real hardware: a real media server (for example MediaMTX) and YouTube/Facebook take
  the stream, SRT and RTMPS connect, the station CPU stays acceptable while encoding, and retries
  and resume after lost video behave as described.
## Probable landing area (owner request, 2026-11-30)

The left panel has one tile that turns a local overlay on or off: the probable area where the drone
itself could come down if it lost thrust from its current state. It is an informational, read-only
visualization: the station sends no command to the aircraft, performs no ARM/DISARM, changes no
flight mode and touches no motor. ARM state is not a trigger; the pilot may look at it at any time.
The toggle is remembered between launches and is off by default.

- Inputs: the measured horizontal velocity vector (`velocityNorth`/`velocityEast`), the vertical
  velocity (`velocityDown` or `climb`), the height above the take-off point (`relativeAltitude`; a
  plain altitude is accepted only as a rough height), GPS quality (`hdop`, `satellites`), field
  freshness, and an optional wind source.
- Wind: handled as a vector. The wind source is a separate boundary in `landing_zone.py`; today the
  station's Open-Meteo forecast (`WindRuntime`) is used and marked as a forecast. A measured wind can
  be plugged in later without touching the UI.
- Model: the centre of the area is the inertial continuation of the measured motion; gravity sets
  the fall time. No drag model is invented, because the station does not know the airframe. Wind
  never moves the centre: it widens the uncertainty area, which is conservative and avoids false
  precision.
- The result is an area (semi-major/semi-minor axes, orientation), not a point, with a confidence of
  `good`, `degraded` or `unavailable`. Missing height, missing motion or stale fields hide the area
  and show a short human reason; missing wind widens the area and marks it approximate.
- Over every opened video stream except the map window, a small ring shows the same estimate: it
  moves away from the centre of the picture in the direction the drone would drift relative to the
  camera. The camera is assumed to look along the aircraft heading with a horizontal field of view
  of 120 degrees; roll, pitch and the real lens are ignored. This is a coarse direction hint, not a
  geometric projection of the ground, and the ring is clamped to the frame. Unknown heading keeps it
  centred; the ring grows with uncertainty and disappears when the estimate is unavailable.
- Without GPS (owner decision 2026-12-17, option А): when there is no fresh ground velocity vector the
  horizontal velocity is estimated from the attitude, in any direction (roll and pitch together), by a
  steady-flight drag balance v = K·sqrt(tan tilt), K = 25 m/s, tilt counted up to 60°, below 3° = hover,
  tilt low-passed over 1 s. Confidence `rough`, card «грубий прогноз (без GPS)», speed error ±50 % + 3 m/s,
  so the area is about 1.5–2× wider than with GPS. With a compass (`magPresent`) the attitude yaw places
  the area on north/east; without one the yaw is only the gyro, so the area is given relative to the nose
  («праворуч 39° від носа», «Ніс» up on the card) and the video ring still points the right way. Height
  and vertical speed as in the GPS path (barometer); missing attitude → «немає ні GPS-швидкості, ні
  нахилу дрона». GPS velocity always wins when it is present.
- All constants live in `landing_area.py`, are documented and are covered by tests.
- Known limitations: no terrain/AGL source, no measured wind, no airframe drag/attitude model, no
  wind gusts. The area is an estimate for awareness, not a flight-planning or drop tool; it is not a
  payload-release calculator and never aims anything.

## Simulation mode removed (owner decision, 2026-11-29)

The station has no simulation mode. The drawn world with invented telemetry is gone from the home
screen, the menu, preflight and the flight screen. The OSD layout is arranged in Settings → OSD with
its own layout-only preview, and the flight menu always offers "Налаштувати розташування OSD"
(locked while the drone is armed). A fuller simulation of devices was proposed and declined.

## OSD: presets, source, arranging on screen (owner decisions, 2026-11-29)

- **OSD presets** are named looks of the OSD (source, size, transparency, font colour, outline,
  elements and their places). They are not tied to a drone: the preset chosen last stays active,
  also after a restart, and every change made while it is active goes into it. Vehicle presets no
  longer change the OSD; they keep the alert thresholds.
- **Source:** "OSD польотника" draws the flight controller's own OSD screen sent over MSP
  DisplayPort (Betaflight/INAV, ArduPilot with an MSP DisplayPort OSD), as in goggles; when the
  controller sends none, its data is shown as tiles. "Лише OSD у відео" draws nothing over the
  video. "Польотника і плитки станції" draws both. Only letters, digits and known symbols of the
  controller's font are shown; to be checked on real hardware.
- **Look:** size 70–200 %, background transparency, font colour (Авто = white with an outline,
  white, yellow, green, cyan), outline on/off. Battery and link turn amber near the alert
  threshold and red past it.
- **Arranging:** the sidebar "OSD" tile puts the flight screen into arranging: elements are
  dragged and stick to their neighbours (side by side with a small gap, or aligned), to the safe
  edges, the centre and the thirds, with guide lines; a dropped element never covers another.
  Undo (Ctrl+Z), reset, cancel (Esc), done. Allowed even when the drone is armed.
- **On/off per window:** a button on the main video and on every additional video window; the O
  key toggles the main video's OSD.
- **Flight menu** keeps only flight items; Hardware E2E and the service mode moved to
  Сервіс → Перевірка обладнання on the home screen (since 2.0.45 there is no «Сервіс»: diagnostics are in
  «Налаштування станції» → «Діагностика», flashing without a network in «Пристрої» → «Камера не знаходиться?»).

## Updates reach the stations again (2026-11-29)

Stations read `test/release.json` from GitHub Pages. The Pages deployment was removed from the
release pipeline on 2026-11-21, so Pages kept serving 2.0.10 and no station was offered 2.0.11 and
later. The station also reads the same manifest straight from the repository and takes the newest
correctly signed one, so a stale page can no longer hide a release.

Now (audit 2.1.48, 2026-12-23): the signed manifests live only in the public releases repository; the release commits
none here, and the workflow that copied this repository's old `test/release.json` (2.0.31) to Pages is removed.

### Stable and test channels, withdrawn versions, rollback memory (project audit 2.1.37, 2026-12-19)

- **Two channels.** `stable/release.json` = builds the owner tested and promoted; every station follows it.
  `test/release.json` = every new build; only a station with «Оновлення» → «Отримувати тестові версії» on (the
  owner's own). Until the first stable build exists a station keeps following test (as all did before) and moves to
  stable by itself once one appears (`updater_engine.channel_offer`, setting `update/stableSeen`). A manifest counts
  only at the address of the channel it was signed for.
- **Promote / withdraw:** workflow «FPV Uhyliant Stable Channel and Withdrawal» (`release-channel.yml`,
  `tools/release_channels.py`). `promote-to-stable` re-signs the released build's manifest for stable (the same
  package). `withdraw` adds the version to the signed `withdrawn` list of every channel and puts a channel that
  offered it back to its newest good build. The key and the manifest format are unchanged (`withdrawn` is one more
  signed field; stations up to 2.1.37 ignore it and just see the older build). The list is also kept in
  `releases/withdrawn.json` of the releases repository: every release carries it on, so a withdrawn version is never
  offered or promoted again. `dry_run` does everything but publish.
- **The station** never offers, downloads or installs a withdrawn version, remembers the list (`update/withdrawn`),
  and does not offer again the version its launcher rolled back from (`failedVersion` in `launcher-state.json`) until
  a newer one appears - unless the signed minimum says it may not fly without it. A station already running a
  withdrawn version is not downgraded: it waits for the next build.

### How the operator sees an update (2.0.22, owner request)

When a newer signed version exists, a bright green "Оновити до X" button appears next to the version
on the home screen. It opens "Бажаєте оновити?" with the list of changes. After "Так" the dialog closes,
the package downloads in the background and the progress shows next to the version. When the package
is verified, the same place asks "Перезапустити станцію?"; "Так" installs and restarts, "Пізніше"
hides the question. The station checks for a new version at start and every 30 minutes.

## New home screen and menu (owner decisions, 2026-11-29)

Home screen: header (logo, version, update button when a newer version exists, theme, menu, window
buttons). "Мої камери" with "+ Додати камеру"; cameras that do
not answer fold into "Не в мережі" and come back by themselves.

Adding a camera: the station searches, offers to flash it, runs every pre-flash check itself (local
network only, OpenIPC confirmed, chip and sensor known, camera answers, firmware file checksum, plan
matches the approval, password present, the operator's "Так") and shows only a failed check in plain
words. The separate "Перевірка обладнання" screen goes away.

Camera ⚙: name, connections (LAN, ZeroTier, Starlink), video presets, flight controller through the
camera (the camera's serial port and baud rate only: the flight controller never connects to the
station), firmware update, plugins (installed on the camera; the list comes later, when needed),
"Перемістити в архів пристроїв" instead of deleting.

Menu:
1. Що нового: the history of changes by version.
2. Журнал та записи польотів: per flight the video and, on one time scale, network (latency, loss,
   bitrate, frames), Starlink and flight-controller data with dropout marks and their causes; a
   "Відео" tab with recording quality, frame rate and the storage folder, sorted by date, playback.
   Flight events (dropouts, warnings, preset changes) stay in the flight log.
3. Налаштування польотного екрану: the flight screen without a camera on clearly marked
   not-real data (Starlink, flight controller, network, video) with scenarios (good link, dropout,
   loss, Starlink obstruction, low battery) to arrange OSD, windows, sound and map.
4. Налаштування станції: drones and presets, controller, broadcast, data transfer. No ZeroTier tab:
   the station keeps ZeroTier working by itself; its state shows in «Сервери» (group) and on the card of
   a device connected over ZeroTier, with «Налаштувати ZeroTier» only when it cannot fix it; the PC node
   ID (to join a device by hand) is in the device ⚙.
5. Архів пристроїв: archived cameras, can be brought back.
6. Акаунт: local, devices are bound to it; later synced through the cloud when signing in on
   another PC, and a device can be shared with another pilot.

Built since (2026-12-20, home screen audit): the menu «☰» has 5 items (Що нового, Польотні логи, Налаштування станції,
Інструкції, Гарячі клавіші); the header also has «Акаунт ▾» (accounts: switch with a password, settings, new) and
«Сервери ▾» (servers/groups: switch, settings, add, remove). A click on a connection icon of a camera card opens the
camera's ⚙ at «Мережі камери» with that kind unfolded and framed; the network is chosen only there.

Starlink moves to the flight screen (side panel button: data, reboot only while disarmed) and its
values can be put on the OSD. Removed: "Політ" in the menu, the "Пристрої" window, the old
"Налаштування", "Сервіс", "Події", "Діагностика", the hardware check screen, "Вигляд" (☀ stays).

Order of work: cameras on the home screen with automatic flashing → new menu → station settings →
flight screen setup mode → Starlink on the flight screen → flight log and records → "Що нового" and
the account.

## Accounts, group servers and the first-run wizard (owner decisions, 2026-11-29)

- Every group of pilots has its own server; servers know nothing about each other. The server is
  FPV Uhyliant itself in "group server" mode, first on the owner's station (option A); later it can
  be moved to a mini PC or a rented server with "Перенести сервер", keeping accounts, cameras and
  the ZeroTier network ID.
- The server is the controller of the group's own ZeroTier network. A pilot joins with a short
  invitation code (with a copy button) that carries the network and the server's fingerprint; the
  station joins the network and sends a request; the owner approves or declines.
- A new account: work locally (this PC only, can sign in to a server later and take its cameras
  and settings along), create own server (this station becomes the group server, the creator is
  the owner) or join a server (code, then the owner's approval). Several accounts on one station,
  each bound to its server or local; one active at a time.
- E-mail is kept for password recovery (on a station-hosted server the owner resets passwords).
- Cameras: any pilot of the server adds them, every pilot of the server sees them with "додав:
  <who>"; every pilot of the server may change or archive them. Drone presets and video presets
  are shared by the server; OSD presets, window layouts, controller settings and map marks are
  personal and follow the pilot. Flight video and black boxes stay on the PC that recorded them.
- A camera in flight is locked for the others: "Летить: <who>", their Fly button is blocked.
- The first-run wizard: welcome, account (local / own server / join), network (ZeroTier checked,
  installed if missing, joined; skipped for a local account), sync. Cameras and controller are
  not part of it. The data already on a station goes into its first account.
- Order: 1) wizard, local accounts, several accounts on a station; 2) group server on the station,
  ZeroTier network, invitation code, approval; 3) shared cameras with "додав", "Летить"; 4) sync of
  personal settings, signing in on another PC; 5) roles, "Відключити станцію", "Перенести сервер",
  e-mail; 6) server on a mini PC or a rented server if needed.

### Steps 4 and 5 as built

- Server accounts have a password (at least 8 characters). The server keeps only a PBKDF2 hash;
  the station never stores it. Joining with the code, an e-mail the group already knows and the
  right password lets the station in without the owner's approval (signing in on another PC).
- Personal settings (OSD presets, window layouts, controller profiles and actions, map marks)
  belong to the pilot; drone presets and video presets to the group. Files are sent whole, the
  newer side wins; settings that came in take effect after a restart, which never happens in flight.
- The owner resets a pilot's password to a temporary one (no mail is sent from a station), removes
  a pilot (all their stations lose the network) or one station, and hands the server to another
  station of the group: it creates new networks with the same pilots, cameras and settings, lets
  every known station and camera in, and every station follows by itself.
- Camera passwords are not shared: the station deliberately keeps them only for the session.

### First-run wizard branches (accepted by the owner, 2026-11-29)

Welcome → Account kind:
- Local → Details (call sign, optional e-mail, station name) → Done.
- Own server → ZeroTier (only when not working: the station itself downloads the signed official
  installer, installs it without the installer's windows, starts the service, makes it start with
  Windows and opens it to the station; Windows asks once, "Так" (owner decision, 2026-12-01). Files
  left by a removed ZeroTier do not count as installed. The site link stays only off Windows or
  after a failure; re-checked by itself) → Details (call sign, e-mail, group name, password twice, station
  name) → Network (server created, invitation code with copy) → Done.
- Join → ZeroTier (same) → Details (call sign, e-mail, code, password twice, station name) →
  Network (known e-mail with the right password: in at once; new pilot: waits for the owner;
  wrong password or code: error, back) → Done.
"Пізніше" on the first step; "Назад" on Account, ZeroTier and Details; "+ Додати акаунт" starts at
Account and ends by switching to the new account (restart).

## Accounts are pilots, servers belong to accounts (owner decisions, 2026-11-29)

- An account is a pilot: call sign, recovery e-mail, one password and personal settings (OSD,
  windows, controller, map marks). Each account has its own list of servers (locally, the own
  group server, joined group servers); the cameras and shared presets belong to the server.
  Switching account changes everything; switching server keeps the personal settings.
- Top panel: "👤 <call sign>" (accounts: list, switching asks the account's password, ⚙ on each,
  "＋ Додати акаунт" under the list) and "Сервери" (servers of the current account). The program
  opens the last account without asking (option A).
- "＋ Додати акаунт": call sign, e-mail, password twice; no server. Servers are added in "Сервери".
- One password per account; servers have none: a new station enters a group with the invitation
  code and the owner's approval. The group servers know the pilot by a key derived from the
  account's password and e-mail (the same on every PC), so the pilot signs in to their groups on
  another PC without approval.
- The owner of an account can leave all its servers; the account stays.
- "Акаунт" left the menu; the station's name and the backup are in "Налаштування станції → Станція".
- Next steps (decided): a cloud account service on the owner's free Cloudflare account. Signing in
  on another PC pulls the account's servers and settings; a forgotten password is recovered by
  e-mail (Brevo with a verified sender address for now). Without internet the pilot makes a local
  account.
- Cloud account storage (owner decision 2026-12-21, scheme «Б», replaces «А» = encryption on the PC +
  recovery code): the cloud keeps the account's data readable (camera passwords too; the owner accepts
  that whoever breaks into the Cloudflare account could read them). A forgotten password = mail code +
  new password, all data comes back even with no PC left. Each PC remembers the sign-in (Windows
  Credential Manager), so the password is typed once per PC. Details: `docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md`.


## «Перенесення даних» (owner decision, 2026-12-01)

- The station settings tab «Станція» is now «Перенесення даних»: what is on the station (all of it
  goes into the file), «Зберегти у файл», «Відновити з файлу», and the
  automatic copy with «Відновити» and «Повернути як було».
- The station's name moved to «Налаштування сервера» and shows only for a group server (only the
  group's pilots see it).
- A copy has two parts (owner decision, 2026-12-01, replaces "everything encrypted"): the settings
  (drone presets, OSD and alerts, video presets, audio, FC port, OSD presets, window layout,
  controller and its buttons, map marks) are open: they restore on any PC without a password. The
  🔒 part (the account, its joined group servers by invitation code, the devices and their links)
  is encrypted with the account's backup key (e-mail + password with its own salt, never what the
  group servers see, never sent anywhere). On the same account it opens by itself; on another, the
  account's password opens it, or only the settings are restored («Відновити лише налаштування»).
  Restored joined servers come back to the account list and the station joins each by itself.
  Saving asks the account's password only once on a PC where it was not typed yet. Old copies with
  a separate password still open with it.
- Never in the file: device passwords (the station keeps them only while it runs), an own group
  server (moved with «Передати сервер»), flight video, black boxes. Automatic copies, kept next to
  the data itself, leave the 🔒 part open.
- Saving picks the place by itself (a flash drive when plugged in, else Documents\FPV-Uhyliant)
  and reads the file back. Restoring shows what the file holds first, keeps the current state
  (put back for 7 days), restores and restarts; settings files are put in place at the next start.
- Automatic copies: daily, before an update and before a restore; the last 7 kept.

## Words: «пристрій», not «камера», where it is about devices in general (owner decision, 2026-12-01)

- Later the station will support more than cameras (Raspberry Pi and other devices). Wherever the
  text is about devices in general (the list, adding, the archive, the group, the copy, ZeroTier)
  it says «пристрій» / «пристрої». «Камера» stays where it is about the camera itself: video,
  bitrate, video presets, OpenIPC firmware, the camera's microphone and USB video.

## OSD (owner decisions, 2026-12-01)

- On the video the OSD elements are text only (no frame, no background); arranging happens only on
  the flight screen, along a barely visible fine grid (about 1/80 of the screen), so they always
  line up. «Налаштування OSD» has no preview; its button «Розставити елементи на екрані польоту»
  starts arranging (in the setup mode when no device is open).
- Sidebar: «OSD» (an eye: shown / hidden, O; ⚙ — the OSD settings) and «Розставити OSD» (a hand).
  No captions under the sidebar tiles.
- OSD presets: the pilot saves and chooses them; the chosen one is remembered for the device and
  applied by itself the next time that device opens.
- Speed is always in km/h. Nothing hides by itself («лише важливе» — no), and no big warning banner
  in the middle.

## «Пульт» on the flight bar (owner decisions, 2026-12-03)

- The radio is connected to the station by USB (joystick); the station shows its sticks and every channel
  (1000…2000) live and lets the pilot give switches actions by flipping them: swap streams, «картинка в
  картинці» (the Кам 2 window), the camera's IR-cut filter «шторка» (day / night; «Клацнути» flips it to knock
  a stuck filter loose), the Кам 1 preset (3-position: «Авто» / presets), recording, zoom (a knob). A stick
  channel is never taken; one switch does one thing; actions work only in flight.
- The radio controls the drone over IP, not ELRS: radio → station (USB) → network → camera → FC. That is
  stage 2, built with the camera agent (P0.12) together with a failsafe; the station does not send stick
  data to the camera yet.
- The station mirrors the radio exactly (owner, 2026-12-03): every channel as the radio outputs it (a
  three-position switch gives three values). A joystick shows only a few axes exactly, so a small Lua script
  of ours on the radio sends all 32 outputs over USB serial; the station writes it onto the radio by itself
  when the radio is connected as a drive; the home menu «Інструкції» shows the steps on the radio.

## Firmware licences (owner's idea, 2026-12-04; draft concept, details to be agreed later)

BUILT (2026-12-21, owner: no real payment yet — no ФОП; the foundation so a provider plugs in later):
- Cloud (`tools/meet_worker/licence.js`, tests `test_licence_worker.mjs`): one ledger per account (balance, history:
  granted / taken / spent with the device and its name, by whom, when; bought later), device bindings (a hash of the
  camera's MAC → the account; a bound device is free for anyone, for good), the developer = the accounts in the
  secret DEVELOPER_EMAILS (flash free, «Панель розробника»; never in the code), the tester status «безкоштовно»,
  prices/packs (1/5/10/50, no prices yet) kept in the cloud and changed from the developer's station without a
  release. Licences granted to an e-mail with no account yet wait for it. Spending is OFF until the secret
  LICENCES = on: before that every flash is free and nothing is bound.
- Payment: `payments.js` — a provider interface (start → the provider's own page; paid → the provider's signed call
  `/v1/licence/paid/<name>`, credited once per its ref) with the stub provider: «оплата ще не підключена». A real one
  (monobank acquiring likely) = one module + its secrets + PAYMENT_PROVIDER.
- Station (`licences.py`): «Ліцензії: N» in «Акаунт»; before a NEW camera is flashed (network or adapter) the one
  question says «Прошивка використає 1 ліцензію (залишиться N−1)», with 0 «Так, прошити» is off and the reason is
  plain; the cloud is asked again right before writing (refused = nothing written). An update of a camera that runs
  Uhiles, or re-flashing a bound camera, asks nothing and never needs the cloud (the account's bound cameras are
  kept on the PC); a new camera offline: «потребує зв’язку з хмарою». Nothing here touches a flight.
- A licence is bound to the camera FOREVER (owner 2026-12-21): returning it to stock firmware (a later session) never
  frees or refunds it, flashing Uhiles on it again stays free; no refund API or flow for users — in special cases the
  developer grants a new licence from «Панель розробника».
- The device key is the camera's MAC (U-Boot's ethaddr) for now; the chip's own serial comes with the camera's
  ticket check (below), not built.
- NOT built yet: payment, the camera's signed ticket check, the offline stock, unit pools on a group server, a
  «write-off» for a lost drone.

- What is bought: one licence = the right to flash one device with our firmware (OpenIPC plus our add-ons:
  the camera agent, controls over IP, «Авто» on the camera...). It binds for good to the device's hardware
  (the chip's serial); updating, re-flashing and recovering the same device are free. OpenIPC itself is open
  source: only our add-ons are licensed (to check with a lawyer).
- Where licences live: on the cloud account (recommended), not on the PC; a unit's shared pool on its group
  server (the commander buys, the pilots flash; an optional limit per pilot). Needs the cloud accounts first.
- In the station: «Ліцензії: N» always shown beside the account; before flashing «Прошивка використає 1
  ліцензію (залишиться N−1)» → «Так»; with 0 licences «Купити» right there instead of flashing; a history
  (when, which device, who).
- Buying: packs of 1 / 5 / 10 / 50 (cheaper per licence in a bigger pack); card payment on the payment
  service's own secure page (Monobank / LiqPay / Stripe — the station never sees card data); an invoice for
  units paying by bank transfer.
- Protection: when flashing, the station reserves a licence on the server, which returns a signed ticket for
  that chip; the camera checks the ticket at every start (our add-ons do not run without it; a ticket copied
  to another chip does not fit); a reservation not used within 24 h returns to the balance.
- No internet in the field (recommended): a stock on the station — up to e.g. 10 tickets fetched in advance,
  flashing works offline, the spending syncs when the internet is back.
- A destroyed or lost drone: the licence is not returned (owner may choose a discount to «write it off»);
  a board replaced under warranty: the licence moves on request.
- Prerequisites: cloud accounts; the owner's payment-service account; prices and packs; the camera agent
  checking the ticket.
- Open questions: the price and pack discounts; who buys (pilots or the unit); the payment service; whether
  the offline stock is needed; the same licences for cameras and Raspberry Pi or not.
- Raspberry Pi (owner, 2026-12-04): not now; later added the same way as cameras, in the same «Пристрої» list.

## Camera flashing beyond the network (owner decision, 2026-12-04: both ways, with explanations)

- Today: only over the network (LAN / ZeroTier) when the camera already runs OpenIPC.
- Add both (since 2.0.45: «Пристрої» → «Камера не знаходиться?» → «Прошити через адаптер»), so that someone
  who never did it succeeds the first time:
  1) a USB-UART adapter (3.3 V: CH340 / CP2102 / FTDI; TX, RX, GND): the station stops U-Boot by itself and
     sends the firmware from its own TFTP server over the cable (over UART when there is no network);
     saves factory-firmware cameras, a broken system, a forgotten password;
  2) a CH341A programmer with a SOIC-8 clip: the station writes the whole image into the flash chip, reads
     it back and compares; the last resort for a dead camera. Warn about black CH341A boards with 5 V on the
     data lines (a 3.3 V version or the fix is needed; the station cannot measure it).
- For first-timers: step by step with pictures for the board (where the wires / the clip go, which way the
  clip's red wire faces), one step on the screen at a time, the station checks each step by itself
  (adapter seen, camera answers in U-Boot, chip ID read) and says plainly what to fix when it fails.
- Automation: the station recognises the connected adapter / programmer by its USB IDs and offers the
  matching way by itself; installs the CH341A driver (one Windows «Так»); saves the camera's original
  firmware first (kept by the chip's serial) so it can always be put back; after flashing finds the camera
  on the network, checks the video and adds it to home. The chip's serial is also the key for the licences.
- Owner (2026-12-04): any adapter (the instructions use the most common: CP2102 «USB TO TTL» / CH340), the
  SSC30KQ only for now; built in this session following his reference guide (UART pads RX1/TX1 near the
  SPEAKER/MIC connector; CH341A jumper 1-2, «25xx» slot, WCH driver). Verified only on simulated hardware so far.

## Ideas from the R2 Defense Station 5 manual (owner, 2026-12-04)

- YES 1: where the video delay goes — «Зв’язок» splits the delay by itself into «канал» and «цей ПК»
  (network, decoder queue, decoding, showing) and says in plain words which part grows; no hotkey needed.
- YES 6: updating the camera together with the station — when the camera's agent / firmware is older than
  the station expects, one press (on the ground only) updates it.
- DONE (2026-12-04, not released yet): 1 delay split, 6 «ПЗ камери» + «Оновити», 7 the lock, 8 «Порада» in
  «Зв’язок» (see CLAUDE.md open items for the details).
- YES 7: a green lock «канал зашифровано» in the camera's row (ZeroTier encrypts already).
- YES 8: advice in «Зв’язок» from what the station sees, e.g. «втрати на боці дрона → знизьте пресет».
- NO: flight replay player, black-and-white mode, observer mode, push-to-talk, the separate web UI,
  AI agent, radio panel / frequency analyser, DroneID, payload buttons.

## Herelink as an IP bridge (owner, 2026-12-04; deferred, the owner returns to it later)

Owner's idea: two Herelink 1.1 air units (with Ethernet); one is switched to the ground role (CubePilot's
official «AirUnit to AirUnit» pairing, role set by the toggle switches). Between them a plain IP network,
like an Ethernet cable without the wire. The owner already has two air units.

- For the station Herelink is **one more connection kind** beside «Локальна мережа», «Адреса камери»,
  «Адреса станції», «Через ZeroTier»: video, presets, «Авто», the camera agent and «Пульт» work through it.
- On the drone: an IP camera (our OpenIPC; the FC is controlled through it) or, later, a Raspberry Pi;
  several video streams over Ethernet, plus up to 2 cameras on Herelink's own HDMI inputs.
- Setup must be universal and automatic (maximum automation): the station recognises the Herelink network
  (192.168.144.x, no DHCP; .10 = drone unit, .11 = ground unit, devices get other addresses), gives the PC
  an address itself, finds every camera / Pi behind the bridge, picks up the HDMI stream
  (`rtsp://192.168.144.10:8554/H264Video`), measures the real bandwidth and picks presets to fit.
- Pairing and the role switches are done by hand: an instruction with pictures in «Інструкції».
- Open, to verify on the owner's units before building: whether both HDMI inputs stream at once (forum: one
  stream, switched); whether the HDMI stream works with an air unit on the ground (forum: it came up only with
  the handheld controller on); the bridge's real Mbit/s and delay; Herelink's own MAVLink (UDP 14552) when
  the FC is wired to it. Plan: first IP devices through the bridge, HDMI after the hardware check.

## The group's network: ZeroTier or WireGuard (owner decision, 2026-12-07: «вибір з підказкою станції»)

- «Створити групу» (wizard and «Зробити сервером групи») has a step «Мережа групи». ZeroTier: as before, works behind
  CGNAT, cameras with any firmware fly over the internet. WireGuard: no ZeroTier on any PC of the group; the group PC
  is the hub, the members' stations are its clients and talk to the group server through it (10.47.0.1); only
  cameras with our firmware fly over the internet, official-firmware cameras fly on the LAN only.
- The station checks by itself whether the group PC can be reached from the internet (public IPv4, IPv6, the router's
  UDP port 51847 opened with UPnP) and marks what will work here; WireGuard cannot be chosen where it would not work,
  with the reason. Recommended: WireGuard when it works here, else ZeroTier.
- A WireGuard group's invitation code («W…», long, pasted) carries the hub's public key, its addresses and a secret.
  The secret gives the hub's «lobby» key (10.46.0.2, outside the group's 10.47.0.0/16: cameras and stations drop it,
  it reaches only the group server's join request); the joining station sends its own WireGuard public key and, once
  approved, gets 10.47.0.n. The member does nothing by hand (one Windows «Так» to set WireGuard up the first time).
- Visible: «Зв’язок» (line «WireGuard групи») and the group card in «Налаштування сервера» say «працює / не відповідає».
- An existing group keeps its network; the owner can switch it in «Налаштування сервера» («Змінити на …»): every
  station follows by itself at its next sync, the old network stays until all have moved. Not yet: moving the server of a WireGuard group to another station, a group
  PC whose public address changes while a member is offline (that member needs a new code).


## Accounts and groups in the cloud (owner approved 8 points, 2026-12-21)

Replaces the older account/group sections above where they differ (local accounts, several accounts per station,
group server on a station or a rented server, «Перенести сервер», «there are no roles»).
- One person = one account: e-mail, password, call sign. The cloud is always on; without internet the station works
  from its local copy. Any PC: sign in and everything comes back. Forgotten password = mail code, data kept (scheme «Б»).
- The account owns its cameras, ONE automatic camera password, its settings and its groups.
- Group roles: owner / admin / pilot. Invite code + approval by the owner or an admin. A removed member loses access at
  once and the group's camera passwords change. One pilot and the handover stay as now. «Вийти на всіх інших ПК» also
  changes the camera password.
- Licences: later, as an account balance.
- Group membership and roles live in the same Cloudflare Worker `uh-meet`, not on a group server on a PC or VPS; the
  group-server wizard (stage 3) is dropped. How the group's network works without a hub PC: research in
  `docs/notes/groups-accounts.md` («RESEARCH «POINT 8»»), recommended option «А», waiting for the owner.
- Design: `docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md`.
