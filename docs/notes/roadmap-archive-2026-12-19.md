# Old DELIVERY_ROADMAP.md, verbatim (archived 2026-12-19 when the roadmap was rewritten to one page; code comments «P0.12», «P2.6» point here)

# FPV Uhyliant canonical delivery roadmap

Current `main` plus the canonical documents are authoritative. This roadmap is ordered by user value, dependency and evidence, not by feature count.

## Delivery policy
The product is UX-first, automation-first and zero-config-first. Safety invariants remain authoritative.

Continuous loop:

`audit current main -> largest verified user pain -> smallest high-value vertical slice -> tests -> reviewable PR -> repair red / authorized merge green -> refresh main -> re-audit`

Never treat software CI as physical hardware evidence. Never allow a deferred physical step to justify a physical success claim. Independent software UX work may continue while physical validation awaits hardware or operator action.

## Current audited state
- No aggregate completion percentage is reported; the integrated operator journey and physical acceptance remain incomplete.
- E2 Unified Health, E3 Next Best Action, E4 Zero-Config Startup, E5 Project Doctor, E6 Hardware Simulator and E7 Scenario-Driven CI are complete at the repository-software boundary.
- E0 real OpenIPC Hardware E2E remains physically incomplete.
- E8 controller onboarding exists in repository software: local USB HID radio detection with live input, durable non-secret profiles, automatic restore on a fresh matching observation, and a guided setup wizard in the UI (Home menu and flight menu -> Пульт) that derives the axis/channel mapping and direction from observed stick movement, rejects ambiguous steps, calibrates ranges and persists the profile. Remaining: unified-health/NBA integration of the controller component, Advanced-only manual transport, controller-to-vehicle assignment (P0.9) and validation with a real radio.
- The largest product risk is the absence of one evidenced integrated first-run journey that proves the user can launch, understand state, see devices and receive a useful next action without documentation or configuration editing.
- A controlled offscreen full-app run now records all seven first-run stages and is accepted: health evidence appears in 1.67 seconds, with a useful `find-camera` action and no manual configuration or raw UI error. Simulated discovery transitions also appear in Timeline; updater and MAVLink side effects were stubbed. A packaged Windows startup-diagnostics run passed on `8bf09d7`, reaching Qt/QML event-processing completion in 469 ms; this diagnostic does not exercise the visible first-run health, device or next-action journey. Neither run is full packaged-user or physical acceptance. A normal desktop and hardware-backed journey remain unverified.
- Video broadcast (repository software): its own "Трансляція" tab in the station settings with three choices of picture (clean video, video with OSD, everything as on screen), size, frames and bitrate; any address (RTSP/RTSPS, RTMP/RTMPS, SRT, with a login inside the address) kept in Windows Credential Manager and shown masked; no second connection to the camera; automatic retries after a drop and resume after lost video; the «◉ LIVE» flight-bar button. The shipped narrow ffmpeg (LGPL, built in CI) adds RTMP/RTMPS, TLS, SRT and a silent AAC track. Hardware acceptance on a real media server, YouTube/Facebook and SRT remains open.
- Starlink on the flight screen (repository software): the flight bar shows the dish state, latency and a red local take-off ban when the dish updates or requires a reboot (percentage from the dish when reported); two optional OSD tiles show state and quality; the ban clears itself after a stable minute. This is a station-readiness advisory only: the project has no RC transmit path, so physical arming is not blocked. A controller-as-joystick control path is a separate future safety epic.
- Probable landing area (repository software): a left-panel tile turns on a read-only OSD card with the estimated area where the drone itself could come down without thrust, from the measured velocity vector, vertical speed, relative height and optional wind; the estimate is an uncertainty ellipse with good/degraded/unavailable states, human reasons when data is missing, and no vehicle commands of any kind. Hardware and terrain/AGL validation, measured wind and airframe-drag modelling remain open.
- Packaged Windows startup was diagnosed on hosted runners: the first (cold) launch of a freshly built package spent 5-15 s in QML loading with large run-to-run variance, while relaunches loaded QML in 0.56-0.75 s and showed the window in 0.8-1.0 s; the native Windows media backend made no difference. The cold cost is disk reads and antivirus scanning of new files, not application code. The declared packaged-test condition is therefore a warm launch with a fresh profile (still a clean first run for the app), gated at 10 seconds; the cold first launch must still start, show the window and exit cleanly, and its duration is reported without gating. Reducing real-user cold-start time (for example precompiled QML and a smaller package) remains open.
- Operator feedback identified unreadable controls, duplicated navigation and an inflexible flight overlay. The home screen groups secondary actions and places OSD editing under preparation. The station OSD now supports per-widget visibility, background transparency, grid-snapped positions, an optional reticle, artificial horizon and home-distance readout. Its simulation reuses the actual flight workspace and OSD while substituting clearly marked synthetic video and flight telemetry; hardware-specific actions are disabled, and simulation is not evidence of real camera, telemetry or flight readiness. Existing camera-provided OSD is unchanged.
- OSD layout increment (repository software): the editor preview can be checked in 16:9, 4:3, square and 9:16 formats while preserving each viewport's aspect ratio. A visible safe-area guide, grid-constrained dragging and overlap/out-of-safe-area diagnostics call out affected elements and recommend moving them; no layout is changed automatically. Offscreen QML tests cover wide, classic, square and portrait viewport sizes. This does not replace review on a real Windows display or over real video.
- Next UX backlog: review contrast, scaling and discoverability on a real Windows display with the operator; assess overlay legibility on real video. Physical camera and flight-controller acceptance remains open.

