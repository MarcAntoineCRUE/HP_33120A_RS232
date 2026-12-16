"""Communication layer: serial transports, port discovery and logging wrapper.

Two ways to reach the instrument:
  * ``Backend.SERIAL``: direct COM port access through pyserial. Bundled in the
    application, no driver or VISA installation needed (default).
  * ``Backend.NI_VISA``: through PyVISA and NI-VISA, if NI-VISA is installed.

The HP 33120A RS-232 interface (manual, chapter 3):
  * 300 ... 9600 baud (factory: 9600)
  * None/8 data bits (factory), Even/7 or Odd/7
  * 1 start bit, 2 stop bits (fixed)
  * DTR/DSR hardware handshake
  * The instrument is a DTE: a null-modem cable is required (HP 34398A or equivalent)
  * ``SYST:REM`` must be sent before any other command.
"""

from __future__ import annotations

import logging
import re
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Callable, Protocol, cast

if TYPE_CHECKING:
    from pyvisa.resources import MessageBasedResource

log = logging.getLogger(__name__)

SIM_RESOURCE = "SIM::HP33120A::INSTR"

# Words in the port description / manufacturer / hardware id that identify a USB-to-serial
# adapter: the ATEN UC232A (Prolific PL2303) and the common FTDI, WCH CH340 and Silicon Labs CP210x chips.
ADAPTER_HINTS = (
    "aten",
    "uc232",
    "prolific",
    "pl2303",
    "ftdi",
    "ft232",
    "ft231",
    "ft2232",
    "ch340",
    "ch341",
    "wch",
    "cp210",
    "silicon lab",
    "cp21",
    "usb serial",
    "usb-serial",
    "usb to uart",
    "usb-to-serial",
    "usb to serial",
)


class Backend(StrEnum):
    SERIAL = "serial"
    NI_VISA = "ni"
    SIMULATION = "sim"


VISA_LIBRARY = {Backend.NI_VISA: "@ivi"}

BAUD_RATES = (300, 600, 1200, 2400, 4800, 9600)
# (parity, data bits) combinations supported by the 33120A
FRAME_FORMATS = (("none", 8), ("even", 7), ("odd", 7))
FLOW_CONTROLS = ("none", "dtr_dsr", "rts_cts", "xon_xoff")


@dataclass
class SerialSettings:
    """Serial port parameters. Defaults match the 33120A factory settings."""

    baud_rate: int = 9600
    parity: str = "none"
    data_bits: int = 8
    stop_bits: int = 2
    flow_control: str = "dtr_dsr"
    timeout_ms: int = 5000
    write_delay_ms: int = 50  # pause after each write, protects the slow RS-232 parser

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "SerialSettings":
        if not data:
            return cls()
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in known}
        try:
            return cls(**clean)
        except TypeError:
            return cls()


@dataclass(frozen=True)
class PortInfo:
    resource: str  # COM3 (direct serial) or ASRL3::INSTR (VISA)
    label: str  # human readable text shown in the GUI
    is_adapter: bool = False  # USB-to-serial adapter (any chipset)


class Transport(Protocol):
    """Minimal interface the driver needs. Implemented by VISA, the simulator and test fakes."""

    description: str

    def write(self, command: str, timeout_ms: int | None = None) -> None: ...

    def query(self, command: str, timeout_ms: int | None = None) -> str: ...

    def flush_input(self) -> None: ...

    def close(self) -> None: ...


