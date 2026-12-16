# Waveform

[← User guide](README.md) · [← Front panel](front-panel.md) · Next: [Modulation →](modulation.md)

![Waveform page](images/waveform.png)

The standard output setup, in one place.

* **Function**: sine, square, triangle, ramp, noise, DC or arbitrary.
* **Frequency**: up to 15 MHz, with units.
* **Amplitude** in Vpp, Vrms or dBm, **DC offset**, **output load** (50 Ω or High-Z) and **duty cycle** (square wave).
* **Sync output** on / off.
* A **live preview** draws the signal as you edit, using the instrument limits.

Press **Apply** to send everything in one `APPLy` command, so no intermediate state can break the offset / amplitude
limits. Tick **Apply changes automatically** to send every change as you make it. **Read from instrument** refreshes the
page from the real settings.

The hint under the parameters recalls the limits: amplitude 50 mVpp – 10 Vpp into 50 Ω (double into high impedance),
and |offset| + Vpp/2 must stay within 5 V (50 Ω).
