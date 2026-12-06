"""The developer's SSH key for our own camera firmware (docs/OWN_FIRMWARE_PLAN_UA.md, «Безпека»).

Only the owner runs this, on his own PC, and keeps the private part: on a flash drive, protected by a passphrase,
with a second copy. Only the public part (.pub) goes into the firmware (usr/share/uhyliant/keys/) and the station.
Nobody else ever creates or holds this key; the tool never writes into a repository and never prints the private part.

    python tools/developer_key.py create E:\\uhyliant-key      # asks the passphrase twice
    python tools/developer_key.py check E:\\uhyliant-key\\uhyliant-developer.key   # copy still opens?
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import base64
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY_NAME = "uhyliant-developer.key"
MIN_PASSPHRASE = 12


def fingerprint(public_line: str) -> str:
    """OpenSSH's SHA256 fingerprint of a public key line («ssh-ed25519 AAAA… comment»)."""
    blob = base64.b64decode(public_line.split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def _inside_repository(path: Path) -> bool:
    for parent in [path, *path.parents]:
        if (parent / ".git").exists():
            return True
    return False


def create(folder: Path, passphrase: str, *, now: float | None = None) -> tuple[Path, str]:
    """Writes <folder>/uhyliant-developer.key (OpenSSH, encrypted) and .pub; returns (key path, public line)."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise ValueError(f"Пароль-фраза закоротка: щонайменше {MIN_PASSPHRASE} символів.")
    folder = folder.resolve()
    if _inside_repository(folder):
        raise ValueError("Ключ не можна класти в репозиторій. Оберіть флешку або іншу папку.")
    key_path = folder / KEY_NAME
    pub_path = folder / (KEY_NAME + ".pub")
    if key_path.exists() or pub_path.exists():
        raise ValueError(f"Тут уже є ключ ({key_path}). Старий не перезаписую.")
    folder.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.BestAvailableEncryption(passphrase.encode("utf-8")),
    )
    stamp = time.strftime("%Y%m%d", time.localtime(now))
    public = (
        key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        + f" uhyliant-developer-{stamp}"
    )
    key_path.write_bytes(private)
    pub_path.write_text(public + "\n", encoding="ascii")
    return key_path, public


def check(key_path: Path, passphrase: str) -> str:
    """Opens the key with the passphrase; returns its public line (raises ValueError when it does not open)."""
    try:
        key = serialization.load_ssh_private_key(key_path.read_bytes(), passphrase.encode("utf-8"))
    except (ValueError, TypeError) as error:
        raise ValueError("Ключ не відкривається: неправильна пароль-фраза або пошкоджений файл.") from error
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Це не ключ розробника (не Ed25519).")
    return key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ключ розробника для нашої прошивки камери")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create", help="створити ключ у папці (флешка)").add_argument("folder", type=Path)
    sub.add_parser("check", help="перевірити, що копія ключа відкривається").add_argument("key", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            first = getpass.getpass(f"Пароль-фраза (≥{MIN_PASSPHRASE} символів, не показується): ")
            if getpass.getpass("Ще раз: ") != first:
                print("Пароль-фрази різні. Нічого не створено.")
                return 1
            key_path, public = create(args.folder, first)
            print(f"Готово: {key_path}")
            print(f"Публічна частина: {key_path}.pub  ({fingerprint(public)})")
            print("1) Скопіюйте цю папку на другу флешку і сховайте окремо.")
            print("2) Пароль-фразу запишіть на папері, не на ПК.")
            print("3) У прошивку й станцію передається лише файл .pub.")
        else:
            public = check(args.key, getpass.getpass("Пароль-фраза: "))
            print(f"Ключ відкривається. {fingerprint(public)}")
    except ValueError as error:
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