## Canonical capability status
These headings are retained as the machine-validated capability contract.

### E0 - Physical OpenIPC Hardware E2E | BLOCKED ON PHYSICAL EVIDENCE
Real-hardware acceptance remains incomplete and release-blocking for hardware-dependent claims. Simulation and CI cannot satisfy it.

### E2 - Unified Health and Evidence Contract | COMPLETE
Repository-software acceptance is complete.

### E3 - Next Best Action Engine | COMPLETE
Repository-software acceptance is complete.

### E4 - Zero-Config Startup and Restore | COMPLETE
Repository-software acceptance is complete.

### E5 - Project Doctor and Machine-Readable Project State | COMPLETE
Repository-software acceptance is complete. Project Doctor remains software evidence only.

### E6 - Hardware Simulator and Fault Injection | COMPLETE
Repository-software acceptance is complete. Simulator evidence is never physical evidence.

### E7 - Scenario-Driven CI | COMPLETE
Repository-software acceptance is complete.

## P0: Integrated user journey
### P0.1 First-Run Acceptance Harness | ACTIVE
Create one deterministic integrated contract for:

`install/start -> launch -> discovery/restore -> health -> devices -> next action -> usable operation`

Acceptance:
- defined measurement starts at application launch;
- understandable state appears in less than 10 seconds under declared fixture and packaged-test conditions;
- no terminal or configuration editing;
- manual IP appears only as fallback;
- normal UI exposes no raw technical errors;
- at most one primary next action;
- blocked states provide a human explanation and recovery route;
- test output provides machine-readable timing and failed stage.

**Repository-software evidence:** startup records launch, restore, automatic discovery start, health, device counts and next action; `main.py --acceptance-report` evaluates the latest run and emits the exact failed stage plus health elapsed time against the 10-second target. A controlled offscreen full-app run passed all seven stages with health evidence in 1.67 seconds. A Windows CI workflow now builds the packaged app and checks, on a warm launch with a fresh profile, that its visible empty-device first-run state and `find-camera` action appear within 10 seconds (the cold first launch is reported but not gated), using a network-free fixture that explicitly suppresses discovery requests. This verifies the packaged UI path, not live device discovery; physical operation evidence remains uncollected.

### P0.2 Health Dashboard integration
Use existing health evidence rather than building a parallel health engine. Present ready, attention, problem or unknown; a concise summary; affected device or station area; and one Next Best Action.

A numeric health percentage is optional and must not be guessed. Add it only with a deterministic tested calculation.

**Repository-software status:** complete. The operational Home now presents the canonical health state, verified-device counts, human-readable summary and one deterministic Next Best Action. Device and stream changes refresh the model without technical protocol details.

### P0.3 Device Center integration
Create one presentation boundary for supported cameras, vehicles/flight controllers and operator controllers while preserving separate physical identities. Show name, type, observed version, health and last observed activity. Group automatically.

**Implemented foundation (repository software):** the saved-device view now groups records by device category and shows the observed identity health, firmware version and time of the last successful camera observation. A missing version or observation remains explicitly unknown; editing or manually entering an address does not count as activity. Current discovery and saved-device integrations remain camera-focused; controller/vehicle discovery, durable identity integration and their onboarding remain incomplete.

