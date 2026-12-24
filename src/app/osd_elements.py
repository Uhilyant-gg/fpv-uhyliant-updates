"""The OSD elements the pilot can show: one registry for the settings window, the presets and the overlay.

Owner 2026-12-10 («Налаштування OSD», point 5): the elements are listed in four groups and an element with no
data right now is greyed with the reason. Each entry:

- ``name``: the element's key (station settings, OsdOverlay's tile name);
- ``label`` / ``short``: the long name (in its hint) and the short one on its row;
- ``group``: where it is listed — one of GROUPS («Політ», «Зв’язок», «Живлення», «Камера»);
- ``needs``: what its data come from, so the window can say why it is empty (NEEDS);
- ``shown``: on by default;
- ``style``: the element has a look of its own chosen on its row (the reticle's and the horizon's marks);
- ``hint``: what it shows, amber/red, where the data come from.

A new element = one entry here (and its tile in OsdOverlay.qml): the window, the presets and the defaults take it
from here by themselves.
"""

from __future__ import annotations

GROUPS = (
    ("flight", "Політ"),
    ("link", "Зв’язок"),
    ("power", "Живлення"),
    ("camera", "Камера"),
)
GROUP_KEYS = tuple(key for key, _label in GROUPS)

# What an element's data come from; the window greys it with this reason while they are missing.
NEEDS = {
    "": "",  # always there (the reticle, the video's state)
    "fc": "польотник не надсилає дані",
    "gps": "немає GPS",
    "home": "немає точки повернення: потрібен GPS",
    "attitude": "польотник не надсилає нахил",
    "linkQuality": "польотник не надсилає якість радіолінку",
    "starlink": "станція не бачить антену Starlink",
    "ip": "немає зв’язку з камерою по IP",
    "control": "керування дроном через станцію вимкнене",
}

