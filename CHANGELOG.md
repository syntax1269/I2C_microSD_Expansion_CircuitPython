# Changelog

All notable changes to the CircuitPython host library are documented here.

## [1.0.14] - 2026-12-04

### Fixed

- **Non-ASCII paths are accepted.** The path-submission sites encoded with ASCII
  and returned `INVALID` on anything outside it, so a file created as
  `diá-with-acute.txt` through another host could not be opened, sized, listed
  or removed here — the call failed before any bus traffic. Paths are UTF-8 on
  the wire (protocol reference §9.1), and the local length gate counts encoded
  bytes in both `valid_path()` and the senders, so an overlong path is still
  rejected locally.
- **`list_dir()` returns usable names for those files.** Stream names are
  decoded as UTF-8 instead of ASCII-with-replacement, so a listed non-ASCII name
  can be passed straight back to `open()`.

## [1.0.13] - 2026-12-04

### Release

- First PyPI release of the CircuitPython port, published as
  `i2c-microsd-expansion-circuitpython`.

### Packaging

- PyPI-ready metadata: author and maintainer `syntax1269`, project URLs for
  source, documentation, changelog and the umbrella repo, `requires-python
  >=3.9` (the SPDX license metadata needs setuptools 77, which requires 3.9),
  and the production-stable classifier. `MANIFEST.in` ships the docs, examples
  and tests in the source distribution and keeps repo-only files such as
  `wiki/` and `.github/` out of it.

### Added

- **One-shot file helpers**: `write_text()` / `write_file()` create or truncate,
  write, commit and close in one call; `append_text()` / `append_file()` append
  atomically (no `close()` needed). Streaming API is unchanged.
- **`pwm_write(pin, duty)`** — raw duty `0..255` for a pin already in
  `MICROSDEXP_PIN_MODE_PWM_OUTPUT`. `write_pin()` now passes its value through
  unchanged instead of coercing it to `0/1`. PA0 is rejected; PB3 is
  threshold-only. New `examples/pwm_fade.py`.

- New wire commands in `protocol`: `MICROSDEXP_CMD_MODULE_CLOCK` (`0x1B`),
  `MICROSDEXP_CMD_PIN_MODE_READ` (`0x1E`) and `MICROSDEXP_CMD_VOLUME_NAME`
  (`0x1F`).
- Host getters `module_clock_hz()` (measured CPU clock in Hz),
  `pin_mode(pin_id)` (0..4, or `0xFF` when the pin is absent), `pin_modes()`
  (all six pins in one 0x1E read, `None` for absent) and `volume_name()`
  (NUL-terminated label, `""` when unset). Each sets `INVALID` on a short
  frame.
- Software RTC support on CMD `0x0E`, now named `MICROSDEXP_CMD_CLOCK` (the
  old `MICROSDEXP_CMD_CLOCK_SET` remains an alias): reads return the same six
  bytes `[year-2000, month, day, hour, minute, second]` written — a software
  RTC used for FAT file timestamps (boot default `2026-11-01 00:00:00`; it
  keeps advancing once set).
- `set_clock(year, month, day, hour, minute, second)` converts the year to
  `year-2000`, range-checks all fields locally (`INVALID`, no bus traffic) and
  returns `True` on ACK. `read_clock()` returns the 6-field tuple or `None`
  with `INVALID` on a short frame. `set_clock_time()` is kept as a deprecated
  alias. Added `examples/set_clock.py`.

### Changed

- **`version()` now returns the whole 3-line firmware banner** from CMD_VERSION
  (`v<version>` / `I2C microSD Expansion` / `Copyright (C) 2026 …`), keeping the
  internal newlines and dropping NUL padding. An empty or incomplete banner
  sets `INVALID`. `firmware_banner()` is unchanged.
- `firmware_clock_hz()` is now a deprecated alias of `module_clock_hz()` — the
  banner no longer carries the clock on its first line.
- `diagnostics()` now prints the banner on separate rows with no extra prefix
  and adds `Volume Name`, `Module Clock` and one `PIN <name>` row per expansion
  pin, in a fixed field order. `last_error` is still preserved. It also adds
  `Current Date/Time: YYYY-MM-DD HH:MM:SS` (`n/a` on failure) immediately after
  the `Module detected:` row; no other row or ordering changed.
