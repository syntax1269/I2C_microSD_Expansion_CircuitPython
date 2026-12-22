# Wire Protocol Reference

<!-- Authoritative protocol reference. Each host library includes a copy in its
     wiki/Protocol-Reference.md. -->

**Protocol revision:** 2

This page is the authoritative reference for communicating with the I²C microSD
Expansion module **directly**, without any host library. Everything here applies
to every port — Arduino, CircuitPython, Qwiic Python, MicroPython, ESP-IDF,
Zephyr and ESPHome — because the module speaks one protocol and each library is
a convenient wrapper around it.

If you are using a library, you can skip this page. If you want to write your own
driver, this is where to start.

## 1. Bus basics

| Property | Value |
|---|---|
| Default I²C address | `0x6E` (7-bit) |
| Re-addressable range | `0x6A`–`0x6F` (command `0x16`) |
| I²C speeds | 100 kHz (Sm), 400 kHz (Fm), 1 MHz (Fm+) |
| Logic levels | 3.3 V and 5 V tolerant on the bus (module has level shifting) |
| Addressing | 7-bit, standard I²C |
| Transaction style | One command per transaction |

The module is a **single-master peripheral**: it never clocks the bus on its own.
Every exchange begins with the master writing a command byte; reads use a
repeated START after that command byte.

### Transaction notation used in this wiki

```
W addr [ cmd, payload... ]        write transaction (STOP at end)
R addr [ cmd ] -> n bytes         write cmd, repeated START, read n bytes
```

