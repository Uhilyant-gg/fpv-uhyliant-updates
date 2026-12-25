# FPV Uhyliant development guide

Read this file and, for the task at hand, `PRODUCT_UX.md` or `DELIVERY_ROADMAP.md` from current `main` before development (current state: `docs/STATE.md` and `docs/notes/`). `main` is the single source of truth.

## Invariants
Windows ground station: Python + PySide6 + Qt Quick/QML. FPV remains video-first. Unknown telemetry stays unavailable. Cameras, vehicles/flight controllers and operator RC controllers are distinct physical identities composed in the FPV workspace. Camera presets, video profiles and firmware remain separate. Generic ONVIF is not verified OpenIPC. Recovery/fullflash is not a generic install path. Secrets/private signing keys are not repository data. Cloud metadata is not fresh local hardware evidence. AI output is advisory rather than operational authority.

## Product implementation contract
Build around user tasks rather than internal subsystems. Once a usable camera is known, FPV/video is the operational home. The normal path targets `launch -> automatic discover/restore -> verified usable camera -> video -> operate`.

Prefer one contextually useful Next Best Action over exposing a subsystem toolbar. User-facing health uses ready / attention / problem / unknown; detailed subsystem states remain internal or progressively disclosed.

Apply the automation budget to every new prompt or control: if trustworthy observed evidence can determine a value or decision safely and unambiguously, automate it instead of asking the operator. Never automate by guessing unknown identity, telemetry, compatibility or success.

Maximum-automation checklist (owner directive, applies to every change):
1. Can the station find this value itself (discovery, the camera, the router, the OS, a service it already talks to)? Then it must, and the field is only a fallback.
2. Can the station apply the setting itself (over SSH, a local API, UPnP)? Then it does so as soon as it is safe, without a separate "apply" step, and re-checks it later.
3. When it cannot, it says exactly what is missing and what the person should do, in human language.
4. Automatic actions are visible (status/result), safe to repeat, and never guess identity, success or consent.

Universality rule (owner directive 2026-12-17: «все має працювати на будь якому дроні з будь якою конфігурацією»), applies to every change:
1. Never build for the owner's bench drone only. Camera chip/sensor, firmware version, flight controller (Betaflight, INAV, ArduPilot…), radio and protocol, second video device (capture card, UVC camera, thermal or none), sound, Starlink or other link, one or many cameras: the station detects what is there and adapts.
2. Ask the device what it can do (capabilities, ranges, defaults) instead of hard-coding one model's values; show only what this drone has, hide what it lacks, never a dead control.
3. When the best path is missing, fall back to the next one that still works (camera → PC, own firmware → stock, auto → stated manual step), and say which one is in use.
4. Tests cover at least one other configuration than the bench drone (another device, a missing feature, an older firmware); a check that only passes on one drone is not done.
Owner's additions (2026-12-17):
5. Any camera (chip, sensor, resolution) — but only on our firmware Uhiles; the station does not work with other firmware (OpenIPC/stock is only flashed to Uhiles, never flown).
6. Any flight controller (Betaflight, INAV, ArduPilot, PX4; any port/baud) or none at all (video only): OSD, control and the arm block follow what the FC really reports.
7. Any radio and protocol (EdgeTX or other, CRSF/SBUS, any ARM channel, any switches): found by the station, never by a fixed channel number.
8. Zero, one or several cameras on a drone; the second video may be a capture card, a UVC camera, a thermal one or nothing.
9. Any link (Starlink, wired ISP, Wi‑Fi router, LAN, tunnel, IPv4/IPv6): nothing tied to one address range or one router.
10. Any Windows PC (weak or strong; AMD/NVIDIA/Intel GPU or none; any scale, 1–3 monitors, any Windows language/time zone): no hardware decoding → the CPU decodes and the station says so.
11. Versions: only verified (released and pinned) Uhiles versions are supported together with a station; anything else gets «Оновити до X», never a half-working mode.
12. A device the station cannot recognise is never guessed: it shows «невідомо» and blocks only what is unsafe for flight (arm, control); the rest works.

