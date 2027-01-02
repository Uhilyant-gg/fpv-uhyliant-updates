"""The recording and the broadcast show what the operator sees (owner 2026-12-24: «запис і трансляція має показувати те,
що бачить оператор, приховує тільки системну інформацію»): after a swap the same big picture and the same small windows
as on the screen, without the windows' buttons. The real RecordComposite.qml, ExtraVideoWindow.qml and FlightMap.qml are
drawn, the pictures given to the recording are looked at. They are made on a graphics card (Windows: also its software
one), so without one (Linux CI) the pixel cases are skipped and the choice of layers is checked alone."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent

STACKS_AFTER_S, LIMIT_S = 90, 120  # a stuck child says where every thread stands before it is ended

SCENE = (
    f"import faulthandler; faulthandler.dump_traceback_later({STACKS_AFTER_S})"
    + r"""
import os, sys, time
from pathlib import Path
from PySide6.QtCore import Property, QObject, QPoint, QUrl, Signal, Slot, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow, QSGRendererInterface
from PySide6.QtTest import QTest


def leave(word):
    # The process ends at once, as the station does (main.end_process). By os._exit it sometimes stayed for ever: Windows
    # ends the other threads first, then Qt6Core's farewell stops the timer of the animations and waits (timeKillEvent) for
    # the call of a thread that is gone. Seen in the stack of a hung run, 2027-01-02.
    print(word, flush=True)
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess(ctypes.c_void_p(kernel.GetCurrentProcess()), 0)
    os._exit(0)


app = QGuiApplication(sys.argv[:1])
import low_latency_player  # noqa: F401 - Uhyliant.Video


def model(name, fields, slots=()):
    attrs = {"changed": Signal()}
    for key, kind in fields.items():
        attrs[key] = Property(kind, (lambda k: lambda self: self.v[k])(key), notify=attrs["changed"])
    for key, args, result, fn in slots:
        fn.__name__ = key
        attrs[key] = Slot(*args, result=result)(fn)
    attrs["set"] = lambda self, **values: (self.v.update(values), self.changed.emit())
    attrs["__init__"] = lambda self, **values: (QObject.__init__(self), setattr(self, "v", values), setattr(self, "images", []))[0]
    return type(name, (QObject,), attrs)


push = ("pushImage", ("QVariant",), None, lambda self, image: self.images.append(image))
hidden = ("setScreenHidden", (bool,), None, lambda self, on: setattr(self, "hidden", on))
Dvr = model("Dvr", {"recording": bool, "composed": bool, "recordOsd": bool, "recordWindows": bool, "recordAsSeen": bool, "composeFps": int}, [push, hidden])
Air = model("Air", {"needsFrames": bool, "withOsd": bool, "withWindows": bool, "withSecond": bool, "withMap": bool, "composeFps": int}, [push, hidden])
nothing = lambda *a: None
Windows = model("Windows", {"windows": "QVariantList", "demo": bool, "mainDisplay": "QVariantMap"}, [
    ("fitPicture", (int, float), None, nothing), ("setWindowZoom", (int, float, float, float), None, nothing),
    ("reportTransport", (int, str), None, nothing), ("reportFps", (int, int), None, nothing),
    ("markPlaying", (int,), None, nothing), ("playbackError", (int, str), None, nothing)])
Tiles = model("Tiles", {"baseMap": str, "baseChoices": "QVariantList", "layers": "QVariantList", "layerChoices": "QVariantList",
    "overlays": "QVariant", "dim": int, "showTrail": bool, "trailMinutes": int, "detailZoom": int, "credit": str, "offline": bool,
    "downloading": bool, "text": str}, [("prefetchView", (float,) * 5, None, nothing)])

