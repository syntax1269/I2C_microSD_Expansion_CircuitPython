# API Reference

All classes are importable from `i2c_microsd_module`.

## `I2CmicroSD(i2c, address=0x6E, scl_hz=None, poll_ms=10, flow_poll_ms=2)`

Create a module instance on a `busio.I2C` bus you own. The bus clock belongs to
the controller: the library never sets it and reads `i2c.frequency` for timeout
scaling, so several instances cannot disagree about the rate. Pass `scl_hz=`
only to override hosts whose bus cannot report its frequency.
`I2CmicroSD.from_bus(i2c, address=0x6E, **kw)` is an equivalent builder.

| Member | Description |
|---|---|
| `begin()` | Probe the module; `True` when it answers |
| `scl_hz` | Bus clock in Hz (read from the controller unless overridden) |
| `set_address(addr)` | Point the object at another module address (no bus traffic) |
| `set_poll_interval(ms)` | STATUS poll pause while waiting (default 10 ms) |
| `set_read_chunk_bytes(n)` / `read_chunk_bytes` | Bytes per READ drain (default 256; auto-sizes up to `READ_CHUNK_MAX` = 1024 from the capability frame unless set explicitly; falls back to 128 on hosts with smaller transactions) |
| `set_write_chunk_bytes(n)` / `write_chunk_bytes` | Payload bytes per WRITE (fallback 64; auto-sizes up to `WRITE_CHUNK_MAX` = 512 from the advertised RX block size) |
| `version()` | Full 3-line firmware banner (CMD 0x0F); `""` on bad frame |
| `firmware_banner()` | Same CMD 0x0F answer |
| `module_clock_hz()` | Measured CPU clock in Hz (CMD 0x1B); 0 on error |
| `firmware_clock_hz()` | Deprecated alias of `module_clock_hz()` |
| `pin_mode(pin_id)` | Pin mode 0..4, or `0xFF` if the pin is absent (one 0x1E read) |
| `pin_modes()` | Board pin names -> mode or `None` (one 0x1E read); keys follow `CAPABILITIES.pin_name_scheme` |
| `pin_names()` / `pin_name(pin_id)` | Board labels in wire order / one pin label, from the capability frame |
| `pin_mode_mask(pin_id)` / `pin_supports_mode(pin_id, mode)` | Valid-mode mask / validation from the capability frame |
| `capabilities()` | Cached `Capabilities` frame, or `None` when unavailable |
| `supports(bit)` / `supports_a(bit)` / `supports_b(bit)` | Capability bitmap helpers: `supports()` maps masks at or above `1 << 16` to bitmap B; `supports_a()`/`supports_b()` take wire bit numbers (`supports_b(1 << 8)` is exFAT, and masks at or above `1 << 16` return `False`) |
| `volume_name()` | NUL-terminated volume label (CMD 0x1F); `""` when unset |
| `temperature_k()` | Die temperature in whole kelvin (2-byte LE); `0xFFFF` on error |
| `adc_pa5()` | Raw 12-bit ADC word, `0xFFFF` if unavailable |
| `card_present()` | `True` while a card is inserted |
| `card_info()` | `CardInfo` with mounted, FAT type, sector count, SCK Hz |
| `read_status()` | Raw 12-byte `StatusFrame` |
| `last_error` / `sticky_error` / `clear_error()` | Last result / first failure since clear / reset both |
| `file_open` | Whether a file is open |
| `set_block_mode(mode)` | Switch storage mode: `0` = file, `1` = raw block; persists in EEPROM, reboots, refreshes capabilities; `True` when capability byte 21 matches; when already in that mode, the call is a no-op and leaves an open file open |
| `raw_read_sector(lba)` / `raw_write_sector(lba, data)` | Read (returns 512-byte `bytes` or `None`) or write (`True`/`False`) one raw sector; raw mode only |
| `valid_path(path)` | Length-gate a path without bus traffic |

### Files

