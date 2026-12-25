---
name: release-station
description: Release a station version (and the camera firmware of the same number) to the test channel. Only the coordinator session, only on the owner's explicit word for that version.
---

# Release X.Y.Z

Always, without exception: the owner said «випускай» for this very version, and nothing of his is unanswered or announced.
Also: every side session is finished; the previous «Тести» page has his result; at most one release a day. Only for an urgent
repair (he cannot fly, or the station does not start) these three may be missing. Otherwise stop and remind him in one line.

1. **Firmware first.** In `fpv-uhyliant-firmware`: `python tools/sync_agent.py`, merge, tag that commit `vX.Y.Z` (the tag gives
   UHYLIANT_VERSION). Start it as soon as the last firmware change is merged, beside the station's work.
2. **Nothing else may slip in.** `gh pr list --json number,autoMergeRequest`: no other pull request waits for an automatic merge
   (`gh pr merge N --disable-auto`; write their numbers down), and nobody merges until step 5.
3. **Release pull request**, only: `VERSION.json`, `src/app/version.py`, `src/app/changelog.json`, `src/app/firmware_pin.py`, and the notes
   (`docs/notes/releases.md`, `docs/STATE.md`). Any other file = the full matrix instead of the short path (about 5 min). Values only in the two
   Python files. `changelog.json` is for the pilot: simple Ukrainian, what changed for him.
4. Merge it (skill `merge`). Wait until main's verify is green for this commit; red = repair first. Then `git fetch` and look: the tip
   of `origin/main` is exactly the release commit. Something newer there = it would go out too: ask the owner.
5. `gh workflow run automated-ota.yml --ref main -f version=X.Y.Z -f channel=test -f notes="…"`. Watch it in the background. It checks main
   again (E13), builds, signs, deploys the cloud and publishes. Failed after the tag: «Re-run failed jobs», not a new run.
   Once it runs, `python tools/ci/pr_gate.py go N` again for each number of step 2.
6. Check what was published: `test/release.json` in `fpv-uhyliant-releases` has X.Y.Z, and the package's sha256 is the one in it.
7. Sound on the PC (`C:\Windows\Media\tada.wav`, three times) and a push notification.
8. `docs/notes/releases.md`: run id, commit, pull requests, what is NOT verified. `docs/STATE.md`: the new state. Then the skill
   `tests-page`, and the bench (skill `bench`) before the next big step.
