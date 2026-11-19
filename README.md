# I²C microSD Expansion — CircuitPython Host Library

**SD-card storage for any CircuitPython board over just 2 wires (I²C).**

The I²C microSD Expansion module gives your CircuitPython board full FAT file
storage on a micro-SD card — create, append, list, and stream files — without
running a FAT stack, SPI driver, or level shifter on your host. The module
owns the card; your code speaks plain I²C.

The same board exposes three spare expansion pins (PA5, PB2, PB3) for digital
output and one ADC input, plus a module-side bit-bang engine that drives a
WS2812B strip or plays a timed token script with no host involvement at all.

## 1. What it does

| You want… | Without the module | With the module |
|---|---|---|
| Write a file | FAT library + SPI + 4+ pins + shifter | `microSDexp.open("log.csv", "a") → write() → close()` |
| Read a file | Same, plus RAM for buffers | `microSDexp.open("data.bin", "r") → read()` |
| List a directory | FAT directory parsing | `microSDexp.list_dir("/")` returns entries |
| Check card info | Mount volume, read CSD | `microSDexp.card_info()` returns capacity + FAT type |
| Long filenames | LFN support adds code size | Works out of the box (259 char paths) |
| Drive a WS2812B strip | LED library + PIO/RMT + extra pins | `microSDexp.show_neopixels(pin, grb, count)` |
| Toggle or pulse a spare pin | One more GPIO + a timer | `microSDexp.set_pin_mode(pin, 0)` / `write_pin(pin, v)` |

One file is open at a time (by design). `close()` waits until the data is
actually committed to the card — no surprises on power-off.

## 2. Quick start

```python
import board, busio
from i2c_microsd_module import I2CmicroSD

# ESP32-S3 Super Mini: IO1=SCL, IO2=SDA (RP2040: GP1/GP0)
i2c = busio.I2C(board.IO1, board.IO2, frequency=400000)
microSDexp = I2CmicroSD(i2c, scl_hz=400000)

if not microSDexp.begin():
    raise SystemExit("microSD expansion not found")

# Write a file
f = microSDexp.open("HELLO.TXT", "w")
f.write(b"HELLO-WORLD")
f.close()

# Read it back
r = microSDexp.open("HELLO.TXT", "r")
print(r.read(32))  # b'HELLO-WORLD'
r.close()
```

The module answers at I²C address `0x6E` by default. Use
`I2CmicroSD(i2c, address=..., scl_hz=...)` to set a different address or
clock (100 kHz / 400 kHz / 1 MHz).

**Module firmware:** the file API needs v18.5.x or newer; the pin and
bit-bang API (`set_pin_mode`, `write_pin`, `bitbang_*`, `show_neopixels`)
needs **v18.5.2**, and sending only the buffered frame bytes (so a cleared
workspace really goes dark) needs **v18.8.0**. `microSDexp.version()` reports
what the module is running.

## 3. Install

1. Copy `i2c_microsd_module/` into `lib/` on your `CIRCUITPY` drive.
2. `adafruit_bus_device` is built into CircuitPython >= 6.3 — if your board
   lacks `lib/adafruit_bus_device/`, add it from the official bundle.
3. Save your sketch as `code.py` (or `*.py`).

On a Linux/RPi host with Blinka, install the same library from PyPI:

```sh
pip install i2c-microsd-expansion-circuitpython
```


**Bundle** (for library authors / a single zip):

```sh
pip install circuitpython-build-tools==1.21.0
python -c "import circuitpython_build_tools.build as b; b.library('.', 'bundles', 'adafruit_')"
```

Produces `bundles/i2c_microsd_module-py-v<tag>.zip` — the version in the file
name comes from the git tag, so tag the release before building. Copy the
`lib/i2c_microsd_module/` inside onto the `CIRCUITPY` drive.

## 4. Wiring

Connect your board to the module with just 4 wires:

