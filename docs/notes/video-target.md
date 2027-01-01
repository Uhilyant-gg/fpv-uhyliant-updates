# «Зона», target lock («Супровід об’єкта», before «Захват цілі»), zoom window

Out of `video.md` verbatim (2026-12-25). Newest first; where two entries disagree, the newer one counts.

- «СУПРОВІД»: THE FRAMES BEFORE THE CLICK, AND «IT STOOD AT THE CLICK AND THEN DROVE OFF» (2026-12-29…31, the same
  PR #987, for 2.1.54; NOT released, NOT verified on the drone or the station's live video; where this entry and the
  two below disagree, this one counts). TWO CLASSES the review of the rebuilt judge found, both «worse than with no
  judge, and nothing says so».
  1. A PASSER AT A STANDING THING RIGHT AFTER THE CLICK (the reviewer's grid, tools/target_bench/early.py, 394 scenes):
  the wide look, blind for its first 24 frames, took a passer's motion for the clicked thing's own — 33 scenes of 334.
  CURE: THE STATION WATCHES BEFORE THE PILOT CLICKS. zone_tracker.Histories keeps the last second and a half of
  working pictures of every frame source (`offer(frame, source, tracked)`: also while nothing is followed, whatever
  the frame's own size); the click's frame brings them along and the wide look is shown them first
  (TargetTracker._warm_up), so it knows who moves around the click before the object is judged. The moving thing the
  click fell ON is the object; one whose edge only reaches the click is a passer. THE JUDGE OF MOTION WORKS ONLY WHILE
  THE WIDE LOOK KNOWS (ObjectTracker.judges): with too few pictures before the click (the video's first second, after
  a pause, a time jump, another camera: the history is dropped, never guessed) there is NO judge for the first 24
  frames — the mark goes by the look alone, exactly as with the judge off. `_began` and `Strangers.maybe` are gone.
  The one passer scene that was worse (PASSER_AT_THE_CLICK, (a) of the entry below) now ends 4.8 px off, with the
  judge exactly as without it; its `xfail` is gone, the test asks «never farther off than the look alone».
  2. THE CLICKED THING STOOD AND THEN DROVE OFF (tools/target_bench/stood.py; shows on REAL grounds only: `--stills`
  fox, forest, city — 162 scenes, 54 of them the ones the class was found on; four made-up grounds, 216 scenes, guard
  what they can). CAUSE: `thing_size` measures the smallest blob under the click — a PART of the vehicle (its roof);
  the rest of the vehicle, once it drove, was a stranger at the object: the judge stopped carrying the mark and it
  stayed where the vehicle had stood, or went back there. THE RULES (all in object_tracker.py, each has a unit test
  that fails without it):
  (1) a way born on the object's own trail (where the mark was 10 and 20 frames ago) is the object's doing
  (Strangers._follow); (2) the motion that left the click's place is followed only forward from the farthest it has
  been (`_front`), never back onto what the vehicle left there (ObjectTracker._see_it_leave); (3) the object's own
  way, unseen for some frames, takes up what moves near the MARK, not only where its old speed would have brought it;
  (4) once the object has left, what moves within its reach of where the mark is by now is its motion too; (5) an own
  way becomes a stranger's only when it is SEEN away from the object, not when it is thought to have gone straight on
  while unseen; (6) what keeps its place AHEAD of the mark, on the line the mark goes along, while the mark goes, is a
  part of the object (the vehicle's nose, beyond the reach of the part clicked), never a stranger. Without (6) the
  nose «came» to the object and hid on it, the judge was silent for the rest of the scene, and the look alone took a
  look-alike place of the ground 13–14 px behind (640, forest, a 6-px car that stood 5 s: the last half second 37 %
  held; 80 % now, 100 % with no judge).
  3. THE CAMERA, NOT THE THING (found by a probe of 72 scenes: a standing thing, the camera comes nearer, goes away,
  rolls ±20°). The judge compares the click's place with the first picture after the click for 90 frames
  (Moves._changed). When that picture cannot be laid onto the new one because the camera has come nearer, gone away or
  rolled beyond what the fit takes (a turn or growth over TURN_MOST around a shift that WAS found), the first picture
  is taken anew — this is not «the thing left». When the ground's way itself is not known for the moment (the shift at
  the edge of what was tried: an untold jolt, the mark put elsewhere), NOTHING is read at the click's place in that
  frame and the picture is KEPT: a later frame puts it right (1–3 frames in the unit test). Both have unit tests that
  fail without them. After it the 72 scenes are the same with the judge, blind and with no judge, every one.
  MEASURED ON THE FINAL CODE (2027-01-01, one thread; «held / lost / on a wrong place», % of frames, or scenes):
  early.py (394): silently worse with the judge 0, blind 0. movers.py (216): held 176, lost 6, taken 34 (no judge
  166 / 10 / 40), worse with the judge 0. passers.py (324): object 203 / 2 / 11, point 78 / 1 / 29, the same as with
  no judge, worse 0. stood.py on real grounds (162): judge 66 / 2 / 31, 86 scenes held; blind 65 / 2 / 33, 81; no
  judge 55 / 4 / 41, 57. Made-up grounds (216): 73 / 5 / 22, 134 held; blind the same, 134; no judge 63 / 8 / 29, 94;
  worse 0 and 0. 1280 with history: walker 100, small 99 / 0 / 1, small-shake 97 / 0 / 3, person-near 55 / 0 / 45,
  turn 77 / 18 / 4, grow 77 / 20 / 4; all moving 68 / 8 / 24 (no judge 57 / 8 / 35); still 91 / 3 / 6, roll
  69 / 21 / 10, dark 93 / 0 / 7 (as with no judge). 640: moving 62 / 8 / 31 (no judge 58 / 8 / 35), still 89 / 6 / 6.
  No kind and no scene of 1280 or 640 is worse with history than with no judge. The 9 real videos 91 / 1 / 8.
  TIME, a free PC (the station closed, 7–12 % of the processor busy, Ryzen 5 5600H, one thread, 1280): the reference
  scene (fox, m-mid) 5.1 ms a frame (4.7–5.5 over the grounds; no judge 2.9–3.0); small things and a still thing on
  a detailed ground 7.1–7.8 ms (no judge 3.0–4.8) — over the 6.2 ms aim: the judge's three fits and the wide look.
  The click's frame with history 29–45 ms, once. The frames before the click: 0.16 ms a frame at 1280×720, 0.25 ms
  at 1920×1080, per source.
  WEAK, KNOWN, WITH NUMBERS: (a) a click with no history (the video's first second and a half, after a pause or
  another camera): 1280 small 51 / 0 / 49, walker 58 / 0 / 42, small-shake 15 / 0 / 85 — exactly the look alone;
  640 one scene 5 points under the look alone (small-shake, fox: 92 against 97); stood.py blind — 3 solitary scenes
  of 162 worse than no judge (640 fox 4 px 0.2 px a frame vibe 50 against 94; 640 forest 6 px 94 and 96 against
  100), with history 1 (640 forest 6 px, stood 5 s: 96 against 100); (b) a passer that fully covers the place at the
  very click is the object for the judge (point clicks of passers.py: 29 of 108 taken, the same with no judge);
  (c) a stranger that came onto the object and stays hidden on it keeps the judge silent for up to 150 frames;
  (d) kinds the judge does not help, equal with no judge: m-camo 9 / 20 / 71, m-person 31 / 0 / 69, m-person-vibe
  34 / 0 / 66, person-near 55 / 0 / 45 (city ground the weak one), m-mid-follow 40 / 16 / 44, m-small-yaw
  42 / 5 / 53, m-grow 77 / 20 / 4; (e) 640 small moving things: m-small 26 / 0 / 74, m-walker 33 / 0 / 67,
  small-shake 51 / 12 / 38 (no judge 7, 26, 26 % held); (f) stood.py: city ground 46 % held, 2-px things 40 %,
  vibration 47 % (no judge 35, 32, 36); (g) a roll of ±20° on some real grounds: the look itself holds 21–63 % of
  frames there (fox, city), the same with no judge. NOT VERIFIED: the drone, the station's live video, a weak
  laptop, the second camera's frames.
- «СУПРОВІД»: THE JUDGE OF MOTION REBUILT — STRANGERS, A WIDE LOOK AROUND THE MARK (2026-12-28, the same PR #987, for
  2.1.54; NOT released, NOT verified on the drone or the station's live video; the owner chose this construction after
  the review found the old one giving the mark away). WHY: the review's new grid (tools/target_bench/movers.py, 216
  scenes: the clicked thing GOES and another one overtakes it, comes towards it, crosses its way or rides beside it)
  showed 25 scenes where the mark held without the judge and went away with the other thing with it, nothing said
  «lost». The old judge told «own» from «stranger» in the small search picture by thresholds: a thing on the object's
  own way was within its reach from the first frame it was seen, so it counted as the object's motion.
  HOW (object_tracker.Strangers, _Way): a 96×96 working-px picture around the mark (a sample a working pixel) against
  the same ground 10 and 20 frames ago; up to 6 moving things a frame, each followed as a way of its own (place, speed,
  age, where it began). A way that began at the mark is the object's own. One that began elsewhere, was seen ≥ 4
  frames and went ≥ 2.5 px is a STRANGER: its body is never the object's motion, and is taken out of the fit of the
  ground (a big stranger used to drag the ground's summed way for ~40 frames). «Own» is only the motion that began at
  the click's place and goes on unbroken (the old `_owns/_aliens/calm` are gone). A shake leaves «motion» that begins
  nowhere and goes nowhere: no way, no stranger — told by its cause, not by a threshold. A stranger followed long
  (≥ 20 frames, ≥ 8 px) that is no more seen (ground of its tone, the object's trail, merged with another thing) goes
  on with its speed; when it is at the object or inside another thing the judge around the object is SILENT (= the
  behaviour with no judge) until it shows apart again, at most FAR_KEEP 150 frames.
  THE FIRST ~24 FRAMES AFTER THE CLICK the wide look is blind (Strangers.blind: it needs 2 × 10 + 4 frames). Till
  then what moves beyond the object's reach is held for a stranger, UNLESS the object's own motion began at its place
  first (`_began`), or the wide look already has someone near (`Strangers.maybe`).
  WHAT IS NOT TRUE ANY MORE (said by the entry below and the PR before 2026-12-28): «a motion that came from outside
  never takes the mark» — true only as far as the grids below show; «worse with the judge: 0, has to stay 0» — 0 on
  the movers grid, ONE scene on the passer grid.
  GRIDS (640-px and 1280-px frames, held / says «lost» / taken, the final commit, 2026-12-28):
  movers.py (216): with the judge 172 / 8 / 36, without 166 / 10 / 40; «worse with the judge» (held without, taken
  with) 0. One scene is held without the judge and «lost» with it (a 2-px thing, 1 px a frame, its way crossed: the
  station says «шукаю…», so the grid does not count it). 36 scenes are taken with the judge too — mostly a 640-px
  frame (33 of 144; 1280: 3 of 72), a thing overtaken right over itself (9 of 27) or its way crossed (7 of 27): the
  look gives them away, the judge does not save them.
  passers.py, object (216): with the judge 202 / 2 / 12, without 203 / 2 / 11; bare point (108): 78 / 0 / 30, without
  78 / 1 / 29. «Worse with the judge»: 1 — see (a) below.
  BENCH, the final commit (on the object / lost / silently elsewhere, %). 1280, 68 moving scenes: 66/9/25 (the old
  construction 66/9/25, judge off 57/8/35); walker 100 (was 97), small 9 px 99 (88), small-shake 73/20/7 (74/6/20),
  person-near 67/0/33 (55/20/25), turn 77/18/4, hide 68/30/2, mid 94, mid-roll 77, stop-go 100, grow 58/20/23 (was
  71/20/10), person 31, person-vibe 34, camo 9, mid-follow 40, small-yaw 42; 1280 still (28) 91/3/6, roll 69/21/10,
  dark 93/0/7 — the same. 640 (56 + 56): moving 62/6/32 (old construction 60/8/33: small 4.5 px 12 → 32, walker 49
  → 55; camo 10/20/70 → 10/0/90: what said «lost» is silently elsewhere now; every other kind the same), still 89/6/6
  the same. 9 real segments 91/1/8, every segment as before (track-side 73, flip-over 82, forest 73,
  small-from-above 89, the rest 100).
  COST: NOT MEASURED CLEAN on the final commit: on 2026-12-28 other programs held 30–70 % of the PC's processor.
  Back to back with the old construction under that load (fox m-mid 1280, one thread, medians of three pairs): new
  14.7 / 7.4 / 8.8 ms, old 15.6 / 6.7 / 9.9 ms, judge off 4.4 / 4.0 / 4.3 ms — the same as the old one within the
  noise; the old one on a free PC was 6.1–6.4 ms (judge off 3.3–3.7). The grids at idle priority: movers 5.7 ms with
  the judge, 2.4 without (median of the scenes' medians). The aim «≤ 6.2 ms at 1280 on a free PC» is neither
  confirmed nor refuted; measure with `tools/target_bench/bench.py --width 1280` on a free PC. A weak laptop: not
  measured.
  KNOWN WEAKNESSES OF THIS CONSTRUCTION (they replace (b) and (c) of the entry below; (a) there has new numbers):
  (a) THE ONE PASSER SCENE WORSE WITH THE JUDGE, silently: a standing 3-px thing, the click 5 frames before a dark 4-px
  passer going 0.4 px a frame is right over it (at the click it is 2 px from the thing's middle, half over it). The
  wide look is still blind, the motion at the click's place looks like the object's own beginning (`_began` on the 2nd
  frame), the mark goes with the passer: 66 px off at the end, 4.8 px with the judge off, nothing says «lost».
  `xfail(strict)`: tools/target_bench/test_bench.py PASSER_AT_THE_CLICK. The same passer at 1.2 px a frame is held
  (it was lost before). FOUR CURES TRIED, NOT TO BE REPEATED: plain «beyond the reach = a stranger» (m-small-shake 73 →
  15 %); the same with a «calm» threshold (forest 47); «motion at the place and 2 px beyond the reach = bigger than
  the object» as a condition of `_began` (shake 15); the same where the judge only waits (shake 15) — a small object's
  own motion in the first frames reaches beyond its reach by itself. The coordinator decided 2026-12-28: one described
  scene is accepted, a class of them would not be.
  (b) m-grow 1280: 58/20/23 (the old construction 71/20/10, judge off 77/20/4). Not cured.
  (c) m-small-shake 1280: 73 % over four grounds, but the city one 11 % (lost 78 %: the station says so).
  (d) the judge is silent around the object for up to 150 frames while a long-followed stranger is out of sight at it:
  the mark then goes by the look alone, as with no judge (and with all the look's weaknesses, (e) of the entry below).
  (e) a 2-px thing whose way is crossed (movers, above): «lost» with the judge, held without.
  (f) still an `xfail(strict)`: a 2-working-px thing carried by its motion after the frame's size changed ((d) of the
  entry below). The other old one — a 2-px quick thing after a blind frame — passes now, its mark is taken off.
  (g) a lost object: it is looked for every FIND_EVERY-th frame, and such a frame costs more than a followed one — an
  earlier measurement of this work: every third frame up to ~20 ms (over the 16.7 ms of 60 fps). Under the load of
  2026-12-28 (city m-small-shake and m-grow at 1280, 281 lost frames each): median 5–7 ms, 95th percentile 9–12 ms,
  the longest 15–17 ms. Not measured clean either.
  THE GROUND TRACKER ALONE («Зона», zone_tracker) costs more than on main since the first part of this PR: 3.1 ms a
  frame against 2.5 in test_zone_tracker.test_fast_enough_for_every_frame (its target leaves the frame: 20 of the 59
  frames look for it, and each such search now tries it a second time at another size or turn, FIND_TRIES). The limit
  of that test stays 4 ms; it now takes the process's own time, the best of three passes — beside the other packs of
  tools/check_touched.py the clock on the wall showed 6.5–7.9 ms. THE TESTS of the object tracker are two files
  (test_object_tracker.py, test_object_passers.py: 63 + 1 xfail, as before the split), 100 s and 145 s on this PC.
  NOT MEASURED: a weak laptop; the judge off at 1280 on this construction (the «judge off» numbers above are of
  2026-12-27); anything on the drone or on the station's live video.
  TEST DAY adds to the list of the entry below: a car driving with another one overtaking it and one coming towards
  it — the mark stays on the clicked car; a click on a parked car at the moment a person walks right past it (the
  known weak scene (a): expected to fail sometimes, note how often).
- «СУПРОВІД»: A WALKER AND A SMALL OBJECT — WHAT MOVES OVER THE GROUND IS THE JUDGE (2026-12-26/27, same PR as the
  entry below, #987, for 2.1.54; THE JUDGE WAS REBUILT 2026-12-28: the entry above counts where they disagree; NOT released, NOT verified on the drone or the station's live video). WHY: a small
  object's look is mostly the ground around it, and ground looks like other ground: the look stayed behind or jumped
  to a neighbour (bench at the camera's own 1280 px, judge off: walker 58 %, 9-px car 51 %).
  HOW (object_tracker.Moves; no setting, no button): the picture around the object now against the same ground some
  frames ago and twice as many, and against the picture right after the click (laid on by the ground's known motion,
  fitted ±2 samples — three fits a frame; a sample «changed» only outside what its 3×3 neighbours were). Never added to
  the look's scores. `MOVES = 0` = the first part's behaviour exactly.
  THE RULE (rewritten 2026-12-27 after three reviews; the earlier «a passer is seen COMING» rule `_passing` is gone —
  it held only for the timing of its own tests): «THE OBJECT LEFT» IS PROVEN ONLY BY A MOTION BORN AT THE PLACE IT WAS
  CLICKED (ObjectTracker._see_it_leave). Such a motion begins within the object's reach of that place and is followed
  over the ground frame after frame: a way from its tail to where it is strongest. What moves beside that way came
  from somewhere else: a stranger (a passer, another car). While a stranger is near, and BORN_ALONE 12 frames after,
  nothing is proven and the mark is not carried — a passer crossing a standing object changes its place exactly as
  the object's own leaving would. (Who is a stranger is decided by the wide look now, the entry above.) When the born motion is
  followed alone, the mark is CARRIED by it (`_born`), whatever the look says (carried only when the look was in
  doubt, a slow walker and a small car stayed on look-alike ground: walker 97 → 72 %, small 88 → 76 %). A look that
  has stood on the ground by itself, sure, for a while = it stands: judged anew as at the click. After the judge's
  pictures begin anew (a frame without the ground's motion or the luma, another frame size) the way begins anew too,
  at the place the new first picture has the object (before: the way stayed in the old coordinates and the object's
  own motion was a stranger for the rest of the click); a frame with no picture of what moves carries nothing.
  PASSER GRID (tools/target_bench/passers.py, 324 scenes, a 640-px frame: a standing thing 2–6 px or a bare point, a
  passer 3–8 px, light/dark, 0.4/1.2/4 px a frame, over the place at frame 5/12/20/70, panning, one after another).
  Held / says «lost» / taken: object (216) 204 / 1 / 11, bare point (108) 78 / 1 / 29; judge off: object 203 / 2 / 11;
  «worse with the judge» (held without it, taken with it): 0 THEN; the rebuilt judge: 202 / 2 / 12 and 1, the entry
  above. Most of what is taken is taken by the LOOK (a passer as bright as the object and bigger): the first part's
  weakness, the same with the judge off.
  «MOVES» ONLY ABOVE WHAT CHANGES OVER 85 % OF THE PICTURE (MOVES_AROUND): with the median a roll over a city (ground
  not laid onto itself) passed for motion on a STILL scene (65 → 11 %) and mid objects lost (91 → 81 %).
  BENCH 2026-12-27, THE OLD CONSTRUCTION (on the object / lost / silently elsewhere, %; before = MOVES 0). 1280 (`--width 1280`, 68 moving
  scenes): moving 57/8/35 → 66/9/25; walker 58 → 97, small (9 px) 51 → 88, small-shake → 74/6/20, person-near
  → 55/20/25, person 31 → 31, person-vibe 34 → 34, turn 77/18/4 the same, hide 68/30/2 the same, camo 9 the same;
  1280 still (28) 91/3/6 the same, roll 69/21/10, dark 93/0/7. 640: moving 58/8/35 → 60/8/33 (walker 26 → 49), still
  89/6/6 the same. 9 real segments 91/1/8 the same.
  COST THEN: 6,1–6,4 ms a frame at 1280 on one thread of a free Ryzen 5 5600H (judge off 3,3–3,7; 640: 4,3–4,4 (без судді 2,2)), the owner's choice
  2026-12-27: FULL QUALITY, three fits of the ground a frame. A weak laptop is NOT measured; estimate (one core
  2.5–3× slower) 13–17 ms at 1280 — near the 16.7 ms of 60 fps. The «light mode» (one fit a frame, the other two
  pictures laid on by the kept fit: ≈ 1.75 ms for the judge, walker 100 %, small 87 %, but a worse passer grid and
  shake) is kept on branch `claude/suprovid-light-mode`: NOT merged, the base of a separate future task (automatic
  choice by the PC's speed), do not develop it inside this function's fixes.
  READY-MADE TRACKERS MEASURED AND NOT BUILT IN (2026-12-26, OpenCV TrackerNano / TrackerVit, the same bench):
  NanoTrack equals ours on moving objects overall (1280: 64 vs 62 %), is better on mid and big ones (camo 76–80 vs
  9–11 %, real clips 96–100 vs 91 %), worse on small ones at 1280 (walker 36 %, small car 27 %), in the dark (48–52 vs
  93 %), NEVER says «lost» (score 0.99 on and off the object) and gives the mark to a passer more often (17–23 of 216
  vs our 11 then, 12 now); a click is a point, and no one box size fits all. VitTrack is worse than all (34–60 %). Same time a
  frame (3–6 ms), +17…48 MB to the installer. Possible later only as a helper for objects from 2–3 % of the width.
  KNOWN WEAKNESSES OF 2026-12-27 (each had an `xfail(strict)` test or a bench kind; (a)–(c) have new numbers above):
  (a) `m-grow` 1280 (the object comes 2× nearer): 71/20/10 with the judge, 77/20/4 without: size and look are measured
  once, at the click; the mark holds until ×1.37, then lags. Two cures tried 2026-12-27, none better.
  (b) a click at the very moment a passer of ANOTHER brightness is half over the object (3-px thing, 4-px dark passer,
  0.4 px a frame, over it at frame 5): 29 px with the judge, 3 px without (the first picture has both; `still_there`
  threshold did not cure it: the signal passes through «bare ground» in honest cases too).
  (c) a 2-working-px quick thing (0.9 px a frame) after a blind frame: for the frames the judge sees nothing the end
  of its way stays behind and its own motion returns beyond its reach: a stranger, the mark stays behind (15 px);
  3-px things are fine. Taking the end of the way along with the mark cured it and cost walker 97 → 82 %, grow 71 →
  30 % (a mark going on by a guess drags the end off): taken out.
  (d) a 2-working-px thing carried by its motion after the frame size changed (test_the_frames_own_size_changing…):
  where so small a thing's motion is strongest hops 1–2 px; on the frame the first picture is renewed a false
  strongest place 3 px ahead takes the mark, the hop is taken for speed, the mark goes on as it moved: 16 px off 60
  frames later (before the fix above the judge was simply dead after a size change and the look alone held this
  mark). Two cures tried (the end of the way not moved while the mark is a guess; a hop adds no speed): the first
  broke (c)-like cases, the second did not cure it alone, both together broke look-alike tests: not taken.
  (e) first part's, the same with MOVES 0: a passer as bright as the object and bigger takes the mark by its look; a
  click exactly on a distinct middle of a big object (roof, hatch) measures that middle as the size (9 of 24 such
  clicks end > 30 px off); `rescale()` takes the ratio of widths only (a 4:3 preset change loses the object).
  PHYSICAL LIMIT (not a tuning matter): under ~6 px of the frame's OWN pixels (640 m-small, 4.5 px: 12 %) the look
  is ground and its motion is not above noise and misfit. A figure 9×2.5 px walking 0.26 px a frame (40 m away in a
  1280-px frame): 31 %, «left» cannot be proven in time; a looser threshold broke the real clips. A 1920-px camera
  stream gives 1.5× the pixels: expect the limit farther.
  WEAK STILL: m-person far, small + yaw (42 %), camo (9 %), mid object with the camera following + vibration (40 %).
  TEST DAY adds: click a walking person from ~20 m and from ~40 m, and a small far car: the frame goes with them and
  does not stay on the ground or jump to a look-alike; a parked car with people walking past it: the mark stays on
  the car; roll the drone over still ground with a mark on it: it holds.
- «СУПРОВІД ОБ’ЄКТА» = THE TARGET FUNCTION FOLLOWS MOVING OBJECTS (owner 2026-12-25: new name for «Захват цілі», «має
  вести рухомі об’єкти»; for 2.1.54; NOT released, NOT verified on the drone or on the station's live video). RENAME: every
  user-visible «Захват цілі» / «захват» / «ціль» of the function → «Супровід об’єкта» / «супровід» / «об’єкт» (tile and
  ⚙ in StreamsSidebar.qml, HotkeyList.qml «Відео і супровід», Main.qml, TargetZoom.qml, controller_actions.py, target_look.py
  mode «Вести об’єкт», camera_zone.py info, HardwarePanel.qml); identifiers and the changelog history are as they were;
  «карта захоплення» (capture card) untouched. Line for the release's changelog.json: «„Захват цілі“ тепер „Супровід
  об’єкта“: станція веде об’єкт, на який ви клікнули, також коли він сам рухається (машина, людина), а не лише місце на
  землі. Загублений об’єкт шукає вздовж його руху, у кількох розмірах і поворотах.»
  HOW (option «В», no new setting or button): object_tracker.TargetTracker inside ZoneTrackerRuntime (same thread rules:
  only the tracker's thread touches it; offer() now hands the frame's own luma — a no-copy view of the Y plane — with
  every frame). It runs the ground tracker (zone_tracker.ZoneTracker, unchanged for still ground) and beside it an
  object-sized look taken on the frame's own pixels (thing_size: the smallest blob under the click; Gaussian-weighted
  NCC; prediction = the ground's motion + the object's own; the look renewed in sure frames and anchored to the look at
  the click; hidden = goes on as it moved up to COAST frames, then «шукаю…» and a search along its way at several
  sizes). The station takes the object's place once its look is surely away from the ground point (or the ground
  tracker lost it while the object's look held). ZoneTracker._find_again: each search that does not find the target as
  it was lost also tries one of FIND_TRIES (bigger, smaller, turned ±0.22 rad) and then retakes the look.
  BENCH (tools/target_bench, README_UA.md; before = `was`, origin/main's tracker; after = `obj`): real footage with a
  moving car and a moving drone (two CC BY 3.0 Commons clips, 9 hand-marked segments, `real_clips.json`, found on the
  owner's word «відео знайди в інтернеті, там має рухатися дрон і рухатися об’єкт»): on the object 73 → 91 %, lost
  31 → 1 % (one segment worse: rally/forest 91 → 73 %; 9 short segments are a rough measure, the total moved between
  84 and 95 % while tuning). Made-up moving scenes (14 kinds × 4 stills, known truth): on the object 9 → 58 %, lost
  9 → 7 %. Still ground (56 scenes = 7 kinds × 8 stills): on target 85 → 89 %, lost 9 → 6 %, no scene worse (roll
  56 → 67 %, vibration 88 → 95 %, approach 74 → 82 %). Cost a frame, median on the dev PC: real 2.7 → 3.4 ms, moving
  2.6 → 3.0, still 2.8 → 3.8, p95 up to 6.1 ms; in the tracker's own thread, the newest frame only. NOT measured on a
  weak laptop.
  REVIEW (three looks, PR 975): a standing clicked thing with the same thing beside it — the mark must not go over to
  the neighbour. So the object's look takes the mark only when it WENT away from the ground's place (sure in every
  frame), or, found again elsewhere, when it keeps travelling over the ground right around it (TRAVEL; a jump is not
  travel; also under yaw); a look standing away from a ground place that holds is put back (STOOD). Price: an object
  that set off exactly while it was hidden may stay with the ground tracker. A change of the frame's own size rescales
  the object's state; an error in the object's part never stops the ground tracker.
  WEAK: an object under ~6 px of the frame (7 %), one that looks like its ground (10 %), a walker (27 %), the camera
  following it with vibration (37 %). Its size is measured once at the click (re-measuring crept by itself). A fast
  object hidden in mid-frame can still be reported «за кадром» while it coasts (first 40 frames).
  NOT MEASURED: VitTrack (option «Б») — no onnxruntime wheel for the dev PC's Python 3.15 and no model file; its
  2026-12-17 numbers on still scenes were worse than the template, so it is not shipped.
  TEST DAY (owner, drone on the ground or in the air): click a walking person and a driving car — the frame and the
  zoom window go with them; a car passing behind a tree is taken up again; a click on plain ground or a roof holds as
  before; the tile and ⚙ read «Супровід об’єкта».
- ZOOM WINDOW HELD STILL (owner 2026-12-17, 2.1.35 «проблема змазування це тремтіння картинки в вікні зуму, потрібна
  стабілізація»; NOT released, NOT verified on the drone). zoom_steady.py on the tracker thread (≈2–4 ms a frame): the
  ground's motion around the cut from the frame's full-res luma (phase correlation, then Lucas–Kanade similarity: shift +
  roll + scale to ≈0.05 px), the cut carried with the ground, pulled to the tracker's point slowly for small offsets and
  fast for big ones (+ target drift feed-forward), roll/scale relax back to level; frozen + dimmed when the target leaves
  the picture. The window gets the very QVideoFrame on screen and its pose in one GUI step (zone_tracker._zoom_show,
  zoomChanged) — hidden VideoOutput + ShaderEffectSource of a region + PictureEffect `spin` (counter-roll in the shader);
  falls back to the 2.1.35 cut when no pose (stale 0.5 s, point mode, camera tracker). Image only (FC attitude: MSP every
  3.5 s, useless). tools/target_bench (README_UA.md): window shake 7.5 → 2.6 px/refresh, roll 0.29 → 0.08°; vibration
  scene 13.6 → 2.4 px, 1.15 → 0.07°; real GPU window (zoom_window_live.py) vibration 4.75 → 1.48 px. Weak: very dark
  noisy frame (6.1 → 8.5 px). Test day: hover, vibration, banking — the zoom window still, no stale jumps.
- TARGET LOCK V2 (owner 2026-12-17, 2.1.34 «захват погано тримає ціль, картинка в області зуму ривчата і не чітка»,
  his options Б+В+Г; NOT released, NOT verified on the drone). Measured on tools/target_bench (README_UA.md: made-up
  flights over real frames with the true place known, 48 scenes; real clips without truth). RESULT, 2.1.34 → new: on
  target (≤1 % of the width) 57 → 78 %, lost 41 → 24 %, error 1.03 → 0.59 %, zoom-window shake 4.4 → 1.7 % of its width a
  refresh (camera-led 2.1.34, its tracking taken as perfect: 12.1 %, yaw 21 % on target); still weak: roll ±20° (51 %
  lost), a very dark noisy picture (91 %). Real clips: lost 54 → 46 % (fast FPV: the target really leaves the frame),
  shake 2.1 → 1.4 %; the owner's dark-room recording 2.4 → 0.3 %. Б: the STATION follows the
  target on every decoded frame of the big view; the camera is neither armed nor locked while frames reach the station
  (zone_tracker.can_track: a frame within FRAMES_STALE_S 1 s) — frees ~50 % of the camera's CPU (tracker-cpu-2.1.26);
  the camera's tracker only as the fallback (no frames: lock at the held place; frames back: station takes over, camera
  `off`). Gyro prior NOT built: the station gets FC attitude by MSP once per 3.5 s (msp_runtime POLL_LIVE), MAVLink
  ATTITUDE ≤10 Hz with an unknown delay vs the video; the per-frame motion of the target's surroundings already does it
  (yaw 120°/s scene: 97 % on target). Г: the player tells zone_tracker which frame goes on the screen
  (low_latency_player._tell_tracker → zone_tracker.displayed, just before setVideoFrame); the frame on the video and the
  zoom window take THAT frame's place (Places: exact / between skipped frames / ahead ≤ AHEAD_S 50 ms while the tracker
  is still at it); before, the window took the newest place found, one frame ahead of the picture (shake 12.8 % of the
  window per refresh → 2.2 %). Sharp: the cut is copied at the video's own pixels (copySize) and enlarged by
  PictureEffect (Catmull-Rom + CAS as «Чіткість відео»), not a bilinear ×3 copy. zone_tracker: carried by sure
  surroundings RETAKE_AFTER 4 frames while the patch still half matches (≥ RETAKE_SCORE 0.4) within RETAKE_NEAR 2 working
  px of them = the target turned/grew: the patch takes its look there (before: «lost» after 45 frames on a roll or coming
  closer). В: VitTrack (OpenCV zoo, ONNX Runtime DirectML, 3 ms GPU / 3.6 ms CPU) measured and NOT shipped: alone 35 %
  on target / 57 % lost / jitter 10.5 % vs template 68 / 38 / 3.8 (dark-room recording jitter 10 % vs 0.2 %); as the
  template's helper where it is lost: identical to the template on all 48 scenes; ~25 MB of onnxruntime for nothing.
  Kept in tools/target_bench/neural_tracker.py for the owner's flight recordings (option А). Not done: aiming on the
  displayed frame (the tracker starts on the next decoded one, 10–30 ms newer: holding decoded frames could starve the
  hardware decoder). Test day: capture in hover, sharp yaw, roll, approach; the zoom window steady and sharp, ⚙ line
  «ціль веде станція»; camera CPU with the capture on ≈ off.
- ZOOM WINDOW WITH THE CAPTURE (owner 2026-12-16 «при виборі цілі вікно зуму не з'явилося», his choice «Разом із
  захватом»; NOT released, NOT verified on hardware): TargetZoom.qml in the flight screen (and the detached main window)
  opens with every capture (right click or the channel-9 switch) and closes with the release; no toggle, no «Зона»
  trigger/settings/ZoneNotice. A ShaderEffectSource of the main VideoOutput (the decoded frame's own pixels on the GPU,
  the item's own wheel zoom/effect left out, «Антитуман»/«Чіткість» put on again) cropped around zoneTracker.shown:
  follows the target in «Стежити», stays on the point in «Точка». ×3 default, wheel over it ×2…×8 (targetLook.zoom,
  remembered). Corner `auto`: the top corner opposite cameraPip.corner first, then the least covered one (thermal ×100,
  the target, OSD «osd-» tiles, flight bar/side panel/tool buttons/extra windows), re-checked every 1 s with hysteresis;
  a left drag → nearest corner kept (targetLook.zoomCorner) unless the thermal picture is moved under it. Right click
  on it = release (camera_zone.click). In the recording and the broadcast only «як на екрані» since 2026-12-24
  (RecordComposite.qml). Test: test_target_zoom_qml.py.
- CAPTURE REDESIGN (owner 2026-12-16; NOT released, NOT verified on hardware; station PR + firmware PR #58, the
  coordinator pins the new Uhiles): «Зона» removed from the station (window, notice, Z key, settings, autozoom; the
  firmware's PiP window code stays, the station turns it off if found on). Mouse: left = nothing (wheel zoom and drag
  stay), right = capture / release. Channel-9 switch wins: middle = capture at the centre, up = release, down = mouse
  (ControllerActions.mouseMayCapture; no radio = mouse). Setting «Що робить захват» (target-look.json `mode`):
  «Стежити за ціллю» (camera tracker + ROI on it) / «Точка на екрані» (fixed frame, no tracker, ROI there); OSD word
  «Ціль»/«Точка». ROI cause: the encoder refused rects reaching the partial last CTU row (720 not 32-aligned) — fixed
  in firmware; new `pt=1&x&y` place query (older firmware 400 → the station stops sending it). Test day: ROI on the
  drone (status roiOn true), both modes, switch vs mouse.
- CAPTURE WITHOUT ROI (owner E3822A 2026-12-16, 2.1.29 «захват робить перешкоди в районі цілі і не виводить
  зображення»): the stream recorded on the camera (Waybeam record/start into a 64 MB tmpfs), same scene, «Точка» in the
  middle. Any ROI QP change (-2…-6) at 100 kbit/s 10 fps, 1.3 and 3.7 Mbit/s 30 fps: the 256×256 box got 2–5× more
  grain flickering frame to frame (the IMX335's noise indoors, gain 3.6×, 3DNR off) and the rest of the frame stopped
  updating (frame-to-frame change 1.1 → 0.03 at 1.3 Mbit/s): SigmaStar's rate control pays for the box by raising the
  whole frame's QP ~1:1 (Waybeam HISTORY roiQp). Fix: no ROI for the capture. Station: never sends `pt`, a camera with
  roi≠0 saved gets `roi=0` once (with enabled=0&swap=0); ⚙ info lines about «якість у рамці» gone. Firmware: capture QP
  change UH_ZONE_CAP_ROI_QP 0, default roi 0. Verified after (roi=0 on E3822A): frame on = frame off (box grain 0.37 vs
  0.36, rest updates). Shared notes capture-roi-before-after.png.
- «ЗОНА» НА КАМЕРІ (owner 2026-12-10; NOT released, NOT verified on hardware): the camera crops the zone from the
  sensor (IMX335 field 2592 px) with VPE port1 and lays it as a window INTO the main video before encoding (MI_RGN
  handle 8, RGB565; encoder ROI index 7, QP −6): one stream, the zone is in the recording and the broadcast. Firmware
  PR fpv-uhyliant-firmware#33 (uh_zone, GET /api/v1/zone + UDP 127.0.0.1:5771 for the agent's fast path later; image
  v0.2.14, to pin). Station camera_zone.CameraZone (cameraZone): polls /api/v1/zone, the «Зона» tile switches the
  camera's window, its ⚙ = zonePopup (on/off, ×2–8, size 15–50 %, corners; dragged in «Розставити OSD»:
  CameraZoneFrame → place=free; «Поміняти місцями» = the zone full screen, capped at the sensor's own detail ≈2×);
  zone_tracker follows the right-clicked ground and the target goes with its speed (≤5×/s through the agent's
  bridge, sent 0.12 s ahead; the camera extrapolates ≤0.3 s); the camera moves the window aside from the target and the
  USB picture by itself; USB first: «usb-swap»/«usb-priority»/no overlay → the station's own zone window opens by itself
  (extra_windows.zone_elsewhere; an image without the zone = as before). Tracker never matches inside the camera's
  window (mask). e2e 10d++++. BLACK WINDOW on the owner's drone (2026-12-10, 2.1.9 + 0.2.14; fixed in firmware PR
  fpv-uhyliant-firmware#41 → image v0.2.16, to pin; NOT verified on hardware): port1 frames were read by MI_SYS_Mmap per
  plane, the kernel refused every chroma map (logread «MI_SYS_IMPL_Mmap») → nothing drawn; the RGN canvas was taken and
  not given back on that path, then quick resizes → CPU MMU faults (ClientId 0x70) and Waybeam died (not restarted).
  Now uh_zone_planes reads through GetBuf's own mapping (pVirAddr), canvas always given back, 2 s without a picture =
  window off «no-picture» → the station's own zone window (camera_zone PROBLEMS); status pics/picErr. uh_pip's tap had
  the same mapping. Same PR: a new window size is made only after it stood 0.6 s; uhwbwatch (S96) starts a dead Waybeam again (1, 2, 5, then every 10 s, logged); the station's «Зв’язок» says «чекаю, чи камера запустить його знову», after 20 s «…вимкніть і ввімкніть живлення камери» (link_doctor SERVICE_DOWN_LONG_S). Agent type 6 DONE (2.1.14, NOT verified on hardware):
  the target every tracked frame (x, y, vx, vy, flags off; its own sequence, never the controls') → the agent passes it
  at once to uh_zone's UDP 127.0.0.1:5771 (zone= in its config, default the encoder's host); status metrics line
  «uh_zone_fast <fwd> <old>» = camera_zone uses it (first target after a pick still via the bridge for the state), else
  the bridge ≤5×/s. e2e 10d+++++ measures before/after. Firmware: no change; the image's uhagent to bump later. Test day: the detail at 4–8×, CPU/MMA with the USB picture too.
  Changelog line: «Зона тепер у самому відео: камера вирізає вибране місце з повної роздільності сенсора й кладе його
  вікном у той самий потік (видно в записі й трансляції); збільшення, розмір, кут і «Поміняти місцями» — у ⚙ плитки
  «Зона».»
- ONE ZONE WINDOW, ONLY A TARGET, 4 CORNERS (owner 2026-12-10, 2.1.12 + 0.2.16: «вікна призумлювання 2, потрібно
  залишити 1, яке з камери … щоб воно не гуляло по екрану … прибрати щілинки», then 7 decisions; version 2.1.13; NOT
  verified on hardware): the station's own zone window is GONE (zone_elsewhere / setZone / tracker-in-window / overview /
  «no-picture» stand-in removed; the zone is no extraWindows source); a camera that cannot show it (older image, USB
  first, no-picture) → camera_zone mode «problem», the zone ⚙ says why, video untouched. The zone shows ONLY a target:
  right click (cameraZone.aim, nothing while the tile has it off) → hasTarget, the tracker starts (trackingChanged), the
  window opens; tracker lost ≥ LOST_GRACE_S 0.8 s / right click on the window / Esc → clearTarget (off=1); enabling sends
  off=1 too (no stale target). Target under the window: zone_tracker coasts with its speed (COAST_MAX 150 frames), brackets
  keep marking it. Size 20–50 %, zoom ×2–×6, corners only (older camera values corrected once, free → nearest corner).
  Wheel over the window = zoomBy, remote: «zone» switch + «zoneZoom» axis (controller_actions AXES). «Зона» tile in the
  side panel's bottom group (sideZone). Firmware PR fpv-uhyliant-firmware#42 → image v0.2.17 (to pin): never moves aside,
  corners flush, no frame, size/zoom clamped, free → nearest corner. CameraZoneFrame: drag → nearest corner. Virtual camera
  Zone follows 0.2.17. Render: shared notes zone-flush-before-after.png.
  SHARP WINDOW (owner «чітке не замазане»): bench (shared notes zone_sharp_bench.py, real FPV clips, x265 like the
  camera): the window's ROI is what matters — 2 Mbit/s: no ROI VMAF 64, −6 93, −10 98 but the rest of the frame
  68 → 56 → 37; so −6 stays. RGB565 costs ≈1 VMAF. Firmware #42: window drawn every stream frame (≤60), Bayer
  dither in RGB565, status roiOn; ⚙ info says «кодер не дав вікну більше бітів» / «без нових деталей» above native.
  Test day: roiOn on the SSC30KQ (if false the smear is that), the window at 1 Mbit/s.
- TARGET LOCK FIXED (owner's recording 2026-12-10 «ремонтуй захват правою кнопкою»: dark room, one lamp, drone held
  by hand; the zone slid off the clicked box onto the plain lit wall, 14 % of frames on target; NOT released, NOT verified
  on hardware): zone_tracker matches band-passed texture (_bandpass, the lamp's slope out), finds the target's 96 px
  surroundings first (half size) and matches the patch only near where they put it; unsure = carried by them, nothing
  learnt; the patch learns only where its look at the click still matches («template drift»); under the window only the
  surroundings; out of the frame = lost. Replay of the recording: 14 % → 97 % of frames within 8 px.
  Same PR, owner 2026-12-11 rules: capture with the LEFT button (right click on the video does nothing); left click on
  another object = new capture, on the held one (≤3 % of the width, RELEASE_RADIUS) or on the zone window or Esc =
  release; lost inside the frame = amber «шукаю…» with NO time-out; out of the frame (tracker.outside) = «ціль за кадром»
  OUT_S 2 s, back = taken up again, else released; a click on plain ground still captures nothing (LOST_GRACE_S). Box
  (ZoneBrackets): thin corners only, 1.5 px, 60 %, faint dark edge, arms max(4, 15 %), FIXED size = 1 × 1 m at 40 m
  through lensHfovDeg 120 (0.72 % of the width ≈ 14 px at 1920), min 12 px, × the main video's wheel zoom; state label
  beside it. The zone's «Поміняти місцями» removed (camera_zone sends swap=0 once to a camera that kept it). Changelog
  lines (given to the coordinator for 2.1.16): «Захват цілі тепер лівою кнопкою: клік на об’єкт — станція тримає його,
  поки ви не клікнете на нього ще раз (або Esc); клік на інший об’єкт — захоплює його. Ціль загубилась у кадрі — станція
  шукає її скільки треба («шукаю…»); вийшла з кадру — 2 с «ціль за кадром», потім відпускається.»; «Рамка цілі маленька й
  ледь помітна: лише тонкі кутики розміром як ящик 1×1 м з 40 м, не заважає дивитись.»; «Захват тримає ціль і в темному
  приміщенні з лампою, і коли дрон смикається: рамка більше не з’їжджає на освітлену стіну.»; «У вікні зони прибрано
  кнопку «Поміняти місцями».»
- TARGET LOCK FROM THE RADIO (owner 2026-12-15, ONE channel, 3-position switch; NOT verified on hardware): controller_actions
  action «target» («Пульт», channel found by itself from the movement). Owner's words «середина захопити, вверх вимкнути»:
  MIDDLE = capture what is under the screen centre (VideoZoom.pickCentre = a click there, zoom/pan counted, pickEnabled
  rules) on ENTERING it (edge, target_steps); UP = release; DOWN = neutral, changes nothing. The zoom window follows
  «Показувати зону при захваті», not the switch. A flight starting with the switch in the middle captures nothing.
  Tile «Захват цілі»: tiny position word + hint (targetPosition).
  Changelog: «Захват цілі з пульта: один трипозиційний тумблер — посередині захоплює те, що під прицілом, вгору
  відпускає ціль, вниз нічого не міняє; канал станція знаходить сама.»
- «ЗАХВАТ ЦІЛІ» TILE + ⚙ (owner 2026-12-11 «додай кнопку для вмикання функції, налаштування форми захвату та розміру»;
  NOT released, goes with 2.1.16; NOT verified on hardware): target_look.TargetLook («targetLook», ACCOUNT_DATA/
  target-look.json, station-wide): enabled (tile «Захват цілі» under «Зона», key T; off = Main/PrimaryVideoWindow
  pickEnabled false, a held target released via released → camera_zone.clearTarget), shape corners (default) / frame /
  circle / cross / dot (TargetMark.qml, used by ZoneBrackets and the ⚙ preview), size in «ящик N м з 40 м» (0.25–8,
  presets 0,5/1/2/4, default 1; side = N/2/40/tan(60°) of the width, ≥12 px), opacity 20–100 % (60). ⚙ = targetPopup in
  StreamsSidebar, NO preview (owner «живий перегляд не потрібно»: changes show on the video), «Як із заводу». Changelog
  line in 2.1.16.
  ONE TILE (owner 2026-12-11; NOT released, goes with 2.1.17; NOT verified on hardware): the «Зона» tile and zonePopup
  are GONE; targetPopup holds «Показувати зону (збільшення) при захваті» (target_look.zone, default on, Z, the remote's
  «zone» switch; off = camera_zone.setZoneWanted(False): the target is tracked here, only the mark (markOnly), the
  camera's zone switched off and sent no target), the zone's Авто/zoom/size/corner, then the mark: shape, colour
  (target_look.colour green default / white / yellow / cyan / red), size as a slider only, opacity; no «Як із заводу».
  «Біля прицілу не захоплює»: a click within the old RELEASE_RADIUS 3 % of the width (4× the 14-px mark) of the held
  target released it and captured nothing; now only a click on the mark (max(1 %, sideFraction)) releases, and a click
  on a searched («шукаю…») target captures anew. QML passes a centre click (checked with the reticle/horizon shown).
- «ЗОНА» СТЕЖИТЬ ЗА ЗЕМЛЕЮ (owner 2026-12-07; NOT released, NOT verified on hardware): zone_tracker.py follows the
  right-clicked ground in the main video (gray 320 px wide, a 40 px patch, FFT normalised correlation near the
  predicted spot, the patch learns slowly while sure; ≈1.3 ms a frame, own thread, fed by the primary
  LowLatencyPlayer only while the zone window is open; numpy added to requirements). Point leaves the frame / poor
  match → the zone stands on the last good spot, «ціль втрачено», looked for over the whole frame every 3rd frame
  (found again only when ≥0.85 sure). Corner marks └ ┘ ┌ ┐ on the main video (ZoneBrackets.qml, also the second-display
  main and the setup photo; fit/fill via contentRect, the main wheel zoom applied) lie on zoneTracker.shown, which
  the zone window publishes from its own zoom (no lag); amber when lost. Full-screen zone: a small overview of the
  whole frame bottom-right with the zone's rectangle. Test day: real flight footage, CPU on a weak laptop, plain fields/water.
  NO SHAKING WHILE HOVERING (owner 2026-12-08, his recording: the hanging drone sways up to 13 working px a frame
  at «Авто» 10 fps, the zone shook and slid along a door edge by tens of px; NOT released, NOT verified on hardware):
  the zone's cut is the place found in the very frame it shows (places kept by frame time; FrameMirror.mirrored →
  zoneTracker.showFrame; the old 30 Hz notify throttle could drop the last place); SteadyPoint follows the found point
  exactly and holds only within ~3× the match's own error (from the NCC peak: ERROR_K·√((1−score)/curvature) across,
  along = how far the match slides with the same score; ≥16 px = a plain edge, nothing taken along it; among equal
  matches the nearest one wins); the patch learns at the zone's place along an edge. Replay of the recording (points
  without the station OSD): horizontal jerk in the zone 42–46 → 1–3 screen px. Picture: shared notes
  zone-steady-before-after.jpg. Test day: the zone on the owner's drone hovering and in flight.
- TARGET TRACKER ON THE CAMERA (owner 2026-12-15; station #633 + firmware #52; NOT verified on the drone): at a capture
  (click, or the radio's middle position) the station sends only the point and the age of the frame the pilot saw
  (type 6 with a 6th value: `lock=1&x&y&age`, age = LEAD_S + rtt/2); while «Захват цілі» is on it sends `arm=1` every
  1 s (the camera keeps 16 grey frames, so the capture lands on the frame the pilot clicked and is fast-forwarded).
  The camera's uh_zone thread runs uh_track_core (a port of zone_tracker.ZoneTracker, same constants and rules) on
  324-px grey frames of VPE port1 (window on: port1 alternates the whole field / the window's crop, frames told apart by
  8×8 signatures); 10 % CPU token budget; out of the frame 2 s = released on the camera too; `/etc/uhtrack-off`. Each
  tracked frame → `trk s x y q n` → agent → type 0x86 to the pilot's station → camera_zone: the box, «шукаю…»,
  «ціль за кадром» follow the camera; the PC tracker keeps running beside it and leads when the camera refuses (plain
  ground, USB picture took port1) or is silent > 1 s (CAM_STALE_S). Agent metric `uh_zone_fast fwd old trk` (3rd number =
  capability). Zone ⚙ info: «ціль веде камера (процесор N %)». Status JSON `trk {s,x,y,q,cpu,fps,m,e}`.