# --------------------------------------------------------------------------- direct serial
class SerialTransport:
    """COM port opened directly with pyserial: no VISA library or extra driver needed."""

    def __init__(self, port: str, settings: SerialSettings):
        import serial

        self._settings = settings
        timeout_s = settings.timeout_ms / 1000.0
        # serial_for_url accepts "COM3" as well as test URLs such as "loop://"
        self._serial = serial.serial_for_url(
            port,
            baudrate=int(settings.baud_rate),
            bytesize=(
                serial.EIGHTBITS if int(settings.data_bits) == 8 else serial.SEVENBITS
            ),
            parity={
                "none": serial.PARITY_NONE,
                "even": serial.PARITY_EVEN,
                "odd": serial.PARITY_ODD,
            }[settings.parity],
            stopbits=(
                serial.STOPBITS_TWO
                if int(settings.stop_bits) == 2
                else serial.STOPBITS_ONE
            ),
            timeout=timeout_s,
            write_timeout=timeout_s,
            xonxoff=settings.flow_control == "xon_xoff",
            rtscts=settings.flow_control == "rts_cts",
            dsrdtr=settings.flow_control == "dtr_dsr",
        )
        if settings.flow_control != "dtr_dsr":
            self._serial.dtr = (
                True  # the 33120A only talks while its DSR input is asserted
            )
        self.description = f"{port} (pyserial)"

    @contextmanager
    def _with_timeout(self, timeout_ms: int | None):
        """Temporarily change the read / write timeouts (long operations)."""
        if timeout_ms is None:
            yield
            return
        saved = (self._serial.timeout, self._serial.write_timeout)
        self._serial.timeout = self._serial.write_timeout = timeout_ms / 1000.0
        try:
            yield
        finally:
            self._serial.timeout, self._serial.write_timeout = saved

    def _send(self, command: str) -> None:
        self._serial.write((command + "\n").encode("ascii", errors="replace"))
        self._serial.flush()

    def write(self, command: str, timeout_ms: int | None = None) -> None:
        with self._with_timeout(timeout_ms):
            self._send(command)
        if self._settings.write_delay_ms > 0:
            time.sleep(self._settings.write_delay_ms / 1000.0)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        with self._with_timeout(timeout_ms):
            self._send(command)
            data = self._serial.read_until(b"\n")
        if not data.endswith(b"\n"):
            waited = timeout_ms if timeout_ms is not None else self._settings.timeout_ms
            raise TimeoutError(f"No response to {command!r} within {waited} ms")
        return data.decode("ascii", errors="replace").strip()

    def flush_input(self) -> None:
        self._serial.reset_input_buffer()

    def close(self) -> None:
        self._serial.close()


# --------------------------------------------------------------------------- VISA
class VisaTransport:
    """Serial (ASRL) instrument opened through PyVISA and NI-VISA."""

    def __init__(self, backend: Backend, resource: str, settings: SerialSettings):
        import pyvisa
        from pyvisa import constants

        self._settings = settings
        self._rm = pyvisa.ResourceManager(VISA_LIBRARY[backend])
        try:
            inst = cast(
                "MessageBasedResource",
                self._rm.open_resource(
                    resource,
                    read_termination="\n",
                    write_termination="\n",
                    timeout=settings.timeout_ms,
                ),
            )
            if isinstance(inst, pyvisa.resources.SerialInstrument):
                inst.baud_rate = int(settings.baud_rate)
                inst.data_bits = int(settings.data_bits)
                inst.parity = {
                    "none": constants.Parity.none,
                    "even": constants.Parity.even,
                    "odd": constants.Parity.odd,
                }[settings.parity]
                inst.stop_bits = {
                    1: constants.StopBits.one,
                    2: constants.StopBits.two,
                }[int(settings.stop_bits)]
                flow = {
                    "none": constants.ControlFlow.none,
                    "dtr_dsr": constants.ControlFlow.dtr_dsr,
                    "rts_cts": constants.ControlFlow.rts_cts,
                    "xon_xoff": constants.ControlFlow.xon_xoff,
                }[settings.flow_control]
                try:
                    inst.flow_control = flow
                except (
                    Exception
                ) as exc:  # pylint: disable=broad-exception-caught  # some backends refuse some modes
                    log.warning(
                        "Flow control %s not supported: %s", settings.flow_control, exc
                    )
                inst.end_input = constants.SerialTermination.termination_char
        except Exception:
            self._rm.close()
            raise
        self._inst: MessageBasedResource = inst
        self.description = f"{resource} ({self._rm.visalib})"

    def write(self, command: str, timeout_ms: int | None = None) -> None:
        previous = self._inst.timeout
        if timeout_ms is not None:
            self._inst.timeout = timeout_ms
        try:
            self._inst.write(command)
        finally:
            if timeout_ms is not None:
                self._inst.timeout = previous
        if self._settings.write_delay_ms > 0:
            time.sleep(self._settings.write_delay_ms / 1000.0)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        previous = self._inst.timeout
        if timeout_ms is not None:
            self._inst.timeout = timeout_ms
        try:
            return self._inst.query(command).strip()
        finally:
            if timeout_ms is not None:
                self._inst.timeout = previous

    def flush_input(self) -> None:
        from pyvisa import constants

        try:
            self._inst.flush(constants.BufferOperation.discard_receive_buffer)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            log.debug("flush not supported: %s", exc)

    def close(self) -> None:
        try:
            self._inst.close()
        finally:
            self._rm.close()


