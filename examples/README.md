# Examples

Every file here is a complete, standalone CircuitPython program. Copy one to
your `CIRCUITPY` drive as `code.py`, reset the board, and watch the serial
console. The commented source is meant to be read: each example explains not
just what it calls, but why, and which mistake it is avoiding.

## Before you start

1. Copy the `i2c_microsd_module/` folder into `lib/` on `CIRCUITPY`.
2. Wire the module: **SDA → SDA, SCL → SCL, GND → GND, 3.3 V or 5 V → power**
   (one supply only, never both).
3. Open a serial console (Mu, `mpremote`, or `screen`) at 115200 baud.
4. If your board does not define `board.SCL` / `board.SDA`, edit the two pin
   names at the top of the example — nothing else needs to change.

## Suggested order

| # | Example | What it teaches |
|---|---|---|
| 1 | `quickstart.py` | The whole file life cycle: open, write, close, read |
| 2 | `simpletest.py` | How to tell whether the module and card are healthy |
| 3 | `one_shot_files.py` | `write_text()` / `append_text()` for one-call logging |
| 4 | `basic_readwrite.py` | Streaming 64 KB and verifying it with CRC32 |
| 5 | `append_and_list.py` | Append handles, directory listing, quick queries |
| 6 | `set_clock.py` | Correct FAT timestamps for the files you create |
| 7 | `config_save_load.py` | Checked queries and a crash-safe settings update |
| 8 | `diagnostics.py` | The one-page report to attach to a support request |
| 9 | `nonblocking_write.py` | Writing without ever blocking your main loop |
| 10 | `sensor_ring_logger.py` | 500 Hz logging through a RAM ring buffer |
| 11 | `abrupt_recovery.py` | What happens when the host stops mid-transfer |
| 12 | `neopixel_blit.py` | A WS2812B strip driven by the module |
| 13 | `bitbang_script.py` | Timed pin edges produced by the module itself |
| 14 | `pwm_fade.py` | PWM dimming from a spare expansion pin |
| 15 | `threshold_bitbang_alert.py` | A sensor threshold triggers a local alarm |
| 16 | `dual_module_mirror.py` | Two modules on one bus, with failover |
| 17 | `sweep.py` | What your wiring sustains at 100 kHz / 400 kHz / 1 MHz |
| 18 | `exhaustive.py` | The full command-table acceptance test |
| 19 | `Webi2cmicroSD.py` | A Wi-Fi file browser: listing, upload, download, delete, JSON API |
| 20 | `three_ways.py` | Direct file API, `I2CmicroSDVfs` facade, and raw sectors via `I2CSDBlockDev` |
| 21 | `seek_and_tell.py` | `open_read_write()`, `seek()`, `tell()`, `position()`, `file_size64()` and the storage-mode check |

## Which file API should I use?

* **One small file, or a row per event** — `write_text()`, `append_text()`,
  `append_file()`. One call, already committed and closed.
* **A stream of data** — `open()` + `write()` + `close()`, as in
  `basic_readwrite.py`. Faster because the file stays open.
* **A main loop that must not block** — the submit/poll API in
  `nonblocking_write.py`, optionally behind a ring buffer as in
  `sensor_ring_logger.py`.
* **VFS-style calls over the same driver** — `I2CmicroSDVfs` in
  `three_ways.py`, which also shows raw 512-byte sector access with
  `I2CSDBlockDev` and how capability byte 21 reports the active mode.

`three_ways.py` switches to raw mode only when the capability bits advertise
it and keeps raw writes disabled by default (`ALLOW_RAW_WRITE = False`). While
raw mode is active the module file API is disabled (`WRONG_MODE`) and the host
owns the card; only one side owns the filesystem at a time. Raw mode persists
in module EEPROM across power cycles. The example mounts no host filesystem,
so it restores file mode in a `finally` block; if you mount a host filesystem
on `I2CSDBlockDev`, unmount and sync it before calling `set_block_mode(0)`.

## The web browser example

`Webi2cmicroSD.py` starts an HTTP server on port 80 and serves the card: a file
table, an upload box, downloads with `Content-Length`, and a JSON API under
`/api/*`. It needs `wifi` and `socketpool`, so it runs on the Wi-Fi builds
(ESP32, Pico W); it does **not** use `adafruit_httpserver` — the server is
written on `socketpool` so the example has no extra library to copy. Set your
SSID and password in the file, or put `WEB_SD_SSID` and `WEB_SD_PASSWORD` in
`settings.toml`. The console prints the address to browse to.

This is a demonstration, not a product: it has no authentication, so anyone on
the network can read, upload and delete card files. Run it only on a network you
control, and do not ship it as-is.

## Notes

* The examples create their own scratch files and most remove them again; the
  card is not touched in any other way.
* `exhaustive.py` is the exception: its FORMAT step is destructive and is
  skipped unless you set `WIPE_CARD = True` in the file.
* Nothing in these examples depends on a particular board, module revision or
  firmware version. If a result looks wrong, run `diagnostics.py` first — the
  banner it prints identifies the module better than any version number.

---

**Where to buy:** the assembled [I²C microSD Expansion Module](https://www.tindie.com/products/uniquediscoveries/i2c-microsd-expansion-module/) is available from Unique Discoveries on Tindie.
