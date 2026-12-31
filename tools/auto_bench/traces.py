"""The links «Авто» is tried on: one CSV a trace, made from a seed; a recording of a real Starlink has the same format.

Format «uhlink 1» (README_UA.md): lines with # first (``# buffer_kb=``, ``# half=1`` one medium for both directions,
``# police=1`` over the rate = dropped, no queue), then a row every STEP_MS:

    t_ms, up_kbps, up_ms, up_loss_pct, down_ms, down_loss_pct, cross_kbps, greedy, scene_kbps, big2, mark

up = camera to station, down = station to camera; ms = one way without our own queue; cross = somebody else's even
traffic; greedy = 1 a neighbour that takes all it can (TCP); scene = the most the picture can use (0 = no limit); big2 =
camera 2 is on the full screen; mark = 1 the link got slower here, 2 faster (only for the figures «gives way», «comes back»).
The Starlink traces follow published measurements where there are any; REPORT_UA.md lists what is still assumed."""

from __future__ import annotations

import math
import random
from pathlib import Path

STEP_MS = 20
SECONDS = 120
COLUMNS = ("t", "up_kbps", "up_ms", "up_loss", "down_ms", "down_loss", "cross", "greedy", "scene", "big2", "mark")


class Link:
    def __init__(self, seed: int, seconds: int = SECONDS, **head):
        self.rng = random.Random(seed)
        self.head = head
        self.n = seconds * 1000 // STEP_MS + 1
        self.rows = [
            dict(zip(COLUMNS, (i * STEP_MS, 20000.0, 10.0, 0.0, 10.0, 0.0, 0.0, 0, 0.0, 0, 0))) for i in range(self.n)
        ]

    def span(self, start_s: float, long_s: float, **values):
        a, b = int(start_s * 1000 / STEP_MS), int((start_s + long_s) * 1000 / STEP_MS)
        for row in self.rows[max(0, a) : max(a + 1, min(self.n, b))]:
            for key, value in values.items():
                row[key] = value(row) if callable(value) else value
        return self

    def steps(self, rates, every_s: float):
        """up_kbps by steps, each marked slower / faster."""
        was = None
        for i, rate in enumerate(rates):
            rate *= self.rng.uniform(0.9, 1.1)
            self.span(i * every_s, every_s, up_kbps=rate)
            at = int(i * every_s * 1000 / STEP_MS)
            if was and at < self.n:
                self.rows[at]["mark"] = 1 if rate < was else 2
            was = rate
        return self

    def save(self, path: Path) -> Path:
        head = "".join(f"# {k}={v}\n" for k, v in self.head.items())
        body = "\n".join(",".join(f"{row[c]:.6g}" for c in COLUMNS) for row in self.rows)
        path.write_text(f"# uhlink 1\n{head}# {','.join(COLUMNS)}\n{body}\n", encoding="utf-8")
        return path


def _outage(link: Link, at: float, long: float, held: bool):
    """held: the packets wait in the dish (the rate is 0); else they are gone, both ways."""
    if held:
        link.span(at, long, up_kbps=0.0, down_loss=100.0)
    else:
        link.span(at, long, up_loss=100.0, down_loss=100.0)


def lan(seed):
    return Link(seed).span(0, SECONDS, up_kbps=95000.0, up_ms=1.0, down_ms=1.0)


def steps(seed):
    link = Link(seed).span(0, SECONDS, up_ms=25.0, down_ms=20.0)
    return link.steps((8000, 2500, 900, 4000, 1500, 8000), SECONDS / 6)


