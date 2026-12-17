# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""pwm_fade — dim an LED from a module expansion pin, with no PWM pin on the host.

The module owns a spare pin and a timer, so it can produce PWM while your
board keeps every GPIO for its own work. Two calls do it:

    set_pin_mode(pin, MICROSDEXP_PIN_MODE_PWM_OUTPUT)   select PWM
    pwm_write(pin, duty)                               0 = off, 255 = full

Pin capability
    * Six-pin layout: PA5, PA1 and PA4 produce true PWM; PA6 and PA7 reject
      PWM mode; PA0 is digital-only.
    * Three-pin layout: PA5 and PB2 produce true PWM; PB3 accepts PWM mode
      but behaves as a threshold output (0..127 low, 128..255 high).

Wiring
    LED anode -> 330 ohm -> the expansion pin, LED cathode -> GND.
    (Or a scope on the pin if you would rather see the duty cycle.)

What you will see
    A sawtooth fade: 0 -> 255 -> 0, repeated. Duty steps are 20 ms apart so
    the eye sees a smooth fade rather than a staircase.
"""

import time

import board
import busio

from i2c_microsd_module import I2CmicroSD, protocol

PIN = protocol.MICROSDEXP_PIN_PA5   # PA1/PA4 or PB2 also support PWM
STEP_MS = 0.02                      # 20 ms per duty step

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
if not microSDexp.begin():
    raise SystemExit("module did not answer - check wiring and address 0x6E")

# ---------------------------------------------------------------------------
# Select PWM mode once.
#
# Mode changes apply immediately in RAM; nothing is written to the module's
# EEPROM unless you later call save_pin_mode(). That means an accidental
# mode change disappears at the next power cycle, which is what you want
# while experimenting.
# ---------------------------------------------------------------------------
if not microSDexp.set_pin_mode(PIN, protocol.MICROSDEXP_PIN_MODE_PWM_OUTPUT):
    raise SystemExit("PWM mode rejected for this pin (error %d)"
                     % microSDexp.last_error)

print("fading 0..255..0 - measure the pin or watch the LED")

# ---------------------------------------------------------------------------
# Fade.
#
# ``duty`` is an integer 0..255. The loop walks up to 255 and back down; the
# direction flag is the simplest way to bounce without two copies of the
# body. Every write is checked: a NACK here means the pin is not in PWM mode
# (or the pin does not support it), and silently ignoring that would look
# like a dead LED.
# ---------------------------------------------------------------------------
duty = 0
direction = 1
for _ in range(512):
    if not microSDexp.pwm_write(PIN, duty):
        raise SystemExit("pwm_write failed (error %d)" % microSDexp.last_error)
    time.sleep(STEP_MS)
    duty += direction
    if duty >= 255:
        duty = 255
        direction = -1
    elif duty <= 0:
        duty = 0
        direction = 1

# Leave the pin off rather than at full brightness.
microSDexp.pwm_write(PIN, 0)

# ---------------------------------------------------------------------------
# Next steps
#   * ``threshold_bitbang_alert.py`` — a sensor threshold drives a timed
#     strobe, so the module produces the pattern on its own.
#   * ``neopixel_blit.py`` — the same pin family, driving a WS2812B strip.
# ---------------------------------------------------------------------------
