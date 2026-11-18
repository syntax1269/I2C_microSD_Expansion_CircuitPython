# ESP32-S3 Super Mini (COM7/COM8) — CircuitPython performance sweep

> **Measured on module firmware 18.7.6 with a FAT16/SD2 card.** Rate ceilings by
> **FAT type and card type**, plus the current host comparison, are in
> `docs/metrics.md`; the per-speed numbers below remain the CircuitPython 64 KB
> reference.

## Hardware

| | |
|---|---|
| Board | Generic ESP32S3 Supermini (ESP32-S3FH4R2, rev v0.2, MAC `a0:f2:62:ec:7a:e8`) |
| Flash / PSRAM / SRAM | 4 MB XMC quad 3.3 V / 2 MB AP 3v3 (off) / 512 KB SRAM + 384 KB ROM |
| Firmware | CircuitPython 11.0.0-alpha.2 (en_US `.bin`, `adafruit_bus_device` builtin) |
| Host | USB-C native, pins IO1/IO2 (see `wiring-esp32s3.md`) |
| module | I²C microSD Expansion fw **18.7.6**, address `0x6E`, FAT16, `sectors=3862528`, `free_clusters=60002` |

## Legacy battery (400 kHz)

- `mkdir CPTEST` / `is_directory` / `exists` / write `HELLO-WORLD` (11 B) / append `!` → size **12**, `list_dir` shows `F 'LEG.BIN' 12`, cleanup — all OK.
- `version()` = `18.7.6`, `card_info` mounted=1, fat=16.

## 64 KB round-trip (pattern `(i*7+3)&0xFF`, CRC32 `D660AF09`)

**How to read this table:** the first sweep used a bit-by-bit Python CRC
(524k loop iterations) inside the timed read — it measured the interpreter,
not the bus (reads 5.7 KB/s @ 1 MHz). Re-run with `binascii.crc32`
(hardware-speed) + prebuilt tiles:

| I2C | Write ms | Write KB/s | Read ms | Read KB/s | Hash | Verdict |
|---|---|---|---|---|---|---|
| 100 kHz (Sm) | 11 086 | 5.8 | 9 182 | 7.0 | `D660AF09` | **PASS** |
| 400 kHz (Fm) | 5 735 | 11.2 | 4 843 | 13.2 | `D660AF09` | **PASS** |
| 1 MHz (Fm+) | 4 764 | 13.4 | 3 994 | 16.0 | `D660AF09` | **PASS** |

mismatches = 0 at every speed. Raw (no CRC at all) drain: **7.1 / 14.8 /
18.3 KB/s**; tile-write: **6.2 / 12.4 / 15.2 KB/s**. The S3 (240 MHz)
is now on par with the Arduino ESP32 bench (19.0 / 14.7 @ 1 MHz) and
faster than the 16 MHz Nano (9.5 / 11.0 @ 400 kHz) on reads — the earlier
"slow" numbers were test-app overhead, not the library.

Sweep code: `examples/sweep_s3.py` (run as `code.py`), poll 2 ms /
flow 1 ms (tuned down from the C++ 10/2 ms defaults; no throughput change
— the bottleneck is per-transaction Python overhead, not the sleep).




