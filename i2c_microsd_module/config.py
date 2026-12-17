# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""config — host-side settings for I²C microSD Expansion.

Timeout scaling: ``timeoutScaled = base * 100000 / scl_hz``, but never
below ``base`` (the timeout floor is independent of the I2C clock). Ops below
50 kHz Sm are forced to >= 2x, capped at 120 s.
"""

DEFAULT_ADDRESS = 0x6E

# Bus clock assumed when the host bus does not report its frequency (the
# library never changes it: the bus belongs to the caller).
DEFAULT_SCL_HZ = 400000

# Safe fallback write chunk. 64 B stays inside every CircuitPython I2C
# transaction buffer (RP2040/nRF/ESP32-S3). Once capabilities are read, the
# driver raises this to the advertised RX block size, capped at
# WRITE_CHUNK_MAX (a 516 B RX block uses 512 B transactions).
CHUNK_BYTES = 64
WRITE_CHUNK_MAX = 512
# Bytes requested per READ drain. The module has two 512 B TX buffers
# (1024 B staged); once capabilities are read the automatic chunk becomes
# min(READ_CHUNK_MAX, 2 * txBlockBytes). A port that caps a single transfer
# lower (e.g. nRF at 255) is handled by the 128 B fallback in read().
READ_CHUNK_BYTES = 256
READ_CHUNK_MAX = 1024

POLL_MS = 10
FLOW_POLL_MS = 1
# Pause while the module stages the next READ block.
READ_POLL_MS = 1

OP_TIMEOUT_MS = 15000
COMMIT_TIMEOUT_MS = 30000
# A FAT rebuild takes tens of seconds on a large card, so format() waits
# on its own budget instead of OP_TIMEOUT_MS.
FORMAT_TIMEOUT_MS = 300000
# CMD_VERSION answers with a fixed 112 B banner buffer.
VERSION_BANNER_BYTES = 112

# Normal LFN path cap. CircuitPython buses buffer at least 128 B, so the
# full 259-character LFN limit applies here.
PATH_MAX = 260

# Bit-bang frame/script payload per workspace write. One write is the command
# byte + 3 header bytes (offset LSB, offset MSB, length) + payload, all in a
# single bus transaction, so 120 stays within every supported host's I2C
# write buffer. The module workspace is 256 B.
BITBANG_MAX = 120