| Board | module |
|---|---|
| SDA | SDA |
| SCL | SCL |
| GND | GND |
| 3.3 V or 5 V | Power (one only, never both) |

- **No external level shifter** — the module handles 3.3 V / 5 V logic.
- **Pull-ups:** 3.3k fitted on module (disable via underside trace cut if host supplies its own); 3.3k chosen over 4.7k for FM+ (1 MHz) I2C. — use your host/MCU internal pull-ups.
- **Power: 5 V *or* 3.3 V, pick one** — never tie both to the same bus.
- **Expansion pins:** PA5 (also the ADC input), PB2, PB3 — digital out via
  `write_pin()`, or a WS2812B data line via `show_neopixels()`. They are
  3.3 V logic; a 5 V strip needs a level shifter on its DIN.

### ESP32-S3 Super Mini (validated)

| Wire | ESP32-S3 Super Mini | module |
|---|---|---|
| SDA | IO2 (`board.IO2`) | SDA |
| SCL | IO1 (`board.IO1`) | SCL |
| GND | GND | GND |
| Power | 3V3 (or 5 V — choose one) | Power (one only) |

## 5. API reference

### `I2CmicroSD(i2c, address=0x6E, scl_hz=400000, ...)`

Create a module instance. `i2c` is a `busio.I2C` bus you create and own.
`address` is the I²C address (default `0x6E`). `scl_hz` feeds timeout scaling.

```python
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
```

Or use the convenience builder:

```python
microSDexp = I2CmicroSD.from_bus(i2c, address=0x6E)
```

### `begin()`

Probe the module on the I²C bus. Returns `True` when the module responds.

```python
if not microSDexp.begin():
    raise SystemExit("microSD expansion not found")
```

### `open(path, mode)`

Open a file. Mode is `"r"` (read), `"w"` (write/create), or `"a"` (append).
Returns `MicroSDExpFile` or `None`.

```python
f = microSDexp.open("data.log", "w")
f.write(b"sensor reading\n")
f.close()

r = microSDexp.open("data.log", "r")
print(r.read(64))
r.close()
```

### `MicroSDExpFile.write(data)` / `read(n)`

Read or write bytes to the open file. Writes are flow-paced automatically.

```python
f.write(b"hello world")
data = r.read(128)
```

### `MicroSDExpFile.sync()` / `close()`

`sync()` waits until all written bytes are committed to the card.
`close()` closes the file (and syncs if writing).

### `exists(path)` / `file_size(path)` / `is_directory(path)`

Query the card without opening a file.

```python
if microSDexp.exists("data.bin"):
    sz = microSDexp.file_size("data.bin")
    if not microSDexp.is_directory("data.bin"):
        # it's a file
```

### `mkdir(path)` / `rmdir(path)` / `remove(path)`

Create directories, remove empty directories, or delete files.

```python
microSDexp.mkdir("logs")
microSDexp.remove("temp.tmp")
```

### `list_dir(path, max_entries=64)`

List a directory. Returns a list of `DirEntry` (name, size, is_dir).

```python
entries = microSDexp.list_dir("/", max_entries=32)
for e in entries:
    kind = "D" if e.is_dir else "F"
    print(f"{kind} {e.name} {e.size}")
```

### `version()` / `temperature_k()` / `adc_pa5()` / `card_info()`

Read module status and card information. Both `temperature_k()` and
`adc_pa5()` return `0xFFFF` on any failure (bus error, short read, or an
unavailable ADC channel); check for it before using the value.

```python
ver = microSDexp.version()           # version string, e.g. "18.8.19"
temp = microSDexp.temperature_k()    # whole kelvin; 0xFFFF on error
adc  = microSDexp.adc_pa5()          # raw ADC; 0xFFFF on error/unavailable

info = microSDexp.card_info()        # mounted, FAT type, sectors, free clusters
```

`CardInfo` carries `mounted`, `fat_type`, `card_type`, `sector_count`,
`free_clusters`, `cluster_count` and `sck_hz` — the card clock the module
negotiated, which is one of the three things that set throughput (see §7).

