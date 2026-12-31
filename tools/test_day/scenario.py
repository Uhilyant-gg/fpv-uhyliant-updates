"""One command that checks the station on one or several PCs by itself and ends with one report in Ukrainian.

    python tools/test_day/scenario.py watch                       what runs now: link, picture, telemetry, load, faults
    python tools/test_day/scenario.py watch --host CAMERA         the same and the camera itself over SSH
    python tools/test_day/scenario.py windows                     opens and closes the trial station's windows, one by one
    python tools/test_day/scenario.py start --cycles 5            starts and closes a trial station of its own
    python tools/test_day/scenario.py handover --seconds 240      a person hands the controls over; who steered, and when
    python tools/test_day/scenario.py virtual --host VCAM         the same checks on a virtual camera, no drone

Every PC of the settings file (pcs.py) is measured over the same time. A check ends as good, a fault, or not checked with
the reason. Nothing here sends ARM, sticks or a setting to anything, and no flight is opened here.
Exit code: 0 good, 1 a fault, 2 no fault but a PC or the camera could not be checked at all.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
for path in (HERE.parent, HERE.parents[1] / "src" / "app"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from test_day import camera, collect, pc, pcs, sanitize  # noqa: E402

GOOD, FAULT, UNKNOWN = True, False, None
LIMITS = {
    "latencyLocalMs": 50,  # p95; measured at home 13-14
    "latencyFarMs": 300,
    "lossLocalPct": 0.5,  # p95; at home none is right
    "lossFarPct": 3,
    "fps": 10,  # median: the lowest preset gives 15
    "ctrlAgeMs": 200,  # older than this the station itself says the radio is not sent
    "cameraC": 85,
    "cameraCpu": 80,
    "pcCpu": 90,
    "freeMb": 500,
    "grewMb": 200,
    "stallMs": 300,
    "firstMs": 15_000,
    "cameraMs": 90_000,
    "closeMs": 5_000,
    "overlapS": 1.0,
    "bothS": 2.0,  # two pilots at once: the clocks of two PCs and the black box's one second
    "nobodyS": 15.0,  # a takeover is allowed after 10 s when the pilot's station is wholly silent
    "idleS": 35.0,  # and after 30 s when it is on the line but sends no commands
}
SECONDS = {"watch": 40, "windows": 40, "handover": 240, "virtual": 25, "start": 0}
HANDS = (
    "увійти в акаунт, пароль, пошта (пароль вводиться лише в станції)",
    "«Політ» на ПК з пультом: відкрити й залишити (без пульта це робить пробна станція за командою)",
    "передати керування й забрати його назад (на обох ПК має працювати свій пульт)",
    "перехопити: через 10 с, коли станція пілота мовчить зовсім, і через 30 с, коли вона на зв’язку без команд",
    "ARM, мотори, пульт, живлення, кабелі",
    "дозволи Windows («Так») і видалення чогось на другому ПК",
)


def row(name, ok, value="") -> dict:
    return {"name": name, "ok": ok, "value": str(value)}


def under(name, found, key, limit, unit) -> dict:
    """The value ``key`` of ``found`` (probe.numbers) must stay under ``limit``."""
    if not found:
        return row(name, UNKNOWN, "немає даних")
    return row(name, found[key] <= limit, f"{found['med']:g} {unit}, найгірше {found['max']:g} (межа {limit:g})")


def most(states) -> str:
    return max(states, key=states.get) if states else ""


# --- one PC -----------------------------------------------------------------------------------------------------
def judge_load(load) -> list[dict]:
    if load.get("failed") or not load.get("samples"):
        return [row("Навантаження ПК", UNKNOWN, load.get("failed") or "не виміряно")]
    out = [
        under("Процесор ПК", load["pcCpu"], "med", LIMITS["pcCpu"], "%"),
        row("Вільна пам’ять ПК", load["freeMb"]["min"] >= LIMITS["freeMb"], f"найменше {load['freeMb']['min']:g} МБ"),
    ]
    if not load["withStation"]:
        return out + [row("Станція працює", UNKNOWN, "на цьому ПК станцію не відкрито")]
    fell = load["restarted"] or load["gone"]
    out.append(row("Станція не закривалась сама", not fell, "закрилась або запустилась знову" if fell else ""))
    out.append(
        row(
            "Пам’ять станції не росте",
            load["mbGrew"] <= LIMITS["grewMb"],
            f"{load['mb']['med']:g} МБ, за час перевірки {load['mbGrew']:+d}",
        )
    )
    return out


def judge_flight(flight, home=False) -> list[dict]:
    if not flight or not flight["settled"]:
        why = "політ не відкрито" if not flight else "політ щойно відкрито, даних замало"
        return [row("Політ: зв’язок, відео, телеметрія, керування", UNKNOWN, why)]
    values, states, out = flight["values"], flight["states"], []
    links = states["link"]
    local = most(links) == "local"
    where = "Local" if local else "Far"
    way = ", ".join([*links, *states["videoVia"]]) or "немає даних"
    fps = values["fps"]
    watches = flight["readerSeconds"] == flight["settled"]
    dark = not watches and bool(fps) and not fps["max"]  # not one picture: the path and the losses were not measured
    if dark:
        out.append(row("Шлях зв’язку", UNKNOWN, "відео не було зовсім"))
    else:
        out.append(row("Шлях зв’язку", (len(links) == 1 and (local or not home)) if links else UNKNOWN, way))
    if watches:
        out.append(row("Відео, втрати, затримка", UNKNOWN, "цей ПК лише дивиться: літає інший"))
    elif dark:
        out.append(row("Відео", False, "жодного кадру: камера вимкнена або до неї немає зв’язку"))
        out.append(row("Втрати, затримка", UNKNOWN, "відео не було зовсім"))
    else:
        lost = flight["ownLost"]
        out.append(under("Затримка мережі", values["latencyMs"], "p95", LIMITS[f"latency{where}Ms"], "мс"))
        out.append(under("Втрати", values["lossPct"], "p95", LIMITS[f"loss{where}Pct"], "%"))
        out.append(
            row("Кадри", fps["med"] >= LIMITS["fps"], f"{fps['med']:g} к/с, найменше {fps['min']:g}")
            if fps
            else row("Кадри", UNKNOWN, "немає даних")
        )
        out.append(row("Відео не зникало", not lost, f"без відео {lost} с" if lost else ""))
    fc = states["fcOk"]
    if fc.get("True"):
        silent = sum(n for key, n in fc.items() if key != "True")
        out.append(
            row("Телеметрія польотника", not silent, f"мовчав {silent} с" if silent else most(states["fcProto"]))
        )
    else:
        out.append(row("Телеметрія польотника", UNKNOWN, "польотник не відповідає станції"))
    if any(name == "steers" for _, name in flight["roles"]):
        out.append(under("Команди пульта свіжі", values["ctrlAgeMs"], "p99", LIMITS["ctrlAgeMs"], "мс"))
    else:
        out.append(row("Команди пульта свіжі", UNKNOWN, "цей ПК не керував"))
    gaps = flight["gaps"]
    out.append(
        row("Чорна скринька пише щосекунди", not gaps, f"пропусків {gaps}" if gaps else f"{flight['seconds']} с")
    )
    slow = [ms for ms in flight["stalls"] if ms >= LIMITS["stallMs"]]
    out.append(row("Екран не завмирав", not slow, f"найдовше {slow[0]:g} мс, разів {len(slow)}" if slow else ""))
    out.append(under("Температура камери", values["camTempC"], "max", LIMITS["cameraC"], "°C"))
    out.append(under("Процесор камери", values["camCpu"], "med", LIMITS["cameraCpu"], "%"))
    return out


def judge_windows(found) -> list[dict]:
    if found.get("skipped"):
        return [row("Вікна", UNKNOWN, found["skipped"])]
    out = []
    for w in found["rows"]:
        if "refused" in w:
            out.append(row(f"Вікно {w['name']}", UNKNOWN, w["refused"]))
            continue
        ok = w["openMs"] is not None and w["closeMs"] is not None and w["stopMs"] < LIMITS["stallMs"]
        said = [
            "не відкрилось" if w["openMs"] is None else f"відкрилось за {w['openMs']} мс",
            "не закрилось" if w["closeMs"] is None else f"закрилось за {w['closeMs']} мс",
            f"екран стояв до {w['stopMs']} мс",
        ]
        out.append(row(f"Вікно {w['name']}", ok, ", ".join(said)))
    return out


def judge_faults(result) -> list[dict]:
    crashes = result.get("crashes")
    # An abnormal exit is told at the next start: of a station ended by force, so not a fault by itself.
    texts = [f"{r['kind']}: {r['text']}" for r in result.get("reports") or () if r["kind"] != "abnormal-exit"]
    return [
        row("Журнал збоїв Windows", not crashes, "; ".join(crashes))
        if crashes is not None
        else row("Журнал збоїв Windows", UNKNOWN, "не прочитано"),
        row("Звіти станції про помилки", not texts, "; ".join(texts[:3])),
    ]


def judge_start(result) -> list[dict]:
    out = []
    for number, r in enumerate(result["runs"], 1):
        head, closed = f"Запуск {number}", r["close"]
        first = r["firstMs"]
        out.append(
            row(
                f"{head}: вікно",
                first is not None and first <= LIMITS["firstMs"],
                f"{first} мс" if first else "не відповіла",
            )
        )
        if "cameraMs" in r:
            ms = r["cameraMs"]
            out.append(
                row(
                    f"{head}: камера групи",
                    ms is not None and ms <= LIMITS["cameraMs"],
                    f"{ms} мс" if ms else "не з’явилась",
                )
            )
        if r["restarts"]:
            ok = r["restarts"] == 1 and r["overlapS"] <= LIMITS["overlapS"]
            out.append(
                row(f"{head}: сама запустилась знову", ok, f"разів {r['restarts']}, старий жив ще {r['overlapS']} с")
            )
        if closed["gone"]:
            out.append(row(f"{head}: закриття", FAULT, "станція закрилась сама"))
        else:
            ok = not closed["forced"] and closed["ms"] <= LIMITS["closeMs"] and not any(r["codes"])
            said = "не закрилась, зупинено силою" if closed["forced"] else f"{closed['ms']} мс, код {closed['code']}"
            out.append(row(f"{head}: закриття", ok, said))
        if r["reports"]:
            out += judge_faults(r | {"crashes": []})[1:]
        if r.get("left"):
            out.append(row(f"{head}: тимчасові дані", FAULT, "не видалились, у них може бути копія входу"))
        for w in judge_windows(r["windows"]) if "windows" in r else ():
            out.append(w | {"name": f"{head}: {w['name'][0].lower()}{w['name'][1:]}"})
    return out + judge_faults(result | {"reports": ()})[:1]


def judge_pc(result, home=False) -> list[dict]:
    if "notRun" in result:
        return [row("Перевірка цього ПК", UNKNOWN, result["notRun"])]
    if result["job"] == "start":
        return judge_start(result)
    out = judge_load(result["load"]) + judge_flight(result.get("flight"), home)
    if "windows" in result:
        out += judge_windows(result["windows"])
    return out + judge_faults(result)


# --- several PCs together ---------------------------------------------------------------------------------------
def steering(results, offsets) -> list[tuple]:
    """[(from, to, PC)] in this PC's time: when each PC steered."""
    out = []
    for name, result in results.items():
        since = None
        for at, what in (result.get("flight") or {}).get("roles") or ():
            at -= offsets.get(name, 0.0)
            if what == "steers" and since is None:
                since = at
            elif what != "steers" and since is not None:
                out.append((since, at, name))
                since = None
    return sorted(out)


