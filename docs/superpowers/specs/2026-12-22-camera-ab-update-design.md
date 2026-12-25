# Design: safe A/B update of the Uhiles camera (stage 4 before the first stable)

Status: design of 2026-12-22; the code is in two draft PRs since 2026-12-23 («Built 2026-12»), meant for 2.1.54 after a second day on the bench. Owner approved A/B, then signed firmware, before the first stable release
(2026-12-22); this replaces «A/B — ідея на потім» in `docs/OWN_FIRMWARE_PLAN_UA.md` §3.

**Коротко (для власника):** дві повні копії прошивки на камері. Нова пишеться в запасну копію, стара не чіпається;
обірване живлення чи зв’язок під час запису нічого не ламає. Нова копія, що не запустилась, сама повертає стару
після 3 спроб. Завантажувач камери (U-Boot) не міняємо — лише його налаштування, тож перехід на дві копії йде по
мережі, без адаптера.

## Built 2026-12 (drafts, not merged; what ran on a real camera: `docs/notes/testing.md`)

Firmware: `uhupgrade`, its hooks and `tools/two_copies` in fpv-uhyliant-firmware. Station: `src/app/camera_copies.py`. Where this
section and the text below differ, this section is right.

- **Sizes, v2.1.48:** kernel 2009.3 of 2048 KiB (38.7 left), squashfs 4941.3 of 5120 KiB (178.7 left). It fits. `rootfs_size` in the
  released manifest counts the kernel's padding too; `check_image.py` measures the squashfs itself.
- **Layout:** A 0x50000 / 0x250000, B 0x750000 / 0x950000 (2048 + 5120 KiB each), settings 0xE50000 (1536 KiB), `uh_copy` 0xFD0000
  (a copy of the loader's settings), `uh_good` 0xFE0000 (which copy is proved), `uh_tries` 0xFF0000 (which one is on trial, and three
  marks the loader programs by itself, without an erase).
- **The loader's settings are written only** for the question, the change to two copies, a repair and the way back to one copy. An
  ordinary update writes the other copy, `uh_tries` and, once confirmed, `uh_good` (the design wrote them twice an update).
- **The kernel needs a patch:** OpenIPC's `split_layout.c` ignores `mtdparts=` and `root=` when it sees its own layout. With
  `(kernel_alt)` in the command line it now takes the line as given.
- **`/init` asks `uhupgrade guard` before it mounts:** it formats settings it cannot read, and with the loader's settings lost that part
  would lie over copy B. The guard writes the lost settings back from `uh_copy`, or leaves the flash alone.
- **A refused copy stops being one that starts before its tries are cleared.** The power-cut table found it: an erase of `uh_tries` cut
  halfway gave the used tries back and left the record, and the loader started the refused image again.
- **Confirmation:** 45 s or more after the start, with the agent running, the first frame sent, a signed request of a station heard and a
  station's note about the arm state. Else a restart after 10 minutes, three tries. Never a restart while «armed» or while the arm state is
  unknown. No flight controller is needed for it.
- **«On the ground» is never guessed (review 2026-12-25).** When no station and not the agent says it now, `uhupgrade` asks the flight
  controller itself, over the port the start has found (MSP: one question; MAVLink: its heartbeat). «Armed» refuses (`error=armed`). A
  controller that was found and is silent refuses too (`error=unknown`), whoever says otherwise. Where none can be asked (no
  controller, CRSF) the station's operator answers: both windows say «Дрон має стояти на землі», and the station passes `ground` on.
  An older station cannot pass it: its `sysupgrade` goes through on «unknown» as today, but not when the controller says «armed».
  A trial that nobody can place on the ground is not ended by a restart: it goes on until the next power-on, which takes one try.
- **A take-off ends an update** into the spare copy (`error=armed`, the running copy stays, no restart after the landing). The first change to
  two copies and the last restart of the way back cannot stop: they wait for the landing and say so (`uhupgrade.lock/held`), so that the
  camera's watchers go on working in that flight.
- **An older image, or another board's, is refused** (`error=older`, `error=board`; the package names its version and board). The station never
  offers one; for the bench there is the word `older`.
- **The trial needs a station.** The station helps by itself: it asks the agent of a camera on trial and writes the arm note once when there is
  none. A camera updated and left without a station goes back to the previous firmware, as designed (by itself when its flight controller
  says «not armed», else after three power-ons).
- **A camera that cannot** (another layout, another start command, a loader that does not answer the question) says why; the station then does
  today's one-copy update and says «без запасної». The question costs one restart, once.
