# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""config — sketch knobs (mirror of the Arduino I2C_microSD_Expansion_Config.h).

Timeout scaling: ``timeoutScaled = base * 100000 / scl_hz``, but never
below ``base`` (worker time does not track the I2C clock). Ops below
50 kHz Sm are forced to >= 2x, capped at 120 s.
"""

DEFAULT_ADDRESS = 0x6E

# Master push size. module blocks are 128 B; 64 B stays inside every
# CircuitPython I2C transaction buffer (RP2040/nRF/ESP32-S3).
CHUNK_BYTES = 64
READ_CHUNK_BYTES = 128

POLL_MS = 10
FLOW_POLL_MS = 2

OP_TIMEOUT_MS = 15000
COMMIT_TIMEOUT_MS = 30000

# Normal LFN path cap. Tinyi2cStorage / 328p AVR Wire caps (25/31) have no
# CircuitPython equivalent — CircuitPython buses buffer >= 128 B, so the
# full LFN limit applies here.
PATH_MAX = 260




