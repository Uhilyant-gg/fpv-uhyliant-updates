# FPV Uhyliant 2.0.37

Test-channel build: the owner's remarks after 2.0.36.

- Video presets window (side sheet, 640): tabs per stream; «Зараз у камері» reads the stream's settings
  back from the camera (`cli -g` size/fps/bitrate/gopSize/codec; video0 and usbcam); a change is written at
  once (`setNow`), read back, marked ✓ or «Камера тримає інше: …»; a choice by hand turns «Авто» off.
  Applying a preset also reads back. «Авто» with its limits in one line (limits under «⋯»); presets as
  rows: click applies, «⋯» edits; long text under ⓘ. In the simulation it is for show only.
- Preset menu of a stream: «⚙ Налаштування» at the bottom, also in the simulation.
- Flight screen without the ☰ menu: «⏏ Вийти» on the bar; «Підготовка до польоту» in «Обладнання»; the
  main video to another display by a click on «Кам 1»; «Вийти з програми» only on the home screen.
- «Обладнання» on the bar in the style of «Зв’язок» and Starlink; its level from the hardware only.
- Side windows one width (theme.sideSheet = 640).
- Simulation: after «Висока затримка» the drone never jumps back (the trail ran past the arrow).
- Not verified on hardware: the read-back and writing of stream settings on the real SSC30KQ (main stream
  and the thermal camera's usbcam).
