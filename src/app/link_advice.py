"""«Зв’язок» in plain words (owner, 2026-12-04, ideas 1 and 8 from the R2 Defense manual).

1 — the video delay split by itself into two parts: the channel (camera → this PC over the network) and this
    PC (smoothing an uneven channel, decoding and showing). Measured lens-to-screen delay, when there is one,
    replaces the estimate; the camera's own encoding then counts with this PC.
8 — short advice: what the pilot can do about what the station sees («втрати на боці дрона → знизьте
    пресет»), most useful first, at most three.
"""

from __future__ import annotations

from rtp_relay import SMOOTHING_MAX_MS

DECODE_MS = 60  # decoding and showing a frame on an ordinary PC (estimate)
LOSS_ADVICE_PCT = 1.5
JITTER_ADVICE_MS = 20.0
SLOW_CHANNEL_MS = 120  # one way
# The station smooths at most SMOOTHING_MAX_MS (40 ms): «long» is near that cap (a fixed 100 was never reached).
BIG_SMOOTHING_MS = round(0.9 * SMOOTHING_MAX_MS)


def delay_split(drone_ms, smoothing_ms=0, measured_ms=0, decode_ms=0) -> dict | None:
    """{channel, pc, total, measured}: the channel = half the ping to the drone (one way, the network alone). It is the
    video's delay the flight bar and the top of «Зв’язок» show (owner 2026-12-24); the rest is in the details."""
    if drone_ms is None or drone_ms < 0:
        return None
    channel = round(drone_ms / 2)
    if measured_ms and measured_ms > channel:
        pc, measured = measured_ms - channel, True
    else:
        # decode_ms: this PC's own share, timed by the station once (decode_probe.py), else the estimate.
        pc, measured = (decode_ms if decode_ms and decode_ms > 0 else DECODE_MS) + round(smoothing_ms or 0), False
    total = channel + pc
    if channel > pc * 1.5:
        words = "Більша частина — канал: швидший спосіб зв’язку зменшить затримку."
    elif pc > channel * 1.5:
        words = (
            "Більша частина — цей ПК"
            + (" і камера" if measured else "")
            + (
                f": з них {round(smoothing_ms)} мс станція згладжує нерівний канал."
                if not measured and (smoothing_ms or 0) >= BIG_SMOOTHING_MS
                else "."
            )
        )
    else:
        words = "Канал і цей ПК дають приблизно порівну."
    return {
        "channel": channel,
        "pc": pc,
        "total": total,
        "measured": measured,
        "pcTimed": bool(measured or (decode_ms and decode_ms > 0)),
        "smoothingMs": round(smoothing_ms or 0),
        "words": words,
    }


CPU_ADVICE_PCT = 85  # this PC's processor busy on average over the last ~10 s (the video is decoded on it)


class CpuAverage:
    """This PC's processor load, averaged over the last `keep` samples (one per call); None when unknown."""

    def __init__(self, sample=None, keep=10):
        if sample is None:
            try:
                import psutil

                sample = lambda: psutil.cpu_percent(interval=None)  # noqa: E731 - since the last call
            except ImportError:
                sample = None
        self._sample, self._keep, self._values = sample, keep, []
        if sample is not None:
            try:
                sample()  # the first reading has no interval behind it (psutil gives 0.0): left out
            except Exception:  # noqa: BLE001 - unknown
                pass

    def __call__(self):
        if self._sample is None:
            return None
        try:
            self._values = (self._values + [float(self._sample())])[-self._keep :]
        except Exception:  # noqa: BLE001 - unknown
            return None
        return sum(self._values) / len(self._values) if len(self._values) >= self._keep // 2 else None


STARVED_KEYFRAME = 0.5  # a full frame under half an ordinary one: the encoder starves it (Waybeam's qpDelta -12)


def kb(value) -> str:
    return f"{float(value):g}".replace(".", ",")


def starved_keyframes(stream) -> bool:
    """The camera's full frames are much smaller than its ordinary ones: the picture blurs once per full frame."""
    key, frame = (stream or {}).get("keyframeKb"), (stream or {}).get("frameKb")
    if (stream or {}).get("refreshS"):
        return False  # intra refresh: no periodic full frames, so no blur once a second
    return bool(key and frame and frame >= 2 and key < STARVED_KEYFRAME * frame)


def camera_advice(code="", stream=None, outages=()) -> list[str]:
    """Tips about the camera itself: «Обладнання»'s, never «Зв’язок»'s (owner 2026-12-15, again 2026-12-16)."""
    stream = stream or {}
    tips: list[str] = []
    sides = [o.get("side", "") for o in outages or ()]
    if starved_keyframes(stream):
        tips.append(
            f"Повний кадр ({kb(stream['keyframeKb'])} КБ) набагато менший за звичайний ({kb(stream['frameKb'])} КБ) "
            f"→ раз на {kb(stream.get('keyframeS') or 1)} с картинка на мить розмивається: це стиснення в камері "
            "(qpDelta), не зв’язок."
        )
    if code == "no-picture" or sides.count("камера") >= 2:
        # Not the PC's internet: packets arrive, the camera's full frames do not come out whole.
        tips.append(
            "Відео приходить, але повні кадри з камери не доходять цілими → причина на боці камери: стиснення "
            "(qpDelta) або рідкі повні кадри, не інтернет ПК."
        )
    return tips


def advice(code="", stream=None, outages=(), kind="", split=None, cpu=None) -> list[str]:
    """Up to three short tips «що бачимо → що зробити»."""
    stream = stream or {}
    tips: list[str] = []
    if cpu is not None and cpu >= CPU_ADVICE_PCT:
        # Owner, 2.0.45: the station's own player decodes on the processor; a weak PC shows it here.
        tips.append(
            f"Процесор цього ПК завантажений на {int(round(cpu))}% → відео може смикатися; знизьте пресет "
            "(менший розмір або менше кадрів) або закрийте зайві програми."
        )
    sides = [o.get("side", "") for o in outages or ()]
    loss = float(stream.get("lossPct") or 0)
    jitter = float(stream.get("jitterMs") or 0)
    if code == "pc-offline" or sides.count("станція") >= 2:
        tips.append("Обриви на боці цього ПК → перевірте інтернет ПК: роутер, кабель або Wi-Fi.")
    if loss >= LOSS_ADVICE_PCT:
        pct = f"{loss:g}".replace(".", ",")
        tips.append(
            f"Втрачається {pct}% пакетів по дорозі від дрона → знизьте пресет (менший бітрейт) або увімкніть «Авто»."
        )
    elif jitter >= JITTER_ADVICE_MS:
        tips.append("Відео приходить нерівно → знизьте пресет або виберіть швидший спосіб зв’язку.")
    if sides.count("дрон") >= 2:
        tips.append("Кілька обривів на боці дрона → знизьте пресет; на землі перевірте антену і живлення камери.")
    if sides.count("тарілка") >= 2 or code == "starlink":
        tips.append("Обриви на боці Starlink → антені потрібне відкрите небо (див. мапу неба в панелі Starlink).")
    if split and split["channel"] >= SLOW_CHANNEL_MS and kind != "local":
        tips.append("Повільний канал → якщо камера й ПК поруч, «Локальна» найшвидша.")
    if split and not split["measured"] and split.get("smoothingMs", 0) >= BIG_SMOOTHING_MS:
        tips.append("Станція довго згладжує нерівне відео → знизьте пресет, щоб канал став рівнішим.")
    seen, out = set(), []
    for tip in tips:
        if tip not in seen:
            seen.add(tip)
            out.append(tip)
    return out[:3]
