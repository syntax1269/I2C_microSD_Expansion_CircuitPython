Examples
########

Every example is a standalone CircuitPython program. Copy it to the
``CIRCUITPY`` drive as ``code.py``, reset the board, and edit the two I²C pin
names at the top if your board does not define ``board.SCL`` / ``board.SDA``.

The suggested order is the order below: start with the two files that prove
the module works, then follow the task you actually need.

Quick start
-----------

The complete file life cycle in the fewest lines: open, write, close, then
open, read, close.

.. literalinclude:: ../examples/quickstart.py
    :caption: examples/quickstart.py
    :linenos:

Three ways to use the card
--------------------------

The direct file API, the ``I2CmicroSDVfs`` facade and raw 512-byte sectors
through ``I2CSDBlockDev``, with capability byte 21 checked before and after a
mode switch. Raw writes are opt-in. While raw mode is active the module file
API is disabled (``WRONG_MODE``) and the host owns the card; only one side owns
the filesystem at a time. Raw mode persists in EEPROM. The example mounts no
host filesystem, so it restores file mode in a ``finally`` block; if you mount
a host filesystem on ``I2CSDBlockDev``, unmount and sync it before calling
``set_block_mode(0)``.

.. literalinclude:: ../examples/three_ways.py
    :caption: examples/three_ways.py
    :linenos:

Seek, tell, resume-open and 64-bit size
----------------------------------------

``open_read_write()`` reopens a file without truncating it, ``seek()`` moves
the cursor, ``tell()`` asks the module for the real position and
``file_size64_checked()`` returns the 64-bit size. The example checks
capability byte 21 first: in raw mode the file API refuses with
``WRONG_MODE`` (11) before any bus traffic.

.. literalinclude:: ../examples/seek_and_tell.py
    :caption: examples/seek_and_tell.py
    :linenos:

Is the module healthy?
----------------------

A read-only health check: STATUS, identification banner, card snapshot and
die temperature. Run this first when something does not work.

.. literalinclude:: ../examples/simpletest.py
    :caption: examples/simpletest.py
    :linenos:

One-shot writes and appends
---------------------------

``write_text()`` / ``append_text()`` create, write, commit and close in one
call — the shortest path for a small file or a log row per event.

.. literalinclude:: ../examples/one_shot_files.py
    :caption: examples/one_shot_files.py
    :linenos:

A verified round trip
---------------------

64 KB out and back, compared byte for byte and checksummed with CRC32. This
is the example to run after changing wiring or a card.

.. literalinclude:: ../examples/basic_readwrite.py
    :caption: examples/basic_readwrite.py
    :linenos:

Append, list and query
----------------------

Append handles, directory listing and the query calls, including the checked
variants that separate "not found" from "the bus failed".

.. literalinclude:: ../examples/append_and_list.py
    :caption: examples/append_and_list.py
    :linenos:

File timestamps
---------------

Set the module's software clock once at startup so files carry a realistic
date and time.

.. literalinclude:: ../examples/set_clock.py
    :caption: examples/set_clock.py
    :linenos:

Settings that survive a crash
-----------------------------

A staged, checksummed configuration update: an interrupted write is detected on
the next boot and falls back to defaults instead of trusting a partial file.

.. literalinclude:: ../examples/config_save_load.py
    :caption: examples/config_save_load.py
    :linenos:

Health report
-------------

The one-page diagnostics report to capture when asking for support.

.. literalinclude:: ../examples/diagnostics.py
    :caption: examples/diagnostics.py
    :linenos:

Non-blocking writes
-------------------

The submit/poll API: open, push and close without ever waiting for the card.

.. literalinclude:: ../examples/nonblocking_write.py
    :caption: examples/nonblocking_write.py
    :linenos:

High-rate logging
-----------------

500 Hz sampling into a RAM ring buffer, drained with ``write_now()``, so an
SD-card pause never delays the sampler.

.. literalinclude:: ../examples/sensor_ring_logger.py
    :caption: examples/sensor_ring_logger.py
    :linenos:

Recovery after a host crash
---------------------------

Two deliberate seven-second silences show that the module closes an abandoned
file and keeps the committed prefix. A final phase verifies directory/FAT
metadata after recovery; it is a committed-data check, not a power-failure
transaction guarantee.

.. literalinclude:: ../examples/abrupt_recovery.py
    :caption: examples/abrupt_recovery.py
    :linenos:

WS2812B output
--------------

Push a colour frame to a NeoPixel-compatible strip through the module's
bit-bang engine — no LED library and no host-side timing.

.. literalinclude:: ../examples/neopixel_blit.py
    :caption: examples/neopixel_blit.py
    :linenos:

Timed pin scripts
-----------------

Load a token script and let the module produce the edges with microsecond
timing while the host does something else.

.. literalinclude:: ../examples/bitbang_script.py
    :caption: examples/bitbang_script.py
    :linenos:

PWM output
----------

Dim an LED from an expansion pin using the module's own timer.

.. literalinclude:: ../examples/pwm_fade.py
    :caption: examples/pwm_fade.py
    :linenos:

Sensor threshold alarm
----------------------

CSV logging plus a module-side strobe that fires when an analog input crosses
a threshold.

.. literalinclude:: ../examples/threshold_bitbang_alert.py
    :caption: examples/threshold_bitbang_alert.py
    :linenos:

Two modules, one bus
--------------------

Mirror every record to a second card and keep logging when the first module
stops answering.

.. literalinclude:: ../examples/dual_module_mirror.py
    :caption: examples/dual_module_mirror.py
    :linenos:

Throughput sweep
----------------

The same verified round trip at 100 kHz, 400 kHz and 1 MHz, so you can see
what your wiring sustains.

.. literalinclude:: ../examples/sweep.py
    :caption: examples/sweep.py
    :linenos:

Command-table acceptance test
-----------------------------

Every public command, one PASS/FAIL line each. The FORMAT step is destructive
and is skipped unless ``WIPE_CARD`` is set to ``True`` in the file.

.. literalinclude:: ../examples/exhaustive.py
    :caption: examples/exhaustive.py
    :linenos:
