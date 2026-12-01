# FPV Uhyliant 2.0.29

Test-channel build: ZeroTier downloads again, window layouts, a cleaner OSD.

- ZeroTier: its download server answers 403 to Python's default User-Agent, so the station's own
  set-up stopped at «Не вдалося завантажити ZeroTier». The download now says who it is
  (FPV-Uhyliant/<version>).
- Window layouts: ready ones built from what the device has («Картинка в картинці», «Карта в
  куті», «Усе знизу рядком») and «Вільне розміщення» (windows stay where and as big as the pilot
  put them, even over each other).
- Setup mode: the banner slides down with «▾»; a small tab brings it back.
- OSD: text only on the video (no frame or background); arranged only on the flight screen along a
  barely visible fine grid; sidebar tiles «OSD» (an eye: shown / hidden) and «Розставити OSD» (a
  hand); the «OSD ✓» corner button and the settings preview are gone; the settings open the
  arranging with one button. The chosen OSD preset stays with its device. Speed always in km/h.

Not yet verified on real hardware: the ZeroTier download and install on the owner's PC.
