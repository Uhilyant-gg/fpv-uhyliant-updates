import argparse, json, os, sys, threading, time, traceback, types
from pathlib import Path

if __name__ == '__main__' and sys.argv[1:] == ['--recorder-helper']:
    # Not a station: the spare recorder's own process (dvr_spare starts it). Before anything of the station is loaded.
    import recorder_helper

    recorder_helper.main()
try:
    import closing_notice
    import flight_files
    import json_store
    import station_exit
    from app_paths import ACCOUNT_DATA, PERSONAL_DATA  # the active account's files; the station's own are in DATA
    from json_store import write_json_atomic
    from version import VERSION
except BaseException:
    if os.environ.get('UH_RESTARTED_FROM'):  # as fell_while_starting: no error window while the old station waits
        os._exit(2)
    raise

PROCESS_STARTED_AT = time.monotonic()
PORTS_WAIT_S = 4.0  # the router gives the station's ports back: waited for at the very end of the closing
RESTART_LOOK_MS = 2000  # a restart that had to wait: may it go now?
RESTART_SAY_MS = 4000  # why it restarts stands on the screen this long (nobody pressed anything here)
RESTART_WHY = {
    'group': 'Налаштування групи змінились на іншому ПК: станція зараз перезапуститься.',
    'cloud': 'Дані акаунта оновились із хмари: станція зараз перезапуститься.',
}
# FFmpeg in Qt Multimedia opens only whitelisted protocols. Video pushed by the camera
# ("Static IP") arrives as RTP over UDP described by a local SDP file.
os.environ.setdefault('QT_FFMPEG_PROTOCOL_WHITELIST', 'file,crypto,data,rtsp,rtp,udp,tcp')

DATA = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant'


def apply_restored_settings(server_dir, personal_dir, apply=None):
    """Settings files of a restored copy are put in place; a failure is logged, never stops the start."""
    if apply is None:
        from station_backup import apply_pending as apply
    try:
        return apply(server_dir, personal_dir)
    except Exception:
        print('restored settings not applied:\n' + traceback.format_exc(), file=sys.stderr, flush=True)
        return 0


UNANSWERED = set()  # start tokens whose answer could not be written yet


def signal_ok(t):
    """The answer the launcher waits for after an update; without it a working station is closed and the old version put
    back (audit 2026-12-31, U2). True = written, or nobody waits."""
    if not t:
        return True
    try:
        write_json_atomic(DATA / 'startup-ok.json', {'status': 'ok', 'token': t, 'version': VERSION})
        UNANSWERED.discard(t)
        return True
    except OSError as error:  # a full disk, the file held by another program: usually over in a moment
        UNANSWERED.add(t)
        print(f'startup answer not written: {error!r}', file=sys.stderr, flush=True)
        return False


def keep_signalling(t, later, every_ms=1000):
    """``signal_ok`` until it is written; ``later(ms, call)`` is QTimer.singleShot."""
    if not signal_ok(t):
        later(every_ms, lambda: keep_signalling(t, later, every_ms))


def signal_and_go(t, tries=20, sleep=time.sleep):
    """The same for a start that ends at once (no event loop to come back in): some seconds, then it goes anyway."""
    for left in range(tries, 0, -1):
        if signal_ok(t):
            return
        if left > 1:
            sleep(0.5)


def signal_smoke(path):
    write_json_atomic(
        Path(path), {'status': 'ok', 'version': VERSION, 'pid': os.getpid(), 'timestamp': int(time.time())}
    )


TAKES_PLACE = []  # the old station's pid while this start is a restart that has not come to the lock yet


def log_startup():
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        (DATA / 'startup.log').write_text(traceback.format_exc(), encoding='utf-8')
    except Exception:
        pass


def leave_program_folder(frozen=None, chdir=os.chdir, target=None):
    """The installed station does not sit in its own program folder (audit 2.1.48, S14): whatever it opens (Explorer,
    an encoder, an installer) inherits the working folder, and Windows then refuses to rename app/current, so the next
    update or rollback failed. Its data folder is used instead; nothing in the station reads a relative path."""
    if not (getattr(sys, 'frozen', False) if frozen is None else frozen):
        return False
    try:
        chdir(str(target or DATA))
        return True
    except OSError:
        return False


