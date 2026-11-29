# FPV Uhyliant 2.0.25

Test-channel build: the first-run wizard checks ZeroTier first.

- For a group server (own or join) the wizard first checks that ZeroTier works on this PC; if it
  is missing, the station downloads the official installer from ZeroTier's site, checks that it is
  signed by ZeroTier and starts it (Windows asks for permission), or opens ZeroTier's site. The
  wizard continues by itself once ZeroTier works; only then the account details are asked.
- The password is typed twice and can be shown with the eye button.
- A local account has no ZeroTier or network steps.
- New program icon (an FPV quad with a camera on a transparent background) for the window, the
  home screen and the desktop shortcut, which the station now creates by itself.
- Each folder is set where its records are: the flight log folder in "Польоти", the video folder
  in "Відео".
- Video tab: recording format, size, frame rate and quality; what goes into the recording (clean
  camera video, the flight screen as seen, or a choice of the station OSD and extra stream
  windows); each recording card shows all its details, ▶ opens it in the Windows default player and
  delete moves it to the Recycle Bin.
- "Налаштування польотного екрану" opens the flight screen with simulated data (video, flight
  controller, link and Starlink) for setting up the OSD, with scenarios for a video dropout, packet
  loss, a Starlink obstruction and a low battery.
