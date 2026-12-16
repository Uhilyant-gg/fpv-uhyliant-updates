"""A full copy of the camera's flash on the PC before «Прошивка з нуля» (owner, 2026-12-16 «Так, роби»).

The flash from scratch wipes everything the camera had (another vendor's firmware, its settings and keys). Before the
station writes anything, it reads every flash partition the camera lists in /proc/mtd over SSH, checks each piece by
MD5 against the camera's own `md5sum` of the same partition, and saves it next to the black box:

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

import hashlib
import re
import shutil
import time
from pathlib import Path

FOLDER = "Копії камер"
README = "Про копію.txt"
MTD = re.compile(r'(?m)^(mtd\d+):\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+"([^"]+)"')
MAX_FLASH = 64 * 1024 * 1024  # a NOR camera's flash is 8–32 MB; anything over this is not read whole
PIECE = 256 * 1024

TEXT = {
    "read": "Зберігаю копію флешки камери на ПК",
    "no-table": "камера не показала розділів своєї флешки (/proc/mtd)",
    "too-big": "флешка камери завелика для копії ({mb} МБ)",
    "short": "розділ {name} прочитався не повністю",
    "mismatch": "розділ {name} на ПК не збігається з камерою (MD5)",
    "no-md5": "камера не порахувала MD5 розділу {name}",
    "disk": "не вдалося записати копію на диск ПК: {why}",
    "read-error": "камера перестала віддавати флешку: {why}",
}


class BackupError(Exception):
    """The copy could not be made or checked: the reason in plain Ukrainian (no path, no secret)."""


def partitions(text: str) -> list[tuple[str, int, str]]:
    """/proc/mtd → [(device, size in bytes, name)] in the camera's order."""
    return [(dev, int(size, 16), name) for dev, size, name in MTD.findall(str(text or ""))]


def default_root(black_box_folder: str | Path | None) -> Path:
    """Next to the black box: «Documents\\FPV Uhyliant\\Копії камер» by default (its own folder's parent otherwise)."""
    if black_box_folder:
        return Path(black_box_folder).parent / FOLDER
    from flight_log import system_default_folder

    return Path(system_default_folder()).parent / FOLDER


def _safe(text: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(text or "")).strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:40] or "камера"


def _md5_line(out: str) -> str:
    found = re.search(r"\b([0-9a-f]{32})\b", str(out or "").lower())
    return found.group(1) if found else ""


def read_flash(session, root: Path, camera: str, progress=lambda done, total: None, clock=time.time) -> dict:
    """Reads the whole flash into a new folder under root; {"folder", "size", "md5", "parts"} or BackupError.

    session: the station's CameraShell (run, get). Each partition is read once over SSH and its MD5 compared with the
    camera's own; the folder appears under its final name only when everything matched (a half copy never stays)."""
    code, table = session.run("cat /proc/mtd")
    parts = partitions(table) if code == 0 else []
    if not parts:
        raise BackupError(TEXT["no-table"])
    total = sum(size for _, size, _ in parts)
    if total <= 0 or total > MAX_FLASH:
        raise BackupError(TEXT["too-big"].format(mb=total // (1024 * 1024)))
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
                    data = session.get(f"/dev/{dev}", size, progress=told)
                    _, out = session.run(f"md5sum /dev/{dev}")
                except OSError as error:
                    raise BackupError(TEXT["read-error"].format(why=type(error).__name__)) from None
                if len(data) != size:
                    raise BackupError(TEXT["short"].format(name=name))
                camera_md5 = _md5_line(out)
                if not camera_md5:
                    raise BackupError(TEXT["no-md5"].format(name=name))
                pc_md5 = hashlib.md5(data).hexdigest()
                if pc_md5 != camera_md5:
                    raise BackupError(TEXT["mismatch"].format(name=name))
                file = f"{dev}-{_safe(name)}.bin"
                (work / file).write_bytes(data)
                everything.write(data)
                whole.update(data)
                sums.append((pc_md5, file, size))
                done += size
                progress(done, total)
        sums.append((whole.hexdigest(), "flash-all.bin", total))
        (work / "md5.txt").write_text("".join(f"{m}  {f}\n" for m, f, _ in sums), encoding="utf-8")
        (work / README).write_text(_readme(camera, stamp, parts, sums), encoding="utf-8")
        work.rename(final)
    except BackupError:
        shutil.rmtree(work, ignore_errors=True)
        raise
    except OSError as error:
        shutil.rmtree(work, ignore_errors=True)
        raise BackupError(TEXT["disk"].format(why=error.strerror or type(error).__name__)) from None
    return {"folder": str(final), "size": total, "md5": whole.hexdigest(), "parts": len(parts)}


def _readme(camera, stamp, parts, sums) -> str:
    lines = [
        "Копія флешки камери перед «Прошивка з нуля» (FPV Uhyliant).",
        f"Камера: {camera}. Зроблено: {stamp.replace('_', ' ')}.",
        "",
        "Кожен розділ прочитано з камери й звірено за MD5 з тим, що порахувала сама камера.",
        "flash-all.bin — уся флешка підряд: її можна записати програматором, щоб повернути камеру як було.",
        "",
        "Увага: тут може бути старе налаштування камери з її паролями й ключами. Не викладайте цю папку в інтернет.",
        "",
        "Розділи:",
    ]
    lines += [f"  {dev}  {name:<12} {size // 1024} КБ" for dev, size, name in parts]
    lines += ["", "MD5:"] + [f"  {m}  {f}" for m, f, _ in sums]
    return "\n".join(lines) + "\n"
