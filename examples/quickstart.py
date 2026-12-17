# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""QuickStart — write one text file and read it back.

This is the smallest useful program for the I²C microSD Expansion module.
It shows the whole life cycle of a file:

    open  ->  write  ->  close (the bytes are on the card)
    open  ->  read   ->  close

What you need
    * an I²C microSD Expansion module,
    * a microSD card formatted FAT16, FAT32 or exFAT (the module can format
      an unformatted or unknown card in place — see ``one_shot_files.py``),
    * four wires: SDA, SCL, GND and 3.3 V (or 5 V — one, never both).

What you will see on the serial console
    ``Hello from I²C microSD Expansion!`` printed once, then the program
    stops. Open HELLO.TXT on a PC afterwards and it is there.

Why it is written this way
    Every call that talks to the module returns ``True``/``False``. A silent
    failure is the most common beginner bug on I²C, so each step is checked
    and the program stops with a readable message instead of half-working.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

# ---------------------------------------------------------------------------
# 1. Create the I²C bus.
#
# ``board.SCL`` / ``board.SDA`` exist on most CircuitPython boards. If your
# board names them differently (GP1/GP0 on RP2040, IO1/IO2 on ESP32-S3, ...)
# change these two lines only — the rest of the file does not care.
# ---------------------------------------------------------------------------
i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)

# The driver takes the bus you already own; it never calls busio itself.
# 0x6E is the module's factory I²C address.
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)

# ---------------------------------------------------------------------------
# 2. Probe the module.
#
# ``begin()`` reads the STATUS frame, so a True here really means "the module
# answered on the bus", not just "the code ran".
# ---------------------------------------------------------------------------
if not microSDexp.begin():
    raise SystemExit("microSD expansion not found - check wiring and 0x6E")

# ---------------------------------------------------------------------------
# 3. Write the file.
#
# ``open(path, "w")`` creates or truncates the file and returns a file object
# that doubles as a context manager. Leaving the ``with`` block calls close(),
# which flushes and returns only once the module reports the bytes written.
# A clean restart then sees them; this is not a guarantee that a power cut
# during card-internal flash work or a FAT metadata update is harmless.
#
# File names are 8.3-friendly here so the example also works on small builds;
# long file names work too and are shown in long_file_name.py.
# ---------------------------------------------------------------------------
with microSDexp.open("HELLO.TXT", "w") as f:
    written = f.write(b"Hello from I2C microSD Expansion!\n")
    if written != 34:  # 33 characters + newline
        raise SystemExit("short write: only %d bytes accepted" % written)

# ---------------------------------------------------------------------------
# 4. Read it back.
#
# ``read(n)`` returns *up to* n bytes, and fewer at end of file. It returns
# b"" once the file is exhausted, which is the clean way to detect EOF.
# ---------------------------------------------------------------------------
with microSDexp.open("HELLO.TXT", "r") as f:
    data = f.read(64)
    if not data:
        raise SystemExit("read returned nothing (error %d)" % microSDexp.last_error)

print(data.decode().strip())

# ---------------------------------------------------------------------------
# Next steps
#   * ``simpletest.py``  — inspect STATUS, firmware banner and card details.
#   * ``one_shot_files.py`` — write_text()/append_text() without open/close.
#   * ``basic_readwrite.py`` — move 64 KB and verify it with CRC32.
# ---------------------------------------------------------------------------
