# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""i2c_microsd_module — host library for the I²C microSD Expansion.

CircuitPython port of the I²C microSD Expansion Arduino host library
(Arduino ``Wire`` library). Uses protocol revision 2 for the file API,
pin control, the bit-bang engine and buffered-frame NeoPixel output.

The sketch owns the I2C bus (like ``Wire.begin()`` on Arduino)::

    import board, busio
    from i2c_microsd_module import I2CmicroSD

    i2c = busio.I2C(board.GP1, board.GP0, frequency=400000)  # bus owns the clock
    microSDexp = I2CmicroSD(i2c)                            # follows i2c.frequency
    microSDexp.begin()

The library itself has no ``print()`` calls — all output is sketch-owned,
mirroring the Arduino library rule (zero ``Serial`` in ``src/``).
"""

from .module import (
    MicroSDExpError,
    MicroSDExpFile,
    CardInfo,
    Capabilities,
    DirEntry,
    I2CmicroSD,
    I2CSDBlockDev,
    StatusFrame,
    open_file,
    AsyncOp,
    ASYNC_OK,
    ASYNC_BUSY,
    ASYNC_IOERR,
)
from .vfs import I2CmicroSDVfs
from . import protocol
from . import config

__version__ = "1.0.30"
__repo__ = "https://github.com/syntax1269/I2C_microSD_Expansion_CircuitPython"

__all__ = [
    "MicroSDExpError",
    "MicroSDExpFile",
    "CardInfo",
    "Capabilities",
    "DirEntry",
    "I2CmicroSD",
    "I2CSDBlockDev",
    "I2CmicroSDVfs",
    "StatusFrame",
    "open_file",
    "AsyncOp",
    "ASYNC_OK",
    "ASYNC_BUSY",
    "ASYNC_IOERR",
    "protocol",
    "config",
    "__version__",
]