### `set_pin_mode(pin, mode)` / `write_pin(pin, value)`

Control one of the module's expansion pins: `protocol.MICROSDEXP_PIN_PA5`,
`MICROSDEXP_PIN_PB2` or `MICROSDEXP_PIN_PB3`. Mode `0` is digital output; other mode
values are forwarded to the module unchanged. The mode takes effect immediately,
but **persisting** it to the module's EEPROM is explicit-only — change modes as
much as you like and call :ref:`save_pin_mode <save_pin_mode>` once when you are
final. The module never writes EEPROM on a mode change, so dev-loop churn does
not wear it. An out-of-range mode is rejected.

```python
from i2c_microsd_module import protocol

microSDexp.set_pin_mode(protocol.MICROSDEXP_PIN_PB2, 0)
microSDexp.write_pin(protocol.MICROSDEXP_PIN_PB2, 1)
```

### `save_pin_mode()` {#save_pin_mode}

Persist the currently configured expansion-pin modes and the I²C address to the
module's EEPROM so they survive a reset or power loss. Sends `CMD_SAVEEEPROM`
(`0x1A`, STOP only, no payload); each mode already took effect in RAM via
`set_pin_mode`, so this is the one moment the config sticks. It is **explicit
only** — nothing auto-persists on a mode change, so a redundant call (nothing
changed since the last save) is harmless. When you are certain the pin modes and
address are final, call `save_pin_mode()` once at teardown:

```python
microSDexp.set_pin_mode(protocol.MICROSDEXP_PIN_PB2, 0)
microSDexp.write_pin(protocol.MICROSDEXP_PIN_PB2, 1)
...
microSDexp.save_pin_mode()   # config is final: write it to EEPROM
```

### `show_neopixels(pin, grb, pixel_count=None)`

Drive a WS2812B strip from one expansion pin. `grb` holds raw GRB bytes —
three per pixel, green first — and the module bit-bangs them out with timing
derived from its measured clock.

```python
import time
from i2c_microsd_module import protocol

frame = bytearray(8 * 3)
frame[1] = 40                      # first pixel: a little red

microSDexp.set_pin_mode(protocol.MICROSDEXP_PIN_PA5, 0)   # required: digital output
microSDexp.bitbang_clear()                            # drop any longer earlier frame
microSDexp.show_neopixels(protocol.MICROSDEXP_PIN_PA5, frame, 8)
time.sleep(0.003)                                 # frame is clocked out after the ACK
```

Three things the library cannot do for you:

1. the pin must already be a digital output;
2. `bitbang_clear()` before a shorter frame — the module sends every buffered
   byte, so a stale longer frame would light extra pixels;
3. no I2C traffic until the frame is on the wire (~30 µs/pixel plus the latch
   reset), or a following command can split the frame and the tail pixels keep
   their old colour.

Frame limit: the module workspace is 256 bytes, so a frame is at most
255 bytes (85 pixels). `show_neopixels()` rejects anything larger with
`MicroSDExpError.INVALID` without touching the bus. See
`examples/neopixel_blit.py`.

### `bitbang_set_mode(pin)` / `bitbang_buffer(offset, data, length=None)` / `bitbang_execute(profile)` / `bitbang_clear()`

The engine underneath `show_neopixels`, for custom use. `bitbang_buffer()`
splits long payloads into `config.BITBANG_MAX`-sized workspace writes
(120 bytes: command + 3-byte header + payload must fit one transaction).
Profiles: `protocol.MICROSDEXP_BITBANG_PROFILE_NEOPIXEL` (0x01) and
`MICROSDEXP_BITBANG_PROFILE_SCRIPT` (0x02) — the script profile plays a token
program on the module (SET_HIGH, SET_LOW, DELAY_US, DELAY_MS, LOOP_GOTO) with
interrupts masked. See `examples/bitbang_script.py`.