def compile_qml_smoke(here):
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    import low_latency_player  # noqa: F401 - Main.qml imports Uhyliant.Video

    engine = QQmlEngine()
    errors = []
    for path in sorted(here.glob('*.qml')):
        component = QQmlComponent(engine)
        component.loadUrl(path.as_uri())
        if component.isError():
            errors.extend(f'{path.name}: {error.toString()}' for error in component.errors())
    if errors:
        raise RuntimeError('QML smoke compile failed:\n' + '\n'.join(errors))


def parse_args():
    a = argparse.ArgumentParser(add_help=False)
    a.add_argument('--self-test', action='store_true')
    a.add_argument('--mavlink-self-test', action='store_true')
    a.add_argument('--smoke-test', action='store_true')
    a.add_argument('--smoke-marker')
    a.add_argument('--install-root')
    a.add_argument('--startup-token')
    a.add_argument('--startup-diagnostics', action='store_true')
    a.add_argument('--startup-marker')
    a.add_argument('--acceptance-report', action='store_true')
    a.add_argument('--first-run-acceptance-smoke', action='store_true')
    x, _ = a.parse_known_args()
    return x


def run_check_mode(x, harness, here):
    """--self-test, --startup-diagnostics, --smoke-test: answered without the station's window (their exit code);
    None = start the station."""
    from startup_harness import run_import_probes, run_qt_probe

    if x.self_test:
        harness.mark('self-test')
        print(json.dumps({'status': 'ok', 'version': VERSION}))
        return 0
    if x.startup_diagnostics:
        try:
            run_import_probes(harness)
            return run_qt_probe(harness, sys.argv)
        except BaseException as exc:
            harness.failed('startup-diagnostics', exc)
            raise
    if x.smoke_test:
        harness.mark('smoke-qtcore-begin')
        from PySide6.QtCore import QCoreApplication

        harness.mark('smoke-qtcore-complete')
        app = QCoreApplication(sys.argv)  # noqa: F841 - the QML compile needs an application
        compile_qml_smoke(here)
        signal_smoke(x.smoke_marker or str(DATA / 'smoke-test-ok.json'))
        harness.mark('smoke-complete')
        return 0
    return None


def qt_message_logger(qtlog):
    """Qt's messages of the start: into qt-startup.log and stderr."""

    def qt_message(kind, context, message):
        line = f'{time.strftime("%Y-%m-%d %H:%M:%S")} {int(kind)} {message}'
        try:
            with qtlog.open('a', encoding='utf-8') as f:
                f.write(line + '\n')
        except Exception:
            pass
        print(line, file=sys.stderr, flush=True)

    return qt_message


def make_application():
    from PySide6.QtGui import QFont, QGuiApplication

    if sys.platform == 'win32':
        # The station's own name for the Windows taskbar: without it the taskbar shows a plain window
        # icon instead of the program's.
        try:
            import ctypes

            from windows_icon import APP_ID

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    # Before Qt reads the displays: one too small in points at Windows' scale (125–200 %) gets a scale the whole
    # window fits (audit 2.1.48, U9).
    import screen_fit

    screen_fit.apply()
    app = QGuiApplication(sys.argv)
    app.setFont(QFont('Segoe UI'))
    app.setApplicationName('FPV-Uhyliant')
    if os.environ.get('UH_TEST_DATA'):
        # Started by a test (real_data_guard.py): Qt finds window.ini and flight-map.ini by Windows' own folder, not by
        # LOCALAPPDATA, and they would be the ones of the station installed on this computer.
        from PySide6.QtCore import QStandardPaths

        QStandardPaths.setTestModeEnabled(True)
    app.setApplicationVersion(VERSION)
    return app