def judge_together(results, offsets, handover=False) -> list[dict]:
    flying = {name: r["flight"] for name, r in results.items() if r.get("flight")}
    turns, out = steering(results, offsets), []
    if len(flying) > 1:
        cameras = {f["camera"] for f in flying.values()}
        out.append(row("Усі ПК на одній камері", len(cameras) == 1 if all(cameras) else UNKNOWN))
        both = max([min(a[1], b[1]) - b[0] for a in turns for b in turns if a[0] <= b[0] and a[2] != b[2]] + [0])
        ok = both <= LIMITS["bothS"] if turns else UNKNOWN
        out.append(
            row(
                "Керує лише один ПК", ok, "ніхто не керував" if not turns else f"разом щонайбільше {max(0, both):.1f} с"
            )
        )
    if handover:
        moves = [(a, b) for a, b in zip(turns, turns[1:]) if a[2] != b[2]]
        if not moves:
            out.append(row("Передача керування", UNKNOWN, "за час перевірки керування ніхто не передав"))
        for a, b in moves:
            gap = b[0] - a[1]
            said = f"{a[2]} → {b[2]}: без керування {max(0.0, gap):.1f} с"
            ok = gap <= LIMITS["nobodyS"]
            if not ok and gap <= LIMITS["idleS"]:
                # Which of the two rules counted is not in the answers: the person at the PCs knows it.
                ok, said = (
                    UNKNOWN,
                    said + "; так має бути лише тоді, коли станція пілота була на зв’язку, але не керувала",
                )
            out.append(row("Передача керування", ok, said))
    return out


