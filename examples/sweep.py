# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""sweep — measure this board's storage speed at three I²C clocks.

Every host and every cable has a different practical ceiling. This example
runs the same 64 KB round trip at 100 kHz, 400 kHz and 1 MHz so you can see
what your wiring actually sustains, and it verifies the data with CRC32 at
each speed instead of trusting the byte count.

How to read the result
    ``WkB`` / ``RkB`` are KiB/s for that run. Expect the 1 MHz run to be the
    fastest and 100 kHz to be roughly a tenth of it. If a speed fails
    outright, it is almost always wiring: long jumpers, missing common
    ground, or pull-ups that are too weak for 1 MHz.

What you need
    * the module and a FAT16/FAT32/exFAT card with a few free MB,
    * SDA, SCL, GND, 3.3 V (or 5 V).

The example also exercises mkdir / list / remove before the timing runs, so
a PASS means the file and directory paths both work at that speed.
"""

import binascii
import gc
import time

import board
import busio

from i2c_microsd_module import I2CmicroSD

TOTAL_BYTES = 65536
SPEEDS = (100000, 400000, 1000000)
DIR = "SPEEDTEST"
PATH = DIR + "/SWEEP.BIN"
EXPECTED_CRC = 0xD660AF09


def pattern_byte(index):
    """The byte written at ``index``; the CRC below is computed from this."""
    return (index * 7 + 3) & 0xFF


def run_round_trip(module, hz):
    """Write, read and verify the 64 KB pattern at one bus speed."""
    # The directory is recreated here: the file API section above removes its
    # own files and folder only to prove remove()/rmdir() work, and open() does
    # not create missing directories.
    module.mkdir(DIR)
    start = time.monotonic()
    writer = module.open(PATH, "w")
    if writer is None:
        print("RESULT hz=%d open_write FAIL err=%d" % (hz, module.last_error))
        return

    # One tile is built per step rather than a dict of all 1024 of them held
    # in RAM: on a small board the dict would exhaust the heap before the
    # transfer starts, and the tiles are not what is being measured.
    for offset in range(0, TOTAL_BYTES, 64):
        tile = bytes(pattern_byte(offset + i) for i in range(64))
        if writer.write(tile) != 64:
            print("RESULT hz=%d write FAIL off=%d err=%d"
                  % (hz, offset, module.last_error))
            return
    if not writer.close():
        print("RESULT hz=%d close FAIL err=%d" % (hz, module.last_error))
        return
    write_ms = int((time.monotonic() - start) * 1000)

    reader = module.open(PATH, "r")
    if reader is None:
        print("RESULT hz=%d open_read FAIL err=%d" % (hz, module.last_error))
        return

    crc = 0
    received = 0
    mismatches = 0
    start = time.monotonic()
    while received < TOTAL_BYTES:
        # Two staged 128-byte TX buffers -> ask for 256 per call.
        data = reader.read(min(256, TOTAL_BYTES - received))
        if not data:
            break
        crc = binascii.crc32(data, crc)
        if data != bytes(pattern_byte(i) for i in range(received, received + len(data))):
            mismatches += 1
        received += len(data)
    reader.close()
    read_ms = int((time.monotonic() - start) * 1000)

    digest = crc & 0xFFFFFFFF
    ok = (received == TOTAL_BYTES and mismatches == 0
          and digest == EXPECTED_CRC)
    write_kib = TOTAL_BYTES / (write_ms / 1000.0) / 1024 if write_ms else 0
    read_kib = TOTAL_BYTES / (read_ms / 1000.0) / 1024 if read_ms else 0
    print("RESULT hz=%d Wms=%d Rms=%d WkB=%.1f RkB=%.1f got=%d mism=%d "
          "hash=%08X %s" % (hz, write_ms, read_ms, write_kib, read_kib,
                            received, mismatches, digest,
                            "PASS" if ok else "FAIL"))


# ---------------------------------------------------------------------------
# One module instance, then a fresh one per bus speed.
#
# busio.I2C bakes the clock into the bus object, so changing speed means
# deinit() + a new bus. A new driver instance is created for each one so the
# library's timeout scaling matches the bus in use.
# ---------------------------------------------------------------------------
i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
module = I2CmicroSD(i2c, address=0x6E, scl_hz=400000, poll_ms=2, flow_poll_ms=1)
if not module.begin():
    raise SystemExit("begin FAILED - check wiring and address 0x6E")

status = module.read_status()
print("STATUS rev=%d state=%d" % (status.rev, status.state))
banner = module.version()
print("module:", banner.splitlines()[0] if banner else "(no banner)")
info = module.card_info()
if info is not None:
    print("card mounted=%d fat=%d sectors=%d free_clusters=%d"
          % (info.mounted, info.fat_type, info.sector_count, info.free_clusters))

# ---------------------------------------------------------------------------
# File and directory API at the default speed.
#
# Do this before the timing runs: if mkdir or list_dir is broken, the speed
# numbers that follow would be meaningless.
# ---------------------------------------------------------------------------
module.mkdir(DIR)
print("mkdir %s -> %s" % (DIR, module.is_directory(DIR)))
print("exists %s -> %s" % (DIR, module.exists(DIR)))
writer = module.open(PATH, "w")
if writer is not None:
    writer.write(b"HELLO-WORLD")
    writer.close()
with module.open(PATH, "a") as handle:
    handle.write(b"!")
print("size %s = %d (expect 12)" % (PATH, module.file_size(PATH)))
print("list %s = %d entries" % (DIR, len(module.list_dir(DIR))))
module.remove(PATH)
module.rmdir(DIR)

# ---------------------------------------------------------------------------
# Timing runs.
# ---------------------------------------------------------------------------
for hz in SPEEDS:
    i2c.deinit()
    time.sleep(0.2)
    i2c = busio.I2C(board.SCL, board.SDA, frequency=hz)
    module = I2CmicroSD(i2c, address=0x6E, scl_hz=hz,
                        poll_ms=2, flow_poll_ms=1)
    if not module.begin():
        print("RESULT hz=%d begin FAIL" % hz)
        continue
    gc.collect()  # keep collection out of the measured window
    run_round_trip(module, hz)
    time.sleep(0.5)

print("sweep done")

# ---------------------------------------------------------------------------
# Next steps
#   * ``basic_readwrite.py`` — the same round trip in isolation.
#   * ``sensor_ring_logger.py`` — sustained logging, which is what most
#     projects actually care about.
# ---------------------------------------------------------------------------
