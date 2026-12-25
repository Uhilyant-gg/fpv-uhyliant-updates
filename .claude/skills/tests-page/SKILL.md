---
name: tests-page
description: Make the owner's check list page «Тести X.Y.Z» after a release - short, yes/no buttons, a note, the result copied as text.
---

# The page «Тести X.Y.Z»

- Only what cannot be checked without the owner's hands or eyes. Whatever the station, the camera, a log or a script can
  tell, check yourself (skill `bench`) and leave out. About 10–12 items; more = merge or drop.
- Items: what changed in this release, then the unchecked ones of the previous page (read the previous page and his last
  result; an item he answered «так» does not come back).
- One item = one action and what must be seen, in simple Ukrainian, in the order he will do them. Say at the top: without
  propellers, do not fly. ARM and motors only together with Claude.
- Take the look and the script of the previous page (`list_artifacts` «Тести 2.1»). A new page needs a new `KEY` for its marks.
  A folded «Пізніше» at the end holds what waits for other hardware or the first flight.
- Create it as a new artifact with that title, put its link into `docs/STATE.md`, give the owner the link in one line.
- His pasted result: «Ні» items go into the plan at once, each with its cause looked up, not guessed.