**Camera onboarding increment (repository software):** discovery stages only identity-verified OpenIPC cameras matching a supported hardware profile. Candidates stay out of Home until a firmware version is observed and a read-only RTSP `DESCRIBE` returns video SDP; no stream URL is inferred from encoder configuration. The Firmware Center opens for candidates missing firmware evidence, but installing firmware remains an explicit, guarded user action. Successful post-update verification carries the rediscovered host, hardware identity and observed video stream into onboarding; a missing stream keeps the device pending for a later scan. This software flow is covered by targeted tests and an offscreen first-run smoke; physical camera discovery, firmware update and video playback remain unverified.

### P0.4 Human Message Layer audit
Audit QML and backend presentation boundaries for raw exception, socket, RTSP, SSH, transport, traceback and internal reason-code leakage. Every normal failure must show practical impact and recommended action. Technical details remain progressively disclosed.

**Additional audit fix (repository software):** backup service outcomes now use Ukrainian, actionable messages and never include raw filesystem exceptions or paths. The current backup panel already uses similarly safe user-facing copy.

**Additional audit fix (repository software):** firmware confirmation now clearly asks permission to update the selected camera, rather than claiming the user accepted an SSH key. The explanation states that unknown connection keys are not accepted; the transport continues to reject untrusted keys.

**Additional audit fix (repository software):** a new automatic firmware check clears the previous plan and transport before looking for an update. Catalog and selection failures are shown instead of a stale ready message.

**Implemented foundation (repository software):** the existing normal QML boundaries for video, pairing and firmware now use human explanations and recovery hints. Video player failures ignore raw backend strings, stall messages allow only known human text, firmware/update failures hide transport and filesystem details, and validation messages do not echo untrusted manifest values. The reviewed MAVLink diagnostics screen maps link-health labels and displays observed metrics without binding the runtime exception string. Service Mode now shows localized status summaries without telemetry-provider, navigation-source or network-transport identifiers, and unknown status values fail closed to a human message.

### P0.5 Timeline integration
Convert meaningful startup, discovery, configuration, backup, update and recovery events into human-readable chronological entries. Do not make raw logs the normal experience.

**Implemented foundation (repository software):** Timeline presents localized station start, camera selection, video, telemetry, network, navigation, device-discovery lifecycle, device add/update/remove/restore, encrypted backup creation, successfully saved station-OSD settings, application-update events and camera firmware-update outcomes, while filtering internal diagnostic messages. Rapid OSD slider saves are coalesced into one timeline entry. Only allowlisted event codes and timestamps are stored locally, capped at 200 events or 30 days, with one-click clearing. Other configuration, automatic backup and recovery coverage remains incomplete.

### P0.6 Backup and one-click recovery
Before critical reversible configuration changes, create an identity-bound validated backup and provide a clear restore action. Ambiguous or invalid restore fails closed with a human explanation.

**Implemented foundation (repository software):** Home exposes password-protected portable device/stream backup and explicit restore confirmation. On Windows, device updates, device/stream removal and device-list restore first create and verify an encrypted local snapshot bound to a station-installation ID, using a generated key in Windows Credential Manager. Failure blocks the change; the latest verified local snapshot can be inspected and explicitly restored. Snapshots contain station OSD preferences, but restoring them is not yet supported; portable backups still cover devices and streams only. OSD changes and other configuration mutations are not automatically protected. Atomic cross-store OSD restore, portable OSD round-trip, snapshot lifecycle/retention and broader identity-bound recovery remain incomplete. This does not verify physical camera identity or hardware acceptance.

### P0.7 Physical OpenIPC Hardware E2E | RELEASE-BLOCKING PHYSICAL EVIDENCE
Complete real-hardware evidence for verified identity, compatible artifact, guarded update, reboot-pending, bounded rediscovery, hardware continuity, observed post-update firmware and sanitized staged evidence.

This gate blocks hardware-dependent production claims. It does not replace P0 user-journey work and cannot be satisfied by simulation or CI.

### P0.8 Starlink management and live FPV map
Make Starlink operation and location awareness part of the video-first FPV workspace, while keeping observed device capabilities and data freshness explicit.