The module uses **standard I²C clock stretching**: it holds SCL low only for the
few microseconds needed to copy a byte into RAM or stage a response — typically
**well under ~10 µs per byte**. This is normal, spec-compliant behaviour that
any I²C master must support. A `FORMAT` is a long *operation*, but it does not
hold SCL low for its duration; poll STATUS for completion. Host-specific
caveats are covered in
[Clock stretching and Raspberry Pi hosts](#clock-stretching-and-raspberry-pi-hosts).

### The two transaction shapes

1. **Command with payload (write).** Master writes the command byte followed by
   its payload, then STOPs. The module copies the payload into RAM and begins the
   operation asynchronously. `STOP` is what "publishes" a WRITE block; there is
   no separate "go" byte.
2. **Command with response (read).** Master writes only the command byte, issues
   a **repeated START**, then reads the response bytes. Reads that stream data
   (STATUS, CARD_INFO, READ_FILE, LIST_DIR, VERSION) are repeated until the
   module reports completion.

Some commands (`SAVEEEPROM`, `REBOOT`) take no payload and are sent as a bare
command byte + STOP.

### Clock stretching and Raspberry Pi hosts

The I²C host peripheral in **BCM2835 / BCM2836 / BCM2837 / BCM2711** — the
Broadcom BSC block used by Raspberry Pi 1, 2, 3, 4 and the matching Compute
Modules — has a **silicon bug** in its hardware handling of clock stretching.
A stretching slave such as this module can yield short reads, spurious NACKs
or timeouts on those hosts, even though it works correctly on other
controllers. This is a bug in the host silicon, not in the module.

- **Pi 5 / CM5:** no workaround needed. The RP1 southbridge uses **Synopsys
  DesignWare I²C** controllers, which handle clock stretching correctly.
- **Pi 4 and earlier:** switch to the bit-banged software I²C bus by adding
  this line to `/boot/config.txt` (Raspberry Pi OS Bookworm and later:
  `/boot/firmware/config.txt`), then reboot:

  ```ini
  dtoverlay=i2c-gpio
  ```

  The `i2c-gpio` driver is not affected by the Broadcom bug. It uses BCM pins
  2 (SDA) and 3 (SCL) by default; if the hardware bus is also enabled, either
  disable it with `dtparam=i2c_arm=off` or move the software bus to other pins.
  After rebooting, re-scan with `i2cdetect` and point your code at the new
  `/dev/i2c-N` device.

## 2. Command map

All values are hexadecimal command bytes. "R" means the command is followed by a
read; "W" means it is followed by a payload write.

### Legacy file family (simple, one-shot)

| Cmd | Name | Dir | Payload / response |
|---|---|---|---|
| `0x01` | `FILENAME` | W | Filename bytes; STOP stores the path |
| `0x02` | `WRITE_FILE` | W | Payload; create/overwrite, write, close in one op |
| `0x03` | `READ_FILE` | R | Opens the stored path and streams bytes via TX buffers |
| `0x04` | `APPEND_FILE` | W | Payload; append, write, close in one op |
| `0x05` | `FILE_SIZE` | R | Size (4 B LE) latched in `STATUS.result` — deprecated; `0x3F` is authoritative |
| `0x06` | `FILE_EXISTS` | R | `1` = exists, `0` = not found, in `STATUS.result` |
| `0x07` | `IS_DIRECTORY` | R | `1` = directory, `0` = file, in `STATUS.result` |
| `0x08` | `LIST_DIR` | R | Entry stream (see §6) |
| `0x09` | `MAKE_DIR` | W | Create directory at stored path |
| `0x0A` | `REMOVE_DIR` | W | Remove empty directory |
| `0x0B` | `REMOVE_FILE` | W | Delete file at stored path |
| `0x0E` | `CLOCK` (legacy `CLOCK_SET`) | R/W | W: 6 bytes `[year-2000, M, D, h, m, s]`, STOP applies; R: the same 6 bytes (see §7) |
| `0x0F` | `VERSION` | R | 3-line NUL-terminated banner, no clock (see §7) |

`0x0C` and `0x0D` are unused.

### Expansion pins and housekeeping

| Cmd | Name | Dir | Payload / response |
|---|---|---|---|
| `0x10` | `PA5_SET_MODE` | W | 1 B mode (`0` = digital output; valid modes per pin in §7) |
| `0x11` | `PA5_CONTROL` | W | Mode-dependent control value |
| `0x12` | `PA6_SET_MODE` | W | 1 B mode for logical pin ID 2 |
| `0x13` | `PA6_CONTROL` | W | Mode-dependent control value for ID 2 |
| `0x14` | `PA7_SET_MODE` | W | 1 B mode for logical pin ID 3 |
| `0x15` | `PA7_CONTROL` | W | Mode-dependent control value for ID 3 |
| `0x16` | `I2C_SET_ADDR` | W | 1 B new address (`0x6A`–`0x6F`) |
| `0x17` | `TEMP_READ` | R | 2-byte integer Kelvin (LE), rounded to whole K |
| `0x18` | `ADC_READ_PA5` | R | 12-bit ADC word |
| `0x19` | `ADC_READ_PA7` | R | Always `0xFF` — no ADC read command for ID 3 |
| `0x1A` | `SAVEEEPROM` | W | No payload; persist pin modes + I²C address |
| `0x1B` | `MODULE_CLOCK` | R | 4-byte LE measured CPU Hz (see §7) |
| `0x1C` | `PIN_STATE_READ` | R | Mask: PA5 = bit 0, ID 2 = bit 1, ID 3 = bit 2, PA4 = bit 3, PA0 = bit 4, PA1 = bit 5 |
| `0x1E` | `PIN_MODE_READ` | R | 6 bytes in wire order: PA5, ID 2, ID 3, PA0, PA1, PA4; mode 0..4, `0xFF` = absent (see §7) |
| `0x1F` | `VOLUME_NAME` | R | 16-byte NUL-terminated FAT volume label (see §7) |
| `0x45` | `CAPABILITIES` | R | 32-byte capability frame, CRC-16 in the last two bytes (see §7) |

### Expansion pins

The module breaks out six user pins. PA5, PA6 and PA7 use the original command
bytes; PA0, PA1 and PA4 add dedicated pairs, plus an ADC read for PA4.

| Cmd | Name | Dir | Payload / response |
|---|---|---|---|
| `0x32` / `0x33` | `PA0_SET_MODE` / `PA0_CONTROL` | W | 1 B mode / level |
| `0x34` | `ADC_READ_PA4` | R | 12-bit ADC word (PA4 / AIN24); `0xFFFF` on error |
| `0x35` / `0x36` | `PA1_SET_MODE` / `PA1_CONTROL` | W | 1 B mode / level |
| `0x37` / `0x38` | `PA4_SET_MODE` / `PA4_CONTROL` | W | 1 B mode / level |

Logical pin IDs are fixed: `PA0 = 0`, `PA1 = 1`, `PA6 = 2`, `PA7 = 3`, `PA4 =
4`, `PA5 = 5`. ID `7` is reserved. The six-pin layout is the only supported
layout. `PA6_SET_MODE`, `PA7_SET_MODE`, `PA6_CONTROL` and `PA7_CONTROL` are the
commands for IDs `2` and `3`.

The valid modes for each pin are reported by the `CAPABILITIES` frame (§7).
Read `pin_valid_modes[]` from that frame instead of assuming a pin's modes from
its logical ID.

### Asynchronous (streaming) protocol, revision 2

| Cmd | Name | Dir | Payload / response |
|---|---|---|---|
| `0x20` | `STATUS` | R | 12-byte status frame (see §3) |
| `0x21` | `OPEN_WRITE` | W | Filename bytes; create/truncate, open for write |
| `0x22` | `WRITE` | W | Payload block → module RX buffers |
| `0x23` | `READ` | W / R | Write: request block; read: drain one TX chunk |
| `0x24` | `CLOSE_FLUSH` | W | No payload; flush + close the open file |
| `0x25` | `OPEN_READ` | W | Filename bytes; open for reading |
| `0x28` | `FORMAT` | W | 1 B mode (`0` = auto, `1` = force FAT, `2` = force exFAT) — destructive |
| `0x29` | `CARD_INFO` | R | 24-byte card/volume snapshot (see §5) |
| `0x2F` | `REBOOT` | W | No payload; reboot the module |
| `0x39` | `CARD_PRESENT` | R | 1 byte: `1` while a card is inserted, `0` otherwise |
| `0x3C` | `SEEK` | W | 9 B: `offset` (8 B LE) + `origin` (1 B, `0` = start); STOP enqueues seek |
| `0x3D` | `TELL` | R | 8 B LE cursor position |
| `0x3E` | `OPEN_RDWR` | W | Filename bytes; open read/write without truncating, resume same-path cursor |
| `0x3F` | `FILE_SIZE64` | W / R | Filename bytes; STOP enqueues query, then read 8 B LE size |

`FORMAT` modes:

| Mode | Meaning |
|---|---|
| `0` | Auto: FAT16/FAT32 on cards up to 32 GiB, exFAT above 32 GiB |
| `1` | Force FAT (FAT16/FAT32) |
| `2` | Force exFAT |

All three modes destroy every file on the card. Mode `2` needs firmware with
exFAT support (`CAPABILITIES` bitmap B bit 8) and a card large enough for
exFAT (at least 512 MiB); older firmware NACKs the mode byte. Mode `0` chooses
exFAT above 32 GiB; use mode `2` to force exFAT on a smaller card. `FORMAT` is
long-running and uses its own 300 s timeout budget (§8); poll `STATUS` for
completion.

### Raw block mode (firmware v19.11+)

The module can present the card as a raw 512-byte-sector block device instead
of mounting a filesystem. Raw block mode is selected with `BLOCK_MODE` and is
reported in `CAPABILITIES` byte 21 (`0` = file mode, `1` = raw block mode).
See the [raw block mode guide](../docs/raw-block-mode.md) for the user-facing
workflow, safety warnings and examples.

| Cmd | Name | Dir | Payload / response |
|---|---|---|---|
| `0x50` | `RAW_READ_SECTOR` | W | 4 B LE LBA; read 512 B through the existing `READ` (`0x23`) drain |
| `0x51` | `RAW_WRITE_SECTOR` | W | One 516 B transaction: `[4 B LE LBA + 512 B data]` |
| `0x53` | `BLOCK_MODE` | W | 1 B target: `0` = file mode, `1` = raw block mode |

`0x52` is not implemented; do not send it. The raw sector size is fixed at
512 bytes. LBAs are zero-based and must be below the card's `sector_count`
from `CARD_INFO` (`0x29`).

**Switching modes (`0x53`).** In file mode, `BLOCK_MODE` flushes and closes an
open file, writes the target to module EEPROM slot 7 with a bounded wait,
rebuilds the capability frame, completes the operation, and reboots the
module. If the write fails, the old mode is kept and the operation reports an
error. A host waits for the module to reboot, then re-reads `CAPABILITIES`
until byte 21 equals the requested mode. The setting is persistent: it
survives power cycles until another `0x53` changes it. `BLOCK_MODE` is refused
while another operation, stream, or buffered RX/TX data is active.

**Reading a sector (`0x50`).** Send the command with the 4-byte little-endian
LBA. Remember `STATUS.opDone`, wait for it to advance, then drain exactly 512
bytes through `READ` (`0x23`) while `STATUS.txAvail > 0` or the state is
`TX_READY`, as with a file read. `0x23` never starts a file read in raw mode;
it only drains the staged sector.

**Writing a sector (`0x51`).** Send the command and the complete 516-byte
payload in one transaction (the payload fits the module's 516-byte RX block).
A short or oversized payload is rejected with `ERROR`/`INVALID`. Read
`STATUS.opDone` first, then poll until it advances; a card failure sets
`ERROR` with `CARD`. Wait for completion before sending another raw command.

**Mode separation.** File and raw commands are mutually exclusive:

- In raw mode, file, directory, `FORMAT`, `COPY` and free-space commands are
  NACKed at the command byte. `READ` (`0x23`) remains available only to drain a
  raw sector read.
- In file mode, `0x50` and `0x51` are NACKed at the command byte.
- Raw commands require a ready card and no open file, pending operation, or
  staged RX/TX data; otherwise they are NACKed or fail with `INVALID`.
- A host must read capability byte 21 before choosing file or raw calls, and
  re-read it after `0x53`. The MicroPython, CircuitPython and Qwiic Python
  libraries gate file and raw calls locally on the cached mode: a file call in
  raw mode or a raw call in file mode fails with `WRONG_MODE` (`11`) before any
  bus traffic.

Raw mode bypasses the module's filesystem. While raw mode is active, the
module's own file API is disabled: file commands are refused and host libraries
return `WRONG_MODE` (`11`) before bus traffic. The host owns the card and may
mount its own filesystem on the block device. Only one side owns the filesystem
at a time; never use the module file API and a host-mounted filesystem
concurrently. Raw mode persists in module EEPROM across power cycles. Switch
back to file mode with `BLOCK_MODE` `0` only after the host filesystem is
unmounted and synced, or when no host filesystem was mounted. Do not switch to
file mode while a host filesystem is mounted. Read capability byte 21
(`storage_mode`) before choosing file or raw calls, and re-read it after a mode
switch.

### File positioning, resume-open and 64-bit size (firmware v19.12+)

These commands add offset-based I/O to the asynchronous file API. `SEEK` and
`TELL` act on the module's active file; there is no handle byte. The four
commands are additive to protocol revision 2 and are advertised by bitmap A:
bit 2 (`SEEK`) gates `SEEK`, `OPEN_RDWR` and `FILE_SIZE64`; bit 3 (`TELL`)
gates `TELL`. Older firmware NACKs the command bytes.

| Cmd | Name | Dir | Payload / response |
|---|---|---|---|
| `0x3C` | `SEEK` | W | 9 B: `offset` (8 B LE) + `origin` (1 B, must be `0` = start) |
| `0x3D` | `TELL` | R | 8 B LE cursor position |
| `0x3E` | `OPEN_RDWR` | W | Filename bytes; STOP enqueues open read/write without truncating |
| `0x3F` | `FILE_SIZE64` | W / R | Filename bytes; STOP enqueues query, then read 8 B LE size |

**SEEK (`0x3C`).** Write the 9-byte payload and STOP; remember
`STATUS.opDone` first. Wait for `opDone` to advance and check the completion
state like any other operation.

| Condition | Result |
|---|---|
| No file open | `ERR_NO_FILE` (`1`) |
| Origin not `0`, or a payload that is not 9 bytes | `ERR_INVALID` (`5`) |
| Seek on an append handle | `ERR_INVALID` (`5`) |
| Seek while a read stream is active (read not drained to EOF) or TX data is staged | `ERR_INVALID` (`5`) |
| Seek past EOF on a write or read/write handle | `ERR_INVALID` (`5`); `offset == file size` is allowed |
| Seek past EOF on a read handle | permitted; the next read reports EOF with 0 bytes |
| Success | Cursor becomes `offset`; the next read or write starts there |

Only origin `0` (`START`) is defined. The origin byte stays in the frame,
reserved zero, so other origins can be added without a layout change.
`OPEN_WRITE` truncates, so a write handle cannot resume an existing file — use
`OPEN_RDWR` for resume.

**TELL (`0x3D`).** Read 8 bytes little-endian; the answer is the active file's
cursor, or the last cursor when no file is open. The cursor advances by bytes
written and by bytes prefetched into the TX buffers for reads, so it can be
ahead of the bytes the host has already drained. The module serves TELL from a
worker-published RAM snapshot; no card access is needed.

**OPEN_RDWR (`0x3E`).** Same path-and-STOP flow as `OPEN_WRITE` and `OPEN_READ`,
but opens read/write without truncating (a missing file is created). If the
path matches the previously open file, the preserved cursor is restored and
clamped to the current file size; a different path starts at offset 0. The
opened file accepts both `WRITE` (`0x22`) and `READ` (`0x23`).

**FILE_SIZE64 (`0x3F`).** Write the NUL-terminated path and STOP, wait for
`opDone` to advance, then read 8 bytes little-endian. It can size any file,
open or not, and returns `0` for a missing file (the same convention as
`0x05`). `0x05` `FILE_SIZE` remains available as a deprecated 32-bit query
through `STATUS.result`; `0x3F` is authoritative and the only size query that
reports files at or above 4 GiB.

**Queries with an open session.** `FILE_SIZE`, `FILE_SIZE64`, `FILE_EXISTS` and
`IS_DIRECTORY` do not change the session, cursor or read stream on the wire.
They still replace the sticky `STATUS.result` latch, so write-progress polling
(`result >= baseline + bytes`) is not reliable after a query until a queued
operation such as `CLOSE_FLUSH` clears the latch; a size query of a file open
for writing also reports its last closed size (0 for a new file) until
`CLOSE_FLUSH`.

**Host query guard during a writable streaming session.** Revision 2 host
libraries refuse `FILE_SIZE`, `FILE_SIZE64`, `FILE_EXISTS` and `IS_DIRECTORY`
locally with `INVALID` and no I²C traffic while a writable streaming session is
open (a file opened for write or read/write, not append, not read-only and not
an active read-only stream). This keeps the commit counter in `STATUS.result`
unambiguous for `sync()`. A query on a read-only handle, an append handle, or
after the read stream has taken over the handle is allowed. This is a host-side
guard; the wire protocol and revision number are unchanged, and a future
revision may separate the commit counter from the generic query latch.

**Cursor lifetime.** One cursor belongs to the module's active file: set to 0
by `OPEN_WRITE`, `OPEN_READ`, `OPEN_RDWR` on a new path and `FORMAT`; restored
(clamped to file size) by `OPEN_RDWR` on the same path; preserved by
`CLOSE_FLUSH` and idle auto-close; advanced by writes and read prefetch; set
to the seek target by `SEEK`.

**Host libraries and lazy reads.** `open_read()` does not send `READ` until the
first read call, so `open_read()` → `seek()` → `read()` works.
`open_read_write()` (`0x3E`) opens a read/write handle without truncating and
behaves the same way, allowing reads and writes on one handle. `seek()` accepts
origin `0` only, rejects a closed handle locally with `ERR_NO_FILE` and other
invalid arguments with `ERR_INVALID`, and returns the module's error for a
refused seek. Host libraries cache the last known cursor and refresh it with
`TELL` when the cache is invalid or after an idle gap of 5 s; `tell()` always
queries the module.

In raw block mode all four commands are NACKed at the command byte, like the
other file commands.

### Bit-bang engine

| Cmd | Name | Dir | Payload |
|---|---|---|---|
| `0x2B` | `BITBANG_SET_MODE` | W | 1 B pin ID: PA5 = `5`, ID 2 = `2`, ID 3 = `3` |
| `0x2C` | `BITBANG_BUFFER` | W | `[offL, offH, len, ...data]` into the 256 B workspace |
| `0x2D` | `BITBANG_EXECUTE` | W | 1 B profile: `1` = NeoPixel, `2` = script |
| `0x2E` | `BITBANG_CLEAR` | W | No payload; zero workspace + length mark |

Pin IDs are the **module port numbers** (`PA5 = 5`, `PA6 = 2`, `PA7 = 3`), not
the connector pin positions. `BITBANG_SET_MODE` selects the data pin but
does **not** set its direction — use the `SET_MODE` commands (`0x10`/`0x12`/
`0x14`) with mode `0` for that.

## 3. STATUS frame (the heartbeat of every operation)

`R addr [0x20] -> 12 bytes`, little-endian multi-byte fields:

| Offset | Size | Field | Meaning |
|---|---|---|---|
| 0 | 1 | `rev` | Protocol revision (`2` for rev 2) |
| 1 | 1 | `state` | One of `MICROSDEXP_ST_*` (below) |
| 2 | 1 | `opDone` | Sequence number of the last completed operation |
| 3 | 1 | `error` | One of `MICROSDEXP_ERR_*` (below) |
| 4 | 2 | `rxFree` | Free bytes in the RX buffer (LE) |
| 6 | 2 | `txAvail` | Staged bytes waiting in the TX buffer (LE) |
| 8 | 4 | `result` | Latched result (LE); sticky until the next op |

### `state` values

| Value | Name | Meaning |
|---|---|---|
| 0 | `IDLE` | No active storage operation |
| 1 | `ACCEPTED` | Request/payload safely copied into RAM |
| 2 | `BUSY_RX` | RX buffers occupied, being consumed |
| 3 | `BUSY_SD` | The module is servicing the SD card / SPI |
| 4 | `TX_READY` | Response bytes staged for the master |
| 5 | `COMPLETE` | Last operation finished successfully |
| 6 | `ERROR` | Last operation failed (see `error`) |
| 7 | `OVERFLOW` | RX buffering exceeded; accepted bytes preserved |

### `error` values

| Value | Name | Meaning |
|---|---|---|
| 0 | `NONE` | No error |
| 1 | `NO_FILE` | Read/write with no file open |
| 2 | `OPEN` | OPEN failed (invalid path) |
| 3 | `CARD` | Filesystem/card failure |
| 4 | `QUEUE` | Request queue full; request rejected |
| 5 | `INVALID` | Malformed request |
| 6 | `OVERFLOW` | RX buffers full; bytes were NACKed |

### `opDone` and `result` — the two rules that matter most

> **1. ACK ≠ committed.** An ACK on a WRITE means "copied into RAM", never "on
> the card". Before submitting an operation, read `STATUS.opDone` and remember
> it. Then poll STATUS until `opDone` advances (it is an 8-bit counter that
> wraps). Only then did the operation actually finish.
>
> **2. `result` is a sticky latch.** Queries (`FILE_SIZE`, `FILE_SIZE64`,
> `FILE_EXISTS`, `IS_DIRECTORY`) and the write-commit counter report through
> `STATUS.result`. Read it *after* the op completes; it holds until the next
> operation starts. For a write, `result` is the cumulative byte count committed
> to the card — wait until `result >= baseline + bytes_written` before declaring
> success. Host libraries refuse those metadata queries during a writable
> streaming session so the counter cannot be replaced by a query result.

Those two rules are the complete completion algorithm: wait for `opDone` to
advance, then read `result`.

### Durability and interrupted operations

- `CLOSE_FLUSH` (`0x24`) flushes the module's write buffers, commits the written
  bytes to the card and closes the open file. Host `sync()` waits for the
  committed byte count without closing; host `close()` waits for commit and then
  sends `CLOSE_FLUSH`. Both wait for `opDone` and the commit count before
  reporting success. If no bytes were written in the current streaming write
  session and an error is already latched (for example from a refused seek),
  `sync()` returns success without polling and keeps the latched error; `close()`
  still performs the close barrier. While an asynchronous operation is pending,
  `sync()` refuses locally with `INVALID` and sends no transaction.
- A successful commit means the module has written and closed its side of the
  file. It is not a power-failure transaction guarantee: the SD card may still
  be finishing internal flash programming, and power loss during a directory or
  FAT metadata update can damage the filesystem and may require filesystem
  repair or a reformat.
- `APPEND_FILE` (`0x04`) opens the file, appends its payload and closes the file
  in one operation, so each append chunk is committed independently. Host append
  helpers split payloads larger than the chunk limit into several commands. If a
  bus, card or power failure interrupts a multi-chunk append or a streaming
  write, the chunks already committed stay in the file as a committed prefix;
  the uncommitted remainder is lost and the call reports an error.
- The protocol defines no automatic filesystem repair or rollback. An
  application that needs an all-or-nothing update must use a staged, checksummed
  file and validate it on read.

## 4. Little-endian convention

Every multi-byte field on the wire is **little-endian**: low byte first. For
example, a file size of `0x00000400` (1024) appears as `00 04 00 00`.

## 5. CARD_INFO frame

`R addr [0x29] -> 24 bytes`, all little-endian:

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | `mounted` — `1` = card mounted |
| 1 | 1 | `fat_type` — `0` unmounted, `12`/`16`/`32` FAT12/16/32, `64` exFAT |
| 2 | 1 | `card_type` — card class (SDSC, SDHC, …) |
| 3 | 1 | reserved (`0`) |
| 4 | 4 | `sector_count` |
| 8 | 4 | `free_clusters` |
| 12 | 2 | `err_code` |
| 14 | 2 | `err_data` |
| 16 | 4 | `cluster_count` |
| 20 | 4 | `sck_hz` — negotiated card SPI clock in Hz |

`sck_hz` is the single best predictor of throughput: cards that negotiate
10 MHz reach roughly 30–33 KiB/s at a 1 MHz I²C bus, while cards limited to
1 MHz sit near 18 KiB/s. Check it before assuming the bus is the bottleneck.

## 6. Stream formats

### Directory listing (`LIST_DIR`, `0x08`)

After the op completes, drain the TX buffer. Each entry is:

```
'F' or 'D'   (1 byte: file or directory)
name         (NUL-terminated string)
size         (4 bytes LE; 0 for directories)
```

The stream ends with a single `0xFF` byte. An empty directory produces just
`0xFF`. A missing path or a file used as a directory produces `ERROR` with no
stream at all.

### File read stream (`READ_FILE` `0x03` / `READ` `0x23`)

Bytes are staged in two staggered 128-byte TX buffers. Request up to 256 bytes
per drain (the module can stage that much across both buffers), then poll STATUS
and keep draining while `state == TX_READY` / `txAvail > 0`. The stream ends when
`state == COMPLETE` (EOF) or `ERROR`.

## 7. Identification, date/time, clock and pin-mode reads

### VERSION (`0x0F`) — firmware banner

`R addr [0x0F] -> up to 112 bytes`

The module answers with a fixed 112-byte, NUL-terminated buffer holding a
**3-line banner with no clock**:

```
v<version>
I2C microSD Expansion
Copyright (C) 2026 syntax1269@gmail.com
```

Read up to the first NUL, strip trailing whitespace and keep the internal
newlines. There is no clock line and no token to scan for: the whole banner is
the answer. Each host library exposes it through its version or information
call.

### CLOCK (`0x0E`) — software RTC date/time / RTC

`W addr [0x0E] [year-2000, month, day, hour, minute, second]` (6 bytes, STOP
applies) \
`R addr [0x0E] -> the SAME 6 bytes`

This is **a software RTC used for FAT file timestamps; it keeps advancing once
set**. Set it at startup (from an RTC, NTP or the host clock). On boot the module
defaults to `2026-11-01 00:00:00`, i.e. `[26, 11, 1, 0, 0, 0]` on the wire. The
year byte is an offset from 2000, so the representable range is 2000–2255.
Reading returns the same six bytes in the same order.

The command is bidirectional. Host libraries validate the fields locally,
convert the full year to `year - 2000`, and reject out-of-range values without
bus traffic. A read helper returns the six fields; a short reply is an invalid
frame.

### MODULE_CLOCK (`0x1B`)

`R addr [0x1B] -> 4 bytes` little-endian measured CPU frequency in Hz, e.g.
`20000000`. The clock used to be the first line of the banner; it now has its
own command. This is the measured CPU frequency, not the calendar RTC.

### CAPABILITIES (`0x45`)

`R addr [0x45] -> 32 bytes` describes what the firmware implements, so a host can
reject an unsupported operation locally instead of waiting for a NACK. Firmware
that predates this command answers with a NACK: assume the baseline legacy
commands and no optional features.

| Offset | Size | Field | Meaning |
|---|---|---|---|
| 0 | 1 | `rev` | protocol revision, `2` |
| 1 | 1 | `fw_major` | firmware major version |
| 2 | 1 | `fw_minor` | firmware minor version |
| 3 | 1 | `fw_patch` | firmware patch version |
| 4 | 4 | `features_a` | bitmap A, little-endian (commands) |
| 8 | 4 | `features_b` | bitmap B, little-endian (algorithms and modes) |
| 12 | 2 | `max_path` | longest path in bytes, not counting the NUL |
| 14 | 2 | `max_rx_block` | largest write block accepted in one command |
| 16 | 2 | `max_tx_block` | largest single read block |
| 18 | 1 | `expansion_pin_count` | pins this board breaks out |
| 19 | 1 | `card_detect_present` | `0` or `1` |
| 20 | 1 | `max_open_files` | files that may be open at once |
| 21 | 1 | `storage_mode` | `0` = file mode, `1` = raw block mode |
| 22 | 1 | `max_name_bytes` | per-component name limit |
| 23 | 1 | `pin_name_scheme` | pin label scheme; always `1` (see below) |
| 24 | 1 | `pin_valid_modes[0]` | valid-mode mask for wire slot 0 (PA5) |
| 25 | 1 | `pin_valid_modes[1]` | valid-mode mask for slot 1 (PA6) |
| 26 | 1 | `pin_valid_modes[2]` | valid-mode mask for slot 2 (PA7) |
| 27 | 1 | `pin_valid_modes[3]` | valid-mode mask for slot 3 (PA0) |
| 28 | 1 | `pin_valid_modes[4]` | valid-mode mask for slot 4 (PA1) |
| 29 | 1 | `pin_valid_modes[5]` | valid-mode mask for slot 5 (PA4) |
| 30 | 2 | `crc16` | CRC-16/CCITT-FALSE over bytes 0..29, little-endian |

A frame whose `rev` is not 2, whose CRC does not match, whose `storage_mode` is
outside 0..1, or whose `max_name_bytes` is 0 is invalid: discard it and treat the
module as a baseline one rather than trusting any field.

`storage_mode` (byte 21) reports the active storage mode. After a `BLOCK_MODE`
(`0x53`) switch the module reboots and rebuilds the frame with the new value;
hosts must re-query `CAPABILITIES` and check byte 21 before issuing file or raw
commands. Host libraries cache the frame and refresh it after `begin()`,
`reboot()` and `set_block_mode()`.

#### Pin names and valid modes (bytes 23–29)

`pin_name_scheme` is always `1`. The six wire slots in `PIN_MODE_READ` order
are PA5, PA6, PA7, PA0, PA1, PA4. A host normalizes any other value to scheme
`1` and the same six names; no other pin layout is supported.

Each `pin_valid_modes[i]` byte is a bitmask of the modes that pin accepts in
`SET_MODE` and reports in `PIN_MODE_READ`:

| Bit | Mode |
|---|---|
| 0 | `0` = digital output |
| 1 | `1` = PWM output |
| 2 | `2` = digital input |
| 3 | `3` = input with pull-up |
| 4 | `4` = analog input |

Bits 5–7 are reserved and read `0`; hosts ignore them. A mask of `0x00` means
the slot is absent or has no advertised mode. A conforming module reports
`0x00` for slots at or above its own `expansion_pin_count`; when a frame
advertises a non-zero mask in any slot, the host keeps every advertised mask
and does not re-zero slots above the count. A host can therefore check
whether a pin exists and whether a mode is valid before it sends traffic:
`(pin_valid_modes[slot] & (1 << mode)) != 0`.

Examples:

| Mask | Valid modes |
|---|---|
| `0x1F` | all five modes |
| `0x1D` | digital output, digital input, input pull-up, analog input — no PWM |
| `0x0F` | digital output, PWM, digital input, input pull-up — no analog input |
| `0x0D` | digital output, digital input, input pull-up — digital only |
| `0x00` | absent / none |

The six-pin hardware table is `pin_name_scheme = 1` and masks
`1F 1D 1D 0D 0F 1F`: PA5 all modes; PA6 and PA7 digital + analog input, no PWM;
PA0 digital only; PA1 digital + PWM; PA4 all modes.

**Pre-extension frames.** Firmware that does not yet fill bytes 23–29 reports
all seven bytes as zero. If all six `pin_valid_modes[]` bytes are zero, a host
uses the fallback for the frame's `expansion_pin_count`:

| `expansion_pin_count` | Scheme | Masks |
|---|---|---|
| 6 | `1` | `1F 1D 1D 0D 0F 1F` |
| any other value | `1` | `00 00 00 00 00 00` |

This keeps older firmware usable, including v19.9.50, whose pin table matches
the six-pin row. For any other `expansion_pin_count`, every slot is absent and
the host refuses pin-mode and PWM calls locally. When a frame advertises a
non-zero mask in any slot, the frame is authoritative for all six slots,
regardless of `expansion_pin_count`: the fallback is not used and every slot
keeps its advertised mask. A conforming module reports `0x00` for slots at or
above its own `expansion_pin_count`; the host does not re-zero them. A host
always stores `pin_name_scheme = 1`; any other scheme byte in the frame is
normalized to `1`.

**No capability frame.** When `CAPABILITIES` is not implemented (NACK) or the
frame is discarded as invalid, a host assumes the baseline command set and uses
scheme `1` with mask `1F` for every slot: every pin ID accepts every mode
`0..4` locally, and the module remains the authority on whether it executes the
command.

Bitmap A, the commands the firmware implements (wire bit numbers):

| Bit | Feature |
|---|---|
| 0 | `RENAME` |
| 1 | `ATOMIC_REPLACE` |
| 2 | `SEEK` (`0x3C`) — also gates `OPEN_RDWR` (`0x3E`) and `FILE_SIZE64` (`0x3F`) |
| 3 | `TELL` (`0x3D`) |
| 4 | `CRC16` |
| 20 | `RAW_READ_SECTOR` (`0x50`) |
| 21 | `RAW_WRITE_SECTOR` (`0x51`) |
| 23 | `BLOCK_MODE` (`0x53`) |
| 24 | `CARD_PRESENT` |
| 25 | `CRC32` |
| 27 | `COPY_PROGRESS` |

Bitmap B, algorithms, modes and features that are not commands (wire bit
numbers):

| Bit | Feature |
|---|---|
| 0 | `PKT_CRC16` — packet CRC-16 |
| 1 | `FILE_CRC32` — file CRC-32 |
| 4 | `BLOCK_MODE_PERSIST` — EEPROM persistence for raw block mode |
| 5 | `BLOCK_ERASE_IOCTL` — block erase ioctl (not advertised) |
| 6 | `UTF8_NAMES` — paths may carry non-ASCII UTF-8 bytes |
| 7 | `TWO_OPEN_FILES` — two simultaneous open files |
| 8 | `EXFAT` — exFAT volume support |
| 10 | `NEO_LOOP` — bit-bang NeoPixel loop profile (`0x2B`–`0x2E`, profile `0x03`) |

Every number in both tables is a **wire bit number**: bit N is `1 << N` in
that bitmap's 32-bit `features_a` or `features_b` value from the frame. The
legacy `supports(mask)` helper in the Arduino, ESP-IDF, Zephyr, CircuitPython,
MicroPython and Qwiic Python ports applies one fixed mapping: `mask < 1 << 16`
tests bitmap A at those bit numbers, and `mask >= 1 << 16` tests bitmap B at
bit `mask >> 16`. In the C ports (Arduino, ESP-IDF, Zephyr) the
`MICROSDEXP_CAPB_*` constants are therefore bitmap B bit N shifted to
`1 << (16 + N)` for that helper; in the Python ports
`MICROSDEXP_CAPB_BLOCK_MODE_PERSIST` is the wire mask `1 << 4`, tested
directly against `features_b`. That helper cannot address bitmap A bits
16..31 because their masks collide with bitmap B bits 0..15; use the
per-bitmap helpers instead: `supportsA(CapABit)` and `supportsB(CapBBit)` in
Arduino and ESP-IDF (typed enumerations carrying the wire-bit masks),
`microsdexp_supports_a()` and `microsdexp_supports_b()` in Zephyr, or
`supports_a(bit)` and `supports_b(bit)` in the Python ports. Bitmap B bits are
tested with their wire masks there (`supportsB(CapBBit::EXFAT)` or
`supports_b(1 << 8)`).

`BLOCK_MODE_PERSIST` means `BLOCK_MODE` (`0x53`) persists the selected mode in
EEPROM; both it and the raw command bits (`RAW_READ_SECTOR`,
`RAW_WRITE_SECTOR`, `BLOCK_MODE`) must be set before a host offers raw block
mode.

`NEO_LOOP` moved from bitmap B bit 6 to bit 10 in firmware v18.12.81 and
v19.9.2: bit 6 is `UTF8_NAMES` here and in every host header, and no bit
carries two meanings. A frame from v18.12.80 or older reports `NEO_LOOP` on
bitmap B bit 6, where this table puts `UTF8_NAMES` — a firmware defect fixed in
v18.12.81, not a host bug.

Reserved bits read `0` and must be ignored, so a host that tests only the bits it
knows keeps working against newer firmware. A reserved bit can still arrive
set (v18.12.80 set bitmap B bit 6), so never infer "unsupported" from a bit you
do not understand.

### Baseline requirements versus optional capabilities

**Mandatory for every protocol-revision-2 implementation (baseline):**

- Command framing and the one-command-per-transaction rule in §1–§2.
- STATUS parsing, `opDone`/`result` handling, error mapping and timeout
  scaling in §3, §8 and §9.
- File, directory and query commands in the reference command table that are
  marked baseline; they do not depend on an optional capability bit.
- `CAPABILITIES` (`0x45`) with CRC-16 when the firmware advertises the
  command, including the documented fallback when the frame is absent or
  invalid.
- Length and syntax checks before I2C, including empty and overlong path
  rejection, and the path rules in §9.

**Optional or firmware/hardware-dependent:** every capability bit listed in
bitmap A and bitmap B below is optional. A host must not infer one from
`revision == 2`; test the specific bit and use its fallback when it is clear.

| Capability | Fallback when the bit is clear |
|---|---|
| `RENAME` (A0), `ATOMIC_REPLACE` (A1) | Refuse the helper locally with `UNSUPPORTED` before bus traffic; use the baseline remove/create sequence only where the application accepts its non-atomic result. |
| `SEEK` (A2), `TELL` (A3) | Refuse positioning helpers locally with `UNSUPPORTED`; close and reopen a file for sequential access. `SEEK` also gates `OPEN_RDWR` and `FILE_SIZE64`. |
| `CRC16` (A4), `CRC32` (A25), `FILE_CRC32` (B1), `PKT_CRC16` (B0) | Refuse the checksum helper locally with `UNSUPPORTED` or compute a checksum over data the host already reads; baseline frames are unchanged. |
| `RAW_READ_SECTOR` (A20), `RAW_WRITE_SECTOR` (A21), `BLOCK_MODE` (A23), `BLOCK_MODE_PERSIST` (B4) | Refuse raw helpers locally with `UNSUPPORTED` or `WRONG_MODE`; raw mode requires all four bits together. Use file mode only. |
| `CARD_PRESENT` (A24) | Treat card presence as unavailable; rely on STATUS/CARD_INFO errors from baseline commands. |
| `COPY_PROGRESS` (A27) | Do not report copy progress; wait for completion with the baseline STATUS polling path. |
| `BLOCK_ERASE_IOCTL` (B5, not advertised) | Refuse block erase ioctl locally; do not send an unadvertised command. |
| `UTF8_NAMES` (B6) | Treat names as byte-ASCII; host passes bytes unchanged and expects `OPEN`/`ERR_OPEN` for non-ASCII names the module cannot handle. |
| `TWO_OPEN_FILES` (B7) | Keep one file open at a time; refuse a second open locally. |
| `EXFAT` (B8) | Refuse `FORMAT` mode `2` locally with `UNSUPPORTED`; use FAT modes. |
| `NEO_LOOP` (B10) | Refuse the loop profile locally with `UNSUPPORTED`; refresh NeoPixel frames from the host. |

**Missing, malformed or future capability frames:** a NACK, a short frame, a
bad CRC, an unsupported `rev` (other than `2`), an out-of-range `storage_mode`
or a zero `max_name_bytes` discards the frame and uses the documented baseline
fallback (in particular, no optional feature is enabled). Reserved bits read
`0` and are ignored; a reserved bit set in a frame never enables a feature.
Unknown capability revisions are treated as revision 2 baseline plus only the
bits defined by this reference.

**Mutually exclusive storage modes:** file and raw storage modes are exclusive;
see the [raw block mode guide](../docs/raw-block-mode.md). Host libraries with a
raw API refuse file calls locally with `WRONG_MODE` when cached capability
byte 21 is `1`, and refuse raw calls in file mode with `WRONG_MODE` or
`UNSUPPORTED` before bus traffic. Host libraries without a raw API still refuse
file, directory, query, format and positioning calls when cached byte 21
reports raw mode.

`UTF8_NAMES` (bitmap B bit 6) reports whether the module's FAT layer accepts
non-ASCII bytes as UTF-8. No firmware sets it: v18.12.81 and v19.9.2 clear it (frames up to v18.12.80 set it without implementing the
path), and while it is clear a path containing a byte ≥ 0x80 fails `OPEN`
with `ERR_OPEN`. Test the bit rather than infer the capability from the
module model: the module firmware is the intended carrier for this change.

**Identification versus features.** For the firmware version the `VERSION`
banner is authoritative; the frame's `fw_major`/`fw_minor`/`fw_patch` bytes come
from the same build macros but were hand-maintained before v18.12.81 / v19.9.2 (v18.12.80 reported `18.12.61`). For what the module can do, this
frame is authoritative.

### PIN_MODE_READ (`0x1E`)

`R addr [0x1E] -> 6 bytes`, one byte per pin in wire-slot order:

| Byte | Pin | Logical pin ID |
|---|---|---|
| 0 | PA5 | `5` |
| 1 | PA6 | `2` |
| 2 | PA7 | `3` |
| 3 | PA0 | `0` |
| 4 | PA1 | `1` |
| 5 | PA4 | `4` |

Each byte holds the configured mode: `0` DIGITAL_OUTPUT, `1` PWM_OUTPUT,
`2` DIGITAL_INPUT, `3` INPUT_PULLUP, `4` ANALOG_INPUT. `0xFF` means the pin is
**not present on the board**. Host libraries expose either a single-pin query or
a six-byte read; absent pins still read as `0xFF`. The six-pin labels are fixed;
`PIN_MODE_READ` itself has no names.

### VOLUME_NAME (`0x1F`)

`R addr [0x1F] -> 16 bytes`, a NUL-terminated FAT volume label (11 characters
max). An all-zero buffer means no label.

## 8. Timeout scaling

The module's operation timeout scales with the I²C clock:

```
timeout = base * 100000 / scl_hz
```

but is **never shorter than `base`** (processing time does not track the bus clock).
Below 50 kHz the timeouts are doubled; the ceiling is 120 s. `FORMAT` is the
exception and uses its own 300 s budget. Note that per NXP UM10204 the "Standard
mode" range starts at 0 Hz and I²C uses static logic — arbitrarily low clocks are
valid and do not lose data. (The spec calls ≤100 kHz "Sm", never "Low-Speed".)

## 9. Paths

A path is a NUL-terminated byte string handed to the module's filesystem layer.
The host library checks length and syntax; the module owns name matching,
directory traversal and FAT bookkeeping. Hosts send the bytes they were given:
no case folding, no separator rewriting, no short-name generation.

### 9.1 Syntax

| Rule | Behaviour |
|---|---|
| Separator | `/` only. A backslash is an ordinary filename character, never a separator, and is passed through unchanged. |
| Root | Implicit, and a leading `/` is optional: `DIR/FILE` and `/DIR/FILE` address the same entry. `/` alone is the root path. |
| Directory marker | A trailing `/` means directory: `LOGS` and `LOGS/` address the same directory. A leading or trailing `/` is preserved on the wire. |
| Length | At most the module's reported `max_path` — 259 bytes on current firmware — counted in encoded bytes, not characters, and not counting the NUL. A 259-byte path is accepted; a 260-byte path is rejected before any I²C traffic. |
| Encoding | Hosts pass bytes through untouched and never transliterate, fold case or normalise. The module's FAT layer is byte-ASCII: with `UTF8_NAMES` (bitmap B bit 6) clear — every v18 firmware — a path containing a byte ≥ 0x80 fails `OPEN` with `ERR_OPEN`. Firmware that sets the bit accepts well-formed UTF-8; malformed byte sequences stay refused either way. |
| Empty path | Rejected by the host (`OPEN`/`INVALID`) with zero bus writes. |
| Dot segments | `.` and `..` are sent unchanged and are not resolved or normalised by the host; they are not part of the protocol contract, so build absolute paths from the card root. |
| Invalid components | Hosts validate length and NUL bytes before I²C; other component content is sent unchanged and the module answers `OPEN`/`INVALID` as defined. |

### 9.2 Two names per entry

FAT gives every entry an 8.3 short name, and an entry whose name does not fit 8.3
gets a long name as well. A file created through the module therefore has:

| Name | Who chooses it | Example | Comparison |
|---|---|---|---|
| Long name (LFN) | you, in the path of the creating operation | `sensor-2026-12-04.csv` | matched as stored; spell it exactly, case included |
| Short name (SFN) | the filesystem | `SENSOR~1.CSV` | 8.3 comparison, case-insensitive |

The short name is generated, never chosen: the base is cut to six characters,
characters 8.3 rejects are dropped, letters are uppercased, a `~N` counter is
appended (starting at `1`, incrementing while the name is taken in that
directory), and the extension is the first three characters after the last dot.
Both names address the same entry, which is how an 8.3-only client — for example
the Arduino `Tinyi2cStorage` build — reaches a long-named file.

Because it is derived, an alias is not stable: renaming or deleting a file frees
a number that the next file created in that directory can claim. Never cache an
alias, write it into a config file, or rely on it across power cycles.

A listed name is only as good as the module's name handling. While `UTF8_NAMES`
(bitmap B bit 6) is clear — every v18 firmware — `LIST_DIR` renders a character
at or above 0x80 as `?`, so a name read back from a listing is not always a name
that can be opened. Build paths from names the module itself created, or from
ASCII you chose.

### 9.3 Case

- **8.3 names compare case-insensitively.** `HELLO.TXT`, `hello.txt` and
  `Hello.Txt` all reach the same entry.
- **Long names are matched as stored.** Spell them exactly as they were created,
  and prefer the spelling returned by `LIST_DIR` over one built by hand.
- **Non-ASCII names compare byte for byte.** Treat them as case-sensitive, and
  keep one Unicode normal form: composed and decomposed `é` are different names.
- **Hosts never fold case.** A port that uppercases or lowercases a path before
  sending it makes the same call behave differently in different languages,
  which is the one thing the shared protocol exists to prevent.

### 9.4 What each side owns

| Concern | Host library | Module |
|---|---|---|
| Length and syntax | checks before I²C, rejects locally | reports `OPEN` for a path it cannot use |
| Case folding | never | 8.3 comparison only |
| Short-name generation | never | FAT layer, on create |
| Directory traversal | never — `/` is opaque to the host | yes |
| Listing names | may truncate to its buffer (64 B on Arduino) | returns the stored name |


