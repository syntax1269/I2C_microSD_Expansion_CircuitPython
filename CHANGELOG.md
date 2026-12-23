# Changelog

All notable changes to the CircuitPython host library are documented here.

## [1.0.32] - 2026-12-22

### Fixed

- Metadata queries (`FILE_SIZE`, `FILE_SIZE64`, `FILE_EXISTS`, `IS_DIRECTORY`)
  stay refused locally with `INVALID` and no bus traffic after a read starts on
  a read/write streaming handle.
- `sync()` waits for written bytes after a read starts on a read/write handle.
- `read()` no longer overwrites the written-byte counter.
- VFS `stat()` raises `EIO` while a writable facade handle is open, including
  after a read starts on a read/write handle.

## [1.0.31] - 2026-12-21

### Fixed

- Metadata queries (`FILE_SIZE`, `FILE_SIZE64`, `FILE_EXISTS`, `IS_DIRECTORY`)
  are refused locally with `INVALID` and no bus traffic while a writable
  streaming file session is open. Read-only and append handles may query.
- `sync()` refuses locally with `INVALID` while an asynchronous operation is
  pending; a zero-write write session returns true without polling and
  preserves the latched error.
- The VFS facade closes the handle and releases the host guard after a failed
  `flush()` or `close()` (`EIO`), and documents the shared support table,
  exception mapping and raw-mode refusal.
- During the 1.0.30 development cycle the zero-write sync behavior briefly
  changed; 1.0.31 ships the consistent documented contract (zero-write sync
  returns true without polling and preserves the latched error).

## [1.0.30] - 2026-12-21

### Fixed

- `sync()` preserves a card error reported by `wait_for_committed()` instead of
  replacing it with `TIMEOUT`.
- Operation waits require a completion state (`TX_READY`, `COMPLETE` or
  `ERROR`) before treating an `opDone` change as completion, so a module reset
  is not reported as success.

## [1.0.29] - 2026-12-19

### Changed

- **Six-pin layout only.** Removed the retired legacy internal layout from
  constants, pin tables and fallback handling. `pin_name_scheme` is always `1`
  with the six-pin PA5, PA6, PA7, PA0, PA1, PA4 names; any other scheme value
  is normalized to `1`. Zero-mask fallback uses six-pin masks for pin count 6
  and reports every slot absent for any other count. A missing or invalid
  capability frame uses scheme `1` with permissive mask `0x1F`.
- Clarified that expansion pins are 3.3 V logic and not 5 V tolerant.

## [1.0.28] - 2026-12-18

### Fixed

- **Pin fallback corners follow the protocol reference.** Without a
  CAPABILITIES frame every pin allows modes 0..4 locally (permissive baseline
  masks `1F`); a zero-mask pre-extension frame with a pin count other than 6
  reports every pin absent.

## [1.0.27] - 2026-12-18

### Fixed

- Legacy queries (`exists`, `is_directory`, `file_size`, `list_dir`) refuse
  locally with `INVALID` while an async operation is pending; they no longer
  interleave a command with the pending operation.

## [1.0.26] - 2026-12-18

### Fixed

- **`set_block_mode()` keeps an open file on a no-op.** When the module
  already reports the requested storage mode, the call returns `True` without
  closing the open file or sending `BLOCK_MODE`. A real switch still closes
  the file first. `tests/test_local.py` covers the no-op case.

## [1.0.25] - 2026-12-17

### Fixed

- **`supports_b()` rejects shifted masks.** Bitmap-B wire masks at or above
  `1 << 16` now return `False`, so a shifted `supports()` mask cannot silently
  test a reserved bitmap-B bit. The docstrings and API table state bitmap B
  wire numbering (`supports_b(1 << 8)` is exFAT).

## [1.0.24] - 2026-12-17

### Added

- **Seek, tell, resume-open and 64-bit file size.** `seek(offset, origin=0)`
  (`SEEK`, `0x3C`) sets the cursor to an absolute offset; only origin `0`
  (start) is defined. `tell()` (`TELL`, `0x3D`) queries the module cursor and
  `position()` returns the cached cursor, refreshing it with `TELL` when the
  cache is invalid or after a 5 s idle gap. `open_read_write(path)`
  (`OPEN_RDWR`, `0x3E`) opens read/write without truncating, restores the
  preserved cursor for the same path (clamped to the file size) and starts a
  different path at 0. `file_size64_checked(path)` and `file_size64(path)`
  (`FILE_SIZE64`, `0x3F`) return the 64-bit size; `file_size()` (`0x05`) stays
  as the deprecated 32-bit query. New protocol constants:
  `MICROSDEXP_CMD_SEEK`, `MICROSDEXP_CMD_TELL`, `MICROSDEXP_CMD_OPEN_RDWR`,
  `MICROSDEXP_CMD_FILE_SIZE64`, `MICROSDEXP_SEEK_ORIGIN_START`,
  `MICROSDEXP_CAP_SEEK` and `MICROSDEXP_CAP_TELL`.