def judge_camera(found) -> list[dict]:
    if found is None:
        return []
    if found["login"]["state"] != "ok":
        return [row("Камера по SSH", UNKNOWN, f"не вдалося увійти ({found['login']['state']})")]
    wanted = ("Прошивка", "Чип <", "Процесор", "Агент")
    return [row(name, ok, value or "") for name, ok, value in found["checks"] if name.startswith(wanted)]


# --- the report -------------------------------------------------------------------------------------------------
def report(scenario, took, groups, steps=()) -> str:
    rows = [r for _, found in groups for r in found]
    count = {ok: sum(1 for r in rows if r["ok"] is ok) for ok in (GOOD, FAULT, UNKNOWN)}
    lines = [f"# Перевірка «{scenario}», {time.strftime('%Y-%m-%d %H:%M')}", ""]
    lines += [
        f"Добре {count[GOOD]}, несправності {count[FAULT]}, не перевірено {count[UNKNOWN]}. Тривала {took:.0f} с.",
        "",
    ]
    for title, ok in (("Несправності", FAULT), ("Не перевірено", UNKNOWN), ("Добре", GOOD)):
        found = [(where, r) for where, rs in groups for r in rs if r["ok"] is ok]
        if found:
            lines += [f"## {title}", ""]
            lines += [f"- {where}: {r['name']}" + (f" — {r['value']}" if r["value"] else "") for where, r in found] + [
                ""
            ]
    if steps:
        lines += ["## Хто керував", "", *steps, ""]
    lines += ["## Лишається для рук власника", "", *(f"- {x}" for x in HANDS), ""]
    return "\n".join(lines)


