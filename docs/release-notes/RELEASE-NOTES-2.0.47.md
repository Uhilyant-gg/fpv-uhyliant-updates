# FPV Uhyliant 2.0.47

Test-channel build: the owner's 2.0.46 test remarks and the video over UDP.

- Camera video over UDP first, TCP only as the spare way; a lost UDP races both ways, and while on TCP the
  station tries UDP every 30 s and moves to it without a gap. «Спосіб відео» in «Зв’язок», amber «TCP» on the bar.
- «Дозволити UDP»: the station adds a Windows Firewall rule for its own inbound UDP (one UAC prompt).
- «Інструкції» → «Відео по UDP: найменша затримка».
- ZeroTier installer signature: the signer's organisation is compared without case («ZEROTIER, INC.»).
- No «Діагностика» tab: «Зв’язок» → «Звіт»; the camera check report in «Обладнання» → «Камера».
- Last frame on video loss: the newest frame, full size, not darkened, with seconds since the loss.
- «Ощадливий» preset (720p, 30 fps, 1 Mbit/s, full frame every 2 s); a compression ceiling (maxQp) under 42 is
  raised to 42 with the first preset; packet loss asks the camera for a full frame (at most once a second).
- Scroll bars no longer cover content.
- Simulation: every indicator everywhere follows the scenarios (link, Starlink, drone, station).
- NOT verified on hardware/Windows: UDP/TCP switching with the real camera, the firewall rule, ZeroTier install,
  maxQp on the SSC30KQ, IDR requests.
