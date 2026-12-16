"""Qt bridge: runs every instrument call on one worker thread.

RS-232 at 9600 baud is slow (a query takes tens of milliseconds, a self-test
several seconds). Every call goes through a FIFO queue processed by a single
QThread, so the GUI never freezes and commands never interleave.

Usage from the GUI::

    controller.submit(lambda dev: dev.set_frequency(1e3),
                      on_success=lambda _: print("done"),
                      description="Set frequency")
"""

from __future__ import annotations

import logging
import queue
from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal

from .instrument import HP33120A, IdnInfo, InstrumentErrorEntry
from .transport import Backend, LoggingTransport, SerialSettings, open_transport

log = logging.getLogger(__name__)

VI_ERROR_TMO = -1073807339


class NotConnectedError(RuntimeError):
    pass


@dataclass
class _Job:
    fn: Callable[..., Any]
    on_success: Callable[[Any], None] | None = None
    on_error: Callable[[Exception], None] | None = None
    description: str = ""
    check_errors: bool = True
    needs_device: bool = True


DTR_DSR_HINT = (
    "Hint: the 33120A needs the DTR/DSR lines. Many USB-to-serial adapters and cables do not wire "
    "them: try flow control 'None' (⚙), and check that the cable is a null-modem."
)


def describe_exception(exc: Exception) -> str:
    if getattr(exc, "error_code", None) == VI_ERROR_TMO or isinstance(
        exc, TimeoutError
    ):
        return f"Timeout — {exc}"
    return str(exc) or exc.__class__.__name__


class _WorkerThread(QThread):
    def __init__(self, execute: Callable[[_Job], None]):
        super().__init__()
        self.setObjectName("InstrumentWorker")
        self.jobs: queue.Queue[_Job | None] = queue.Queue()
        self._execute = execute

    def run(self) -> None:
        while True:
            job = self.jobs.get()
            if job is None:
                break
            self._execute(job)


