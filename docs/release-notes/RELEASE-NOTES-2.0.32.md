# FPV Uhyliant 2.0.32

Test-channel build: the owner's remarks after 2.0.31, and the first release from the public releases repository.

- OSD tiles drag again in the app: the tile list is rebuilt on every telemetry sample (5 a second) and
  the Repeater re-created the tile under the mouse, cutting every drag short; tiles are now made once.
- The map window moves by its «✥ Карта» strip and resizes by its corner (the map's own drag took the
  mouse). New windows stack in the top-right corner, one under another; a 4th ready layout
  «Усе стовпчиком праворуч». The stream presets menu marks only the preset in use.
- Stream icons: a thermal camera has its thermometer, every other video stream the camera icon.
- OSD settings as six numbered cards in two columns; preset rename / copy / delete under «⋯».
- «Польотні логи» (was «Журнал та записи польотів») with «Що записується ▸»; the log adds roll and
  pitch, ping to the group server, fps of extra streams, «Авто» switches with the reason, map marks.
  The drone's GPS position is not logged.
- Icons: the program names itself to the Windows taskbar and sets its window icon; the desktop shortcut
  is remade once with a fresh-named icon file (Windows cached the old one); the package is checked.
- LICENSE: proprietary, all rights reserved.
- Updates: the package and the signed manifest are published to Uhilyant-gg/fpv-uhyliant-releases;
  the station reads it first.