WINDOWS = [
    dict(open=True, kind="stream", streamKind="thermal", number=2, name="2", x=0.70, y=0.05, w=0.25, h=0.25, locked=True, display={}),
    dict(open=True, kind="stream", streamKind="extra", number=3, name="3", x=0.05, y=0.65, w=0.20, h=0.20, locked=True, display={}),
    dict(open=True, kind="map", streamKind="map", number=0, name="Мапа", x=0.40, y=0.65, w=0.25, h=0.25, locked=True, display={}),
]
dvr = Dvr(recording=False, composed=True, recordOsd=True, recordWindows=True, recordAsSeen=True, composeFps=30)
air = Air(needsFrames=False, withOsd=True, withWindows=True, withSecond=True, withMap=False, composeFps=30)
if os.environ.get("UH_REC"):  # the real recorder instead
    from PySide6.QtCore import QSettings
    import dvr_own, own_encoder
    from dvr_runtime import DvrRuntime
    folder = Path(os.environ["UH_REC"])
    dvr_own._picker = own_encoder.Picker(None)
    dvr = DvrRuntime(settings=QSettings(str(folder / "s.ini"), QSettings.IniFormat), default_folder=str(folder / "rec"))
    dvr.setOption("content", "screen"); dvr.setOption("sound", "0"); dvr.setVideoAvailable(True)
# A map without pictures: only its own dark background. Without this look the map takes real ones from the internet, and
# they came between two compared pictures (10 of 360 runs, 2027-01-02).
tiles = Tiles(baseMap="none", baseChoices=[], layers=[], layerChoices=[], overlays=None, dim=0, showTrail=True, trailMinutes=0,
    detailZoom=19, credit="© test", offline=False, downloading=False, text="")
wins = Windows(windows=[dict(w) for w in WINDOWS], demo=False, mainDisplay={})
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
for key, value in {"dvrRuntime": dvr, "broadcastRuntime": air, "extraWindows": wins, "mapTiles": tiles, "osdLogo": None}.items():
    ctx.setContextProperty(key, value)
ctx.setContextProperty("station", {"videoSharpen": False, "osdSourceMode": "station", "osdFontColor": "white",
    "osdOutline": True, "alertThresholds": {}, "osdElements": {}, "osdEnabledElements": [], "osdPosition": "",
    "osdMarks": [], "osdOpacity": 1, "osdScale": 1})
