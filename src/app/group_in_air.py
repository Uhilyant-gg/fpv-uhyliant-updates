"""Who flies in a group, asked before the group goes from this PC; ``why_not`` has the whole rule as a table.

The member stations of a group this station is not on reach their drones over this PC's hub, and its server does not run
here now, so no station tells this PC that it flies. Asked are the flights the server still remembers, the cloud's last
word of every camera, and every camera that answers on this PC's hub, each with one login (who_flies). Not known is never
«nobody», and every refusal says the way out of it.
"""

from __future__ import annotations

import socket
import threading
import time

import who_flies

ANSWER_S = 20  # a camera silent on the hub this long is not flown over it
SILENT = 'silent'
KNOCK_S = 3
AGAIN_S = 2
# The cloud writes a camera's word again when it changes, else once in 24 h (tools/meet_worker/group.js, SAID_AGAIN_S): a
# camera that flies on has a word this old, one switched off in the field keeps «flown» until then.
CLOUD_WORD_S = 25 * 3600

UNKNOWN = (
    'Камера «{}» не каже, чи летить, тому нічого не змінено. Вимкніть її живлення й натисніть ще раз '
    'або перейдіть на сервер цієї групи й видаліть його там.'
)


CLOUD_FLOWN = 'За даними хмари камера «{}» летить, тому нічого не змінено. Якщо вона вже на землі, увімкніть її й за хвилину натисніть ще раз'
ON_ITS_SERVER = ' або перейдіть на сервер цієї групи й видаліть його там.'
IN_A_DAY = '. Якщо камери вже немає, це стане можливо за добу.'
UNREAD = 'Немає зв’язку з хмарою, тому не відомо, чи хтось летить. Нічого не змінено. Спробуйте, коли буде інтернет і вхід в акаунт.'


NOTHING = ', тому нічого не змінено'
# The cloud reads a group only to a PC that is in it (tools/meet_worker/group.js, ``read``): the codes of its «no».
NOT_IN = ('station', 'barred')
TOO_OLD = 'update'


def flies_text(name) -> str:
    return f'Зараз летить {name}{NOTHING}. Після посадки натисніть ще раз.'


def not_in_text(name) -> str:
    """The one refusal that a second press passes (group_runtime._second_press): no PC here will ever be told."""
    return (
        f'Цей ПК не в групі «{name}», тому не відомо, чи хтось у ній летить. Нічого не змінено. Видаліть із ПК, який є '
        'в групі, або натисніть ще раз протягом хвилини, щоб видалити все одно.'
    )


def too_old_text(name) -> str:
    return (
        f'Хмара не каже цій станції, чи хтось летить у групі «{name}». Нічого не змінено. Оновіть станцію або '
        'увімкніть її тунель (WireGuard) і натисніть ще раз.'
    )


def _ssh_open(address) -> bool:
    try:
        socket.create_connection((address, 22), KNOCK_S).close()
    except OSError:
        return False
    return True


def ask_camera(address, shell, me, knock=_ssh_open, sleep=time.sleep, clock=time.monotonic):
    """True: flown; False: nobody flies it; None: it is there and cannot say; SILENT: not on this hub."""
    end, there = clock() + ANSWER_S, False
    while True:
        if knock(address):
            there = True
            try:
                with shell(address) as session:
                    text = session.run(who_flies.COMMAND)[1]
                flown, up = who_flies.judge(text, me)
            except Exception:  # noqa: BLE001 - no way in, or the link broke: not known
                text, flown, up = '', None, None
            if flown:
                return True
            if flown is False and not who_flies.nobody_yet(text, up):
                return False
            if flown is None and up is not None:
                return None  # it has no word, and will not have one in a few seconds
        if clock() >= end:
            return None if there else SILENT
        sleep(AGAIN_S)


def silent_text(name, left) -> str:
    """Last heard flying, then silent: for ``left`` seconds more not known whether it has landed."""
    return f'{name} летить або вже сів: зв’язку з ним немає. Натисніть ще раз після посадки або за {int(left // 60) + 1} хв.'


