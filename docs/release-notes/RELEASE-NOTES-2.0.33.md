# FPV Uhyliant 2.0.33

Test-channel build: the owner's remarks after 2.0.32.

- «Симуляція польотних показників» (was «Налаштування польотного екрану»): the teaching video is a real
  FPV flight ("DJI FPV DRONE flight 3-19-21 Idaho", Chauncy Earl, CC BY 3.0) cut into a seamless loop;
  the flight data are read from the picture (horizon → roll and pitch, drift of the far hills → turns,
  tools/build_demo_video.py → demo/demo-track.json). Each lap is a side of an octagon round the pilot
  (fields west of Kyiv on the map); the turn hides in the seam's fade.
- Every data source of the flight screen shows simulated values while simulating (simulation.py): OSD,
  map, warnings, landing area, top bar, «Обладнання», «Зв'язок», Starlink, presets; REC and LIVE are
  shown only (nothing written or sent). The flight log runs only with a real camera.
- Scenarios in groups (link, Starlink, drone, station) that combine; pause; «Показати все по черзі».
  The teaching videos follow them: blocks and stutter (lost packets), grain and torn lines (weak signal),
  freeze then black (dropout), data ahead of the picture (latency).
- The stream's ⚙ is «Картинка»: brightness, contrast, saturation, shadows, sharpness, anti-fog (a GPU
  shader); fit/fill is a button by the window's number; turn/mirror and the quality block are gone.
- ⧉ on every window (video and map): a separate Windows window, also with one display.
- Sound: tile only when the camera has sound; minimal half see-through panel.
- Popups and menus over the video are half see-through; window buttons hide the moment the mouse leaves.
- LIVE always beside REC; without an address it opens the broadcast settings.
- One camera icon for every video stream; the taskbar icon set straight on each window, shortcuts carry
  the station's AppUserModelID.
