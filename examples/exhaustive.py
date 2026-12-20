# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""exhaustive — the full command-table acceptance test.

Use this when you want to prove that a module and card are healthy end to
end, for example before shipping a product or after changing the wiring.
It walks the public command table one command at a time and prints PASS/FAIL
per check, plus a summary with the checks that failed.

    [01] 0x0F VERSION            PASS v...
    [02] 0x1B MODULE_CLOCK       PASS 20000000 Hz
    ...

What it covers
    identity and status, the capability frame, card info, pin modes and pin
    control, the software RTC, a 64 KB streaming round trip with CRC32, the
    legacy one-shot file commands, directory operations, the bit-bang engine,
    the I²C address change (and its restore), and a final reboot.

DESTRUCTIVE STEP
    The FORMAT command wipes the card. It is skipped unless you set
    ``WIPE_CARD = True`` below, because a new user should never lose data by
    running an example. Everything else is non-destructive and cleans up
    after itself.

What you need
    * the module and a FAT16/FAT32/exFAT card,
    * SDA, SCL, GND, 3.3 V (or 5 V).

A note on the address change
    The test moves the module to 0x6A and back to 0x6E. If the restore step
    fails (power loss at exactly the wrong moment), the module stays at 0x6A
    and ``begin()`` at 0x6E will not find it. Recovering is a one-line raw
    command, documented in the wiki; it is not a brick.
