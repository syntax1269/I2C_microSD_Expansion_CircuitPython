# Changelog

All notable changes to the CircuitPython host library for the I²C microSD Expansion. Follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.8] - 2026-11-19

### Added

- **Checked query variants**: `exists_checked`, `file_size_checked` and
  `is_directory_checked` return `(ok, value)` so "not found" is distinct from
  a failed I²C transaction. Added `last_ok` shorthand. Original methods
  unchanged.

## [1.0.7] - 2026-11-19

### Added

- **Non-blocking submit/poll API**: `begin_open_write`, `begin_open_read`,
  `begin_close`, `begin_format`, `begin_query`, `poll_op`, `write_now`,
  `read_now`, `committed_bytes`, plus the `AsyncOp` token and `ASYNC_*` result
  constants. No sleeps; one STATUS read per poll; only one pending operation.
  No feature flag needed; the blocking API is unchanged.
- Example `nonblocking_write.py` and updated README/RTD documentation.

## [1.0.6] - 2026-11-19

### Changed

- Documented blocking behavior and worst-case timeouts for every high-level
  method in README and RTD docs. The Python ports remain synchronous; use a
  worker thread/task if your application cannot block.

## [1.0.5] - 2026-11-19

### Added

- **`diagnostics()`** returns a one-page health report (module, firmware and
  protocol version, card/filesystem, capacity and free space, I²C address and
  configured clock, communication verdict) for customer troubleshooting. Safe
  before `begin()` (`n/a` for unreadable fields) and leaves `last_error`
  unchanged. Uses the module's real `free_clusters` value.
- `examples/diagnostics.py` and an API entry for the new method.

## [1.0.4] - 2026-11-19

### Added

- **Sticky error API.** `sticky_error` reports the first failure since
  `clear_error()`; `last_error` keeps its per-call semantics. Internal calls can
  no longer hide a real fault from a caller that checks the sticky value.
- **Version parse signal.** `version()` now sets `INVALID` when no dotted token
  can be parsed from the answered banner.

## [1.0.3] - 2026-11-18

### Fixed

- **Consistent sensor error sentinel.** `temperature_k()` and `adc_pa5()` now
  both return `0xFFFF` on any failure (bus error or short read), matching the
  Arduino port. `adc_pa5()` previously returned `0` on bus failures, which is a
  valid ADC reading.

## [1.0.2] - 2026-11-18

### Fixed

- **`bitbang_buffer()` workspace bounds.** The old guard rejected only
  `offset + count > 0xFFFF`, so writes between 256 and 65535 were sent to the
  module and silently dropped or NACKed instead of failing at the host. It now
  rejects any range outside the 256-byte workspace
  (`protocol.BITBANG_WORKSPACE_SIZE`), including negative offsets, with
  `MicroSDExpError.INVALID`.

## [1.0.1] - 2026-11-18

### Changed

- **Naming standardization** across the Qwiic Python driver family (Qwiic_Py +
  CircuitPython host libraries). Generic identifiers renamed for a clean,
  platform-consistent, uniquely-identifiable API: constants
  `MODULE_*` → `MICROSDEXP_*`, classes `ModuleError` → `MicroSDExpError` and
  `ModuleFile` → `MicroSDExpFile`, and driver instances `module` → `microSDexp`
  (property, backing field, examples, docs, tests, mock). Makes the surface easy
  to identify per product and easy to port between platforms.

- Version bumped to 1.0.1 (`__init__.py`, `pyproject.toml`).

### Fixed

- **`version()` against firmware >= 18.8.0.** CMD 0x0F answers with a 112-byte
  banner whose first line is the measured clock, so the old 17-byte read
  returned `"Clock: 20000000 H"`. The driver now reads the full banner and
  extracts the version token; `firmware_banner()` and `firmware_clock_hz()`
  expose the full text. Verified on the ESP32-S3 bench (`18.8.22`).
- **`format()` timing.** A FAT rebuild takes tens of seconds but used the 15 s
  operation timeout. It now waits on its own 300 s budget.

## [Unreleased]

### Added

- **`save_pin_mode()` (CMD_SAVEEEPROM, `0x1A`)** — persist the configured
  expansion-pin modes + I²C address to the module EEPROM on an **explicit**
  call. Pin modes take effect immediately via `set_pin_mode()` (in RAM);
  `save_pin_mode()` writes them so they survive a reset/power loss.