def random_loss(seed):
    link = Link(seed).span(0, SECONDS, up_kbps=9000.0, up_ms=30.0, down_ms=25.0, down_loss=1.0)
    return link.span(0, SECONDS, up_loss=lambda r: 2.0 if (r["t"] // 30000) % 2 else 5.0)


def outages(seed):
    link = Link(seed).span(0, SECONDS, up_kbps=9000.0, up_ms=30.0, down_ms=25.0)
    at = 8.0
    while at < SECONDS - 5:
        _outage(link, at, link.rng.uniform(0.1, 1.5), link.rng.random() < 0.5)
        at += link.rng.uniform(8, 14)
    return link


def starlink(seed, low=15000, high=35000, breaks=0.0, even=False):
    """Starlink by what was published (REPORT_UA.md says which figure is whose, and which is ours): every 15 s another
    route, its delay jumps far more on the way up than down and is over in a second; a smaller jump before the change;
    losses of 1 % of the 100-ms intervals; short breaks on some changes; a satellite handover, longer, every 5–10 min."""
    link = Link(seed).span(0, SECONDS)
    rng, was = link.rng, None

    def jump(at, peak_up, peak_down, long):
        first = int(at * 1000 / STEP_MS)
        for i in range(int(long * 1000 / STEP_MS)):
            if 0 <= first + i < link.n:
                left = 1 - i * STEP_MS / 1000 / long
                link.rows[first + i]["up_ms"] += peak_up * left
                link.rows[first + i]["down_ms"] += peak_down * left

    start = -rng.uniform(0, 15)
    jumps = []
    while start < SECONDS:
        rate, up, down = rng.uniform(low, high), rng.uniform(20, 35), rng.uniform(15, 25)
        link.span(start, 15, up_kbps=lambda r, k=rate: k * rng.uniform(0.8, 1.1), up_ms=up, down_ms=down)
        if start > 0:
            peak_up = min(135.0, 64 * math.exp(rng.gauss(0, 0.45)))
            peak_down = min(51.0, 14 * math.exp(rng.gauss(0, 0.6)))
            if even:  # what if both ways jumped alike
                peak_down = peak_up
            jumps.append((start, peak_up, peak_down, rng.uniform(0.2, 1.0)))
            jumps.append((start - 0.3, peak_up / 2, peak_down / 2, 0.3))
            if rng.random() < 0.1:
                link.span(start, rng.uniform(0.02, 0.2), up_loss=100.0)
            if rng.random() < 0.025:
                link.span(start, rng.uniform(0.02, 0.2), down_loss=100.0)
            if rng.random() < 1 / 30:
                jumps.append((start, peak_up, peak_down, rng.uniform(1.0, 2.0)))
            link.rows[int(start * 1000 / STEP_MS)]["mark"] = 1 if rate < was else 2
        was = rate
        start += 15
    for one in jumps:  # after the routes' own delays, which span() sets
        jump(*one)
    for i in range(0, link.n, 5):  # 100 ms
        if rng.random() < 0.01:
            share = math.exp(rng.uniform(math.log(2.5), math.log(100)))
            for row in link.rows[i : i + 5]:
                row["up_loss"] = max(row["up_loss"], share)
    at = rng.uniform(0, 40)
    while breaks and at < SECONDS:
        _outage(link, at, rng.uniform(0.2, 1.1), rng.random() < 0.5)
        at += rng.uniform(0.5, 1.5) * breaks
    return link


def starlink_weak(seed):
    """The same jumps with a poor view of the sky: a rate about what the video needs, the breaks of the owner's dish."""
    return starlink(seed, 1000, 6000, 25.0)


def fading(seed):
    link = Link(seed).span(0, SECONDS, up_ms=30.0, down_ms=25.0)
    phase = link.rng.uniform(0, 6.28)
    for row in link.rows:
        wave = 0.5 + 0.5 * math.sin(phase + row["t"] / 1000 * 2 * math.pi / 40)
        row["up_kbps"] = 700 * (7000 / 700) ** wave * link.rng.uniform(0.9, 1.1)
    return link


def shared(seed):
    """Somebody else on the link: an even 3 Mbit/s, then a TCP download that takes all it can."""
    link = Link(seed).span(0, SECONDS, up_kbps=8000.0, up_ms=25.0, down_ms=20.0)
    return link.span(25, 30, cross=3000.0).span(70, 30, greedy=1)


def very_low(seed):
    link = Link(seed, buffer_kb=24).span(0, SECONDS, up_ms=60.0, down_ms=50.0)
    return link.steps((500, 250, 160, 400, 200, 500), SECONDS / 6)


def lte(seed, times=1.0, buffer_kb=200, shift=False):
    """One medium for both directions: our own queue makes the way back late too, exactly what looks like a new route.
    times: how much quicker the link is; shift: the steps come in another order and at other moments, by the seed."""
    link = Link(seed, half=1, buffer_kb=buffer_kb).span(0, SECONDS, up_ms=30.0, down_ms=30.0)
    rates = [k * times for k in (6000, 1500, 3500, 1000, 6000, 2000)]
    if shift:
        link.rng.shuffle(rates)
        rates += rates[:3]
        return link.steps(rates, link.rng.uniform(SECONDS / 9, SECONDS / 6))
    return link.steps(rates, SECONDS / 6)


def breaking(seed, on, off, slow="", loss=0.0):
    """A link that keeps breaking: `on` s of packets, `off` s of silence both ways, over and over (each a little longer or
    shorter). slow: from 40 s to 80 s it also takes only 1 Mbit/s: "police" drops the rest, "queue" keeps it, "shared" keeps it
    with the pilot's commands in the same queue. What a report with a break in it says of losses matters there."""
    head = {"police": {"police": 1}, "shared": {"half": 1}}.get(slow, {})
    link = Link(seed, **head).span(0, SECONDS, up_kbps=9000.0, up_ms=30.0, down_ms=25.0, up_loss=loss)
    if slow:
        link.span(40, 40, up_kbps=1000.0)
    at = 10.0
    while at < SECONDS - 5:
        _outage(link, at, off * link.rng.uniform(0.85, 1.15), False)
        at += (off + on) * link.rng.uniform(0.9, 1.1)
    return link


def pilot_busy(seed):
    """Somebody downloads where the pilot sits: the commands are late in THAT queue, less video makes them no quicker."""
    link = Link(seed).span(0, SECONDS, up_kbps=6000.0, up_ms=30.0, down_ms=25.0)
    for at in (20, 60, 95):
        link.span(at, 12, down_ms=lambda r: 250.0 * link.rng.uniform(0.8, 1.2))
    return link


def policer(seed):
    """Over the rate = lost, without any queue: losses that ARE the rate's fault."""
    link = Link(seed, police=1).span(0, SECONDS, up_ms=30.0, down_ms=25.0)
    return link.steps((3000, 1200, 3000, 1200), SECONDS / 4)


def one_way_route(seed):
    """Only the camera's way gets 45 ms longer and stays so: a queue's look, but no queue."""
    link = Link(seed).span(0, SECONDS, up_kbps=9000.0, up_ms=25.0, down_ms=25.0)
    return link.span(30, 35, up_ms=70.0).span(65, 25, up_ms=30.0).span(90, 30, up_ms=80.0)


def still(seed):
    """A still picture: the encoder gives 0.8 Mbit/s whatever it is told, then motion while the link is slow."""
    link = steps(seed)
    return link.span(0, 45, scene=800.0).span(75, 20, scene=800.0)


def two_cameras(seed):
    link = steps(seed)
    return link.span(SECONDS / 2, SECONDS / 2, big2=1)


def unseen(seed):
    """Anything at random: rate, delays, losses, the buffer, breaks, somebody else's traffic change at any moment. The new
    «Авто» was worked on with the seeds under 4000 only; the table is made of the others."""
    pick = random.Random(seed * 7919)
    link = Link(seed, buffer_kb=round(math.exp(pick.uniform(math.log(24), math.log(500)))))
    rng, at, was = link.rng, 0.0, None
    while at < SECONDS:
        long, rate = rng.uniform(3, 25), math.exp(rng.uniform(math.log(400), math.log(12000)))
        way, loss = rng.uniform(5, 80), rng.choice((0.0, 0.0, 0.3, 1.0, 3.0))
        link.span(at, long, up_kbps=lambda r, k=rate: k * rng.uniform(0.8, 1.15), up_ms=way, up_loss=loss)
        link.span(at, long, down_ms=way * rng.uniform(0.6, 1.3), down_loss=loss / 2)
        link.span(at, long, cross=rate * 0.3 if rng.random() < 0.2 else 0.0)
        if rng.random() < 0.3:
            _outage(link, at + long / 2, rng.uniform(0.1, 1.2), rng.random() < 0.5)
        if was:
            link.rows[int(at * 1000 / STEP_MS)]["mark"] = 1 if rate < was else 2
        at, was = at + long, rate
    return link


FLIGHT_UP_MS, FLIGHT_DOWN_MS = 28.0, 25.0  # the quickest way: not in the recording, the usual one of a Starlink


def slots(name: str) -> tuple[float, str]:
    """A recorded flight (starlink-a.slots, its head says what it is): (ms a character, the characters)."""
    lines = (Path(__file__).parent / f"starlink-{name}.slots").read_text(encoding="utf-8").split("\n")
    step = next(float(line.split("=")[1]) for line in lines if line.startswith("# step_ms="))
    return step, "".join(line for line in lines if not line.startswith("#"))


def moved(text: str, step: float, rng) -> str:
    """The recording with its outages (half a second and more) put in at other moments."""
    parts, held, at = [], [], 0
    while at < len(text):
        end = at
        while end < len(text) and text[end] == ".":
            end += 1
        if (end - at) * step >= 500:
            held.append(text[at:end])
        else:
            end = max(end, at + 1)
            parts.append(text[at:end])
        at = end
    rest = "".join(parts)
    cuts = sorted(rng.randrange(1, len(rest)) for _ in held)
    rng.shuffle(held)
    return "".join(a + b for a, b in zip([rest[i:j] for i, j in zip([0, *cuts], [*cuts, len(rest)])], [*held, ""]))


def flight(
    seed,
    name="a",
    link="wide",
    up="dead",
    only_outages=False,
    mbit=4.0,
    buffer_kb=128,
    sky=0.5,
    bad_k=900.0,
    shift=False,
):
    """A recorded flight: its losses, 40 ms at a time, and its delays. What the link would do with ANOTHER bitrate is not in
    a recording, so it is one of these guesses:
      wide      20 Mbit/s: the losses are the sky's, no bitrate changes them;
      narrow    4 Mbit/s with a queue, the same losses;
      shared    the same 4 Mbit/s, and the pilot's commands stand in that queue too;
      by_rate   half of the losses only are the sky's; in a bad second the link takes 900 kbit/s and drops the rest (the best
                case for a controller that answers loss with less bitrate);
      scattered 20 Mbit/s, the same losses spread over their half second, not in whole bursts.
    up: the pilot's way to the camera in an outage of half a second and more: "dead" with the other one, or "alive".
    Other guesses of the same kind: mbit and buffer_kb of the link with a queue; sky = the sky's share of the losses in by_rate
    and bad_k = what the link takes there in a bad second; shift = the outages come at other moments, by the seed."""
    step, text = slots(name)
    head = {"shared": {"half": 1}, "by_rate": {"police": 1}}.get(link, {})
    made = Link(seed, int(len(text) * step / 1000), buffer_kb=buffer_kb, **head)
    rng, n = made.rng, len(text)
    if shift:
        text = moved(text, step, rng)
    lost = [c == "." for c in text]
    outage = [False] * n
    at = 0
    while at < n:
        end = at
        while end < n and lost[end]:
            end += 1
        if (end - at) * step >= 500:
            outage[at:end] = [True] * (end - at)
        at = max(end, at + 1)
    late, was = [], 0.0
    for c in text:
        was = was if c == "." else (ord(c) - 48) * 10.0
        late.append(was)
    share = []  # of the half second around, the outages aside
    for i in range(n):
        near = [lost[j] for j in range(max(0, i - 6), min(n, i + 7)) if not outage[j]]
        share.append(sum(near) / len(near) if near else 0.0)
    second = int(1000 / step)
    bad = [sum(share[i : i + second]) / second > 0.05 for i in range(0, n, second)]
    kept = [rng.random() < sky for _ in range(n // 3 + 1)]  # by_rate: by 120 ms, about a burst
    for row in made.rows:
        i = min(n - 1, int(row["t"] / step))
        gone = 100.0 if lost[i] else 0.0
        if link == "scattered" and not outage[i]:
            gone = 100.0 * share[i]
        if link == "by_rate" and not outage[i] and not kept[i // 3]:
            gone = 0.0
        if only_outages and not outage[i]:
            gone = 0.0
        row["up_loss"] = gone
        row["up_ms"] = FLIGHT_UP_MS + (0.0 if only_outages else late[i])
        row["down_ms"] = FLIGHT_DOWN_MS
        row["down_loss"] = 100.0 if outage[i] and up == "dead" else 0.0
        row["up_kbps"] = {"wide": 20000.0, "scattered": 20000.0}.get(link, mbit * 1000)
        if link == "by_rate" and bad[i // second]:
            row["up_kbps"] = bad_k
    return made


def _flight(name, link, up="dead", only_outages=False):
    return lambda seed: flight(seed, name, link, up, only_outages)


# name: (maker, what it is, options for the simulator)
TRACES = {
    "lan": (lan, "добра мережа, 95 Мбіт/с", {}),
    "steps": (steps, "швидкість стрибає 8 / 2,5 / 0,9 / 4 / 1,5 / 8", {}),
    "slow_encoder": (steps, "те саме, кодер слухається за 2 с", {"tau": 2000}),
    "random_loss": (random_loss, "втрати 2–5 % без перевантаження", {}),
    "outages": (outages, "обриви 0,1–1,5 с", {}),
    "starlink": (starlink, "Starlink за опублікованими вимірами", {}),
    "starlink_10": (lambda seed: starlink(seed, 12000, 35000), "те саме, межа «Авто» 10 Мбіт/с", {"high": 10000}),
    "starlink_even": (
        lambda seed: starlink(seed, 12000, 35000, even=True),
        "що було б, якби обидва напрямки стрибали однаково; лише за --only",
        {"high": 10000},
    ),
    "starlink_weak": (starlink_weak, "Starlink, поганий огляд неба: 1–6 Мбіт/с", {}),
    "fading": (fading, "повільне завмирання 0,7–7 Мбіт/с", {}),
    "shared": (shared, "канал ділять інші", {}),
    "very_low": (very_low, "дуже мало: 0,16–0,5 Мбіт/с", {}),
    "lte": (lte, "одне середовище на два напрямки (LTE, Wi-Fi)", {}),
    "lte_oldest": (lte, "те саме, повна черга викидає найстаріші пакети", {"head": 1}),
    "pilot_busy": (pilot_busy, "затор у мережі пілота, не в нас", {}),
    "policer": (policer, "зайве відкидають без черги", {}),
    "one_way_route": (one_way_route, "довшим стає лише шлях від камери", {}),
    "still": (still, "нерухома картинка, потім рух", {}),
    "two_cameras": (two_cameras, "дві камери, обмін на середині", {"two": 1}),
    "unseen": (unseen, "випадкова суміш усього", {}),
}
GUESSES = {
    "wide": "20 Мбіт/с, втрати від неба",
    "narrow": "4 Мбіт/с із чергою",
    "shared": "4 Мбіт/с, команди в тій самій черзі",
    "by_rate": "половина втрат від бітрейту",
    "scattered": "втрати розсипом, не пачками",
}
FLIGHTS = {
    f"flight_{n}_{link}": (_flight(n, link), f"політ {n.upper()}: {title}", {})
    for n in "ab"
    for link, title in GUESSES.items()
}
FLIGHTS |= {f"flight_{n}_up": (_flight(n, "wide", "alive"), f"політ {n.upper()}: шлях угору живий", {}) for n in "ab"}
FLIGHTS |= {
    f"flight_{n}_outages": (_flight(n, "wide", "dead", True), f"політ {n.upper()}: самі обриви", {}) for n in "ab"
}
TRACES |= FLIGHTS


# Other shares, speeds, queues and moments than those the new «Авто» was made with: only with --only.
def _more(name, link, **values):
    return lambda seed: flight(seed, name, link, **values)


def _lte(**values):
    return lambda seed: lte(seed, **values)


def _breaking(*values):
    return lambda seed: breaking(seed, *values)


MORE = {}
for n in "ab":
    of = f"політ {n.upper()}: "
    MORE |= {
        f"flight_{n}_by_rate25": (_more(n, "by_rate", sky=0.75), of + "чверть втрат від бітрейту", {}),
        f"flight_{n}_by_rate75": (_more(n, "by_rate", sky=0.25), of + "три чверті втрат від бітрейту", {}),
        f"flight_{n}_by_rate_slow": (
            _more(n, "by_rate", bad_k=450.0),
            of + "половина, у погану секунду 450 кбіт/с",
            {},
        ),
        f"flight_{n}_by_rate_quick": (
            _more(n, "by_rate", bad_k=2000.0),
            of + "половина, у погану секунду 2 Мбіт/с",
            {},
        ),
        f"flight_{n}_by_rate_shift": (_more(n, "by_rate", shift=True), of + "половина, обриви в інший час", {}),
        f"flight_{n}_shared2": (_more(n, "shared", mbit=2.0), of + "спільна черга, 2 Мбіт/с", {}),
        f"flight_{n}_shared8": (_more(n, "shared", mbit=8.0), of + "спільна черга, 8 Мбіт/с", {}),
        f"flight_{n}_shared_short": (_more(n, "shared", buffer_kb=40), of + "спільна черга 40 кБ", {}),
        f"flight_{n}_shared_long": (_more(n, "shared", buffer_kb=400), of + "спільна черга 400 кБ", {}),
        f"flight_{n}_shared_oldest": (_more(n, "shared"), of + "спільна черга викидає найстаріші", {"head": 1}),
        f"flight_{n}_shared_shift": (_more(n, "shared", shift=True), of + "спільна черга, обриви в інший час", {}),
    }
for tail, title, options in (("", "", {}), ("_oldest", ", викидає найстаріші", {"head": 1})):
    MORE |= {
        f"lte{tail}_half": (_lte(times=0.5), "LTE удвічі повільніше" + title, options),
        f"lte{tail}_double": (_lte(times=2.0), "LTE удвічі швидше" + title, options),
        f"lte{tail}_short": (_lte(buffer_kb=60), "LTE, черга 60 кБ" + title, options),
        f"lte{tail}_long": (_lte(buffer_kb=600), "LTE, черга 600 кБ" + title, options),
        f"lte{tail}_shift": (_lte(shift=True), "LTE, інший порядок і час стрибків" + title, options),
    }
BREAKS = {"breaks_1": (1.1, 0.6), "breaks_2": (1.7, 0.8), "breaks_4": (4.0, 0.8), "bursts": (0.09, 0.5)}
for name, (on, off) in BREAKS.items():
    of = f"рветься: {on} с є, {off} с немає".replace(".", ",")
    MORE |= {
        name: (_breaking(on, off), of, {}),
        f"{name}_loss": (_breaking(on, off, "", 5.0), of + ", ще й утрати 5 %", {}),
        f"{name}_police": (_breaking(on, off, "police"), of + "; 40 с лише 1 Мбіт/с, зайве відкидають", {}),
        f"{name}_queue": (_breaking(on, off, "queue"), of + "; 40 с лише 1 Мбіт/с із чергою", {}),
        f"{name}_shared": (_breaking(on, off, "shared"), of + "; те саме, команди в тій самій черзі", {}),
    }
TRACES |= MORE
ASIDE = {"starlink_even", *MORE}  # not in the table by themselves
