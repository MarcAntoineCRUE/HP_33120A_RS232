# HP 33120A Controller

A desktop GUI (PySide6 / Qt 6.12) that controls an **HP / Agilent 33120A** function generator over
**RS-232**, through a USB-to-serial adapter (tested with the **ATEN UC232A**; any adapter that appears as a `COMx` port works: FTDI, CH340, CP210x, …). The COM port is driven directly
(no VISA installation needed); NI-VISA can be used instead when it is installed.
The interface is available in English and French (switch live from _View → Language_), with
dark and light themes.

<p align="center">
  <a href="docs/README.md"><img src="docs/images/front-panel.png" alt="HP 33120A Controller: the virtual front panel" width="860"></a>
</p>

<p align="center"><em>The virtual front panel, shown here on the built-in simulator. <a href="docs/README.md">Take the tour of every page →</a></em></p>

## 1. Prerequisites

| Item                 | Notes                                                                                                                                |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| Python ≥ 3.12        | Development only (tested with 3.15). End users get the compiled installer                                                            |
| ATEN UC232A driver   | Windows 10/11 usually installs it automatically (Windows Update). Otherwise from aten.com. The adapter then appears as a `COMx` port |
| NI-VISA runtime      | **Optional.** Only for the _NI-VISA_ interface. The default _Direct serial_ interface needs nothing                                  |
| **Null-modem cable** | The 33120A is a DTE, like the PC. Use an HP 34398A or an equivalent DB-9 F/F null-modem cable with DTR/DSR wired                     |

On the instrument: **Menu → E: I/O MENU → 2: INTERFACE = RS-232**, then **3: BAUD RATE** and
**4: PARITY**. Factory settings are 9600 baud, None/8 bits. Language must be SCPI.

## 2. Installation

```powershell
.\setup_venv.ps1          # creates .venv and installs requirements-dev.txt
```

Or manually:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## 3. Running

```powershell
.\run.bat                       # no console window
.\.venv\Scripts\python.exe main.py
```

In VS Code, use the **HP 33120A Controller** launch configuration (F5).

1. **Interface**: _Direct serial_ (default, nothing to install), _NI-VISA_ (if installed) or _Simulation_ (no hardware).
2. **Port**: USB-to-serial adapters are marked with ★. You can also type a port name (`COM3`) or, with NI-VISA, a resource (`ASRL3::INSTR`).
3. **⚙**: serial settings. The defaults match the 33120A: 9600 baud, 8N, 2 stop bits, DTR/DSR.
4. **Connect**: the app sends `SYST:REM`, `*CLS` and `*IDN?`, then reads the full instrument state.

If the instrument does not answer, try flow control _None_ (many cheap adapters do not wire DTR/DSR), check baud rate and parity, and watch the
**SCPI terminal** page, which logs every line sent (→) and received (←).

## 4. Features (first bricks)

| Page            | Functions                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Front panel     | **The 33120A front panel, key for key**: display with annunciators, knob, the 18 keys with their shifted functions and number entry, the A–E menu tree (see below). Same key sequences as in the User's Guide                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| Waveform        | Sine, square, triangle, ramp, noise, DC, arbitrary. Frequency, amplitude (Vpp/Vrms/dBm), offset, 50 Ω / High-Z load, duty cycle, sync. Live preview and optional auto-apply                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Modulation      | AM, FM, FSK, burst, sweep. Trigger source and software trigger (`*TRG`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Arbitrary       | Waveform catalog, select and output, delete user waveforms                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Signal builder  | **Works offline, no code.** Drag configurable elements from a catalog: 15 signal blocks (sine, square, triangle, sawtooth, pulse/trapezoid, hold, ramp, exponential, staircase, gaussian, sinc, damped sine, chirp, noise, math formula) placed on a timeline, and 15 effects (gain, shift, fade, AM, decay, add tone, add noise, clip, quantize, smooth, invert, reverse, rectify, repeat, normalize) applied to the whole signal or to one block. Output range as low / high level (e.g. 0 V … 5 V) or amplitude / offset, output load (50 Ω / High-Z, sent with the waveform), block levels edited in volts or in % of the range, instrument limits checked before sending. Live preview, undo/redo, examples, `.hpsig` projects, export to `.hpwf`/`.csv`, open in the editor or send to the instrument |
| Waveform editor | **Works offline.** Design an arbitrary waveform (generators, freehand drawing, normalize / invert / reverse / smooth / resample), save it on the PC (`.hpwf`, or `.csv` for export / import), load it later, and send it to the instrument when connected (volatile memory, optionally stored under a name)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| System          | `*IDN?`, SCPI version, reset, self-test, beep, remote/local, error queue, front panel display/text, save/recall states 1–3 and the power-down state                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| SCPI terminal   | Raw commands with history (↑/↓), autocompletion and a log you can save                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |

Every decimal field accepts both `,` and `.` (main keyboard or numeric keypad), whatever the Windows regional settings.

**Help → Guided tour** (F1) walks through the whole application: it dims the window, spotlights one area at a time
(connection bar, each page, menus) and explains it. The card can be dragged if it hides something. It works without an
instrument (pick the _Simulation_ interface).

