# ATtiny3224 I2C SD Bridge — CircuitPython Host Library

CircuitPython host library for the **ATtiny3224 I2C SD Card Bridge**.

**Requires bridge firmware >= 18.7.6 (protocol rev 2 initial release `0.1.0`).**

Port of the 100%-verified Arduino `Wire` library (`I2C_SD_Bridge_Lib`
`v0.1.28`): same async op model, same 52/52 `afulltest`, same CRC32
`D660AF09` 64 KB vector — now expressed with
[`adafruit_bus_device.I2CDevice`](https://github.com/adafruit/Adafruit_CircuitPython_BusDevice)
over `busio.I2C`.

## Install

On a CircuitPython board (`CIRCUITPY` drive), copy `i2c_sd_bridge/` into
`lib/` (or install from PyPI later) plus `adafruit_bus_device/` (usually
already built into CircuitPython >= 6.3).

```python
import board, busio
from i2c_sd_bridge import I2CSDBridge

i2c = busio.I2C(board.GP1, board.GP0)   # device1; sketch owns the bus
bridge = I2CSDBridge(i2c, scl_hz=400000)
bridge.begin()

f = bridge.open("hello.MD", "w")
f.write(b"HELLO-WORLD")
f.close()
```

## Examples

| file | what it proves |
|---|---|
| `examples/simpletest.py` | `STATUS` rev probe, `version()`, `card_info()`, `temperature_k()` |
| `examples/basic_readwrite.py` | 64 KB round-trip, pattern `(i*7+3)&0xFF`, CRC32 `D660AF09` |
| `examples/append_and_list.py` | `list_dir`, append (`0x04`), `file_size` / `exists` / `is_directory` |

Run `examples/basic_readwrite.py` as `code.py` for the end-to-end PASS.

## API

File-style on a command layer (mirror of the C++ header):

* `I2CSDBridge(i2c_device, scl_hz, poll_ms, flow_poll_ms)` — sketch owns
  `busio.I2C`; `from_bus(i2c, address)` builds the `I2CDevice` for you.
* `begin()` — STATUS probe + `0x6A–0x6F` scan. Sketch owns pins.
* `open(path, "r"|"w"|"a") -> BridgeFile | None` — append uses legacy
  `0x04` (atomic 64 B chunks); context-manager ready.
* `BridgeFile.write/read/sync/close`
* `file_size(path)`, `exists(path)`, `is_directory(path)`, `list_dir(path)`
  (v18.7.6 `0x08` stream), `mkdir`, `rmdir`, `remove`
* `version()`, `temperature_k()`, `adc_pa5()`, `card_info()`,
  `set_clock_time(y,m,d,h,mi,s)`, `reboot()`, `format(mode)` (explicit
  only — guards live in sketch/UI)
* `last_error` — normalized `BridgeError` (`OK / NO_BRIDGE / NO_FILE /
  OPEN_FAIL / CARD_ERR / QUEUE_FULL / INVALID / OVERFLOW / TIMEOUT`).
  **No `print()` anywhere in the library** — output is sketch-owned,
  matching the Arduino zero-`Serial` rule.

Timeouts scale as `base * 100000 / scl_hz` (never below `base`, `>=2x`
below 50 kHz Sm, cap 120 s). Writes are flow-paced on `STATUS.rxFree`;
reads drain `STATUS.txAvail` (128 B cap). Single-file bridge: one open
file at a time (same as the C++ `gActiveFile`).

## Wiring

* Bridge on `0x6E` (default), `3.3 V` to the SD side, host↔bridge direct
  (bridge PCB shifts — **no external shifter**).
* `SCL/SDA` per board (see `examples/`), pull-ups `2.4k–4.7k` to host supply.
* Speeds driven by `busio.I2C` frequency: `Sm 100 kHz` / `Fm 400 kHz` /
  `Fm+ 1 MHz`. The `scl_hz` argument only feeds timeout scaling.

## Firmware compatibility

ATtiny3224 @ 10 MHz, `FIRMWARE_VERSION 18.7.6+`, `DEDICATED_SPI`, 3.3 V
native SD, FAT16/FAT32 + LFN 259, 128 B blocks, 5 MHz SPI ceiling.

## License

MIT (`LICENSE`).
