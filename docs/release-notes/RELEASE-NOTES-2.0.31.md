# FPV Uhyliant 2.0.31

Test-channel build: the owner's fix list after 2.0.30.

- Windows: what is inside a window (the map, a video, the main video swapped in) moves with its frame
  while it is dragged or resized. Window buttons hide 2 s after the mouse leaves a video window (a
  timer decides; Qt could keep "hovered" on); on the map they stay.
- OSD: the arranging bar at the top centre; tiles without frames (a hand cursor and a light highlight
  under the mouse); while arranging the OSD lies above all windows. «OSD» as text instead of the eye.
- Reticle and horizon: always in the centre, not movable, no opaque box. Reticle: cross, dot, circle
  with a dot, corner brackets, flight-path marker. Horizon: line with wings, pitch ladder (10°), sky
  and ground (semi-transparent). Colour, size, thickness, opacity for both, in the OSD settings
  («Горизонт і приціл»), kept in the OSD preset.
- Flight bar: one row per stream (number · preset · fps · ping to the drone · real bitrate), a click
  opens that stream's presets, − / + beside a manual preset; keys 1…0 and − / + act on the main
  stream. Link: type, ping to the drone and to the group server. No battery (it is in the OSD); small
  icon buttons on the right. The Starlink menu shows only the dish.
- Link block: a ping graph of the last minute (green up to 100 ms, yellow up to 200 ms, red over
  or no answer). A click opens «Зв’язок»: the last minute as charts — ping to the drone and the group
  server, fps of each stream, packet loss, unevenness, real and set bitrate, the delay to the screen
  and, over Starlink, the dish; above, the link type, outages in this flight and the last cause.
- «Обладнання» is its own 🔧 button with a state dot: a diagnostic panel, what does not work first in
  words, what works folded under «Ще N справні», «Перевірити зараз».
- Flight menu, shorter (variant А): preflight, video presets, OSD settings, sound (and the second
  display); hardware and Starlink are on the bar. Low rows with an icon and the key; «Відключити
  пристрій» and «Вийти з програми» small and red at the bottom. No «Головна» on the bar: leaving the
  flight only through the menu (it asks again if the drone is armed).
- «Авто» for each stream within the pilot's limits (video presets settings): the highest bitrate, the
  fewest fps, the longest delay to the screen, smoothness or detail first.

Known gaps: the real bitrate of streams in windows is not measured yet; a thermal / USB camera has no
quality presets (no encoder settings in the camera). Later, a separate task: packet re-sending and FEC
through a sender on the camera.
