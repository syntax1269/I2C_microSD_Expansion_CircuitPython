# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""Seek, tell, resume-open and 64-bit size on one file.

What you will learn
    * how ``open_read_write()`` opens an existing file without truncating it
      and resumes the module's preserved cursor for the same path;
    * how ``seek(offset)`` moves the cursor to an absolute byte offset and
      ``tell()`` asks the module where the cursor really is (``position()``
      returns the cached value);
    * how overwriting four bytes in the middle keeps the file's length;
    * how ``file_size64_checked()`` reports the size as a 64-bit number;
    * how capability byte 21 (``current_storage_mode``) reports the active
      mode: ``0`` = file mode, ``1`` = raw block mode. In raw mode the file
      API fails with ``WRONG_MODE`` (11) before any bus traffic.

What you need
    * an I²C microSD Expansion module with a FAT16/FAT32/exFAT card,
    * a CircuitPython board with a free ``busio.I2C`` bus.

What you should see on the serial console
    storage mode: 0 (0=file, 1=raw)
    size: 16 bytes
    resumed cursor: 16
    seek(8) -> tell: 8, position: 8
    cursor after close: 12
    read at 8: b'LATE'
    read at 12: b'CDEF'
    size after in-place write: 16 bytes
    whole file: b'01234567LATECDEF'
    OK - SEEK/TELL/OPEN_RDWR/FILE_SIZE64 work

Safety
    * Raw mode persists in module EEPROM across power cycles. If the module
      is already in raw mode, switch it back to file mode with
      ``set_block_mode(0)`` from a host with no mounted filesystem first; this
      example only reads and writes files in file mode.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

PATH = "/POSDEMO.TXT"
INITIAL = b"0123456789ABCDEF"
PATCH = b"LATE"
EXPECTED = b"01234567LATECDEF"
SIZE = 16

# ---------------------------------------------------------------------------
# 1. Create the I²C bus and probe the module.
#
# board.SCL / board.SDA exist on most CircuitPython boards. The ESP32 DevKitC
# does not define them, so fall back to its wiring: SCL=GPIO22, SDA=GPIO21.
# ---------------------------------------------------------------------------
SCL_PIN = getattr(board, "SCL", getattr(board, "IO22", None))
SDA_PIN = getattr(board, "SDA", getattr(board, "IO21", None))
i2c = busio.I2C(SCL_PIN, SDA_PIN, frequency=400000)
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)

if not microSDexp.begin():
    raise SystemExit("module not found (error %r)" % microSDexp.last_error)

# ---------------------------------------------------------------------------
# 2. Check the storage mode before touching a file.
#
# CAPABILITIES byte 21 is the authoritative mode. While it is not 0 the
# driver refuses file calls locally with WRONG_MODE (11); no command reaches
# the module.
# ---------------------------------------------------------------------------
caps = microSDexp.capabilities()
if caps is None:
    raise SystemExit("capabilities unavailable (error %r)" % microSDexp.last_error)

print("storage mode: %d (0=file, 1=raw)" % caps.current_storage_mode)
if caps.current_storage_mode != 0:
    raise SystemExit(
        "module is in raw block mode; switch it back with set_block_mode(0) "
        "from a host with no mounted filesystem first"
    )

# ---------------------------------------------------------------------------
# 3. Create the 16-byte file and check its 64-bit size.
# ---------------------------------------------------------------------------
if not microSDexp.open_write(PATH):
    raise SystemExit("open_write failed (error %r)" % microSDexp.last_error)
if microSDexp.write(INITIAL) != SIZE:
    raise SystemExit("write failed (error %r)" % microSDexp.last_error)
if not microSDexp.close():
    raise SystemExit("close failed (error %r)" % microSDexp.last_error)

ok, size = microSDexp.file_size64_checked(PATH)
if not ok or size != SIZE:
    raise SystemExit("file_size64 failed (error %r)" % microSDexp.last_error)
print("size: %d bytes" % size)

# ---------------------------------------------------------------------------
# 4. Reopen without truncating and read the resumed cursor.
#
# OPEN_RDWR (0x3E) keeps the bytes and resumes the module's preserved cursor
# for the same path (clamped to the file size). TELL asks the module for the
# real number instead of assuming it.
# ---------------------------------------------------------------------------
if not microSDexp.open_read_write(PATH):
    raise SystemExit("open_read_write failed (error %r)" % microSDexp.last_error)
cursor = microSDexp.tell()
if cursor is None:
    raise SystemExit("tell failed (error %r)" % microSDexp.last_error)
print("resumed cursor: %d" % cursor)

# ---------------------------------------------------------------------------
# 5. Seek to offset 8 and overwrite four bytes in place.
#
# Only origin 0 (start) is defined. position() returns the cached cursor;
# tell() always queries the module.
# ---------------------------------------------------------------------------
if not microSDexp.seek(8):
    raise SystemExit("seek failed (error %r)" % microSDexp.last_error)
cursor = microSDexp.tell()
if cursor is None:
    raise SystemExit("tell after seek failed (error %r)" % microSDexp.last_error)
print("seek(8) -> tell: %d, position: %d" % (cursor, microSDexp.position()))

if microSDexp.write(PATCH) != len(PATCH):
    raise SystemExit("write at offset failed (error %r)" % microSDexp.last_error)
# TELL reads the worker's published cursor snapshot; it moves when the write
# is committed, so close() first and then ask.
if not microSDexp.close():
    raise SystemExit("close failed (error %r)" % microSDexp.last_error)
cursor = microSDexp.tell()
if cursor is None:
    raise SystemExit("tell after close failed (error %r)" % microSDexp.last_error)
print("cursor after close: %d" % cursor)

# ---------------------------------------------------------------------------
# 6. Read the patched bytes at offsets 8 and 12.
#
# A read handle primes its stream on the first read(), so seek() works
# between open_read() and read(). Close after each short read.
# ---------------------------------------------------------------------------
if not microSDexp.open_read(PATH) or not microSDexp.seek(8):
    raise SystemExit("open_read/seek 8 failed (error %r)" % microSDexp.last_error)
data = microSDexp.read(4)
microSDexp.close()
print("read at 8:", data)
if data != PATCH:
    raise SystemExit("read at 8 mismatch")

if not microSDexp.open_read(PATH) or not microSDexp.seek(12):
    raise SystemExit("open_read/seek 12 failed (error %r)" % microSDexp.last_error)
data = microSDexp.read(4)
microSDexp.close()
print("read at 12:", data)
if data != EXPECTED[12:]:
    raise SystemExit("read at 12 mismatch")

# ---------------------------------------------------------------------------
# 7. Prove the length did not change and read the whole file back.
# ---------------------------------------------------------------------------
ok, size = microSDexp.file_size64_checked(PATH)
if not ok or size != SIZE:
    raise SystemExit("size changed (error %r)" % microSDexp.last_error)
print("size after in-place write: %d bytes" % size)

if not microSDexp.open_read(PATH):
    raise SystemExit("open_read failed (error %r)" % microSDexp.last_error)
whole = microSDexp.read(SIZE + 1)
microSDexp.close()
print("whole file:", whole)

if whole == EXPECTED:
    print("OK - SEEK/TELL/OPEN_RDWR/FILE_SIZE64 work")
else:
    raise SystemExit("MISMATCH - the file does not match what was written")