| Member | Description |
|---|---|
| `open(path, mode)` | `"r"` / `"w"` / `"a"` → `MicroSDExpFile` or `None`; context manager |
| `open_read` / `open_write` / `open_append(path)` | Explicit openers; `open_read` primes the stream on the first `read()` |
| `open_read_write(path)` | Open read/write without truncating (resume); same path restores the cursor clamped to the file size |
| `write(data)` / `read(n)` | Stream bytes (also on the module for compatibility) |
| `seek(offset, origin=0)` | Set the cursor (origin `0` = start only); read handles may seek past EOF |
| `tell()` / `position()` | Query the module cursor / cached cursor (refreshed after 5 s idle) |
| `sync()` | Wait until written bytes are committed without closing; with zero bytes written and a latched error it returns `True` without polling and keeps the error |
| `close()` | Flush + close + wait for commit |

### Directories

`list_dir(path, max_entries=64)` → list of `DirEntry(is_dir, name, size)`;
`mkdir`, `rmdir`, `remove`, `exists`, `file_size`, `is_directory`.
`file_size64_checked(path)` → `(ok, size)` and `file_size64(path)` → size use
`FILE_SIZE64` (`0x3F`) for 64-bit sizes; `file_size()` (`0x05`) is the
deprecated 32-bit query.

While a writable streaming handle is open (`open_write` or `open_read_write`,
including a read/write handle that has written bytes and then started reading),
`exists`, `is_directory`, `file_size` and `file_size64` refuse locally with
`INVALID` and no I²C traffic so they cannot replace the commit counter in
`STATUS.result`. Read-only handles, append handles, and a read/write handle
with zero bytes written may query; queries leave the file cursor and read
stream intact.
While an async operation is pending, `sync()` returns `False` with `INVALID`
and sends no transaction. `close()` always performs the close barrier.

### One-shot file helpers

`write_text(path, text)` / `write_file(path, data)` create or truncate, write,
wait for commit and close in one call. `append_text(path, text)` /
`append_file(path, data)` append in 64 B chunks; each chunk is committed and
closed on the module before the next starts, so no `close()` is needed. That is
**not** a transaction for the whole call: a multi-chunk append that fails leaves
the earlier chunks in the file and returns `False`. Keep one record within a
chunk, or add a length/checksum and validate on read. The text forms take a
string and need no length argument. Use the streaming API for large files.

### Pins and bit-bang

`set_pin_mode(pin, mode)` (`0` = output, `1` = PWM),
`pin_mode(pin_id)` / `pin_modes()` (read current modes), `write_pin(pin, value)`,
`pwm_write(pin, duty)` (`0..255`, after selecting mode `1`),
`save_pin_mode()`, `bitbang_set_mode(pin)`, `bitbang_buffer(offset, data,
length=None)`, `bitbang_execute(profile)`, `bitbang_clear()`,
`show_neopixels(pin, grb, pixel_count=None)`.

`mode` is `0..4`; any other value is refused with `INVALID` and no bus traffic.
`set_pin_mode()`, `pwm_write()` and `adc_pin()` also check the pin's advertised
mode mask and refuse an absent pin or unsupported mode locally with `INVALID`.
`bitbang_set_mode()` accepts only IDs 5, 2 and 3, the pins the engine drives:
PA5, PA6 and PA7. `bitbang_clear()` returns `True` on ACK and `False` on NACK.

The six-pin layout is the only supported layout:

| Pin | Logical ID | Valid modes |
|---|---|---|
| PA5 | `5` | all five modes + ADC read (`0x18`) |
| PA6 | `2` | digital + analog input, no PWM (no ADC read command) |
| PA7 | `3` | digital + analog input, no PWM (no ADC read command) |
| PA0 | `0` | digital only |
| PA1 | `1` | digital + PWM |
| PA4 | `4` | all five modes + ADC read (`0x34`) |

`adc_pin(pin)` has read commands for PA5 and PA4 only. `PA6_SET_MODE` and
`PA7_SET_MODE` are the commands for logical IDs 2 and 3.

### Housekeeping

`set_clock(y, mo, d, h, mi, s)` sets the module's software RTC used for FAT
file timestamps (CMD `0x0E`). The year is sent as `year - 2000`
(2000–2255); month 1–12, day 1–31, hour 0–23, minute/second 0–59 are checked
locally, with `INVALID` and no bus traffic on bad input. Returns `True` on ACK.
`read_clock()` returns `(year, month, day, hour, minute, second)` or `None`
with `INVALID` on a short frame. `set_clock_time(...)` is a deprecated alias
of `set_clock()`. The clock keeps advancing once set; the boot default is
`2026-11-01 00:00:00`.

