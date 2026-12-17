# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""basic_readwrite — move 64 KB to the card and prove it arrived intact.

This is the "does the whole storage path work" example. It writes a known
pattern, reads it back, compares every byte and prints a CRC32 checksum.
Nothing is left behind: the file is removed at the end.

Why a pattern and a CRC?
    A file that opens and has the right size can still contain wrong bytes.
    A pattern whose next value you can predict (``(i * 7 + 3) & 0xFF``) lets
    the reader check every single byte, and CRC32 gives one number to quote
    in a bug report. Both are cheap and catch wiring/noise problems that a
    size check hides.

What you need
    * the module, a FAT16/FAT32/exFAT card with at least a few free MB,
    * SDA, SCL, GND, 3.3 V (or 5 V).

Expected output
    ``wrote 65536 B in ... s`` then ``read 65536 B mismatches=0
    hash=D660AF09`` and ``BasicReadWrite: PASS``. That hash is the CRC32 of
    the same 64 KB pattern every time, on every port.
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD

TOTAL_BYTES = 65536          # 64 KB
CHUNK = 64                   # bytes per WRITE command (module staging block)
PATH = "EXAMPLE.BIN"         # 8.3 name so every build flavor can open it
EXPECTED_CRC = 0xD660AF09    # CRC32 of the pattern below, for the whole file


def pattern_byte(index):
    """The byte this example writes at ``index`` (0..TOTAL_BYTES-1)."""
    return (index * 7 + 3) & 0xFF


def crc_update(crc, data):
    """Standard reflected CRC32 (poly 0xEDB88320), fed one chunk at a time.

    CircuitPython has ``binascii.crc32`` on most builds; doing it in Python
    here keeps the example dependency-free and shows exactly what is being
    checked.
    """
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (0xEDB88320 ^ (crc >> 1)) if (crc & 1) else (crc >> 1)
    return crc


# ---------------------------------------------------------------------------
# Bus and module
# ---------------------------------------------------------------------------
i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("begin FAILED - check wiring and address 0x6E")

# ---------------------------------------------------------------------------
# Write
#
# Keeping the file open for the whole transfer is much faster than opening it
# once per chunk. ``write()`` flow-paces: it only returns once every byte of
# the chunk was accepted by the module, so a short return is a real error.
# ---------------------------------------------------------------------------
writer = microSDexp.open(PATH, "w")
if writer is None:
    raise SystemExit("open for write FAILED (error %d)" % microSDexp.last_error)

start = time.monotonic()
chunk = bytearray(CHUNK)
for offset in range(0, TOTAL_BYTES, CHUNK):
    # Build the next 64 bytes of the pattern in place (no allocations in the
    # loop, which keeps timing meaningful on small boards).
    for i in range(CHUNK):
        chunk[i] = pattern_byte(offset + i)
    if writer.write(chunk) != CHUNK:
        raise SystemExit("short write at offset %d (error %d)"
                         % (offset, microSDexp.last_error))
# close() commits: it returns only after the card has the bytes.
if not writer.close():
    raise SystemExit("close FAILED (error %d)" % microSDexp.last_error)
write_s = time.monotonic() - start
print("wrote %d B in %.2f s" % (TOTAL_BYTES, write_s))

# ---------------------------------------------------------------------------
# Read back and verify
#
# ``read(n)`` returns up to n bytes, fewer near EOF, and b"" at EOF. Asking
# for 256 bytes drains both of the module's 128-byte transmit buffers per
# round trip, which roughly halves the number of I²C transactions.
# ---------------------------------------------------------------------------
reader = microSDexp.open(PATH, "r")
if reader is None:
    raise SystemExit("open for read FAILED (error %d)" % microSDexp.last_error)

crc = 0xFFFFFFFF
received = 0
mismatches = 0
while received < TOTAL_BYTES:
    want = min(256, TOTAL_BYTES - received)
    data = reader.read(want)
    if not data:
        break  # EOF or a transfer error; the counters below will show it
    for i, byte in enumerate(data):
        if byte != pattern_byte(received + i):
            mismatches += 1
    crc = crc_update(crc, data)
    received += len(data)
reader.close()

digest = crc ^ 0xFFFFFFFF
print("read %d B mismatches=%d hash=%08X" % (received, mismatches, digest))

if received == TOTAL_BYTES and mismatches == 0 and digest == EXPECTED_CRC:
    print("BasicReadWrite: PASS")
else:
    print("BasicReadWrite: FAIL (error %d)" % microSDexp.last_error)

# Leave the card as we found it.
microSDexp.remove(PATH)

# ---------------------------------------------------------------------------
# Next steps
#   * ``sweep.py`` — the same round trip at 100 kHz / 400 kHz / 1 MHz.
#   * ``sensor_ring_logger.py`` — the non-blocking variant of this data path.
# ---------------------------------------------------------------------------
