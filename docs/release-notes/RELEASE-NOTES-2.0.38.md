# FPV Uhyliant 2.0.38

Test-channel build: the owner's remarks on the 2.0.37 video presets.

- «Пресети відео» window is setup only: a click opens that preset's settings under it; nothing is sent to
  the camera from there. «Зараз у камері» and the «Авто» switch removed; «Межі «Авто»» stay; «Відновити
  стандартні» under «⋯» (Кам 2 gets the thermal camera's own ladder back).
- Presets and «Авто» are switched beside the camera's number on the flight bar: the menu shows each preset
  in short (size · fps · Mbit/s), «Авто» with its limits, ⚠ for a preset of another size than the camera
  holds (the encoder is rebuilt, a short pause). The row shows size and codec read from the camera (the
  station reads a stream it does not know by itself, at most once a minute), received fps and Mbit/s and the
  delay; what the camera holds otherwise than the preset is yellow.
- A preset goes into the camera without a pause: majestic's HTTP API (one POST /api/v1/config with only what
  differs, cbr once per camera, kept connection and login, then GET /request/idr), then read-back over SSH;
  firmware without the API gets the old SSH `cli -s` + reload.
- Flight size 1280×720: the station's ladder is all 720p (30 fps below 3 Mbit/s, 60 above; old station-built
  presets move to it, the pilot's stay); 1920×1080 only by hand, at most 60 fps; 720p up to 120 fps. «Авто»
  keeps the size and changes fps, bitrate and full-frame interval only.
- Planned (not in this build): the camera agent, DELIVERY_ROADMAP.md P0.12.
- Not verified on hardware: the HTTP API path, /request/idr and HTTP login on the real SSC30KQ.
