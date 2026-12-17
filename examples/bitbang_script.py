# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""bitbang_script — let the module produce timed edges on its own.

Asking a host to toggle a pin over I²C gives you jitter measured in
milliseconds. Instead, load a tiny token script into the module's 256-byte
workspace and start it: the module then drives the pin with microsecond
timing and no bus traffic at all, which is how you get a clean blink, a burst
or a beep while your program does something else.

Wiring
    Whatever the pin should drive: an LED with a series resistor to GND, a
    scope probe, a small piezo, or the DIN of a WS2812B strip.

Script tokens
    0x01              SET_HIGH
    0x02              SET_LOW
    0x03  usL usH     DELAY_US   1..65535 us (little-endian)
    0x04  ms          DELAY_MS   1..255 ms
    0x05  target cnt  LOOP_GOTO  jump to byte offset <target>, <cnt> passes
    anything else ends the script

Rules
    1. select the pin as a digital output (set_pin_mode) and hand it to the
       engine (bitbang_set_mode) before buffering anything;
    2. clear the workspace before loading, or a shorter script runs on into
       whatever the previous one left behind;
    3. a run is limited to roughly 8.2 s, and no I²C command may reach the
       module while the script plays - that is what the sleeps below are for.
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD, protocol

# PA5 is the usual pin; IDs 2 and 3 (PB2/PB3 or PA6/PA7) work the same way.
BB_PIN = protocol.MICROSDEXP_PIN_PA5
BUS_HZ = 400000

# Blink: 200 ms high, 200 ms low, five passes (about 2 s).
# Byte offsets: 0 SET_HIGH, 1 DELAY_MS(200), 3 SET_LOW, 4 DELAY_MS(200),
#               6 LOOP_GOTO(target 0, 5 passes)
BLINK = bytes([
    0x01, 0x04, 200,      # SET_HIGH, DELAY_MS 200
    0x02, 0x04, 200,      # SET_LOW,  DELAY_MS 200
    0x05, 0x00, 5,        # LOOP_GOTO target 0, five passes
])

# Burst: twenty 1 ms pulses, then the line idles low.
# Offsets: 0 SET_HIGH, 1 DELAY_US(1000), 4 SET_LOW, 5 DELAY_US(1000),
#          8 LOOP_GOTO(target 0, 20 passes)
BURST = bytes([
    0x01, 0x03, 0xE8, 0x03,   # SET_HIGH, DELAY_US 1000 (0x03E8)
    0x02, 0x03, 0xE8, 0x03,   # SET_LOW,  DELAY_US 1000
    0x05, 0x00, 20,           # LOOP_GOTO target 0, twenty passes
])

i2c = busio.I2C(board.SCL, board.SDA, frequency=BUS_HZ)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=BUS_HZ)
if not microSDexp.begin():
    raise SystemExit("bitbang_script: module not found - check wiring and 0x6E")

# ---------------------------------------------------------------------------
# Hand the pin to the bit-bang engine.
#
# set_pin_mode() is the GPIO mode; bitbang_set_mode() tells the engine which
# pin to drive. Both are needed, and both are checked: skipping the first
# leaves a high-impedance pin that looks like a dead LED.
# ---------------------------------------------------------------------------
if not microSDexp.set_pin_mode(BB_PIN, 0):
    raise SystemExit("bitbang_script: set_pin_mode failed")
time.sleep(0.150)  # let the pin settle
if not microSDexp.bitbang_set_mode(BB_PIN):
    raise SystemExit("bitbang_script: bitbang_set_mode failed")
microSDexp.bitbang_clear()  # no stale tokens behind the scripts below


def play(script, play_s):
    """Load one script, start it once, and wait for it to finish.

    ``play_s`` must be at least the script's duration: the module plays it
    after ACKing the execute command, and another I²C command would corrupt
    the timing (and the script's view of its workspace).
    """
    if not microSDexp.bitbang_buffer(0, script):
        print("  buffer FAILED err=%d" % microSDexp.last_error)
        return False
    if not microSDexp.bitbang_execute(protocol.MICROSDEXP_BITBANG_PROFILE_SCRIPT):
        print("  execute FAILED err=%d" % microSDexp.last_error)
        return False
    time.sleep(play_s)  # the module is playing: keep the bus quiet
    return True


print("BitBangScript: 5 x 200 ms blink (about 2 s)")
ok = play(BLINK, 2.1)
time.sleep(0.2)

print("BitBangScript: 20 x 1 ms pulse burst (about 40 ms)")
microSDexp.bitbang_clear()  # the burst is shorter than the blink
ok = play(BURST, 0.1) and ok

print("BitBangScript: PASS" if ok else "BitBangScript: FAIL")

# ---------------------------------------------------------------------------
# Next steps
#   * ``threshold_bitbang_alert.py`` — trigger a script from a sensor value.
#   * ``neopixel_blit.py`` — a script that carries a whole LED frame.
# ---------------------------------------------------------------------------
