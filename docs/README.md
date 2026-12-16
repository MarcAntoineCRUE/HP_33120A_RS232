# HP 33120A Controller — user guide

A tour of the application, one page per screen. Every picture was taken from the real window running on the built-in
simulator, so you can follow along without an instrument (pick the **Simulation** interface).

[← Back to the project README](../README.md)

| Page | What it is for |
| --- | --- |
| [Getting started](getting-started.md) | Connect to the instrument, serial settings, guided tour, themes and languages |
| [Front panel](front-panel.md) | The 33120A faceplate, key for key |
| [Waveform](waveform.md) | Function, frequency, amplitude, offset, load |
| [Modulation](modulation.md) | AM, FM, FSK, burst, sweep and triggering |
| [Arbitrary waveforms](arbitrary.md) | Catalog of the waveforms stored in the instrument, and the waveform editor |
| [Signal builder](signal-builder.md) | Build a waveform from blocks and effects, no code |
| [System](system.md) | Identification, reset, self-test, display, stored states, error queue |
| [SCPI terminal](terminal.md) | Raw commands and a traffic log |

<p align="center">
  <a href="front-panel.md"><img src="images/front-panel.png" width="31%" alt="Front panel"></a>
  <a href="signal-builder.md"><img src="images/builder.png" width="31%" alt="Signal builder"></a>
  <a href="terminal.md"><img src="images/terminal.png" width="31%" alt="SCPI terminal"></a>
</p>

The pictures are regenerated with `tools/capture_screenshots.py` (see [Regenerating the screenshots](#regenerating-the-screenshots)).

## Regenerating the screenshots

```powershell
.\.venv\Scripts\python.exe tools\capture_screenshots.py
```

The script opens the real window against the simulator, with throw-away settings and a throw-away model library (your
registry preferences and your saved models are neither used nor modified), walks through every page and writes the PNG
files to `docs/images/`. Re-run it after a visual change so the guide stays current.
