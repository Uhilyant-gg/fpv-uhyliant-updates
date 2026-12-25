# Record in parts (2.1.50–2.1.53), out of docs/notes/video.md on 2026-12-25

Nothing writes parts since 2.1.54; the reading of old parts folders may still need this.

## Record in parts: parts while flying, ONE file after the flight (owner 2026-12-23; the fallback in 2.1.52–2.1.53; NOT WRITTEN since 2.1.54)

**Decision.** The owner chose option «1» of three: parts while flying, JOINED into one file after the flight. Right after
that he asked for the simplest thing, his words: «можна так зробити, щоб просто зберігала на обриві станції ?» — one file
that is simply whole after a crash, no parts. That was checked first (2026-12-24) and **cannot be done with the recorder the
station ships** (Qt's `QMediaRecorder`), measured on the owner's PC by killing the recording process hard at 3, 7 and 12 s:
- MP4 (and MOV, the same writer): never opens after a kill (3 of 3). Its index is written at the end; Qt gives its writer one
  option only (`movflags=negative_cts_offsets`), so a fragmented MP4 cannot be asked for.
- MKV: opens after a kill with every frame up to about the last second, but Qt offers no H.264 for it (MPEG-1/2/4 part 2 and
  MJPEG only; H.264 asked for is ignored): an old software codec for the whole flight. Not taken.
- AVI: opens after a kill with H.264, but the sound track loses its times (the last sound packet stood at 0.01 s of an
  11 s file) and AVI keeps no real frame times. Not taken.
A single crash-safe file needs the station's OWN recorder (PyAV: `h264_mf`/GPU encoder, fragmented MP4): the libraries are
shipped, but it replaces the recording engine (frame conversion, encoder choice per GPU, load in flight). NOT built; a
separate decision. What is built gives the pilot the same thing to look at: one file.

**The two ways, side by side.** Parts + join (built): a crash or power cut costs at most the last minute; the pilot sees one
file, and after a crash one file at the next start; cost: a second copy on the disk for a few seconds after the flight.
Own recorder with a fragmented MP4 (not built): a crash would cost 1–2 s and nothing would be joined; risk: a new encoder
path in flight on every PC, not proven anywhere.

**What was built** (HISTORY: the writing of parts, `PART_S` and `_offer_next` are removed; only the join and `joinLeftovers` remain):
- While recording: parts of 60 s in `<record name>.parts` beside where the record will be (`0001.mp4`, `0002.mp4`, …,
  `parts.jsonl` = each part's first frame on the record's clock, written to the disk at once). The folder holds no file of
  the record until it is whole. Why 60 s: a cut loses a minute at most; every seam runs a second encoder for under a second.
- The seam (no frame twice, none lost, nothing re-encoded): the next part's encoder is started ahead and gets the same
  frames as the part before. Qt refuses frames while an encoder starts (8 frames on CI's Linux): those frames are KEPT
  (`_offer_next`, at most 90 frames and 96 MB) and sent in order, 3 at a time, with their own times, so a part holds every frame from
  its first one, which is a key frame. The join keeps of the part before only the frames older than the next part's first
  frame and goes on from that key frame. Later parts keep the picture size of the record's first frame (a size change in
  flight would make parts that cannot be joined).
- The join (`dvr_join.py`, PyAV = the FFmpeg libraries already shipped for the thermal file; no program, no new
  dependency): packets copied, times moved to the record's clock; the new file is written inside the parts folder, opened
  again and checked (frame count, length, size), gets the time of the last part, moves to its name, and only then the
  parts go. One part = only a rename. Runs in its own thread at Windows background priority, never while a recording
  runs; a new recording cancels it (the half-made file goes, the parts stay) and it is done again after that recording.
  Given up after 15 min. Closing the station waits for it 20 s at most.
- Not joined (the parts stay, nothing is lost, a line says so): no room for a second copy (sum of the parts + 50 MB;
  tried again after the next record and at the next start), frames stored out of order (B-frames), another codec, size or
  sound format between parts, a joined file that fails the check, a timeout. Parts whose header differs but whose size
  is the same are joined (H.264: the part's SPS/PPS go in front of its key frames).
- After a crash or a power cut: 8 s after the next start `joinLeftovers` finds parts folders in the recordings folder,
  the spare folders and the settings' list `dvr/unjoined` and joins what is whole. A part cut by the crash has no index
  and does not open: it is left out and removed (it cannot be repaired by copying), and the line says «Остання хвилина не
  збереглася».
- The record moved to a spare folder (disk full or gone): it is a record of its own there; each folder gets one file.
- What the pilot sees: nothing new. «Запис збирається в один файл…» then «Запис збережено: …» after a flight of more than
  a minute; in «Польотні логи → Відео» a record still in parts is one line: «запис збирається…» or «запис у N частинах»
  with «Відкрити папку» (no «Видалити»). No setting, no question.
- Readers of recordings, checked: the video list and disk figure (`video_library.scan`: parts counted and listed), the
  flight summary's videos and the black box links (`flight_journal.videos`: by the file's name and time; the joined file
  keeps the flight's time), the thermal file (`current_path()` = the file the record will be, so it lies beside it),
  «Запис» settings and the free-disk checks (unchanged: they look at the folder). The thermal file itself is still one
  file written to the end (a crash loses it): not in this work.

**Measured** (owner's PC, 2026-12-24): 20 parts of 61 s, 1080p30, 12 Mbit/s with sound = 1838 MB joined to one 1807 MB
file of 1201 s in 6.2 s at background priority (3.9 s at normal). Real encoder (`h264_mf`): key frame every 1.4 s, no
B-frames, no refused frame at a seam here.
**Seam cost** (owner's PC, 2026-12-24, real Qt recorder, 1080p frames through `QVideoSink` + `LatestFrame`, 5 min, 23
seams, against one file): longest screen-thread stall at a seam 12.0 ms at 60 fps and 6.9 ms at 30 fps (none over 20 ms;
the only long stall, 120–150 ms, is the START of any record, with or without parts); no display frame dropped or late;
every frame taken is in the file (17991 / 17991); record's code per frame 0.06 ms at a seam against 0.04 ms; the encoder's
CPU about doubles for the 0.15 s of a seam (337 % of one core against 183 % at 60 fps; this PC encodes in software, a GPU
encoder is not measured); +250 MB of memory for a moment. A second encoder that starts slowly (5 s) or never: the part goes
on, no frame lost; the 24–36 ms stall found there is fixed (kept frames bounded to 96 MB, sent 3 at a time, freed off the
screen's thread): 6 ms after. An encoder that is always too slow to start = the record stays one part (as unsafe as 2.1.48),
silently. Windows' media engine opens the joined file, gives the right length and decodes pictures at every seam; the
player by eye is the ground check.
**Tests:** `test_dvr_join.py` (seam by frame times and pictures, sound through seams, interrupted join, timeout, crash,
no room, disk full while joining, failed check, B-frames, sizes, headers), `test_dvr_runtime.py` (the end of the file),
`test_dvr_recording_qt.py::test_real_parts_joined_are_one_file_with_every_frame_once_at_its_time` (real encoder and join).
**NOT proven:** a real flight; a real power cut; 60 fps 1080p from the camera through a seam on the flight PC (two
encoders for a moment); the sound's step at a seam by ear (under 1/20 s by the times); a GPU encoder that writes
B-frames (then the record stays in parts and says so); the standard Windows player on a joined file (same writer as
today's file). Ground check: `testing.md`, «Record in parts».

