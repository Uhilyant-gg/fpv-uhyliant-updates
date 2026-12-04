# FPV Uhyliant 2.0.45

Test-channel build: the owner's 2.0.44 test remarks and four small additions.

- Home: a camera whose firmware is older than the newest stable OpenIPC fpv build gets «Оновити» on its card
  (the official catalog is read in the background at the start and every 6 h; no date = not compared).
- «Сервіс» removed: flashing without a network = «Пристрої» → «Прошити через адаптер»; diagnostics and the
  camera check report = «Налаштування станції» → «Діагностика».
- Flashing over an adapter: the station adds its own Windows Firewall rule for TFTP (one UAC prompt, UDP from
  the local subnet, this program only) and afterwards finds and adds the camera by itself (12 tries, 4 min).
- Flight bar: the lock is 16 px, amber open / green closed; the camera's real sent bitrate is read from
  majestic /metrics (Кам 1) and the received Mbit/s turns amber when <90 % arrives for ~6 s.
- «Зв’язок» → «Порада»: this PC's processor ≥85 % over ~10 s → lower the preset.
- NOT verified on hardware (/metrics names on the SSC30KQ, catalog dates, firewall rule on Windows).
