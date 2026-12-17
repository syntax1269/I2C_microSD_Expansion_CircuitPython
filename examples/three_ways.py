# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""Three ways to use the card — direct files, VFS facade, raw block device.

What you will learn
    * Way 1: the direct file API — ``open()``, ``write()``, and close, then
      reopen for reading;
    * Way 2: the ``I2CmicroSDVfs`` facade — VFS-style ``open()``, ``listdir()``,
      ``stat()`` and ``statvfs()`` over the same module;
    * Way 3: raw 512-byte sectors through ``I2CSDBlockDev`` — switch the module
      to raw storage mode, read sector 0, and switch back to file mode;
    * how capability byte 21 (``current_storage_mode``) reports the active
      mode: ``0`` = file mode, ``1`` = raw block mode;
    * who owns the filesystem in raw block mode: the module file API is
      disabled (``WRONG_MODE``) and the host owns the card; only one side owns
      the filesystem at a time.

What you need
    * an I²C microSD Expansion module with a FAT16/FAT32/exFAT card for the
      file-mode parts (Way 1 and Way 2),
    * a CircuitPython board with a free ``busio.I2C`` bus.

Safety
    * Raw mode persists in module EEPROM across power cycles. While raw mode
      is active the module file API is disabled (``WRONG_MODE``) and the host
      owns the card; only one side owns the filesystem at a time. Never use the
      module file API and a host-mounted filesystem concurrently.
    * This example mounts no host filesystem, so it restores file mode in a
      ``finally`` block and prints a warning if the module does not confirm
      file mode. If you mount ``VfsFat`` or ``VfsLfs2`` on ``I2CSDBlockDev``,
      unmount and sync it before ``set_block_mode(0)``; never switch to file
      mode while a host filesystem is mounted. A program that keeps a host
      filesystem mounted should stay in raw mode.
    * Raw mode bypasses the module's filesystem. Set ``ALLOW_RAW_WRITE = True``
      only on a scratch card. The write test rewrites sector 0 with the exact
      bytes it just read, so the content stays the same, but a power loss
      during the write can still corrupt it.

What you should see on the serial console
    ``storage mode: 0 (0=file, 1=raw)``
    then the direct and VFS round trips, then raw mode reporting
    ``storage mode after switch: 1`` and ``returned to file mode``.
    With the default ``ALLOW_RAW_WRITE = False`` the raw write is skipped.