def cloud_says(group, now=None) -> dict:
    """{camera id: by the cloud it is flown, or cannot tell}. now: the cloud's own clock (None: not known, and the word
    counts at any age: this PC's clock may be off)."""
    out = {}
    for camera in (group or {}).get('cameras') or []:
        said = camera.get('said') or {}
        out[camera.get('id')] = bool(said.get('fly')) and (now is None or now - int(said.get('at') or 0) < CLOUD_WORD_S)
    return out


def why_not(state=None, group=None, address_of=None, ask=None, now=None, unread='', title='') -> str:
    """'' = the group may go, else the sentence for the pilot. Blocking (about ANSWER_S): a worker thread only.

    state: the group's GroupServerState when its server is this PC; group: the cloud's record of it, read now (now: the
    cloud's clock; unread: why the cloud gave no answer about its group, '' = it did; title: the group's name); address_of(camera id): its place on
    this PC's hub, None when this PC is no hub now; ask(address): ``ask_camera``. Silent: also a camera nobody can ask.

    The one rule (test_the_whole_table walks it); the first row that fits decides:

    what is known                                              | what happens
    -----------------------------------------------------------+---------------------------------------------------
    the group's server holds a flight now                      | refuse, no camera is asked
    a camera itself says: flown                                | refuse
    a camera itself says: nobody                               | it may go, whatever was heard of it before
    a camera answers and cannot say, or the question failed    | refuse
    silent; its server heard it fly, then nothing              | refuse for who_flies.FLIGHT_S after that, then the next
    silent; the cloud: flown or cannot tell, up to CLOUD_WORD_S| refuse
    ... the same, and the cloud's clock is not known           | refuse
    ... the cloud's word is older                              | it may go
    silent; the cloud: nobody flies it, or no word at all      | it may go
    the cloud did not answer, every camera here: nobody        | the group may go
    the cloud did not answer, anything else                    | refuse
    ... it answers that this PC is not in the group            | refuse; the same button again within a minute: it goes
    ... the same, the account is only a member there           | deleting the account does not ask about that group
    ... it answers that this station is too old                | refuse: update the station
    the cloud has no such group any more, or it never had one  | as above, without the cloud's word
    """
    names = state.flying_names() if state is not None else ''
    if names:
        return flies_text(names)
    clouds = {c.get('id'): c for c in (group or {}).get('cameras') or []}
    cameras = {c['id']: c for c in (state.cameras() if state is not None else [])}
    lost = state.silent_flights() if state is not None else {}
    flown, answers = cloud_says(group, now), {}
    name = {
        i: (clouds.get(i) or {}).get('name') or (cameras.get(i) or {}).get('name') or 'камера'
        for i in {**cameras, **clouds}
    }
    if state is not None and address_of is not None and ask is not None:
        places = {}
        for i in name:
            address = address_of(i) or (clouds.get(i) or {}).get('address')
            if address:
                places.setdefault(address, i)

        def one(address, i):
            try:
                answers[i] = ask(address)
            except Exception:  # noqa: BLE001 - the question itself failed: not known
                answers[i] = None

        threads = [threading.Thread(target=one, args=place, daemon=True) for place in places.items()]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    for i in name:
        if answers.get(i) is True:
            return flies_text(f'камера «{name[i]}»')
    for i in name:
        if i in answers and answers[i] is None:
            return UNKNOWN.format(name[i])
    for i, (who, left) in lost.items():
        if answers.get(i) is not False:
            return silent_text(who, left)
    for i in name:
        if flown.get(i) and answers.get(i) is not False:
            return CLOUD_FLOWN.format(name[i]) + (ON_ITS_SERVER if state is not None else IN_A_DAY)
    clear = bool(cameras) and all(answers.get(i) is False for i in cameras)
    if not unread or clear:
        return ''
    return not_in_text(title) if unread in NOT_IN else too_old_text(title) if unread == TOO_OLD else UNREAD
