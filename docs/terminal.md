# SCPI terminal

[← User guide](README.md) · [← System](system.md)

![SCPI terminal](images/terminal.png)

Send raw SCPI commands and watch everything the application exchanges with the instrument.

* Type a command and press Enter. Commands containing `?` wait for the response.
* **↑ / ↓** browse the history; the field also autocompletes known commands.
* The log shows every line **sent** (→, blue) and **received** (←, green), with optional timestamps.
  _Show all traffic_ includes what the other pages send, which makes the terminal the first place to look when the
  instrument does not answer as expected.
* **Clear** empties the log, **Save log…** writes it to a text file.