def run_mavlink_self_test(app, crashes, m, msp_serial, crsf_serial):
    from PySide6.QtCore import QTimer

    QTimer.singleShot(0, m.start)
    QTimer.singleShot(350, app.quit)
    rc = app.exec()
    crashes.finish()
    m.shutdown()
    msp_serial.stop()
    crsf_serial.stop()
    print(json.dumps({'status': 'ok', 'backend': 'mavlink', 'telemetry': 'not simulated'}))
    return rc


def set_window_icon(app, here):
    """The window and taskbar icon: the .ico, else the logo picture (never Windows' plain window icon)."""
    from PySide6.QtGui import QIcon

    for icon in (here / 'fpv-uhyliant.ico', here / 'fpv-uhyliant.png'):
        if icon.exists():
            app.setWindowIcon(QIcon(str(icon)))
            break


def make_shutdown(rt, log=None):
    """The station quits: every step runs even when one before it failed (code audit 2.1.26, C3). The controls go off
    before anything else: the recording may take JOIN_EXIT_S and longer to finish, and until 2.1.54 the sticks went to
    the drone all that time, with the window already gone. Then the recording is finished and the router's ports are
    given back, before anything that may wait on a camera."""

    closing = []  # the threads that give the router's ports back: they work beside the other steps
    parting = []  # the one that parks or stops the camera's agent: it works beside the recording

    def camera_agent_done():
        import camera_agent_wire

        for worker in parting:
            if worker is not None:
                worker.join(camera_agent_wire.CLOSE_STOP_S)
        rt.camera_agent.closing_over()

    def keep_awake_off():
        import keep_awake

        keep_awake.release_shared()

    def ports_given_back():
        deadline = time.monotonic() + PORTS_WAIT_S
        for worker in closing:
            if worker is not None:
                worker.join(max(0.0, deadline - time.monotonic()))

    steps = (
        ('controls', lambda: parting.append(rt.camera_agent.close(0))),  # nothing is sent to the drone from here on
        # Both live on the agent's answers and on timers that go on while the recording is finished: the summary would tell
        # of a link lost at the quit, and the flight controller's data would be looked for over SSH, maybe in the air.
        ('black box', lambda: rt.black_box.setActive(False)),
        ('fc link', lambda: rt.fc_link.setActive(False)),
        ('camera search', lambda: rt.d.stopSearches()),  # told to stop now; main() looks at the end whether it did
        ('pc power', lambda: rt.pc_power.shutdown()),  # the PC may sleep and restart again (also quit mid-flight)
        ('recording', lambda: rt.dvr_runtime.shutdown()),
        ('thermal recording', lambda: rt.camera_thermal.shutdown()),
        ('event history', lambda: rt.timeline.flush()),
        (
            'router ports',
            lambda: closing.append(rt.station_reach.shutdown(0)),
        ),  # the router's ports the station opened are given back
        ('hub ports', lambda: closing.append(rt.wireguard_hub.shutdown(0))),  # the group hub's too (UPnP/PCP/NAT-PMP)
        ('updater asked', lambda: rt.u.shutdown(0)),  # told to stop now, waited for at the end
        ('keep awake', keep_awake_off),
        ('zone', lambda: rt.zone_runtime.shutdown()),
        ('camera agent', camera_agent_done),  # while the camera's login still works: parked or stopped (≤ 3 s)
        ('group', lambda: rt.group.shutdown()),
        ('credentials', lambda: rt.credentials.clear()),
        ('camera audio', lambda: rt.camera_audio.shutdown()),
        ('link tones', lambda: rt.link_panel.stop()),
        ('broadcast', lambda: rt.broadcast.shutdown()),
        ('connections', lambda: rt.connections.stop()),
        ('camera features', lambda: rt.camera_features.stop()),
        ('map tiles', lambda: rt.map_tiles.shutdown()),
        ('inspector', lambda: rt.inspector.close_all()),
        ('video', lambda: rt.video.stopAll()),
        ('links', lambda: rt.links.clear()),
        ('pairing', lambda: rt.pairing.clearPending()),
        ('mavlink', lambda: rt.m.shutdown()),
        ('msp serial', lambda: rt.msp_serial.stop()),
        ('crsf serial', lambda: rt.crsf_serial.stop()),
        ('controller watch', lambda: rt.controller.stopIdleObservation()),
        ('controller', lambda: rt.controller.deactivate()),
        ('radio ports', lambda: rt.controller_actions.shutdown()),
        ('radio card', lambda: rt.radio_setup.shutdown()),  # the script being written onto the radio (≤ 1 s)
        ('updater', lambda: rt.u.shutdown(3000)),
        ('ports given back', ports_given_back),
        ('settings copies', lambda: json_store.settle()),
        ('short visits', lambda: flight_files.settle()),  # the folder of a look at the flight screen just left
    )

    def shutdown():
        # The waits of the steps are bounded, but together they take seconds with nothing on the screen (audit 2.1.48,
        # L17): the ones that can run beside each other do, and a small window says what is still being done.
        notice = closing_notice.ClosingNotice()
        notice.start()
        for name, step in steps:
            notice.say(name)
            try:
                step()
            except Exception as error:  # noqa: BLE001 - the next step still runs
                try:
                    (log or _shutdown_log)(name, error)
                except Exception:  # noqa: BLE001 - a failed note never stops the quit
                    pass
        notice.stop()

    return shutdown


