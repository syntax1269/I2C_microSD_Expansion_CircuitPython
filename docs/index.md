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
f = module.open("data.bin", "w")   # or "r" / "a"
f.write(b"...")
f.close()
```

```cpp
File *f = openFile(&module, "data.bin", "w");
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
- **Module status:** version, die temperature, ADC, reboot, clock-set, last-error
  and file-open state.

The host library is a thin, zero-heap, fixed-buffer facade over that controller.

## What the host sees

- **Arduino / any `Wire` host:** `I2CmicroSD` class — `begin`, `openFile`,
  `fileRead`, `fileWrite`, `fileClose`, `fileSync`, plus queries/management.
- **CircuitPython:** `I2CmicroSD(i2c, scl_hz=...)` — `open`, `write`, `read`, `sync`,
  `close`, `list_dir`, `card_info`, … over `busio.I2C`.

One file open at a time, by design; `close()` waits until data is committed to
the card, so a power-cut never surprises the app with a half-written file.

## Why "I²C microSD Expansion"

Because from the application's seat, adding SD-card storage to a small MCU is
solved by one product: the module. Two wires to the bus, full card capability,
host code that reads like a filesystem.

## Performance

- **Deterministic proof:** a 64 KB round-trip test pattern (CRC32 `D660AF09`)
  passes with **0 mismatches** at 100 kHz, 400 kHz, and 1 MHz I²C.
- **ESP32 hosts:** ~22.5 / 23.0 KB/s sustained to multi-megabyte files.
- **AVR hosts:** a 16 MHz Nano streams 9.5 / 11.0 KB/s through the module with
  half its RAM still free; a minimal build fits hosts that cannot run a FAT stack.

## Proof, not promises

Crash tests: open-for-write → send 2 KB → go silent 7 s → verify byte-perfect
prefix; same mid-read; fresh 1 KB round-trip. All hosts pass.

## Get started

- Arduino: install `I2C_microSD_Expansion` (v0.1.28) or copy the library folder.
- CircuitPython: copy `i2c_microsd_module/` into `lib/` on `CIRCUITPY`.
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
- **Proven:** 64 KB CRC32 `D660AF09`, 0 mismatches @100/400 kHz/1 MHz.

MIT. Not affiliated with the SD Association.
