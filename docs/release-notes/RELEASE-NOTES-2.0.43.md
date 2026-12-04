# FPV Uhyliant 2.0.43

Test-channel build: the R2 ideas, the full audit and its fixes.

- Safety: MSP armed state decoded, unknown = maybe armed for risky actions; the camera agent's frames are
  HMAC-signed, never replayed, never sent from stale channels; the camera guard uses its uptime and never acts
  while armed or unknown; flashing refuses chips over 16 MiB and checks the boot settings before writing.
- «Зв’язок»: the video delay split into the channel and this PC (timed by the station itself), advice,
  a lock for an encrypted channel, «ПЗ камери» in «Обладнання».
- Video/link: no freezes during outages, no camera video restart on API timeouts, recorder and broadcast fixes,
  «Авто» per camera. Updates/storage: atomic settings, safe restore, newer-only updates, group hardening.
- UI: connection names, «Сервіс» in the menu, one-button update window, one «Закрити», compact flight bar.
- NOT verified on hardware.
