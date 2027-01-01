"""A full copy of the camera's flash on the PC before «Прошивка з нуля» (owner, 2026-12-16 «Так, роби»).

The flash from scratch wipes everything the camera had (another vendor's firmware, its settings and keys). Before the
station writes anything, it reads the partitions that make the whole chip (/proc/mtd; one that covers others is not read
twice) over SSH, checks each by MD5 against the camera's own `md5sum`, and saves it next to the black box. The partition
the running camera writes to (rootfs_data) is read from a snapshot the camera takes into its memory:

    Documents\\FPV Uhyliant\\Копії камер\\<camera id> <date>_<time>\\
        mtd0-boot.bin … mtdN-<name>.bin   each partition as the camera has it
        flash-all.bin                     all of them one after another = the whole chip (for a programmer)
        md5.txt                           the MD5 of every file (checked against the camera)
        Про копію.txt                     what this is and how it was checked

Only the PC keeps it, never git or the cloud: it may hold the old firmware's keys and passwords. Nothing here is
logged but sizes, names and MD5 sums. A copy that cannot be read or does not match is never kept as good: the
flash then stops and the window asks the person (camera_add: «Прошити без копії» / «Скасувати»).
"""

from __future__ import annotations

import errno
import hashlib
import re
import shutil
import time
from pathlib import Path

FOLDER = "Копії камер"
README = "Про копію.txt"
MTD = re.compile(r'(?m)^(mtd\d+):\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+"([^"]+)"')
MAX_FLASH = 64 * 1024 * 1024  # a NOR camera's flash is 8–32 MB; anything over this is not read whole
CHIP_SIZES = tuple(mb * 1024 * 1024 for mb in (4, 8, 16, 32, 64))
# The partitions, where each starts on the chip (sysfs, when the kernel tells) and what is mounted from the flash.
LAYOUT_COMMAND = (
    "cat /proc/mtd; for d in /sys/class/mtd/mtd[0-9]*; do [ -r $d/offset ] && "
    'echo "offset ${d##*/} $(cat $d/offset)"; done; grep mtd /proc/mounts; true'
)
MD5_COMMAND = "echo | md5sum"  # 127 = the camera has no such program
WHOLE = "flash-all.bin"
NAME_MAX = 40
KEPT = 2  # of one camera's copies with the same firmware: the first ever made and so many of the last (2 or more)
SNAPSHOT = "/tmp/uh-flash-copy"  # each station's own (camera_copies.mine)
ROOM_COMMAND = "df -k /tmp | tail -n 1; grep MemAvailable /proc/meminfo"
KEEP_FREE = 12 * 1024 * 1024  # of the camera's memory, left to the running camera
BLOCK = 64 * 1024
LIVE_CHUNK = 1024 * 1024

TEXT = {
    "read": "Зберігаю копію флешки камери на ПК",
    "no-table": "камера не показала розділів своєї флешки (/proc/mtd)",
    "layout": "розділи флешки камери не складаються в цілу мікросхему",
    "too-big": "флешка камери завелика для копії ({mb} МБ)",
    "short": "розділ {name} прочитався не повністю",
    "mismatch": "розділ {name} на ПК не збігається з камерою (MD5)",
    "no-md5": "камера не порахувала MD5 розділу {name}",
    "no-md5sum": "на камері немає програми md5sum, звірити копію нічим: прошийте камеру через адаптер",
    "room": "на диску ПК бракує місця, потрібно {mb} МБ: звільніть місце й повторіть",
    "disk": "не вдалося записати копію на диск ПК ({why}): перевірте, чи доступна тека «" + FOLDER + "»",
    "read-error": "камера перестала віддавати флешку: {why}",
}


class BackupError(Exception):
    """The copy could not be made or checked: the reason in plain Ukrainian (no path, no secret). again: reading once more
    may help."""

    def __init__(self, text, again=False):
        super().__init__(text)
        self.again = again


def partitions(text: str) -> list[tuple[str, int, str]]:
    """/proc/mtd → [(device, size in bytes, name)] in the camera's order."""
    return [(dev, int(size, 16), name) for dev, size, name in MTD.findall(str(text or ""))]


def offsets(text: str) -> dict[str, int]:
    """LAYOUT_COMMAND's «offset mtd3 327680» lines → {device: where it starts}."""
    return {dev: int(at) for dev, at in re.findall(r"(?m)^offset (mtd\d+) (\d+)$", str(text or ""))}


