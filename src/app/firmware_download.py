"""The verified download of Uhiles, our camera firmware (firmware_pin.OWN), from fpv-uhyliant-firmware's GitHub
Releases. The only firmware the station puts on a camera (owner, 2026-12-08): network flash (camera_reflash) and
adapter / programmer (camera_flash) both take it from here. Fail-closed: only that repository's release (GitHub's
release storage after redirects), the pinned size and SHA-256, kept in a cache by its SHA-256."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import firmware_pin

GITHUB_ASSET_HOSTS = ("release-assets.githubusercontent.com", "objects.githubusercontent.com")
MAX_FIRMWARE_BYTES = 64 * 1024 * 1024
NETWORK_TIMEOUT = 15


def _sha(value) -> str:
    value = str(value or "").strip().lower()
    return value if len(value) == 64 and all(c in "0123456789abcdef" for c in value) else ""


def allowed_url(value, final=False, stock=False) -> bool:
    """Our firmware repository's release on GitHub (stock: OpenIPC's own release, for «Повернути стандартну
    прошивку», or our mirror of it in fpv-uhyliant-releases); final: where a download ended after redirects (GitHub's release storage is allowed there, the file's
    SHA-256 is checked anyway)."""
    try:
        p = urlparse(str(value or "").strip())
        if p.scheme != "https" or p.username or p.password or not p.path:
            return False
        releases = (firmware_pin.STOCK_MIRROR, firmware_pin.STOCK_RELEASES) if stock else (firmware_pin.OWN_RELEASES,)
        if p.hostname == "github.com" and p.path.startswith(releases):
            return True
        return final and p.hostname in GITHUB_ASSET_HOSTS
    except ValueError:
        return False


def _check_bytes(data, artifact) -> bool:
    if not isinstance(artifact, dict):
        return False
    expected = _sha(artifact.get("sha256"))
    try:
        expected_size = int(artifact.get("size"))
    except (TypeError, ValueError):
        return False
    if not expected or expected_size <= 0 or expected_size > MAX_FIRMWARE_BYTES:
        return False
    return len(data) == expected_size and hashlib.sha256(data).hexdigest() == expected


def verify_download(path, artifact) -> bool:
    """The file has exactly the pinned size and SHA-256."""
    if not isinstance(artifact, dict):
        return False
    expected = _sha(artifact.get("sha256"))
    try:
        expected_size = int(artifact.get("size"))
    except (TypeError, ValueError):
        return False
    if not expected or expected_size <= 0 or expected_size > MAX_FIRMWARE_BYTES:
        return False
    h = hashlib.sha256()
    size = 0
    try:
        with Path(path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                size += len(chunk)
                if size > expected_size:
                    return False
                h.update(chunk)
    except OSError:
        return False
    return size == expected_size and h.hexdigest() == expected


def _read_response(response, limit: int, stock=False) -> bytes:
    if not allowed_url(response.geturl(), final=True, stock=stock):
        raise ValueError("Посилання на прошивку веде не на сервер прошивки: завантаження зупинено")
    declared = response.headers.get("Content-Length")
    if declared:
        try:
            declared_size = int(declared)
        except ValueError as exc:
            raise ValueError("Не вдалося перевірити розмір прошивки") from exc
        if declared_size < 0 or declared_size > limit:
            raise ValueError("Файл прошивки більший, ніж має бути: завантаження зупинено")
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Файл прошивки більший, ніж має бути: завантаження зупинено")
    return data


def verified_bytes(path, artifact) -> bytes:
    """The file's content, read ONCE and checked against the pin in memory: what is checked is what is flashed (a file
    swapped between a check and a later read cannot get through)."""
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise ValueError("Файл прошивки не прочитано: прошивку не встановлено") from error
    if not _check_bytes(data, artifact):
        raise ValueError("Файл прошивки не збігається з перевіреною версією Uhiles (SHA-256): прошивку не встановлено")
    return data


class FirmwareDownload:
    def __init__(self, cache_dir, opener=None):
        self.cache = Path(cache_dir)
        self.opener = opener or urllib.request.urlopen

    def fetch_stock_bytes(self, platform) -> bytes:
        """The official OpenIPC build of this chip («Повернути стандартну прошивку»), verified in memory."""
        pin = firmware_pin.stock(platform)
        if pin is None:
            raise ValueError(f"Стандартної прошивки для {platform} у станції немає: лише через адаптер")
        path = self._fetch(pin, "openipc-", stock=True)
        try:
            return verified_bytes(path, pin)
        except ValueError as error:
            raise ValueError(
                "Файл стандартної прошивки не збігається з перевіреним (SHA-256): нічого не записано"
            ) from error

    def fetch_own_bytes(self, platform) -> bytes:
        """The pinned image itself, verified in memory (flash from these bytes, never re-read the file)."""
        path = self.fetch_own(platform)
        return verified_bytes(path, firmware_pin.own(platform))

    def fetch_own(self, platform) -> str:
        """Our pinned image for this chip, checked by its SHA-256. Returns the path; raises ValueError with a plain
        reason."""
        pin = firmware_pin.own(platform)
        if pin is None:
            raise ValueError(f"Прошивки Uhiles для {platform} ще немає")
        return self._fetch(pin, "uhiles-")

    def _fetch(self, pin, prefix, stock=False) -> str:
        expected = _sha(pin.get("sha256"))
        try:
            size = int(pin.get("size"))
        except (TypeError, ValueError):
            size = 0
        # Our mirror first (stock builds: fpv-uhyliant-releases), the pin's own «url» after it; each file is checked by
        # its SHA-256, a wrong or unreachable source only moves on to the next one.
        urls = [u for u in (pin.get("mirror"), pin.get("url")) if u]
        if not urls or not all(allowed_url(u, stock=stock) for u in urls):
            raise ValueError("Невалідні дані прошивки")
        if not expected or size <= 0 or size > MAX_FIRMWARE_BYTES:
            raise ValueError("Невалідні дані прошивки")
        self.cache.mkdir(parents=True, exist_ok=True)
        target = self.cache / (prefix + expected[:16] + ".tgz")
        if target.is_file() and verify_download(target, pin):
            return str(target)
        error = None
        for url in urls:
            try:
                self._download(url, pin, size, prefix, target, stock)
                return str(target)
            except (OSError, ValueError) as failed:
                error = failed
        if isinstance(error, OSError):  # no internet and no file in the cache: said plainly (owner 2026-12-15)
            raise ValueError(f"Немає файлу прошивки {pin['version']} — підключіться до інтернету") from error
        raise error

    def _download(self, url, pin, size, prefix, target, stock):
        request = urllib.request.Request(
            url, headers={"Accept": "application/octet-stream", "User-Agent": "FPV-Uhyliant/firmware"}
        )
        with self.opener(request, timeout=NETWORK_TIMEOUT) as response:
            data = _read_response(response, size, stock)
        fd, tmp = tempfile.mkstemp(prefix=prefix, suffix=".part", dir=self.cache)
        os.close(fd)
        try:
            Path(tmp).write_bytes(data)
            if not verify_download(tmp, pin):
                raise ValueError(
                    f"Файл прошивки не збігається з перевіреною версією {pin['version']} (SHA-256): "
                    "прошивку не встановлено"
                )
            os.replace(tmp, target)
        finally:
            Path(tmp).unlink(missing_ok=True)

    def prefetch(self, delay=20.0, platforms=None) -> threading.Timer:
        """Right after the station started (so after an update too): the pinned image is fetched in the background and
        kept by its SHA-256, so «Додати»/«Оновити» do not wait for a download and work without internet at the drone
        (audit 2.1.37). Never raises, never blocks startup; a failure only means the download happens when asked, as
        before. Images of older pins are removed from the cache. Returns the (started) timer."""

        def work():
            for platform in platforms or list(firmware_pin.OWN):
                try:
                    keep = self.fetch_own(platform)
                except (ValueError, OSError):
                    continue
                self._drop_old(keep)

        timer = threading.Timer(delay, work)
        timer.daemon = True
        timer.start()
        return timer

    def _drop_old(self, keep):
        """The cache holds the pinned image only: files of earlier pins (uhiles-<sha>.tgz, left .part) are removed."""
        wanted = {Path(keep).name}
        for pin in firmware_pin.OWN.values():
            expected = _sha(pin.get("sha256"))
            if expected:
                wanted.add("uhiles-" + expected[:16] + ".tgz")
        try:
            for path in self.cache.glob("uhiles-*"):
                if path.name not in wanted:
                    path.unlink(missing_ok=True)
        except OSError:
            pass