def still_working(rt):
    """Something at work that Python would wait for (a pool asking the network's addresses) or destroy under itself (a
    running QThread: Qt aborts the process then, as on a restart of 2.1.54-rc7). Every QThread of the station is asked
    here (test_quit_at_once keeps the list)."""
    import camera_audio

    me = threading.current_thread()
    return (
        not rt.u.stopped()
        or not rt.d.searchesStopped()
        or not rt.m.stopped()
        or not camera_audio.speakers_stopped()
        or any(t is not me and not t.daemon and t.is_alive() for t in threading.enumerate())
    )


def end_process(code):
    """The process ends now, whatever still works. The packaged station has no console: its streams are None there.

    On Windows by TerminateProcess: os._exit still lets every DLL say goodbye, and with a sound output just opening that
    never ended (3 of 4 tries): an old station stayed, without a window."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (AttributeError, OSError, ValueError):
            pass
    if sys.platform == 'win32':
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess(ctypes.c_void_p(kernel.GetCurrentProcess()), ctypes.c_uint(code & 0xFFFFFFFF))
    os._exit(code)


def _shutdown_log(name, error):
    print(f'shutdown: {name} failed: {type(error).__name__}: {error}', file=sys.stderr)


def watch_restart(rt, app, later=None, say=None):
    """The arguments to start again with and who asked (filled when an account or group change needs a new start). ``say(text)`` puts the reason
    on the screen first when the change came from elsewhere (owner's two PCs, 2026-12-31: one went away with no word)."""
    restart_args = []
    waits = []
    told = set()
    if later is None:
        from PySide6.QtCore import QTimer

        later = QTimer.singleShot

    def look_again(who):
        waits.clear()
        restart_for(who)

    def restart_for(who):
        # Never in flight or with an armed drone (also left at home with «Вийти»): a restart drops the video and the
        # control. It waits and comes by itself once the drone is disarmed (audit 2.1.48 F11).
        if not rt.restart_allowed():
            told.clear()  # said again after the landing
            if not waits:
                waits.append(True)
                later(RESTART_LOOK_MS, lambda: look_again(who))
            return
        if say is not None and who in RESTART_WHY and waits:
            return  # said a moment ago, or waiting for the landing: one restart is enough for both
        if say is not None and who in RESTART_WHY and who not in told:
            told.add(who)
            print(f'restart: asked by the {who}', file=sys.stderr)
            say(RESTART_WHY[who])
            waits.append(True)
            later(RESTART_SAY_MS, lambda: look_again(who))  # a flight opened meanwhile goes first
            return
        # Each account has its own data, opened at start: start again with the chosen one. The new
        # process starts only after this one has shut down and saved everything (see the end of main).
        args = list(sys.argv[1:]) if getattr(sys, 'frozen', False) else list(sys.argv)
        if '--startup-token' in args:
            i = args.index('--startup-token')
            del args[i : i + 2]
        restart_args[:] = [args, who]
        app.quit()

    rt.account.restartRequested.connect(lambda: restart_for('account'))
    rt.group.restartRequested.connect(lambda: restart_for('group'))
    rt.cloud.restartRequested.connect(lambda: restart_for('cloud'))
    return restart_args


def connect_main_window(rt, app, here, root, front, one_station, qt_message):
    """The main window: to the front on a second start, «Іде політ» for Windows, the taskbar icon."""
    from PySide6.QtGui import QWindow

    def come_to_front():
        window = front.get('root')  # None once the window is gone
        if window is None:
            return
        if window.visibility() in (QWindow.Visibility.Minimized, QWindow.Visibility.Hidden):
            window.showNormal()
        window.raise_()
        window.requestActivate()

    one_station.show.connect(come_to_front)
    # «Іде політ» on Windows' restart screen is given to the main window.
    main_window = root
    rt.pc_power.set_window(lambda: main_window.winId())
    # The taskbar icon, handed to Windows for every station window (Qt's own did not reach the taskbar).
    from windows_icon import WindowIcons

    window_icons = WindowIcons(here / 'fpv-uhyliant.ico')

    def give_icon(window):
        if window is None:
            return
        try:
            result = window_icons.apply(window.winId())
        except RuntimeError:
            return
        if result != 'already':
            qt_message(0, None, f'taskbar icon for "{window.title()}": {result}')

    if sys.platform == 'win32':
        give_icon(root)
        app.focusWindowChanged.connect(give_icon)


def schedule_start(rt, x, harness, app, root):
    """What runs once the event loop turns: the window as the pilot left it, the search, the background starts."""
    from PySide6.QtCore import QTimer

    m = rt.m

    def start_discovery():
        if x.first_run_acceptance_smoke:
            harness.mark(
                'discovery',
                detail={
                    'mode': 'network-free-packaged-first-run-fixture',
                    'networkRequestsSuppressed': True,
                    'started': False,
                },
            )
            return
        rt.connections.start()
        # A daily automatic copy of the station's data: checked now and every hour.
        rt.transfer.background = True  # written in a thread: never stands the screen, also in flight
        rt.transfer.dailyCheck()
        daily = QTimer(app)
        daily.setInterval(3600 * 1000)
        daily.timeout.connect(rt.transfer.dailyCheck)
        daily.start()
        try:
            rt.d.discoverOpenIPC()
            harness.mark('discovery', detail={'started': True, 'savedDevices': rt.d.count})
        except Exception as exc:
            harness.failed('discovery', exc)

    def show_home():
        # As the pilot left it (window_memory): the display, the whole screen / maximised / a window of its size.
        import app_paths as _window_paths
        import window_memory

        window_ini = _window_paths.BASE / 'window.ini'
        window_memory.restore(root, window_ini)
        window_memory.WindowMemory(root, window_ini)  # a child of the window: lives with it
        # PySide holds the GIL inside processEvents: on the owner's PC the first show of the window (video driver,
        # DWM) took 2 s there and every other thread stood with it (stall report 2.1.39, heldMs 2027). The event
        # loop that starts right after does the same work with the GIL released; only the acceptance smoke, which
        # needs the window shown before it goes on, still waits here.
        if x.first_run_acceptance_smoke:
            app.processEvents()
        visible = root.isVisible()
        harness.mark('window-visible', 'ok' if visible else 'error', {'windowVisible': visible})
        start_discovery()
        harness.mark('devices', detail={'devices': [{'type': item.get('type', '')} for item in rt.d.items]})
        if x.first_run_acceptance_smoke:
            QTimer.singleShot(0, app.quit)

    QTimer.singleShot(0, show_home)
    if not x.first_run_acceptance_smoke:
        QTimer.singleShot(500, rt.group.start)
        QTimer.singleShot(2000, rt.cloud.start)
        QTimer.singleShot(4000, rt.licences.start)

        import desktop_shortcut

        # A desktop shortcut with the program's icon, once (in the background: PowerShell is slow).
        threading.Thread(
            target=desktop_shortcut.ensure, args=(x.install_root, DATA / 'desktop-shortcut.json'), daemon=True
        ).start()
    if not x.first_run_acceptance_smoke:
        QTimer.singleShot(0, m.start)
        QTimer.singleShot(1500, rt.controller.startIdleObservation)
    QTimer.singleShot(1200, lambda: keep_signalling(x.startup_token, QTimer.singleShot))
    QTimer.singleShot(1200, lambda: harness.mark('startup-ready'))


def destroy_qml(app, e):
    """Destroy QML before the Python objects it binds to; otherwise bindings re-evaluate against
    already-deleted context objects during interpreter teardown ("Cannot read property of null")."""
    from PySide6.QtCore import QEvent

    for window in e.rootObjects():
        window.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def main():
    x = parse_args()
    here = Path(__file__).resolve().parent
    from startup_harness import StartupHarness, default_path, read_startup_acceptance

    harness = StartupHarness(x.startup_marker or default_path(DATA), VERSION, PROCESS_STARTED_AT)
    if x.acceptance_report:
        report = read_startup_acceptance(harness.path)
        print(json.dumps(report, ensure_ascii=False, separators=(',', ':')))
        return 0 if report['status'] == 'accepted' else 1
    old_station = station_exit.restarted_from()  # this start is a restart: the process it takes the place of
    if old_station:
        TAKES_PLACE.append(old_station)
    harness.mark('main-entry', detail={'restartedFrom': old_station} if old_station else None)
    harness.mark('launch', detail={'phase': 'process-started'})
    code = run_check_mode(x, harness, here)
    if code is not None:
        return code
    leave_program_folder()
    import fine_timer

    fine_timer.enable()  # Windows' 1-ms timer: even control frames and video pacing (code audit 2.1.26, D1/D2)
    fine_timer.share_python()  # the screen and the controls wait less for the other threads (O7)
    harness.mark('qt-imports-begin')
    from PySide6.QtCore import QEvent, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    harness.mark('qt-imports-complete')
    harness.mark('application-imports-begin')
    # The station's runtimes are made in parts (startup_objects → startup_cameras → startup_flight), QML sees them
    # through startup_context: importing the parts loads every module they need.
    from crsf_runtime import CrsfRuntime
    from mavlink_runtime import MavlinkRuntime
    from msp_runtime import MspRuntime
    from serial_telemetry import CrsfSerialTransport, MspSerialTransport
    import startup_cameras
    import startup_context
    import startup_flight
    import startup_objects

    harness.mark('application-imports-complete')
    DATA.mkdir(parents=True, exist_ok=True)
    qt_message = qt_message_logger(DATA / 'qt-startup.log')
    harness.mark('qgui-application-begin')
    app = make_application()
    # Python frees reference cycles only here, on the screen's thread: a Qt object freed in a worker leaves its timers
    # behind and the next event loop crashes (CI e2e segfaults, 2026-12-17).
    import main_thread_gc

    main_thread_gc.install(app)
    # One station per Windows user (owner's PC, 2026-12-07: two ran at once and both logged into the camera while one
    # flashed it): a second start brings the running window to the front and quits.
    from single_instance import SingleInstance

    one_station = SingleInstance(DATA)
    station_exit.at_the_lock(old_station)  # directly before the lock: what dies earlier is started once more
    TAKES_PLACE.clear()
    if not one_station.acquire(after=old_station):
        harness.mark('already-running')
        signal_and_go(x.startup_token)  # the launcher's start check: the station runs (the earlier one)
        if old_station and not one_station.answered:
            station_exit.tell(station_exit.NOT_RESTARTED)
        return 0
    # Crash reports in DATA/crash-reports, read by the developer on the pilot's PC (no button, no window).
    import crash_report

    crashes = crash_report.install(app, DATA / 'crash-reports', VERSION)
    # Every stall of the screen from 0.3 s with where it stood (gui_stall: the recorder + crash reports from 1 s).
    import gui_stall

    stall_watch = gui_stall.install(app, crashes)  # noqa: F841 - kept alive with its timer
    harness.mark('qgui-application-complete')
    harness.mark('protocol-runtimes-begin')
    m = MavlinkRuntime(auto_start=False)
    msp = MspRuntime()
    crsf = CrsfRuntime()
    msp_serial = MspSerialTransport(msp)
    crsf_serial = CrsfSerialTransport(crsf)
    harness.mark('protocol-runtimes-complete')
    if x.mavlink_self_test:
        code = run_mavlink_self_test(app, crashes, m, msp_serial, crsf_serial)
        main_thread_gc.close()
        if not m.stopped():
            end_process(code)  # its reader still opens the port: Qt would abort the check that passed
        return code
    set_window_icon(app, here)
    harness.mark('application-objects-begin')
    QQuickStyle.setStyle('Basic')
    e = QQmlApplicationEngine()

    # Settings files of a restored copy are put in place before anything reads them.
    apply_restored_settings(ACCOUNT_DATA, PERSONAL_DATA)
    rt = types.SimpleNamespace(
        DATA=DATA,
        app=app,
        x=x,
        here=here,
        e=e,
        harness=harness,
        m=m,
        msp=msp,
        crsf=crsf,
        msp_serial=msp_serial,
        crsf_serial=crsf_serial,
    )
    startup_objects.build(rt)
    startup_cameras.build(rt)
    startup_flight.build(rt)
    startup_context.expose(rt)
    harness.mark('qml-load-begin')
    e.load(QUrl.fromLocalFile(str(here / 'Main.qml')))
    harness.mark('qml-load-complete')
    shutdown = make_shutdown(rt)
    if not e.rootObjects():
        harness.mark('launch', 'error', {'reasonCode': 'qml-root-not-created'})
        shutdown()
        raise RuntimeError('QML root object failed to load')
    root = e.rootObjects()[0]
    restart_args = watch_restart(rt, app, say=root.sayRestart)

    def why_it_closes():
        return station_exit.reason(restart_args, rt.u, root, x.first_run_acceptance_smoke), bool(restart_args)

    last_words = station_exit.LastWords(app, harness, why_it_closes)
    app.aboutToQuit.connect(shutdown)
    front = {'root': root}
    connect_main_window(rt, app, here, root, front, one_station, qt_message)
    schedule_start(rt, x, harness, app, root)
    harness.mark('event-loop-begin')
    code = app.exec()
    crashes.finish()
    last_words.settle()
    main_thread_gc.close()  # what the watching threads looked at ends here, before the Qt application does
    destroy_qml(app, e)
    if x.startup_token in UNANSWERED:  # closed between two tries: it did start, the launcher must not take it for dead
        signal_and_go(x.startup_token, tries=6)
    root = None
    front['root'] = None
    e.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    del e
    if restart_args:
        # The lock of the data goes with this process, at once: nothing here writes beside the new station, which waits.
        station_exit.start_again(restart_args[0], harness)
        end_process(code)
    # The window is gone and everything is saved: a new start must not be turned away by what still ends here.
    one_station.release()
    if still_working(rt):
        # An update check or a camera search still in the network, the telemetry's reader or the sound output still
        # opening its device: everything is saved and shut down, so the process ends here (a search kept it for a minute and more behind the closed window until 2.1.54).
        end_process(code)
    return code


def fell_while_starting():
    """The packaged station shows an error in a window of its own and lives until somebody presses «OK»: the old station,
    still there, would wait for that. So a restart that has not come to the lock ends at once and is made once more."""
    try:
        log_startup()
    except OSError:  # the disk is full
        pass
    if TAKES_PLACE:
        end_process(1)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        fell_while_starting()
        raise
