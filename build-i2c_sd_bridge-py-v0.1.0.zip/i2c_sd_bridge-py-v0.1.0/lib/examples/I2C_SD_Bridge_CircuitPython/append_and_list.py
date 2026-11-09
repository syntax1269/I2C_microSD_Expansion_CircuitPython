# SPDX-FileCopyrightText: 2026 I2C SD Bridge contributors
# SPDX-License-Identifier: MIT

"""list_dir + append + queries (M2 legacy surface)."""

import board
import busio

from i2c_sd_bridge import I2CSDBridge

i2c = busio.I2C(board.GP1, board.GP0)
bridge = I2CSDBridge(i2c, scl_hz=400000)
if not bridge.begin():
    print("begin FAILED")
    raise SystemExit

print(f"version: {bridge.version()!r}")

entries = bridge.list_dir("/")
print(f"/ contains {len(entries)} entries")
for e in entries:
    print(f"  {'D' if e.is_dir else 'F'} {e.name!r} {e.size}")

f = bridge.open("NANO.TXT", "a")
if f is not None:
    f.write(b"hello circuitpython\n")
    f.close()
    print("append OK")

print(f"size NANO.TXT = {bridge.file_size('NANO.TXT')}")
print(f"exists NANO.TXT = {bridge.exists('NANO.TXT')}")
print(f"isDir / = {bridge.is_directory('/')}")
