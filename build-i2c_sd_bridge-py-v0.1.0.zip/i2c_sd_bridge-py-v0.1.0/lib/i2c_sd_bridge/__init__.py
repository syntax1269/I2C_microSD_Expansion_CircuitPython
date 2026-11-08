# SPDX-FileCopyrightText: 2026 I2C SD Bridge contributors
# SPDX-License-Identifier: MIT

"""i2c_sd_bridge — host library for the ATtiny3224 I2C SD Card Bridge.

CircuitPython port of ``ATtiny3224_I2C_SD_Bridge`` (Arduino ``Wire`` library).
Requires bridge firmware >= 18.7.6 (protocol rev 2).

The sketch owns the I2C bus (like ``Wire.begin()`` on Arduino)::

    import board, busio
    from i2c_sd_bridge import I2CSDBridge

    i2c = busio.I2C(board.GP1, board.GP0)  # device1
    bridge = I2CSDBridge(i2c, scl_hz=400000)
    bridge.begin()

The library itself has no ``print()`` calls — all output is sketch-owned,
mirroring the Arduino library rule (zero ``Serial`` in ``src/``).
"""

from .bridge import (
    BridgeError,
    BridgeFile,
    CardInfo,
    DirEntry,
    I2CSDBridge,
    StatusFrame,
    open_file,
)
from . import protocol
from . import config

__version__ = "0.1.0"
__repo__ = "https://github.com/I2C-SD-Bridge/I2C_SD_Bridge_CircuitPython"

__all__ = [
    "BridgeError",
    "BridgeFile",
    "CardInfo",
    "DirEntry",
    "I2CSDBridge",
    "StatusFrame",
    "open_file",
    "protocol",
    "config",
    "__version__",
]
