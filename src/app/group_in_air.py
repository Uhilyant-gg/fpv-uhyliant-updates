"""Who flies in a group this station is not on, asked before the group goes from this PC.

Its member stations reach their drones over this PC's hub, and its server does not run here now, so no station tells this
PC that it flies. Asked are the flights the server still held, the cloud's last word of every camera, and every camera
that answers on this PC's hub, each with one login (who_flies). A camera that answers and cannot say is never «nobody»:
then the group is left where it is, and the sentence says the way that is always open, the group's own server.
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
CLOUD_WORD_S = 3600  # the cloud keeps «flown» of a camera that was switched off in the field: not believed for ever

UNKNOWN = (
    'Камера «{}» не каже, чи летить, тому нічого не змінено. Вимкніть її живлення й натисніть ще раз '
    'або перейдіть на сервер цієї групи й видаліть його там.'
)


def flies_text(name) -> str:
    return f'Зараз летить {name}, тому нічого не змінено. Після посадки натисніть ще раз.'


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


def cloud_says(group, now=None) -> dict:
    """{camera id: the cloud heard lately that it is flown}."""
    now, out = time.time() if now is None else now, {}
    for camera in (group or {}).get('cameras') or []:
        said = camera.get('said') or {}
        out[camera.get('id')] = bool(said.get('fly')) and now - int(said.get('at') or 0) < CLOUD_WORD_S
    return out


def why_not(state=None, group=None, address_of=None, ask=None) -> str:
    """'' = the group may go, else the sentence for the pilot. Blocking (about ANSWER_S): a worker thread only.

    state: the group's GroupServerState when its server is this PC; group: the cloud's record of it, read now;
    address_of(camera id): its place on this PC's hub, None when this PC is no hub now; ask(address): ``ask_camera``."""
    names = state.flying_names() if state is not None else ''
    if names:
        return flies_text(names)
    clouds = {c.get('id'): c for c in (group or {}).get('cameras') or []}
    cameras = {c['id']: c for c in (state.cameras() if state is not None else [])}
    flown, answers = cloud_says(group), {}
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
        # its own «nobody» is newer than the cloud's word; silence is no word
        if answers.get(i) is True or (flown.get(i) and answers.get(i) is not False):
            return flies_text(f'камера «{name[i]}»')
    unknown = [i for i in name if i in answers and answers[i] is None]
    return UNKNOWN.format(name[unknown[0]]) if unknown else ''