```python
import time
from i2c_microsd_module import protocol

blink = bytes([0x01, 0x04, 200,   # SET_HIGH, DELAY_MS 200
               0x02, 0x04, 200,   # SET_LOW,  DELAY_MS 200
               0x05, 0x00, 5])    # LOOP_GOTO target 0, five passes

microSDexp.bitbang_set_mode(protocol.MICROSDEXP_PIN_PA5)
microSDexp.bitbang_buffer(0, blink)
microSDexp.bitbang_execute(protocol.MICROSDEXP_BITBANG_PROFILE_SCRIPT)
time.sleep(2.1)                   # the module is playing it: keep the bus quiet
```

### `set_clock_time(...)` / `reboot()` / `format(mode)`

Set the module clock, reboot the microSDexp, or format the card (destructive).

### `last_error` / `sticky_error` / `clear_error()` / `file_open`

Check the last error code or whether a file is currently open.

```python
if microSDexp.last_error != 0:
    # handle error
if microSDexp.file_open:
    microSDexp.close()
if microSDexp.sticky_error != 0: ...   # fault since clear_error()
microSDexp.clear_error()              # start a fresh error window
```

`last_error` is the result of the *most recent* call and may be overwritten by
internal calls (for example, a `list_dir()` drain). Use `sticky_error` for the
first failure since `clear_error()` when you need an error that internal traffic
cannot hide. `version()` returns `""` with `INVALID` when the banner cannot be
parsed in the available data.

### `diagnostics()`

Returns a one-page health report (module, firmware/protocol version, card,
filesystem, capacity and free space, I²C address/clock, communication verdict)
for troubleshooting. Safe before `begin()` (`n/a` for unreadable fields); does
not change `last_error`.

```python
print(microSDexp.diagnostics())
```

```text
I2C microSD Expansion
---------------------
Module detected:   yes
Firmware version:  18.8.23
Protocol version:  2
SD card detected:  yes
Filesystem:        FAT32
Capacity:          3810.0 MiB / 3.72 GiB
Free space:        3801.9 MiB / 3.71 GiB
I2C address:       0x6E
I2C speed:         400 kHz (configured)
Communication:     OK
```

## 6. Examples

| Example | What it demonstrates |
|---|---|
| `basic_readwrite.py` | 64 KB round-trip with CRC verification |
| `append_and_list.py` | Append writes, directory listing, queries |
| `simpletest.py` | module probe, version, card info, temperature |
| `neopixel_blit.py` | WS2812B strip over the bit-bang engine |
| `bitbang_script.py` | Token scripts for timed pin edges |
| `sweep_s3.py` | Performance sweep at 100k / 400k / 1 MHz |
| `exhaustive_s3.py` | Full command table test |
| `abrupt_s3.py` | Survive mid-write power loss |

Each example is a standalone `code.py` candidate — copy it to `CIRCUITPY`.

## 7. Performance (measured)

### Module side - the negotiated card SPI clock decides



Ten cards, 2008-2023, 241 MiB - 119 GiB, one 20-test run each, 256 KB at 1 MHz,

byte-compared on read-back (`bench-test-20261116-*`):



| Negotiated card SPI | Cards | Write / read (KB/s) |

|---|---|---|

| **10 MHz** | 8 of 10 (FAT16/SD2 and FAT32/SDHC, 241 MiB - 119 GiB) | **30.4 - 33.2 / 30.4 - 30.7** |

| **1 MHz** | 2 of 10 (both FAT16/SD2, 1876 MiB) | **17.8 - 17.9 / 18.3** |



| Card | Made | FS / class | Capacity | Card SPI | Write / read |

|---|---|---|---|---|---|

| SU256 | 10/2008 | FAT16 / SD2 | 241 MiB | 10 MHz | 30.9 / 30.7 |

| SU01G | 5/2009 | FAT16 / SD2 | 968 MiB | 10 MHz | 32.9 / 30.7 |

