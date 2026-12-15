# Video presets and «Авто» on the camera (roadmap items 5 and 6)

Owner decision 2026-12-09 (answers «1 А, 2 Б, 3 А» to the plan shown in the session).

## Why
Presets and «Авто» ran on the station: every step was a request over the same link that was failing, so «Авто»
could not lower the bitrate exactly when it mattered. Earlier decision (2026-12-02): presets stored on the camera,
the station sends only the number, «Авто» can run on the camera.

## Approaches considered
- **A (taken): table on the camera + number in every status request + «Авто» in the agent.** Idempotent (a lost
  request changes nothing), no firmware change (the station deploys its own agent), the camera reacts to a dead link
  by itself.
- B: keep «Авто» on the station, only presets by number — still blind when the link dies.
- C: a separate daemon in the firmware image — a firmware release for every rule change; rejected.

## Design
- Table: agent packet type 5 (text, ≤510 bytes, id = CRC32 of the body), kept in /etc/uhpresets.conf, written whole.
  The status answer carries the id; the station resends only on a mismatch (≤1/s).
- Number: status request values 2…10 (number, loss ×100, jitter ms, ping ms, flags, own kbps/fps/W/H).
  0 none, 1 «Авто», 2…10 keys 2…9 and 0, 11 the pilot's own values (quick ± and single settings).
- «Авто» on the camera: the station's old rules (bad 2 s → bitrate ×0.75, then frames; good 10 s → frames, then
  ×1.10; reaction slow/normal/fast; 30 fps below 4 Mbit/s; never the size). Figures come from the station 2×/s.
- No status request for 1.5 s: «Авто» → its lowest bitrate at once, climbs back the usual way (1 А); a preset or
  own values → lowered to the same, restored at once when heard (2 Б).
- FEC: the agent subtracts the spares' real share (≤35 %, hysteresis 3 %) from the encoder's bitrate.
- Older agent (no presets flag): the station takes no choice, says so, and replaces the agent on the ground (3 А).
- Flight safety: nothing changes the picture size in «Авто»; only validated values; nothing new touches the FC.

## Left to the builder (calls made)
- Size changes / fps changes ask for a key frame; bitrate-only changes do not.
- The agent reads Waybeam's current size/fps/bitrate once (/api/v1/get) so «Авто» starts from what the camera holds.
