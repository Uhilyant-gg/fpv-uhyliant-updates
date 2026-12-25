"""A read-only report of a camera that is not in the catalogue yet (src/app/camera_report.py, docs/ADD_CAMERA_UA.md).

    python tools/camera_report.py 192.168.1.10             asks the camera over ssh (its password is typed into ssh itself)
    python tools/camera_report.py --dump full.bin          a programmer's copy of the whole chip, no camera needed
    python tools/camera_report.py --script                 only prints the commands, to look at or to run by hand
    ... --out report.txt                                   into a file instead of the screen

Nothing is written to the camera. The dump itself holds the old firmware's keys and passwords: keep it on the PC, never
send it on; the report has none.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "app"))

import camera_report  # noqa: E402

WAIT_S = 60


def ask(host: str, user: str) -> str:
    if host.startswith("-") or user.startswith("-"):
        raise SystemExit("Адреса камери не може починатися з «-».")
    done = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=10", f"{user}@{host}", "sh -s"],
        input=camera_report.SCRIPT.encode(),
        stdout=subprocess.PIPE,
        timeout=WAIT_S,
        check=False,
    )
    answer = done.stdout.decode("utf8", "replace")
    if camera_report.MARK not in answer:
        raise SystemExit("Камера не відповіла: перевірте адресу й пароль.")
    return answer


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Звіт про камеру, лише читання")
    parser.add_argument("host", nargs="?")
    parser.add_argument("--user", default="root")
    parser.add_argument("--dump", type=Path)
    parser.add_argument("--script", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
    if args.script:
        print(camera_report.SCRIPT, end="")
        return 0
    if args.dump:
        report = camera_report.from_dump(args.dump.read_bytes())
    elif args.host:
        report = camera_report.from_answer(ask(args.host, args.user))
    else:
        parser.error("потрібна адреса камери або --dump")
    text = camera_report.text(report)
    if args.out:
        args.out.write_text(text, encoding="utf8")
        print(f"Звіт: {args.out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