Requirements:
- provide a dedicated Starlink management surface plus a persistent compact status on the FPV screen;
- show supported terminal/router state and controls only after identifying the model and confirming its available interface;
- keep the update/reboot indicator visible through update, reboot-required, rebooting, reconnection, online and failure states;
- warn that an operation may interrupt connectivity, then revalidate route, video, telemetry and control independently before reporting readiness;
- show separate Starlink, 4G/5G, active route, video, telemetry and control states; do not imply that terminal connectivity proves end-to-end flight readiness;
- integrate video and map side by side or with a clear switch;
- show drone position, direction and track from fresh observed flight-controller GNSS telemetry;
- show Starlink terminal location as a separate marker only when supplied by the verified terminal/API;
- show source and last-update time for both positions; stale or missing data must never look live, and track points must come from observed fresh coordinates;
- support cached/offline map data where the selected provider permits it, and give the operator control over retained location history;
- verify UI states in tests/simulation, then validate supported Starlink hardware behavior physically. Simulation is not physical evidence.

Do not assume a Starlink model/API, modem control capability, or automatic 4G/5G failover. Establish the supported hardware and interface before implementing mutating controls or route switching.

### P0.9 Multi-controller, multi-vehicle and multi-display workspace
Support several detected operator controllers and separate operation sessions for multiple vehicles, while keeping each vehicle's camera, telemetry, map and controller assignment distinct. A controller is assigned to a vehicle session, not a camera.

**Implemented foundation (repository software):** the primary and secondary video streams can each open in a separate movable window, select a detected display, and return to the main workspace without changing their media source; the station OSD follows each stream. When a tracked display is removed, its detached stream returns to the main workspace with playback preserved and a brief explanation. Topology-aware layout restore, physical unplug validation, and multi-vehicle identity isolation remain incomplete.

Requirements:
- automatically discover and add multiple supported controllers in one onboarding flow; identify each controller and bind its profile to stable observed identity;
- make controller-to-vehicle assignments explicit and persistent; prevent silent cross-assignment when changing screen focus or reconnecting devices;
- provide a video-first workspace for at least two separately identified vehicle sessions, each with its own camera streams, map, telemetry and controller status;
- first validate simultaneous monitoring, then enable simultaneous control only after the supported hardware and independent sessions pass simulator, bench and physical acceptance;
- let operators move streams to another monitor by drag-and-drop or an explicit action, detach/re-attach streams without restarting them, and choose a target display;
- offer useful workspace presets and restore layouts only when monitor topology is unambiguous;
- if a monitor disconnects, return its stream to the main workspace and preserve the session;
- test multiple-controller discovery, assignment persistence, isolated session state, window movement, display removal and recovery.

### P0.10 Layered OSD with flight-controller passthrough
Complete the station OSD so it remains glanceable and useful without hiding or replacing the OSD already present in the aircraft's incoming video.

**Implemented foundation (repository software):** users can persistently toggle individual station OSD widgets, adjust background transparency and text size, arrange widgets with a visible 5% snapping grid, and reset to defaults. Optional widgets include a reticle, a freshness-aware artificial horizon and home distance. Layout editing locks when telemetry reports ARM; simulation editing remains available and does not change live telemetry. The settings preview and simulated drone reuse the flight overlay and its layout; the simulation uses marked synthetic imagery and telemetry and disables hardware-specific actions. The overlay presents available telemetry and video state, distinguishes expired field data ("застаріло") from unavailable values for MAVLink, MSP and CRSF, follows detached streams, and leaves incoming video unchanged. The UI now explicitly distinguishes the station overlay from camera video and explains that OSD burned into image pixels cannot be removed here. MAVLink tracks each field separately, and serial providers notify the UI as data expires even without new packets. Per-field source/timestamp presentation, adaptive per-vehicle profiles, and real-video readability validation remain incomplete.

Requirements:
- preserve the source video and its existing OSD by default;
- independently control the station-generated OSD, with clear modes for source OSD, station OSD, and both;
- when both are shown, provide a readable non-overlapping default layout and let users configure the station overlay outside active operation;
- state clearly that an OSD burned into video pixels cannot be independently removed by the station;
- bind every overlay to the correct vehicle and stream, including detached video windows and multi-display layouts;
- normalize telemetry values across supported providers, with source, units and per-field freshness; unknown/stale data must not appear current;
- provide a minimal default plus optional navigation/link widgets, a preview, reset-to-default option and per-vehicle profile; do not require manual configuration files;
- keep the central image unobstructed, support readable scaling/contrast, and avoid interaction or layout editing during active operation;
- validate layout readability against real video and across supported display sizes without obscuring important imagery.

