---
name: release-station
description: Release a station version (and the camera firmware of the same number) to the test channel. Only the coordinator session, only on the owner's explicit word for that version.
---

# Release X.Y.Z

Before anything: the owner said «випускай» for this version; nothing of his is unanswered or announced; every side session is
finished; the previous «Тести» page has his result. At most one release a day. Exception: an urgent repair (he cannot fly, or
the station does not start). If one of these is missing, stop and remind him in one line.

1. **Firmware first.** In `fpv-uhyliant-firmware`: `python tools/sync_agent.py`, merge, tag that commit `vX.Y.Z` (the tag gives
   UHYLIANT_VERSION). Start it as soon as the last firmware change is merged, beside the station's work.
2. **Release pull request**, only: `VERSION.json`, `src/app/version.py`, `src/app/changelog.json`, `src/app/firmware_pin.py`, and the notes
   (`docs/notes/releases.md`, `docs/STATE.md`). Any other file = the full matrix instead of the 2-minute path. Values only in the two
   Python files. `changelog.json` is for the pilot: simple Ukrainian, what changed for him.
3. Merge it (skill `merge`). Wait until main's verify is green for this commit; red = repair first.
4. `gh workflow run automated-ota.yml --ref main -f version=X.Y.Z -f channel=test -f notes="…"`. Watch it in the background. It checks main
   again (E13), builds, signs, deploys the cloud and publishes. Failed after the tag: «Re-run failed jobs», not a new run.
5. Check what was published: `test/release.json` in `fpv-uhyliant-releases` has X.Y.Z, and the package's sha256 is the one in it.
6. Sound on the PC (`C:\Windows\Media\tada.wav`, three times) and a push notification.
7. `docs/notes/releases.md`: run id, commit, pull requests, what is NOT verified. `docs/STATE.md`: the new state. Then the skill
   `tests-page`, and the bench (skill `bench`) before the next big step.
