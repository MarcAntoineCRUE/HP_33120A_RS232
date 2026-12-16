# System

[← User guide](README.md) · [← Signal builder](signal-builder.md) · Next: [SCPI terminal →](terminal.md)

![System page](images/system.png)

* **Identification**: manufacturer, model, serial number, firmware and SCPI version (`*IDN?`, `SYST:VERS?`).
* **Actions**: reset (`*RST`, highlighted because it changes the output), clear status (`*CLS`), self-test, beep,
  remote mode and local mode (front panel).
* **Front panel display**: enable or disable the display, show your own message, clear it.
* **Stored states**: save, recall or delete states 1–3, and recall the power-down state.
* **Error queue**: every error the instrument raised since the last read. Errors are also reported in the status bar
  after each action.