def whole_chip(parts, at=None, same=lambda a, b: True) -> list[tuple[str, int, str]]:
    """The partitions that make the whole chip, each byte once, in the chip's order; [] when they do not.

    A camera may list a partition that covers others (Uhiles: «firmware» = kernel + rootfs + rootfs_data; vendors:
    «ALL»). By the offsets when the kernel tells them, else by the sizes: one equal to the sum of its neighbours covers
    them when it also starts with the same bytes (same(device, device): two halves of a chip are equal in size too). The result must be a real chip's size, so a wrong guess is never saved as the whole flash."""
    parts = [p for p in parts if p[1] > 0]
    at = at or {}
    if parts and all(dev in at for dev, _, _ in parts):
        found = _tile(parts, at, max(at[dev] + size for dev, size, _ in parts))
        if found:
            return found
    for row in ([p for i, p in enumerate(parts) if not _covers(parts, i, same)], parts):
        if sum(size for _, size, _ in row) in CHIP_SIZES:
            return row
    return []


def _tile(parts, at, end) -> list:
    """The finest row of partitions from 0 to end without a gap or an overlap; [] when there is none."""
    if end not in CHIP_SIZES:
        return []

    def go(pos):
        if pos == end:
            return []
        for part in sorted((p for p in parts if at[p[0]] == pos), key=lambda p: p[1]):
            rest = go(pos + part[1])
            if rest is not None:
                return [part] + rest
        return None

    return go(0) or []


def _covers(parts, i, same) -> bool:
    """Is partition i the sum of at least two partitions right after it, or right before it?"""
    for row, after in ((parts[i + 1 :], True), (parts[:i][::-1], False)):
        total = 0
        for n, (_, size, _) in enumerate(row):
            total += size
            if total == parts[i][1] and n:
                first = row[0] if after else row[n]
                if same(parts[i][0], first[0]):
                    return True
    return False


def live_parts(text: str, parts, at=None) -> set[str]:
    """The partitions the running camera writes to: mounted read-write from the flash (its settings), and any that
    covers one of them."""
    live = {dev for dev, _, name in parts if name == "rootfs_data"}
    for device, options in re.findall(r"(?m)^(\S*mtd\S*) \S+ \S+ (\S+)", str(text or "")):
        if "rw" not in options.split(","):
            continue
        number = re.search(r"mtd(?:block)?(\d+)$", device)
        for dev, _, name in parts:
            if (number and dev == f"mtd{number.group(1)}") or device == f"mtd:{name}":
                live.add(dev)
    at = at or {}
    size = {dev: s for dev, s, _ in parts}
    for dev, big, _ in parts:
        if dev in at and any(
            d in at and at[dev] <= at[d] and at[d] + size[d] <= at[dev] + big for d in live if d in size
        ):
            live.add(dev)
    return live


def _read_checked(session, path, size, name, told) -> bytes:
    """One file or partition from the camera, checked by the camera's own MD5."""
    data = session.get(path, size, progress=told)
    _, out = session.run(f"md5sum {path}")
    if len(data) != size:
        raise BackupError(TEXT["short"].format(name=name), again=True)
    camera_md5 = _md5_line(out)
    if not camera_md5:
        raise BackupError(TEXT["no-md5"].format(name=name), again=True)
    if hashlib.md5(data).hexdigest() != camera_md5:
        raise BackupError(TEXT["mismatch"].format(name=name), again=True)
    return data