- Mock, local tests, `exhaustive.py` and all docs updated for the new banner
  and commands, including 0x0E read/write and the new diagnostics row.

## [1.0.12] - 2026-12-04
### Fixed

- **CircuitPython 9.x build**: `CardInfo.__repr__` concatenated two adjacent
  f-strings, a form MicroPython's `mpy-cross` rejects, so the Community Bundle
  could not build the `.mpy` bundle. The repr now concatenates with `+`. No API
  or behaviour change.

## [1.0.11] - 2026-11-23
### Added

- **Capability discovery**: `MICROSDEXP_CMD_CAPABILITIES (0x45)`, a
  `Capabilities` value object exported from the package, `capabilities()` and
  `supports(bit)`, with CRC-16/CCITT-FALSE validation over frame bytes 0..29.
  A NACK from older firmware reports `MicroSDExpError.UNSUPPORTED` (10) and is
  non-fatal in `begin()`.

## [1.0.9] - 2026-11-20
### Added (expansion pins)

- Pin IDs `MICROSDEXP_PIN_PA0` (0), `PA1` (1), `PA4` (4) and reserved `PF7` (7)
  join PA5/PB2/PB3; `set_pin_mode` / `write_pin` dispatch to commands
  `0x32`–`0x38`. New `adc_pin(pin)` reads PA5 or PA4 (`adc_pa5()` wraps it).

### Added

- **`card_present()`** — check whether a card is inserted before file I/O,
  with a dedicated `NO_CARD` error. The module itself NACKs card commands
  while no card is inserted.
- **`quickstart.py`** — the first example: write a short file and read it back.
- Four new examples: `sensor_ring_logger.py` (500 Hz sampling into a 512-byte
  ring, drained with `write_now()` / `committed_bytes()`),
  `config_save_load.py` (checked queries plus a staged settings update),
  `dual_module_mirror.py` (two modules on one bus with `sticky_error`
  failover) and `threshold_bitbang_alert.py` (CSV logging plus a module-side
  strobe script).

### Fixed

- **`poll_op()` no longer leaves a phantom open file.** A failed async OPEN
  now clears `_file_open` / `_read_started` instead of applying the success
  side effects (including the spurious stream-priming READ).
- **Abandoned async ops no longer wedge an instance.** `begin()` and `reboot()`
  reset `_async_pending` and the optimistic file state; synchronous file calls
  made while an op is pending return `INVALID` instead of interleaving.
- **Mutating housekeeping now respects the single open handle.** `mkdir()`,
  `rmdir()` and `remove()` return `INVALID` while a file is open (or an async
  op is pending). Read-only queries are unchanged.
- **Zero-length `write()` / `read()` are clean no-ops** (`last_ok` stays true
  instead of reporting `NO_FILE`). Added boundary round-trip tests at
  1/63/64/65/255/256 bytes with 64 B and 16 B chunks.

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
  background thread/task if your application cannot block.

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
- **Banner validation.** `version()` now sets `INVALID` when the answered
  banner is empty or incomplete.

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
### Fixed

- **`version()` against the multi-line banner.** CMD `0x0F` answers with a
  112-byte, three-line banner. `version()` now returns the full banner and
  sets `INVALID` on an incomplete answer. Added `firmware_banner()` and
  `firmware_clock_hz()`.
- **`format()` timing.** Now waits on a dedicated 300 s budget instead of the
  15 s operation timeout.

### Changed

- Standardized identifiers across the three host ports (`MICROSDEXP_*`,
  `MicroSDExpError`, `MicroSDExpFile`, `microSDexp`).

## [1.0.0] - 2026-11-16
### Added

- Expansion-pin and bit-bang API (`set_pin_mode`, `write_pin`, `save_pin_mode`,
  `show_neopixels`, `bitbang_*`).
- Streaming file API with context-manager files and explicit commit semantics.
- 256-byte read chunk support via `set_read_chunk_bytes()`.
