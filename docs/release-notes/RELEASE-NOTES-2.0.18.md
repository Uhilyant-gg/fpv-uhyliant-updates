# FPV Uhyliant 2.0.18

Test-channel build: flight screen, map, black box and flight-controller link through the camera.

- Flight screen: left side panel with stream tiles (icon + number), additional windows that never
  overlap, layouts, sound tile; streams of the camera appear by themselves.
- Video presets per stream, "Авто" preset for a target delay, quick bitrate −/+.
- USB/UVC video encoded by the camera (where the firmware can), sound from the camera's microphone.
- Link doctor: cause of a dropout in plain words (PC internet, Starlink, camera, video service,
  "only the video is gone"), Starlink dish data, camera health.
- Map: satellite map kept on the PC and filled around the drone and the window by itself; drone,
  trail, home, follow, course-up, wheel/touchpad/± zoom, MGRS points, wind.
- Flight controller through the camera: port, protocol and speed found by the station, data over SSH.
- Black box per flight, flights journal, 20-second link test in Preflight.
- Calmer interface: no empty OSD tiles, no false "telemetry lost", simpler cards, devices and menus.
