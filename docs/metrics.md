# Performance — measured

Two different limits apply, so they are documented apart: what the **module and
card** can do (the same for every host) and what a **CircuitPython host**
actually reaches. Every figure comes from a bench run; the logs and JSON sit in
`Scripts/` beside the runners.

## 1. Module side — what predicts the rate: the negotiated card SPI clock

Ten cards were measured on 2026-11-16, one 20-test run each
(`Scripts/bench-test-20261116-*`, `bench_test-v3.py`, firmware v18.8.19, 256 KB
at 1 MHz I²C, byte-compared on read-back):

| Negotiated card SPI | Cards | Write / read (KiB/s) |
|---|---|---|
| **10 MHz** | 8 of 10 — 241 MiB (2008) to 119 GiB (2020), FAT16/SD2 and FAT32/SDHC | **30.4 – 33.2 / 30.4 – 30.7** |
| **1 MHz** | 2 of 10 — both FAT16/SD2, 1876 MiB | **17.8 – 17.9 / 18.3** |

| Card (CID product) | Made | FS / class | Capacity | Card SPI | Write / read | 20-test run |
|---|---|---|---|---|---|---|
| SU256 | 10/2008 | FAT16 / SD2 | 241 MiB | 10 MHz | 30.9 / 30.7 | PASS |
| SU01G | 5/2009 | FAT16 / SD2 | 968 MiB | 10 MHz | 32.9 / 30.7 | format failed |
| SD02G | 10/2010 | FAT16 / SD2 | 1876 MiB | 1 MHz | 17.9 / 18.3 | PASS |
| SD02G | 10/2010 | FAT16 / SD2 | 1876 MiB | 1 MHz | 17.8 / 18.3 | PASS |
| SU02G | 1/2011 | FAT16 / SD2 | 1886 MiB | 10 MHz | 33.0 / 30.6 | PASS |
| (no product string) | 9/2020 | FAT32 / SDHC | 3810 MiB | 10 MHz | 33.2 / 30.7 | format failed |
| SD16G | 4/2022 | FAT32 / SDHC | 7454 MiB | 10 MHz | 33.1 / 30.4 | PASS |
| SD16G | 3/2023 | FAT32 / SDHC | 15270 MiB | 10 MHz | 33.2 / 30.7 | PASS |
| SR128 | 7/2020 | FAT32 / SDHC | 121942 MiB | 10 MHz | 32.7 / 30.5 | format failed |
| SD16G | 3/2021 | FAT32 / SDHC | 29818 MiB | 10 MHz | 33.1 / 30.7 | format failed |
- **Capacity and FAT type do not set the rate** — a 241 MiB 2008 card and a
  119 GiB 2020 card are within 2 %; three FAT16/SD2 cards reach 31–33 KB/s.
  The earlier "FAT16/SD2 caps near 18 KB/s" reading came from two cards that had
  negotiated 1 MHz card SPI, so check `card_info().sck_hz` before blaming FAT.
- **Card-side failures are the card, not the firmware.** FORMAT failed on 4 of
  10 cards (`err=3` card error on two, `err=-1` test-budget timeout on two);
  every speed, integrity, filesystem and recovery test passed on every card that
  mounted. Full table: `I2C_microSD_Expansion_Lib/docs/metrics.md` §6.
- Pacing: `adapt`/`fixed5` win on 10 MHz-SPI cards (within 0.5 % of each other,
  38–43 KB/s on 128 KB); on the 1 MHz-SPI cards `fixed5` wins and `fixed50`
  halves the rate. The runner now probes this at the start of a run and applies
  the winner, so later throughput tests report the best mode.
