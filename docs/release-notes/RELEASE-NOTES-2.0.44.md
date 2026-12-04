# FPV Uhyliant 2.0.44

Test-channel build: the owner's 2.0.43 test remarks and the video delay in the player.

- Video: every camera stream (main, Кам 2, extra windows) is decoded by the station's own low-latency player (FFmpeg via PyAV, no buffering,
  one decoding thread, only the newest frame shown). Measured here: this PC's share 39–41 ms instead of
  ~714 ms with Qt's MediaPlayer (Qt 6.10/6.12 «LowLatencyStreaming» was worse: 1.2–1.7 s).
  Recording, broadcast, link monitor, zoom and OSD use the same video sink as before.
- Flight warnings for every simulation scenario (telemetry lost, failsafe, GPS lost, far from home, disarmed in
  the air, disk low, camera hot), each with a show switch in the OSD preset.
- OSD «Зв’язок по IP» tile (ping, loss); the radio link tile is named «Радіолінк пульта (LQ, RSSI)».
- «Мережа ПК» read in the background (no video stalls); zoom drag; «Сервіс» = firmware + diagnostics;
  one «Закрити»; cell voltage with a dot or a comma; simulation fixes (hardware buttons, map arrow and trail).
- NOT verified on hardware (the new player on the owner's Windows PC and the real camera first).
