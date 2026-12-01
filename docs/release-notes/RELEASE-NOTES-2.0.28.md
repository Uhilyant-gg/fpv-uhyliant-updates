# FPV Uhyliant 2.0.28

Test-channel build: the station sets up ZeroTier by itself, «Перенесення даних», simpler account and server settings.

- ZeroTier: when it is missing, stopped or closed to the station, the station downloads the signed
  official installer, installs it without its windows, starts the service and opens it to the
  station; Windows asks once («Так»). Files left by a removed ZeroTier no longer count as installed.
- Local server settings: what the server keeps, and «Зробити сервером групи» — the same server
  becomes the group server, devices and presets stay. ZeroTier is set up first when needed.
- «Перенесення даних» (station settings): «Зберегти у файл» (to a flash drive when plugged in) and
  «Перенести з файлу». Settings open on any PC; devices and joined groups only with the account's
  password (its own backup key, never what group servers see). The current state is kept for 7
  days («Повернути як було»); a daily copy, a copy before an update and before a restore.
- Account settings: «Пароль задано ✓ [Змінити пароль]», the e-mail says why it is needed,
  «Вийти з усіх серверів» removed. The station name moved to the group server settings.
- «Пристрій» instead of «камера» wherever the text is about devices in general.

Not yet verified on real hardware: the ZeroTier self-install (UAC), «Перенесення даних» on another
PC, the group key after an e-mail change.
