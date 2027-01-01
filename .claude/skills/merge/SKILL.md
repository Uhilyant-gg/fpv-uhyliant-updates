---
name: merge
description: Bring finished work into main - local checks, draft, independent review, ready, automatic merge. Use for every pull request of this repository, from the first push to the merge.
---

# From a finished change to main

1. `python tools/check_touched.py` until it says ALL GOOD; run it in the background, with the agent it takes about 3 min. It formats, runs the tests of the changed files and, when the
   camera agent changed, the real agent's tests in this PC's Linux. The full suite is CI's.
2. Commit, push, `gh pr create --draft`. A draft runs only the Linux tests and can never be merged. Keep it a draft while
   anything is unfinished, a question to the owner is open or the coordinator said «do not merge».
3. Risky code (controls, camera agent, network, cloud, updates; the list is `RISKY` in `tools/ci/pr_gate.py`): give the pull
   request's number and what the change must do to the agent `reviewer` (a fresh one, without your conclusions; no `model` in the call: its own file says Opus). Fix what it
   finds; a big fix = a second look. Then `python tools/ci/pr_gate.py reviewed N` writes the mark. Never write the mark
   without the review: it is the only second pair of eyes this code gets. Say in the pull request what was found.
4. `python tools/ci/pr_gate.py go N`, never `gh pr ready` or `gh pr merge` by hand: it asks both rules now, opens the pull request
   for the full run and switches GitHub's automatic merge on. It refuses a commit with a green «verify» of an earlier run, because
   GitHub would merge that at once: make a new commit (`git commit --allow-empty`), push, again. Then do not wait in a loop and
   do not ask for the state again and again.
5. Red? Read the failed job (`gh run view RUN --log-failed`), fix, push. A new commit in risky code needs a new review.
   «Main is green» red = main itself is broken. Repairing main: `gh pr edit N --add-label fix-main`, re-run the failed job. Any
   other change waits; it is checked again by itself when main is green.
6. The full Windows suite runs only on main, after the merge. Main turned red after yours = repairing it comes before
   everything else.

Update the branch from main only when they conflict (owner). To stop a merge that waits: `gh pr merge N --disable-auto`.
Never push to main, never force-push it, never merge past a red check.