def timeline(results, offsets) -> list[str]:
    clock = lambda at: time.strftime("%H:%M:%S", time.localtime(at))  # noqa: E731
    return [f"- {clock(a)}–{clock(b)}: {name}" for a, b, name in steering(results, offsets)]


def code(groups) -> int:
    rows = [r for _, found in groups for r in found]
    if any(r["ok"] is FAULT for r in rows):
        return 1
    return 2 if any(rs and all(r["ok"] is UNKNOWN for r in rs) for _, rs in groups) or not rows else 0


# --- running ----------------------------------------------------------------------------------------------------
def job_for(scenario, cfg, args) -> dict:
    if scenario == "start":
        trial = cfg.get("trial") or {}
        job = {"do": "start", "exe": trial.get("program") or "", "cycles": args.cycles, "windows": not args.no_windows}
        return job | ({"signed": trial["signed"], "cameraWithin": 120} if args.signed and trial.get("signed") else {})
    job = {"do": "watch", "seconds": args.seconds, "data": cfg.get("data") or [], "boxes": cfg.get("boxes") or []}
    return job | {"windows": scenario == "windows", "waitFlight": args.wait if scenario == "handover" else 0}


def on_all(scenario, chosen, args) -> tuple[dict, dict, dict | None, list]:
    """(results by PC, clock offsets, camera, passwords used): everything measured over the same time."""
    results, ready = {}, []
    with ThreadPoolExecutor(len(chosen) + 1) as pool:
        for one, preparing in [(one, pool.submit(one.prepare)) for one in chosen]:
            try:
                preparing.result()
                ready.append(one)
            except pcs.Unreachable as error:
                results[one.name] = {"notRun": str(error)}
        working = {one.name: pool.submit(one.do, job_for(scenario, one.cfg, args)) for one in ready}
        looking = None
        if args.host and scenario != "start":
            data = args.data_dir or None
            looking = pool.submit(camera.collect, args.host, seconds=min(args.seconds, 60), data_dir=data)
        results |= {name: work.result() for name, work in working.items()}
        found, secrets = looking.result() if looking else (None, [])
    order = [one.name for one in chosen]
    return {name: results[name] for name in order}, {o.name: o.offset for o in ready}, found, secrets


