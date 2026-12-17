# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""dual_module_mirror — two modules, one bus, automatic failover.

Two cards on the same I²C bus give you redundancy for free: write every
record to both, and if one module stops answering, keep logging to the other
without losing the record that exposed the failure.

What this demonstrates
    * two independent driver instances on one bus,
    * ``sticky_error()`` — the first failure since ``clear_error()``, which
      internal library traffic cannot hide (``last_error`` is per-call and is
      overwritten by the next call),
    * a failover that is decided by the *record write*, not by a heartbeat.

Addresses
    Both modules ship at 0x6E. One of them must be moved to a second address
    (0x6C here) once. The address command changes every module that still
    answers at 0x6E, so the one-time provisioning step below insists that
    only one module is connected.

What you need
    * two modules, each with a FAT16/FAT32/exFAT card,
    * both wired to the same SDA/SCL/GND/power,
    * module B re-addressed to 0x6C (provisioning below).

Expected output
    A line per record showing ``A+B``. Unplug module A while it runs: the
    next record prints ``B only`` and logging continues on B.
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD

ADDR_A = 0x6E
ADDR_B = 0x6C
PATH = "MIRROR.CSV"
PERIOD_S = 0.5

# Set this True for exactly one run, with module A physically disconnected.
PROVISION_MODULE_B = False


def provision_module_b(bus):
    """Move the single connected module to ADDR_B and persist the change."""
    print("PROVISION: disconnect module A from the bus now.")
    answer = input("Type Y and Enter to set the remaining module to 0x6C: ")
    if answer.strip().upper() != "Y":
        print("PROVISION: cancelled - no address was changed")
        return False
    # Raw wire commands: 0x16 sets the address, 0x1A persists it in EEPROM.
    # The library deliberately has no "change my address" helper, because a
    # mistake here makes the module unreachable until it is re-addressed.
    bus.writeto(ADDR_A, bytes([0x16, ADDR_B]))
    time.sleep(0.02)                  # the module applies it on STOP
    bus.writeto(ADDR_B, bytes([0x1A]))  # save to EEPROM
    print("PROVISION: module B is now 0x6C (saved).")
    print("PROVISION: reconnect module A, then reset the board.")
    return True


i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed

if PROVISION_MODULE_B and not provision_module_b(i2c):
    raise SystemExit("dual_module_mirror: provisioning aborted")

# One bus, one clock: both instances read the frequency from the busio.I2C
# object above, so there is no per-module speed to keep in sync.
card_a = I2CmicroSD(i2c, address=ADDR_A)
card_b = I2CmicroSD(i2c, address=ADDR_B)

a_up = card_a.begin()
b_up = card_b.begin()
if not a_up:
    print("dual_module_mirror: module A (0x6E) not found")
if not b_up:
    print("dual_module_mirror: module B (0x6C) not found")
if not (a_up or b_up):
    raise SystemExit("dual_module_mirror: no module available")

# Start from a clean error latch so the first real failure is unambiguous.
card_a.clear_error()
card_b.clear_error()
print("A: %s addr=0x6E sticky=%d" % ("UP" if a_up else "DOWN", card_a.sticky_error))
print("B: %s addr=0x6C sticky=%d" % ("UP" if b_up else "DOWN", card_b.sticky_error))

record_no = 0
while a_up or b_up:
    record_no += 1
    record = ("%d,%s\n" % (record_no, time.monotonic())).encode("ascii")

    # -----------------------------------------------------------------------
    # Card A: write, then inspect both error views.
    #
    # last_ok is per call; sticky_error is the first failure since the last
    # clear_error(). A write that throws an OSError and a write that returns
    # False both land in one of them, so the failover test covers both.
    # -----------------------------------------------------------------------
    if a_up:
        try:
            with card_a.open(PATH, "a") as handle:
                handle.write(record)
        except OSError:
            pass
        if not card_a.last_ok or card_a.sticky_error != 0:
            a_up = False
            print("dual_module_mirror: card A FAILED -> failing over to B")
            print("A: DOWN sticky=%d" % card_a.sticky_error)

    # -----------------------------------------------------------------------
    # Card B: the mirror. It receives every record, including the one that
    # just failed on A, so the two cards stay in step until a failure.
    # -----------------------------------------------------------------------
    if b_up:
        try:
            with card_b.open(PATH, "a") as handle:
                handle.write(record)
        except OSError:
            pass
        if not card_b.last_ok or card_b.sticky_error != 0:
            b_up = False
            print("dual_module_mirror: card B FAILED")
            print("B: DOWN sticky=%d" % card_b.sticky_error)

    print("record %d -> %s" % (record_no, "A+B" if a_up else "B only"
                               if b_up else "none"))
    time.sleep(PERIOD_S)

# ---------------------------------------------------------------------------
# Next steps
#   * ``diagnostics.py`` — run it against the failed module to see why.
#   * ``config_save_load.py`` — a checksummed file, if a corrupt record is
#     worse for your application than a missing one.
# ---------------------------------------------------------------------------
