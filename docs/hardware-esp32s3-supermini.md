# ESP32-S3 Super Mini — hardware identified (COM7)

Verified with `esptool v5.6.0` (`chip_id` + `flash_id`) on
2026-11-08 against COM7. ROM values, no sketch/CircuitPython needed.

| Item | Value |
|---|---|
| Chip | **ESP32-S3 (QFN56) revision v0.2** |
| Features | Wi-Fi, BT 5 (LE), **Dual Core + LP Core, 240 MHz**, Crystal 40 MHz |
| MAC | `a0:f2:62:ec:7a:e8` |
| USB mode | USB-Serial/JTAG (native USB, no USB-serial chip) |
| Flash | **4 MB embedded, XMC**, quad (4 data lines), 3.3 V (eFuse) |
| Flash ID | Manufacturer `0x2E` (XMC), Device `0x1640` (read as `4016`) |
| SRAM | **512 KB** SRAM + 384 KB ROM (ESP32-S3 datasheet; esptool ROM does not report SRAM) |
| PSRAM | **2 MB embedded, AP 3v3** (quad-SPI, disabled by default — enable QSPI PSRAM in firmware to use it) |
| Variant suffix | **ESP32-S3FH4R2** (F=4 MB flash, H=32-bit? + R2=2 MB PSRAM) — matches the FH4R2 Super Mini body |

Board target: **Generic ESP32S3 Supermini** on circuitpython.org
(`generic_esp32s3_supermini`).

Wiring to the I²C microSD Expansion module: see `docs/wiring-esp32s3.md`
(SDA IO2/GP2 → PA2, SCL IO1/GP1 → PA3, 3V3 → module 3.3V in — power is
5V *or* 3.3V, pick one, not both; pull-ups: 3.3k fitted (disable via underside trace cut if host supplies its own); use host internal).

Tool note: PlatformIO's bundled `tool-esptoolpy` (2022) does not support
`esp32s3` (only `esp32s3beta2`). `esptool v5.6.0` installed via
`pip install --no-deps esptool` + manual binary deps (PyYAML 5.6 build
fails on Python 3.15 — not needed for `chip_id`/`flash_id`).