def on_virtual(args, folder) -> dict:
    """The whole station from the source against a virtual camera: virtual_camera/test_trial_camera.py keeps its result."""
    out = folder / "virtual.json"
    env = dict(os.environ, VCAM_HOST=args.host, UH_SCENARIO_OUT=str(out), UH_SCENARIO_SECONDS=str(args.seconds))
    test = HERE.parent / "virtual_camera" / "test_trial_camera.py"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test)], env=env)
    if out.exists():
        return json.loads(out.read_text(encoding="utf-8"))
    return {"notRun": f"станція на віртуальній камері не дійшла до польоту (код {done.returncode})"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Сценарії перевірки станції на одному чи кількох ПК.")
    parser.add_argument("scenario", choices=list(SECONDS))
    parser.add_argument(
        "--settings", default="", help="файл ПК (типово %%LOCALAPPDATA%%\\FPV-Uhyliant\\test-day\\pcs.json)"
    )
    parser.add_argument("--pcs", default="", help="назви ПК через кому (типово всі)")
    parser.add_argument("--host", default="", help="адреса камери: перевірити і її саму")
    parser.add_argument("--data-dir", default="", help="папка даних станції з ключем камери (типово активна)")
    parser.add_argument("--home", action="store_true", help="усе вдома: шлях не через домашню мережу = несправність")
    parser.add_argument("--seconds", type=int, default=0, help="скільки міряти")
    parser.add_argument("--wait", type=int, default=600, help="handover: скільки чекати, поки людина відкриє політ")
    parser.add_argument("--cycles", type=int, default=3, help="start: скільки запусків")
    parser.add_argument("--signed", action="store_true", help="start: на копії даних зі входом (trial.signed)")
    parser.add_argument("--no-windows", action="store_true", help="start: вікон не відкривати")
    parser.add_argument("--out", default="", help="папка для звіту")
    args = parser.parse_args(argv)
    args.seconds = args.seconds or SECONDS[args.scenario]
    if args.scenario == "virtual" and not args.host:
        parser.error("virtual потребує --host адреси віртуальної камери")
    chosen = [pcs.make(cfg) for cfg in pcs.load(args.settings)["pcs"]]
    if args.pcs:
        names = [n.strip() for n in args.pcs.split(",")]
        if unknown := set(names) - {one.name for one in chosen}:
            parser.error(f"немає такого ПК: {', '.join(sorted(unknown))}; є: {', '.join(one.name for one in chosen)}")
        chosen = [one for one in chosen if one.name in names]
    base = Path(args.out) if args.out else pc.station_base() / "test-day"
    folder = base / time.strftime("%Y-%m-%d") / f"{time.strftime('%H%M%S')}-{args.scenario}"
    folder.mkdir(parents=True, exist_ok=True)

    began, found, secrets, offsets = time.monotonic(), None, [], {}
    if args.scenario == "virtual":
        results = {"віртуальна камера": on_virtual(args, folder)}
    else:
        results, offsets, found, secrets = on_all(args.scenario, chosen, args)
    groups = [(name, judge_pc(result, args.home)) for name, result in results.items()]
    groups.append(("Разом", judge_together(results, offsets, args.scenario == "handover")))
    groups.append(("Камера", judge_camera(found)))
    text = report(args.scenario, time.monotonic() - began, groups, timeline(results, offsets))
    (folder / "report.md").write_text(sanitize.clean(text, secrets), encoding="utf-8")
    kept = sanitize.clean_obj({"results": results, "offsets": offsets, "limits": LIMITS}, secrets)
    (folder / "result.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    if bad := collect.final_check(folder, secrets):
        print("СЕКРЕТ ЗНАЙДЕНО, файли видалено: " + ", ".join(bad))
        return 1
    print((folder / "report.md").read_text(encoding="utf-8"))
    print(f"Звіт: {folder}")
    return code(groups)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