After every action the app reads `SYST:ERR?` and reports instrument errors in the status bar,
the terminal and the System page.

### The front panel page

The instrument has no command to "press a key" and its display cannot be read back, so the page does not
mirror the real panel: it **re-implements it**. `core/frontpanel.py` runs the same key / menu logic as the
firmware (Shift, Enter Number with units, knob and arrow digit editing, `Shift Menu On/Off` with the three menu
levels, Store / Recall, Arb List, Single / Internal trigger, DC volts, error and `Rmt` / `Trig` / `Ext` ... annunciators)
on a mirror of the instrument settings, and sends the matching SCPI commands. Display texts and messages come from
the User's Guide (`15.000,000 MHz`, `ENTER NUM`, `TOP OF MENU`, `ENTERED`, `FREQ LIMIT` ...).

- Click the keys; drag the knob or use the mouse wheel on it. **Hold** _Offset_ or a function key for 2 s for DC volts
  (as on the instrument); **hold** _Shift_ for 1.5 s (or use the button under the panel) to give the keyboard back to the
  real front panel (`LOCAL`).
- PC keyboard: digits / `.` / `-` while _Enter Number_ is active, arrows, Enter, Backspace, Esc (= _Shift Cancel_).
- The instrument is locked in remote mode while you use the panel, like with any program.

Not reproduced, because the instrument itself only allows them from its own keys, or because they are risky remotely:
`F: CAL MENU`; the menu items that cannot be changed over the remote interface (`POWER ON`, `HPIB ADDR`, `INTERFACE`,
`BAUD RATE`, `PARITY`) are displayed read-only; in `C: EDIT MENU` only `DELETE` works (use the _Waveform editor_ page to
create waveforms). `COMMA` only changes this display.

## Screenshots and user guide

One page per screen, with pictures, in [docs/](docs/README.md):
[Getting started](docs/getting-started.md) ·
[Front panel](docs/front-panel.md) ·
[Waveform](docs/waveform.md) ·
[Modulation](docs/modulation.md) ·
[Arbitrary waveforms](docs/arbitrary.md) ·
[Signal builder](docs/signal-builder.md) ·
[System](docs/system.md) ·
[SCPI terminal](docs/terminal.md)

<table>
  <tr>
    <td align="center"><a href="docs/signal-builder.md"><img src="docs/images/builder.png" width="260" alt="Signal builder"></a><br><sub>Signal builder</sub></td>
    <td align="center"><a href="docs/arbitrary.md"><img src="docs/images/editor.png" width="260" alt="Waveform editor"></a><br><sub>Waveform editor</sub></td>
    <td align="center"><a href="docs/waveform.md"><img src="docs/images/waveform.png" width="260" alt="Waveform"></a><br><sub>Waveform</sub></td>
  </tr>
</table>

The pictures are generated by `tools/capture_screenshots.py` (simulator, no instrument needed).

## 5. Architecture

```
main.py                     entry point
hp33120a/
  app.py                    QApplication bootstrap
  core/                     no GUI code except controller.py: usable from scripts and tests
    transport.py            direct serial (pyserial) + NI-VISA transports, port discovery, settings
    instrument.py           HP33120A driver: one method per SCPI feature, enums, limits
    simulator.py            in-memory 33120A (used by "Simulation" and the tests)
    frontpanel.py           virtual front panel: key / menu state machine, display content (no GUI)
    waveform.py             arbitrary waveform model, generators, save / load (no GUI, no instrument)
    composer.py             signal builder model: element catalog, timeline, effects, formula sandbox, .hpsig files
    controller.py           QThread worker: FIFO job queue, signals to the GUI
  gui/
    main_window.py          window, navigation, menus, status bar
    connection.py           connection bar + serial settings dialog
    faceplate.py            painted front panel: 14-segment display, knob, keys (mouse / keyboard input)
    widgets.py              UnitSpinBox, ChoiceChips, TrCombo, StatusLed, WaveformPreview
    builder_widgets.py      signal builder: catalog, timeline, effect chain, properties panel (drag and drop)
    tour.py                 Help > Guided tour: spotlight overlay + the list of steps (STEPS)
    theme.py                dark / light palettes + stylesheet
    settings.py             persisted preferences (QSettings) + window placement (window.json)
    window_state.py         window position, size and screen, saved as JSON and restored at start
    pages/                  one file per page (BasePage subclass)
  i18n/
    translator.py           live translation, tr("key")
    locales/en.json, fr.json
tools/                      capture_screenshots.py: regenerates docs/images
docs/                       user guide (one page per screen) and its screenshots
tests/                      pytest: driver, simulator, translations, offscreen GUI
```

Every instrument call runs on **one worker thread**. RS-232 at 9600 baud is slow, so the GUI never
freezes and commands never interleave.

### Using the driver from a script

```python
from hp33120a.core.instrument import HP33120A, Shape
from hp33120a.core.transport import SerialSettings, SerialTransport

dev = HP33120A(SerialTransport("COM3", SerialSettings()))
# or, with NI-VISA: VisaTransport(Backend.NI_VISA, "ASRL3::INSTR", SerialSettings())
print(dev.initialize())                 # SYST:REM + *IDN?
dev.apply(Shape.SINE, 10e3, 2.0, 0.0)   # 10 kHz, 2 Vpp, 0 V offset
print(dev.read_errors())
dev.local(); dev.close()
```