ELEMENTS = (
    {
        "name": "arm",
        "label": "Мотори (ARM)",
        "short": "Мотори",
        "group": "flight",
        "needs": "fc",
        "shown": True,
        "hint": "Чи увімкнені мотори: «МОТОРИ УВІМК» — мотори можуть крутитися, «МОТОРИ ВИМК» — ні, «ЗАСТАР» — польотник "
        "давно не надсилав цих даних. Дані — з польотника.",
    },
    {
        "name": "mode",
        "label": "Режим польоту",
        "short": "Режим",
        "group": "flight",
        "needs": "fc",
        "shown": True,
        "hint": "Режим польоту, увімкнений зараз на польотнику українською: «АКРО», «СТАБ» (ANGLE), «ГОРИЗОНТ», «ДОДОМУ» (RTH), "
        "«АВАРІЯ» (FAILSAFE); невідома назва — як її пише польотник. Дані — з польотника.",
    },
    {
        "name": "altitude",
        "label": "Висота",
        "short": "Висота",
        "group": "flight",
        "needs": "fc",
        "shown": True,
        "hint": "Висота над точкою зльоту, у метрах. Дані — з польотника.",
    },
    {
        "name": "speed",
        "label": "Швидкість",
        "short": "Швидкість",
        "group": "flight",
        "needs": "gps",
        "shown": True,
        "hint": "Швидкість над землею за GPS, км/год. Дані — з польотника.",
    },
    {
        "name": "heading",
        "label": "Напрямок",
        "short": "Напрямок",
        "group": "flight",
        "needs": "fc",
        "shown": True,
        "hint": "Куди дивиться ніс дрона, у градусах: 0° — північ, 90° — схід. Дані — з польотника.",
    },
    {
        "name": "gps",
        "label": "GPS і супутники",
        "short": "GPS",
        "group": "flight",
        "needs": "gps",
        "shown": True,
        "hint": "Чи є GPS-фікс (дрон знає, де він) і скільки супутників видно. Дані — з польотника.",
    },
    {
        "name": "homeDistance",
        "label": "Відстань до точки повернення",
        "short": "Відстань додому",
        "group": "flight",
        "needs": "home",
        "shown": False,
        "hint": "Скільки метрів до точки повернення (звідки злетів дрон) і стрілка — у який бік до неї летіти. "
        "Дані — з польотника.",
    },
    {
        "name": "reticle",
        "label": "Приціл",
        "short": "Приціл",
        "group": "flight",
        "needs": "",
        "shown": False,
        "style": True,
        "hint": "Позначка в центрі картинки: туди дивиться камера. Вигляд — кнопкою ▸ на цьому рядку. Даних не потребує.",
    },
    {
        "name": "horizon",
        "label": "Лінія горизонту",
        "short": "Горизонт",
        "group": "flight",
        "needs": "attitude",
        "shown": False,
        "style": True,
        "hint": "Лінія штучного горизонту: нахиляється разом із дроном, показує крен і тангаж. Вигляд — кнопкою ▸ на "
        "цьому рядку. Дані — з польотника.",
    },
    {
        "name": "compass",
        "label": "Компас зі стрічкою і мітками мапи",
        "short": "Компас",
        "group": "flight",
        "needs": "",  # it greys itself on the screen and says why (no heading or GPS)
        "shown": True,
        "hint": "Стрічка компаса вгорі: куди дивиться ніс дрона, а на ній — дім і ваші точки з мапи з відстанню до "
        "них; точка поза стрічкою — стрілкою на краю, у бік повороту. Без напрямку чи GPS стрічка сіра і пише чому. "
        "Дані — з польотника (напрямок, GPS) і мапи станції.",
    },
    {
        "name": "link",
        "label": "Радіолінк пульта (LQ, RSSI)",
        "short": "Радіолінк",
        "group": "link",
        "needs": "fc",
        "shown": True,
        "hint": "Якість радіолінку між пультом і дроном: LQ — скільки відсотків пакетів дійшло, RSSI — сила сигналу. "
        "Жовтий — LQ близько до порогу «Якість лінку (LQ)» (менше ніж на 15 вище), червоний — нижче нього. "
        "Дані — з польотника.",
    },
    {
        "name": "ipLink",
        "label": "Зв’язок по IP: пінг і втрати (⇄ — керування з пульта)",
        "short": "Зв’язок IP",
        "group": "link",
        "needs": "ip",
        "shown": True,
        "hint": "Зв’язок станції з камерою через мережу: пінг (за скільки мс камера відповідає) і втрати відео. "
        "«IP⇄» — дроном керують через станцію. Жовтий — пінг від 120 мс або втрати від 1 %, червоний — пінг від "
        "250 мс або втрати від 5 %. Дані — станція міряє сама.",
    },
    {
        "name": "ipControl",
        "label": "Керування з пульта: скільки мс тому камера отримала команду пульта, втрати",
        "short": "Керування IP",
        "group": "link",
        "needs": "control",
        "shown": True,
        "hint": "Видно лише коли пульт керує дроном через станцію. Скільки мс тому камера отримала останню "
        "команду пульта і скільки команд загубилося. Жовтий — від 100 мс або від 1 % втрат, червоний — від 300 мс, "
        "від 5 % втрат, «FAILSAFE», «зв’язку немає» або «камера не відповідає». Дані — від агента на камері, двічі "
        "на секунду.",
    },
    {
        "name": "starlink",
        "label": "Starlink: стан",
        "short": "Starlink",
        "group": "link",
        "needs": "starlink",
        "shown": False,
        "hint": "Стан антени Starlink і затримка до інтернету. Видно, коли станція бачить антену. Дані — від антени "
        "Starlink.",
    },
    {
        "name": "starlinkQuality",
        "label": "Starlink: якість",
        "short": "Starlink якість",
        "group": "link",
        "needs": "starlink",
        "shown": False,
        "hint": "Яку частку неба закривають перешкоди, втрати пакетів і швидкість: ↓ отримання, ↑ відправлення, "
        "Мбіт/с. Дані — від антени Starlink.",
    },
    {
        "name": "starlinkSignal",
        "label": "Starlink: сигнал і GPS антени",
        "short": "Starlink сигнал",
        "group": "link",
        "needs": "starlink",
        "shown": False,
        "hint": "Сила сигналу супутника («добрий», «слабкий», «довго слабкий») і скільки GPS-супутників бачить сама "
        "антена. Дані — від антени Starlink.",
    },
    {
        "name": "battery",
        "label": "Акумулятор",
        "short": "Акумулятор",
        "group": "power",
        "needs": "fc",
        "shown": True,
        "hint": "Напруга акумулятора і скільки заряду лишилося. Жовтий — близько до порогів «Попереджень» (менше ніж "
        "на 10 % або на 0,15 В на банку вище), червоний — нижче порогу «Заряд батареї» або «Напруга на банку». "
        "Дані — з польотника.",
    },
    {
        "name": "timeLeft",
        "label": "Скільки ще летіти",
        "short": "Час польоту",
        "group": "power",
        "needs": "fc",
        "shown": False,  # an estimate (rough without a current sensor): the pilot turns it on
        "hint": "Скільки хвилин і секунд ще можна летіти, перш ніж повертати додому: що лишилось в акумуляторі (до "
        "порогів «Попереджень»), мінус дорога додому зі швидкістю польоту і запасом. Точно — з датчиком струму "
        "польотника; без нього — за відсотком заряду; без обох — за напругою (грубо, «≈»). Жовтий — менше 2 хв, "
        "червоний — менше 45 с. Наведіть мишку на значення в польоті — побачите, на чому оцінка. Дані — з польотника.",
    },
    {
        "name": "video",
        "label": "Стан відео",
        "short": "Відео",
        "group": "camera",
        "needs": "",
        "shown": False,
        "hint": "Чи йде відео з камери: «активне», «перевіряється» (станція чекає кадрів) або «немає». Дані — відеоплеєр "
        "станції.",
    },
)

