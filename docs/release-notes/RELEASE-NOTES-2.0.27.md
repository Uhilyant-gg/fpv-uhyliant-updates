# FPV Uhyliant 2.0.27

Test-channel build: video broadcast to any server, Starlink on the flight screen, probable landing area.

- Video broadcast has its own "Трансляція" tab in the station settings and the «◉ LIVE» button on
  the flight bar. The pilot chooses clean video, video with the station OSD, or everything as on
  screen (with every extra window), plus size, frames and bitrate.
- Any address: RTSP/RTSPS, RTMP/RTMPS (YouTube, Facebook, Telegram) and SRT, with a login inside
  the address. It is kept in Windows Credential Manager and shown masked.
- No second connection to the camera: the broadcast encodes what the station already shows, with
  the bundled narrow ffmpeg (LGPL, Media Foundation H.264, TLS, RTMP/RTMPS, SRT, silent AAC).
- Lost drone signal does not stop the broadcast: viewers see a "НЕМАЄ СИГНАЛУ З ДРОНА" card. A
  dropped server is retried every 5 s while LIVE is on; the bitrate steps down when the uplink cannot
  keep up and back up after 10 steady seconds; Windows does not sleep while on air.
- Starlink on the flight screen: state and latency, two OSD tiles and a "ЗЛІТ ЗАБОРОНЕНО" banner
  while the dish updates or reboots (a local advisory; ARM is not blocked).
- Probable landing area: a read-only ring over the video and an OSD card (left panel toggle).
- "Обладнання" → "Перевірити UART": what answers on each camera port (the drone must be disarmed).

Not yet verified on real hardware: broadcast to a real media server, YouTube/Facebook and SRT;
Starlink update fields; the landing area against real flight data.