| SD02G | 10/2010 | FAT16 / SD2 | 1876 MiB | **1 MHz** | 17.9 / 18.3 |

| SD02G | 10/2010 | FAT16 / SD2 | 1876 MiB | **1 MHz** | 17.8 / 18.3 |

| SU02G | 1/2011 | FAT16 / SD2 | 1886 MiB | 10 MHz | 33.0 / 30.6 |

| (no product string) | 9/2020 | FAT32 / SDHC | 3810 MiB | 10 MHz | 33.2 / 30.7 |

| SD16G | 4/2022 | FAT32 / SDHC | 7454 MiB | 10 MHz | 33.1 / 30.4 |

| SD16G | 3/2023 | FAT32 / SDHC | 15270 MiB | 10 MHz | 33.2 / 30.7 |

| SR128 | 7/2020 | FAT32 / SDHC | 121942 MiB | 10 MHz | 32.7 / 30.5 |

| SD16G | 3/2021 | FAT32 / SDHC | 29818 MiB | 10 MHz | 33.1 / 30.7 |



- Capacity and FAT type are not the axis; the negotiated card SPI clock is.

- Card-side failures are the card's: FORMAT failed on 4 of 10 cards (card error

  or test-budget timeout) while every other test passed on every mounted card.

- The runner now probes the fastest write pacing first and applies it, so the

  throughput tests below report the best mode for the card.
- The runner now probes the fastest write pacing first and applies it, so the
throughput tests report the best mode for the card. Measured: 256 KB write on
the 15270 MiB SD16G card rose from 33.2 to **43.1 KB/s** (+30 %) with read
unchanged at 30.7, flat from 512 KB to 3 MB.



### CircuitPython host (ESP32-S3 Super Mini)

64 KB round-trip, module firmware 18.7.6, FAT16/SD2 card that negotiated a
1 MHz card SPI, `examples/sweep_s3.py` — pattern `(i*7+3)&0xFF`,
CRC32 `D660AF09`, 0 mismatches at every speed:

| I2C | Write | Read |
|---|---|---|
| 100 kHz | 5.8 KB/s | 7.0 KB/s |
| 400 kHz | 11.2 KB/s | 13.2 KB/s |
| 1 MHz | 13.4 KB/s | 16.0 KB/s |

Raw drain (no CRC work inside the loop) is 7.1 / 14.8 / 18.3 KB/s; a pure
tile-write loop reaches 6.2 / 12.4 / 15.2 KB/s.

**Read this together with the card table:** on that card the module itself
tops out at 17.8 / 18.3 KB/s, and the CircuitPython host reaches 13.4 / 16.0
KB/s at 1 MHz — the interpreter, one Python transaction per chunk, is the
limit. On a 10 MHz-SPI card the module reaches ~33 KB/s, so a CircuitPython
host at ~16 KB/s becomes further behind: the host, not the card, decides.
Only a compiled host reaches the card's ceiling.

Full method, artifact names and JSON field map: `docs/metrics.md`.

## 8. Error codes

| Code | Meaning |
|---|---|
| 0 `OK` | No error |
| 1 `NO_MODULE` | module not responding |
| 2 `NO_FILE` | No file open |
| 3 `OPEN_FAIL` | Open rejected |
| 4 `CARD_ERR` | Card/filesystem error |
| 5 `QUEUE_FULL` | module queue full |
| 6 `INVALID` | Bad argument |
| 7 `OVERFLOW` | module buffers full |
| 8 `TIMEOUT` | Operation timed out |

## Blocking behavior (important)

Most high-level methods are **synchronous**: they poll the module's STATUS
frame in a `delay()` loop until the operation completes or a timeout expires.
They do not sleep the whole time (the I²C bus stays responsive at the protocol
level), but your sketch/application **is blocked** for the duration. Plan for
this with watchdogs, real-time loops, cooperative schedulers and ESP32 tasks.

