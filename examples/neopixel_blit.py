# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""neopixel_blit — drive a WS2812B strip from the module's bit-bang engine.

The module clocks the LED data out itself, so the host needs no LED library,
no PIO/RMT peripheral and no tightly timed Python loop. The library simply
pushes raw GRB bytes into the module's 256-byte frame workspace; profile 0x01
latches them onto the pin.

Wiring (module expansion header -> strip)
    DATA -> strip DIN (through ~330 ohm)
    GND  -> GND
    V+   -> the strip's own 3.3 V or 5 V supply
    1000 uF across the strip supply, close to the strip.

A 5 V strip needs a level shifter on DIN: the expansion pins are 3.3 V logic.

Three rules the library cannot enforce for you
    1. put the pin in digital-output mode first (set_pin_mode(pin, 0));
    2. clear the workspace before a shorter frame, or leftover bytes from a
       longer earlier frame light extra pixels;
    3. leave about 30 us per pixel plus a latch reset before the next I²C
       command: the module starts clocking the frame out as soon as it ACKs.

Maximum frame
    The workspace is 256 bytes and each pixel needs three, so 85 pixels is
    the hard limit (255 bytes used).
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD, protocol

# Pick the expansion pin your board exposes; PA5 is the usual one.
NEO_PIN = protocol.MICROSDEXP_PIN_PA5
NEO_COUNT = 8                      # pixels on your strip (<= 85)
FRAME_S = 0.002 + (NEO_COUNT * 32) / 1000000.0  # blit time + latch slack

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("neopixel_blit: module not found - check wiring and 0x6E")

# ---------------------------------------------------------------------------
# Prepare the pin.
#
# Mode 0 is a plain digital output, which is what the bit-bang engine needs.
# Mode changes apply immediately in RAM (nothing is written to EEPROM unless
# you call save_pin_mode()), so this is safe to repeat at every boot.
# ---------------------------------------------------------------------------
if not microSDexp.set_pin_mode(NEO_PIN, 0):
    raise SystemExit("neopixel_blit: set_pin_mode failed - use PA5, or ID 2/3 (PA6/PA7 or PA6/PA7)")
time.sleep(0.150)  # let the pin settle before the first frame

# Clear stale workspace bytes so a short frame cannot inherit old pixels.
microSDexp.bitbang_clear()

# One frame, three bytes per pixel, in GRB order (green first).
frame = bytearray(NEO_COUNT * 3)


def fill(red, green, blue):
    """Set every pixel in the local frame buffer to one colour."""
    for pixel in range(NEO_COUNT):
        frame[pixel * 3 + 0] = green
        frame[pixel * 3 + 1] = red
        frame[pixel * 3 + 2] = blue


def show():
    """Push the buffer to the module and wait out the blit."""
    ok = microSDexp.show_neopixels(NEO_PIN, frame)
    time.sleep(FRAME_S)  # the module is clocking the strip: keep I²C quiet
    return ok


all_ok = True

# 1. All off, so the strip starts from a known state.
fill(0, 0, 0)
all_ok = show() and all_ok
time.sleep(0.3)

# 2. The three primaries: if the colours are wrong, the byte order in your
#    strip is RGB rather than GRB (a few clones are).
for red, green, blue in ((255, 0, 0), (0, 255, 0), (0, 0, 255)):
    fill(red, green, blue)
    all_ok = show() and all_ok
    time.sleep(0.4)

# 3. A dim green dot chasing round the strip, twice.
for _ in range(2):
    for pixel in range(NEO_COUNT):
        fill(0, 0, 0)
        frame[pixel * 3 + 1] = 24  # ~10 % green
        all_ok = show() and all_ok
        time.sleep(0.09)

# 4. All off again, so the example leaves the strip dark.
fill(0, 0, 0)
all_ok = show() and all_ok

print("NeoPixelBlit: PASS" if all_ok
      else "NeoPixelBlit: FAIL err=%d" % microSDexp.last_error)

# ---------------------------------------------------------------------------
# Next steps
#   * ``bitbang_script.py`` — the module plays timed edges by itself.
#   * ``threshold_bitbang_alert.py`` — a sensor threshold triggers a strobe.
# ---------------------------------------------------------------------------