class LoggingTransport:
    """Wraps another transport and reports every exchanged line to a callback."""

    def __init__(self, inner: Transport, callback: Callable[[str, str], None]):
        self._inner = inner
        self._callback = callback
        self.description = inner.description

    def write(self, command: str, timeout_ms: int | None = None) -> None:
        self._callback("tx", command)
        self._inner.write(command, timeout_ms)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        self._callback("tx", command)
        response = self._inner.query(command, timeout_ms)
        self._callback("rx", response)
        return response

    def flush_input(self) -> None:
        self._inner.flush_input()

    def close(self) -> None:
        self._inner.close()


# --------------------------------------------------------------------------- discovery
def check_backend(backend: Backend) -> tuple[bool, str]:
    """Return (available, details) for a backend, e.g. whether NI-VISA is installed."""
    if backend == Backend.SIMULATION:
        return True, "Built-in simulator"
    if backend == Backend.SERIAL:
        try:
            import serial

            return True, f"pyserial {serial.VERSION}"
        except ImportError as exc:
            return False, str(exc)
    try:
        import pyvisa

        rm = pyvisa.ResourceManager(VISA_LIBRARY[backend])
        details = str(rm.visalib)
        rm.close()
        return True, details
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return False, str(exc)


def _natural_key(text: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def is_usb_adapter(
    description: str | None, manufacturer: str | None, hwid: str | None, vid: int | None
) -> bool:
    """True when a COM port is a USB-to-serial adapter, whatever its chipset.

    A USB vendor id is the reliable sign (onboard COM1 and Bluetooth ports have none); the name
    hints cover drivers that hide it.
    """
    if vid is not None:
        return True
    text = f"{description or ''} {manufacturer or ''} {hwid or ''}".lower()
    return any(h in text for h in ADAPTER_HINTS)


def discover_ports(backend: Backend) -> list[PortInfo]:
    """List serial ports usable with the selected backend, USB adapters first."""
    if backend == Backend.SIMULATION:
        return [PortInfo(SIM_RESOURCE, "Simulated HP 33120A", False)]

    ports: dict[str, PortInfo] = {}

    # 1) Windows COM ports with their friendly names (pyserial)
    try:
        from serial.tools import list_ports

        for p in list_ports.comports():
            match = re.fullmatch(r"COM(\d+)", p.device, re.IGNORECASE)
            if backend == Backend.SERIAL:
                resource = p.device
            elif match:
                resource = f"ASRL{match.group(1)}::INSTR"
            else:
                resource = f"ASRL{p.device}::INSTR"
            is_adapter = is_usb_adapter(p.description, p.manufacturer, p.hwid, p.vid)
            description = p.description or ""
            if p.device not in description:
                description = f"{description} ({p.device})"
            ports[resource] = PortInfo(
                resource, f"{p.device} — {description}", is_adapter
            )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log.debug("pyserial port listing failed: %s", exc)

    # 2) Whatever the VISA library itself reports (aliases, ports pyserial missed)
    if backend not in VISA_LIBRARY:
        return sorted(
            ports.values(), key=lambda p: (not p.is_adapter, _natural_key(p.resource))
        )
    try:
        import pyvisa

        rm = pyvisa.ResourceManager(VISA_LIBRARY[backend])
        try:
            resources = rm.list_resources("ASRL?*::INSTR")
            for resource in resources:
                ports.setdefault(resource, PortInfo(resource, resource, False))
        finally:
            rm.close()
    except Exception as exc:  # pylint: disable=broad-exception-caught
        log.debug("VISA resource listing failed: %s", exc)

    return sorted(
        ports.values(), key=lambda p: (not p.is_adapter, _natural_key(p.resource))
    )


def open_transport(
    backend: Backend, resource: str, settings: SerialSettings
) -> Transport:
    if backend == Backend.SIMULATION:
        from .simulator import SimulatedTransport

        return SimulatedTransport()
    if backend == Backend.SERIAL:
        return SerialTransport(resource, settings)
    return VisaTransport(backend, resource, settings)
