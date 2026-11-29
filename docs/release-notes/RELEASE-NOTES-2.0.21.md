# FPV Uhyliant 2.0.21

Test-channel build: updates reach the station again.

- The signed update manifest points at the real download again (a placeholder had replaced the
  address since 2.0.11, so stations could not download updates).
- The release pipeline refuses a manifest whose download address is not a real host name, and
  the station refuses such an address too.
- The station reads the update manifest from both the web page and the repository and takes the
  newest correctly signed one, so a stale page can no longer hide a release.
- Everything from 2.0.20 (OSD presets and arranging, devices window, no title bar, no simulation).