### Changed

- **EEPROM is now save-on-command only.** `set_pin_mode()` applies immediately
  in RAM but never writes EEPROM — the module persists only on an explicit
  `save_pin_mode()`. A redundant `set_pin_mode(pin, same)` is a library-side
  no-op (no bus transaction, no module EEPROM write), so dev-loop churn no
  longer wears the EEPROM.

## [1.0.0] - 2026-11-16

### Added

- **Full 256 B read drains, matching firmware v18.8.21.** `read_chunk_bytes()`
  now reports the configured per-drain chunk and `set_read_chunk_bytes(n)`
  raises it (clamped 1..256); firmware stages both 128 B TX buffers so one READ
  can return up to 256 B. The read loop defaults to `config.READ_CHUNK_BYTES`
  (256) and, if a port caps one bus transfer below the chunk, falls back to a
  128 B drain and retries `read()` once — so the module `wire.set_buffer_size(256)`
  (also recommended) is an opt-in optimiser, not a hard requirement.

### Changed

- `config.READ_CHUNK_BYTES` 128 → 256, and every read example (`basic_readwrite`,
  `sweep_s3`, `exhaustive_s3`) now requests 256 B per call instead of 128.
- Version bumped to 1.0.0 (`__init__.py`, `pyproject.toml`).

## [0.2.0] - 2026-11-16

### Added

- **Expansion-pin control and the bit-bang engine** (matches the Arduino
  library's v0.1.29 API): `set_pin_mode(pin, mode)`, `write_pin(pin, value)`,
  `bitbang_set_mode(pin)`, `bitbang_buffer(offset, data, length=None)`,
  `bitbang_execute(profile)`, `bitbang_clear()`, and the one-call
  `show_neopixels(pin, grb, pixel_count=None)` for WS2812B strips. Frame and
  script payloads are split into `config.BITBANG_MAX` (120 B) workspace writes
  automatically.
- `protocol.py`: `MICROSDEXP_PIN_PA5` / `MICROSDEXP_PIN_PB2` / `MICROSDEXP_PIN_PB3`,
  `MICROSDEXP_BITBANG_PROFILE_NEOPIXEL` / `MICROSDEXP_BITBANG_PROFILE_SCRIPT`,
  `BITBANG_WORKSPACE_SIZE` (256 B).
- Examples `examples/neopixel_blit.py` (all off → primaries → chase → all off)
  and `examples/bitbang_script.py` (2 s blink + 1 ms pulse burst), both
  documenting the digital-output/mode-change, cleared-workspace and frame-time
  rules.
- Desktop coverage: `tests/test_pins_and_bitbang` plus bit-bang state in
  `tests/mock_module.py` (workspace, buffered length, executed profile, selected
  pin) — proves the 85-pixel frame limit, the 120/120/15 chunk split, the script
  path and the INVALID rejections without hardware.
- `docs/metrics.md`: throughput categorised by **FAT type and card type**, plus
  the ESP32-S3 CircuitPython numbers and the JSON field map.

### Changed

- README rewritten to the current surface: pin/NeoPixel/bit-bang API, firmware
  floor (v18.5.2 for pins and bit-bang, v18.8.0 for buffered-frame output), a
  measured performance section split into module-side card categories and
  CircuitPython host numbers, and the frame-timing rules.
- Version bumped to 0.2.0 (`__init__.py`, `pyproject.toml`).

## [0.1.0] - 2026-11-08

### Added

- CircuitPython port of the I²C microSD Expansion Arduino host library `v0.1.28`.
  Package `i2c_microsd_module` with `module.py` (async core + legacy queries +
  `list_dir` TX-stream + append `0x04`), `protocol.py`, `config.py`.
- Examples: `simpletest.py`, `basic_readwrite.py` (64 KB `D660AF09`),
  `append_and_list.py`.
- Desktop mock (`tests/mock_module.py` + `tests/test_local.py`) mirroring
  the module STATUS/OPEN/WRITE/READ/CLOSE state machine so CI can prove
  the 64 KB CRC without hardware.
- Dependency: `adafruit-circuitpython-busdevice>=5.2.17`. No `print()` in
  the library; all output is sketch-owned.
