"""Serial transports for read-only MSP polling and passive CRSF telemetry."""

import queue
import threading

import app_paths
from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot
from PySide6.QtSerialPort import QSerialPort, QSerialPortInfo
from msp_runtime import build_request


class BackgroundFeed:
    """Hands the bytes to the reader's ``feed`` in a thread of its own: parsing never runs on the GUI thread."""

    def __init__(self, feed, name):
        self._feed = feed
        self._name = name
        self._queue = queue.SimpleQueue()
        self._thread = None
        self._lock = threading.Lock()

    def put(self, data):
        self._queue.put(data)
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                self._thread.start()

    def _run(self):
        while True:
            try:
                data = self._queue.get(timeout=5)
            except queue.Empty:
                with self._lock:
                    if self._queue.empty():
                        self._thread = None
                        return
                continue
            try:
                self._feed(data)
            except Exception:
                pass


class SerialTelemetryTransport(QObject):
    changed = Signal()

    def __init__(self, runtime, settings_prefix, protocol, baud=115200, poll_commands=()):
        super().__init__()
        self.runtime = runtime
        self.protocol = protocol
        self.settings_prefix = settings_prefix
        settings = app_paths.settings()
        self._port_name = str(settings.value(f"{settings_prefix}/port", ""))
        self._baud = int(settings.value(f"{settings_prefix}/baud", baud))
        self._enabled = str(settings.value(f"{settings_prefix}/enabled", "false")).lower() not in ("0", "false")
        self._error = ""
        self._serial = QSerialPort(self)
        self._serial.readyRead.connect(self._read)
        self._parse = BackgroundFeed(runtime.feed, f"{protocol}-parse")
        self._serial.errorOccurred.connect(self._serial_error)
        self._poll_commands = poll_commands if callable(poll_commands) else tuple(poll_commands)
        self._poll_index = 0
        self._poll = QTimer(self)
        self._poll.setInterval(250)
        self._poll.timeout.connect(self._poll_once)
        if self._enabled and self._port_name:
            self.start()

    @Property(int, notify=changed)
    def baud(self):
        return self._baud

    @Property(bool, notify=changed)
    def enabled(self):
        return self._enabled

    @Property(bool, notify=changed)
    def running(self):
        return self._serial.isOpen()

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Property("QStringList", notify=changed)
    def ports(self):
        return [port.portName() for port in QSerialPortInfo.availablePorts()]

    @Slot(str, int, bool)
    def configure(self, port_name, baud, enabled):
        self.stop()
        self._port_name = port_name.strip()
        self._baud = max(1200, min(int(baud), 4000000))
        self._enabled = bool(enabled)
        settings = app_paths.settings()
        settings.setValue(f"{self.settings_prefix}/port", self._port_name)
        settings.setValue(f"{self.settings_prefix}/baud", self._baud)
        settings.setValue(f"{self.settings_prefix}/enabled", self._enabled)
        self._error = ""
        if self._enabled and self._port_name:
            self.start()
        self.changed.emit()

    @Slot(result=bool)
    def start(self):
        if self._serial.isOpen():
            return True
        if not self._port_name:
            self._error = f"{self.protocol}: serial port не вибрано"
            self.changed.emit()
            return False
        self._serial.setPortName(self._port_name)
        self._serial.setBaudRate(self._baud)
        if not self._serial.open(QSerialPort.ReadWrite if self._poll_commands else QSerialPort.ReadOnly):
            self._error = f"{self.protocol}: {self._serial.errorString()}"
            self.changed.emit()
            return False
        self._error = ""
        if self._poll_commands:
            self._stream_starts()
            self._poll.start()
        self.changed.emit()
        return True

    @Slot()
    def stop(self):
        self._poll.stop()
        if self._serial.isOpen():
            self._serial.close()
        self.changed.emit()

    def _read(self):
        data = bytes(self._serial.readAll())
        if data:
            self._parse.put(data)

    def _serial_error(self, error):
        if error != QSerialPort.NoError and self._serial.isOpen():
            self._error = f"{self.protocol}: {self._serial.errorString()}"
            self.changed.emit()

    def _stream_starts(self):
        pass

    def _poll_once(self):
        if not self._serial.isOpen() or not self._poll_commands:
            return
        schedule = self._poll_commands
        command = schedule() if callable(schedule) else schedule[self._poll_index % len(schedule)]
        self._poll_index += 1
        self._serial.write(build_request(command))


class MspSerialTransport(SerialTelemetryTransport):
    def __init__(self, runtime):
        super().__init__(runtime, "msp", "MSP", 115200, lambda: runtime.next_question())

    def _stream_starts(self):
        self.runtime.start_polling(same_controller=False)  # whatever is on this port now


class CrsfSerialTransport(SerialTelemetryTransport):
    def __init__(self, runtime):
        super().__init__(runtime, "crsf", "CRSF", 420000, ())
