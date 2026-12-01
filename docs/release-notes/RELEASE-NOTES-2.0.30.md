# FPV Uhyliant 2.0.30

Test-channel build: the map works on Windows, OSD anywhere, teaching streams, the whole screen.

- Map: Qt's OpenStreetMap plugin (geoservices) was missing from the Windows package, so the map
  stayed empty; the build now ships it and checks it. The map is never see-through, stops where it
  is let go (no throw, no tilt), a typed MGRS point opens at zoom 15 with the area around it loaded
  first, and a small map window shows its buttons without hovering.
- Updates are found without a restart: every 10 minutes, again after a failed check, past GitHub
  caches.
- OSD: elements go anywhere on the video, to the edge (the area was shifted by the side panel
  twice). The arranging bar is small: OSD preset, «＋» new preset, «↶», «Готово» (Esc cancels).
- Flight screen set-up: three teaching streams of one real FPV flight at once (main, thermal,
  night), kept in step. Video: Daniel Peckham, CC BY 3.0 (src/app/demo/LICENSE.txt).
- The station opens on the whole screen without the taskbar; □ or F11 back to a window, remembered.
- Station settings without the ZeroTier tab: its state in «Сервери», on the card of a device on
  ZeroTier and in the device ⚙ (the PC node ID); «Налаштувати ZeroTier» only when it is broken.

Not yet verified on real hardware: the map tiles on the owner's PC, the teaching videos' playback on
Windows.