Timeouts scale up on slow buses (`base × 100000 / I2C_Hz`, floor `base`, 2× below
50 kHz) and are **capped at 120 s** by the host. The ESP32 gateway's `cardinfo`
shows the configured bus clock.

| Method | Typical wait | Worst case |
|---|---|---|
| `begin()` | ~1.5 s | 10 mount attempts × 150 ms + STATUS probes |
| `read_status()` | one I²C transaction | no loop |
| `wait_for_op_complete()` | 15 s | 120 s cap |
| `wait_for_committed()` | 30 s | 120 s cap |
| `open_write()` / `open_read()` | one op wait | up to 6 × (close-flush barrier + op wait + 200 ms) — potentially minutes |
| `open_append()` | none | local state only |
| `write()` | ~0.8 s per 64 B block (flow poll) | 400 attempts × 2 ms per block; append adds one op wait per chunk |
| `read()` | until bytes arrive | 30 s, up to 120 s cap |
| `sync()` | until bytes commit | 30 s, up to 120 s cap |
| `close()` | sync + one op wait | ~45 s typical, up to two capped waits |
| `format()` | destructive, long | base 300 s but capped to 120 s per wait |
| `mkdir/rmdir/remove/exists/is_directory/file_size/version/firmware_banner/card_info/list_dir` | one op wait | 15 s, up to 120 s cap |
| `bitbang_*()` / `show_neopixels()` / `save_pin_mode()` | one I²C transaction | module-side execution is not awaited |
| `diagnostics()` | a few STATUS reads | no wait loops |

Feed any hardware watchdog around `format()` and the open/write/sync/close
group. If you cannot afford to block, use the non-blocking API below (no feature flag needed).

## Checked queries (return semantics)

`exists()` / `file_size()` / `is_directory()` return a value even when the I²C
command fails, so `False` / `0` can mean either "no such file" or "communication
error". Use the checked variants when that distinction matters — they return
`(ok, value)`:

```python
ok, present = microSDexp.exists_checked("A.TXT")
ok, size = microSDexp.file_size_checked("A.TXT")
ok, isdir = microSDexp.is_directory_checked("DIR")
```

`ok` is `False` on I²C/card/path error; inspect `last_error` then. `last_ok` is
a shorthand for `last_error == MicroSDExpError.OK`. The original methods are
unchanged and remain convenient when a failed query can simply mean "no".

## Non-blocking API

If your application cannot block, the submit/poll API performs no sleeps:

```python
from i2c_microsd_module import I2CmicroSD, AsyncOp, ASYNC_BUSY, ASYNC_OK

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
microSDexp.begin()

op = AsyncOp()
microSDexp.begin_open_write("ASYNC.TXT", op)
while microSDexp.poll_op(op) == ASYNC_BUSY:
    pass                      # do other work here

sent = 0
while sent < len(data):
    sent += microSDexp.write_now(data[sent:])  # 0 = try again next pass

target = microSDexp.committed_bytes()
while microSDexp.committed_bytes() < target:
    pass

op = AsyncOp()
microSDexp.begin_close(op)
while microSDexp.poll_op(op) == ASYNC_BUSY:
    pass
```

`begin_open_write`, `begin_open_read`, `begin_close`, `begin_format` and
`begin_query` submit a command and return immediately. `poll_op()` performs one
STATUS read (`ASYNC_BUSY`, `ASYNC_OK`, or a module error code). `write_now()`
and `read_now()` move only what fits right now — zero/empty means "try again",
not failure. `committed_bytes()` reports the commit counter. Only one async
operation may be pending at a time.

No compile-time flag is needed (unlike the Arduino port); the blocking methods
remain available and unchanged. See `nonblocking_write.py`.

## 9. Documentation

Full API documentation is published at https://i2c-microsd-expansion-circuitpython.readthedocs.io/ and can be built locally with Sphinx from docs/.

---

## 9. License

MIT. Not affiliated with the SD Association.