engine.loadData(b'''
import QtQuick
import QtQuick.Window
import QtMultimedia
Window {
 id: win; objectName: "win"; width: 1280; height: 720; x: 0; y: 0; opacity: 0; visible: true; color: "black"
 flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
 property int big: -1
 property bool far: false
 property bool held: false
 Window { width: 640; height: 360; visible: true; opacity: 0; flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
  VideoOutput { id: farOut; objectName: "farOut"; anchors.fill: parent } }
 Item {
  anchors.fill: parent
  RecordComposite { objectName: "composite"; anchors.fill: parent; z: -3; mainVideo: mainOut; windows: rep; osd: osd; logo: logo
   mainZoom: mainZoom; mainDetached: root_.far; detachedVideo: farOut; targetFrame: mark; targetZoom: close }
  Rectangle { anchors.fill: parent; color: "black"; z: -2 }
  VideoOutput {
   id: mainOut; objectName: "mainOut"
   readonly property var box: win.big >= 0 && rep.itemAt(win.big) ? rep.itemAt(win.big).windowRect : null
   x: box ? box.x : 0; y: box ? box.y : 0
   width: box ? box.width : parent.width; height: box ? box.height : parent.height
   z: box ? rep.itemAt(win.big).contentZ : 0
   layer.enabled: mainZoom.zoomed; layer.textureSize: mainZoom.layerSize
   layer.effect: PictureEffect { zoom: mainZoom.rect; sourceSize: mainZoom.layerSize }
   VideoZoom { id: mainZoom; objectName: "mainZoom" }
   /*BACKDROP*/
  }
  Item { id: mark; anchors.fill: parent; z: 2.5; visible: root_.held; Rectangle { x: 600; y: 230; width: 30; height: 30; color: "#ff00ff" } }
  Item { id: close; x: 300; y: 0; width: 200; height: 100; z: 29.2; visible: root_.held; readonly property Item recordItem: closeIn
   Rectangle { id: closeIn; anchors.fill: parent; color: "#00ffff" }
   Rectangle { width: 30; height: 30; color: "white" } }
  Repeater { id: rep; model: 3
   ExtraVideoWindow { slot: index; win: extraWindows.windows[index] || ({}); shownAsMain: win_.big === index; baseZ: 30 + index * 4 } }
  Item { id: osd; anchors.fill: parent; z: 2; Rectangle { x: 20; y: 330; width: 200; height: 40; color: "yellow" } }
  OsdLogo { id: logo; visible: false }
 }
}
'''.replace(b"/*BACKDROP*/", os.environ["UH_BACKDROP"].encode()).replace(b"win_.big", b"root_.big").replace(b"id: win;", b"id: root_;").replace(b"win.big", b"root_.big"),
    QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "the scene loads"
window = engine.rootObjects()[0]


def pump(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.004)


def items(item):
    yield item
    for child in item.childItems():
        yield from items(child)


def find(name):
    if name == "farOut":  # in the second Windows window
        return window.findChild(QQuickItem, name)
    return next((i for i in items(window.contentItem()) if i.objectName() == name), None)


pump(0.3)
if window.rendererInterface().graphicsApi() == QSGRendererInterface.GraphicsApi.Software:
    leave("software")
end = time.monotonic() + 30
while (find("extraMap2") is None or find("extraMap2").property("item") is None) and time.monotonic() < end:
    pump(0.05)
assert find("flightMapItems") is not None, "the map is there"
assert not [i.objectName() for i in items(window.contentItem()) if i.objectName().startswith("flightMapLayer_")], "nothing from the internet"


def show(name, colour, w=1280, h=720):
    image = QImage(w, h, QImage.Format_RGB32); image.fill(QColor(colour))
    find(name).property("videoSink").setVideoFrame(QVideoFrame(image))


show("mainOut", "#ff0000"); show("extraVideoOutput0", "#00ff00"); show("extraVideoOutput1", "#0000ff")


def seen(image, x, y):
    c = image.pixelColor(int(x * image.width() / 1280), int(y * image.height() / 720))
    if c.name() == "#0b1420":
        return "map"  # its background exactly: a picture that is missing is black
    for name, want in {"main": (255, 0, 0), "cam2": (0, 255, 0), "stream": (0, 0, 255), "osd": (255, 255, 0), "black": (0, 0, 0), "mark": (255, 0, 255), "close": (0, 255, 255)}.items():
        if all(abs(a - b) < 40 for a, b in zip((c.red(), c.green(), c.blue()), want)):
            return name
    return c.name()


# a place of the big picture, of each window (off its middle, where «немає сигналу» stands) and of the OSD
BIG, W0, W1, W2, OSD = (640, 150), (930, 190), (90, 590), (540, 490), (100, 350)


def last(runtime, seconds=0.5):
    runtime.images.clear()
    end = time.monotonic() + 10
    pump(seconds)
    while not runtime.images and time.monotonic() < end:
        pump(0.05)
    return runtime.images[-1]


def look(runtime):
    image = last(runtime)
    return [seen(image, *p) for p in (BIG, W0, W1, OSD)]


def swap(i):
    window.setProperty("big", i); pump(0.2)


def same_as_the_screen():
    # where the recorded picture differs from the screen without the station's own marks: the windows' frames (buttons,
    # number, edge) and the map's buttons and notices
    own = [i for i in items(window.contentItem()) if i.objectName().startswith("extraWindowFrame") or i.objectName() == "flightMapChrome"]
    assert len(own) == 4, [i.objectName() for i in own]
    for item in own:
        item.setOpacity(0)
    image = last(dvr)
    screen = window.grabWindow()
    for item in own:
        item.setOpacity(1)
    bad = []
    for x in range(8, 1280, 16):
        for y in range(8, 720, 16):
            a = image.pixelColor(int(x * image.width() / 1280), int(y * image.height() / 720))
            b = screen.pixelColor(int(x * screen.width() / 1280), int(y * screen.height() / 720))
            if max(abs(a.red() - b.red()), abs(a.green() - b.green()), abs(a.blue() - b.blue())) > 40:
                bad.append((x, y, a.name(), b.name()))
    return bad


def quit_ok():
    leave("ok")
"""
)


def backdrop():
    """The flight screen's own black rectangle behind the small main video, as it stands in Main.qml."""
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    end = main.index("}", main.index('objectName: "mainSmallBackdrop"'))
    return main[main.rindex("Rectangle {", 0, end) : end + 1].replace("videoOut.", "mainOut.")


def run(case, scene=SCENE, **more):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", UH_BACKDROP=backdrop(), **more)
    env.pop("QT_QUICK_BACKEND", None)
    if sys.platform == "win32":  # a real window, wholly transparent and never focused, drawn by Windows' software card
        env.update(QT_QPA_PLATFORM="windows", QSG_RHI_PREFER_SOFTWARE_RENDERER="1", QT_SCALE_FACTOR="1")
        env.update(QT_ENABLE_HIGHDPI_SCALING="0")
    else:
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        out = subprocess.run(
            [sys.executable, "-c", scene + case],
            cwd=HERE,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=LIMIT_S,
        )
    except subprocess.TimeoutExpired as stuck:
        said = [t.decode("utf-8", "replace") if isinstance(t, bytes) else t or "" for t in (stuck.stdout, stuck.stderr)]
        pytest.fail(f"the scene hung ({LIMIT_S} s); it said {said[0][-3000:]!r}, its threads:\n{said[1][-6000:]}")
    if "software" in out.stdout:
        pytest.skip("no graphics card here: the pictures cannot be made")
    if "UH_REC" in more:
        assert "killed" in out.stdout, out.stdout[-3000:] + out.stderr[-3000:]
        return
    assert "farewell" not in out.stdout, "the scene must end at once (see leave)"
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout[-3000:] + out.stderr[-3000:]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows runs the libraries' farewell")
def test_the_scene_ends_without_the_farewell_of_the_libraries():
    """The farewell is where it hung (see leave), once in about a hundred runs: here Windows itself tells whether it ran."""
    run("""
import ctypes
kernel = ctypes.windll.kernel32
told = ctypes.WINFUNCTYPE(None, ctypes.c_void_p)(lambda _: os.write(1, b"farewell"))
slot = kernel.FlsAlloc(told)
assert slot != 0xFFFFFFFF and kernel.FlsSetValue(slot, ctypes.c_void_p(1))
quit_ok()
""")


def test_without_a_swap_the_recording_is_the_screen():
    run("""
dvr.set(recording=True); pump(0.3)
assert look(dvr) == ["main", "cam2", "stream", "osd"], look(dvr)
said = find("extraNoPicture0")
assert said.isVisible() and said.property("text") == "немає сигналу · відновлюю"
image = last(dvr)
x, y = int(said.x()), int(said.y())
assert any(seen(image, x + dx, y + dy) != "cam2" for dx in range(0, int(said.width()), 2) for dy in range(4, 14, 3)), "a window without a signal says so in the file too"
assert same_as_the_screen() == [], same_as_the_screen()[:20]
quit_ok()
""")


def test_a_swapped_camera_or_stream_is_big_in_the_recording_and_on_air():
    run("""
dvr.set(recording=True); air.set(needsFrames=True); pump(0.3)
swap(0)
assert look(dvr) == ["cam2", "main", "stream", "osd"], look(dvr)
assert look(air) == ["cam2", "main", "stream", "osd"], look(air)
assert same_as_the_screen() == [], same_as_the_screen()[:20]
swap(1)
assert look(dvr) == ["stream", "cam2", "main", "osd"], look(dvr)
swap(-1)
assert look(dvr) == ["main", "cam2", "stream", "osd"], look(dvr)
quit_ok()
""")


def test_the_map_is_big_when_it_is_big_on_the_screen():
    run("""
dvr.set(recording=True); pump(0.3)
swap(2)
image = last(dvr)
assert seen(image, *W2) == "main", "the main video in the map's window"
assert seen(image, *BIG) == "map", seen(image, *BIG)
assert same_as_the_screen() == [], same_as_the_screen()[:20]
quit_ok()
""")


def test_swaps_in_the_middle_of_a_recording_leave_no_black_picture_and_one_size():
    run("""
dvr.set(recording=True, composeFps=60); pump(0.5)
dvr.images.clear()
for i in (0, -1, 1, 0, -1, 1, -1):
    window.setProperty("big", i); pump(0.25)
pictures = list(dvr.images)
assert len(pictures) >= 10, len(pictures)
assert len({(p.width(), p.height()) for p in pictures}) == 1, "the file's picture size stays"
wrong = [(n, seen(p, *BIG), seen(p, *W0)) for n, p in enumerate(pictures) if seen(p, *BIG) not in ("main", "cam2", "stream") or seen(p, *W0) not in ("main", "cam2")]
assert not wrong, wrong
quit_ok()
""")


def test_a_mode_without_windows_follows_a_camera_but_never_shows_the_map():
    run("""
dvr.set(recording=True, recordWindows=False); air.set(needsFrames=True, withWindows=False, withSecond=False); pump(0.3)
assert look(dvr) == ["main"] * 3 + ["osd"], look(dvr)
swap(0)
assert look(dvr) == ["cam2"] * 3 + ["osd"], look(dvr)
assert look(air) == ["main"] * 3 + ["osd"], ("camera 2 is not on air unless it was chosen", look(air))
swap(1)
assert look(air) == ["stream"] * 3 + ["osd"], look(air)
swap(2)
for runtime in (dvr, air):
    assert look(runtime) == ["main"] * 3 + ["osd"], look(runtime)
    assert seen(last(runtime), *W2) == "main"
quit_ok()
""")


def test_the_wheel_zoom_and_the_held_target_are_recorded_only_as_on_the_screen():
    run("""
from PySide6.QtCore import QMetaObject, Q_ARG
from PySide6.QtGui import QPainter
def halves(name, left, right):
    image = QImage(1280, 720, QImage.Format_RGB32); image.fill(QColor(right))
    p = QPainter(image); p.fillRect(0, 0, 640, 720, QColor(left)); p.end()
    find(name).property("videoSink").setVideoFrame(QVideoFrame(image))
halves("mainOut", "#ff0000", "#0000ff")
window.setProperty("held", True)
QMetaObject.invokeMethod(find("mainZoom"), "showView", Q_ARG("QVariant", {"f": 4.0, "rx": 0.0, "ry": 0.0}))
dvr.set(recording=True); air.set(needsFrames=True, withWindows=False, withSecond=False, withMap=False); pump(0.4)
assert seen(last(dvr), 1240, 500) == "main", "zoomed onto the left half, as on the screen"
assert seen(last(air), 1240, 500) == "stream", "the other modes: the whole picture"
assert seen(last(dvr), 615, 245) == "mark" and seen(last(dvr), 400, 50) == "close" and seen(last(dvr), 310, 10) == "close", "without its buttons"
assert seen(last(air), 615, 245) != "mark" and seen(last(air), 400, 50) == "main"
halves("extraVideoOutput0", "#00ff00", "#0000ff")
swap(0)
QMetaObject.invokeMethod(find("extraVideoZoom0"), "showView", Q_ARG("QVariant", {"f": 4.0, "rx": 0.0, "ry": 0.0})); pump(0.4)
assert seen(last(dvr), 1240, 500) == "cam2", "camera 2 big and zoomed"
bad = [p for p in same_as_the_screen() if not (300 <= p[0] < 330 and p[1] < 30)]  # the zoom window's button
assert bad == [], (len(bad), bad[:20])
quit_ok()
""")


def test_the_main_video_on_another_monitor_stays_big_in_the_recording():
    run("""
show("farOut", "#00ff00", 640, 360)
dvr.set(recording=True); window.setProperty("far", True); pump(0.4)
assert look(dvr) == ["cam2", "cam2", "stream", "osd"], ("the picture that is on the other monitor now", look(dvr))
show("farOut", "#ff0000", 640, 360); pump(0.2)
assert look(dvr)[0] == "main", "it goes on"
gone = [dict(w) for w in WINDOWS]; gone[0]["detached"] = True
wins.set(windows=gone); pump(0.3)
assert look(dvr)[1] == "main", "another window moved out is not in it"
window.setProperty("far", False); show("mainOut", "#ff0000"); pump(0.3)
assert look(dvr) == ["main", "main", "stream", "osd"], look(dvr)
quit_ok()
""")


def test_the_target_zooms_buttons_are_outside_of_what_is_recorded():
    text = (HERE / "TargetZoom.qml").read_text(encoding="utf-8")
    inside = text[text.index("id: recorded") : text.index("// Locked: no outline")]
    assert "parent: recorded" not in text and "readonly property Item recordItem: recorded" in text
    for button in ("WindowEdge", "ResizeHandles", "HoverHandler"):
        assert button not in inside and button + " {" in text


def test_the_target_zoom_shows_its_picture_and_label_on_the_screen_and_in_the_recording():
    """Bench 2.1.53, F11: all black, with every property right: only the pixels tell."""
    start = SCENE.index("  Item { id: close;")
    end = SCENE.index("  Repeater { id: rep;")
    scene = SCENE[:start] + '  TargetZoom { id: close; objectName: "zoomed"; video: mainOut; z: 29.2 }\n' + SCENE[end:]
    key = "engine.loadData("
    scene = scene.replace(
        key,
        """
zone = model("Zone", {"hasTarget": bool, "kind": str, "searching": bool, "outside": bool})(
    hasTarget=True, kind="track", searching=False, outside=False)
tracker = model("Tracker", {"shown": "QVariantMap", "lost": bool})(
    shown={"valid": True, "x": 0.45, "y": 0.45, "w": 0.1, "h": 0.1}, lost=False)
ctx.setContextProperty("cameraZone", zone); ctx.setContextProperty("zoneTracker", tracker)
"""
        + key,
        1,
    )
    run(
        """
from PySide6.QtGui import QPainter
image = QImage(1280, 720, QImage.Format_RGB32); image.fill(QColor("#ff0000"))
p = QPainter(image); p.fillRect(400, 200, 480, 320, QColor("#00ff00")); p.end()  # the target and all around it
find("mainOut").property("videoSink").setVideoFrame(QVideoFrame(image))
dvr.set(recording=True); pump(0.6)
box, label = find("zoomed"), find("targetZoomFactor")
assert box.isVisible() and box.width() > 100
at = box.mapToScene(box.boundingRect().center()); tag = label.mapRectToScene(label.boundingRect())
for name, picture in (("window", window.grabWindow()), ("recording", last(dvr))):
    assert seen(picture, at.x(), at.y()) == "cam2", (name, "the enlarged target", seen(picture, at.x(), at.y()))
    k = picture.width() / 1280
    lit = [picture.pixelColor(int(x * k), int(y * k)).lightness()
           for x in range(int(tag.left()) + 4, int(tag.right()) - 4) for y in range(int(tag.top()) + 3, int(tag.bottom()) - 3)]
    assert max(lit) - min(lit) > 100, (name, "the label's text on its dark plate", min(lit), max(lit))
if os.environ.get("UH_F11_SHOT"):
    window.grabWindow().save(os.environ["UH_F11_SHOT"])
quit_ok()
""",
        scene=scene,
    )


def test_the_flight_screen_gives_the_composite_what_the_operator_sees():
    main = "".join((HERE / "Main.qml").read_text(encoding="utf-8").split())
    for wired in ("mainZoom:mainZoom", "mainDetached:primaryDetached", "detachedVideo:primaryStreamWindow.videoOut",
                  "targetFrame:mainTargetFrame", "targetZoom:targetZoom", "mainFill:w.videoFill"):  # fmt: skip
        assert wired in main, wired
    assert "osdForRecord:primaryDetached&&recordComposite.visible" in main, "the OSD goes on for the file"


def test_a_map_hidden_from_the_viewers_stays_in_the_recording():
    """The switch «Показувати мапу глядачам» off (on by default, owner 2026-12-24)."""
    run("""
dvr.set(recording=True); air.set(needsFrames=True); pump(0.3)
assert seen(last(air), *W2) == "main" and seen(last(dvr), *W2) == "map", "a window: hidden from the viewers only"
assert look(air) == ["main", "cam2", "stream", "osd"], look(air)
swap(2)
assert look(air) == ["main", "cam2", "stream", "osd"], ("the map is big: camera 1 for the viewers", look(air))
assert seen(last(air), *W2) == "main" and seen(last(dvr), *BIG) == "map"
air.set(withMap=True); pump(0.2)
assert seen(last(air), *BIG) == "map" and seen(last(air), *W2) == "main", "shown at once, also while on air"
quit_ok()
""")


def test_a_window_of_another_shape_does_not_stretch_the_main_video():
    run("""
shapes = [dict(w) for w in WINDOWS]; shapes[2].update(w=0.2, h=0.6, y=0.3)
wins.set(windows=shapes)
image = QImage(1280, 720, QImage.Format_RGB32); image.fill(QColor("#0000ff"))
from PySide6.QtGui import QPainter
p = QPainter(image); p.fillRect(320, 0, 640, 720, QColor("#ff0000")); p.end()
find("mainOut").property("videoSink").setVideoFrame(QVideoFrame(image))
dvr.set(recording=True, recordWindows=False); swap(2)
picture = last(dvr)
assert [seen(picture, x, 60) for x in (100, 300, 340, 940, 980, 1200)] == ["stream", "stream", "main", "main", "stream", "stream"]
assert seen(picture, 640, 5) == "main" and seen(picture, 640, 715) == "main", "the whole height"
quit_ok()
""")


def test_the_small_main_videos_bars_are_black_over_the_big_picture():
    """Bench 2.1.52: swapped, the big thermal picture showed through the bars above and below the small 16:9 one."""
    run("""
shapes = [dict(w) for w in WINDOWS]; shapes[0].update(w=0.2, h=0.6, x=0.0, y=0.3)
wins.set(windows=shapes); pump(0.2)
dvr.set(recording=True); swap(0)
out = find("mainOut"); x = int(out.x() + out.width() / 2)
for picture in (last(dvr), window.grabWindow()):
    top, middle, end = [picture.pixelColor(x, int(y)).name() for y in (out.y() + 12, out.y() + out.height() / 2, out.y() + out.height() - 12)]
    assert top == end == "#000000" and middle != "#000000", (top, middle, end)
quit_ok()
""")


def test_the_composite_says_when_the_window_is_minimised():
    """Bench 2.1.52: nothing is drawn then; the recording and the broadcast take the camera's own picture (camera_only)."""
    run(MINIMISED)


MINIMISED = """
dvr.set(recording=True); pump(0.3)
assert dvr.hidden is False and air.hidden is False
window.showMinimized(); pump(0.3)
assert dvr.hidden is True and air.hidden is True
count = len(dvr.images); pump(0.3)
assert len(dvr.images) <= count + 1, "no screen picture is asked for"
window.showNormal(); pump(0.5)
assert dvr.hidden is False and len(dvr.images) > count + 3, "and they come again"
quit_ok()
"""


def test_viewers_never_get_the_layers_only_the_recording_wants():
    run("""
dvr.set(recording=True); air.set(needsFrames=True, withWindows=False, withSecond=False); pump(0.3)
for _ in range(3):
    assert look(air) == ["main"] * 3 + ["osd"], ("no windows on air", look(air))
    assert look(dvr) == ["main", "cam2", "stream", "osd"], look(dvr)
    assert all(seen(i, *W2) == "main" for i in air.images), "never the map, in no picture"
show("extraVideoOutput0", "#0000ff")
assert look(dvr) == ["main", "stream", "stream", "osd"], ("a new frame in a layer only one of them has", look(dvr))
show("extraVideoOutput0", "#00ff00")
air.set(withWindows=True, withSecond=True); dvr.set(recordWindows=False, recordOsd=False); pump(0.3)
assert look(dvr) == ["main"] * 4, look(dvr)
assert look(air) == ["main", "cam2", "stream", "osd"], look(air)
quit_ok()
""")


def test_the_windows_and_the_maps_buttons_are_not_recorded():
    run("""
dvr.set(recording=True); pump(0.3)
clean = last(dvr)
def changed(image, x0, y0, w, h):
    return sum(image.pixel(x, y) != clean.pixel(x, y) for x in range(int(x0), int(x0 + w), 3) for y in range(int(y0), int(y0 + h), 3))
for slot, tools in ((0, "extraWindowTools0"), (2, "extraWindowHandle2")):
    frame = find("extraWindowFrame%d" % slot)
    x, y, w, h = frame.x(), frame.y(), frame.width(), frame.height()
    QTest.mouseMove(window, QPoint(int(x + w / 2), int(y + h * 0.8))); pump(0.1)
    QTest.mouseMove(window, QPoint(int(x + w / 2 + 6), int(y + h * 0.8))); pump(0.2)
    assert find(tools).isVisible(), "the operator sees the buttons"
    assert slot == 0 or find("flightMapFollow").isVisible(), "the map's own too"
    assert changed(last(dvr), x, y, w, h) == 0, (slot, changed(last(dvr), x, y, w, h))
quit_ok()
""")


def test_a_record_with_swaps_cut_off_by_a_crash_is_one_file_that_opens(tmp_path):
    """The station's own recorder: swaps in the middle, then the process is killed. One file, one picture size, every
    big picture in it, none black."""
    import av

    import crash_mp4

    run(
        """
assert dvr.start(), dvr.status
end = time.monotonic() + 30
while dvr._frames < 5 and time.monotonic() < end:
    pump(0.05)
assert dvr._frames >= 5, dvr.status
for i in (0, -1, 1, 2, -1, 0):
    window.setProperty("big", i); pump(1.0)
pump(1.5)
print("killed", flush=True)
import signal
os.kill(os.getpid(), 9 if sys.platform == "win32" else signal.SIGKILL)
""",
        UH_REC=str(tmp_path),
    )
    files = list((tmp_path / "rec").iterdir())
    assert len(files) == 1 and files[0].suffix == ".mp4", files
    assert crash_mp4.is_unfinished(files[0]), "nothing closed it"
    sizes, big = set(), []
    with av.open(str(files[0])) as file:
        for packet in file.demux(video=0):
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                continue  # the last picture of a cut file
            for frame in frames:
                sizes.add((frame.width, frame.height))
                red, green, blue = frame.to_ndarray(format="rgb24")[150, 640].astype(int)
                rgb = {"main": red, "cam2": green, "stream": blue}
                best = max(rgb, key=rgb.get)
                big.append(best if rgb[best] > 150 and sum(rgb.values()) - rgb[best] < 150 else "other")
    assert sizes == {(1280, 720)}, sizes
    order = [name for n, name in enumerate(big) if n == 0 or big[n - 1] != name]
    assert order == ["main", "cam2", "main", "stream", "other", "main", "cam2"], ("other = the map", order)
