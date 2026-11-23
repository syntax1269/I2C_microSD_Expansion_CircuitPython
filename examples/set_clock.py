# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""set_clock — set the module's software RTC for correct FAT file timestamps.

The module's software RTC is used to stamp created/modified files; it keeps
advancing once set. On boot it defaults to 2026-11-01 00:00:00, so set a
realistic value once at startup if you want file timestamps to match reality.
The clock is not preserved across power loss.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("set_clock: module not found")

# (year, month, day, hour, minute, second) — the year is sent as year-2000
# on the wire. Invalid fields are rejected locally with MicroSDExpError.INVALID.
if not microSDexp.set_clock(2026, 11, 22, 14, 30, 0):
    raise SystemExit("set_clock: failed (last_error=%d)" % microSDexp.last_error)

print("read_clock():", microSDexp.read_clock())
print(microSDexp.diagnostics())
