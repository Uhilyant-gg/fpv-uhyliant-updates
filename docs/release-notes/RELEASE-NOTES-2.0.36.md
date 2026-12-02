# FPV Uhyliant 2.0.36

Test-channel build: the owner's remarks after 2.0.35.

- Home header: a downloaded update is one green button «⟳ Перезапустити: версія» with ✕.
- Menu: «Польотний екран з симуляцією» with a short description.
- Starlink sky map: a dish mark and a rim scale show the turn; the map now turns clockwise by the mount
  angle (dish azimuth − heading), north-up maps by −heading.
- A stream in its own Windows window (extra streams and the main video): the small window's icons and
  buttons (DetachedWindowControls.qml): number, fit/fill, full screen, OSD, back, close.
- Starlink panel 760 wide; «Тангаж» / «Крен».
- «Зв’язок» holds the whole network: channel, internet on this PC, ZeroTier, the dish in short, a quick
  internet check (dns_ping.py: TCP to port 53 of 1.1.1.1, 8.8.8.8, 9.9.9.9, best of three), the PC network
  in detail (was «Мережа ПК детально»); one line per state (CompactLine.qml).
- «Обладнання» is the hardware only, in groups Камера / Дрон / Станція, problems first; no «Перевірити
  зараз», «Шукати знову», «Сховати справне»; manual port and the UART check under «⋯»; power with
  per-cell voltage and mAh used (new telemetry fields consumedMah, cellCount, cellVoltage from MAVLink
  BATTERY_STATUS, MSP_ANALOG / MSP_BATTERY_STATE, CRSF); drone GPS; camera temperature 75/90 °C with a
  flight-screen warning from 75 °C. Its bar button is a word, between «Зв’язок» and Starlink.
- Not yet verified on hardware: mAh / per-cell voltage from a real flight controller, the DNS check on the
  owner's PC, the sky map turn on the real dish.
