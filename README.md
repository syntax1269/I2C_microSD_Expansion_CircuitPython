# I²C microSD Expansion — CircuitPython Library

**Add FAT16, FAT32 and exFAT file storage to any CircuitPython board with just two wires.**

The [I²C microSD Expansion](https://github.com/syntax1269/I2C-microSD-Expansion) module owns
the SD card and the FAT16/FAT32/exFAT filesystem. Your CircuitPython code talks to it over I²C:
open a file, write bytes, read them back, list directories — with no FAT/exFAT stack, SD
driver, or level shifter in your code. The module also exposes spare expansion pins
and a bit-bang engine that can drive WS2812B strips or run timed pin scripts
on its own.

This is the **CircuitPython port**. The same API and the same `microSDexp`
instance name are available in the
[Arduino](https://github.com/syntax1269/I2C-microSD-Expansion_Arduino)
and [Qwiic Python](https://github.com/syntax1269/I2C_microSD_Expansion_Qwiic_Py)
ports. The [MicroPython](https://github.com/syntax1269/I2C_microSD_Expansion_MicroPython),
[ESP-IDF](https://github.com/syntax1269/I2C_microSD_Expansion_ESP-IDF) and
[Zephyr](https://github.com/syntax1269/I2C_microSD_Expansion_Zephyr) and
[ESPHome](https://github.com/syntax1269/I2C-microSD-Expansion_ESPHome) ports
expose the same wire protocol.

**Where to buy:** the assembled [I²C microSD Expansion Module](https://www.tindie.com/products/uniquediscoveries/i2c-microsd-expansion-module/) is available from Unique Discoveries on Tindie.

---

## Why use this module?

| Task | Without the module | With the module |
|---|---|---|
| Write a log | FAT/exFAT library + SPI + 4+ pins + shifter | `microSDexp.open("log.csv", "a")` → `write()` → `close()` |
| Read a file | Same, plus RAM for buffers | `microSDexp.open("data.bin", "r")` → `read()` |
| List a directory | FAT/exFAT directory parsing | `microSDexp.list_dir("/")` |
| Check card health | Mount volume, parse CSD | `microSDexp.card_info()` |
| Long filenames | LFN code size | Works out of the box (259-char paths) |
| WS2812B strip | LED library + PIO/RMT + pins | `microSDexp.show_neopixels(pin, grb, count)` |

One file can be open per module at a time. `close()` and `sync()` are a
committed-data barrier: they return after the module reports the bytes written
to the card, so a clean restart sees them. They are **not** a power-failure
transaction guarantee — the card may still be finishing internal flash work, and
a cut during a directory or FAT metadata update can damage the filesystem and
may require filesystem repair or a reformat. Use
the staged, checksummed pattern in `config_save_load.py` for settings that must
survive an unclean cut.

---

## Requirements

- A CircuitPython board with an I²C bus (`busio.I2C`).
- An I²C microSD Expansion module with a microSD card (FAT16, FAT32 or exFAT). The module can format an unformatted or unknown card in place — no PC needed.
- `microSDexp.version()` at startup confirms the module is answering.

---

## Install

1. Copy the `i2c_microsd_module/` folder into `lib/` on your `CIRCUITPY` drive.
2. `adafruit_bus_device` ships with CircuitPython 6.3 and newer. If your board
   lacks `lib/adafruit_bus_device/`, add it from the official CircuitPython
   library bundle.
3. Save your program as `code.py` (or any `*.py`) on `CIRCUITPY`.

On a Linux/RPi host with Blinka, the same library installs from PyPI:

```sh
pip install i2c-microsd-expansion-circuitpython
```

For packaging a single zip, `pyproject.toml` and `requirements.txt` are included
so the module can be built with `circuitpython-build-tools`.

---

## Wiring

| Board | Module |
|---|---|
| SDA | SDA |
| SCL | SCL |
| GND | GND |
| 3.3 V **or** 5 V | Power (one only, never both) |

- SDA/SCL are translated and accept 3.3 V / 5 V bus logic — no external level
  shifter on the I²C bus.
- 3.3 kΩ pull-ups are fitted on the module; remove them via the underside trace
  cut if your host supplies its own.
- Power from 5 V *or* 3.3 V, never both. Expansion pins are direct 3.3 V MCU
  pins, are **not 5 V tolerant**, and have an absolute maximum of VDD + 0.3 V
  (3.6 V with the 3.3 V rail); a 5 V LED strip needs a level shifter on DIN.

See [docs/wiring.md](https://github.com/syntax1269/I2C_microSD_Expansion_CircuitPython/blob/main/docs/wiring.md) for board-specific pin notes.

---

## Quick start

```python
import board
import busio
from i2c_microsd_module import I2CmicroSD

# Use the SCL/SDA pins for your board, e.g. board.IO1/board.IO2 on
# an ESP32-S3, or board.GP1/board.GP0 on RP2040.
i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
microSDexp = I2CmicroSD(i2c, address=0x6E)

if not microSDexp.begin():
    raise SystemExit("microSD expansion not found")

with microSDexp.open("HELLO.TXT", "w") as f:
    f.write(b"HELLO-WORLD")

with microSDexp.open("HELLO.TXT", "r") as f:
    print(f.read(32))        # b'HELLO-WORLD'
```

The default address is `0x6E`; bus speeds of 100 kHz, 400 kHz, and 1 MHz are
supported. The bus clock is the controller's, so the library never changes it:
it reads `i2c.frequency` for timeout scaling. Set the speed on `busio.I2C(...)`
once; every instance on that bus then scales from the same value. Pass
`scl_hz=` only when the bus cannot report its frequency or you deliberately
need to model a different rate.

`I2CmicroSD.from_bus(i2c, address=0x6E)` is a convenience builder.

---

## Using the library

### Files

For a single string or buffer, use the one-shot helpers — they open, write,
wait for commit and close for you:

```python
microSDexp.write_text("data.log", "a,b,c\n")      # create/truncate
microSDexp.append_text("log.csv", "1,2,3\n")      # per-chunk commit
microSDexp.append_file("raw.bin", bytes([1, 2, 3]))
```

Append durability is per chunk, not per call. Each 64 B chunk is sent as its
own APPEND operation and is committed on the module before the next one
starts, so append mode needs no `close()`. A call that spans several chunks is
**not transactional**: if the bus, card or power fails part-way,
`append_file()` returns `False` and the chunks already committed stay in the
file. Treat the result as a committed prefix, not an all-or-nothing write. Keep one
record within one chunk, or add a length/checksum and validate on read (see
`config_save_load.py`).

For streaming, use the file object or the explicit API:

```python
# Write / append / read
with microSDexp.open("data.log", "w") as f:      # create/truncate
    f.write(b"a,b,c\n")
    f.sync()                                      # optional commit

with microSDexp.open("log.csv", "a") as f:        # append
    f.write(b"1,2,3\n")

with microSDexp.open("data.log", "r") as f:
    data = f.read(64)                             # short at EOF

# Explicit openers are also available
microSDexp.open_write("x.bin")
microSDexp.open_read("x.bin")
microSDexp.open_append("log.csv")

# Offset I/O: open_read() primes on the first read(), so seek() works first
microSDexp.open_read("data.log")
microSDexp.seek(128)                              # origin 0 = start only
print(microSDexp.tell(), microSDexp.position())
chunk = microSDexp.read(32)
microSDexp.close()

# Resume without truncating (same path restores the cursor)
microSDexp.open_read_write("data.log")
microSDexp.seek(microSDexp.file_size64("data.log"))
microSDexp.write(b"more")
microSDexp.close()
```

`write()` flow-paces automatically; `read()` returns `b""` at EOF. The file object
is a context manager, so `with` closes it (and commits writes) for you. An
append handle needs no `close()` — the module commits and closes each chunk.
The `MicroSDExpFile` instance exposes its owner as `f.microSDexp`.

### Three ways to use the card

**1. Direct file API** — the calls above and `quickstart.py`.

**2. VFS facade** — `I2CmicroSDVfs` wraps the same driver in VFS-style methods
and standard file handles. CircuitPython has no pluggable `vfs.mount()` API,
so call the methods directly:

```python
from i2c_microsd_module import I2CmicroSDVfs

vfs = I2CmicroSDVfs(microSDexp)
vfs.mount()
with vfs.open("/DATA.TXT", "w") as f:
    f.write("hello\n")
print(vfs.listdir("/"), vfs.stat("/DATA.TXT")[6])
vfs.umount()
```

It provides `mount()`, `umount()`, `open()`, `ilistdir()`, `listdir()`,
`stat()`, `statvfs()`, `mkdir()`, `remove()`, `rmdir()`, `sync()` and
`ioctl()`. It keeps the single-open-file rule, raises `OSError` on failure and
rejects calls while the module reports raw storage mode. `mkfs` and `rename`
raise `ENOTSUP`.

**3. Raw block mode** — see the [raw block mode guide](https://github.com/syntax1269/I2C-microSD-Expansion/blob/main/docs/raw-block-mode.md) for commands, persistence, recovery and warnings. Firmware with `RAW_READ_SECTOR (0x50)`,
`RAW_WRITE_SECTOR (0x51)` and `BLOCK_MODE (0x53)` can expose the card as
512-byte sectors instead of a filesystem. Read capability byte 21 first:
`0` is file mode, `1` is raw block mode. While raw mode is active, the
module's own file API is disabled (file calls fail with `WRONG_MODE`) and the
host owns the card: it may mount its own filesystem on `I2CSDBlockDev`. Only
one side owns the filesystem at a time; never use the module file API and a
host-mounted filesystem concurrently. `set_block_mode()` persists the choice
in module EEPROM, reboots the module and refreshes the capability cache. Switch
back to file mode only after the host filesystem is unmounted and synced, or
when no host filesystem was mounted. This snippet mounts no host filesystem,
so it restores file mode in a `finally` block:

```python
from i2c_microsd_module import I2CSDBlockDev

caps = microSDexp.capabilities()
print(caps.current_storage_mode)        # 0 = file, 1 = raw block
if microSDexp.set_block_mode(1):
    try:
        blocks = I2CSDBlockDev(microSDexp)
        buf = bytearray(512)
        blocks.readblocks(0, buf)
    finally:
        microSDexp.set_block_mode(0)    # no host filesystem mounted here
```

`I2CSDBlockDev` also provides `writeblocks()`, `ioctl()` (block count `4`,
block size `5`) and `sync()`. If you mount a host filesystem on `I2CSDBlockDev`,
unmount and sync it before `set_block_mode(0)`; never switch to file mode while
it is mounted. A program that keeps a host filesystem mounted should stay in
raw mode. Raw mode bypasses the module's filesystem; file calls are refused
with `WRONG_MODE` (11) until the module is back in file mode. See
`examples/three_ways.py`.

### Directories and queries

```python
microSDexp.mkdir("logs")
microSDexp.remove("old.tmp")
microSDexp.rmdir("empty")

if microSDexp.exists("data.bin"):
    size = microSDexp.file_size("data.bin")
    is_dir = microSDexp.is_directory("data.bin")

for entry in microSDexp.list_dir("/", max_entries=32):
    print("D" if entry.is_dir else "F", entry.name, entry.size)
```

### Card and module information

```python
print(microSDexp.version())             # full 3-line firmware banner
print(microSDexp.firmware_banner())     # same CMD_VERSION answer
print(microSDexp.module_clock_hz())     # measured CPU clock (0x1B), Hz
print(microSDexp.firmware_clock_hz())   # deprecated alias of module_clock_hz()
print(microSDexp.read_clock())          # (year, month, day, hour, minute, second)
print(microSDexp.pin_mode(5))           # PA5 mode 0..4, or 0xFF if absent
print(microSDexp.pin_modes())           # board pin names -> mode or None
print(microSDexp.volume_name())         # volume label, "" when unset
print(microSDexp.temperature_k())       # whole kelvin; 0xFFFF on error
print(microSDexp.adc_pa5())             # raw ADC; 0xFFFF on error/unavailable

info = microSDexp.card_info()
print(info.mounted, info.fat_type, info.sector_count, info.sck_hz)
```

`card_present()` returns `True` while a card is inserted — use it as a guard
before writing, or to drive your own logic. The module also NACKs card commands
while no card is inserted.

`card_info().fat_type` uses filesystem type values: `0` unmounted, `12`/`16`/`32` for
FAT12/16/32, `64` for exFAT. `sck_hz` is the negotiated card SPI clock — the best
predictor of throughput. `MICROSDEXP_FAT_*` constants are exported for
comparisons. `temperature_k()` returns whole kelvin (2-byte LE, rounded to integer K),
not an ADC count; subtract 273.15 for °C. Both `temperature_k()` and
`adc_pa5()` return `0xFFFF` on any failure — bus error, short read, or
unavailable ADC channel — so check for it.

### Expansion pins

The six-pin layout is the only supported layout. Read the valid modes from the
capability frame instead of assuming them from the logical pin ID:

| Pin | Logical ID | Valid modes | ADC read command |
|---|---|---|---|
| PA5 | `5` | all five modes | `adc_pa5()` / `adc_pin(PA5)` |
| PA6 | `2` | digital + analog input, no PWM | none |
| PA7 | `3` | digital + analog input, no PWM | none |
| PA0 | `0` | digital only | none |
| PA1 | `1` | digital + PWM | none |
| PA4 | `4` | all five modes | `adc_pin(PA4)` |

Modes are `0` digital output, `1` PWM output, `2` digital input, `3` input
with pull-up and `4` analog input. PA6 and PA7 accept analog input mode but
have no PWM and no ADC read command; the ADC read commands address PA5 and PA4
only. `PA6_SET_MODE` / `PA7_SET_MODE` are the commands for logical IDs `2` and
`3`.

```python
from i2c_microsd_module import protocol

caps = microSDexp.capabilities()
if caps is not None:
    print(caps.pin_names())       # ("PA5", "PA6", "PA7", "PA0", "PA1", "PA4")
    print(caps.pin_name(protocol.MICROSDEXP_PIN_PA6))   # "PA6"
    print(caps.pin_mode_mask(protocol.MICROSDEXP_PIN_PA6))

microSDexp.set_pin_mode(protocol.MICROSDEXP_PIN_PA5, 0)   # digital output
microSDexp.write_pin(protocol.MICROSDEXP_PIN_PA5, 1)      # level 1 = high

# PWM: select mode 1 on a pin that advertises PWM, then send duty 0..255
microSDexp.set_pin_mode(protocol.MICROSDEXP_PIN_PA5,
                        protocol.MICROSDEXP_PIN_MODE_PWM_OUTPUT)
microSDexp.pwm_write(protocol.MICROSDEXP_PIN_PA5, 128)     # ~50% duty
adc = microSDexp.adc_pa5()                                # PA5 ADC
```

`set_pin_mode()`, `pwm_write()` and `adc_pin()` check the pin's advertised mode
mask before any bus traffic and report `INVALID` for an absent pin or an
unsupported mode. If the module does not answer the capability command or
sends an invalid frame, the library uses scheme `0` and mask `0x1F` for every
slot: every pin accepts modes 0..4 locally, and the module remains the
authority. A zero-mask pre-extension frame with a pin count other than 3 or 6
reports every pin absent.

`protocol` defines all five mode constants:
`MICROSDEXP_PIN_MODE_DIGITAL_OUTPUT` (`0`), `MICROSDEXP_PIN_MODE_PWM_OUTPUT`
(`1`), `MICROSDEXP_PIN_MODE_DIGITAL_INPUT` (`2`),
`MICROSDEXP_PIN_MODE_INPUT_PULLUP` (`3`) and
`MICROSDEXP_PIN_MODE_ANALOG_INPUT` (`4`). `write_pin(..., 0)` = low, any
nonzero = high (or that duty in PWM mode); `format(0)` = automatic,
`format(1)` = force FAT rebuild, `format(2)` = force exFAT.

Pin modes apply in RAM only; persist them (and the I²C address) once when final:

```python
microSDexp.save_pin_mode()
```

### WS2812B and bit-bang scripts

```python
import time
from i2c_microsd_module import protocol

frame = bytearray(8 * 3)             # GRB, three bytes per pixel
frame[1] = 40                         # first pixel: a little red
microSDexp.set_pin_mode(protocol.MICROSDEXP_PIN_PA5, 0)   # mode 0 = digital output
microSDexp.bitbang_clear()
microSDexp.show_neopixels(protocol.MICROSDEXP_PIN_PA5, frame, 8)
time.sleep(0.003)                     # keep the bus quiet while it latches
```

The workspace is 256 bytes ⇒ at most 85 pixels. For custom timing, load a token
program with `bitbang_buffer()` and run it with
`bitbang_execute(protocol.MICROSDEXP_BITBANG_PROFILE_SCRIPT)`. Tokens are
`SET_HIGH`, `SET_LOW`, `DELAY_US`, `DELAY_MS`, and `LOOP_GOTO`; see the
[Bit-Bang Engine wiki](https://github.com/syntax1269/I2C_microSD_Expansion_CircuitPython/blob/main/wiki/Bit-Bang-Engine.md).

### Housekeeping and errors

```python
microSDexp.set_clock(2026, 11, 18, 12, 0, 0)   # software RTC date/time, see below
microSDexp.reboot()
microSDexp.format(0)                    # DESTRUCTIVE; 0 = auto, 1 = force FAT, 2 = force exFAT

if microSDexp.last_error != 0:
    ...
if microSDexp.file_open:
    microSDexp.close()
if microSDexp.sticky_error != 0: ...   # fault since clear_error()
microSDexp.clear_error()              # start a fresh error window
```

`last_error` is the result of the *most recent* call and may be overwritten by
internal calls (for example, a `list_dir()` drain). Use `sticky_error` for the
first failure since `clear_error()` when you need an error that internal traffic
cannot hide. `version()` returns `""` with `INVALID` when the banner response
is empty or incomplete; the getters (`module_clock_hz`, `pin_mode(s)`,
`volume_name`, `read_clock`) likewise report `INVALID` on a short frame.

| Value | `MicroSDExpError` | Meaning |
|---|---|---|
| 0 | `OK` | No error |
| 1 | `NO_MODULE` | Module not responding |
| 2 | `NO_FILE` | No file open |
| 3 | `OPEN_FAIL` | Open rejected |
| 4 | `CARD_ERR` | Card / filesystem error |
| 5 | `QUEUE_FULL` | Module queue full |
| 6 | `INVALID` | Bad argument |
| 7 | `OVERFLOW` | Module buffers full |
| 8 | `TIMEOUT` | Operation timed out |
| 9 | `NO_CARD` | No card inserted |
| 10 | `UNSUPPORTED` | Module does not implement the command |
| 11 | `WRONG_MODE` | Module storage mode does not permit this call |

### Software RTC date/time

The module keeps a software RTC used for FAT file timestamps (CMD `0x0E`); it
keeps advancing once set and returns to the boot default
`2026-11-01 00:00:00` after a reset. Set a realistic value once at startup if
you care about file timestamps:

```python
microSDexp.set_clock(2026, 11, 22, 14, 30, 0)   # y, mo, d, h, mi, s
print(microSDexp.read_clock())                   # (2026, 11, 22, 14, 30, 0)
```

On the wire the value is six bytes `[year-2000, month, day, hour, minute,
second]`; `set_clock()` converts the year for you. Fields are checked locally
(year 2000–2255, month 1–12, day 1–31, hour 0–23, minute/second 0–59):
an invalid field sets `INVALID` with no I²C traffic. `read_clock()` returns
the tuple, or `None` with `INVALID` on a short frame. `set_clock_time()` is
kept as a deprecated alias of `set_clock()`. See `examples/set_clock.py`.

---

## Performance tips

- Use 1 MHz if your board and wiring support it; 400 kHz is a safe default.
- The negotiated card SPI clock matters more than card capacity. Check
  `card_info().sck_hz`: a 10 MHz card reaches ~30 KiB/s at a 1 MHz bus; a
  1 MHz card sits near 18 KiB/s.
- CircuitPython is the usual limit — one Python transaction per chunk. The
  interpreter typically reaches about half of what a compiled host can. For the
  fastest reads, raise the read chunk:

  ```python
  microSDexp.set_read_chunk_bytes(256)
  ```

  The driver already raises the read chunk from its 256-byte default up to
  1024 bytes from the capability frame after `begin()`, unless you set it
  explicitly; writes auto-size up to 512 bytes. The automatic values are safe
  on all boards, and the fallback in `read()` handles hosts with smaller
  transaction buffers.
- `set_poll_interval(ms)` tunes the STATUS poll pause (default 10 ms).
- Time files after the first one written following a module reset; the card
  re-trains on first use.

---

## Examples

| Example | Shows |
|---|---|
| `quickstart.py` | Write a file and read it back — start here |
| `one_shot_files.py` | `write_text` / `append_text` without open/close |
| `basic_readwrite.py` | 64 KB round trip with CRC32 |
| `append_and_list.py` | Append writes, directory listing, queries |
| `simpletest.py` | Probe, version, card info, temperature |
| `neopixel_blit.py` | WS2812B strip via the bit-bang engine |
| `bitbang_script.py` | Token scripts for timed pin edges |
| `sweep.py` | Throughput at 100 kHz / 400 kHz / 1 MHz |
| `exhaustive.py` | Full command-table acceptance test (format step opt-in) |
| `abrupt_recovery.py` | Recover from mid-transfer aborts, plus a directory/FAT metadata check |
| `pwm_fade.py` | PWM dimming from an expansion pin |
| `diagnostics.py` | One-page health report |
| `set_clock.py` | Set the software RTC date/time for correct FAT file timestamps |
| `nonblocking_write.py` | Non-blocking submit/poll write |
| `sensor_ring_logger.py` | 500 Hz sampling with an SRAM ring buffer |
| `config_save_load.py` | Checked queries and staged settings updates |
| `dual_module_mirror.py` | Two modules, one bus, `sticky_error` failover |
| `threshold_bitbang_alert.py` | CSV logging + module-side strobe alert |
| `three_ways.py` | Direct file API, `I2CmicroSDVfs` facade, raw sectors via `I2CSDBlockDev` |

Each example is a standalone program — copy it to `CIRCUITPY` as `code.py`.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `begin()` returns False | Wrong pins, no common GND, mixed power | Check the bus; common GND; one supply only |
| Card not mounted | Unformatted or unsupported filesystem | Call `format(0)` once; use `format(2)` to force exFAT on a card of at least 512 MiB |
| `NO_CARD` | No card inserted | Insert a card; `card_present()` reports the state |
| `TIMEOUT` | Bus too slow | Lower the frequency; timeouts scale with the clock |
| Short reads / NACKs on a Raspberry Pi (Pi 4 or earlier) | Broadcom BSC silicon bug with clock stretching | Add `dtoverlay=i2c-gpio` to `/boot/config.txt`, or use a Pi 5 |
| `OVERFLOW` | Writing faster than the module commits | Slow down; the library flow-paces |
| Short reads | Reading before completion | Use `f.read()` in a loop until it returns `b""` |
| Strip stays dark | Pin not an output / wrong data pin | `set_pin_mode(pin, 0)` first |
| Old pixels remain | Command sent mid-frame | Delay a frame time after `show_neopixels()` |
| Stuck in `ERROR` / `BUSY_SD` after a host bug | Malformed or out-of-order traffic latched the module state — it did not crash | **Last resort:** `reboot()` (a `0x2F` write; the module self-resets). Retrying alone will not clear it |

Deep protocol detail is in the [wiki](https://github.com/syntax1269/I2C_microSD_Expansion_CircuitPython/blob/main/wiki/Home.md). For the Broadcom host bug
and its workaround, see
[Clock stretching and Raspberry Pi hosts](https://github.com/syntax1269/I2C_microSD_Expansion_CircuitPython/blob/main/wiki/Protocol-Reference.md#clock-stretching-and-raspberry-pi-hosts).

---

## Blocking behavior (important)

Most high-level methods are **synchronous**: they poll the module's STATUS
frame in a short sleep/poll loop until the operation completes or a timeout
expires. They do not sleep the whole time (the I²C bus stays responsive at the
protocol level), but your application **is blocked** for the duration. Plan for
this with real-time loops, cooperative schedulers and ESP32 tasks.

Timeouts scale up on slow buses (`base × 100000 / I2C_Hz`, floor `base`, 2× below
50 kHz) and are **capped at 120 s** by the host. `format()` is the exception: it
uses an unscaled 300 s budget. The module's diagnostics report shows the
configured bus clock.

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
| `format()` | destructive, long | 300 s (unscaled; not subject to the 120 s cap) |
| `mkdir/rmdir/remove/exists/is_directory/file_size/version/firmware_banner/card_info/list_dir` | one op wait | 15 s, up to 120 s cap |
| `module_clock_hz()` / `firmware_clock_hz()` / `pin_mode(s)()` / `volume_name()` / `set_clock()` / `read_clock()` | one I²C transaction | no wait loops |
| `bitbang_*()` / `show_neopixels()` / `save_pin_mode()` | one I²C transaction | module-side execution is not awaited |
| `diagnostics()` | a few I²C reads | no wait loops |

If your board has a hardware reset timer, service it around `format()` and the
open/write/sync/close group. If you cannot afford to block, use the
non-blocking API below (no feature flag needed).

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

## Diagnostics

`diagnostics()` returns a one-page report for troubleshooting:

```python
microSDexp.begin()
print(microSDexp.diagnostics())
```

```text
I2C microSD Expansion
---------------------
Module detected:   yes
Current Date/Time: 2026-11-01 00:00:00
Protocol version:  2
Firmware version:  v<version>
I2C microSD Expansion
Copyright (C) 2026 syntax1269@gmail.com
SD card detected:  yes
Filesystem:        FAT32
Volume Name:       MYCARD
Capacity:          3810.0 MiB / 3.72 GiB
Free space:        3801.9 MiB / 3.71 GiB
I2C address:       0x6E
I2C speed:         400 kHz (bus)
Module Clock:      20000000 Hz
PIN PA5:           DIGITAL_OUTPUT
PIN PA6:           DIGITAL_OUTPUT
PIN PA7:           DIGITAL_OUTPUT
PIN PA0:           absent
PIN PA1:           absent
PIN PA4:           absent
Communication:     OK
```

It is safe to call before `begin()`; unreadable fields show as `n/a`. The call
does not change `last_error`. The pin rows use the names reported by the
capability frame (`PA5/PA6/PA7/...` or `PA5/PA6/PA7/...`).

## Non-blocking API

If your application cannot block, the submit/poll API performs no sleeps:

```python
from i2c_microsd_module import I2CmicroSD, AsyncOp, ASYNC_BUSY, ASYNC_OK

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
microSDexp = I2CmicroSD(i2c, address=0x6E)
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
STATUS read (`ASYNC_BUSY`, `ASYNC_OK`, or a module error code). A token is
single-consumer: the frame that finishes the operation is latched on it, so a
second `poll_op()` on the same `AsyncOp` returns the same code and reads no
further frame. A failed STATUS read answers `ASYNC_IOERR` and leaves the
operation pending. `write_now()` and `read_now()` move only what fits right
now — zero/empty means "try again", not failure. `committed_bytes()` reports
the commit counter. Only one async operation may be pending at a time. While
an async operation is pending, synchronous queries and `list_dir()` are refused
locally with `INVALID` and send no bus traffic.

No compile-time flag is needed (unlike the Arduino port); the blocking methods
remain available and unchanged. See `nonblocking_write.py`.

## Documentation

Full API documentation is available at https://i2c-microsd-expansion-circuitpython.readthedocs.io/ and can be built locally with [Sphinx](https://www.sphinx-doc.org/) from `docs/`.

---

## Ownership

This port is owned and maintained solely by [syntax1269](https://github.com/syntax1269).

## License

MIT. See [LICENSE](https://github.com/syntax1269/I2C_microSD_Expansion_CircuitPython/blob/main/LICENSE). Not affiliated with the SD Association.


## Ownership and concurrency

Multiple modules at different addresses on one bus are supported with separate `I2CmicroSD` instances. One active host controller owns each module/address; one active file session and one async operation are allowed per module. The library supplies no shared-bus lock across instances: serialize bus access if sharing a bus across execution contexts, never call from an ISR, and do not make concurrent or reentrant calls on the same instance. See the [central contract](https://github.com/syntax1269/I2C-microSD-Expansion/blob/main/docs/concurrency-and-ownership.md) for the per-port matrix.