### P0.11 Per-vehicle preflight, alerts and offline continuity
Help the operator understand the readiness of each vehicle session and recover from interruptions without mixing evidence or requiring cloud access.

**Implemented foundation (repository software):** an accessible preflight view summarizes observed camera, video, telemetry, GPS freshness, network, navigation and station-OSD state, shows the current next action, and explicitly states that flight control is not integrated. It is an informational checklist, not a flight-readiness authorization; per-vehicle sessions, prioritized alerts and offline recovery remain incomplete.

Requirements:
- provide a concise preflight summary for controller, video, telemetry, network, position freshness and OSD, using observed evidence only;
- show at most one contextually useful next action and explain unknown/blocked states in human language;
- prioritize and deduplicate alerts, keep critical conditions visible, and do not obscure the central video;
- record significant device, video, telemetry and Starlink state transitions in a human-readable session timeline;
- provide sanitized diagnostic export and clear retention controls for session/location history;
- keep local profiles and workspace layouts available offline; use cached maps when supported and clearly disclose missing remote resources;
- test component loss/restoration, stale data and offline restart separately from physical acceptance.

**Flight video recording (repository software):** the pilot starts and stops recording with the «● REC» button on the flight screen, the flight menu or F9. Frames come from the primary player's video sink, so the file shows what is on screen, without the station OSD. They are encoded by Qt Multimedia into MP4: H.264 where the platform offers an encoder, as on Windows, and MPEG-4 Part 2 on Linux CI. The recordings folder is a station setting, not part of a preset. It is chosen in «Запис відео» and checked before each start for access and at least 500 MB free; recording stops itself below 200 MB, and closing the app waits up to 5 s for the file to finish. Telemetry recording and recording on real hardware are not done yet.

### P0.12 Camera agent: fast station ↔ camera link (owner decision 2026-12-03, started: controls over IP in 2.0.39)
A small program of ours on the camera ("camera agent"), on top of official OpenIPC like our other add-ons, not a custom firmware build. Written in C (≈100 KB static binary, light on the single-core SSC30KQ), built automatically in CI for the camera's SoC, installed and updated by the station itself over SSH once when the camera is connected (maximum automation: no step for the pilot).

