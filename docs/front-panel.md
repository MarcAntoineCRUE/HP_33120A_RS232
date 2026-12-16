# Front panel

[← User guide](README.md) · [← Getting started](getting-started.md) · Next: [Waveform →](waveform.md)

![Front panel page](images/front-panel.png)

The 33120A has no command to "press a key" and its display cannot be read back, so this page does not mirror the real
panel: it **re-implements it**. The same key and menu logic as the firmware runs on a mirror of the instrument
settings, and the matching SCPI commands are sent to the instrument.

## What you can do

* Click the keys, or **drag / scroll the knob** to edit the digit under the cursor.
* Use the PC keyboard: digits in _Enter Number_ mode, arrows, Enter, Esc (**Shift** + Esc = Cancel).
* Everything the real panel does: **Shift** and the shifted functions (AM, FM, FSK, Burst, Sweep, Arb List, Level,
  % Duty, Internal trigger, Store / Recall), number entry with units (MHz / kHz / Hz, mVpp / mVrms / dBm…), the
  `Shift Menu On/Off` menu tree (A–E, three levels), DC volts (hold **Offset** or a function key for 2 s).
* The display shows the texts of the User's Guide (`10.000,000 kHz`, `ENTER NUM`, `TOP OF MENU`, `ENTERED`,
  `FREQ LIMIT`…) and the annunciators (`Rmt`, `Trig`, `AM`, `FM`, `Arb`, `Shift`, `Num`, `ERROR`…).
* **Release to LOCAL** hands control back to the instrument.

When you leave the page after changing something, the other pages re-read the instrument so they all show the same
settings.