- **Cursor cache and capability gating.** The cursor is cached after opens,
  seeks, writes and `tell()`, invalidated after reads (prefetch advances the
  module cursor) and preserved across `close()`. A cached capability frame
  without bitmap A bits 2/3 refuses the new calls locally with `UNSUPPORTED`;
  raw storage mode refuses them with `WRONG_MODE`.

### Changed

- **Lazy read priming.** `open_read()` no longer sends `READ` (`0x23`) at open;
  the first `read()` primes the stream. This lets `open_read()` be followed by
  `seek()` and then `read()`. `open_read_write()` behaves the same way and
  allows reads and writes on one handle. A NACKed prime still releases the
  module file and reports `NO_FILE`. `write()` and `write_now()` on a read
  handle remain refused with `INVALID`.

## [1.0.23] - 2026-12-16

### Added

- **Filesystem-style facade (`I2CmicroSDVfs`).** Exported from
  `i2c_microsd_module`, it provides `mount()`, `umount()`, `open()`,
  `ilistdir()`, `listdir()`, `stat()`, `statvfs()`, `mkdir()`, `remove()`,
  `rmdir()`, `ioctl()` and context-manager file handles. It keeps the
  single-open-file rule, maps driver failures to `OSError`, and rejects calls
  while the module reports raw storage mode.
- **Raw block mode and block device.** `set_block_mode(mode)` switches between
  file mode `0` and raw block mode `1` through `BLOCK_MODE (0x53)`, waits for
  the module reboot and refreshes the capability frame. `raw_read_sector(lba)`
  and `raw_write_sector(lba, data)` access 512-byte sectors. `I2CSDBlockDev`
  exposes `readblocks()`, `writeblocks()`, `ioctl()` and `sync()` for a
  filesystem layer or direct sector I/O, with optional `start_block` and
  `block_count` windows. Feature bits A20/A21/A23 and B4 gate the calls. While
  raw mode is active the module file API is disabled (`WRONG_MODE`) and the
  host owns the card; only one side owns the filesystem at a time. Raw mode
  persists in EEPROM; switch back to file mode only after unmounting and
  syncing any host filesystem, or when none was mounted.
- **Storage mode reporting.** `Capabilities.current_storage_mode` (byte 21)
  reports `0` for file mode and `1` for raw block mode. File-tier calls are
  refused with `WRONG_MODE` (11) while the cached mode is raw; raw calls are
  refused while it is file mode.
- **Raw protocol constants** in `protocol`: `MICROSDEXP_CMD_RAW_READ_SECTOR`
  (`0x50`), `MICROSDEXP_CMD_RAW_WRITE_SECTOR` (`0x51`),
  `MICROSDEXP_CMD_BLOCK_MODE` (`0x53`), `MICROSDEXP_RAW_SECTOR_SIZE` and the
  raw capability bits.

### Changed

- **Tuned transfer path.** Write chunks auto-size from the capability frame up
  to `WRITE_CHUNK_MAX` (512 B), read chunks up to `READ_CHUNK_MAX` (1024 B),
  and the flow/read poll defaults are 1 ms. Writes pace on the ACK and read
  loops reuse the STATUS/READ buffers and command buffers.
- **Pins and configuration validation** now go through the shared
  capability helpers; setters remember whether a chunk size was set by the
  user so capability discovery does not override it.

## [1.0.22] - 2026-12-15

### Added

- **FORMAT mode 2 (force exFAT).** `format()` and `begin_format()` accept
  modes `0` (auto), `1` (force FAT) and `2` (force exFAT), and send the mode
  byte unchanged. Other values are refused with `INVALID` before any bus
  traffic. Mode `0` selects FAT16/FAT32 on cards up to 32 GiB and exFAT above
  32 GiB; mode `2` forces exFAT on a card of at least 512 MiB.
- **Per-pin capability data.** `Capabilities` now parses byte 23
  (`pin_name_scheme`) and bytes 24..29 (`pin_valid_modes[]`) from the
  capability frame. `pin_names()`, `pin_name()`, `pin_mode_mask()` and
  `pin_supports_mode()` resolve the board's pin labels and valid modes. The
  six-pin layout reports the labels PA5, PA6, PA7, PA0, PA1, PA4.
  Pre-extension frames that leave bytes 23..29 zero use the documented
  fallback by pin count.

### Changed

