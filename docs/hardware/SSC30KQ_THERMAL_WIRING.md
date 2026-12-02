# Example wiring: SSC30KQ camera with an additional thermal camera

![Wiring](ssc30kq-thermal-wiring.webp)

The owner's reference build (2026-12-02). It is an example, not a requirement: the station must not
assume this flight controller, these UARTs or these modules.

- **Camera:** an SSC30KQ module on official OpenIPC firmware (our add-ons are installed on top over SSH;
  no custom build unless the official firmware cannot do something needed).
- **Thermal camera:** analog video → an AV2USB capture card → USB (DP/DM) of the SSC30KQ. The SSC30KQ
  encodes it as the second stream («Кам 2», majestic `usbcam`). The capture card gives fixed modes
  (size × frames, e.g. 720×576 25 fps); larger modes only upscale an analog picture, so the station builds
  the thermal presets from the card's own modes up to 720×576, 0.4…3 Mbit/s, and sends only the settings the
  firmware answers (`camera_features`: `usb.controls`, `usb.modes`). Not yet verified on hardware.
- **Flight controller:** here a Matek H743-SLIM V4 on two of the camera's UARTs (TX2/RX2, TX3/RX3). Any
  other controller or ports may be used: the station tries every serial port of the camera and finds
  where the flight controller's data come (MAVLink, MSP or CRSF); «Обладнання» → «Перевірити UART» shows them.
- **Sound:** the camera's MIC and SPEAKER are not wired here, so the sound tile shows only when the camera
  reports sound.
- **Link:** Ethernet through the RJ45; power 24 V through DC-DC converters (12 V camera, 9 V thermal camera,
  5 V capture card). IR-CUT on the front of the module.
