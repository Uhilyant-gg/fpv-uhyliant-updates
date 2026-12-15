# Fonts of the flight controller's OSD

Real OSD fonts, as goggles draw them: glyph sheets where each glyph is the picture of one character code the flight
controller sends (osd_fonts.py). Built by `tools/build_osd_fonts.py` from sources pinned to a commit (SHA-256
checked). They are separate data files the station reads; none of them is part of the station's own code.

| Files | What | Source (pinned commit) | Licence | Changes |
|---|---|---|---|---|
| `hdzero/BTFL_000.png`, `hdzero/BTFL_FHD_000.png` | Betaflight HD font, 24×36 and 36×54 | [hd-zero/hdzero-goggle](https://github.com/hd-zero/hdzero-goggle) `mkapp/app/resource/OSD/FC` @ e98fd94 | MIT, `hdzero/LICENSE-MIT.txt` (Copyright (c) 2022 The HDZero Goggle Project) | BMP stored as PNG, same pixels |
| `hdzero/ARDU_000.png`, `hdzero/ARDU_FHD_000.png` | ArduPilot HD font, 24×36 and 36×54 | same | MIT, `hdzero/LICENSE-MIT.txt` | BMP stored as PNG, same pixels |
| `inav/hd_24x36.png`, `inav/hd_36x54.png` | INAV's own HD font, 24×36 and 36×54, 512 glyphs | [iNavFlight/inav-configurator](https://github.com/iNavFlight/inav-configurator) `resources/osd/digital/default` @ c0fa4d3 | GPL-3.0, `GPL-3.0.txt` | the per-glyph pictures composed into one column (Walksnail / msp-osd layout), pixels unchanged |
| `betaflight/clarity.mcm` | Betaflight analogue font «clarity» (MAX7456, 12×18) | [betaflight/betaflight-app](https://github.com/betaflight/betaflight-app) (formerly betaflight-configurator) `resources/osd/2` @ 9cdacaf | GPL-3.0, `GPL-3.0.txt` | none |
| `inav/clarity.mcm` | INAV analogue font «clarity» (MAX7456, 512 glyphs) | [iNavFlight/inav-configurator](https://github.com/iNavFlight/inav-configurator) `resources/osd/analogue` @ 923c4c4 | GPL-3.0, `GPL-3.0.txt` | none |
| `ardupilot/clarity.mcm` | ArduPilot analogue font «clarity» (MAX7456) | [ArduPilot/ardupilot](https://github.com/ArduPilot/ardupilot) `libraries/AP_OSD/fonts` @ 4f5b0a9 | GPL-3.0, `GPL-3.0.txt` | none |
| `fira/FiraSansCondensed-SemiBold.ttf` | Fira Sans Condensed SemiBold: the figures of the station's icon OSD styles («Кутки», «HUD», «Кільця»; OsdIconStyle.qml), Latin + Cyrillic | [google/fonts](https://github.com/google/fonts) `ofl/firasanscondensed` (main, 2026-12-11; SHA-256 5a9586bc…6c01cd) | SIL Open Font License 1.1, `fira/OFL.txt` (Copyright (c) 2012-2015, The Mozilla Foundation and Telefonica S.A.) | none |
| `tabler/tabler-icons-station.ttf` | The window icons (96 glyphs of Tabler Icons, subset by `tools/build_icon_font.py`; IconGlyphs.js maps the names) for the approved window design (docs/design/windows-concept) | [tabler/tabler-icons](https://github.com/tabler/tabler-icons) `@tabler/icons-webfont` 3.59.0 | MIT, `tabler/LICENSE` (Copyright (c) 2020-2026 Paweł Kuna) | subset only |

The GPL-3.0 fonts are shipped unchanged; their source is the files themselves (and the projects above).

Only these built-in fonts exist (owner, 2026-12-08: no loading of other fonts into the station; 2026-12-09: only
the best ones, one HD and one analogue per firmware, picked by the station itself — no font choice).
