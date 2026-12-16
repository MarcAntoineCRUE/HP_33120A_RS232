# Arbitrary waveforms

[← User guide](README.md) · [← Modulation](modulation.md) · Next: [Signal builder →](signal-builder.md)

Two pages work together: the **catalog** of what is stored in the instrument, and the **editor** to design new
waveforms.

## Catalog

![Arbitrary waveform catalog](images/arbitrary.png)

Lists the waveforms in the instrument: the five built-in ones (SINC, NEG_RAMP, EXP_RISE, EXP_FALL, CARDIAC), the
volatile memory and your own. The dot marks the one currently selected for output, and the line under the list shows how
many of the user slots are free (the 33120A keeps four).

* **Select and output** (or double-click) makes the waveform the active function.
* **Delete** removes a user waveform. Built-in waveforms cannot be deleted.
* **Refresh** re-reads the list.

## Waveform editor

![Waveform editor](images/editor.png)

**Works offline.** Design a waveform without any instrument, save it on the PC, load it later and send it when connected.

* **Draw freehand**: click and drag on the graph. One period is shown; the instrument repeats it at the chosen frequency.
* **Generator**: sine, square, triangle, and so on, with number of points, cycles, amplitude, offset and duty cycle.
  _Generate_ replaces what is drawn.
* **Transforms**: normalize, invert, reverse, smooth, resample.
* **Waveform settings**: name (8 characters max, as the instrument requires), frequency, amplitude (Vpp), offset, notes.
* **File on this PC**: open / save as `.hpwf`, with `.csv` for import / export.
* **Instrument**: _Send to instrument_ downloads the points to volatile memory. Tick _Store in non-volatile memory_ to
  keep it under its name, and _Output it now_ to switch the output to it. The download time at the current baud rate is
  shown above the graph (about 7 s for 1000 points at 9600 baud).

The [signal builder](signal-builder.md) can hand its result to this editor for freehand touch-ups.
