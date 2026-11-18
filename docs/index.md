# I²C microSD Expansion — Product Pitch

**SD-card storage for any I²C host — just two wires.**

The I²C microSD Expansion module is a complete SD-card storage controller —
embedded firmware that runs the card's filesystem and serves it over ordinary
I²C to your host. Your microcontroller never runs a FAT stack, never needs SPI
pins, never needs a level shifter or external hardware, and never needs megabytes
of RAM for file buffers. It holds the SD card; your code speaks plain file calls.

```
   Your host              module              SD card
   (Arduino / ESP32 /     (I²C microSD       (FAT16/FAT32)
    Nano / CircuitPython)  Expansion)        (with LFN)
       ── SDA/SCL (I²C) ──►  FAT + SPI  ── SPI ──►  micro-SD
```

## The promise

**Offload, don't duplicate.**

Give a small host — an AVR Nano, a 512 B RAM microcontroller, a CircuitPython
board — a full SD-card filesystem without giving it the RAM, the pins, the
peripherals, or the patience. The module owns the card; the host owns the
application. From the host's point of view, storage is just:

```python
f = microSDexp.open("data.bin", "w")   # or "r" / "a"
f.write(b"...")
f.close()
```

```cpp
File *f = openFile(&microSDexp, "data.bin", "w");
fileWrite(f, buf, len);
fileClose(f);
```

## The problem it solves

- **Pin pressure:** an SD card wants SPI (CS + 3 data pins). A small host often
  has SPI free but no room for a dedicated CS + 3×GPIO plus level-shifter + pull-ups.
- **RAM pressure:** a FAT library wants tens of KB of RAM for buffers — more
  than a small host has, or more than it wants to spend. The module takes the
  filesystem, so the host keeps only its application.
- **Breadboard reality:** level shifters, 5 V/3.3 V fights, external pull-up
  debates. The module PCB handles 3.3 V *or* 5 V logic on both sides; 3.3k pull-ups are fitted (disable via underside trace cut); the host's
  internal pull-ups are used when enabled.
- **Crash safety:** writes must survive power loss. The module idle-guards (>4 s
  bus silence ⇒ flush + close), the host gates close on commit, and the library
  flow-paces writes so the module never overflows its buffers.

## What the module is (a full storage controller)

The module firmware runs the card for the host:

- **Filesystem:** full FAT16 / FAT32 with long filenames (LFN, 259-char paths).
- **Operations:** open for read/write/append, write, read, sync, close;
  create/remove directories, delete files, format (destructive).
- **Queries:** `exists`, `file_size`, `is_directory`, `list_dir` (streamed
  directory listing), `card_info` (capacity, FAT type, free clusters).
- **Expansion pins + bit-bang engine:** three spare pins (PA5, which is also the
  ADC input, plus PB2 and PB3) for digital output, and a module-side engine that
  drives a WS2812B strip or plays a timed token script (SET_HIGH / SET_LOW /
  DELAY_US / DELAY_MS / LOOP_GOTO) with the host idle.
- **Module status:** version, die temperature, ADC, reboot, clock-set, last-error
  and file-open state.

The host library is a thin, zero-heap, fixed-buffer facade over that controller.

## What the host sees

- **Arduino / any `Wire` host:** `I2CmicroSD` class — `begin`, `openFile`,
  `fileRead`, `fileWrite`, `fileClose`, `fileSync`, plus queries/management.
- **CircuitPython:** `I2CmicroSD(i2c, scl_hz=...)` — `open`, `write`, `read`, `sync`,
  `close`, `list_dir`, `card_info`, `set_pin_mode`, `write_pin`,
  `show_neopixels`, `bitbang_*` … over `busio.I2C`.

One file open at a time, by design; `close()` waits until data is committed to
the card, so a power-cut never surprises the app with a half-written file.

## Why "I²C microSD Expansion"

Because from the application's seat, adding SD-card storage to a small MCU is
solved by one product: the microSDexp. Two wires to the bus, full card capability,
host code that reads like a filesystem.

## Performance

- **Deterministic proof:** a 64 KB round-trip test pattern (CRC32 `D660AF09`)
  passes with **0 mismatches** at 100 kHz, 400 kHz, and 1 MHz I²C.
- **The negotiated card SPI clock sets the ceiling:** ten cards measured
  (241 MiB … 119 GiB, FAT16 and FAT32); those at 10 MHz card SPI reach 31–33
  KB/s write / 30.4–30.7 read at 1 MHz I²C, while the two that negotiated 1 MHz
  card SPI stay at 17.9 / 18.3 KB/s. Capacity and FAT type do not predict it —
  `card_info().sck_hz` does.
- **Compiled ESP32 host:** 33.1 / 30.4 KB/s at 1 MHz on FAT32/SDHC, flat from
  256 KB to 3 MB.
- **CircuitPython ESP32-S3 host:** 13.4 / 16.0 KB/s at 1 MHz (64 KB CRC
  `D660AF09`, 0 mismatches) — interpreter-bound; the module on that card reaches
  17.8 / 18.3 KB/s, and ~33 KB/s on a 10 MHz-SPI card, so the host is the limit.
  Raw drain 18.3 KB/s.
- **AVR hosts:** a 16 MHz Nano streams 9.5 / 11.0 KB/s through the module with
  half its RAM still free; a minimal build fits hosts that cannot run a FAT stack.

## Proof, not promises

Crash tests: open-for-write → send 2 KB → go silent 7 s → verify byte-perfect
prefix; same mid-read; fresh 1 KB round-trip. All hosts pass.

## Get started

- Arduino: install `I2C_microSD_Expansion` (v0.1.29) or copy the library folder.
- CircuitPython: copy `i2c_microsd_module/` (v0.2.0) into `lib/` on `CIRCUITPY`.
- Wiring, API, build flavors, error codes, troubleshooting:
  [README.md](../README.md) · [docs/wiring-esp32s3.md](wiring-esp32s3.md) ·
  [docs/esp32s3_sweep.md](esp32s3_sweep.md).

---

## The 30-second pitch

> **Full SD storage on any host in two wires.**

The module hides the card. The host gets files.

- **Full controller:** FAT16/FAT32 + LFN + dirs + format + card info.
- **Two-wire host interface:** SDA/SCL only; no external pull-ups needed, no shifter, no SPI.
- **Full host ergonomics:** `open → write → read → sync → close`.
- **Expansion pins:** WS2812B strip output and timed pin scripts, host idle.
- **Proven:** 64 KB CRC32 `D660AF09`, 0 mismatches @100/400 kHz/1 MHz.

MIT. Not affiliated with the SD Association.
