# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""append_and_list — keep adding to a file, then look at what is there.

Logs are the most common reason to add a memory card to a project, so this
example shows the three calls that matter for logging:

    * ``open(path, "a")``  append without truncating,
    * ``list_dir("/")``    enumerate names, sizes and directory flags,
    * ``file_size()`` / ``exists()`` / ``is_directory()``  quick queries.

Append commits per chunk on the module: each 64 B chunk is written and closed
before the module answers, so no ``close()`` is needed and the module will not
half-commit a chunk. Card-level power-loss behaviour is still outside the
guarantee; this is committed data, not a filesystem transaction. A call that spans several chunks is not transactional, though:
it can stop at a chunk boundary and leave the earlier chunks in the file. The
rows in this example fit one chunk. ``close()`` on an append handle is still
called here, because closing what you opened is a habit worth keeping.

What you need
    * the module and a FAT16/FAT32/exFAT card,
    * SDA, SCL, GND, 3.3 V (or 5 V).

Run it twice: the second run appends to the same file and the listing shows
the new size.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

LOG_PATH = "NANO.TXT"
BUS_HZ = 400000

i2c = busio.I2C(board.SCL, board.SDA, frequency=BUS_HZ)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=BUS_HZ)
if not microSDexp.begin():
    raise SystemExit("begin FAILED - check wiring and address 0x6E")

# The banner is handy in the log: it tells you which module produced it.
banner = microSDexp.version()
print("module:", banner.splitlines()[0] if banner else "(no banner)")

# ---------------------------------------------------------------------------
# List the root directory.
#
# Each entry has ``name``, ``size`` and ``is_dir``. ``list_dir`` returns at
# most ``max_entries`` items; if the count equals the cap the listing may be
# truncated, so raise the cap (or page by subdirectory) for big folders.
# ---------------------------------------------------------------------------
entries = microSDexp.list_dir("/", max_entries=32)
print("/ contains %d entries" % len(entries))
for entry in entries:
    kind = "D" if entry.is_dir else "F"
    print("  %s %-16s %8d" % (kind, entry.name, entry.size))

# ---------------------------------------------------------------------------
# Append a line.
#
# "a" creates the file if it does not exist and never truncates it. Opening
# in append mode also skips the close-flush barrier that "w" needs, so it is
# the cheapest way to add one line at a time.
# ---------------------------------------------------------------------------
handle = microSDexp.open(LOG_PATH, "a")
if handle is None:
    raise SystemExit("open append FAILED (error %d)" % microSDexp.last_error)
if handle.write(b"hello circuitpython\n") != len(b"hello circuitpython\n"):
    raise SystemExit("append write FAILED (error %d)" % microSDexp.last_error)
if not handle.close():
    raise SystemExit("close FAILED (error %d)" % microSDexp.last_error)
print("append OK")

# ---------------------------------------------------------------------------
# Queries.
#
# The one-argument forms return the value directly, but a failure looks like
# a negative answer (0 / False). When "missing" must be distinguishable from
# "the bus failed", use the checked variants instead: they return
# ``(ok, value)``. ``config_save_load.py`` shows that pattern.
# ---------------------------------------------------------------------------
print("size %s = %d bytes" % (LOG_PATH, microSDexp.file_size(LOG_PATH)))
print("exists %s = %s" % (LOG_PATH, microSDexp.exists(LOG_PATH)))
print("is_directory / = %s" % microSDexp.is_directory("/"))

ok, size = microSDexp.file_size_checked(LOG_PATH)
print("checked size: ok=%s value=%s" % (ok, size))

# ---------------------------------------------------------------------------
# Next steps
#   * ``set_clock.py`` — stamp those new files with a realistic date/time.
#   * ``config_save_load.py`` — the checked-query pattern in a real update.
# ---------------------------------------------------------------------------
