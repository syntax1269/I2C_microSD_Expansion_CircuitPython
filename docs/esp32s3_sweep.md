# ESP32-S3 Super Mini (COM7/COM8) — CircuitPython performance sweep

## Hardware

| | |
|---|---|
| Board | Generic ESP32S3 Supermini (ESP32-S3FH4R2, rev v0.2, MAC `a0:f2:62:ec:7a:e8`) |
| Flash / PSRAM / SRAM | 4 MB XMC quad 3.3 V / 2 MB AP 3v3 (off) / 512 KB SRAM + 384 KB ROM |
| Firmware | CircuitPython 11.0.0-alpha.2 (en_US `.bin`, `adafruit_bus_device` builtin) |
| Host | USB-C native, pins IO1/IO2 (see `wiring-esp32s3.md`) |
| Bridge | ATtiny3224 fw **18.7.6**, address `0x6E`, FAT16, `sectors=3862528`, `free_clusters=60002` |

## Legacy battery (400 kHz)

- `mkdir CPTEST` / `is_directory` / `exists` / write `HELLO-WORLD` (11 B) / append `!` → size **12**, `list_dir` shows `F 'LEG.BIN' 12`, cleanup — all OK.
- `version()` = `18.7.6`, `card_info` mounted=1, fat=16.

## 64 KB round-trip (pattern `(i*7+3)&0xFF`, CRC32 `D660AF09`)

| I2C | Write ms | Write KB/s | Read ms | Read KB/s | Hash | Verdict |
|---|---|---|---|---|---|---|
| 100 kHz (Sm) | 10 725 | 6.0 | 16 756 | 3.8 | `D660AF09` | **PASS** |
| 400 kHz (Fm) | 5 556 | 11.5 | 12 102 | 5.3 | `D660AF09` | **PASS** |
| 1 MHz (Fm+) | 4 618 | 13.9 | 11 261 | 5.7 | `D660AF09` | **PASS** |

mismatches = 0 at every speed. CircuitPython's `busio` + Python CRC loop
costs ~2.5× vs the Arduino ESP32 bench on reads (14.7 KB/s @ 1 MHz) —
the same bridge does 22.5/23.0 KB/s from C++, the delta is host-side
interpreted overhead, not the wire.

Sweep code: `examples/sweep_s3.py` (run as `code.py`), poll 2 ms /
flow 1 ms (tuned down from the C++ 10/2 ms defaults; no throughput change
— the bottleneck is per-transaction Python overhead, not the sleep).
