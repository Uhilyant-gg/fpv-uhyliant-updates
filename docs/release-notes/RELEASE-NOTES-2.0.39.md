# FPV Uhyliant 2.0.39

Test-channel build: the owner's remarks on 2.0.38 and the agreed items from the R2D2 list.

- Video presets: one list for all cameras with shared «Авто» limits; each camera's preset on the flight bar;
  presets over 3 Mbit/s grey with ⚠. «Авто» is its own regulator (bitrate / fps / full-frame interval within
  the limits, the size kept), also for Кам 2.
- Mouse-wheel zoom of the video towards the cursor.
- «Пульт» on the flight bar: sticks and every channel live; switches assigned by flipping (swap streams,
  picture-in-picture, IR-cut day/night, preset, REC, zoom).
- Every radio channel exactly as the radio gives it: our EdgeTX Lua script (radio/uhpult.lua) over USB-VCP;
  home menu «Інструкції»; the station writes the script onto the radio by itself.
- The drone's controls over IP: the camera agent (src/agent/uhagent.c, built in CI for ARMv7) feeds the flight
  controller (MSP_SET_RAW_RC / MAVLink RC_CHANNELS_OVERRIDE) with its own failsafe («Без сигналу» / «Тримати»
  / «Задані положення»); on/off only on the ground; the station checks the FC takes the channels.
- «Зв’язок»: the side where each outage happened (also in the flight log); glass-to-glass video delay.
- Starlink quality % with a 5-minute graph and the dish traffic per flight.
- The last frame stays under the OSD when the video is lost.
- Mandatory update: a signed minVersion keeps an older station from flying.
- The flight controller as tcp://127.0.0.1:5760 for Betaflight Configurator / Mission Planner.
- Camera guard: network restart / reboot without the station (never while armed), Wi-Fi off while armed,
  «Перевірити камеру».
- Not verified on hardware: the TX16S Lua script, IR-cut endpoints, the camera agent and controls over IP
  (first test on the ground without propellers), the camera guard, Starlink history fields, the delay meter.