Manual IP and manual controller transport/port configuration are fallbacks to automatic discovery/detection. Advanced contains additional controls for otherwise normal operation. Service Mode contains recovery, manual firmware, fullflash, low-level/developer diagnostics and Hardware E2E validation.

Normal firmware UX exposes the practical device/update decision while catalog, integrity, binding, reboot rediscovery and verification stay internal unless intervention is required. Diagnostics presents the practical problem before technical evidence and offers Fix only for known deterministic non-destructive remediation.

## Interface design system
All screens take colours, sizes and the state vocabulary from `src/app/Theme.qml` (each QML file creates its own `Theme { id: theme }`, so panels also work when loaded alone). Dark is the default; light is chosen in Settings → Appearance or with the sun button on Home and is remembered by `ui_preferences.py`. Do not add new hard-coded colours outside live-video overlays.

- A state is always colour + icon + word (ready / attention / problem / unknown via `theme.normalize`).
- Each screen has at most one `PrimaryButton` ("what to do now"); other buttons stay quiet (`flat` or default).
- Problems use `ProblemCard`: what happened, what it means, likely cause, one action, hidden technical details.
- Anything opened during flight is a side sheet or banner at the top/side, never a modal over the centre of the video. Overlays on video use the fixed `theme.overlay*` colours.
- Click targets are at least `theme.target` (44 px); numbers that change in flight use tabular digits.

## Account and synchronization boundaries
Account/cloud support is optional for local operation. A cloud device registry may synchronize ownership metadata, added-device records and eligible non-secret preferences across workstations, but locally observed reachability, network coordinates, identity, firmware, streams, telemetry, controller presence and health remain authoritative for the current session.

Sharing and ownership transfer are distinct operations. Sharing is revocable while ownership remains unchanged; transfer deliberately changes ownership. Permissions must be explicit and must not bypass local safety gates.

Do not synchronize session passwords, session credentials, accepted SSH host-key state, destructive approvals or equivalent ephemeral authority as ordinary device metadata.

## Controller boundaries
Prefer automatic local controller detection/restore. Calibration and stick/switch mapping operate on observed inputs. Unknown or unavailable inputs remain unknown. Manual transport configuration belongs in Advanced. Persist/synchronize only non-secret profile/preferences that are safe to restore; never treat a synchronized controller record as proof that the physical controller is currently present or producing valid input.

## AI assistance boundary
AI consumes sanitized structured diagnostic/evidence data only. AI may explain evidence and suggest diagnostic or known-safe remediation paths. AI never becomes authority for identity, telemetry, compatibility, credentials, ownership, firmware success, destructive approval or destructive execution, and it must preserve unknown values.

## Discovery safety
Camera discovery is route-aware but not an Internet scanner. Expand only bounded RFC1918 networks with specific acceptable prefixes; never expand default, public, loopback, multicast, link-local, oversized or virtual-adapter routes. Saved and explicitly entered addresses may be checked directly without implying that their subnet is safe to sweep. Keep concurrency, response size and timeouts bounded. Discovery must not depend on ICMP. Preserve the evidence ladder: reachable service -> camera candidate -> verified OpenIPC -> separately evidenced R2D2 compatibility -> observed hardware identity -> observed streams.

Device Center activity means a camera service was successfully observed at its saved address. A scheduled scan, remembered address, failed probe or manual edit is not evidence of activity; changing a saved address or restoring a backup clears the prior observation time. Firmware versions are shown only when present in verified identity evidence.

## Authenticated firmware safety
Credentials are session-only. Password fields are masked and cleared on reset/close/shutdown. Passwords must never be logged, persisted, included in snapshots/backups/errors/status/execution plans, shell interpolation or process argv. Password-capable SSH uses a library API with strict known-host verification. Authentication occurs before destructive execution. After authentication, current observed host, verified OpenIPC, platform and sensor must still match the approved compatible device before fixed `sysupgrade -k -r` is allowed.