Order of work:
1. One status stream from the camera to the station (≈2×/s): real bitrate, fps, size, codec, temperature, flight-controller link, USB/thermal device; presets stored on the camera and applied by number (the station sends «4», the camera applies everything at once, without a pause in the picture); login by a key agreed at pairing and kept in Windows Credential Manager instead of the root password over SSH.
2. «Авто» on the camera: faster reaction, keeps working when the link to the station gets worse; the pilot's limits come from the station.
3. Move to the agent what still goes over SSH: FC port/baud, UART audit, Starlink relay.
0. Done first (2.0.39, owner's R2D2 items 17/18): src/agent/uhagent.c takes the radio's channels from the
   station over UDP (session key) and feeds the flight controller (MSP_SET_RAW_RC / MAVLink
   RC_CHANNELS_OVERRIDE) with its own failsafe; the station side is camera_agent.py.
   Started (2026-12-05): the status answers come 2×/s and the OSD «Керування по IP» shows the age of the last
   control frame on the camera and the lost control frames (camera_agent.link). Then the agent runs on every
   connected camera (status only until the pilot turns control on) and its status carries the chip's
   temperature, the load and majestic's encoder metrics read on the camera.
4. Our own video sender on the camera with FEC and packet repeat (owner, 2026-12-03), regulated by «Авто»
   together with the bitrate and frames («weak link modes»); RTSP from majestic has neither.
   Built (2026-12-05, not verified on the SSC30KQ): majestic keeps sending the video; the agent watches its
   outgoing RTP (packet socket + BPF) and adds Reed–Solomon spares per frame from the video's own port
   (src/agent/uhagent.c, protocol v4; station: video_fec.py, rtp_relay.py, video_fec_runtime.py). Nothing is
   re-requested and nothing queues: a packet waits behind a gap at most 15 ms. The spares come out of the
   preset's bitrate (0 with no losses, 12–25 % with losses). Each preset has «Захист від втрат» Авто /
   Увімкнено / Вимкнено; «Зв’язок» shows it. Pulled UDP video goes through the station's own RTSP client
   (rtsp_udp.py) so all four connection kinds get it. Every control frame goes twice, 5 ms apart.

Constraints: unknown values stay unknown; the key is a session/pairing secret (never synchronized as device metadata, never logged); the SSH path stays as the fallback while a camera has no agent; nothing is claimed for hardware without evidence from a real SSC30KQ.

## P1: Extensibility and recovery quality
### P1.1 Plugin Host
Define a versioned plugin contract for metadata, capabilities, discovery hooks, health hooks and safe actions. Plugins cannot bypass common presentation, backup, secret or safety boundaries.

### P1.2 Diagnostics 2.0
Complete practical finding -> evidence -> known safe fix -> revalidation. Integrate with Health, Timeline and Next Best Action. Preserve sanitized support bundles and progressive disclosure.

### P1.3 Smart Search
Support natural task language and route to the relevant action or surface rather than exposing internal component names.

### P1.4 Automated UI Review Harness
Add canonical UI states, render/startup smoke, screenshots or equivalent review artifacts and Windows/QML CI validation before final UI consolidation.

## P2: Later product layers
### P2.1 Optional accounts and synchronized device registry
Local operation remains usable offline. Cloud metadata never substitutes for fresh local observation.

### P2.2 Sharing and ownership transfer
Use explicit least-privilege permissions. Never share credentials or bypass local safety gates.

### P2.3 In-app assistant
Consume sanitized structured evidence only. Advisory explanations are allowed; safety authority is not.

### P2.4 Predictive diagnostics and analytics
Introduce only after diagnostic evidence and privacy boundaries are stable. Do not add dashboards without a clear user decision they improve.

### P2.5 Profile system
Synchronize eligible non-secret user preferences only after local identity, restore and conflict behavior are deterministic.

### P2.6 Additional and third-party video streams (deferred by the owner, 2026-11-28)
Owner's direction: later features may need other RTSP (or other protocol) streams, so the stream model
stays open for that; the work itself waits until the owner returns to it. Proposal on record:
- a dashed "+" tile under the video streams of the flight side panel: the pilot pastes a link, the
  station detects the protocol (RTSP, SRT, HLS, RTMP, MJPEG/HTTP, UDP/RTP), tries it for a few seconds
  and explains a failure in plain words;
- a login inside a link goes to the Windows secret store, not to plain settings;
- a "globe" icon and a number like the other sources; the tile is shown only while the stream is
  reachable (checked about every 30 s); "Сторонні відеопотоки" in the home menu lists, edits and
  deletes them;
- these streams go over the PC's internet, not the drone's link; their own delay is measured and
  shown on the window; the station only watches them and never changes the far side;
- later: "share a stream" — one station gives its video to another station or a commander by a link.
Open questions for the owner: which services first (own MediaMTX server, YouTube, others).

## Release readiness
After the integrated operator journey is stable:
- finalize video-first UX and remove duplicated/dead normal workflows;
- confirm Advanced versus Service Mode boundaries;
- validate Windows packaging, installer layout and startup readiness;
- preserve signed manifest/package integrity and atomic rollback;
- run packaged first-run acceptance;
- complete physical Hardware E2E for hardware-dependent claims;
- publish production release only when software, packaged and physical evidence gates are satisfied.

## Progress reporting
Report separate measures for product-journey acceptance, repository-software acceptance, packaged application acceptance, physical hardware acceptance and production release readiness.

Do not combine them into a misleading single success claim. If a percentage is used, state its denominator and completion criteria.

## Next largest safe batch
The next highest-value batch is **P0.3 Device Center integration** using the existing discovery and device-health evidence. Present device name, type, observed version, state and last activity in a naturally grouped view, with fixture-backed software tests and no claim of physical discovery until authorized hardware is available.

## Handoff rule
1. Refresh current `main` and inspect active PR/CI state.
2. Repair an active red baseline before unrelated work.
3. Validate canonical state and safety invariants.
4. Select the highest user-value dependency-valid vertical slice.
5. Update implementation, tests and canonical documentation together.
6. On authorized green merge, refresh `main`, re-audit User Effort and continue.
7. Stop only for physical action, secret, genuine product decision, exhausted bounded automation or unresolved evidence inconsistency.



