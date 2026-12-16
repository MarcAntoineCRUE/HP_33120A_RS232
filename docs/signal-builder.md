# Signal builder

[← User guide](README.md) · [← Arbitrary waveforms](arbitrary.md) · Next: [System →](system.md)

![Signal builder](images/builder.png)

**Works offline, no code.** Build any waveform by dragging elements from a catalog onto a timeline, add effects, set
each block, and send the result to the instrument when connected.

## The pieces

* **Preview** (top): the waveform as it will be downloaded, recomputed live. The block selected in the timeline is
  highlighted.
* **Catalog** (left): 15 **signals** (sine, square, triangle, sawtooth, pulse / trapezoid, hold, ramp, exponential,
  staircase, gaussian, sinc, damped sine, chirp, noise, math formula) and 15 **effects** (gain, shift, fade, AM,
  decay, add tone, add noise, clip, quantize, smooth, invert, reverse, rectify, repeat, normalize). Search, then drag an
  element out, or double-click it.
* **Timeline** (centre): one period, as a row of blocks. Drop signals between blocks, drag a block to move it, drag a
  border to resize it. Del removes, Ctrl + ←/→ moves, right-click for more.
* **Effect chain**: effects are applied top to bottom, to the whole signal, or to a single block when dropped on it.
* **Properties** (right): the parameters of the selected block, edited in volts or in % of the output range.
* **Example** and **My models**: start from a ready-made example (burst, heartbeat, ringing, staircase, chirp, NTC
  liquid → air), or save your own as a named model and reload it later. **Undo / Redo** and **Clear all** are at the top.

## Output

![Ringing example](images/builder-ringing.png)

Below the editor, set the **waveform name**, **frequency**, **output range** (low / high level such as 0 V … 5 V, or
amplitude / offset) and **output load** (50 Ω or High-Z, sent with the waveform). The instrument limits are checked
before anything is sent.

* **File on this PC**: save the project (`.hpsig`), export the points to `.hpwf` / `.csv`, or open the result in the
  [waveform editor](arbitrary.md#waveform-editor).
* **Instrument**: store it in non-volatile memory, output it now, and **Send to instrument**. The points then appear in the
  [arbitrary catalog](arbitrary.md#catalog).