NAMES = tuple(element["name"] for element in ELEMENTS)
DEFAULT_VISIBILITY = {element["name"]: bool(element.get("shown", True)) for element in ELEMENTS}


def check() -> None:
    """The registry's own rules (a test runs this): unique names, known groups and data sources."""
    if len(set(NAMES)) != len(NAMES):
        raise ValueError("osd element names must be unique")
    for element in ELEMENTS:
        if element.get("group") not in GROUP_KEYS:
            raise ValueError(f"osd element {element.get('name')}: unknown group {element.get('group')!r}")
        if element.get("needs", "") not in NEEDS:
            raise ValueError(f"osd element {element.get('name')}: unknown needs {element.get('needs')!r}")
        for key in ("label", "short", "hint"):
            if not str(element.get(key) or "").strip():
                raise ValueError(f"osd element {element.get('name')}: {key} is empty")


def catalogue() -> list[dict]:
    """What the settings window lists: the groups in order, each with its elements and their reasons."""
    return [
        {
            "key": key,
            "label": label,
            "elements": [
                {
                    "name": e["name"],
                    "label": e["label"],
                    "short": e["short"],
                    "hint": e["hint"],
                    "needs": e.get("needs", ""),
                    "reason": NEEDS.get(e.get("needs", ""), ""),
                    "style": bool(e.get("style", False)),
                }
                for e in ELEMENTS
                if e["group"] == key
            ],
        }
        for key, label in GROUPS
    ]


# The station's OSD grid (owner 2026-12-10 on 2.1.14: «зменшити відстань між рядками, елементи розставляються не по
# сітці»): one cell = one character of the OSD font, one row = one line of text, no empty rows between a stack's
# lines (OsdOverlay.qml cellW/cellH, placeTiles). Places saved before it stood a tile and a 6-px gap apart (about two
# of today's rows), so a pilot's stacks would keep their gaps: GRID_VERSION 2 packs them once (pack_stacks).
GRID_VERSION = 2
# Placed by their centre, not a line of text: never packed.
CENTRED = frozenset({"reticle", "horizon", "compass"})
STACK_COLUMN_PCT = 1.5  # lines this close sideways are one column; they get the column's left edge
STACK_GAP_PCT = (
    13.0  # this close downwards = one stack (old pitch ≈ 4–6 % of the screen, up to two hidden lines between)
)
STACK_PITCH_PCT = 0.5  # less than one row anywhere: the overlay then puts each on the next free row, in this order


def pack_stacks(elements: dict) -> dict:
    """The saved places with each old stack packed: same left edge, the pilot's order top to bottom, no gaps.

    Only the stacks' lines move (down to the one above them); the first of a stack and every other place stays.
    """
    out = {name: list(pos) for name, pos in (elements or {}).items()}
    lines = sorted(
        ((name, pos) for name, pos in out.items() if name not in CENTRED and isinstance(pos, list) and len(pos) == 2),
        key=lambda item: (item[1][0], item[1][1], item[0]),
    )
    columns: list[list] = []
    for name, pos in lines:
        if columns and abs(pos[0] - columns[-1][0][1][0]) <= STACK_COLUMN_PCT:
            columns[-1].append((name, pos))
        else:
            columns.append([(name, pos)])
    for column in columns:
        left = column[0][1][0]
        column.sort(key=lambda item: (item[1][1], item[0]))
        previous_old = previous_new = None
        for name, pos in column:
            old_y = pos[1]
            if previous_old is not None and old_y - previous_old <= STACK_GAP_PCT:
                new_y = round(min(100.0, previous_new + STACK_PITCH_PCT), 2)
                out[name] = [left, new_y]
            else:
                new_y = old_y
                out[name] = [left, old_y]
            previous_old, previous_new = old_y, new_y
    return out
