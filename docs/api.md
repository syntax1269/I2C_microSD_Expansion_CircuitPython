# API Reference

All classes are importable from `i2c_microsd_module`.

## `I2CmicroSD(i2c, address=0x6E, scl_hz=400000, poll_ms=10, flow_poll_ms=2)`

Create a module instance on a `busio.I2C` bus you own. `I2CmicroSD.from_bus(i2c,
address=0x6E, **kw)` is an equivalent builder.

| Member | Description |
|---|---|
| `begin()` | Probe the module; `True` when it answers |
| `set_address(addr)` | Point the object at another module address (no bus traffic) |
| `set_poll_interval(ms)` | STATUS poll pause while waiting (default 10 ms) |
| `set_read_chunk_bytes(n)` / `read_chunk_bytes` | Bytes per READ drain (default 128) |
| `version()` | Full 3-line firmware banner (CMD 0x0F); `""` on bad frame |
| `firmware_banner()` | Same CMD 0x0F answer |
| `module_clock_hz()` | Measured CPU clock in Hz (CMD 0x1B); 0 on error |
| `firmware_clock_hz()` | Deprecated alias of `module_clock_hz()` |
| `pin_mode(pin_id)` | Pin mode 0..4, or `0xFF` if the pin is absent (one 0x1E read) |
| `pin_modes()` | `{"PA5": …, "PB2": …, "PB3": …, "PA0": …, "PA1": …, "PA4": …}`; `None` = absent (one 0x1E read) |
| `volume_name()` | NUL-terminated volume label (CMD 0x1F); `""` when unset |
| `temperature_k()` | Die temperature in whole kelvin (2-byte LE); `0xFFFF` on error |
| `adc_pa5()` | Raw 12-bit ADC word, `0xFFFF` if unavailable |
| `card_present()` | `True` while a card is inserted |
| `card_info()` | `CardInfo` with mounted, FAT type, sector count, SCK Hz |
| `read_status()` | Raw 12-byte `StatusFrame` |
| `last_error` / `sticky_error` / `clear_error()` | Last result / first failure since clear / reset both |
| `file_open` | Whether a file is open |
| `valid_path(path)` | Length-gate a path without bus traffic |

### Files

| Member | Description |
|---|---|
| `open(path, mode)` | `"r"` / `"w"` / `"a"` → `MicroSDExpFile` or `None`; context manager |
| `open_read` / `open_write` / `open_append(path)` | Explicit openers |
| `write(data)` / `read(n)` | Stream bytes (also on the module for compatibility) |
| `sync()` | Wait until written bytes are committed |
| `close()` | Flush + close + wait for commit |

### Directories

`list_dir(path, max_entries=64)` → list of `DirEntry(is_dir, name, size)`;
`mkdir`, `rmdir`, `remove`, `exists`, `file_size`, `is_directory`.

### Pins and bit-bang

`set_pin_mode(pin, mode)` (`0` = output), `pin_mode(pin_id)` / `pin_modes()` (read current modes), `write_pin(pin, value)`,
`save_pin_mode()`, `bitbang_set_mode(pin)`, `bitbang_buffer(offset, data,
length=None)`, `bitbang_execute(profile)`, `bitbang_clear()`,
`show_neopixels(pin, grb, pixel_count=None)`.

### Housekeeping

`set_clock(y, mo, d, h, mi, s)` sets the module's software RTC used for FAT
file timestamps (CMD `0x0E`). The year is sent as `year - 2000`
(2000–2255); month 1–12, day 1–31, hour 0–23, minute/second 0–59 are checked
locally, with `INVALID` and no bus traffic on bad input. Returns `True` on ACK.
`read_clock()` returns `(year, month, day, hour, minute, second)` or `None`
with `INVALID` on a short frame. `set_clock_time(...)` is a deprecated alias
of `set_clock()`. The clock keeps advancing once set; the boot default is
`2026-11-01 00:00:00`.

`reboot()`, `format(mode=0)` (destructive, up to 300 s).

## `CardInfo`

`mounted`, `fat_type`, `card_type`, `sector_count`, `free_clusters`,
`cluster_count`, `sck_hz`; `free_bytes` property; readable `__repr__`.

`fat_type` uses filesystem type values: `0` unmounted, `12`/`16`/`32`/`64`.

## `DirEntry`

`is_dir`, `name`, `size`.

## `MicroSDExpFile`

`write(data)`, `read(n)`, `sync()`, `close()`, `microSDexp` (owner), `is_open`,
plus `__enter__` / `__exit__` for `with` statements.

## `MicroSDExpError`

`OK(0)`, `NO_MODULE(1)`, `NO_FILE(2)`, `OPEN_FAIL(3)`, `CARD_ERR(4)`,
`QUEUE_FULL(5)`, `INVALID(6)`, `OVERFLOW(7)`, `TIMEOUT(8)`.

## `protocol` and `config`

`i2c_microsd_module.protocol` defines the wire constants (commands, pin IDs,
bit-bang profiles, state/error values) — see the
[Protocol Reference](../wiki/Protocol-Reference.md). `config` exposes tunables
such as `OP_TIMEOUT_MS`, `COMMIT_TIMEOUT_MS`, `FORMAT_TIMEOUT_MS`, and
`BITBANG_MAX`.
