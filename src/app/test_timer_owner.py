"""A one-shot timer never calls an object that is gone.

Measured with PySide6 6.8.3 and 6.12 (the same in both), the object deleted by Qt before the timer's turn:

- ``singleShot(ms, self.method)`` with a wait: never comes, safe. With 0 ms it still comes, on the deleted object.
- ``singleShot(ms, lambda / partial / self.signal.emit)``: comes on the deleted object with any wait.
- ``singleShot(ms, self, call)``: never comes; alive, its time and its place in the order are the same.
- ``singleShot(ms, self.signal)``: safe; but ``singleShot(ms, self, self.signal)`` never comes at all, even alive.
"""

import ast
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
# No object to outlive: the calls are functions of the module, and their keeper lives as long as the program.
NO_OWNER = {('thread_start.py', 'call')}


def _never_zero(node) -> bool:
    """A wait written in the code: a number above 0 or constants (``GIVE_UP_S * 1000``), never a value of the moment."""
    leaves = [n for n in ast.walk(node) if isinstance(n, (ast.Constant, ast.Name))]
    if isinstance(node, ast.IfExp):
        return _never_zero(node.body) and _never_zero(node.orelse)
    return all(n.value != 0 if isinstance(n, ast.Constant) else n.id.isupper() or n.id == 'int' for n in leaves)


def unsafe(source: str, name: str = '') -> list[int]:
    """The lines where a timer may call an object that is gone (or, with a bare signal, never calls it)."""
    tree = ast.parse(source)
    signals = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
        for target in node.targets
        if isinstance(target, ast.Name) and ast.unparse(node.value.func).split('.')[-1] == 'Signal'
    }
    bad = set()
    for owner in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        for node in ast.walk(owner):
            if not isinstance(node, ast.Call) or not ast.unparse(node.func).endswith('QTimer.singleShot'):
                continue
            call = node.args[-1]
            own = isinstance(call, ast.Attribute) and ast.unparse(call.value) == 'self'
            signal = own and call.attr in signals
            if len(node.args) > 2:
                safe = not signal
            else:
                safe = (
                    signal
                    or (own and _never_zero(node.args[0]))
                    or ast.unparse(call) == 'QCoreApplication.quit'
                    or (name, ast.unparse(call)) in NO_OWNER
                )
            if not safe:
                bad.add(node.lineno)
    return sorted(bad)


def test_no_timer_outlives_its_object():
    found = [
        f'{path.name}:{line}'
        for path in sorted(HERE.glob('*.py'))
        if not path.name.startswith('test_')
        for line in unsafe(path.read_text(encoding='utf-8'), path.name)
    ]
    assert not found, f'give the timer its object, QTimer.singleShot(ms, self, call): {found}'


@pytest.mark.parametrize(
    'call, safe',
    [
        ('0, self.look', False),
        ('int(wait * 1000), self.look', False),
        ('3000, lambda: self.look()', False),
        ('3000, self.changed.emit', False),
        ('3000, ask_next', False),
        ('3000, self, self.changed', False),
        ('0, self, self.look', True),
        ('0, self, lambda: self.look()', True),
        ('0, self, self.changed.emit', True),
        ('0, self.changed', True),
        ('3000, self.look', True),
        ('LATE_S * 1000, self.look', True),
        ('SOON_MS if self.soon < 5 else LATE_MS, self.look', True),
        ('300, QCoreApplication.quit', True),
    ],
)
def test_the_check_knows_the_forms(call, safe):
    source = f'class A(QObject):\n    changed = Signal()\n    def go(self):\n        QTimer.singleShot({call})\n'
    assert unsafe(source) == ([] if safe else [4])


@pytest.fixture
def errors(monkeypatch):
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    _wait(20)  # what other tests of this process left for later comes now, not into this test's list
    found = []

    def hook(_type, error, _trace):
        if 'already deleted' in str(error):  # a station another test left behind may say other things meanwhile
            found.append(str(error))

    monkeypatch.setattr(sys, 'excepthook', hook)
    yield found
    del app


def _wait(ms):
    from PySide6.QtCore import QEventLoop, QTimer

    loop, timer = QEventLoop(), QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(ms)
    loop.exec()


def _bare(kind, **fields):
    """An object of the station's own class without the rest of the station."""
    from PySide6.QtCore import QObject

    made = kind.__new__(kind)
    QObject.__init__(made)
    made.__dict__.update(fields)
    return made


def _pip(seen):
    import camera_pip

    class Pip(camera_pip.CameraPip):
        def refresh(self):
            seen.append(self.objectName())

    made = _bare(Pip, _absent=set(), _refused=set())
    return made, lambda: made.cameraEvent('back', {})


def _usb(seen):
    import usb_picture

    class Usb(usb_picture.UsbPicture):
        def _kick(self, camera):
            seen.append(self.objectName())

    made = _bare(Usb, _busy={'a'}, _again={'a'}, _state={}, _message={}, _pending={}, _synced=set())
    return made, lambda: made._take('a', None, '', True)


def _prepare(seen):
    import camera_prepare

    made = _bare(camera_prepare.CameraPreparation, _await={}, _clock=lambda: 0.0, _driven=set(), _next={})
    made.changed.connect(lambda: seen.append(''))
    return made, lambda: made._expects('a')


@pytest.mark.parametrize('make', [_pip, _usb, _prepare])
@pytest.mark.parametrize('gone', [False, True])
def test_the_stations_own_timers(make, gone, errors, monkeypatch):
    import camera_prepare
    import shiboken6

    monkeypatch.setattr(camera_prepare, 'PREPARED_WAIT_S', -0.09)
    monkeypatch.setattr(camera_prepare, 'UNCHECKED_WAIT_S', -0.08)
    seen = []
    made, ask = make(seen)
    ask()
    assert not seen, 'never at once: on the next turn of the loop'
    if gone:
        shiboken6.delete(made)
    _wait(80)
    for _ in range(40):  # a busy PC: after a standstill Windows may give the 80 ms before the call of the next turn
        if seen or gone:
            break
        _wait(50)
    assert errors == []
    assert bool(seen) is not gone
