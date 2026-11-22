# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""QuickStart — write a file, read it back. Nothing else.

Copy to CIRCUITPY as code.py. Edit the SCL/SDA pins for your board.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
microSDexp = I2CmicroSD(i2c)

if not microSDexp.begin():
    raise SystemExit("module not found")

with microSDexp.open("HELLO.TXT", "w") as f:
    f.write(b"Hello from I2C microSD Expansion!\n")

with microSDexp.open("HELLO.TXT", "r") as f:
    print(f.read(64).decode().strip())
