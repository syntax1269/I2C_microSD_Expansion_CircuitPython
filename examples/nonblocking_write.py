# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""nonblocking_write — write a file without ever stopping your main loop.

The default file API is synchronous: ``write()`` waits until the module has
accepted the whole chunk, and ``close()`` waits until the card has committed
it. That is the right default for a sketch whose only job is storage, but it
is wrong for anything with a display, a radio or a control loop.

The submit/poll API splits each step in two:

    begin_open_write(path, op)   submit, return immediately
    poll_op(op)                  one STATUS read: BUSY, OK or an error
    write_now(data)              move only what fits right now (0 = retry)
    committed_bytes()            how much is on the card
    begin_close(op) / poll_op    finish

Nothing here sleeps. In a real program the empty ``pass`` bodies are where
your other work goes — the point of the example is that no call blocks.

What you need
    * the module and a FAT16/FAT32/exFAT card,
    * SDA, SCL, GND, 3.3 V (or 5 V).

Expected output
    ``non-blocking write done, 512 bytes verified``.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD, AsyncOp, ASYNC_BUSY, ASYNC_OK

PATH = "ASYNC.BIN"
TOTAL = 512

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("module not found - check wiring and address 0x6E")

# The bytes we intend to write; the read-back at the end verifies them.
payload = bytes(((i * 7 + 3) & 0xFF) for i in range(TOTAL))

# ---------------------------------------------------------------------------
# 1. Submit the open and poll until the module has it.
#
# ASYNC_BUSY means "not finished, ask again"; ASYNC_IOERR means the STATUS
# read itself failed (bus problem); a positive value is one of the module's
# own error codes. Only one async operation may be pending at a time.
# ---------------------------------------------------------------------------
op = AsyncOp()
if not microSDexp.begin_open_write(PATH, op):
    raise SystemExit("open submit failed (error %d)" % microSDexp.last_error)

while True:
    result = microSDexp.poll_op(op)
    if result == ASYNC_BUSY:
        continue  # <- your other work goes here
    if result != ASYNC_OK:
        raise SystemExit("open failed (result %d)" % result)
    break

# ---------------------------------------------------------------------------
# 2. Push the payload.
#
# write_now() returns the number of bytes the module accepted this call. A
# zero return is back-pressure, not an error: the module's receive buffer is
# full and will drain shortly. Do not spin-tight here in a real program -
# run your loop and retry on the next pass.
# ---------------------------------------------------------------------------
sent = 0
while sent < TOTAL:
    moved = microSDexp.write_now(payload[sent:])
    if moved:
        sent += moved

# ---------------------------------------------------------------------------
# 3. Wait for the commit, then close.
#
# committed_bytes() counts bytes actually written to the card. Waiting for it
# to reach the amount pushed is the async equivalent of sync(). The close is
# itself an operation: submit it, then poll it.
# ---------------------------------------------------------------------------
while microSDexp.committed_bytes() < TOTAL:
    pass

op = AsyncOp()
if not microSDexp.begin_close(op):
    raise SystemExit("close submit failed (error %d)" % microSDexp.last_error)
while True:
    result = microSDexp.poll_op(op)
    if result == ASYNC_BUSY:
        continue
    if result != ASYNC_OK:
        raise SystemExit("close failed (result %d)" % result)
    break

# ---------------------------------------------------------------------------
# 4. Prove it: read the file back with the blocking API, which is simpler
#    when there is nothing else to do.
# ---------------------------------------------------------------------------
with microSDexp.open(PATH, "r") as handle:
    data = handle.read(TOTAL)

free_space = microSDexp.card_info()
print("non-blocking write done, %d bytes verified" % len(data))
if data != payload:
    raise SystemExit("content mismatch after the non-blocking write")
free = free_space.free_bytes if free_space is not None else None
if free is not None:
    print("card free: %d MiB" % (free // (1024 * 1024)))

microSDexp.remove(PATH)

# ---------------------------------------------------------------------------
# Next steps
#   * ``sensor_ring_logger.py`` — this API behind a ring buffer, at 500 Hz.
#   * ``basic_readwrite.py`` — the blocking API for comparison.
# ---------------------------------------------------------------------------