"""

import binascii
import time

import board
import busio

from i2c_microsd_module import I2CmicroSD, protocol

BUS_HZ = 400000
TOTAL_BYTES = 65536
WIPE_CARD = False   # True: run the destructive FORMAT check as well

step = 0
failures = []


def check(ok, command, name, detail=""):
    """Record one result and print it in a fixed, greppable format."""
    global step
    step += 1
    print("[%02d] 0x%02X %-18s %s %s"
          % (step, command, name, "PASS" if ok else "FAIL", detail))
    if not ok:
        failures.append("0x%02X %s %s" % (command, name, detail))


def version_ok(text):
    """True when the banner starts with a dotted revision ('v<major>.<minor>...')."""
    if not text:
        return False
    first = text.splitlines()[0]
    if not first.startswith("v"):
        return False
    tokens = first[1:].split()
    token = tokens[0] if tokens else ""
    parts = token.split(".")
    return len(parts) >= 2 and all(part.isdigit() for part in parts)


def legacy(module, command, path, payload=None):
    """Submit a filename, then a legacy command, and wait for completion.

    The legacy commands (0x01..0x0B) take the path in a separate FILENAME
    command. This helper keeps that two-step dance in one place instead of
    repeating it at every call site.
    """
    status = module.read_status()
    if status is None:
        return -1
    done_before = status.op_done
    if not module.raw_write(protocol.MICROSDEXP_CMD_FILENAME, path.encode()):
        return -1
    if payload is None:
        accepted = module.raw_write(command)
    else:
        accepted = module.raw_write(command, payload)
    if not accepted:
        return -1
    return module.wait_for_op_complete(done_before)


i2c = busio.I2C(board.SCL, board.SDA, frequency=BUS_HZ)  # edit pins if needed
module = I2CmicroSD(i2c, address=0x6E, scl_hz=BUS_HZ,
                    poll_ms=2, flow_poll_ms=1)
print("=== command table: %d B payload at %d Hz ===" % (TOTAL_BYTES, BUS_HZ))
if not module.begin():
    raise SystemExit("begin FAILED - check wiring and address 0x6E")

status = module.read_status()
if status is None or status.rev != 2:
    raise SystemExit("STATUS did not answer with the current protocol revision")

# ---------------------------------------------------------------------------
# Identity and health (read-only)
# ---------------------------------------------------------------------------
banner = module.version()
check(version_ok(banner), 0x0F, "VERSION",
      banner.splitlines()[0] if banner else "")

clock_hz = module.module_clock_hz()
check(clock_hz > 0, 0x1B, "MODULE_CLOCK", "%d Hz" % clock_hz)

modes = module.pin_modes()
check(len(modes) == 6 and all(m is None or 0 <= m <= 4 for m in modes.values()),
      0x1E, "PIN_MODE_READ", str(modes))

label = module.volume_name()
check(isinstance(label, str), 0x1F, "VOLUME_NAME", label or "(none)")

kelvin = module.temperature_k()
check(250 <= kelvin <= 340, 0x17, "TEMP_READ", "%d K" % kelvin)

# ---------------------------------------------------------------------------
# Analog inputs
#
# PA5 must be switched to analog mode (4) before its ADC is meaningful, then
# switched back to output so the rest of the test starts from a known state.
# ---------------------------------------------------------------------------
module.raw_write(protocol.MICROSDEXP_CMD_PA5_SET_MODE, bytes([4]))
adc = module.adc_pa5()
check(adc != 0xFFFF, 0x18, "ADC_READ_PA5", "%d" % adc)
module.raw_write(protocol.MICROSDEXP_CMD_PA5_SET_MODE, bytes([0]))

# The legacy ID 3 ADC read command has no channel and answers 0xFF.
pa7 = module.raw_read(protocol.MICROSDEXP_CMD_ADC_READ_PA7, 1)
check(pa7 == b"\xff", 0x19, "ADC_READ_PA7", pa7.hex())

state = module.raw_read(protocol.MICROSDEXP_CMD_PIN_STATE_READ, 1)
check(len(state) == 1, 0x1C, "PIN_STATE_READ",
      "mask=0x%02X" % state[0] if state else "short")

status = module.read_status()
check(status is not None and status.rev == 2 and status.state < 8
      and status.error < 7, 0x20, "STATUS",
      "state=%d rxFree=%d" % (status.state, status.rx_free))

info = module.card_info()
check(info is not None and info.mounted == 1 and info.fat_type in (12, 16, 32, 64)
      and info.sck_hz > 0, 0x29, "CARD_INFO",
      "mounted=%d fat=%d" % (info.mounted, info.fat_type) if info else "none")

# ---------------------------------------------------------------------------
# Pin modes and control
#
# Each pin accepts its supported mode range and NACKs one past the end; a
# control write is accepted in output mode and refused in input mode. This is
# the module defending itself, not library logic.
# ---------------------------------------------------------------------------
ok = all(module.raw_write(protocol.MICROSDEXP_CMD_PA5_SET_MODE, bytes([m]))
         for m in range(5))
rejected = not module.raw_write(protocol.MICROSDEXP_CMD_PA5_SET_MODE, bytes([5]))
check(ok and rejected, 0x10, "PA5_SET_MODE", "0-4 ACK, 5 NACK")

e1 = module.raw_write(protocol.MICROSDEXP_CMD_PA5_SET_MODE, bytes([0]))
e2 = module.raw_write(protocol.MICROSDEXP_CMD_PA5_CONTROL, bytes([1]))
e3 = module.raw_write(protocol.MICROSDEXP_CMD_PA5_SET_MODE, bytes([2]))
e4 = module.raw_write(protocol.MICROSDEXP_CMD_PA5_CONTROL, bytes([1]))
check(e1 and e2 and e3 and not e4, 0x11, "PA5_CONTROL", "out ACK, input NACK")
module.raw_write(protocol.MICROSDEXP_CMD_PA5_SET_MODE, bytes([0]))

caps = module.capabilities()
pa6_mask = (caps.pin_mode_mask(protocol.MICROSDEXP_PIN_PA6)
            if caps is not None else 0x0F)
pa7_mask = (caps.pin_mode_mask(protocol.MICROSDEXP_PIN_PA7)
            if caps is not None else 0x0F)
ok = all(module.raw_write(protocol.MICROSDEXP_CMD_PA6_SET_MODE, bytes([m]))
         == bool(pa6_mask & (1 << m)) for m in range(5))
rejected = not module.raw_write(protocol.MICROSDEXP_CMD_PA6_SET_MODE, bytes([5]))
check(ok and rejected, 0x12, "PA6_SET_MODE", "capability mask 0x%02X" % pa6_mask)
e1 = module.raw_write(protocol.MICROSDEXP_CMD_PA6_SET_MODE, bytes([0]))
e2 = module.raw_write(protocol.MICROSDEXP_CMD_PA6_CONTROL, bytes([1]))
e3 = module.raw_write(protocol.MICROSDEXP_CMD_PA6_SET_MODE, bytes([2]))
e4 = module.raw_write(protocol.MICROSDEXP_CMD_PA6_CONTROL, bytes([1]))
check(e1 and e2 and e3 and not e4, 0x13, "PA6_CONTROL", "out ACK, input NACK")
module.raw_write(protocol.MICROSDEXP_CMD_PA6_SET_MODE, bytes([0]))

ok = all(module.raw_write(protocol.MICROSDEXP_CMD_PA7_SET_MODE, bytes([m]))
         == bool(pa7_mask & (1 << m)) for m in range(5))
rejected = not module.raw_write(protocol.MICROSDEXP_CMD_PA7_SET_MODE, bytes([5]))
check(ok and rejected, 0x14, "PA7_SET_MODE", "capability mask 0x%02X" % pa7_mask)
e1 = module.raw_write(protocol.MICROSDEXP_CMD_PA7_SET_MODE, bytes([0]))
e2 = module.raw_write(protocol.MICROSDEXP_CMD_PA7_CONTROL, bytes([1]))
e3 = module.raw_write(protocol.MICROSDEXP_CMD_PA7_SET_MODE, bytes([2]))
e4 = module.raw_write(protocol.MICROSDEXP_CMD_PA7_CONTROL, bytes([1]))
check(e1 and e2 and e3 and not e4, 0x15, "PA7_CONTROL", "out ACK, input NACK")
module.raw_write(protocol.MICROSDEXP_CMD_PA7_SET_MODE, bytes([0]))

# ---------------------------------------------------------------------------
# Software RTC: exactly six bytes are accepted, seven are NACKed.
# ---------------------------------------------------------------------------
e1 = module.raw_write(protocol.MICROSDEXP_CMD_CLOCK, bytes([26, 11, 7, 12, 30, 0]))
e2 = module.raw_write(protocol.MICROSDEXP_CMD_CLOCK,
                      bytes([26, 11, 7, 12, 30, 0, 0]))
check(e1 and not e2, 0x0E, "CLOCK_SET", "6B ACK, 7B NACK")

# ---------------------------------------------------------------------------
# Streaming file API: 64 KB out, 64 KB back, CRC32 checked.
# ---------------------------------------------------------------------------
def pattern(start, count):
    """The 64 KB test pattern, one 64-byte tile at a time.

    Built on demand rather than held in a list: on a small board the 64 KB
    buffer alone can exhaust the heap before the transfer starts.
    """
    return bytes((i * 7 + 3) & 0xFF for i in range(start, start + count))

writer = module.open("FullCmd.BIN", "w")
check(writer is not None, 0x21, "OPEN_WRITE", "FullCmd.BIN")
if writer is not None:
    wrote_all = True
    for offset in range(0, TOTAL_BYTES, 64):
        if writer.write(pattern(offset, 64)) != 64:
            wrote_all = False
            break
    committed = wrote_all and module.sync()
    closed = writer.close()
    check(wrote_all and committed and closed, 0x22, "WRITE",
          "committed=%s closed=%s" % (committed, closed))

reader = module.open("FullCmd.BIN", "r")
check(reader is not None, 0x25, "OPEN_READ", "FullCmd.BIN")
if reader is not None:
    crc = 0
    received = 0
    mismatches = 0
    while received < TOTAL_BYTES:
        data = reader.read(min(256, TOTAL_BYTES - received))
        if not data:
            break
        crc = binascii.crc32(data, crc)
        if data != pattern(received, len(data)):
            mismatches += 1
        received += len(data)
    reader.close()
    digest = crc & 0xFFFFFFFF
    check(received == TOTAL_BYTES and mismatches == 0
          and digest == 0xD660AF09, 0x23, "READ",
          "recv=%d hash=%08X" % (received, digest))

# A redundant close-flush must still ACK (the module tolerates it).
check(module.raw_write(protocol.MICROSDEXP_CMD_CLOSE_FLUSH),
      0x24, "CLOSE_FLUSH", "redundant")

# ---------------------------------------------------------------------------
# Legacy one-shot commands and directory operations
# ---------------------------------------------------------------------------
DIR = "FullCmdDir"
FILE = DIR + "/FullCmdFile.BIN"
MISSING = DIR + "/NoSuchFile.BIN"

check(module.mkdir(DIR) or module.is_directory(DIR), 0x09, "MAKE_DIR", DIR)
check(legacy(module, protocol.MICROSDEXP_CMD_LIST_DIR, DIR) == 0,
      0x08, "LIST_DIR", "err=0")
check(module.is_directory(DIR), 0x07, "IS_DIRECTORY", DIR)

# A path longer than the protocol allows must be refused, not truncated.
check(not module.raw_write(protocol.MICROSDEXP_CMD_FILENAME, b"A" * 260),
      0x01, "FILENAME", "260B NACK expected")

payload1 = bytes(((i * 5 + 11) & 0xFF) for i in range(64))
check(legacy(module, protocol.MICROSDEXP_CMD_WRITE_FILE, FILE, payload1) == 0,
      0x02, "WRITE_FILE", "err=0")
check(module.exists(FILE), 0x06, "FILE_EXISTS", FILE)
check(not module.exists(MISSING), 0x06, "FILE_EXISTS-missing", MISSING)
check(module.file_size(FILE) == 64, 0x05, "FILE_SIZE", "64")
check(not module.is_directory(FILE), 0x07, "IS_DIRECTORY-file", "file")

payload2 = bytes(((i * 3 + 7) & 0xFF) for i in range(32))
check(legacy(module, protocol.MICROSDEXP_CMD_APPEND_FILE, FILE, payload2) == 0,
      0x04, "APPEND_FILE", "32B")
check(module.file_size(FILE) == 96, 0x05, "FILE_SIZE-append", "96")

size = module.file_size(FILE)
check(size == 96 and legacy(module, protocol.MICROSDEXP_CMD_READ_FILE, FILE) == 0,
      0x03, "READ_FILE", "sz=%d" % size)
reader = module.open(FILE, "r")
if reader is not None:
    content_ok = reader.read(size) == payload1 + payload2
    reader.close()
else:
    content_ok = False
check(content_ok, 0x03, "READ_FILE-content", "p1+p2")

check(module.remove(FILE), 0x0B, "REMOVE_FILE", FILE)
check(module.rmdir(DIR), 0x0A, "REMOVE_DIR", DIR)

# ---------------------------------------------------------------------------
# Optional destructive step: FORMAT.
#
# The mode gate is always tested (mode 3 must be NACKed); the actual format
# only runs when WIPE_CARD is True.
# ---------------------------------------------------------------------------
check(not module.raw_write(protocol.MICROSDEXP_CMD_FORMAT, bytes([3])),
      0x28, "FORMAT-gate", "mode 3 NACK")
if WIPE_CARD:
    check(module.format(0), 0x28, "FORMAT-submit",
          "mode 0 (auto: FAT16/FAT32 <=32 GiB, exFAT above; mode 2 forces exFAT)")
    mounted = False
    for _ in range(20):
        info = module.card_info()
        if info is not None and info.mounted == 1:
            mounted = True
            break
        time.sleep(3)
    check(mounted, 0x28, "FORMAT", "mounted=%s" % mounted)
    writer = module.open("PostFmt.BIN", "w")
    sane = False
    if writer is not None:
        writer.write(bytes(1024))
        writer.close()
        reader = module.open("PostFmt.BIN", "r")
        if reader is not None:
            sane = len(reader.read(1024)) == 1024
            reader.close()
    check(sane, 0x29, "FORMAT-sanity", "1 KB after format")
else:
    print("      (FORMAT skipped: set WIPE_CARD = True to run it)")

# ---------------------------------------------------------------------------
# Bit-bang engine: clear, select pin, load a 4-byte script, execute, clear.
# ---------------------------------------------------------------------------
check(module.raw_write(protocol.MICROSDEXP_CMD_BITBANG_CLEAR),
      0x2E, "BITBANG_CLEAR-pre", "")
check(module.raw_write(protocol.MICROSDEXP_CMD_BITBANG_SET_MODE, bytes([5])),
      0x2B, "BITBANG_SET_MODE", "PA5=5")
check(module.raw_write(protocol.MICROSDEXP_CMD_BITBANG_BUFFER,
                       bytes([0x00, 0x00, 0x04, 0x02, 0x01, 0x04, 0x01])),
      0x2C, "BITBANG_BUFFER", "4B")
check(module.raw_write(protocol.MICROSDEXP_CMD_BITBANG_EXECUTE, bytes([2])),
      0x2D, "BITBANG_EXECUTE", "script")
time.sleep(0.1)  # let the script finish before touching the workspace
check(module.raw_write(protocol.MICROSDEXP_CMD_BITBANG_CLEAR),
      0x2E, "BITBANG_CLEAR", "")

# ---------------------------------------------------------------------------
# I²C address change, then restore.
#
# Invalid addresses must be refused; a valid one is applied on STOP, so the
# host must talk to the new address immediately afterwards.
# ---------------------------------------------------------------------------
check(not module.raw_write(protocol.MICROSDEXP_CMD_I2C_SET_ADDR, bytes([0x00])),
      0x16, "I2C_SET_ADDR-invalid", "0x00 NACK")
check(module.raw_write(protocol.MICROSDEXP_CMD_I2C_SET_ADDR, bytes([0x6A])),
      0x16, "I2C_SET_ADDR", "->0x6A")
time.sleep(0.05)
module.set_address(0x6A)
banner = module.version()
check(version_ok(banner), 0x16, "I2C_SET_ADDR-verify",
      banner.splitlines()[0] if banner else "")

check(module.raw_write(protocol.MICROSDEXP_CMD_I2C_SET_ADDR, bytes([0x6E])),
      0x16, "I2C_SET_ADDR-restore", "->0x6E")
time.sleep(0.05)
module.set_address(0x6E)
banner = module.version()
check(version_ok(banner), 0x16, "I2C_SET_ADDR-restore-verify",
      banner.splitlines()[0] if banner else "")

# ---------------------------------------------------------------------------
# Reboot, absolutely last: the module stops answering for a moment, then
# must come back with its identity intact.
# ---------------------------------------------------------------------------
check(module.raw_write(protocol.MICROSDEXP_CMD_REBOOT), 0x2F, "REBOOT", "3 s")
time.sleep(3)
banner = module.version()
check(version_ok(banner), 0x2F, "REBOOT-verify",
      banner.splitlines()[0] if banner else "")

print("=== %s: %d checks ==="
      % ("PASS" if not failures else "FAIL", step))
for failure in failures:
    print("FAILED:", failure)

# ---------------------------------------------------------------------------
# Next steps
#   * ``diagnostics.py`` — the report to attach to a support request.
#   * ``sweep.py`` — throughput at three bus clocks.
# ---------------------------------------------------------------------------
