# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""simpletest — is the module there, and what does it say about itself?

Use this example first when something does not work. It performs only
read-only operations, so it is safe to run on any card:

    * probe the module (``begin()``),
    * decode the STATUS frame (protocol revision, state, error),
    * print the identification banner,
    * summarise the mounted card,
    * read the die temperature.

What you need
    * the module and a card,
    * SDA, SCL, GND and 3.3 V (or 5 V) wired to your board.

Reading the output
    ``rev=2`` is the current wire protocol. ``state`` should be 0 (idle) and
    ``error`` 0 when nothing is wrong. ``version()`` is the module's own
    three-line banner: product name, copyright and its firmware revision —
    quote it when you ask for support instead of guessing a version.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

# Adjust to your board's I²C pins if board.SCL/board.SDA do not exist.
i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)

if not microSDexp.begin():
    # No ACK from 0x6E: wiring, power, or a different address set earlier.
    print("begin FAILED - check wiring, common GND and address 0x6E")
    raise SystemExit

# ---------------------------------------------------------------------------
# STATUS is the module's heartbeat: one 12-byte frame that every operation
# updates. Reading it is cheap (one I²C transaction) and never changes state.
# ---------------------------------------------------------------------------
st = microSDexp.read_status()
if st is None:
    print("STATUS read failed (error %d)" % microSDexp.last_error)
else:
    print("STATUS rev=%d state=%d error=%d opDone=%d"
          % (st.rev, st.state, st.error, st.op_done))

# The banner is three lines. The firmware revision lives on the first line;
# treat it as diagnostic text, not as something your program should parse.
print("version:", repr(microSDexp.version()))

# ---------------------------------------------------------------------------
# Card snapshot: one command answers mount state, FAT type, capacity and
# free space. ``None`` means the query itself failed (bus problem); a
# mounted=0 snapshot means the module answered but sees no usable card.
# ---------------------------------------------------------------------------
info = microSDexp.card_info()
if info is None:
    print("card_info failed (error %d)" % microSDexp.last_error)
else:
    print("card mounted=%d fat=%d sectors=%d free_clusters=%d"
          % (info.mounted, info.fat_type, info.sector_count, info.free_clusters))
    free = info.free_bytes  # a property: None until the module has scanned the FAT
    print("free space: %s" % ("%d MiB" % (free // (1024 * 1024))
                              if free is not None else "unknown"))

# Die temperature is whole kelvin; 0xFFFF is the error sentinel (not 0,
# which is a perfectly valid reading on a cold board).
kelvin = microSDexp.temperature_k()
if kelvin == 0xFFFF:
    print("temperature: unavailable")
else:
    print("temperature: %d K (%.1f C)" % (kelvin, kelvin - 273.15))

# ---------------------------------------------------------------------------
# Next steps
#   * ``diagnostics.py`` — the same information as one printable report.
#   * ``quickstart.py`` — write and read your first file.
# ---------------------------------------------------------------------------