- **Pin modes are validated against the capability frame.** `set_pin_mode()`,
  `pwm_write()` and `adc_pin()` refuse an absent pin or a mode the pin does not
  advertise with `INVALID` and no bus traffic. On the six-pin layout PA6 and
  PA7 accept analog input but reject PWM; PA0 is digital only; PA1 rejects
  analog input. `pin_modes()` keys and the pin rows of `diagnostics()` use the
  board's reported pin names.
- `protocol` now defines all five pin-mode constants, including
  `MICROSDEXP_PIN_MODE_DIGITAL_INPUT`, `MICROSDEXP_PIN_MODE_INPUT_PULLUP` and
  `MICROSDEXP_PIN_MODE_ANALOG_INPUT`.

## [1.0.21] - 2026-12-13

### Fixed

- **A finished async operation is latched on its token.** `poll_op()` now sets
  `op.complete` and the code that finished the operation, so polling the same
  `AsyncOp` again returns that answer instead of reading a later operation's
  STATUS frame. A STATUS read that fails answers `ASYNC_IOERR` and leaves the
  operation pending, so the next poll can still see it finish.
- **A failed async read prime is not a success.** The `begin_open_read()` path
  checks the repeated-START `READ` that primes the stream. A NACK releases the
  module's one open file, clears the stream and answers `ASYNC_IOERR` with
  `NO_FILE`, instead of leaving a handle that looks readable.
- **`format()` and `begin_format()` reject an invalid mode.** A negative value
  passed the old `mode > 1` check and reached the wire as `255`; only `0`
  (auto) and `1` (force FAT) are accepted now.
- **`bitbang_set_mode()` accepts only the pins the engine drives** (PA5, PA6,
  PA7). Any other pin is refused with `INVALID` and no bus traffic.
- **`bitbang_clear()` and `reboot()` return a result.** Both answer `True` on
  ACK and `False` on NACK; `reboot()` also releases the host file state,
  because the reset closes whatever the module had open.
- **`valid_path()` rejects an embedded NUL**, and `read()` / `read_now()`
  refuse a negative count with `INVALID` before any bus traffic.
- **`set_pin_mode()` rejects an out-of-range mode** (`0..4`), and `open()`
  refuses an unknown or non-string mode with `INVALID` instead of returning
  `None` silently.
- **File-state cleanup lives in one place.** A close, a failed open, a card or
  bus error and a module reset all clear the handle, the append mode, the
  primed read stream and the pending async operation together.
- **A legacy operation whose result cannot be read is a failure.**
  `_legacy_op()` reports the failed STATUS read instead of success with a
  result of `0`, so `exists()` and `file_size()` no longer answer "not found"
  or "size 0" for a result they never read.

### Changed

- `AsyncOp` carries `result` beside `complete`, so one token reports one
  answer.

## [1.0.20] - 2026-12-12

### Fixed

- **Error paths keep their error.** `read_now()` and `open_read()` report `OK`
  only when the call got the bytes it asked for or the module reported the end
  of the stream; a timeout or a short frame stays a failure.
- **A pin mode is cached only after the module confirms it.** A rejected
  `set_pin_mode()` leaves the cache unchanged, so a retry reaches the bus.
- **A scan adopts only a plausible module.** `begin()` checks the revision, the
  bounded state and error values, and the product banner before it accepts an
  address, so a decoy device is skipped.
- **A write on a read handle is refused** with `INVALID` and no bus transfer.
- **`begin_close()` on an append handle completes at once**, so its token does
  not wait for a close that already happened.
- **ADC reads ask for two bytes**, so a trailing byte cannot reach the next
  frame.

### Changed

- The web explorer states in its docstring that it has no authentication and is
  for a network you control.

## [1.0.19] - 2026-12-08

### Fixed

- **A read that timed out looked like the end of the file.** `read()` set
  `last_error` to `OK` whenever it returned any bytes, even when its wait had
  expired, so a caller could not tell "the stream ended" from "the host gave up
  waiting". It now reports `OK` only when it returned everything it asked for or
  the module reported the stream complete, and leaves `TIMEOUT` in place
  otherwise.
- **`Webi2cmicroSD.py` no longer cuts a download short.** The example treated an
  empty read as the end of the stream: it closed a handle that was still open,
  reopened the file and re-walked it from byte zero, and after four such events
  closed the socket with part of the body promised by `Content-Length` unsent,
  which `curl` reports as exit 18 at a size that is not the file's. It now keeps
  reading the same open stream while `last_error` is `TIMEOUT`, bounded by
  `STALL_LIMIT`, and reopens only when the stream has really ended. The response
  body also goes out non-blocking and every wait polls the module's `STATUS`, so
  a slow client no longer lets the module close a stream that is still being
  read.

