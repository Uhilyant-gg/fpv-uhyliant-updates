"""«Авто» on simulated links: fixed bitrates, today's «Авто» (the camera's own C code) and the new one (auto_core.c).

Runs on Linux (WSL): needs gcc and nothing else; no camera, no station, no network.

    python3 tools/auto_bench/bench.py                    the table, about a minute (--short: the one in REPORT_UA.md)
    python3 tools/auto_bench/bench.py --only steps lte --seeds 3
    python3 tools/auto_bench/bench.py --set idr=0        another model of the encoder (sim.c lists the keys)
    python3 tools/auto_bench/bench.py --agent ../uhagent.c    today's «Авто» of another version
    python3 tools/auto_bench/bench.py --trace rec.csv    a recording (README_UA.md) instead of the made ones
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auto_bench.traces import ASIDE, TRACES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "src" / "agent" / "uhagent.c"
# "today" is «Авто» of 2.1.54-rc10; "part1" is it with an outage's packets not counted as loss (rtp_relay.Outages, au_gap).
# "small" is the smaller alternative: part1 with lost packets asked for again; "small_quick": and a full frame asked for
# again every 200 ms instead of 500, as the new one does.
WHO = ("today", "part1", "small", "small_quick", "new")
SAME = {
    "today": ("old", {"gap": 1}),
    "part1": ("old", {}),
    "small": ("old", {"rtx": 120}),
    "small_quick": ("old", {"rtx": 120, "ask": 200}),
}
FIGURES = (
    ("kbps", "відео, кбіт/с"),
    ("fps", "к/с"),
    ("delay50", "затримка p50, мс"),
    ("delay95", "затримка p95, мс"),
    ("freezes", "завмирань/хв"),
    ("freezeMs", "завмерло, мс/хв"),
    ("lostPct", "не показано кадрів, %"),
    ("telemetry95", "телеметрія p95, мс"),
    ("control95", "вік команди p95, мс"),
    ("controlLate", "команда старша за 0,2 с, % часу"),
    ("give", "поступився за, с"),
    ("come", "повернувся за, с"),
    ("writes", "змін кодера/хв"),
    ("two", "камера 2, кбіт/с"),
    ("lowPct", "час на найнижчому, %"),
    ("set", "заданий бітрейт, кбіт/с"),
    ("pauses", "пауз відео"),
    ("back", "після обриву до 1 Мбіт/с, с"),
    ("picture", "після обриву до картинки, с"),
    ("spare", "запасні, % від відео"),
    ("again", "повторені, % від відео"),
)


def build(out: Path, agent: Path = AGENT, sanitize: bool = False, cc: str = "gcc") -> Path:
    """The simulator with this uhagent.c inside."""
    source = (ROOT / "tools" / "auto_bench" / "sim.c").read_text(encoding="utf-8")
    source = source.replace('"../../src/agent/uhagent.c"', f'"{agent.resolve().as_posix()}"')
    source = source.replace('"../../src/agent/auto_core.h"', f'"{(ROOT / "src/agent/auto_core.h").as_posix()}"')
    made = out.with_suffix(".c")
    made.write_text(source, encoding="utf-8")
    flags = ["-O1", "-g", "-fsanitize=address,undefined"] if sanitize else ["-O2"]
    core = ROOT / "src" / "agent" / "auto_core.c"
    subprocess.run([cc, "-w", "-pthread", *flags, "-o", str(out), str(made), str(core), "-lm"], check=True)
    return out


def run(sim: Path, trace: Path, who: str, seed: int, options: dict) -> dict:
    who, own = SAME.get(who, (who, {}))
    options = {**own, **options}
    args = [str(sim), str(trace), who, str(seed), *(f"{k}={v}" for k, v in options.items())]
    done = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise RuntimeError(f"{' '.join(args)}: {done.returncode}\n{done.stderr[-2000:]}")
    return json.loads(done.stdout)


def compare(sim: Path, work: Path, names, seeds: int, extra: dict, who=WHO, workers: int = 4, first: int = 0) -> dict:
    """{trace: {who: [figures of each seed]}}. At most `workers` at once: the PC may be busy with something else."""
    jobs = []
    for name in names:
        maker, _, options = TRACES[name]
        for seed in range(first, first + seeds):
            path = maker(1000 + seed).save(work / f"{name}-{seed}.csv")
            jobs += [(name, w, seed, path, {**options, **extra}) for w in who]
    with ThreadPoolExecutor(workers) as pool:
        got = list(pool.map(lambda j: run(sim, j[3], j[1], j[2], j[4]), jobs))
    out: dict = {}
    for (name, w, *_), figures in zip(jobs, got):
        out.setdefault(name, {}).setdefault(w, []).append(figures)
    return out


ONE_DIGIT = set("fps freezes lostPct give come writes lowPct back picture spare again controlLate".split())


def cell(runs: list[dict], key: str) -> str:
    values = [r[key] for r in runs if r[key] >= 0]
    if not values:
        return "—"
    digits = 1 if key in ONE_DIGIT else 0
    mid, low, high = statistics.median(values), min(values), max(values)
    text = f"{mid:.{digits}f}"
    return text if high - low < 0.5 * 10**-digits else f"{text} ({low:.{digits}f}–{high:.{digits}f})"


def table(result: dict, titles: dict) -> str:
    lines = []
    for name, by in result.items():
        lines += [f"### {titles.get(name, name)} (`{name}`)", "", "| | " + " | ".join(by) + " |"]
        lines.append("|---" * (len(by) + 1) + "|")
        for key, label in FIGURES:
            if key == "two" and not any(r["two"] for runs in by.values() for r in runs):
                continue
            if key in ("give", "come", "back", "picture") and all(r[key] < 0 for runs in by.values() for r in runs):
                continue
            lines.append(f"| {label} | " + " | ".join(cell(runs, key) for runs in by.values()) + " |")
        lines.append("")
    return "\n".join(lines)


SHORT = (
    ("lowPct", "найнижчий, %"),
    ("kbps", "кбіт/с"),
    ("fps", "к/с"),
    ("pauses", "пауз"),
    ("freezes", "завмирань/хв"),
    ("freezeMs", "завмерло, мс/хв"),
    ("lostPct", "не показано, %"),
    ("back", "до 1 Мбіт/с, с"),
    ("picture", "до картинки, с"),
    ("delay50", "затримка p50"),
    ("delay95", "p95"),
    ("again", "повтори, %"),
    ("spare", "запасні, %"),
    ("control95", "вік команди p95"),
    ("controlLate", "старша 0,2 с, %"),
)


def short_table(result: dict, titles: dict) -> str:
    """One line for a controller on a link, the medians only."""
    lines = ["| Лінія | «Авто» | " + " | ".join(label for _, label in SHORT) + " |", "|---" * (len(SHORT) + 2) + "|"]
    for name, by in result.items():
        title = f"{titles.get(name, name)} (`{name}`)"
        for who, runs in by.items():
            cells = " | ".join(cell(runs, key).split(" ")[0] for key, _ in SHORT)
            lines.append(f"| {title} | {who} | {cells} |")
            title = ""
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--only", nargs="*", choices=list(TRACES), default=[n for n in TRACES if n not in ASIDE])
    p.add_argument("--who", nargs="*", default=list(WHO))
    p.add_argument("--seeds", type=int, default=8)
    p.add_argument(
        "--first",
        type=int,
        default=7000,
        help="the first seed; those under 4000 set the new one's numbers, those from 5000 on are in the reports: after a change take new ones",
    )
    p.add_argument("--set", nargs="*", default=[], metavar="key=value")
    p.add_argument("--agent", type=Path, default=AGENT)
    p.add_argument("--trace", type=Path)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--json", type=Path)
    p.add_argument("--short", action="store_true", help="medians only, one line for a controller on a link")
    a = p.parse_args(argv)
    extra = dict(item.split("=", 1) for item in a.set)
    if hasattr(os, "nice"):
        os.nice(10)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        sim = build(work / "sim", a.agent)
        if a.trace:
            result = {a.trace.stem: {w: [run(sim, a.trace, w, s, extra) for s in range(a.seeds)] for w in a.who}}
        else:
            result = compare(sim, work, a.only, a.seeds, extra, a.who, a.workers, a.first)
    if a.json:
        a.json.write_text(json.dumps(result), encoding="utf-8")
    show = short_table if a.short else table
    print(show(result, {name: item[1] for name, item in TRACES.items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
