# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""one_shot_files — write and append with a single call, no open/close.

Most sketches write one small file and move on. For that case the library
offers four one-shot helpers:

    write_text(path, text)      create/truncate, text
    write_file(path, data)      create/truncate, bytes
    append_text(path, text)     append, text
    append_file(path, data)     append, bytes

Each one opens, writes, waits for the card to commit, and closes before it
returns. Appends commit per chunk on the module, so a log built from one
``append_text()`` row per call does not end in a half-committed line when power
is lost between rows. Card-level persistence is still outside the guarantee,
and a single call larger than one chunk is not transactional; it can leave the
chunks it already committed.

Rule of thumb
    * one small file, or a log row per event -> one-shot helpers,
    * a stream of data, or you need progress/sync control -> the streaming
      API in ``basic_readwrite.py`` and ``nonblocking_write.py``.

The example writes a header, appends a few binary bytes, then appends CSV
rows once a second, and finally reads the file back to prove the content.
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD

PATH = "ONESHOT.TXT"
ROWS = 5  # keep the demo short; raise it for a longer log

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("module did not answer - check wiring and address 0x6E")

# ---------------------------------------------------------------------------
# 1. Create the file with one call.
#
# write_text() encodes nothing: it takes a str and sends its ASCII/UTF-8
# bytes. The return value is the only reliable success signal - do not
# assume the file exists just because the call did not raise.
# ---------------------------------------------------------------------------
if not microSDexp.write_text(PATH, "header\n"):
    raise SystemExit("write_text failed (error %d)" % microSDexp.last_error)

# ---------------------------------------------------------------------------
# 2. Append raw bytes.
#
# append_file() takes bytes and a length is implied, so binary records need
# no string encoding. There is no close(): the helper commits each chunk.
# ---------------------------------------------------------------------------
if not microSDexp.append_file(PATH, bytes([1, 2, 3])):
    raise SystemExit("append_file failed (error %d)" % microSDexp.last_error)

# ---------------------------------------------------------------------------
# 3. Append one CSV row per second.
#
# In a real logger this call goes where the event happens; the sleep here
# only exists so the demo does not spin. Each row fits one append chunk, so
# the file is always valid between rows - a reader on a PC can open it at any
# time.
# ---------------------------------------------------------------------------
for row in range(ROWS):
    line = "%d,%d\n" % (row, row * 2)
    if not microSDexp.append_text(PATH, line):
        raise SystemExit("append_text failed at row %d (error %d)"
                         % (row, microSDexp.last_error))
    time.sleep(1)

# ---------------------------------------------------------------------------
# 4. Read the result back and check the row count.
#
# read() returns b"" at EOF, so a loop that stops on an empty read handles
# files of any size without knowing the length first.
# ---------------------------------------------------------------------------
with microSDexp.open(PATH, "r") as handle:
    body = b""
    while True:
        piece = handle.read(128)
        if not piece:
            break
        body += piece

rows = body.count(b"\n") - 1  # header line + binary bytes have no newline
print("file is %d bytes, %d data rows" % (len(body), rows))
if rows != ROWS:
    raise SystemExit("expected %d rows, found %d" % (ROWS, rows))
print("one_shot_files: PASS")

microSDexp.remove(PATH)  # leave the card clean

# ---------------------------------------------------------------------------
# Next steps
#   * ``append_and_list.py`` — explicit append handles and directory listing.
#   * ``nonblocking_write.py`` — never block the main loop while writing.
# ---------------------------------------------------------------------------
