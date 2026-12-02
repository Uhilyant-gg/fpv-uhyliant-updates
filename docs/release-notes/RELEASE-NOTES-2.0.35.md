# FPV Uhyliant 2.0.35

Test-channel build: the owner's remarks after 2.0.34.

- Map: the station no longer freezes on a long trail; the map adds only new points (it rebuilt the whole
  trail on every telemetry sample).
- OSD reticle and horizon chosen from pictures (MarkPainter.qml draws both); new reticles (tee, chevron,
  diamond), new horizons (roll arc, dotted, side bars); «Небо й земля» removed (a saved one becomes the line).
- Starlink panel: every dish reading (signal, the dish's GPS, attitude: azimuth, pitch, roll, tilt and
  certainty; update), the dish's sky map (obstruction map), OSD tile «Starlink: сигнал і GPS антени».
- The dish's angle to the drone's nose: learned in level flight against the GPS direction of travel (both
  readings of the dish quaternion tried), typed one wins; the sky map is turned nose up with a drone
  silhouette.
- Map arrow: the flight controller's heading only once it matches the GPS direction of travel, else the
  dish's heading (a drone without a compass).
- Not yet verified on the real dish.
