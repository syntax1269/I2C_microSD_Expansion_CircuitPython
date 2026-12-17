# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""set_clock — give new files a realistic date and time.

The module keeps a small software real-time clock. It is not an alarm clock
and it has no backup battery: it starts at a fixed date on every boot, keeps
advancing while powered, and is used only to stamp the FAT timestamps of
files the module creates or modifies.

Set it once near the start of your program (or whenever your host learns the
real time, for example from Wi-Fi or a GPS fix) and file listings on a PC
will show sensible dates instead of the module's default.

What you need
    * the module and a FAT16/FAT32/exFAT card,
    * SDA, SCL, GND, 3.3 V (or 5 V).

Notes
    * Valid years are 2000..2255. Out-of-range fields are rejected locally
      with ``MicroSDExpError.INVALID`` and no bus traffic is sent.
    * The clock is not preserved across power loss — set it again at boot.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("set_clock: module not found - check wiring and 0x6E")

# ---------------------------------------------------------------------------
# 1. Write the clock.
#
# The wire format is [year-2000, month, day, hour, minute, second]; the
# library converts the full year for you, so pass what a human would read.
# Replace this literal with your host's real time when you have one.
# ---------------------------------------------------------------------------
if not microSDexp.set_clock(2026, 11, 22, 14, 30, 0):
    raise SystemExit("set_clock failed (error %d)" % microSDexp.last_error)

# ---------------------------------------------------------------------------
# 2. Read it back.
#
# read_clock() returns a 6-tuple (year, month, day, hour, minute, second) or
# None when the answer was short. Reading back what you just wrote is the
# cheapest way to catch a wrong year base or a swapped field early.
# ---------------------------------------------------------------------------
now = microSDexp.read_clock()
if now is None:
    print("read_clock failed (error %d)" % microSDexp.last_error)
else:
    print("module clock: %04d-%02d-%02d %02d:%02d:%02d" % now)

# A file created after this point carries the timestamp above.
with microSDexp.open("TIMESTAMP.TXT", "w") as handle:
    handle.write(b"stamped by the module clock\n")
print(microSDexp.diagnostics())

# ---------------------------------------------------------------------------
# Next steps
#   * ``diagnostics.py`` — the same report without touching the clock.
#   * ``config_save_load.py`` — persist settings that outlive the clock.
# ---------------------------------------------------------------------------