- **A first change that did not work out** (a cut, or three failed trials; bench 2026-12-25): the old firmware's kernel divides the flash
  itself whatever the loader says, so it is the ONLY copy again, with its packed settings; copy B and the records are gone, the loader's
  settings are still those of two copies (`uh_ab=1`). The next «Оновити» is the change once more, without the question. The station goes by
  the same two words as the camera (`camera_copies.ASKED`), and one press never writes twice by itself.
- **The link lost** during the upload: said, nothing was changed. During the write: the camera goes on alone, the station waits for it and
  says «записано» only once it is back.
- **Before the change to two copies** the whole old flash is copied to the PC and checked, before the first write of any kind (the
  question to the loader is one). A failed read is tried once more; no copy = no update, with the true reason, nothing written. The window says
  where the copy lies. An update between two copies needs none.
- **No last word is no answer** (review 2026-12-25): the start's own answer lost, the link gone at any step, or a write longer than `WAIT_S`:
  the station follows the camera (`CopiesWatch`), never «спробуйте через адаптер». `busy=1` in the look (uhupgrade's lock) = it still works.
- **«Готово» only after `ok`:** the window waits for the camera's confirmation whatever else it hears; silence on trial is said and followed on.
  While the watch follows the camera, the window's own clock says nothing.
- **A loader that did not answer the question:** `install` once more in the same press; the camera puts its old start back, answers `cannot`,
  and its one copy is updated. `ground` goes along only from a window whose question said «Дрон має стояти на землі».
- **The list of station keys** is written at any time and stays; during an update or a trial the camera answers 5 («not now») and finishes
  later. The station asks again until 0, any other answer is «not done».
- **Two stations:** each has its own package and tool on the camera and every press its own log (`camera_copies.mine`, `new_log`); an update of
  another station that runs already stops this one before anything is sent.
- **On top of 2.1.49:** «armed» is read by the one rule of the camera's scripts (`uh.sh`: `armed_now`, `armed_last`) from every station's own
  note (`/tmp/uh_station.<id>`), and «an update runs» (`updating`) is one rule too: the guard, the network and the video watchers wait for
  `uhupgrade` as for `sysupgrade`. The tool inside the package carries `uh.sh` in itself (`tools/one_file.sh`): a camera up to 2.1.48 has
  none. In the station `camera_touch` is asked at the start and again after the upload, before `uhupgrade` is called.
- **«Has it restarted?»** is told by `/tmp`, not by the clock: the log of the command in question (`/tmp/uh-copies.log.<station>-<press>`) is gone.
- **A failed update leaves the flight free:** «камера працює на попередній vX», with «Оновити» still there. ▶ and ARM wait only during
  the trial; ▶ waits also while the next attempt runs. A camera left with one copy tells nothing of the failure: the station remembers it until it is closed.
- **Old station, new camera:** its `sysupgrade --archive=…` is taken over by `uhupgrade`: the other copy, a trial, the settings kept.
  **New station, old camera or an image without `uhupgrade`:** exactly today's update.
- **Signature (§4.7):** a camera with two copies updates with its OWN `uhupgrade`, a one-copy camera with the package's. So the check
  belongs in `stage()` of `uhupgrade`: the program that is already trusted looks at the new image.

## 1. Goal and what «never bricks» means here

1. A network update cut at any moment (power, Wi-Fi/Starlink/WireGuard link, station closed) leaves the camera
   booting the firmware it had.
2. A new firmware that does not boot, panics, hangs, or boots without network/video/agent goes back to the previous
   firmware by itself, with no person and no adapter.
3. The station always knows the outcome: «оновлено», «не вдалося — камера на попередній прошивці», «камера не
   повернулась» (only the last needs the person: power cycle, then the adapter).
4. Universality: detect what the camera can do; a camera that cannot do A/B keeps today's one-copy update and the
   station says it plainly. Never built for the bench camera only.

## 2. Facts found (bench camera E3822A and our build)

| What | Value | Source |
|---|---|---|
| SoC / flash | SigmaStar SSC30KQ (infinity6e), 16 MiB SPI NOR, erase block 64 KiB | E3822A /proc/mtd, backup 2026-12-16 |
| Boot loader | SigmaStar U-Boot **2015.01** (Oct 27 2024), packed as an LZMA uImage at 0x20000 of mtd0 after the IPL | decompressed from the bench backup `mtd0.bin` |
| U-Boot commands | **hush parser** (`if/then/elif/else/fi`, `HUSH_NO_EVAL`), `test` («minimal test like /bin/sh»), `true/false`, `run`, `saveenv`, `env default/delete/export`, `sf probe/read/erase/write`, `cmp`, `crc32`, `mw/md`, `bootm`, `source`, `echo`, `tftpboot`, `loady`, `riu`, `sigauth` | strings of the decompressed U-Boot |
| Missing | **no `setexpr`, no `bootcount`/`bootlimit`/`altbootcmd`, no `wdt`, no `sleep`, no redundant environment** (`CONFIG_ENV_OFFSET_REDUND` absent) | same |
| Environment | one 64 KiB sector at 0x40000; `bootcmd` = `sf probe 0; … sf read ${baseaddr} ${kernaddr} ${kernsize}; bootm ${baseaddr}`, `kernaddr=0x50000`, `kernsize=0x200000`, `bootargs` with `mtdparts=…`, `LX_MEM=${memlx}`, `mma_heap … sz=${memsz}` | E3822A `printenv` |
| Built-in default env (used when the env CRC is bad) | `bootcmd=setenv bootcmd ${cmdnor}; sf probe 0; saveenv; run bootcmd`; kernel 2048k @0x50000, **rootfs 5120k @0x250000**, root=/dev/mtdblock3; **no `memlx`/`memsz`/`ethaddr`** | decompressed U-Boot |
| `bootm` | checks the legacy uImage data CRC; on failure it **returns**, so the next command in `bootcmd` runs | U-Boot 2015.01 behaviour (verify on bench) |
| Our image 2.1.43 | firmware.bin 7 143 424 B = kernel **2 057 192 B (2009 KiB)** + rootfs **5 086 232 B (4967 KiB)** | release manifest.json |
| Limits today | kernel ≤ 2048 KiB (what U-Boot reads, **39 KiB left**), firmware.bin ≤ 7 MiB «one A/B copy» (`check_image.py SLOT_KIB`, 192 KiB left) | firmware repo CI |
| Layout today | OpenIPC «split» NOR layout (post-image-split.sh): kernel at 0x50000, rootfs at the next 64 KiB (0x250000 for 2.1.43), rootfs_data (jffs2 overlay) from the end of rootfs to the end of the chip (≈ 8.8 MiB) | defconfig; to confirm with `cat /proc/mtd` on the E3822A |
| Station network flash | `sysupgrade --archive=<tgz> [-n] --force_ver -z` (v1.0.92+ hands the write to a RAM root); older sysupgrade: `--kernel/--rootfs`; backup of every mtd before a scratch flash; same version → «нічого не записано»; chip asked right before sending | `camera_reflash.py`, `camera_flash_backup.py` |

Conclusion: **two full copies fit** on 16 MiB (2 × 7 MiB + 320 KiB boot/env + ≈1.6 MiB shared data), the boot loader
can run a boot-try script **without being replaced** (hush + `test` + `cmp` + `sf`), but it cannot count with
arithmetic and its environment has no second copy — the design works around both.

Other OpenIPC chips (universality): 16 MiB NOR is the usual FPV case (SSC30KQ, SSC338Q, Hi3516EV300, GK7205V300,
T31): same plan, slot sizes per board checked in CI. 8 MiB NOR: one copy does not even leave room for a second
(owner decision 7А: 16 MB only) → today's one-copy update. 32 MiB NOR / NAND (ubi): more room, same logic with bigger
slots (later). Other U-Boots: capability is **probed**, never assumed (§5).

## 3. Options

| | Option | Brick-safe write | Self rollback | Adapter needed | Universality | Cost |
|---|---|---|---|---|---|---|
| **А (recommended)** | Two full copies; U-Boot untouched; boot-try script in the U-Boot env + a separate «tries» sector | yes | yes (3 tries) | no (migration over the network) | any U-Boot that passes the probe | firmware ≈ 1–2 weeks, station ≈ 1 week, bench 1 day |
| Б | Two full copies + **our own U-Boot** (bootcount, redundant env, watchdog in the loader) | yes | yes, also a kernel hang and an env power cut | yes, once per camera (writing the loader over the network = programmer if cut) | one U-Boot build per chip | А + 2–4 weeks per chip |
| В | One copy + small rescue system (≈1.5 MiB initramfs that only talks to the station) | partly | no: a failed update lands in «rescue», the station must re-flash | no | fits 8 MiB too | ≈ А |

Recommended: **А**. Б can be added later on top of А (same slots, same station logic) if the bench shows kernel hangs
or env corruption matter. В is only worth it for 8 MiB cameras, which we do not support.

## 4. Recommended design (А)

### 4.1 Flash layout (16 MiB NOR)

| Part | Offset | Size | Contents |
|---|---|---|---|
| boot | 0x000000 | 256 KiB | IPL + U-Boot (never written by us) |
| env | 0x040000 | 64 KiB | U-Boot env: slot definitions, the boot script, `uh_good` |
| slot A kernel | 0x050000 | 2048 KiB | uImage |
| slot A rootfs | 0x250000 | 5120 KiB | squashfs |
| slot B kernel | 0x750000 | 2048 KiB | uImage |
| slot B rootfs | 0x950000 | 5120 KiB | squashfs |
| data | 0xE50000 | 1664 KiB | jffs2 overlay shared by both slots (id, flash mark, keys, WireGuard, settings, logs) |
| tries | 0xFF0000 | 64 KiB | the boot-try state (§4.3), written by U-Boot and the camera only |

- Slot A sits **exactly where U-Boot's built-in default env boots** (kernel 0x50000, rootfs 5120k at 0x250000,
  /dev/mtdblock3). If the env is ever lost, the camera still boots slot A.
