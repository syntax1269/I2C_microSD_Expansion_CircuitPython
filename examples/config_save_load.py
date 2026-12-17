# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""config_save_load — settings that survive a reboot, without trusting luck.

Saving a configuration file looks trivial until power is lost halfway
through the write. This example shows a pattern that detects an incomplete
update and recovers from it:

    1. write the new settings to a temporary file,
    2. remove the live file,
    3. copy the staged bytes into place,
    4. delete the temporary file.

The module has no atomic rename, so step 2..3 has a window where no valid
file exists. The file therefore carries its own checksum: a half-written or
missing config is detected at boot and the program falls back to defaults
instead of acting on garbage.

It also shows the checked query variants. ``exists()`` returns False both
for "no such file" and for "the I²C transaction failed"; ``exists_checked()``
returns ``(ok, value)`` so the two cases can be handled differently - which
matters when the difference is a wiring fault rather than a first boot.

What you need
    * the module and a FAT16/FAT32/exFAT card,
    * SDA, SCL, GND, 3.3 V (or 5 V).

Run it twice: the first run creates defaults, the second loads them and then
updates the threshold.
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

CFG_PATH = "CONFIG.INI"
TMP_PATH = "CONFIG.TMP"
MAX_CONFIG_BYTES = 63   # a config line is tiny; refuse anything larger

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("config_save_load: module not found - check wiring")


def checksum(prefix):
    """XOR of every byte in ``prefix`` - small, fast, and enough to spot damage."""
    value = 0
    for byte in prefix:
        value ^= byte
    return value


def format_config(threshold, interval_ms):
    """Render the settings as one ASCII line with a trailing checksum."""
    prefix = "T=%d,I=%d," % (threshold, interval_ms)
    return "%sX=%02X\n" % (prefix, checksum(prefix.encode("ascii")))


def parse_config(text):
    """Return (threshold, interval) or None when the line is damaged."""
    try:
        mark = text.index("X=")
        expected = int(text[mark + 2:].strip(), 16)
        if expected != checksum(text[:mark].encode("ascii")):
            return None
        threshold = int(text[text.index("T=") + 2:].split(",")[0])
        interval = int(text[text.index("I=") + 2:].split(",")[0])
        return (threshold, interval)
    except (ValueError, IndexError):
        return None


def write_all(path, text):
    """Write a complete file in one open/write/close sequence.

    The context manager closes the file on the way out, and close() only
    returns once the bytes are committed, so a True here means "on the card".
    """
    try:
        with microSDexp.open(path, "w") as handle:
            return handle.write(text.encode("ascii")) == len(text)
    except OSError:
        return False


def stage_and_install(text):
    """Stage to a temp file, retire the old file, install the staged bytes."""
    if not write_all(TMP_PATH, text):
        return False

    # A brand-new card has no live file; REMOVE_FILE on a missing path errors,
    # so ask first. ``exists_checked`` tells a real "missing" apart from a
    # failed bus transaction, which should abort the update.
    ok, present = microSDexp.exists_checked(CFG_PATH)
    if not ok:
        return False
    if present and not microSDexp.remove(CFG_PATH):
        return False
    if not write_all(CFG_PATH, text):
        return False

    microSDexp.remove(TMP_PATH)  # best-effort cleanup; failure is harmless
    return True


def load_config():
    """Return the stored settings, or None when absent or damaged."""
    ok, present = microSDexp.exists_checked(CFG_PATH)
    if not ok:
        print("config_save_load: exists_checked failed (bus or card error)")
        return None
    if not present:
        return None

    ok, size = microSDexp.file_size_checked(CFG_PATH)
    if not ok or size == 0 or size > MAX_CONFIG_BYTES:
        return None

    try:
        with microSDexp.open(CFG_PATH, "r") as handle:
            raw = handle.read(size)
    except OSError:
        return None
    return parse_config(raw.decode("ascii", "ignore"))


# ---------------------------------------------------------------------------
# Boot: load, or install defaults on a blank card.
# ---------------------------------------------------------------------------
config = load_config()
if config is None:
    config = (512, 250)
    if not stage_and_install(format_config(*config)):
        raise SystemExit("config_save_load: could not create defaults")
    print("config_save_load: created default config")
else:
    print("config_save_load: loaded existing config")

print(format_config(*config).rstrip())

# ---------------------------------------------------------------------------
# A settings change: bump the threshold and persist it through the staged
# path. If power dies between the remove and the rewrite, the next boot sees
# a missing or checksum-bad file and falls back to defaults - never to a
# half-applied setting.
# ---------------------------------------------------------------------------
config = (768, config[1])
if stage_and_install(format_config(*config)):
    print("config_save_load: settings updated")
else:
    print("config_save_load: update FAILED - next boot uses defaults")

# ---------------------------------------------------------------------------
# Next steps
#   * ``append_and_list.py`` — the plain query forms, for when a failure can
#     simply be treated as "no".
#   * ``abrupt_recovery.py`` — what the module does when the host vanishes.
# ---------------------------------------------------------------------------
