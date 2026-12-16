# Getting started

[← User guide](README.md) · Next: [Front panel →](front-panel.md)

![Connection bar and navigation](images/front-panel.png)

## The window

- **Connection bar** (top): interface, port, serial settings (⚙), Connect / Disconnect button and the instrument
  identity once connected.
- **Navigation** (left): one entry per page. Pages that work offline (the [signal builder](signal-builder.md) and the
  [waveform editor](arbitrary.md#waveform-editor)) stay usable without a connection; on the other pages the controls are disabled until you connect.
- **Status bar** (bottom): the result of the last action. After every action the app reads `SYST:ERR?`, so an error
  raised by the instrument appears here, in the [terminal](terminal.md) and in the [System](system.md) page.

## Connecting

1. **Interface**
   - _Direct serial_ (default): talks to the COM port, nothing to install.
   - _NI-VISA_: only if the NI-VISA runtime is installed.
   - _Simulation_: a built-in 33120A, no hardware needed. Ideal to explore the application or to design waveforms.
2. **Port**: USB-to-serial adapters (ATEN UC232A, FTDI, CH340, CP210x, …) are marked with ★. You can also type a port name (`COM3`) or, with NI-VISA, a
   resource (`ASRL3::INSTR`). The ↻ button rescans.
3. **⚙ Serial settings**: the defaults match the instrument (9600 baud, 8N, 2 stop bits, DTR/DSR flow control).
4. **Connect**: the app sends `SYST:REM`, `*CLS` and `*IDN?`, then reads the whole instrument state into every page.

![Serial settings dialog](images/serial-settings.png)

If the instrument does not answer: check baud rate and parity on the instrument (**Menu → E: I/O MENU → 2: INTERFACE =
RS-232**), try flow control _None_ (many adapters do not wire DTR/DSR), make sure you use a **null-modem** cable, and watch the [SCPI terminal](terminal.md),
which logs every line sent (→) and received (←).

## Guided tour

**Help → Guided tour** (F1) dims the window and spotlights one area at a time: the connection bar, each page, the menus.
The explanation card can be dragged if it hides something. It works without an instrument.

![Guided tour](images/guided-tour.png)

## Dark / light, English / French

**View → Theme** and **View → Language** switch instantly, no restart. The choice is remembered.

![Light theme, French interface](images/builder-light-fr.png)

## Good to know

- Every decimal field accepts both `,` and `.` (main keyboard or numeric keypad), whatever the Windows regional settings.
- The instrument is slow (RS-232 at 9600 baud). Every call runs on a single worker thread, so the window never freezes
  and commands never interleave; a progress bar shows when the instrument is busy.
- **File → Exit** asks before discarding an unsaved waveform or signal.