Automatic station snapshots are separate from portable, password-protected backups. Before device updates, device/stream deletion and device-list restore, the Windows app verifies an AES-GCM snapshot in `automatic-backups` under its data directory. Its generated key is stored under the installation ID in Windows Credential Manager; loss of that key blocks protected changes and does not trigger silent key replacement. Snapshots are retained without automatic deletion and include station OSD preferences, but recovery currently restores only devices and streams after explicit confirmation. They do not prove physical camera identity. Portable backups still exclude OSD; safe cross-store OSD restore and automatic protection of other changes remain future work.

A completed SSH/sysupgrade invocation is only `reboot-pending`. Success requires bounded rediscovery, fresh verified OpenIPC evidence, fresh platform and sensor, hardware continuity, and a non-empty actually observed post-update firmware version. An unknown authoritative target remains unknown; it must not make a missing observed version pass. Do not infer Ultimate/Lite from hardware or user selection.

## Other lifecycle invariants
Normalized telemetry is tri-state and fallback synthesizes no values. Video runtimes remain isolated and prepared snapshots fail closed after input changes. Pairing secrets and metadata remain separated. Camera presets remain separate from video profiles and require post-apply observation.

## Workflow
Inspect actual `main` and all canonical documents before material product work. `DELIVERY_ROADMAP.md` defines delivery order, dependencies, stories and acceptance criteria. Work happens in small reviewable pull requests that must pass CI (`verify`, `scenario-ci`, `packaged-first-run`) before merge; `python tools/project_doctor.py` runs the same repository checks locally.

## Local project bootstrap
On a fresh Windows workstation, run `BOOTSTRAP.bat` from the repository root. It prepares `.venv`, installs declared dependencies and performs a bounded QML launch smoke check. The command requires Python 3.10-3.13; otherwise it stops with a clear installation prerequisite instead of creating an incompatible environment. The command reports machine-readable stages with `python tools/project_bootstrap.py --json` for automation and a short human-readable result by default.

The composed broadcast needs the narrow ffmpeg the station ships. CI builds it with the `narrow ffmpeg` workflow (`.github/workflows/ffmpeg-narrow.yml`, action `.github/actions/build-ffmpeg`) and the release pipeline runs the same action; for development, download that workflow's `ffmpeg-narrow` artifact into `third_party/ffmpeg/` or point `FPV_FFMPEG` at any ffmpeg with the `h264_mf` encoder. The build is LGPL with no GPL codecs and is not committed.

## First-run acceptance evidence
Normal startup writes append-only stage evidence to `%LOCALAPPDATA%\\FPV-Uhyliant\\startup-stages.jsonl`. After running the application, `python src\\app\\main.py --acceptance-report` reports the latest process invocation as JSON using the shared first-run acceptance contract. `status: accepted` means the app displayed launch, restored local devices, recorded discovery status, rendered the window within 10 seconds and presented the device list (an empty list is fine), with no raw technical message. The Windows first-run acceptance workflow builds and launches the packaged app in a clean app-data directory with `--first-run-acceptance-smoke`; that fixture suppresses network discovery and MAVLink startup, and reports `evidenceMode: network-free-packaged-first-run-fixture`. This validates the packaged empty-device UI path, not live discovery or physical operation. `physicalOperationEvidence` remains `not-collected`.

Work in one substantial, logically complete batch at a time. After each batch, stop for CI evidence. If CI fails, repair that batch before accumulating further product work. Never claim CI or physical hardware success without evidence. Hardware-dependent validation remains explicit.

Autonomous development should proceed without intermediate questions when the answer is derivable from current main, canonical contracts, tests, CI or sanitized evidence. Human intervention is reserved for physical actions, secrets/credentials/keys and genuine product decisions.
