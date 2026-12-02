from windows_icon import GCLP_HICON, GCLP_HICONSM, ICON_BIG, ICON_SMALL, WM_SETICON, WindowIcons


class FakeUser32:
    def __init__(self, handles=(101, 102)):
        self.handles = list(handles)
        self.loads, self.messages, self.classes = [], [], []

    def GetSystemMetrics(self, index):
        return {11: 32, 49: 16}[index]

    def LoadImageW(self, inst, path, kind, cx, cy, flags):
        self.loads.append((path, cx, cy))
        return self.handles.pop(0)

    def SendMessageW(self, hwnd, msg, wparam, lparam):
        self.messages.append((hwnd, msg, wparam, lparam))

    def set_class_icon(self, hwnd, index, value):
        self.classes.append((hwnd, index, value))


def test_each_window_gets_the_big_and_small_icon_once():
    u = FakeUser32()
    icons = WindowIcons('C:/x/fpv-uhyliant.ico', 'win32', u)
    assert icons.apply(7) == 'ok'
    assert u.loads == [('C:/x/fpv-uhyliant.ico', 48, 48), ('C:/x/fpv-uhyliant.ico', 16, 16)], 'sharp on the taskbar'
    assert u.messages == [(7, WM_SETICON, ICON_BIG, 101), (7, WM_SETICON, ICON_SMALL, 102)]
    assert u.classes == [(7, GCLP_HICON, 101), (7, GCLP_HICONSM, 102)]
    assert icons.apply(7) == 'already'
    assert icons.apply(8) == 'ok' and len(u.loads) == 2, 'the icon file is read once'


def test_problems_are_reported_not_raised():
    assert WindowIcons('i.ico', 'linux').apply(7) == 'not windows'
    assert WindowIcons('i.ico', 'win32', FakeUser32()).apply(0) == 'no window handle'
    assert WindowIcons('i.ico', 'win32', FakeUser32((0, 0))).apply(7).startswith('icon not loaded')