### Changed

- **`free_bytes` is a property.** It derives the cluster size from
  `sector_count` and `cluster_count` and answers `None` until the FAT has been
  scanned, instead of a method that only restated the raw cluster count. The
  examples that print free space follow it.
- **The download names the file it saves.** `/download` answers with
  `Content-Disposition: attachment` and the file's own base name, so the browser
  no longer saves every download as "download".
- `sweep.py` and `exhaustive.py` build their 64 KB pattern a tile at a time
  rather than holding it whole, and `sweep.py` recreates its directory before
  the timed round trip.
- The package metadata uses the project address.

## [1.0.18] - 2026-12-05

### Changed

- **The links on the PyPI page now work.** The description PyPI renders is this
  README, whose relative targets (`docs/wiring.md`, `wiki/Home.md`,
  `wiki/Bit-Bang-Engine.md`, `wiki/Protocol-Reference.md#…` and `LICENSE`)
  resolved against pypi.org and 404'd. They are absolute repository URLs now, and
  the documentation line's reStructuredText link (`` `Sphinx <…>`_ ``) became a
  Markdown link. Rendering on GitHub is unchanged. No code changes; the version
  moves so the corrected description can be uploaded.

## [1.0.17] - 2026-12-05

### Fixed

- **A bitmap-A bit above 15 could be answered from bitmap B.** `supports()`
  picks the bitmap from the mask magnitude, and bitmap A's bits 24-27 are
  numerically bitmap B's 8-11, so `supports(1 << 24)` tested B8 (`EXFAT`) and
  `supports(caps.FILE_CRC32_RESULT)` would have answered `NEO_LOOP`. Measured in
  hardware testing: an A24-only frame returned false, a B8-only frame returned true, and
  the module's own frame lost `COPY_PROGRESS` (A27) to reserved B11.

### Added

- **`supports_a()` / `supports_b()`.** Bitmap A bits 16..31 are named
  by `supports_a(1 << 24)` etc.; `supports_b(1 << 8)` reaches
  bitmap B without the `1<<16` offset. `supports()`
  keeps its behaviour (A 0..15, B 16..31) so existing scripts run unchanged.

## [1.0.16] - 2026-12-05

### Fixed

- **Capability-map documentation corrected.** Bitmap B bit 22 is
  `UTF8_NAMES` and is clear on current firmware (v18.12.81, v19.9.2); `NEO_LOOP` lives on bit 26, not 22, and the module advertises
  `CARD_PRESENT` on bitmap A bit 24. Frames up to v18.12.80 got both wrong, so a
  script that read them could believe a UTF-8 open would work. `supports()`
  remains advisory: banner identifies the firmware, frame describes features.

## [1.0.15] - 2026-12-04

### Fixed

- **The driver no longer crashes in its constructor on hardware.**
  `_ErrorSlot.__set__` recorded the error through `obj.__dict__[name]`, and
  CircuitPython exposes an instance `__dict__` as a read-only mapping, so
  `I2CmicroSD(...)` raised `TypeError` with an empty message from `__init__`
  before any bus traffic (`module.py:294 -> module.py:109` on CircuitPython
  11.0.0-beta.0). The descriptor and the `sticky_error` / `clear_error()` paths
  now store through `setattr` and read through `getattr`. The new
  `test_error_slot_needs_no_instance_dict` drives the descriptor against a
  `__slots__` host, which has no `__dict__` at all, so the old form fails on
  CPython too.
- **A failed STATUS pre-read no longer reads as a completed operation.** Every
  operation baselined `op_done` with `st.op_done if st is not None else 0`, so
  when the pre-read failed a later nonzero `op_done` satisfied the wait and a
  transient bus error was reported as success — a false success on 7 sites.
  A single `_op_done_before()` helper returns `None` for a failed read and each
  call site aborts with its own failure value instead of guessing a baseline.
  `test_done_before_aborts_on_status_failure` asserts that no non-STATUS byte
  reaches the bus in that case.
- **`list_dir()` straight after a failed open returns the directory again.**
  The module latches an error and clears it by consuming the next operation, so
  a listing submitted immediately after a failed `open()` returned no entries
  while `last_error` stayed `OK`, which reads as an empty card. When
  STATUS reports `ST_ERROR`, `list_dir()` now spends the clearing operation on a
  throwaway listing of `/` and then lists the requested path; a healthy module
  pays nothing.

### Changed

- Removed the unused `MicroSDExpFile.nil` attribute.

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
  unchanged instead of coercing it to `0/1`. PA0 is rejected; PA7 is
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
  join PA5/PA6/PA7; `set_pin_mode` / `write_pin` dispatch to commands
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