### Adding a brick (a new feature page)

1. Add the SCPI methods to `HP33120A` in `core/instrument.py`. Add support to `simulator.py` if you
   want to test without hardware.
2. Create `gui/pages/my_feature.py` with a `BasePage` subclass. Set `title_key`, `subtitle_key`,
   `nav_key` and `icon`. Register texts with `self.bind(widget, "key")`, and talk to the instrument with
   `self.run(lambda dev: dev.my_method(...), on_success=...)`.
3. Add it to the tuple in `MainWindow._create_pages`.
   Optionally document it in the guided tour: add a `TourStep` to `STEPS` in `gui/tour.py` and the texts
   `tour.<key>.title` / `tour.<key>.text` (step 4 applies).
4. Add the translation keys to **both** `en.json` and `fr.json`. `tests/test_translations.py` fails
   if a key is missing.

## 6. Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## 7. Building the executable and the installer

```powershell
.\build.ps1                 # executable + installer
.\build.ps1 -Msi            # executable + installer + MSI package
.\build.ps1 -SkipInstaller  # executable only
.\build.ps1 -Clean          # full rebuild
```

Requirements on the build PC: the venv (`setup_venv.ps1` installs Nuitka), the Visual Studio C++
build tools (MSVC), and [Inno Setup 6](https://jrsoftware.org/isinfo.php).

| Step                                   | Result                                                                                                                                                                                                                        |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `packaging/make_icon.py`               | `build/app.ico` (multi-resolution)                                                                                                                                                                                            |
| Nuitka                                 | `build/main.dist/HP33120A.exe` + its DLLs: native C compiled with MSVC, link-time optimization, deployment mode, no asserts / docstrings / `site`, isolated, no console window. Only the Qt modules actually used are bundled |
| Inno Setup (`packaging/installer.iss`) | `dist/HP33120A_Controller_Setup_<version>.exe`                                                                                                                                                                                |

The installer:

- installs **per user** into `%LOCALAPPDATA%\Programs\HP 33120A Controller` (AppData), **without administrator rights**,
- creates a Start menu shortcut (desktop shortcut optional),
- is in English or French, and the application first starts in the installer's language,
- registers an uninstaller (Settings → Apps). It asks whether to also delete your personal data (see
  [Personal data](#personal-data-and-uninstall)); a silent uninstall (`/VERYSILENT`) keeps it unless
  `/REMOVEUSERDATA` is added.

### MSI package (managed deployment)

`.\build.ps1 -Msi` additionally builds `dist/HP33120A_Controller_<version>.msi` from
`packaging/installer.wxs` with [WiX v6](https://wixtoolset.org/) (pinned in `dotnet-tools.json`,
restored automatically; the only extra requirement is the .NET SDK 8+). Like the Inno Setup
installer, the MSI is **per user**: it installs into the same folder,
`%LOCALAPPDATA%\Programs\HP 33120A Controller`, without administrator rights, adds a Start menu
shortcut for the current user, and upgrades older MSI versions in place. It is English only and does
not pre-set the application language. Both installers use the same install folder, the same
preferences (registry) and the same data folder (`%APPDATA%`).

```powershell
msiexec /i HP33120A_Controller_<version>.msi /qn                       # silent install
msiexec /i HP33120A_Controller_<version>.msi INSTALLFOLDER="D:\HP" /qn # custom folder
msiexec /x HP33120A_Controller_<version>.msi /qn                       # silent uninstall
```

```powershell
msiexec /x HP33120A_Controller_<version>.msi REMOVEUSERDATA=1 /qn     # silent uninstall that also deletes the user data
```

The uninstall dialog offers the same choice as the Inno Setup uninstaller (see below); a silent uninstall keeps the data
unless `REMOVEUSERDATA=1` is given.

Don't install both the MSI and the Inno Setup installer on the same PC: they share the install folder and
the Start menu shortcut, but each keeps its own uninstall entry and doesn't know about the other. Uninstall
one before installing the other.

### Personal data and uninstall

The application writes two things outside its install folder, in the profile of the user who runs it:

| What                                                               | Where                                                                            |
| ------------------------------------------------------------------ | -------------------------------------------------------------------------------- |
| Preferences (language, theme, connection, serial settings)         | registry `HKEY_CURRENT_USER\Software\HP33120A-Controller`                        |
| Window position, size and screen; model library (`models\*.hpsig`) | `%APPDATA%\HP33120A-Controller\HP 33120A Controller\` (`window.json`, `models\`) |

Both uninstallers (Inno Setup `.exe` and MSI) show a prompt that offers to delete them: **kept by default**, so that
reinstalling or upgrading keeps your settings and models. An upgrade never deletes them. Only the data of the user running
the uninstall is touched, never other users' profiles.

The compiled application uses the _Direct serial_ interface by default, so the target PC needs no
Python, no VISA and no extra runtime. Only the USB adapter's driver is needed.
