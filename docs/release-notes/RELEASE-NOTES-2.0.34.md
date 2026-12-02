# FPV Uhyliant 2.0.34

Test-channel build: the owner's remarks after 2.0.33.

- OSD horizon and pitch ladder are drawn over the whole picture (they were cut by the centre box at a
  steep pitch); ladder rungs within ±45° of the present pitch.
- Map: the trail is kept by the station for the whole flight (flight_track.py) and always reaches the
  arrow; without a fresh position the last one stays, grey, with the seconds since, until the flight
  screen is left; a click copies the drone's MGRS (right click: latitude, longitude), also on saved
  points; «H» hides the home point; no line home. The map window's buttons show only under the mouse;
  the drone's coordinates are clear of the resize corner.
- Every stream's ⚙ (the main one too) is «Картинка»; streams are named «Кам 1», «Кам 2».
- Thermal camera through a USB capture card on the SSC30KQ (docs/hardware): presets from the card's modes
  (v4l2-ctl, up to 720×576), 0.4…3 Mbit/s, sent only for the `.usbcam` settings the firmware answers;
  «Обладнання» shows the modes. Not yet verified on hardware.
- Keys 1…0 act on the stream on the big screen; its row on the top bar is marked.
- Simulation: two teaching streams; presets only look real per stream, «Авто» follows the scenario, a weak
  preset softens the picture.