def _read_live(session, dev, size, name, told, snapshot=SNAPSHOT) -> bytes:
    """A partition the camera keeps writing to (its settings and log): read twice it never matches. The camera first
    takes a snapshot of it into its memory (about a second), and that is read and checked: whole when the memory has
    room, else in 1 MB pieces."""
    _, out = session.run(ROOM_COMMAND)
    disk = re.search(r"\s\d+\s+\d+\s+(\d+)\s+\d+%", str(out or ""))
    memory = re.search(r"MemAvailable:\s+(\d+)", str(out or ""))
    if not re.search(r"(?m)^(tmpfs|ramfs)\s", str(out or "")):
        return _read_checked(
            session, f"/dev/{dev}", size, name, told
        )  # no memory disk: nothing is written to its flash
    room = min(int(m.group(1)) * 1024 if m else 0 for m in (disk, memory)) - KEEP_FREE
    chunk = size if room >= size else LIVE_CHUNK
    data = bytearray()
    try:
        while len(data) < size:
            part = min(chunk, size - len(data))
            session.run("sync")
            code, _ = session.run(
                f"dd if=/dev/{dev} of={snapshot} bs={BLOCK} skip={len(data) // BLOCK} "
                f"count={(part + BLOCK - 1) // BLOCK} 2>/dev/null"
            )
            if code != 0:
                raise BackupError(TEXT["short"].format(name=name), again=True)
            base = len(data)
            data += _read_checked(session, snapshot, part, name, lambda got, _b=base: told(_b + got))
    finally:
        try:
            session.run(f"rm -f {snapshot}")
        except Exception:  # noqa: BLE001 - the camera went away: its memory is gone too
            pass
    return bytes(data)


def default_root(black_box_folder: str | Path | None) -> Path:
    """Next to the black box: «Documents\\FPV Uhyliant\\Копії камер» by default (its own folder's parent otherwise)."""
    if black_box_folder:
        return Path(black_box_folder).parent / FOLDER
    from flight_log import system_default_folder

    return Path(system_default_folder()).parent / FOLDER


def _safe(text: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(text or "")).strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:NAME_MAX] or "камера"


def _md5_line(out: str) -> str:
    found = re.search(r"\b([0-9a-f]{32})\b", str(out or "").lower())
    return found.group(1) if found else ""


def _free(folder: Path) -> int:
    """Free bytes on the disk of a folder that may not exist yet; unknown = enough (the writing itself tells)."""
    for place in (folder, *folder.parents):
        try:
            return shutil.disk_usage(place).free
        except OSError:
            continue
    return MAX_FLASH * 4


