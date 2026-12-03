# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""diagnostics — print a one-page health report for the module.

``diagnostics()`` is the example to ask a customer (or your future self) to
run when something is wrong. It answers, in one block of text:

    * is the module answering, and what banner does it report,
    * what does the module's clock say,
    * is a card mounted, which filesystem, how full,
    * which I²C address and bus speed the host is using,
    * the mode of every expansion pin,
    * a final communication verdict.

It is deliberately read-only and safe to call even when ``begin()`` failed:
fields that cannot be read print as ``n/a`` instead of raising. It also
leaves ``last_error`` untouched, so calling it cannot hide a real fault from
code that checks the error afterwards.

What you need
    * the module (a card is optional: the report still shows the bus state),
    * SDA, SCL, GND, 3.3 V (or 5 V).
"""

import board
import busio

from i2c_microsd_module import I2CmicroSD

i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)  # edit pins if needed
microSDexp = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)

# ---------------------------------------------------------------------------
# Do not abort when the probe fails.
#
# A report about a module that does not answer is exactly what you need in
# that situation, so the failure is printed and the report still runs. Every
# unreadable field will show "n/a".
# ---------------------------------------------------------------------------
if not microSDexp.begin():
    print("module not found - the report below shows what could be read")

print(microSDexp.diagnostics())

# ---------------------------------------------------------------------------
# Keep the evidence.
#
# Copy the block above into a support request together with your wiring. The
# banner line is the module's own identification; it is more useful than any
# version number written in a sketch.
# ---------------------------------------------------------------------------