`reboot()` returns `True` on ACK and `False` on NACK; it also releases the host
file state, because the reset closes whatever the module had open.
`format(mode=0)` is destructive and takes up to 300 s; `mode` is `0` (auto),
`1` (force FAT) or `2` (force exFAT), and any other value is refused with
`INVALID` before the bus. Mode `0` selects FAT16/FAT32 on cards up to 32 GiB and
exFAT above 32 GiB; mode `2` needs a card of at least 512 MiB. `begin_format()`
accepts the same three modes.

### VFS facade and raw block mode

#### VFS support table

| Operation | Contract |
|---|---|
| `mount(readonly=False, mkfs=False)` | `mkfs=True` raises `ENOTSUP`; open file raises `EMFILE`; raw mode raises `EINVAL`. |
| `umount()` | Closes an open facade handle and releases the guard. |
| `open(path, mode)` | Modes `r/rb/w/wb/a/ab`; other modes `EINVAL`; read-only write `EROFS`; second open `EMFILE`; raw mode `EINVAL`. |
| `ilistdir`, `listdir`, `stat`, `statvfs` | Supported; raw mode raises `EINVAL`; missing path raises `ENOENT`; unmounted card `EIO`. |
| `mkdir`, `remove`, `rmdir` | Supported; raw mode raises `EINVAL`. |
| `rename` | Raises `ENOTSUP`. |
| `sync` | Supported; failed driver sync raises `EIO`; raw mode `EINVAL`. |
| `ioctl(1/2/3)` | Mode check/unmount/sync; all other ops raise `ENOTSUP`. |
| File handle | `read`, `readinto`, `write`, `flush`, `close`, context manager; one open file at a time. |

While a writable streaming handle is open (including a read/write handle after
a read starts), `stat()` on a path other than `/` raises `EIO` without bus
traffic; `ilistdir()` and `listdir()` remain available.