- Pacing: `adapt`/`fixed5` win on 10 MHz-SPI cards (within 0.5 % of each other,
38–43 KB/s on 128 KB); on the 1 MHz-SPI cards `fixed5` wins and `fixed50`
halves the rate. The runner probes this at the start of a run and applies the
winner: measured on the 15270 MiB SD16G card, 256 KB write went from 33.2 to
**43.1 KB/s** (read unchanged at 30.7) and held 43.0–43.2 KB/s to 3 MB. The
write numbers in the matrix above used the old `flow` default, so they are a
floor.

## 2. CircuitPython host — ESP32-S3 Super Mini

| Item | Value |
|---|---|
| Board | Generic ESP32S3 Supermini (ESP32-S3FH4R2), CircuitPython 11.0.0-alpha.2 |
| Pins | SCL = IO1, SDA = IO2 (see `docs/wiring-esp32s3.md`) |
| Module | firmware 18.7.6, address `0x6E`, FAT16 SD2 card (1.83 GiB, 1 MHz card SPI) |
| Test | 64 KB round-trip, pattern `(i*7+3)&0xFF`, CRC32 `D660AF09` |
| Sketch | `examples/sweep_s3.py` (run as `code.py`) |

| I2C | Write | Read | Hash |
|---|---|---|---|
| 100 kHz (Sm) | 5.8 KB/s (11.1 s) | 7.0 KB/s (9.2 s) | `D660AF09` |
| 400 kHz (Fm) | 11.2 KB/s (5.7 s) | 13.2 KB/s (4.8 s) | `D660AF09` |
| 1 MHz (Fm+) | 13.4 KB/s (4.8 s) | 16.0 KB/s (4.0 s) | `D660AF09` |

Raw drain with no CRC work inside the timed loop: **7.1 / 14.8 / 18.3 KB/s**.
A pure tile-write loop: **6.2 / 12.4 / 15.2 KB/s**.

### What that means

- On this card the module itself tops out at 17.8 / 18.3 KB/s, and the
  CircuitPython host reaches 13.4 / 16.0 KB/s at 1 MHz: interpreter-bound, with
  one Python transaction per chunk.
- On a 10 MHz-SPI card the module reaches ~33 KB/s, so the CircuitPython ceiling
  (16 KB/s read) becomes the clear limit — the host, not the card, decides.
- On a compiled host the same module and card reach the card's ceiling; see
  `docs/metrics.md` in the Arduino library for the full per-card matrix.

## 3. Reproduce

CircuitPython host:

```sh
# copy examples/sweep_s3.py to CIRCUITPY as code.py, then read the serial output
```

Module-side card matrix (the pace probe runs first and applies the best mode):

```sh
python Scripts/bench_test-v3.py -p COM4 --no-menu -g speed -L Scripts/speed.log
```

## 4. Reading the JSON

`schema_version` 4 payload (v4 adds `pacing_probe`; v3 files still read): per-test `metrics` plus a top-level `bench`.
Relevant sections:

| Section | Contents |
|---|---|
| `bench.card` | mount state, FAT type, card class, capacity, CID (product, serial, date), negotiated `sck_khz` |
| `bench.throughput.runs` | one row per speed run: `size`, `i2c_bus_khz`, `sd_spi_sck_khz`, `wms`, `rms`, `totms`, `write_kbs`, `read_kbs`, `drains`, `polls`, `i2c_bitrate_util_pct`, `drain_share_pct`, `push_tx_share_pct`, `fat_type`, `card_type`, `card_capacity_mib`, `card_label` |
| `bench.throughput.by_card` | write/read stats keyed by `"FAT32/SDHC 7454MiB @10000kHz"` |
| `bench.throughput.by_i2c_tier` / `by_size` / `by_fat_type` / `by_card_type` | same stats keyed by that column |
| `bench.pacing` | write-pacing A/B: per-mode rates, NACKs, polls, ranking, best/worst |
| `bench.pacing_probe` | the run's opening probe: `best_mode`, `best_rate_kbs`, `applied_mode`, `mode_before`, per-mode `rows`, `elapsed_s`, `ok` |
| `bench.display` | NeoPixel run parameters and end state |