class InstrumentController(QObject):
    """Owns the HP33120A driver (worker side) and exposes signals to the GUI."""

    STATE_DISCONNECTED = "disconnected"
    STATE_CONNECTING = "connecting"
    STATE_CONNECTED = "connected"

    connection_state_changed = Signal(str)
    identified = Signal(object)  # IdnInfo
    busy_changed = Signal(bool)
    traffic = Signal(str, str)  # kind (tx, rx, info, warning, error), text
    job_failed = Signal(str, str)  # description, message
    instrument_errors = Signal(list)  # list[InstrumentErrorEntry]
    _job_done = Signal(object, object, object, object)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._device: HP33120A | None = None  # touched only by the worker thread
        self._state = self.STATE_DISCONNECTED
        self._pending = 0
        self._job_done.connect(self._on_job_done)
        self._worker = _WorkerThread(self._execute)
        self._worker.start()

    # ------------------------------------------------------------------ properties
    @property
    def state(self) -> str:
        return self._state

    @property
    def is_connected(self) -> bool:
        return self._state == self.STATE_CONNECTED

    @property
    def is_busy(self) -> bool:
        return self._pending > 0

    # ------------------------------------------------------------------ public API
    def submit(
        self,
        fn: Callable[[HP33120A], Any],
        on_success: Callable[[Any], None] | None = None,
        description: str = "",
        check_errors: bool = True,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Queue ``fn(device)``. Callbacks run in the GUI thread."""
        if not self.is_connected:
            self.job_failed.emit(description, "Not connected")
            return
        self._enqueue(_Job(fn, on_success, on_error, description, check_errors, True))

    def connect_device(
        self, backend: Backend, resource: str, settings: SerialSettings
    ) -> None:
        if self._state != self.STATE_DISCONNECTED:
            return
        self._set_state(self.STATE_CONNECTING)
        self.traffic.emit(
            "info",
            f"Opening {resource} [{backend.value}] "
            f"{settings.baud_rate} baud, {settings.parity}/{settings.data_bits}, "
            f"{settings.stop_bits} stop, flow {settings.flow_control}",
        )

        def do_connect() -> IdnInfo:
            transport = LoggingTransport(
                open_transport(backend, resource, settings), self._emit_traffic
            )
            device = HP33120A(transport)
            try:
                idn = device.initialize()
            except Exception:
                transport.close()
                raise
            self._device = device
            return idn

        def on_failed(exc: Exception) -> None:
            self._on_connect_failed(exc)
            if backend == Backend.SERIAL and settings.flow_control == "dtr_dsr":
                self.traffic.emit("info", DTR_DSR_HINT)

        self._enqueue(
            _Job(
                do_connect,
                self._on_connected,
                on_failed,
                "Connect",
                check_errors=False,
                needs_device=False,
            )
        )

    def disconnect_device(self) -> None:
        if self._state == self.STATE_DISCONNECTED:
            return

        def do_disconnect() -> None:
            device, self._device = self._device, None
            if device is None:
                return
            try:
                device.local()
            except Exception as exc:  # pylint: disable=broad-exception-caught
                log.debug("SYST:LOC failed: %s", exc)
            finally:
                device.close()

        def done(*_args: object) -> None:
            self._set_state(self.STATE_DISCONNECTED)

        self._enqueue(
            _Job(
                do_disconnect,
                done,
                done,
                "Disconnect",
                check_errors=False,
                needs_device=False,
            )
        )

    def shutdown(self, timeout_ms: int = 4000) -> None:
        """Close the instrument and stop the worker (call on application exit)."""
        if self._state != self.STATE_DISCONNECTED:
            self.disconnect_device()
        self._worker.jobs.put(None)
        self._worker.wait(timeout_ms)

    # ------------------------------------------------------------------ internals
    def _emit_traffic(self, kind: str, text: str) -> None:
        self.traffic.emit(kind, text)

    def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.connection_state_changed.emit(state)

    def _enqueue(self, job: _Job) -> None:
        self._pending += 1
        if self._pending == 1:
            self.busy_changed.emit(True)
        self._worker.jobs.put(job)

    def _execute(self, job: _Job) -> None:
        """Runs in the worker thread."""
        result: Any = None
        error: Exception | None = None
        errors: list[InstrumentErrorEntry] = []
        try:
            if job.needs_device:
                if self._device is None:
                    raise NotConnectedError("Not connected")
                result = job.fn(self._device)
            else:
                result = job.fn()
        except Exception as exc:  # pylint: disable=broad-exception-caught
            log.debug("Job %r failed", job.description, exc_info=True)
            error = exc
        if job.check_errors and self._device is not None:
            try:
                errors = self._device.read_errors()
            except Exception as exc:  # pylint: disable=broad-exception-caught
                error = error or exc
        self._job_done.emit(job, result, error, errors)

    def _on_job_done(
        self,
        job: _Job,
        result: Any,
        error: Exception | None,
        errors: list[InstrumentErrorEntry],
    ) -> None:
        """Runs in the GUI thread."""
        self._pending -= 1
        if self._pending == 0:
            self.busy_changed.emit(False)
        if errors:
            for entry in errors:
                self.traffic.emit("warning", f"Instrument error {entry}")
            self.instrument_errors.emit(errors)
        if error is not None:
            message = describe_exception(error)
            self.traffic.emit("error", f"{job.description or 'Command'}: {message}")
            self.job_failed.emit(job.description, message)
            if job.on_error:
                job.on_error(error)
        elif job.on_success:
            job.on_success(result)

    def _on_connected(self, idn: IdnInfo) -> None:
        self._set_state(self.STATE_CONNECTED)
        if not idn.is_33120a:
            self.traffic.emit("warning", f"Unexpected instrument: {idn.raw}")
        self.identified.emit(idn)

    def _on_connect_failed(self, _exc: Exception) -> None:
        self._set_state(self.STATE_DISCONNECTED)