Exception mapping: `ENOENT` missing file/no card, `EROFS` read-only mount,
`EMFILE` second open/busy, `ENOTSUP` rename/mkfs/ioctl, `EIO` driver/bus/query/
sync/flush/close failure, `EINVAL` raw mode/invalid mode or path. A failed `flush` or
`close` raises `EIO`, marks the handle closed and releases the host guard; data
beyond the committed prefix is not guaranteed, so reopen and verify before
retrying. See the [shared VFS facade contract](https://github.com/syntax1269/I2C-microSD-Expansion/blob/main/docs/vfs-facade.md).

See the [raw block mode guide](https://github.com/syntax1269/I2C-microSD-Expansion/blob/main/docs/raw-block-mode.md) for the mode-switch contract, destructive-write warnings and recovery.

`I2CmicroSDVfs(microSDexp)` is imported from `i2c_microsd_module` and exposes
`mount()`, `umount()`, `open()`, `ilistdir()`, `listdir()`, `stat()`,
`statvfs()`, `mkdir()`, `remove()`, `rmdir()`, `sync()` and `ioctl()` over the
same driver. Its file handles are context managers. One file may be open at a
time, driver errors map to `OSError`, and calls fail with `OSError(EINVAL)`
when capability byte 21 reports raw mode. `rename()` and `mount(mkfs=True)`
raise `OSError(ENOTSUP)`. CircuitPython has no pluggable `vfs.mount()` API;
call the facade methods directly (see `examples/three_ways.py`).

Raw mode uses `set_block_mode(1)` and `I2CSDBlockDev(microSDexp, start_block=0,
block_count=None)`. The block device provides `readblocks(block_num, buf,
offset=0)`, `writeblocks(block_num, buf, offset=None)`, `ioctl()` and `sync()`.
It uses 512-byte sectors and returns `None` on success or a negative error code
(`-22` invalid/wrong mode, `-5` card/bus failure). `ioctl()` supports
init/deinit (`1`/`2`), sync (`3`), block count (`4`), block size (`5`) and
erase (`6`). These calls require the raw capability bits and a cached
`current_storage_mode == 1`; otherwise they fail with `WRONG_MODE` (11) or
`UNSUPPORTED` (10) before bus traffic. While raw mode is active the module file
API is disabled (file calls fail with `WRONG_MODE`) and the host owns the card;
only one side owns the filesystem at a time. Never use the module file API and
a host-mounted filesystem concurrently. Raw mode persists in EEPROM; return to
file mode with `set_block_mode(0)` only after unmounting and syncing any host
filesystem, or when none was mounted. Do not switch while a host filesystem is
mounted.

## `CardInfo`

`mounted`, `fat_type`, `card_type`, `sector_count`, `free_clusters`,
`cluster_count`, `sck_hz`; `free_bytes` property; readable `__repr__`.

`fat_type` uses filesystem type values: `0` unmounted, `12`/`16`/`32`/`64`.

## `Capabilities`

Parsed from capability frame bytes `0..29`: `rev`, `fw_major`, `fw_minor`,
`fw_patch`, `features_a`, `features_b`, `max_path`, `rx_block_bytes`,
`tx_block_bytes`, `expansion_pin_count`, `card_detect_present`,
`max_open_files`, `current_storage_mode` (capability byte 21: `0` = file mode,
`1` = raw block mode), `max_file_name`, `pin_name_scheme` (always `1` for the
six-pin names PA5, PA6, PA7, PA0, PA1, PA4), `pin_valid_modes` (six bitmasks in
`PIN_MODE_READ` wire order; bit `m` means mode `m` is valid) and
`pin_modes_advertised` (false when the frame used the pre-extension fallback).
Methods: `pin_names()`, `pin_name(pin_id)`, `pin_mode_mask(pin_id)` and
`pin_supports_mode(pin_id, mode)`. A zero-mask frame from pre-extension
firmware falls back by `expansion_pin_count`: 6 uses the six-pin masks, and any
other count reports every pin absent. With no valid frame, scheme `1` and mask
`0x1F` for every slot allow modes 0..4 locally.

## `DirEntry`

`is_dir`, `name`, `size`.

## `MicroSDExpFile`

`write(data)`, `read(n)`, `sync()`, `close()`, `microSDexp` (owner), `is_open`,
plus `__enter__` / `__exit__` for `with` statements.

## `MicroSDExpError`

`OK(0)`, `NO_MODULE(1)`, `NO_FILE(2)`, `OPEN_FAIL(3)`, `CARD_ERR(4)`,
`QUEUE_FULL(5)`, `INVALID(6)`, `OVERFLOW(7)`, `TIMEOUT(8)`, `NO_CARD(9)`,
`UNSUPPORTED(10)`, `WRONG_MODE(11)`.

## `protocol` and `config`

`i2c_microsd_module.protocol` defines the wire constants (commands, including
`MICROSDEXP_CMD_RAW_READ_SECTOR = 0x50`, `MICROSDEXP_CMD_RAW_WRITE_SECTOR =
0x51`, `MICROSDEXP_CMD_BLOCK_MODE = 0x53` and `MICROSDEXP_RAW_SECTOR_SIZE =
512`; raw capability bits; pin IDs, bit-bang profiles, state/error values) —
see the [Protocol Reference](../wiki/Protocol-Reference.md). `config` exposes
tunables such as `WRITE_CHUNK_MAX` (512), `READ_CHUNK_MAX` (1024),
`FLOW_POLL_MS` / `READ_POLL_MS` (1 ms), `OP_TIMEOUT_MS`,
`COMMIT_TIMEOUT_MS`, `FORMAT_TIMEOUT_MS`, and `BITBANG_MAX`.


## Ownership and concurrency

Multiple modules at different addresses on one bus are supported with separate `I2CmicroSD` instances. One active host controller owns each module/address; one active file session and one async operation are allowed per module. The library supplies no shared-bus lock across instances: serialize bus access if sharing a bus across execution contexts, never call from an ISR, and do not make concurrent or reentrant calls on the same instance. See the [central contract](https://github.com/syntax1269/I2C-microSD-Expansion/blob/main/docs/concurrency-and-ownership.md).
