"""Pure helpers for flight video recording (DVR).

Kept free of Qt so file naming, folder checks and the texts shown to the pilot
are tested directly.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import disk_kind

MIN_FREE_BYTES = 500 * 1024 * 1024
STOP_FREE_BYTES = 200 * 1024 * 1024
# A disk the person did not choose (other_disks): far from full before and after.
OTHER_MIN_FREE_BYTES = 20 * 1024**3
OTHER_STOP_FREE_BYTES = 10 * 1024**3
MAX_CAMERA_NAME = 40

_PROBLEMS = {
    "folder-unavailable": "Немає доступу до папки для записів. Виберіть іншу папку в розділі «Запис відео».",
    "low-space": "На диску з папкою для записів замало місця. Звільніть місце або виберіть іншу папку.",
    "no-video": "Запис можна почати, коли на екрані є відео з камери.",
    "recorder-failed": "Не вдалося записати відео. Перевірте папку для записів і спробуйте ще раз.",
    "disk-full": "Запис зупинено: на диску закінчується місце. Записане відео збережено.",
    "not-growing": "Запис зупинено: файл запису перестав рости (диск зник або не відповідає). Записане збережено.",
    "disk-silent": "Запис зупинено: диск не відповідає. Чи збереглося відео, буде видно, коли він знову запрацює.",
}
# Said once when the recording had to go somewhere else (audit 2.1.48, V6): the pilot keeps flying, REC stays honest.
_MOVED = {
    "folder-unavailable": "Папка для записів недоступна: запис іде в запасну папку ",
    "low-space": "На диску з папкою для записів замало місця: запис іде в запасну папку ",
    "disk-full": "На диску закінчується місце: запис продовжено в запасній папці ",
    "not-growing": "Файл запису перестав рости (диск зник?): запис продовжено в запасній папці ",
}
SILENT_DISK_TEXT = "Диск із цим відео не відповідає. Спробуйте ще раз, коли він знову запрацює."
FILE_LIMIT_TEXT = "Цей диск не вміє зберігати файли, більші за 4 ГБ: запис іде далі в новому файлі."


def moved_text(code: str, folder) -> str:
    return _MOVED.get(code, _MOVED["folder-unavailable"]) + str(folder) + "."


def default_recordings_folder() -> str:
    home = os.environ.get("UH_TEST_DATA") or Path.home()  # a test never writes into the pilot's folder
    return str(Path(home) / "Videos" / "FPV Uhyliant")


def problem_text(code: str) -> str:
    return _PROBLEMS.get(code, _PROBLEMS["recorder-failed"])


def is_failure(text: str) -> bool:
    """``text`` says that a record did not start or broke (not merely that there is no video to record)."""
    return text != _PROBLEMS["no-video"] and text in _PROBLEMS.values()


def _safe_camera_name(name: str) -> str:
    cleaned = re.sub(r"[^\w-]+", "-", str(name or ""), flags=re.UNICODE).strip("-_")
    return cleaned[:MAX_CAMERA_NAME]


def recording_file_name(now: datetime, camera_name: str = "") -> str:
    stamp = now.strftime("%Y-%m-%d_%H-%M-%S")
    camera = _safe_camera_name(camera_name)
    return f"FPV_{camera}_{stamp}.mp4" if camera else f"FPV_{stamp}.mp4"


def unique_path(folder: Path | str, name: str) -> Path:
    folder = Path(folder)
    candidate = folder / name
    stem, suffix = os.path.splitext(name)
    counter = 2
    while candidate.exists():
        candidate = folder / f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def other_disks(folders) -> list[str]:
    """A folder for recordings on every other disk inside this PC that none of ``folders`` is on: the last places a
    record goes to when theirs are full or gone. It asks the disks what they are: never on the screen's thread."""
    try:
        letters = disk_kind.inner_letters(but={Path(folder).drive for folder in folders})
    except (AttributeError, OSError, ValueError):
        return []
    return [str(Path(letter + "\\") / "FPV Uhyliant") for letter in letters]


def belongs_to(path: Path | str, mains) -> bool:
    """``path`` is one of these recordings or camera 2's file beside one (camera_thermal.recording_path)."""
    path = Path(os.path.normcase(str(path)))
    for main in mains:
        main = Path(os.path.normcase(str(main)))
        if path.parent == main.parent and (
            path.name == main.name
            or path.suffix == main.suffix  # not the half-made copy of one being mended (crash_mp4.MENDED)
            and path.name.startswith((main.stem + "_thermal.", main.stem + "_thermal_", main.stem + " — "))
        ):
            return True
    return False


def files_of(mains) -> list[Path]:
    """What is on the disk of these recordings, camera 2's files too."""
    found = []
    for folder in dict.fromkeys(Path(main).parent for main in mains):
        try:
            found += [p for p in folder.iterdir() if p.is_file() and belongs_to(p, mains)]
        except OSError:
            continue  # that disk is not here now
    return found


def free_bytes(folder: Path | str) -> int | None:
    """Of the disk of ``folder``, which may not be made yet; None when the disk does not say."""
    folder = Path(folder)
    while not os.path.exists(folder) and folder.parent != folder:
        folder = folder.parent
    try:
        return int(shutil.disk_usage(str(folder)).free)
    except OSError:
        return None


def check_folder(folder: Path | str, min_free: int = MIN_FREE_BYTES, sure=False, wanted=lambda: True) -> str:
    """Return "" when recording into ``folder`` can start, else a problem code.

    A missing folder is created only where there is room, writability is probed with a temporary file, and what was
    created for a folder that is refused goes again. ``sure``: a disk that does not say how much room it has is refused.
    ``wanted``: nobody waits for the folder any more when it says False.
    """
    text = str(folder or "").strip()
    if not text or not Path(text).is_absolute():
        return "folder-unavailable"
    path = Path(text)
    free = free_bytes(path)
    if free is not None and free < min_free:
        return "low-space"
    if sure and free is None or not wanted():
        return "folder-unavailable"
    made = []
    try:
        for part in reversed((path, *path.parents)):
            if not os.path.exists(part):
                try:
                    part.mkdir()
                    made.append(part)
                except FileExistsError:
                    pass  # by somebody else just now
        if path.is_dir():
            handle, probe = tempfile.mkstemp(prefix=".fpv-write-check-", dir=str(path))
            os.close(handle)
            os.remove(probe)
            if wanted():
                return ""
    except OSError:
        pass
    for part in reversed(made):
        try:
            part.rmdir()  # only an empty one goes
        except OSError:
            break
    return "folder-unavailable"


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def format_free_space(free: int | None) -> str:
    if free is None:
        return ""
    gb = free / (1024**3)
    if gb >= 10:
        return f"вільно {gb:.0f} ГБ"
    if gb >= 1:
        return f"вільно {gb:.1f} ГБ".replace(".", ",")
    return f"вільно {free // (1024**2)} МБ"
