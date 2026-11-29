# FPV Uhyliant 2.0.24

Test-channel build: accounts, group servers, a new menu, and installing an update works.

- Installing an update works: the update helper no longer ends with an error window. Stations on
  2.0.23 or older still have the old helper: install this version once with
  FPV-Uhyliant-Setup-2.0.24.exe from the release page; later updates install from the button.
- New menu: Що нового (history by version), Журнал та записи польотів (with a Відео tab),
  Налаштування польотного екрану, Налаштування станції, Архів пристроїв, Акаунт. Service tools:
  Ctrl+Shift+D.
- First-run wizard and accounts: local, own group server, or join one with a code. Several
  accounts on one station, each with its own cameras and settings.
- Group server on the owner's station: its own ZeroTier network, an invitation code with a copy
  button, join requests approved on the home screen; signing in on another PC with e-mail and
  password; shared group cameras ("додав: …"), a camera in flight locked for the others
  ("Летить: …"); cameras join the group's network by themselves.
- Personal settings follow the pilot; drone and video presets are shared by the group.
- Owner tools: reset a password, remove a pilot, disconnect a station, hand the server to another
  station.
- Not yet tried with real ZeroTier on two PCs: this build is for that test.
