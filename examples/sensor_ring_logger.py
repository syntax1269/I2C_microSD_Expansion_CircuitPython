# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""sensor_ring_logger — log at a steady rate without ever stalling the sampler.

Writing to an SD card has unpredictable pauses: the module occasionally
erases a flash page, and a WRITE command can wait tens of milliseconds.
If your sampling loop waits for the card, samples are late and the log
develops gaps.

The fix is the oldest one in embedded logging: a ring buffer in RAM.

    producer: every 2 ms, append one 4-byte sample to the ring
    consumer: whenever the module's RX buffer has room, push a chunk out

``write_now()`` is the non-blocking write: it moves only what the module can
accept right now and returns 0 when it is busy. Nothing in the loop waits for
the card, so the sampling cadence stays flat. If an erase lasts longer than
the ring's slack (128 samples = 256 ms), samples are dropped and counted
instead of quietly shifting the timeline.

What you need
    * the module and a FAT16/FAT32/exFAT card,
    * SDA, SCL, GND, 3.3 V (or 5 V).

Expected output
    A progress line for 10 seconds, then
    ``produced=... dropped=... pushed=...``. A few dropped samples on a slow
    card are normal; a growing count means the ring is too small for your
    sample rate.
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD, AsyncOp, ASYNC_BUSY, ASYNC_OK

PATH = "SENSOR.CSV"
SAMPLE_S = 0.002        # 500 Hz
RUN_S = 10.0
RING_BYTES = 512        # 128 samples x 4 bytes = 256 ms of slack
MASK = RING_BYTES - 1   # power of two, so wrapping is a cheap AND
PUSH = 64               # bytes per WRITE command

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("sensor_ring_logger: module not found - check wiring")

# ---------------------------------------------------------------------------
# Open asynchronously, so even the open does not block the sampler.
#
# Every begin_*() call submits one command and returns; poll_op() performs a
# single STATUS read and reports ASYNC_BUSY until the module is done. Only
# one operation may be pending at a time.
# ---------------------------------------------------------------------------
op = AsyncOp()
if not microSDexp.begin_open_write(PATH, op):
    raise SystemExit("sensor_ring_logger: open submit failed")
while microSDexp.poll_op(op) == ASYNC_BUSY:
    pass  # in a real program, sample here instead of spinning
if microSDexp.poll_op(op) != ASYNC_OK:
    raise SystemExit("sensor_ring_logger: open failed")

baseline = microSDexp.committed_bytes()
ring = bytearray(RING_BYTES)
head = tail = used = 0
produced = dropped = pushed = 0
next_sample = start = time.monotonic()

print("sensor_ring_logger: sampling at 500 Hz for %.0f s" % RUN_S)
while True:
    now = time.monotonic()

    # -----------------------------------------------------------------------
    # Producer: one 4-byte record per 2 ms.
    #
    # If the loop fell behind (garbage collection, a long print), the next
    # deadline is re-based instead of trying to catch up with a burst, which
    # would distort the sample spacing and immediately overflow the ring.
    # -----------------------------------------------------------------------
    if now >= next_sample:
        next_sample += SAMPLE_S
        if next_sample < now:
            next_sample = now + SAMPLE_S
        tick = int(now * 1000)
        value = 512 + ((tick // 4) & 0x3FF)  # simulated 10-bit sensor
        sample = bytes((tick & 0xFF, (tick >> 8) & 0xFF,
                        value & 0xFF, (value >> 8) & 0xFF))
        if used + len(sample) <= RING_BYTES:
            for byte in sample:
                ring[head] = byte
                head = (head + 1) & MASK
            used += len(sample)
            produced += 1
        else:
            dropped += 1  # an SD erase outlasted the ring's slack

    # -----------------------------------------------------------------------
    # Consumer: move only what the module accepts right now.
    #
    # A short or zero return is not an error - it is back-pressure. The bytes
    # stay in the ring and are retried on the next pass, which is what keeps
    # the loop non-blocking.
    # -----------------------------------------------------------------------
    if used:
        count = min(used, PUSH, RING_BYTES - tail)
        chunk = bytes(ring[tail:tail + count])
        accepted = microSDexp.write_now(chunk)
        if accepted:
            tail = (tail + accepted) & MASK
            used -= accepted
            pushed += accepted

    # -----------------------------------------------------------------------
    # Finish: drain, wait for the card to commit, then close asynchronously.
    #
    # committed_bytes() counts bytes the module has actually written to the
    # card, so waiting for baseline + pushed is the clean end-of-run barrier.
    # -----------------------------------------------------------------------
    if now - start >= RUN_S and used == 0:
        while microSDexp.committed_bytes() < baseline + pushed:
            pass
        op = AsyncOp()
        if microSDexp.begin_close(op):
            while microSDexp.poll_op(op) == ASYNC_BUSY:
                pass
            ok = microSDexp.poll_op(op) == ASYNC_OK
        else:
            ok = False
        print("sensor_ring_logger: %s produced=%d dropped=%d pushed=%d"
              % ("DONE" if ok else "CLOSE ERROR", produced, dropped, pushed))
        break

# ---------------------------------------------------------------------------
# Next steps
#   * ``nonblocking_write.py`` — the same primitives with no ring buffer.
#   * ``config_save_load.py`` — persist the settings that shaped this log.
# ---------------------------------------------------------------------------
