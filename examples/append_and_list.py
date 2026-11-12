# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""list_dir + append + queries for the I²C microSD Expansion (M2 legacy surface)."""

import board
import busio

from i2c_microsd_module import I2CmicroSD

i2c = busio.I2C(board.GP1, board.GP0)
module = I2CmicroSD(i2c, scl_hz=400000)
if not module.begin():
    print("begin FAILED")
    raise SystemExit

print(f"version: {module.version()!r}")

entries = module.list_dir("/")
print(f"/ contains {len(entries)} entries")
for e in entries:
    print(f"  {'D' if e.is_dir else 'F'} {e.name!r} {e.size}")

f = module.open("NANO.TXT", "a")
if f is not None:
    f.write(b"hello circuitpython\n")
    f.close()
    print("append OK")

print(f"size NANO.TXT = {module.file_size('NANO.TXT')}")
print(f"exists NANO.TXT = {module.exists('NANO.TXT')}")
print(f"isDir / = {module.is_directory('/')}")




