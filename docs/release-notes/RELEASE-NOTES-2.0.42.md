# FPV Uhyliant 2.0.42

Test-channel build: the owner's remarks on 2.0.41 and flashing cameras without the network.

- Flashing without the network («Сервіс» → «Прошивка камери»): a USB-UART adapter (U-Boot + the station's own
  TFTP) or a CH341A programmer with a SOIC-8 clip (WinUSB or WCH's driver), one step at a time with pictures;
  the station stops U-Boot, gives the camera an address, saves the original firmware, CRC-checks every part.
  SSC30KQ only. NOT verified on hardware yet.
- «Пульт»: main things on top, only the used channels, compact switch rows with live position, IR-cut buttons
  in their row, the drone control folded; the same on the flight screen.
- Home: «Пристроїв ще не додано».
