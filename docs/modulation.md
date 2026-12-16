# Modulation

[← User guide](README.md) · [← Waveform](waveform.md) · Next: [Arbitrary waveforms →](arbitrary.md)

![Modulation page](images/modulation.png)

One tab per mode: **AM**, **FM**, **FSK**, **Burst** and **Sweep**. Only one mode can be active at a time; the badge
**Active mode** at the top shows which one (here AM, 80 % depth, 100 Hz sine).

1. Pick the tab and set the parameters (depth, deviation, hop frequency, burst count, start / stop frequency, spacing,
   sweep time, internal or external source…).
2. Tick **Enable this mode** and press **Apply**. Without the tick the parameters are stored but the mode stays off.
3. **Turn all off** switches modulation off, **Read from instrument** refreshes the page.

The **Trigger** card at the bottom selects the trigger source for burst and sweep (immediate, external or bus).
**Send trigger** (`*TRG`) only acts when the source is _Bus_.