"""

import board
import busio

from i2c_microsd_module import (
    I2CmicroSD,
    I2CmicroSDVfs,
    I2CSDBlockDev,
    protocol,
)

# Raw write test: True rewrites sector 0 unchanged. Use a scratch card only.
ALLOW_RAW_WRITE = False

PATH_DIRECT = "/THREEWAYS_DIRECT.TXT"
PATH_VFS = "/THREEWAYS_VFS.TXT"
PATH_AFTER_RAW = "/THREEWAYS_AFTER.TXT"

# ---------------------------------------------------------------------------
# 1. Create the I²C bus and probe the module.
# ---------------------------------------------------------------------------
i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)

if not microSDexp.begin():
    raise SystemExit("module not found (error %r)" % microSDexp.last_error)

# ---------------------------------------------------------------------------
# 2. Ask which mode the module is in.
#
# CAPABILITIES byte 21 is the authoritative storage mode. The driver caches
# the frame and refreshes it after begin(), reboot() and a mode switch.
# ---------------------------------------------------------------------------
caps = microSDexp.capabilities()
if caps is None:
    raise SystemExit("capabilities unavailable (error %r)" % microSDexp.last_error)

print("storage mode: %d (0=file, 1=raw)" % caps.current_storage_mode)

raw_read = bool(caps.features_a & protocol.MICROSDEXP_CAP_RAW_READ)
raw_write = bool(caps.features_a & protocol.MICROSDEXP_CAP_RAW_WRITE)
mode_switch = (
    bool(caps.features_a & protocol.MICROSDEXP_CAP_BLOCK_MODE)
    and bool(caps.features_b & protocol.MICROSDEXP_CAPB_BLOCK_MODE_PERSIST)
)
print(
    "raw features: read=%s write=%s mode_switch=%s persist=%s"
    % (
        raw_read,
        raw_write,
        bool(caps.features_a & protocol.MICROSDEXP_CAP_BLOCK_MODE),
        bool(caps.features_b & protocol.MICROSDEXP_CAPB_BLOCK_MODE_PERSIST),
    )
)

# The file-mode examples below require file mode. If a previous run left the
# module in raw mode, switch it back only when no host filesystem is mounted
# on the card. If a host filesystem is mounted, unmount and sync it first.
if caps.current_storage_mode != 0:
    if not mode_switch:
        raise SystemExit("module is in raw mode and cannot switch back")
    print("module was in raw mode; switching to file mode")
    if not microSDexp.set_block_mode(0):
        raise SystemExit("could not enter file mode (error %r)" % microSDexp.last_error)

# ---------------------------------------------------------------------------
# 3. Way 1: direct file API.
#
# One file open at a time. The handle is a context manager; leaving the with
# block flushes and closes it and waits for the commit.
# ---------------------------------------------------------------------------
with microSDexp.open(PATH_DIRECT, "w") as f:
    f.write(b"way 1: direct file API\n")

with microSDexp.open(PATH_DIRECT, "r") as f:
    print("way 1 (direct):", f.read(64))

# ---------------------------------------------------------------------------
# 4. Way 2: VFS-style facade.
#
# CircuitPython has no pluggable vfs.mount() API, so I2CmicroSDVfs exposes the
# same VFS-style methods directly: mount(), umount(), open(), listdir(),
# stat() and statvfs(). It keeps the single-open-file rule and maps driver
# errors to OSError.
# ---------------------------------------------------------------------------
vfs = I2CmicroSDVfs(microSDexp)
vfs.mount()
try:
    with vfs.open(PATH_VFS, "w") as f:
        f.write("way 2: VFS facade\n")

    with vfs.open(PATH_VFS, "r") as f:
        print("way 2 (VFS):", f.read(64))

    print("vfs listdir:", vfs.listdir("/"))
    st = vfs.stat(PATH_VFS)
    print("vfs stat size:", st[6])
    fs = vfs.statvfs("/")
    print("vfs statvfs block size:", fs[0], "blocks:", fs[2])
finally:
    vfs.umount()

# ---------------------------------------------------------------------------
# 5. Way 3: raw block device.
#
# Raw mode gives the host 512-byte sectors and does not mount a filesystem.
# The module file API is disabled while raw mode is active; only one side
# owns the filesystem at a time. This example never mounts a host filesystem.
# Outside raw mode, or without the advertised feature bits, the raw calls
# refuse with WRONG_MODE or UNSUPPORTED before any bus traffic.
# ---------------------------------------------------------------------------
if not (raw_read and raw_write and mode_switch):
    print("raw block mode is not advertised by this module; skipping Way 3")
else:
    in_raw = False
    try:
        if not microSDexp.set_block_mode(1):
            raise SystemExit(
                "could not enter raw mode (error %r)" % microSDexp.last_error
            )
        in_raw = True

        # Re-check the capability frame: byte 21 must now report raw mode.
        caps = microSDexp.capabilities()
        if caps is None:
            raise SystemExit("capabilities unavailable after mode switch")
        print("storage mode after switch:", caps.current_storage_mode)
        if caps.current_storage_mode != 1:
            raise SystemExit("module did not report raw mode")

        blocks = I2CSDBlockDev(microSDexp)
        total = blocks.ioctl(4)
        size = blocks.ioctl(5)
        print("block count: %d, sector size: %d" % (total, size))

        sector0 = bytearray(512)
        if blocks.readblocks(0, sector0) is not None:
            raise SystemExit(
                "sector read failed (error %r)" % microSDexp.last_error
            )
        print("sector 0 starts with:", bytes(sector0[:8]))

        if ALLOW_RAW_WRITE:
            # Rewrite the same bytes, exercising the write path without
            # changing the card's content. Still only for a scratch card.
            if blocks.writeblocks(0, sector0) is not None:
                raise SystemExit(
                    "sector write failed (error %r)" % microSDexp.last_error
                )
            print("raw write-back of sector 0 ok")
        else:
            print(
                "raw write skipped (set ALLOW_RAW_WRITE = True on a scratch card)"
            )
    finally:
        # This example never mounts a host filesystem, so restoring file mode
        # here is safe. If you mount VfsFat or VfsLfs2 on I2CSDBlockDev,
        # unmount and sync it before set_block_mode(0); never switch while a
        # host filesystem is mounted. Raw mode persists across reboots, so a
        # failure here must be visible to the operator.
        if in_raw:
            if microSDexp.set_block_mode(0):
                print("returned to file mode")
            else:
                print(
                    "WARNING: could not return to file mode (error %r); "
                    "raw mode persists across reboots" % microSDexp.last_error
                )

    caps = microSDexp.capabilities()
    if caps is not None:
        print("storage mode after cleanup:", caps.current_storage_mode)

    if caps is not None and caps.current_storage_mode == 0:
        # Prove the direct file API works again after raw mode.
        with microSDexp.open(PATH_AFTER_RAW, "w") as f:
            f.write(b"file mode restored\n")
        with microSDexp.open(PATH_AFTER_RAW, "r") as f:
            print("file API after raw mode:", f.read(64))
    else:
        print("skipping file-mode check: module is not in file mode")
