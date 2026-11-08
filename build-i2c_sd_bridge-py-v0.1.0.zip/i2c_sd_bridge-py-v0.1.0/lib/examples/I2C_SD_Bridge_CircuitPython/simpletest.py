# SPDX-FileCopyrightText: 2026 I2C SD Bridge contributors
# SPDX-License-Identifier: MIT

"""simpletest — probe the bridge and print STATUS/card info.

Copy onto CIRCUITPY as code.py (or run from the REPL). Sketch owns the
bus; the library only probes.
"""

import board
import busio

from i2c_sd_bridge import I2CSDBridge

# Device 1 — adjust SCL/SDA to your board.
i2c = busio.I2C(board.GP1, board.GP0)
bridge = I2CSDBridge(i2c, scl_hz=400000)

if bridge.begin():
    st = bridge.read_status()
    print(f"bridge OK rev={st.rev} state={st.state} opDone={st.op_done}")
    print(f"version: {bridge.version()!r}")
    info = bridge.card_info()
    if info is not None:
        print(
            f"card mounted={info.mounted} fat={info.fat_type} "
            f"sectors={info.sector_count} free_clusters={info.free_clusters}"
        )
    print(f"tempK raw: {bridge.temperature_k()}")
else:
    print("bridge begin FAILED (check wiring / 0x6E)")