- Fixed split kernel 2048 KiB / rootfs 5120 KiB. CI (`check_image.py`) checks both separately instead of the 7 MiB
  total: kernel ≤ 2048 KiB (already), rootfs ≤ 5120 KiB (new; 153 KiB left today).
- Linux sees the active slot always as `kernel`/`rootfs` and the other as `kernel_alt`/`rootfs_alt` (cmdlinepart
  with explicit `@offset`s, written per slot into the env), so every existing script that reads /proc/mtd by name keeps
  working, and root= is always /dev/mtdblock3.
- Size of the data part (≈1.3 MiB usable jffs2) must be measured on the bench (`df /overlay`, `du` of the lastlog copy)
  before the layout is frozen. If it is too small: shrink the kernel/rootfs budget per slot or keep the flash log copy in
  RAM only.

### 4.2 Boot script (U-Boot env, no new loader)

Env variables (written by the camera's Linux, never by U-Boot):

- `uh_a`, `uh_b`: the full boot of each slot (`setenv bootargs … mtdparts=… root=/dev/mtdblock3 LX_MEM=${memlx} …;
  sf read ${baseaddr} <kernel offset> 0x200000; bootm ${baseaddr}`).
- `uh_good`: `a` or `b` — the last confirmed slot.
- `uh_new`: `a` or `b` — the slot a trial boots.
- `bootcmd`: `sf probe 0; run uh_pick; run uh_${uh_good}` (when the picked boot returns, i.e. a bad kernel CRC,
  the good slot boots at once; if that also fails, the other one).

`uh_pick` reads the tries sector into RAM and compares it word by word with patterns made by `mw.l` (no arithmetic
needed): `TRY0 → TRY1 → TRY2 → OUT`. On TRY0/TRY1/TRY2 it writes the next pattern back (`sf erase` + `sf write`
of that one sector) and boots `uh_new`; on OUT / erased / anything unknown it does nothing and the good slot boots.

Why a separate sector and not `saveenv`: the env has **one copy**; a power cut during `saveenv` at power-on
(battery connector bounce on a drone is common) would leave U-Boot on its built-in env (no `memlx`, no `ethaddr`).
A cut while the tries sector is written only makes it unreadable → **unknown = boot the good slot**: the safe
direction. The env is written only by Linux, twice per update (start of the trial, confirmation), on the ground,
while the station is connected.

### 4.3 Update flow (`uhupgrade`, new program in the image; the station calls it instead of `sysupgrade`)

1. The station checks what it checks today (chip, pin, SHA-256, same version → «нічого не записано», not armed,
   nobody in the group flies it) and sends the package to /tmp.
2. (Signed firmware, next stage) `uhupgrade` verifies the release signature with the key in the running image.
3. It writes kernel + rootfs into the **other** slot (`kernel_alt`/`rootfs_alt`, never mounted), reads both back
   and compares SHA-256 with the package. Nothing else is touched. A cut here = the old firmware boots as if nothing
   happened; the station sees the old version and offers «Оновити» again.
4. Env: `uh_new=<other>` and that slot's `uh_<x>` boot line (one `fw_setenv -s` = one sector write); tries sector
   = TRY0. Reboot.
5. U-Boot boots the new slot up to 3 times (TRY0→1→2). `panic=20` reboots a panicking kernel; the hardware watchdog
   (armed 15 s by our firmware since v0.2.1) reboots a hung userspace.
6. Confirmation on the camera (`uhupgrade confirm`, from an init script): network up, agent running, Waybeam
   delivered frames (`/tmp/uhboot`), **and** one signed request from an authorised station through the agent within
   10 min. Then env `uh_good=<new>` and the tries sector is erased. Without it, the camera reboots itself after 10 min —
   **never while the FC reports armed** — which counts as the next try.
7. After the third failed try U-Boot reads OUT and boots `uh_good`; the old firmware's `uhupgrade` sees
   `uh_new ≠ uh_good` with OUT in the tries sector and reports
   `failed <version>` through the agent → station: «Оновлення до vX не вдалося, камера на попередній прошивці vY».
   The station does not offer the same version again by itself (one press of «Оновити» to retry).
8. While a camera is on a trial boot, the station keeps it off flight (arm_block reason «камера перевіряє нову
   прошивку»).

Extras that come free: an update whose version already sits verified in the other slot is a flip only (no 7 MB
transfer); settings survive updates (the data part is shared), so «Оновити» no longer wipes or re-prepares.

### 4.4 Probe (universality, zero brick risk)

1. Read-only from Linux: flash ≥ 16 MiB, `soc` known, U-Boot uImage in mtd0 decompresses and its command table has
   hush, `test`, `cmp`, `mw`, `sf` (exactly what was done for this design on the E3822A backup).
2. One probe boot: `bootcmd` = `run uh_probe; <the original bootcmd, unchanged>`. `uh_probe` uses the same `if`/`cmp`/
   `sf write` as the real script to write PROBE-OK into the tries sector (the sector is in the old rootfs_data at that
   point — see migration — so the probe runs as part of migration step 1, from the RAM root). If any command is
   missing, `run uh_probe` fails and the original boot continues.
3. Probe passed → A/B. Failed → one-copy update (today's `sysupgrade`), «ПЗ камери» says «оновлення без запасної
   копії».

### 4.5 Migration of existing cameras (one copy → A/B) over the network

Runs once, together with the first A/B-capable release, from sysupgrade's RAM root (nothing from the flash mounted):

1. Station: full flash backup to the PC (the existing `camera_flash_backup`), probe step 1.
2. Write the **new** image into the slot B area (0x750000–0xE50000; today it is the tail of the old overlay —
   its contents are lost, as with a scratch flash), read back, SHA-256.
3. Erase the data and tries parts.
4. Env (one write): `uh_a` = **the old firmware's exact old bootargs/bootcmd** (its old split layout, a one-off
   fallback), `uh_b` = new A/B line, `uh_good=a`, `uh_new=b`, the probe, and `uh_keys/uh_id/uh_token` as a scratch
   flash writes today. Tries = TRY0. Reboot.
5. New firmware in B confirms → A/B from now on; the next update writes the standard slot A and rewrites `uh_a`.
6. Fallback after a failed migration: the old firmware boots with its old layout; its jffs2 finds garbage where B
   was, OpenIPC re-formats it; camera on the old version with wiped settings, station re-prepares it (as after any
   scratch flash) and reports the failure.

A cut at any step: the old kernel + rootfs at 0x50000/0x250000 are never written, so the camera boots. Cameras whose
current image does not start at 0x50000 (foreign firmware) get the first Uhiles through today's scratch flash written
directly in the A/B layout (slot A), with today's one-copy risk for that single write.

### 4.6 «Повернути стандартну прошивку» (leaving A/B)

The official OpenIPC lite rootfs (≈5.9 MB) does not fit a 5120 KiB slot, so the restore leaves A/B: written from
sysupgrade's RAM root into the official layout (kernel 2048k @0x50000, rootfs 8192k), then the official env
(`bootcmd=${cmdnor}`, `rootmtd=8192k`, uh_* removed), tries sector erased. This one deliberate action keeps
today's one-copy risk (a cut during ≈1 min of writing = adapter); the confirmation already asks; add «не вимикайте
живлення камери ≈1 хв». Back to Uhiles later = the migration path (§4.5).

### 4.7 Signed firmware (next stage) — how it fits

- `uhupgrade` checks an Ed25519 signature over the manifest (board, version, SHA-256 of kernel and rootfs) with the
  release key(s) in the **running** image (`/usr/share/uhyliant/keys/`), **before step 3**: a refused image writes
  nothing. A new image may carry a new key: the old image verifies it with the old key (rotation by overlap).
- The station keeps its SHA-256 pin; signatures protect against a stolen station/SSH key writing foreign code.
- Adapter/programmer recovery bypasses signatures by design (physical access).
- Not recommended: SigmaStar secure boot (`sigauth`, keys burnt into eFuses) — irreversible, chip-specific, a wrong
  burn bricks the board forever; contradicts universality.
- No anti-rollback for now (the station may legitimately pin an older version); a minimum version can be added to the
  signed manifest later.

## 5. What can still brick (residual risks) and the answer

| Risk | When | Effect | Answer |
|---|---|---|---|
| Env write cut | ≈0.5 s, twice per update, camera running on the ground | U-Boot built-in env: boots slot A without `memlx`/`ethaddr`; the default layout's rootfs_data covers B and gets formatted | slot A must hold a bootable image whenever possible (migration puts the old one there, the bench checks that the default env boots); `uhupgrade` rebuilds the env from its copy in the data part; worst case (A just written + bad + env lost) = adapter |
| Kernel hang before userspace arms the watchdog | rare | no reboot → no next try | station: «перезапустіть живлення камери»; bench: try arming the SoC watchdog from U-Boot (`mw`/`riu` to the WDT registers) before `bootm` |
| Overlay written by the new version, read by the old after rollback | every rollback | old firmware sees new config files | rule: firmware never shadows a /rom file in the overlay (CI check over the image's scripts), configs versioned and tolerant |
| Data part too small (1.6 MiB) | growing logs/settings | writes fail | measure first; the lastlog copy has a size cap |
| Kernel > 2048 KiB / rootfs > 5120 KiB | future growth (39 / 153 KiB left) | image does not fit a slot | CI refuses the build (already for the kernel) |
| Stock restore cut | deliberate, rare | adapter | text in the confirmation |
| Probe passes but script differs on another vendor U-Boot | other chips | — | the probe uses the exact same commands; plus the sandbox test |

## 6. Testing

CI (no hardware):
- Firmware repo: the boot script runs in **U-Boot sandbox** (mainline v2015.01, hush on, SPI flash emulated by a
  16 MiB file): every tries state, a bad kernel CRC, an unknown/erased tries sector, a lost env (built-in env) — each
  ends in the expected slot. `check_image.py`: kernel ≤ 2048 KiB, rootfs ≤ 5120 KiB. Shell tests for `uhupgrade`
  (like `test_uhwg.py`): writes only `*_alt`, read-back mismatch = no env change, confirm rules, no reboot while armed.
- Station repo, virtual camera: `uhupgrade` states emulated (slot, tries, confirm): update → trial → confirmed;
  image that never confirms → 3 reboots → «не вдалося, камера на попередній»; connection cut during the upload / the
  write → camera on the old version, «Оновити» offered again; arm blocked during the trial; migration and stock restore
  paths. At least one run on a non-bench configuration (universality: the «other drones» CI work).

Bench E3822A (owner powers the drone, Claude runs it; UART adapter attached to watch U-Boot; the full flash backup
and the CH341A at hand):
1. `cat /proc/mtd`, `df /overlay`, overlay size; UART `help` to confirm the command list; built-in env boot test
   (`env default -a; boot` without saving) — does the kernel boot without `memlx`?
2. Probe, then migration over the network.
3. Update A→B and B→A; power cut at ≈10 %, 50 %, 95 % of the write (×3) → old version every time.
4. Image with a broken kernel CRC → immediate fallback; image whose init panics → 3 tries → rollback + station text;
   image without network → 10-min timeout ×3 → rollback.
5. Power cut right after power-on during a trial (connector bounce) → never stuck.
6. Stock restore and back to Uhiles.

## 7. Work order (after uhwg multi-peer is merged)

1. Firmware: `uhupgrade` + env/boot script + tries sector + layout in post-image + `check_image` limits + sandbox CI.
2. Station: `camera_reflash` A/B path (probe, migration, update, outcome), arm block while on trial, «ПЗ камери»
   text, virtual camera; owner check-list items.
3. Bench day (§6), then decide whether option Б is needed.
4. Signed firmware on top (§4.7).

Not touched by this design: `uhwg`/WireGuard (step 4 session), camera identity (another session) — the data part
simply keeps their files across updates.