def read_flash(
    session, root: Path, camera: str, progress=lambda done, total: None, clock=time.time, snapshot=SNAPSHOT
) -> dict:
    """Reads the whole flash into a new folder under root; {"folder", "size", "md5", "parts"} or BackupError.

    session: the station's CameraShell (run, get). Each partition is read once over SSH and its MD5 compared with the
    camera's own (a live one: with the MD5 of its snapshot); the folder appears under its final name only when everything matched (a half copy never stays)."""
    code, out = session.run(LAYOUT_COMMAND)
    listed = partitions(out)
    if not listed:
        raise BackupError(TEXT["no-table"])

    def same(one, other):
        sums = [
            _md5_line(session.run(f"dd if=/dev/{d} bs={BLOCK} count=1 2>/dev/null | md5sum")[1]) for d in (one, other)
        ]
        return bool(sums[0]) and sums[0] == sums[1]

    parts = whole_chip(listed, offsets(out), same)
    if not parts:
        raise BackupError(TEXT["layout"])
    total = sum(size for _, size, _ in parts)
    if total > MAX_FLASH:
        raise BackupError(TEXT["too-big"].format(mb=total // (1024 * 1024)))
    needs = 2 * total + 1024 * 1024  # each partition, and all of them once more in one file
    if _free(Path(root)) < needs:
        raise BackupError(TEXT["room"].format(mb=needs // (1024 * 1024)))
    if session.run(MD5_COMMAND)[0] == 127:
        raise BackupError(TEXT["no-md5sum"])
    live = live_parts(out, listed, offsets(out))
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(clock()))
    final = Path(root) / f"{_safe(camera)} {stamp}"
    work = final.with_name(final.name + ".partial")
    done = 0
    sums = []
    whole = hashlib.md5()
    try:
        work.mkdir(parents=True, exist_ok=True)
        with open(work / "flash-all.bin", "wb") as everything:
            for dev, size, name in parts:
                base = done

                def told(got, _base=base):
                    progress(_base + got, total)

                try:
                    if dev in live:
                        data = _read_live(session, dev, size, name, told, snapshot)
                    else:
                        data = _read_checked(session, f"/dev/{dev}", size, name, told)
                except OSError as error:
                    raise BackupError(TEXT["read-error"].format(why=type(error).__name__), again=True) from None
                file = f"{dev}-{_safe(name)}.bin"
                (work / file).write_bytes(data)
                everything.write(data)
                whole.update(data)
                sums.append((hashlib.md5(data).hexdigest(), file, size))
                done += size
                progress(done, total)
        sums.append((whole.hexdigest(), "flash-all.bin", total))
        (work / "md5.txt").write_text("".join(f"{m}  {f}\n" for m, f, _ in sums), encoding="utf-8")
        (work / README).write_text(_readme(camera, stamp, parts, sums, live), encoding="utf-8")
        work.rename(final)
    except BackupError:
        shutil.rmtree(work, ignore_errors=True)
        raise
    except OSError as error:
        shutil.rmtree(work, ignore_errors=True)
        if error.errno == errno.ENOSPC:
            raise BackupError(TEXT["room"].format(mb=needs // (1024 * 1024))) from None
        raise BackupError(TEXT["disk"].format(why=error.strerror or type(error).__name__)) from None
    _drop_repeats(final, camera, live | {dev for dev, _, name in parts if "env" in name.lower()})
    return {"folder": str(final), "size": total, "md5": whole.hexdigest(), "parts": len(parts)}


def _sums(folder: Path) -> dict[str, str]:
    """md5.txt of a copy → {file: MD5}; {} when the folder is not a copy made here or holds anything else."""
    try:
        sums = {
            file: md5
            for md5, file in re.findall(r"(?m)^([0-9a-f]{32})  (.+)$", (folder / "md5.txt").read_text("utf-8"))
        }
        return sums if {f.name for f in folder.iterdir()} == {*sums, "md5.txt", README} and WHOLE in sums else {}
    except (OSError, UnicodeDecodeError):
        return {}


def _drop_repeats(new: Path, camera: str, changing: set[str]) -> None:
    """Every press makes a copy of 2 × the chip. Of this camera's whole copies with the same firmware (all but its
    settings) the first and the last KEPT stay. Another firmware, another camera, a spoilt or a foreign folder: never
    touched. new was just checked, so a good copy of this firmware always stays."""
    import flash_copies

    def firmware(sums):
        return {f: md5 for f, md5 in sums.items() if f != WHOLE and f.split("-")[0] not in changing}

    def head(folder):
        with open(folder / WHOLE, "rb") as file:
            return file.read(flash_copies.HEAD)

    name = _safe(camera)
    mine = re.compile(re.escape(name) + r" \d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}")
    if len(name) >= NAME_MAX:
        return  # cut: two cameras may share it
    try:
        ours, boot = firmware(_sums(new)), head(new)
        same = []
        for folder in sorted(new.parent.iterdir(), key=lambda p: p.name):
            sums = _sums(folder) if folder != new and mine.fullmatch(folder.name) else {}
            if (
                sums
                and ours
                and firmware(sums) == ours
                and flash_copies.same_camera(boot, head(folder))
                and hashlib.md5((folder / WHOLE).read_bytes()).hexdigest() == sums[WHOLE]
            ):
                same.append(folder)
        for folder in same[1 : 1 - KEPT]:
            shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        pass  # the copy itself is made; an old one more is no reason to stop


def _readme(camera, stamp, parts, sums, live=()) -> str:
    lines = [
        "Копія флешки камери перед «Прошивка з нуля» (FPV Uhyliant).",
        f"Камера: {camera}. Зроблено: {stamp.replace('_', ' ')}.",
        "",
        "Кожен розділ прочитано з камери й звірено за MD5 з тим, що порахувала сама камера.",
        "flash-all.bin — уся флешка підряд: її можна записати програматором, щоб повернути камеру як було",
        "(станція: «Прошивка без мережі» → програматор → крок «Прошивка» → кнопка з датою цієї копії).",
        "",
        "Увага: тут може бути старе налаштування камери з її паролями й ключами. Не викладайте цю папку в інтернет.",
        "",
        "Розділи:",
    ]
    lines += [f"  {dev}  {name:<12} {size // 1024} КБ" for dev, size, name in parts]
    written = ", ".join(name for dev, _, name in parts if dev in live)
    if written:
        lines += [
            "",
            f"У розділ {written} камера пише й під час роботи, тож він збережений таким, яким був у мить копіювання",
            "(звірено за MD5 зі знімком, який камера зробила у своїй пам'яті).",
        ]
    lines += ["", "MD5:"] + [f"  {m}  {f}" for m, f, _ in sums]
    return "\n".join(lines) + "\n"
