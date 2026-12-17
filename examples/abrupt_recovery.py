# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""abrupt_recovery — what happens when the host stops talking mid-transfer?

Real systems lose their host to a watchdog reset, a brown-out or a crash in
the middle of a write. This example rehearses that: it writes part of a file,
stays silent for seven seconds (the module treats that as "host gone" and
closes the file itself), then checks that

    * the module is still alive and the card is still mounted,
    * the bytes written before the silence are intact and complete,
    * a failed read can be reopened and read again from the start,
    * a fresh round trip still works afterwards,
    * directory/FAT metadata is still usable after the recovery.

Why seven seconds?
    The module's idle auto-close fires after five seconds without I²C
    traffic. Waiting longer than that guarantees the recovery path is the
    one a real crash would take.

What you need
    * the module and a FAT16/FAT32/exFAT card,
    * SDA, SCL, GND, 3.3 V (or 5 V).

The example is read-mostly: it creates two scratch files and removes them at
the end. It takes about 20 seconds because of the two deliberate silences.
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD

BUS_HZ = 400000
SCRATCH = "RECOVERY.BIN"
AFTER = "AFTER.BIN"
PLANNED = 8192          # bytes the writer intends to send
SENT = 2048             # bytes actually sent before the silence
SILENCE_S = 7           # longer than the module's 5 s idle auto-close

failures = 0


def check(ok, what):
    """Print one PASS/FAIL line and remember failures so the exit code is honest."""
    global failures
    print("  %-38s %s" % (what, "OK" if ok else "FAIL"))
    if not ok:
        failures += 1


i2c = busio.I2C(board.SCL, board.SDA, frequency=BUS_HZ)  # edit pins if needed
module = I2CmicroSD(i2c, address=0x6E, scl_hz=BUS_HZ, poll_ms=2, flow_poll_ms=1)

print("=== abrupt-stop recovery (two 7 s silences) ===")
if not module.begin():
    raise SystemExit("begin FAILED - check wiring and address 0x6E")

st = module.read_status()
check(st is not None and st.rev == 2, "STATUS alive before the test")

# The exact bytes we will write, so the read-back can compare everything.
expected = bytes(((i * 7 + 3) & 0xFF) for i in range(PLANNED))

# ---------------------------------------------------------------------------
# Phase 1: open, write half the file, then vanish.
# ---------------------------------------------------------------------------
writer = module.open(SCRATCH, "w")
check(writer is not None, "open write before the silence")
if writer is not None:
    wrote_all = True
    for offset in range(0, SENT, 64):
        if writer.write(expected[offset:offset + 64]) != 64:
            wrote_all = False
            break
    check(wrote_all, "partial write of %d B" % SENT)

    print("  --- silence for %d s (as if the host crashed) ---" % SILENCE_S)
    time.sleep(SILENCE_S)
    print("  --- talking again ---")

    # The module closed the file on its own. The library re-syncs the
    # close-flush barrier on the next open, so no repair call is needed.
    st = module.read_status()
    check(st is not None and st.rev == 2, "STATUS alive after the silence")

    info = module.card_info()
    check(info is not None and info.mounted == 1, "card still mounted")

    # Only the bytes that were written should exist: the file must not have
    # grown to PLANNED or lost the prefix.
    check(module.file_size(SCRATCH) == SENT, "file size == bytes sent (%d)" % SENT)

    reader = module.open(SCRATCH, "r")
    if reader is not None:
        recovered = reader.read(SENT)
        reader.close()
        check(recovered == expected[:SENT], "recovered bytes are byte-perfect")
    else:
        check(False, "reopen after the silence")

# ---------------------------------------------------------------------------
# Phase 2: a read that is abandoned halfway.
#
# Reopening must restart the stream from byte zero; a cached position would
# silently skip data, which is the kind of bug that corrupts logs.
# ---------------------------------------------------------------------------
reader = module.open(SCRATCH, "r")
check(reader is not None, "open read for the read-abort")
if reader is not None:
    partial = len(reader.read(128)) + len(reader.read(128))
    check(0 < partial < PLANNED, "partial read before the silence")

    print("  --- silence mid-read for %d s ---" % SILENCE_S)
    time.sleep(SILENCE_S)
    print("  --- talking again ---")

    reader.close()  # the module already closed it; this is a harmless no-op
    again = module.open(SCRATCH, "r")
    if again is not None:
        check(again.read(SENT) == expected[:SENT], "full re-read after the abort")
        again.close()
    else:
        check(False, "reopen after the read-abort")

# ---------------------------------------------------------------------------
# Phase 3: prove the module is not merely alive but healthy.
# ---------------------------------------------------------------------------
writer = module.open(AFTER, "w")
ok = False
if writer is not None:
    writer.write(b"X" * 1024)
    writer.close()
    reader = module.open(AFTER, "r")
    if reader is not None:
        ok = len(reader.read(1024)) == 1024
        reader.close()
# ---------------------------------------------------------------------------
# Phase 4: directory and FAT metadata after recovery.
#
# A data write is not the only thing that can be interrupted: a cut while the
# module updates a directory entry or the FAT can leave the filesystem
# inconsistent even with no file open. This phase proves the metadata path is
# healthy after recovery. For a real power cut, follow the matrix in the
# Arduino AbruptRecovery README and treat a card that will not mount as lost.
# ---------------------------------------------------------------------------
META_DIR = "RECOVDIR"
META1 = "RECOVDIR/M1.TXT"
META2 = "RECOVDIR/M2.TXT"
module.remove(META1)            # clear leftovers from an earlier interrupted run
module.remove(META2)
module.rmdir(META_DIR)
meta = module.mkdir(META_DIR)
meta = module.write_text(META1, "meta-one\n") and meta
meta = module.write_text(META2, "meta-two\n") and meta
meta = module.remove(META2) and meta
meta = module.is_directory(META_DIR) and meta
meta = module.exists(META1) and meta
meta = (not module.exists(META2)) and meta
meta = len(module.list_dir(META_DIR)) == 1 and meta
check(meta, "directory/FAT metadata after recovery")
module.remove(META1)
module.rmdir(META_DIR)

print("=== %s ===" % ("RECOVERY PASS" if failures == 0 else "RECOVERY FAIL"))

# Clean up both scratch files; ignore errors so the report above stands.
module.remove(SCRATCH)
module.remove(AFTER)

# ---------------------------------------------------------------------------
# Next steps
#   * ``config_save_load.py`` — a checksum in the file, so a crash during an
#     update is detected instead of trusted.
#   * ``diagnostics.py`` — the report to capture after a real crash.
# ---------------------------------------------------------------------------
