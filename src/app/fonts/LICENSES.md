# Fonts of the flight controller's OSD

Real OSD fonts, as goggles draw them: glyph sheets where each glyph is the picture of one character code the flight
controller sends (osd_fonts.py). Built by `tools/build_osd_fonts.py` from sources pinned to a commit (SHA-256
checked). They are separate data files the station reads; none of them is part of the station's own code.

| Files | What | Source (pinned commit) | Licence | Changes |
|---|---|---|---|---|
| `hdzero/BTFL_000.png`, `hdzero/BTFL_FHD_000.png` | Betaflight HD font, 24×36 and 36×54 | [hd-zero/hdzero-goggle](https://github.com/hd-zero/hdzero-goggle) `mkapp/app/resource/OSD/FC` @ e98fd94 | MIT, `hdzero/LICENSE-MIT.txt` (Copyright (c) 2022 The HDZero Goggle Project) | BMP stored as PNG, same pixels |
| `hdzero/INAV_000.png`, `hdzero/INAV_FHD_000.png` | INAV HD font, 24×36 and 36×54 | same | MIT, `hdzero/LICENSE-MIT.txt` | BMP stored as PNG, same pixels |
| `hdzero/ARDU_000.png`, `hdzero/ARDU_FHD_000.png` | ArduPilot HD font, 24×36 and 36×54 | same | MIT, `hdzero/LICENSE-MIT.txt` | BMP stored as PNG, same pixels |
| `betaflight/*.mcm` (default, bold, large, clarity, impact, vision) | Betaflight analogue fonts (MAX7456, 12×18) | [betaflight/betaflight-app](https://github.com/betaflight/betaflight-app) (formerly betaflight-configurator) `resources/osd/2` @ 9cdacaf | GPL-3.0, `GPL-3.0.txt` | none |
| `inav/*.mcm` (default, bold, clarity, vision) | INAV analogue fonts (MAX7456, 512 glyphs) | [iNavFlight/inav-configurator](https://github.com/iNavFlight/inav-configurator) `resources/osd/analogue` @ 923c4c4 | GPL-3.0, `GPL-3.0.txt` | none |
| `ardupilot/*.mcm` (clarity, clarity_medium, bfstyle, bold) | ArduPilot analogue fonts (MAX7456) | [ArduPilot/ardupilot](https://github.com/ArduPilot/ardupilot) `libraries/AP_OSD/fonts` @ 4f5b0a9 | GPL-3.0, `GPL-3.0.txt` | none |

The GPL-3.0 fonts are shipped unchanged; their source is the files themselves (and the projects above).

Fonts the operator loads from goggles («Завантажити шрифт з окулярів») are copied into the station's data folder
on that PC only; they are never part of the program or this repository.
