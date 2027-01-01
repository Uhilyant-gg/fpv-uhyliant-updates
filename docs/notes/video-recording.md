# Recording, broadcast, sound

Out of `video.md` verbatim (2026-12-25). Record in parts (nothing writes parts since 2.1.54) is in
`docs/archive/RECORD_IN_PARTS_2026-12.md`.

- THE FLIGHT'S JOURNAL SURVIVES ITS DISK (audit 2026-12-31, findings 2, 3, 4, 6; for 2.1.54; tests only, not on the station or drone).
  `flight_files.py`: a thread for each folder; a failed write is tried again every second, after 3 in a row or 3 s without an answer the
  whole flight goes to `black-box-spare`; at the end its own folder is written anew from memory. The screen waits 4 s at most for both writers. Said in flight (`blackBox.notice`) and in the summary, which opens
  after every flight. `ControlNotice` tells the screen before it writes. `Recorder.close()` never waits longer than its timeout.
  A recorder file with a damaged end is read up to the damage.
- FLIGHTS ARE KEPT BY SIZE, NOT BY COUNT (audit 2026-12-31, finding 7; tests only, not on the station). `flight_keep.py`:
  `KEEP_BYTES` = 2 GB for the whole folder (decided 2027-01-01; one constant). Over it the oldest runs whose
  controller said «off» all along (never silent over 20 s: 141 of the owner's 172) go first, then the oldest with ARM or with ARM unknown (CRSF does not tell it); never the running one, one
  written to in the last hour, or a folder with somebody's own files in it (they are not counted either). Order of arrival is in
  `order.json`, so a PC clock set back does not make the newest flight the oldest. After the flight, in the «flight-after» thread. Measured on the
  owner's folder (read only): 200 flights = 267 MB, 17 with ARM. 1500 imitation flights: 0.35 s, the first look at ARM 2.5 s.
  The detail's own limit (50 flights, 500 MB) stays. Same change: an infinite value no longer ends the detailed record; the chart
  of a late recorder is drawn when it ended (independent review 2026-12-31: nine defects in two looks, all fixed).
  A flight with `link.jsonl.gz` (the link recording of a test day, `UH_LINK_RECORD=1`) is never deleted and that file is not counted: by hand only.
  Third review 2027-01-01: two stations trimming one folder look anew before every deletion; a junction or a symbolic link is neither
  counted, pruned nor deleted; only exact names are the station's own; this process's flights stay an hour by `time.monotonic()`;
  a trimming that hangs is not joined by a second one; what is left of a deletion (`~removing …`) is not counted, only tried again. «Видалити» renames first too: all of the flight or nothing. A read-only file keeps its flight from the trimming, not from «Видалити».
- THE SPARE RECORDER RUNS IN A PROCESS OF ITS OWN, QT'S RECORDER IS GONE (2026-12-25, for 2.1.54; NOT flown, NOT on the drone).
  Up to 2.1.53 a record whose encoder failed went on in Qt's recorder inside the station, and that one can crash its process
  (CI job 159766229047, exit −11; «The crash» below): the end of the controls. Now (`dvr_spare.py` in the station, `recorder_helper.py` in the helper):
  · `DvrRuntime._fall_back` starts `FPV-Uhyliant.exe --recorder-helper` (dispatched first thing in `main.py`: no Qt, window, settings
    or network), sends it the pictures and the sound through its standard input, and it writes the same crash-safe MP4
    (`record_writer.py`, shared with `dvr_own`). First the pictures the failed recorder gave back, so none is lost at that change.
  · Encoders: `h264_mf` (Windows' own, software), then the graphics card's, last FFmpeg's `mpeg4` (LGPL, needs nothing of the
    PC), without those that failed in this record or in their trial. No trial here: Qt's recorder had none either.
  · The helper crashes, is killed, or no picture comes out for 5 s: the next helper with the next encoder and a new file (4 at
    most); the cut file is mended after the record. No encoder left = the record stops: «Запис перервано. Збережено: …».
    Said in flight: «Запис продовжується в новому файлі.»; after it «Запис збережено у двох файлах: …». Black box: `record-fallback`.
  · A helper that is too slow gets fewer pictures (what waits: 180 pictures and 512 MB at most, never over a quarter of the free memory; 10 s after its
    start 60 pictures and 192 MB); the screen's thread only puts a reference in a line.
  · No orphan: the station's end of the pipe is its life, and one step longer than 20 s ends it by a guard outside Python.
    Priority: Windows' ordinary class, below the flying station's. No «program stopped working» window.
  · Why not a second try inside the station: it helps when an encoder says no, not when native code crashes (a driver's access
    violation cannot be caught in Python). THE STATION'S FIRST RECORDER STILL RUNS SUCH CODE INSIDE THE STATION (`dvr_own`: NVENC, AMF,
    Media Foundation; also its trial before REC). `dvr_runtime.OWN_RECORDER = False` puts every record into the helper; not
    decided, not measured in flight.
  · Records are not written in parts any more and the code that wrote them is removed; the join (`dvr_join.py`) stays for parts
    older versions left.
  · The crash: seen again on Linux with Qt's recorder, 1 of 80 and 1 of 240 runs (0 of 1800 on GitHub's runner). Native stack: the main
    thread delivers a posted Qt event (`sendPostedEvents` -> `QGuiApplication::notify`) while the station closes after a record.
    That looks like an object already destroyed; WHICH one is not proven, and it was never seen on Windows.
  · Found on the way, IN THE STATION'S FIRST RECORDER TOO: 17–24 of 40 recorder objects were destroyed on the recorder's own thread,
    which Qt forbids (the same kind of fault; not proven to be that crash). `record_threads.py`: both recorders are kept until their
    threads are gone and are let go on the screen's thread; 0 of 52 now. The encoder itself is
    freed on the recorder's thread (on the screen's it stopped the picture for 40–60 ms at the end of a record; now under 1 ms).
  Measured on the owner's PC, 1080p60, real encoders, test folders, 2026-12-25, quiet PC (later the same day with other programs at 40–80 % CPU:
    hand-over at most 3.7 ms, control beat at most 32 ms, both before and after `record_threads.py`):
  · A picture's hand-over on the screen's thread: median 0.15 ms, at most 0.7 (the first recorder: the same, at most 0.86).
  · The first recorder fails -> the spare one: no picture lost, 17 ms between the files = one ordinary step.
  · The helper crashes or is killed: 19–20 pictures lost, 0.34–0.36 s; all files play. A 4 ms control beat: at most 13.4 ms.
  · The same with 12 busy processes on the 12 threads: hand-over at most 1.1 ms, control beat at most 18.5 ms, screen step at most
    48 ms, 0.53 s lost at a kill; the slow helper left out up to half of the pictures.
  · Memory: the station 273 -> 450 MB during a record, the helper up to 394 MB.
  · The same access violation inside the station (2.1.53's way) ends it with its controls; in the helper the controls go on.
  Tests: `test_dvr_spare.py` (a real access violation, kill, hang, no start, the station killed), `tools/check_spare_recorder.py` (the
  packaged program, in «Windows first-run acceptance» on every PR).
  NOT verified: the whole station with a camera, a real failure of a driver, a weak PC, an antivirus that holds the helper back.
- THE RECORDING AND THE BROADCAST SHOW WHAT THE OPERATOR SEES (owner 2026-12-24: «запис і трансляція має показувати те, що бачить
  оператор, приховує тільки системну інформацію»; replaces «what they carry never follows the swap» of 2026-12-16; NOT released, NOT
  verified on the drone). `RecordComposite.qml` (was inside Main.qml): the big picture and the windows in their places, also after a
  swap; the picture size never changes. Hidden always: bars, menus, panels, notices, and of a window its frame, buttons and number
  (`ExtraVideoWindow.recordItem`), of the map its buttons, points panel and notices (`FlightMap.chromeParent`): before, a window's and
  the map's buttons were recorded while the mouse was over it. Kept: «немає сигналу» / «картинка стоїть» and the dimming.
  What each mode shows (broadcast / recording):
  - «Чисте відео»: camera 1's own frames, also after a swap; the broadcast with «Основна + камера 2» also camera 2, as on the screen.
  - «Відео з OSD» / «Вибрати» without windows: the picture that is big (a camera or a stream) + OSD; the MAP big → camera 1 stays big.
    On air camera 2 is big only with «Основна + камера 2».
  - «Усе як на екрані» / «Як на екрані»: everything, also the big picture's wheel zoom, the held target's frame and its zoom
    window (without its buttons). On air camera 2 is always there (its row in the settings is then not used).
    THE MAP ON AIR (owner 2026-12-24, asked whether it stays hidden by default: «ні, типово не прихована»; replaces his «так, ховай
    мапу в трансляції типово» of the same day): shown by default, also on a station updated with no saved choice. «Показувати мапу
    глядачам» (broadcast option `map`, also while on air) off = hidden, big → camera 1 full size. The recording keeps it.
  Recording and broadcast with different contents: each gets only its own layers. Before, the viewers of «Відео з OSD» also got the
  windows and the map while the recording was «Як на екрані».
  Cost (owner's PC, 1920x1080, tools of the test, 60 asked): 47–48 pictures a second before and after, swapped or not; different
  contents 30 + 30 asked = 30 + 30 made, 60 + 30 asked = 39 + 30 (before 48, but one wrong picture for both).
  The screen itself draws 86 times a second then (100 with the recording alone): not below the video.
  Another monitor: camera 1 moved out stays full size with the OSD (FrameMirror into an output of the composite; the whole picture,
  without that window's zoom and target frame); other windows moved out are not in it.
  The flight controller's own OSD may show coordinates if set so there: the station cannot take them out of the picture.
- CAMERA MICROPHONE SOUND (owner 2026-12-09: mandatory; NOT released, goes into 2.1.0; NOT verified on hardware): Uhiles
  (firmware PR #19 → image v0.2.8) has Waybeam send Opus ≈24 kbit/s (FEC, complexity 3) as RTP type 98 in the video's own
  stream (outgoing.audioPort 0: same port, so IPv6/WireGuard/NAT as the video). rtp_relay hands type 98 to camera_audio
  (never to the video's figures/FEC/gate; the agent makes no spares for it); decoded with PyAV, played at once
  (≤40 ms reorder, ≤120 ms queued), muted/volume in camera-audio.json. Flight screen: tile «sound» on the left panel
  (only once the camera sent sound; click/M = on/off, ⚙ = AudioPanel: loudness + meter), «Обладнання» line «Звук».
  DVR: AAC in the same file, silence wherever no sound (Qt's recorder waits for every input). Broadcast: ffmpeg's 2nd
  input over local TCP (s16le, narrow ffmpeg now has demuxer pcm_s16le; an older ffmpeg = the old silent RTMP track),
  sound paced by the pictures sent. Muting is for the speakers only. Virtual camera: tone.opus (build_tone.py), e2e 10c+.
  Test day: is a microphone soldered on the owner's board, CPU of Opus on the SSC30KQ, lip sync. Changelog line (add with
  the version bump): «Звук з мікрофона камери: чути на ПК (M — увімкнути/вимкнути, гучність біля значка звуку), він
  є в записі польоту й у трансляції.»
- CAMERA SOUND HISS (owner on 2.1.31, 2026-12-16: «звук є, але дуже фонить», meter full green at 0 %): measured on
  E3822A (raw RTP Opus caught on the camera): a steady broadband hiss −19 dBFS RMS (70 Hz…2 kHz, a 430 Hz hump, no
  50/100 Hz hum, no DC, 48 kHz mono as expected), Waybeam's audio.volume 80 = +12 dB digital, mi_ai VQE off and
  impossible (no libAPC_LINUX.so in OpenIPC/our image; camera CPU 85–98 %). Station: camera_audio.NoiseCleaner (STFT
  20/10 ms, 60–140 Hz high-pass, learnt noise floor, ≤18 dB down) before speakers/DVR/broadcast: hiss −19 → −32.6
  dBFS, voice 9 dB above it kept within 2 dB, ≈1 % CPU, +10 ms. Meter = RMS of the cleaned sound (was the peak:
  −10 dBFS for the hiss), «перевантаження» when the raw input clips. Firmware: audio.volume 67 (0 dB, +12 dB headroom
  for motors). Electrical vs acoustic NOT told apart (needs the owner: battery vs bench power, motors off).
- CAMERA SOUND GAIN (owner 2026-12-17: «в звук додай підсилення, бо тихо чути»; NOT released, NOT heard on hardware):
  camera_audio.SoundGain in the decode thread, after NoiseCleaner, before speakers/DVR/broadcast. «Авто» (default):
  real sound (> learnt floor +6 dB and > −55 dBFS) brought to −20 dBFS RMS, 0…+24 dB, down 30 dB/s, up 6 dB/s; the
  noise between sounds not raised (gate, 0.3 s hold); by hand 0…+24 dB. Limiter: 2 ms look-ahead, peak ≤ −1 dBFS.
  ≈0.4 % CPU, +2 ms. Saved in camera-audio.json (gainAuto, gainDb); «Авто» off starts from what it found. Window:
  «Звук з камери» → «Підсилення» (slider + «Авто»); the meter is after the gain. Owner checks by ear.
- Трансляція відео: окрема вкладка «Трансляція» в налаштуваннях станції; вибір — чисте відео / відео з OSD /
  усе як на екрані, розмір, кадри, бітрейт; будь-яка адреса (rtsp/rtsps/rtmp/rtmps/srt, логін в адресі)
  у сховищі Windows; без другого підключення до камери; повтор кожні 5 с; втрата сигналу з дрона
  не обриває ефір (заставка «Немає сигналу з дрона»); бітрейт сам знижується/повертається;
  Windows не засинає під час ефіру. Резервний сервер не потрібен (рішення власника). Лишилося: перевірити
  на реальному сервері, YouTube/Facebook і SRT.
- Bench 2.1.32 fix (2026-12-16): the PC sound output is opened at the flight's start (relay attach), muted or not, in its own thread; unmute opens nothing (first unmute had stood the station 1,1 s). Not verified on hardware.
## Recording with sound on Windows = MP4 (2026-12-19)

Default recording is MKV (#781), but on Windows Qt's H.264 encoder (h264_mf, Media Foundation) gives the Matroska muxer frames
with going-back time stamps once a sound track is mixed in («non monotonically increasing dts», file silent/broken; the
Windows CI test `test_the_cameras_sound_goes_into_the_recording` failed on it, also reproduced locally). The same frames in MP4
are fine. So `dvr_runtime.container_options`: Windows + MKV + sound on = the file is recorded as MP4; sound off or other
systems keep MKV. Cost: on Windows a recording with sound is again an MP4 (does not open after a power loss). NOT verified on
the drone/hardware. Own fix later: a different encoder or muxing the audio separately.

## The station's own recorder: one file that opens after a crash (owner 2026-12-24, built, ON; NOT flown)

**What it is.** The flight record is written by the station itself (`dvr_own.py`), not by Qt: ONE file under its final name from
the first second, that opens after a hard crash or a power cut; nothing is joined. The fallback since 2.1.54 is the spare recorder
in a process of its own (first entry of this file), no longer Qt's recorder in parts. Switch: `dvr_runtime.OWN_RECORDER`.
- **The file** (`crash_mp4.py`): FFmpeg's `hybrid_fragmented` MP4 (PyAV, already shipped). While written: a row of 0.5 s
  fragments, each with its own index; closed properly it gets an ordinary index and is an ordinary MP4. The bytes go to a
  disk thread and are forced onto the disk every second. A plain fragmented MP4 was tried and not taken: a cleanly closed file
  stays fragmented for ever and its length in Windows is a fragment short.
- **After a crash** the file plays and seeks as it is, but Windows' engine shows no length, and zeroes at the end (a power
  cut) make that engine stop. So 8 s after the next start its whole packets are copied into an ordinary MP4 of the same name
  and time (`crash_mp4.mend`, in the join's queue, never while recording; nothing encoded again; the cut file stays until the new one is checked): «Запис, що
  обірвався, збережено: …». Found by the kept place of the `mdat` box, so also in the spare folders.
  A power cut can also end the file inside a fragment's index: FFmpeg then refuses the WHOLE file until the station has mended
  it (`readable_end` leaves the broken index out). A killed process does not do that: an index is written in one piece.
- **The encoder** (`own_encoder.py`): `h264_nvenc`, `h264_amf`, `h264_qsv`, `h264_mf`, the first that passes a real trial at
  the record's size: 1.5 times faster than the pictures come, times and order kept, no B-frames, the result decodes back to the
  same pictures. Tried in the background when the video appears (0.2–0.5 s), before REC. One that took the station down in its
  trial is not tried again (`recorder-encoders.json`). libx264 (GPL) is used only off Windows (tests).
- **Threads.** The screen's thread puts a reference in a line; one thread converts, encodes and packs, one writes the disk. The
  line holds at most 90 pictures and 256 MB.
- **When the encoder dies, hangs (3 s) or does not keep up** (the line is full): everything not in the file goes, in order, to
  the spare recorder (up to 2.1.53: Qt's, in parts); the file gets its end. No question; the line after the flight: «Запис збережено у двох файлах: …»; the
  black box: `record-fallback`. Nothing written yet = one file, the spare recorder's. A full or dead disk = the spare folder, as before.
- Another picture size in flight is scaled to the first one's. Sound: AAC on the record's clock.
- **Frame times:** `time.monotonic()` steps 15.6 ms on Windows with Python 3.11, so 2.1.50 and older rounded the pictures' times
  to that. Now a fine clock on the same base (`FineClock`): 16.4–17.0 ms between pictures at 60 fps.
- The thermal file uses the same writer (its H.265 as it comes).
- **The second file in step** (2.1.54, `camera_thermal.FileTimes`; tests only, NOT seen on the drone). Its times were the camera's clock
  alone; that is the time since the camera's start, so after a restart the time away was lost (126 s of 77 min on the trial of
  2.1.54-rc1), after 6.6 h of work it would have added hours, and the file's zero was its own first picture. Now: the zero is
  the main file's first picture (`DvrRuntime.first_picture_at`), the camera's times stay but are tied to the station's clock
  (again after a restart, and to the least delay of 10 s, which takes out the drift). While a camera is away its last picture stands;
  before the second camera's first picture, that one. The main file has always been timed by arrival: its gaps stay by themselves.
  NOT covered: the main record going on in a second file (spare recorder or folder): the thermal one stays whole, counted from the
  first; the thermal file ends at its last picture, so it is shorter when that camera was away at the end.
  A picture's length must fit in 31 bits of the track's clock, else every later picture stands one tick after the one before (review of
  PR 1020: a gap over 30 min left a file of 1 s). So the track's clock is 1/90000, and a gap over 6 h is written as 6 h: out of step from
  there on, but whole. Known, left: a restart whose new clock lands less than 5 s behind the station's reads as a delay of the link:
  pictures up to 5 s early for about 10 s.
  Second look, left too (simulated or cut files, not seen in flight): a link that stands over 5 s and then gives everything held back at
  once squeezes those pictures into a flash (`APART_S`). The other one, a crash within about 0.5 s of pictures after a long gap that left the file
  unmended, is repaired: `crash_mp4.mend` compares with the end of the last picture, not its start.

- **A long break in the video** (audit 2026-12-31, finding 1; repaired). The silence of the whole break went into the encoder's line at once: from
  about 5 min on a healthy encoder looked «slow», the record split and lost pictures. Now `dvr_runtime` only names a hole over 2 s (`send_audio(b"", at)` =
  silence up to there) and `record_writer` writes at most 60 s of it, 3 ms at a time, as copies of the encoder's own packet of silence; over the rest the
  sound's time steps (a hole in the sound's track, its times stay right). Do not write it all: each 0.5 s is a fragment, dearer the longer the file (2 h of
  silence took 38 s and split the record all the same), and meanwhile FFmpeg holds the new pictures in memory: a crash lost up to 9 s (review of PR 1073).
  The pictures' clock is 1/90000 here too: at 1/1000000 a break over 35 min put every later picture at one place. Over 6 h (MPEG-4 of the spare recorder: 50 min)
  the record's clock steps, pictures and sound together, whichever comes back first. Measured (720p60, NVENC, PyAV 19.0.2, the break made by moving the clock,
  12 s after it): 180, 300, 900, 3600, 7200 s: one file, every picture, screen's thread held at most 4 ms; 35 s in real time after 2 h: at most 11 pictures
  waiting; cut 2.5 s after an hour's break: 0.2 s lost. The last picture before a break may stand up to one frame's length off (FFmpeg closes its fragment before it).
  NOT checked: a real PC sleep or real loss that long; the hole in the sound by ear in Windows' player.
  Main went red after it (runs 53019609023, 53020376823; only Windows' own encoder, which holds its newest pictures back): the
  silence closed fragments meanwhile and FFmpeg guessed the length of each one's last picture as 1/60 s, so up to six pictures
  before the break stood up to 25 ms off. `Writer._put` gives every picture its true length now. The other failure was the test's:
  it tried the encoder on the main thread (COM, see `testing.md`).
- **Two stations, one Videos folder** (finding 5; repaired). `crash_mp4.mend` leaves a file alone (`busy`) that somebody has open (Windows refuses to rename it to its own
  name) or whose size, time or end changed while it was copied. The next start looks again. Off Windows only the second half works.

**Measured** (owner's PC, 2026-12-24, release libraries: Python 3.11, PySide6 6.8.3, PyAV 18.1.1; the method of «Record in parts»;
1080p with sound, 40 s each, the installed 2.1.50 station open beside it):

| | own, NVENC 60 | own, AMD 60 | own, Windows' 60 | **Qt (2.1.50) 60** | own, NVENC 30 | **Qt 30** |
|---|---|---|---|---|---|---|
| CPU, % of one core | 28 | 34 | 109 | **119** | 16 | **59** |
| Memory, MB | 249 | 153 | 447 | **406** | 249 | **409** |
| Stall at REC, ms | 8 | 8 | 10 | **33** | 10 | **30** |
| Longest stall after, ms | 10 | 13 | 9 | **12** | 14 | **13** |
| Stalls over 20 ms / dropped frames | 0 / 0 | 0 / 0 | 0 / 0 | **0 / 0** | 0 / 0 | **0 / 0** |
| Taken / in the file | 2400 / 2400 | 2400 / 2400 | 2400 / 2400 | **2394 / 2392** | 1199 / 1199 | **1198 / 1198** |
| Picture, mean / worst dB | 48.7 / 38.7 | 51.9 / 39.7 | 45.3 / 38.1 | **42.7 / 41.9** | — | — |
| Mbit/s | 5.6 | 11.6 | 6.2 | **10.1** | 5.2 | **5.1** |

(The CPU includes the test's own source, about 9 %.)
- **Hard kill** at 1080p60: 3 s: 0.48 s lost, 7 s: 0.40, 12 s: 0.27 (NVENC), 5 s: 0.42 (Windows' encoder); every picture up to
  there once, at its time. A power cut adds up to a second (the forced writes): about 1.5–2 s, by design, not measured.
- **Failures** at 1080p60 (30 for the first): encoder dies, hangs, is slow, never opens: no picture lost or doubled
  (210/210, 419/419, 479/479, 418/418), sound in step within a few ms; ONE stall of 33–43 ms (53 at 60 fps) when Qt's encoder is
  made in flight, 0–3 display frames; memory up to 810 MB for a moment.
- Length: 85 s at 60 fps: 5099 / 5099, memory 250 → 256 MB. A 40 min file at 60 fps (144 000 pictures, 882 MB, made of repeated
  packets): closed in 0.04 s, mended after a cut in 6 s.
- Windows' media engine: right length, exact seeks, sound (a finished file and a mended one).

**Tests:** `test_dvr_own.py` (real encoder: kill, cuts and zeroes, dying/slow/hanging encoder, full disk, formats, thermal file),
`test_dvr_recording_qt.py` (both recorders).
**NOT proven:** a real flight; a real power cut; the camera's picture with the whole station running; Intel's encoder (none here:
its trial simply fails); a real record longer than 85 s; the players by eye and ear. Ground check: `testing.md`.

