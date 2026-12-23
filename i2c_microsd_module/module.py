# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""module — async file core + legacy queries (port of the I²C microSD Expansion Arduino host library).

Transport mirrors the C++ library verbatim:

* repeated-START reads (``writeto_then_readfrom`` — never STOP between
  command and read; module discards the command on STOP),
* ACK is not committed (``opDone``/``result`` latch),
* flow-paced writes (``rxFree``-guided, 0 blind retries),
* ``CLOSE_FLUSH`` barrier on open after any gap > 4 s (abrupt host loss),
* 6x open retry, first barrier unconditional.

Split into :class:`I2CmicroSD` (address/sentinel) and :class:`MicroSDExpFile`.
Solved for CircuitPython: ``busio.I2C`` + ``I2CDevice`` locking; sketch owns
pin creation (like ``Wire.begin()`` on Arduino).
"""

import time

from . import config, protocol


# ---- Non-blocking API types ----------------------------------------------
ASYNC_IOERR = -2   # STATUS read failed
ASYNC_BUSY = -1    # operation not finished yet
ASYNC_OK = 0       # operation completed with no error

OP_OPEN_WRITE = 1
OP_OPEN_READ = 2
OP_CLOSE = 3
OP_FORMAT = 4
OP_QUERY = 5

_OP_DONE_STATES = (
    protocol.MICROSDEXP_ST_TX_READY,
    protocol.MICROSDEXP_ST_COMPLETE,
    protocol.MICROSDEXP_ST_ERROR,
)


class AsyncOp:
    """Token returned by a begin_*() call; pass to poll_op().

    A finished token is latched: ``complete`` is set and ``result`` holds the
    code that finished it, so polling it again reports that answer instead of
    reading a later operation's STATUS frame.
    """
    __slots__ = ("done_before", "kind", "complete", "result")

    def __init__(self):
        self.done_before = 0
        self.kind = 0
        self.complete = False  # set when the operation finished in begin_*()
        self.result = ASYNC_OK  # final code once complete


class MicroSDExpError:
    """Normalized module errors (mirror of the C++ enum).

    CircuitPython has no ``enum`` module — class ints keep the same
    member names so ported sketches read identically.
    """

    OK = 0
    NO_MODULE = 1
    NO_FILE = 2
    OPEN_FAIL = 3
    CARD_ERR = 4
    QUEUE_FULL = 5
    INVALID = 6
    OVERFLOW = 7
    TIMEOUT = 8
    NO_CARD = 9
    UNSUPPORTED = 10  # module does not implement the command (older module)
    WRONG_MODE = 11  # cached capability mode does not permit this operation


def _caps_crc16(data):
    """CRC-16/CCITT-FALSE over capability frame bytes 0..29."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


_PIN_NAMES = ("PA5", "PA6", "PA7", "PA0", "PA1", "PA4")
_PIN_SLOT_INDEX = {
    protocol.MICROSDEXP_PIN_PA5: 0,
    protocol.MICROSDEXP_PIN_PA6: 1,
    protocol.MICROSDEXP_PIN_PA7: 2,
    protocol.MICROSDEXP_PIN_PA0: 3,
    protocol.MICROSDEXP_PIN_PA1: 4,
    protocol.MICROSDEXP_PIN_PA4: 5,
}
# Pre-extension frames report bytes 23..29 as zero. A pin count of 6 selects
# the known six-pin hardware table; other counts report every slot absent.
_SIX_PIN_MODES = (0x1F, 0x1D, 0x1D, 0x0D, 0x0F, 0x1F)
# No capability frame at all: scheme 1 and every slot accepts modes 0..4 locally;
# the module remains the authority on whether it executes the command.
_BASELINE_PIN_MODES = (0x1F, 0x1F, 0x1F, 0x1F, 0x1F, 0x1F)


class Capabilities:
    """Parsed capability frame; fields come from bytes 0..29."""

    def __init__(self, b):
        self.rev = b[0]
        self.fw_major = b[1]
        self.fw_minor = b[2]
        self.fw_patch = b[3]
        self.features_a = b[4] | (b[5] << 8) | (b[6] << 16) | (b[7] << 24)
        self.features_b = b[8] | (b[9] << 8) | (b[10] << 16) | (b[11] << 24)
        self.max_path = b[12] | (b[13] << 8)
        self.rx_block_bytes = b[14] | (b[15] << 8)
        self.tx_block_bytes = b[16] | (b[17] << 8)
        self.expansion_pin_count = b[18]
        self.card_detect_present = b[19]
        self.max_open_files = b[20]
        self.current_storage_mode = b[21]
        self.max_file_name = b[22]
        self.pin_name_scheme = 1
        raw_modes = tuple(b[24 + i] & 0x1F for i in range(6))
        self.pin_modes_advertised = any(raw_modes)
        if self.pin_modes_advertised:
            self.pin_valid_modes = raw_modes
        elif self.expansion_pin_count == 6:
            self.pin_valid_modes = _SIX_PIN_MODES
        else:
            self.pin_valid_modes = (0, 0, 0, 0, 0, 0)

    def pin_names(self):
        """Six pin labels in PIN_MODE_READ wire order for this board."""
        return _PIN_NAMES

    def pin_name(self, pin_id):
        """Pin label for a logical pin ID, or "" when the ID is unknown."""
        slot = _PIN_SLOT_INDEX.get(pin_id)
        if slot is None:
            return ""
        return self.pin_names()[slot]

    def pin_mode_mask(self, pin_id):
        """Valid-mode bitmask for a logical pin ID; 0 when absent/unknown."""
        slot = _PIN_SLOT_INDEX.get(pin_id)
        if slot is None:
            return 0
        return self.pin_valid_modes[slot]

    def pin_supports_mode(self, pin_id, mode):
        """True when this pin advertises ``mode`` (0..4)."""
        if (not isinstance(mode, int) or isinstance(mode, bool)
                or not (0 <= mode <= 4)):
            return False
        return bool(self.pin_mode_mask(pin_id) & (1 << mode))


class _ErrorSlot:
    """Error attribute: last result plus first failure since clear_error().

    Internal library calls may overwrite ``last_error``; a real fault stays
    visible in ``sticky_error`` until the caller explicitly clears it.
    """

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        return getattr(obj, "_last_error_value", MicroSDExpError.OK)

    def __set__(self, obj, value):
        # Plain attribute access, never obj.__dict__[name]: CircuitPython
        # exposes an instance __dict__ as a read-only mapping, so writing
        # through it raises TypeError in the constructor on hardware.
        setattr(obj, "_last_error_value", value)
        if value != MicroSDExpError.OK:
            setattr(obj, "_sticky_error", value)


class StatusFrame:
    """12-byte STATUS frame: rev, state, opDone, error, rxFree, txAvail, result."""

    __slots__ = ("rev", "state", "op_done", "error", "rx_free", "tx_avail", "result")

    def __init__(self):
        self.rev = 0
        self.state = 0
        self.op_done = 0
        self.error = 0
        self.rx_free = 0
        self.tx_avail = 0
        self.result = 0


class CardInfo:
    """24-byte CARD_INFO frame (all LE)."""

    __slots__ = (
        "mounted",
        "fat_type",
        "card_type",
        "sector_count",
        "free_clusters",
        "err_code",
        "err_data",
        "cluster_count",
        "sck_hz",
    )

    def __init__(self):
        self.mounted = 0
        self.fat_type = 0
        self.card_type = 0
        self.sector_count = 0
        self.free_clusters = 0
        self.err_code = 0
        self.err_data = 0
        self.cluster_count = 0
        self.sck_hz = 0

    @property
    def free_bytes(self):
        """Free space in bytes, or ``None`` when the module has not scanned
        the FAT yet.

        The frame carries ``free_clusters`` but neither the bytes per sector
        (always 512 in the FAT layer) nor the sectors per cluster, so the
        cluster size is derived from ``sector_count`` and
        ``cluster_count`` the same way :meth:`diagnostics` does. A reported
        ``free_clusters`` of 0 means "unknown (scan pending) or full", so it
        is reported as ``None`` instead of a false zero.
        """
        if self.sector_count <= 0 or self.cluster_count <= 0:
            return None
        if self.free_clusters <= 0:
            return None
        capacity = self.sector_count * 512
        cluster = ((capacity // self.cluster_count + 256) // 512) * 512
        return self.free_clusters * cluster

    def __repr__(self):
        return (
            f"CardInfo(mounted={self.mounted}, fat={self.fat_type}, "
            + f"sectors={self.sector_count}, free_clusters={self.free_clusters})"
        )


class DirEntry:
    """One listDir entry."""

    __slots__ = ("is_dir", "name", "size")

    def __init__(self, is_dir=False, name="", size=0):
        self.is_dir = is_dir
        self.name = name
        self.size = size

    def __repr__(self):
        kind = "D" if self.is_dir else "F"
        return f"{kind} {self.name!r} {self.size}"


# Expansion pin -> module command byte (the pair is per pin on the wire).
_PIN_IDS = (
    protocol.MICROSDEXP_PIN_PA0,
    protocol.MICROSDEXP_PIN_PA1,
    protocol.MICROSDEXP_PIN_PA4,
    protocol.MICROSDEXP_PIN_PA5,
    protocol.MICROSDEXP_PIN_PA6,
    protocol.MICROSDEXP_PIN_PA7,
)
_PIN_MODE_CMD = {
    protocol.MICROSDEXP_PIN_PA5: protocol.MICROSDEXP_CMD_PA5_SET_MODE,
    protocol.MICROSDEXP_PIN_PA6: protocol.MICROSDEXP_CMD_PA6_SET_MODE,
    protocol.MICROSDEXP_PIN_PA7: protocol.MICROSDEXP_CMD_PA7_SET_MODE,
    protocol.MICROSDEXP_PIN_PA0: protocol.MICROSDEXP_CMD_PA0_SET_MODE,
    protocol.MICROSDEXP_PIN_PA1: protocol.MICROSDEXP_CMD_PA1_SET_MODE,
    protocol.MICROSDEXP_PIN_PA4: protocol.MICROSDEXP_CMD_PA4_SET_MODE,
}
_PIN_CONTROL_CMD = {
    protocol.MICROSDEXP_PIN_PA5: protocol.MICROSDEXP_CMD_PA5_CONTROL,
    protocol.MICROSDEXP_PIN_PA6: protocol.MICROSDEXP_CMD_PA6_CONTROL,
    protocol.MICROSDEXP_PIN_PA7: protocol.MICROSDEXP_CMD_PA7_CONTROL,
    protocol.MICROSDEXP_PIN_PA0: protocol.MICROSDEXP_CMD_PA0_CONTROL,
    protocol.MICROSDEXP_PIN_PA1: protocol.MICROSDEXP_CMD_PA1_CONTROL,
    protocol.MICROSDEXP_PIN_PA4: protocol.MICROSDEXP_CMD_PA4_CONTROL,
}
# Wire order of the 6-byte CMD_PIN_MODE_READ (0x1E) answer.
_PIN_MODE_READ_ORDER = (
    protocol.MICROSDEXP_PIN_PA5,
    protocol.MICROSDEXP_PIN_PA6,
    protocol.MICROSDEXP_PIN_PA7,
    protocol.MICROSDEXP_PIN_PA0,
    protocol.MICROSDEXP_PIN_PA1,
    protocol.MICROSDEXP_PIN_PA4,
)
_PIN_MODE_LABELS = (
    "DIGITAL_OUTPUT",
    "PWM_OUTPUT",
    "DIGITAL_INPUT",
    "INPUT_PULLUP",
    "ANALOG_INPUT",
)
# Pins the bit-bang engine can drive. Its workspace and profiles are wired for
# these three only; the other expansion pins have no engine path.
_BITBANG_PINS = frozenset((
    protocol.MICROSDEXP_PIN_PA5, protocol.MICROSDEXP_PIN_PA6,
    protocol.MICROSDEXP_PIN_PA7,
))
_PIN_ABSENT = 0xFF


def _le16(b, off):
    return b[off] | (b[off + 1] << 8)


def _le32(b, off):
    return b[off] | (b[off + 1] << 8) | (b[off + 2] << 16) | (b[off + 3] << 24)


def _diag_bytes(n):
    """Format a byte count for the diagnostics report."""
    return "%.1f MiB / %.2f GiB" % (n / 1048576.0, n / 1073741824.0)


class I2CmicroSD:
    """Host for the I²C microSD Expansion module (one open file at a time)."""

    # last_error is a descriptor so internal calls cannot erase a real fault.
    _last_error = _ErrorSlot()

    def __init__(self, i2c_device, scl_hz=None, poll_ms=config.POLL_MS,
                 flow_poll_ms=config.FLOW_POLL_MS, address=config.DEFAULT_ADDRESS):
        """
        :param i2c_device: ``busio.I2C`` bus (wrapped automatically) or an
            ``adafruit_bus_device.i2c_device.I2CDevice`` for this module.
            The bus clock belongs to the controller; the library never sets
            it and reads ``bus.frequency`` when it is available.
        :param scl_hz: optional override for timeout scaling. Leave it out to
            follow the bus's current frequency; pass a value only when the
            bus cannot report it or you need to model a different rate.
        :param poll_ms: STATUS poll pause.
        :param flow_poll_ms: rxFree re-check while write-blocked.
        :param address: 7-bit module address (used only when wrapping a bus).
        """
        self._bus = None
        if hasattr(i2c_device, "write_then_readinto"):
            # Already an I2CDevice — use as-is.
            self._device = i2c_device
            # Try to recover the bus handle for later re-addressing.
            for attr in ("i2c", "_i2c"):
                try:
                    self._bus = getattr(i2c_device, attr)
                    break
                except Exception:
                    continue
        else:
            # Raw busio.I2C — wrap it.
            from adafruit_bus_device import i2c_device as _dev_mod

            self._bus = i2c_device
            self._device = _dev_mod.I2CDevice(i2c_device, address, probe=False)
        self._device_address = address
        self._scl_hz = int(scl_hz) if scl_hz else 0
        self._scl_hz_explicit = bool(scl_hz)
        self._poll_ms = poll_ms
        self._flow_poll_ms = flow_poll_ms
        self._read_chunk = config.READ_CHUNK_BYTES
        self._read_chunk_user = False
        self._write_chunk = config.CHUNK_BYTES
        self._write_chunk_user = False
        self._rxbuf = None
        self._wbuf = None
        self._cmd_status = bytes([protocol.MICROSDEXP_CMD_STATUS])
        self._cmd_read = bytes([protocol.MICROSDEXP_CMD_READ])
        self._sector_count_cache = None
        self._caps = None
        self._caps_ok = False
        self._last_error = MicroSDExpError.OK
        self._file_open = False
        self._async_pending = False
        self._append_mode = False
        self._read_started = False
        self._read_only = False
        self._can_read = False
        self._base_written = 0
        self._written = 0
        self._last_active = 0.0
        self._append_path = ""
        # Cursor cache (SEEK/TELL). The module is authoritative; the cache is
        # advisory and refreshed with TELL when invalid or after a 5 s gap.
        self._cursor = 0
        self._cursor_valid = False
        self._cursor_at = 0.0
        # Last mode applied per expansion pin (None = "none yet"), so a
        # redundant set_pin_mode(pin, same) is a library-side no-op: no bus
        # transaction, no module EEPROM write.
        self._pin_last_mode = {pid: None for pid in _PIN_IDS}
        # Reusable staging (single-file module: no concurrency).
        self._shared = bytearray(128)

    # ---- helpers ----
    @classmethod
    def from_bus(cls, i2c, address=config.DEFAULT_ADDRESS, **kw):
        """Convenience: build the I2CDevice for you (bus stays sketch-owned)."""
        from adafruit_bus_device import i2c_device

        dev = i2c_device.I2CDevice(i2c, address, probe=False)
        return cls(dev, **kw)

    @property
    def scl_hz(self):
        """Bus clock in Hz, read from the controller unless explicitly set."""
        if self._scl_hz_explicit:
            return self._scl_hz
        if self._bus is not None:
            try:
                freq = getattr(self._bus, "frequency", None)
                if freq is not None:
                    return int(freq() if callable(freq) else freq)
            except Exception:
                pass
        return config.DEFAULT_SCL_HZ

    @property
    def last_error(self):
        return self._last_error

    @property
    def last_ok(self):
        """True when the most recent call completed without error."""
        return self._last_error == MicroSDExpError.OK

    @property
    def sticky_error(self):
        """First error since clear_error(); OK if no failure was recorded."""
        return getattr(self, "_sticky_error", MicroSDExpError.OK)

    def clear_error(self):
        """Reset both last_error and sticky_error to OK."""
        self._last_error = MicroSDExpError.OK
        setattr(self, "_sticky_error", MicroSDExpError.OK)

    @property
    def file_open(self):
        return self._file_open

    def set_poll_interval(self, ms):
        self._poll_ms = ms

    def set_read_chunk_bytes(self, n):
        """Bytes requested per READ drain, clamped to 1..READ_CHUNK_MAX.

        Defaults to ``config.READ_CHUNK_BYTES`` (256). Once capabilities are
        read, the automatic chunk becomes min(READ_CHUNK_MAX, 2 * tx_block).
        """
        if n < 1:
            n = 1
        if n > config.READ_CHUNK_MAX:
            n = config.READ_CHUNK_MAX
        self._read_chunk = n
        self._read_chunk_user = True

    def read_chunk_bytes(self):
        return self._read_chunk

    def set_write_chunk_bytes(self, n):
        """Payload bytes per WRITE transaction, clamped to 1..WRITE_CHUNK_MAX.

        Defaults to ``config.CHUNK_BYTES`` (64) until capabilities raise it to
        the advertised RX block size (capped at WRITE_CHUNK_MAX).
        """
        if n < 1:
            n = 1
        if n > config.WRITE_CHUNK_MAX:
            n = config.WRITE_CHUNK_MAX
        self._write_chunk = n
        self._write_chunk_user = True

    def write_chunk_bytes(self):
        return self._write_chunk

    def scale_timeout(self, base_ms):
        """base * 100000/scl_hz, >= base, >= 2x below 50 kHz, cap 120 s."""
        scl_hz = self.scl_hz
        if scl_hz == 0:
            return base_ms
        scaled = base_ms * 100000 // scl_hz
        if scaled < base_ms:
            scaled = base_ms
        if scl_hz < 50000:
            dbl = base_ms * 2
            if scaled < dbl:
                scaled = dbl
        if scaled > 120000:
            scaled = 120000
        return scaled

    # ---- transport ----
    def _write(self, payload):
        """Write payload then STOP. Returns True, or False on NACK."""
        self._last_active = time.monotonic()
        try:
            with self._device:
                self._device.write(payload)
            self._last_error = MicroSDExpError.OK
            return True
        except OSError:
            self._last_error = MicroSDExpError.NO_MODULE
            return False

    def _write_then_read(self, payload, n, out):
        """Repeated-START: write payload, immediately read n bytes into out[0:n].
        Returns bytes read (0 on bus error)."""
        self._last_active = time.monotonic()
        try:
            with self._device:
                self._device.write_then_readinto(payload, out, in_end=n)
            self._last_error = MicroSDExpError.OK
            return n
        except OSError:
            self._last_error = MicroSDExpError.NO_MODULE
            return 0

    def raw_write(self, cmd, data=b""):
        """Send a raw command + STOP transaction (advanced users).

        Returns True on ACK, False on NACK. Matches the reference implementation
        ``moduleSend(cmd, data, stop=true)``."""
        return self._write(bytes([cmd]) + bytes(data))

    def raw_read(self, cmd, n):
        """Repeated-START read of n bytes. Returns bytes (short on error)."""
        buf = bytearray(n)
        got = self._write_then_read(bytes([cmd]), n, buf)
        return bytes(buf[:got])

    def set_address(self, addr):
        """Switch to a new address (I2C_SET_ADDR tests).

        The CircuitPython built-in I2CDevice is immutable (no
        ``device_address`` attribute), so recreate the device object.
        """
        self._device_address = addr
        if self._bus is not None:
            try:
                from adafruit_bus_device import i2c_device as _dev_mod

                self._device = _dev_mod.I2CDevice(self._bus, addr, probe=False)
            except Exception:
                pass

    def read_status(self, st=None):
        """Read the 12-byte STATUS frame. Returns StatusFrame or None."""
        if st is None:
            st = StatusFrame()
        n = self._write_then_read(bytes([protocol.MICROSDEXP_CMD_STATUS]), 12, self._shared)
        if n < 12:
            return None
        b = self._shared
        st.rev = b[0]
        st.state = b[1]
        st.op_done = b[2]
        st.error = b[3]
        st.rx_free = _le16(b, 4)
        st.tx_avail = _le16(b, 6)
        st.result = _le32(b, 8)
        return st

    def wait_for_op_complete(self, done_before, timeout_ms=config.OP_TIMEOUT_MS, scale=True):
        """Poll STATUS until opDone != done_before.

        Returns ``status.error`` (0 = COMPLETE) or -1 on timeout. Set ``scale``
        to False when the caller already owns the budget (e.g. format())."""
        limit = (self.scale_timeout(timeout_ms) if scale else timeout_ms) / 1000.0
        t0 = time.monotonic()
        while (time.monotonic() - t0) < limit:
            st = self.read_status()
            if st is None:
                time.sleep(self._poll_ms / 1000.0)
                continue
            if st.op_done != done_before and st.state in _OP_DONE_STATES:
                self._last_error = MicroSDExpError.OK
                return st.error
            time.sleep(self._poll_ms / 1000.0)
        self._last_error = MicroSDExpError.TIMEOUT
        return -1

    def wait_for_committed(self, target, timeout_ms=config.COMMIT_TIMEOUT_MS):
        limit = self.scale_timeout(timeout_ms) / 1000.0
        t0 = time.monotonic()
        while (time.monotonic() - t0) < limit:
            st = self.read_status()
            if st is not None:
                if st.state == protocol.MICROSDEXP_ST_ERROR:
                    self._last_error = MicroSDExpError.CARD_ERR
                    return False
                if st.result >= target:
                    return True
            time.sleep(self._poll_ms / 1000.0)
        self._last_error = MicroSDExpError.TIMEOUT
        return False

    def _reset_file_state(self):
        """Drop every piece of file state in one place.

        A close, a failed open, a bus or card error and a module reset all end
        the same way: the handle, the append mode, the primed read stream, the
        pending async op and the byte counters are cleared together, so they
        cannot drift apart and make a dead handle look open.
        """
        self._async_pending = False
        self._file_open = False
        self._append_mode = False
        self._read_started = False
        self._read_only = False
        self._can_read = False
        self._written = 0
        self._base_written = 0
        self._append_path = ""
        self._cursor_valid = False

    def reset_async_state(self):
        """Clear an abandoned op plus the optimistic file state it set."""
        self._reset_file_state()

    def _plausible(self):
        """True only for a module that answers like one.

        The predicate the ESPHome port uses: rev 2, state and error inside
        the protocol's bounds, then a banner that starts with 'v' and a
        digit and names the product. Any other device that answers twelve
        bytes is not adopted.
        """
        st = self.read_status()
        if (st is None or st.rev != 2 or
                st.state > protocol.MICROSDEXP_ST_OVERFLOW or
                st.error > protocol.MICROSDEXP_ERR_OVERFLOW):
            return False
        banner = self.firmware_banner()
        return (len(banner) > 1 and banner[0] == "v" and banner[1].isdigit()
                and "microSD" in banner)

    def begin(self):
        """Probe the module. The real address is read from STATUS rev.

        Address scan: bound device address first, then 0x6A-0x6F (the
        module's I2C_SET_ADDR live range) — keeps sketches honest about
        the 0x6E default, matching the Arduino library. A candidate is
        adopted only when it passes :meth:`_plausible`.
        """
        self.reset_async_state()  # a re-begin follows a power cycle / reconnect
        self._caps_ok = False     # a power cycle invalidates the cache
        if self._plausible():
            self._last_error = MicroSDExpError.OK
            self._query_capabilities()  # NACK on old firmware is non-fatal
            self.clear_error()  # the optional probe must not leave a sticky error
            return True
        # Try alternate addresses 0x6A-0x6F (recreate device; CP I2CDevice
        # address is immutable, so mutate is not possible).
        saved = self._device_address
        for addr in range(0x6A, 0x70):
            if addr == saved:
                continue
            self.set_address(addr)
            if self._plausible():
                self._last_error = MicroSDExpError.OK
                self._query_capabilities()  # NACK on old firmware is non-fatal
                self.clear_error()  # the optional probe must not leave a sticky error
                return True
        self.set_address(saved)
        self._last_error = MicroSDExpError.NO_MODULE
        return False

    def _query_capabilities(self):
        """Read and validate the 32-byte capability frame; cache it on success."""
        buf = bytearray(32)
        n = self._write_then_read(
            bytes([protocol.MICROSDEXP_CMD_CAPABILITIES]), 32, buf)
        if n < 32:
            self._last_error = MicroSDExpError.UNSUPPORTED
            return False
        crc = _caps_crc16(buf[:30])
        wire_crc = buf[30] | (buf[31] << 8)
        if buf[0] != 2 or crc != wire_crc or buf[21] > 1 or buf[22] == 0:
            self._last_error = MicroSDExpError.INVALID
            return False
        self._caps = Capabilities(buf)
        self._caps_ok = True
        if not self._write_chunk_user:
            block = getattr(self._caps, "rx_block_bytes", 0)
            if block:
                self._write_chunk = min(config.WRITE_CHUNK_MAX, block)
        if not self._read_chunk_user:
            txb = getattr(self._caps, "tx_block_bytes", 0)
            if txb:
                self._read_chunk = min(config.READ_CHUNK_MAX, txb * 2)
        self._last_error = MicroSDExpError.OK
        return True

    def capabilities(self):
        """Return the cached ``Capabilities``, querying the module if needed."""
        if not self._caps_ok and not self._query_capabilities():
            return None
        return self._caps

    def supports(self, bit):
        """True if a capability bit is set (bit < 1<<16: bitmap A, else B)."""
        if not self._caps_ok and not self._query_capabilities():
            return False
        if bit < 0x10000:
            return bool(self._caps.features_a & bit)
        return bool(self._caps.features_b & (bit >> 16))

    def supports_a(self, bit):
        """True if a bitmap-A bit is set, in wire numbering.

        Bitmap A spans bits 0..31, so supports_a(1 << 24) is CARD_PRESENT and
        supports_a(1 << 27) is COPY_PROGRESS. supports() cannot answer these
        above bit 15: their values are bitmap B's 8..11.
        """
        if not self._caps_ok and not self._query_capabilities():
            return False
        return bool(self._caps.features_a & bit)

    def supports_b(self, bit):
        """True if a bitmap-B bit is set, by its own wire bit number.

        supports_b(1 << 8) is EXFAT and supports_b(1 << 10) is NEO_LOOP - no
        1<<16 offset, which is what supports() applies to reach bitmap B.
        Masks at or above 1<<16 are rejected (False), so a shifted supports()
        constant cannot silently test a reserved bitmap-B bit.
        """
        if not self._caps_ok and not self._query_capabilities():
            return False
        if bit >= 0x10000:
            return False
        return bool(self._caps.features_b & bit)

    def _pin_names_tuple(self):
        if self._caps_ok and self._caps is not None:
            return self._caps.pin_names()
        return _PIN_NAMES

    def _pin_valid_modes_tuple(self):
        if self._caps_ok and self._caps is not None:
            return self._caps.pin_valid_modes
        return _BASELINE_PIN_MODES

    def pin_names(self):
        """Six pin labels in PIN_MODE_READ wire order for this board."""
        return self._pin_names_tuple()

    def pin_name(self, pin_id):
        """Pin label for a logical pin ID, or "" when the ID is unknown."""
        slot = _PIN_SLOT_INDEX.get(pin_id)
        if slot is None:
            return ""
        return self._pin_names_tuple()[slot]

    def pin_mode_mask(self, pin_id):
        """Valid-mode bitmask for a logical pin ID; 0 when absent/unknown."""
        slot = _PIN_SLOT_INDEX.get(pin_id)
        if slot is None:
            return 0
        return self._pin_valid_modes_tuple()[slot]

    def pin_supports_mode(self, pin_id, mode):
        """True when this pin accepts ``mode`` (0..4)."""
        if (not isinstance(mode, int) or isinstance(mode, bool)
                or not (0 <= mode <= 4)):
            return False
        return bool(self.pin_mode_mask(pin_id) & (1 << mode))

    def _op_done_before(self):
        """Completion baseline for the next operation (protocol 5).

        Returns ``None`` when the STATUS pre-read fails: substituting 0 would let
        a later nonzero ``op_done`` look like THIS operation's completion, so a
        transient read error would be reported as success.
        """
        st = self.read_status()
        if st is None:
            return None
        return st.op_done

    # ---- barriers ----
    def _barrier_close_flush(self):
        db = self._op_done_before()
        if db is None:
            return False
        if not self._write(bytes([protocol.MICROSDEXP_CMD_CLOSE_FLUSH])):
            return False
        return self.wait_for_op_complete(db) == 0

    def _barrier_if_gap(self):
        if (time.monotonic() - self._last_active) > 4.0:
            self._barrier_close_flush()

    # ---- paths ----
    def valid_path(self, path):
        """Length-gate only (module handles LFN semantics).

        Invalid: None, empty, non-string, an embedded NUL, or a path whose
        UTF-8 encoding exceeds ``PATH_MAX`` bytes (NUL not counted). Rejected
        before any I2C, and it accepts exactly what the senders accept."""
        try:
            encoded = path.encode("utf-8")
        except (UnicodeEncodeError, AttributeError):
            self._last_error = MicroSDExpError.INVALID
            return False
        if not encoded or len(encoded) >= config.PATH_MAX:
            self._last_error = MicroSDExpError.INVALID
            return False
        if b"\x00" in encoded:
            # The module stops at the first NUL, so an internal one would send
            # a truncated path and touch the wrong file.
            self._last_error = MicroSDExpError.INVALID
            return False
        return True

    def _submit_filename(self, path):
        if not self.valid_path(path):
            return False
        try:
            data = path.encode("utf-8") + b"\x00"
        except (UnicodeEncodeError, AttributeError):
            self._last_error = MicroSDExpError.INVALID
            return False
        if len(data) > config.PATH_MAX:
            self._last_error = MicroSDExpError.INVALID
            return False
        return self._write(bytes([protocol.MICROSDEXP_CMD_FILENAME]) + data)

    def _guard_file_mode(self):
        """Reject file-tier commands when the cached frame reports raw mode."""
        caps = self._caps if self._caps_ok else None
        if caps is not None and getattr(caps, "current_storage_mode", 0) != 0:
            self._last_error = MicroSDExpError.WRONG_MODE
            return False
        return True

    def _require_capability(self, bit):
        """Reject an optional command locally when the cached frame lacks it."""
        if not self._caps_ok or self._caps is None:
            return True  # no frame: let the module answer (NACK on old firmware)
        features = getattr(self._caps, "features_a", None)
        if features is None:
            return True
        if not (features & bit):
            self._last_error = MicroSDExpError.UNSUPPORTED
            return False
        return True

    def _firmware_error(self, err):
        """Map a STATUS.error byte to the normalized MicroSDExpError code."""
        if err == protocol.MICROSDEXP_ERR_NO_FILE:
            return MicroSDExpError.NO_FILE
        if err == protocol.MICROSDEXP_ERR_OPEN:
            return MicroSDExpError.OPEN_FAIL
        if err == protocol.MICROSDEXP_ERR_CARD:
            return MicroSDExpError.CARD_ERR
        if err == protocol.MICROSDEXP_ERR_QUEUE:
            return MicroSDExpError.QUEUE_FULL
        if err == protocol.MICROSDEXP_ERR_INVALID:
            return MicroSDExpError.INVALID
        if err == protocol.MICROSDEXP_ERR_OVERFLOW:
            return MicroSDExpError.OVERFLOW
        return MicroSDExpError.CARD_ERR

    def _legacy_op(self, cmd, path, want_result=False):
        """doneBefore -> 0x01 -> cmd -> wait -> STATUS.result latch."""
        if not self._guard_file_mode():
            return (protocol.MICROSDEXP_ERR_INVALID, 0)
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return (104, 0)   # local refusal: async operation pending
        done_before = self._op_done_before()
        if done_before is None:
            return (102, 0)   # STATUS pre-read failed: no baseline, no submission
        if not self._submit_filename(path):
            return (100, 0)
        if not self._write(bytes([cmd])):
            return (101, 0)
        err = self.wait_for_op_complete(done_before)
        if err < 0:
            self._last_error = MicroSDExpError.TIMEOUT
            return (err, 0)
        result = 0
        if want_result:
            st2 = self.read_status()
            if st2 is None:
                # The op finished, but its answer is unreadable. Reporting 0
                # would read as "not found" or "size 0", so report the failed
                # read instead of inventing a value.
                self._last_error = MicroSDExpError.NO_MODULE
                return (103, 0)
            result = st2.result
        if err != 0:
            self._last_error = MicroSDExpError.OPEN_FAIL if err == protocol.MICROSDEXP_ERR_OPEN else MicroSDExpError.CARD_ERR
        else:
            self._last_error = MicroSDExpError.OK
        return (err, result)

    # ---- legacy queries + dirs ----
    def _guard_single_handle(self):
        """Mutating housekeeping commands must not disturb an open file/op."""
        if not self._guard_file_mode():
            return False
        if self._file_open or self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        return True

    def mkdir(self, path):
        if not self._guard_single_handle() or not self.valid_path(path):
            return False
        return self._legacy_op(protocol.MICROSDEXP_CMD_MAKE_DIR, path)[0] == 0

    def rmdir(self, path):
        if not self._guard_single_handle() or not self.valid_path(path):
            return False
        return self._legacy_op(protocol.MICROSDEXP_CMD_REMOVE_DIR, path)[0] == 0

    def remove(self, path):
        if not self._guard_single_handle() or not self.valid_path(path):
            return False
        return self._legacy_op(protocol.MICROSDEXP_CMD_REMOVE_FILE, path)[0] == 0

    def _reject_metadata_query_during_write(self):
        """Refuse metadata queries while a writable stream owns the latch."""
        if (self._file_open and not self._append_mode
                and not self._read_only
                and not (self._read_started and self._written == 0)):
            self._last_error = MicroSDExpError.INVALID
            return True
        return False

    def exists_checked(self, path):
        """Return (ok, exists). ``ok`` is False on I2C/card/path error."""
        if self._reject_metadata_query_during_write():
            return (False, False)
        if not self.valid_path(path):
            return (False, False)
        err, res = self._legacy_op(protocol.MICROSDEXP_CMD_FILE_EXISTS, path, want_result=True)
        return (err == 0, err == 0 and res == 1)

    def exists(self, path):
        """True if the path exists. On error returns False — check last_ok."""
        return self.exists_checked(path)[1]

    def file_size_checked(self, path):
        """Return (ok, size_bytes). ``ok`` distinguishes 0 bytes from an error."""
        if self._reject_metadata_query_during_write():
            return (False, 0)
        if not self.valid_path(path):
            return (False, 0)
        err, res = self._legacy_op(protocol.MICROSDEXP_CMD_FILE_SIZE, path, want_result=True)
        return (err == 0, res if err == 0 else 0)

    def file_size(self, path):
        """Size in bytes, 0 if not found or on error — check last_ok.

        Deprecated 32-bit query (0x05); use :meth:`file_size64` for files at
        or above 4 GiB.
        """
        return self.file_size_checked(path)[1]

    def file_size64_checked(self, path):
        """Return (ok, size_bytes) from FILE_SIZE64 (0x3F), 64-bit.

        A missing file returns (True, 0), the same convention as
        :meth:`file_size_checked`. ``ok`` is False on bus, card, raw-mode,
        capability or short-frame failure.
        """
        if self._reject_metadata_query_during_write():
            return (False, 0)
        if not self._guard_file_mode():
            return (False, 0)
        if not self._require_capability(protocol.MICROSDEXP_CAP_SEEK):
            return (False, 0)
        if not self.valid_path(path):
            return (False, 0)
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return (False, 0)
        try:
            raw = path.encode("utf-8") + b"\x00"
        except (UnicodeEncodeError, AttributeError):
            self._last_error = MicroSDExpError.INVALID
            return (False, 0)
        if len(raw) > config.PATH_MAX:
            self._last_error = MicroSDExpError.INVALID
            return (False, 0)
        done_before = self._op_done_before()
        if done_before is None:
            return (False, 0)
        if not self._write(bytes([protocol.MICROSDEXP_CMD_FILE_SIZE64]) + raw):
            return (False, 0)
        err = self.wait_for_op_complete(done_before)
        if err < 0:
            self._last_error = MicroSDExpError.TIMEOUT
            return (False, 0)
        if err != 0:
            self._last_error = self._firmware_error(err)
            return (False, 0)
        buf = bytearray(8)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_FILE_SIZE64]),
                                 8, buf) < 8:
            self._last_error = MicroSDExpError.INVALID
            return (False, 0)
        self._last_error = MicroSDExpError.OK
        return (True, int.from_bytes(buf, "little"))

    def file_size64(self, path):
        """64-bit size in bytes, 0 on error — check last_ok."""
        return self.file_size64_checked(path)[1]

    def is_directory_checked(self, path):
        """Return (ok, is_directory). ``ok`` is False on error."""
        if self._reject_metadata_query_during_write():
            return (False, False)
        if not self.valid_path(path):
            return (False, False)
        err, res = self._legacy_op(protocol.MICROSDEXP_CMD_IS_DIRECTORY, path, want_result=True)
        return (err == 0, err == 0 and res == 1)

    def is_directory(self, path):
        """True if the path is a directory — check last_ok on error."""
        return self.is_directory_checked(path)[1]

    def firmware_banner(self):
        """Full identification banner returned by CMD_VERSION (0x0F).

        The module answers with a NUL-terminated three-line banner::

            v<version>
            I2C microSD Expansion
            Copyright (C) 2026 syntax1269@gmail.com

        NUL padding and surrounding whitespace are stripped; the internal
        newlines are preserved.
        """
        buf = bytearray(config.VERSION_BANNER_BYTES)
        n = self._write_then_read(bytes([protocol.MICROSDEXP_CMD_VERSION]),
                                  config.VERSION_BANNER_BYTES, buf)
        if n == 0:
            return ""
        end = 0
        while end < n and buf[end] != 0:
            end += 1
        self._last_error = MicroSDExpError.OK
        return bytes(buf[:end]).decode("ascii", "replace").strip()

    def version(self):
        """The whole three-line firmware banner, or "" on error.

        NUL padding and trailing whitespace are removed but the banner's
        internal newlines are kept, e.g.::

            v<version>
            I2C microSD Expansion
            Copyright (C) 2026 syntax1269@gmail.com

        Use :meth:`module_clock_hz` for the measured CPU clock. Sets
        ``INVALID`` when the answer is empty or not a complete banner.
        """
        text = self.firmware_banner()
        lines = text.splitlines()
        if len(lines) < 3 or not lines[0].lower().startswith("v"):
            self._last_error = MicroSDExpError.INVALID
            return ""
        self._last_error = MicroSDExpError.OK
        return text

    def firmware_clock_hz(self):
        """Deprecated alias of :meth:`module_clock_hz`."""
        return self.module_clock_hz()

    def module_clock_hz(self):
        """Measured CPU clock in Hz from CMD_MODULE_CLOCK (0x1B), else 0."""
        buf = bytearray(4)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_MODULE_CLOCK]),
                                 4, buf) < 4:
            self._last_error = MicroSDExpError.INVALID
            return 0
        self._last_error = MicroSDExpError.OK
        return _le32(buf, 0)

    def _pin_mode_bytes(self):
        """One CMD_PIN_MODE_READ (0x1E) transaction -> list of 6 ints, or None."""
        buf = bytearray(6)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_PIN_MODE_READ]),
                                 6, buf) < 6:
            self._last_error = MicroSDExpError.INVALID
            return None
        self._last_error = MicroSDExpError.OK
        return list(buf)

    def pin_mode(self, pin_id):
        """Current mode of one expansion pin: 0..4, or 0xFF if absent.

        ``pin_id`` uses the logical IDs (PA5=5, PA6=2, PA7=3, PA0=0,
        PA1=1, PA4=4). One 0x1E read fetches all six modes; an unknown
        ``pin_id`` or a bad/short frame reports ``INVALID``.
        """
        if pin_id not in _PIN_MODE_READ_ORDER:
            self._last_error = MicroSDExpError.INVALID
            return _PIN_ABSENT
        modes = self._pin_mode_bytes()
        if modes is None:
            return _PIN_ABSENT
        mode = modes[_PIN_MODE_READ_ORDER.index(pin_id)]
        if mode not in (0, 1, 2, 3, 4, _PIN_ABSENT):
            self._last_error = MicroSDExpError.INVALID
            return _PIN_ABSENT
        return mode

    def pin_modes(self):
        """Map pin names to mode ints (0..4) or None when the pin is absent.

        Uses a single CMD_PIN_MODE_READ (0x1E) transaction. Keys are the
        board labels in wire order: ``PA5, PA6, PA7, PA0, PA1, PA4``.
        A bad/short frame returns an empty dict with ``INVALID`` set.
        """
        modes = self._pin_mode_bytes()
        if modes is None:
            return {}
        out = {}
        for name, mode in zip(self._pin_names_tuple(), modes):
            if mode == _PIN_ABSENT:
                out[name] = None
            elif mode in (0, 1, 2, 3, 4):
                out[name] = mode
            else:
                self._last_error = MicroSDExpError.INVALID
                return {}
        return out

    def volume_name(self):
        """NUL-terminated volume label from CMD_VOLUME_NAME (0x1F), or ""."""
        buf = bytearray(16)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_VOLUME_NAME]),
                                 16, buf) < 16:
            self._last_error = MicroSDExpError.INVALID
            return ""
        end = 0
        while end < 16 and buf[end] != 0:
            end += 1
        self._last_error = MicroSDExpError.OK
        return bytes(buf[:end]).decode("ascii", "replace").strip()

    def temperature_k(self):
        """Die temperature in whole kelvin (2-byte LE); 0xFFFF on error."""
        buf = bytearray(2)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_TEMP_READ]), 2, buf) < 2:
            self._last_error = MicroSDExpError.INVALID
            return 0xFFFF
        self._last_error = MicroSDExpError.OK
        return _le16(buf, 0)

    def adc_pin(self, pin):
        """Raw 12-bit ADC word by logical pin ID (PA5=5, PA4=4).

        The pin must advertise analog-input mode in the capability frame and
        have an ADC read command (PA5 or PA4); absent pins are refused with
        ``INVALID`` before any bus traffic.
        """
        commands = {
            protocol.MICROSDEXP_PIN_PA5: protocol.MICROSDEXP_CMD_ADC_READ_PA5,
            protocol.MICROSDEXP_PIN_PA4: protocol.MICROSDEXP_CMD_ADC_READ_PA4,
        }
        if (pin not in commands or
                not self.pin_supports_mode(pin, protocol.MICROSDEXP_PIN_MODE_ANALOG_INPUT)):
            self._last_error = MicroSDExpError.INVALID
            return 0xFFFF
        buf = bytearray(2)
        if self._write_then_read(bytes([commands[pin]]), 2, buf) < 2:
            self._last_error = MicroSDExpError.INVALID
            return 0xFFFF
        if buf[0] == 0xFF and buf[1] == 0xFF:
            self._last_error = MicroSDExpError.INVALID
            return 0xFFFF
        self._last_error = MicroSDExpError.OK
        return _le16(buf, 0)

    def adc_pa5(self):
        """Raw 12-bit ADC word from PA5."""
        return self.adc_pin(protocol.MICROSDEXP_PIN_PA5)

    def card_present(self):
        """True while a card is inserted; False on no card or I/O error.

        Sets ``last_error`` to ``NO_CARD`` when the answer is "no card".
        """
        buf = bytearray(1)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_CARD_PRESENT]), 1, buf) < 1:
            self._last_error = MicroSDExpError.INVALID
            return False
        self._last_error = (MicroSDExpError.OK if buf[0]
                            else MicroSDExpError.NO_CARD)
        return buf[0] != 0

    def card_info(self):
        """24-byte CARD_INFO snapshot as CardInfo, or None."""
        buf = bytearray(24)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_CARD_INFO]), 24, buf) < 24:
            self._last_error = MicroSDExpError.INVALID
            return None
        out = CardInfo()
        out.mounted = buf[0]
        out.fat_type = buf[1]
        out.card_type = buf[2]
        out.sector_count = _le32(buf, 4)
        out.free_clusters = _le32(buf, 8)
        out.err_code = _le16(buf, 12)
        out.err_data = _le16(buf, 14)
        out.cluster_count = _le32(buf, 16)
        out.sck_hz = _le32(buf, 20)
        self._last_error = MicroSDExpError.OK
        return out

    def diagnostics(self):
        """Return a one-page health report for troubleshooting.

        Reports module presence, the current software RTC date/time, protocol/firmware
        version (the full banner on its own rows), card/filesystem state,
        volume label, capacity and free space, bound I²C address, configured
        bus clock, measured module clock, expansion-pin modes and a
        communication verdict. Safe to call
        before ``begin()``: unreadable fields show as ``n/a``. The call does
        not change :attr:`last_error`.

        Free space uses the module's ``free_clusters`` value; a reported 0 means
        unknown (scan pending) or a full card, so the report says ``unknown``.
        """
        preserved = self._last_error
        lines = ["I2C microSD Expansion", "---------------------"]
        st = self.read_status()
        lines.append("Module detected:   %s" % ("yes" if st is not None else "no"))
        clk = self.read_clock()
        lines.append("Current Date/Time: %s" % (
            "%04d-%02d-%02d %02d:%02d:%02d" % clk if clk is not None else "n/a"))
        lines.append("Protocol version:  %s" % (str(st.rev) if st is not None else "n/a"))

        fw = self.version()
        lines.append("Firmware version:  %s" % (fw if fw else "unknown"))

        ci = self.card_info()
        lines.append("SD card detected:  %s" % ("yes" if ci is not None and ci.mounted else "no"))
        if ci is not None:
            fat_names = {12: "FAT12", 16: "FAT16", 32: "FAT32", 64: "exFAT"}
            lines.append("Filesystem:        %s" % fat_names.get(ci.fat_type, "unknown"))
            vol = self.volume_name()
            lines.append("Volume Name:       %s" % (vol if vol else "(none)"))
            capacity = ci.sector_count * 512
            lines.append("Capacity:          %s" % (
                _diag_bytes(capacity) if capacity else "n/a"))
            if ci.cluster_count > 0 and ci.free_clusters > 0:
                cluster = ((capacity // ci.cluster_count + 256) // 512) * 512
                lines.append("Free space:        %s" % _diag_bytes(ci.free_clusters * cluster))
            elif ci.free_clusters == 0:
                lines.append("Free space:        unknown")
            else:
                lines.append("Free space:        n/a")
        else:
            lines.extend(["Filesystem:        n/a",
                          "Volume Name:       n/a",
                          "Capacity:          n/a",
                          "Free space:        n/a"])

        lines.append("I2C address:       0x%02X" % self._device_address)
        lines.append("I2C speed:         %d kHz (bus)" % (self.scl_hz // 1000))

        hz = self.module_clock_hz()
        lines.append("Module Clock:      %s" % ("%d Hz" % hz if hz else "n/a"))
        modes = self.pin_modes()
        for name in self._pin_names_tuple():
            mode = modes.get(name)
            if mode is None:
                label = "absent"
            elif 0 <= mode < len(_PIN_MODE_LABELS):
                label = _PIN_MODE_LABELS[mode]
            else:
                label = "unknown"
            lines.append("PIN %s:           %s" % (name, label))

        lines.append("Communication:     %s" % (
            "OK" if st is not None and st.error == 0 else "CHECK"))

        self._last_error = preserved
        return "\n".join(lines)

    # ---- Non-blocking API (no sleeps; call from your loop) -----------------
    def _async_submit_open(self, cmd, path, op, kind):
        if not self._guard_file_mode():
            return False
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self.valid_path(path):
            return False
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return False
        try:
            raw = path.encode("utf-8") + b"\x00"
        except (UnicodeEncodeError, AttributeError):
            self._last_error = MicroSDExpError.INVALID
            return False
        if len(raw) > config.PATH_MAX:  # max_path counts encoded bytes
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self._write(bytes([cmd]) + raw):
            return False
        op.done_before = st.op_done
        op.kind = kind
        self._async_pending = True
        self._append_mode = False
        self._read_started = False
        self._read_only = kind == OP_OPEN_READ
        self._can_read = kind == OP_OPEN_READ
        self._written = 0
        self._file_open = kind in (OP_OPEN_WRITE, OP_OPEN_READ)
        self._last_error = MicroSDExpError.OK
        return True

    def begin_open_write(self, path, op):
        """Submit OPEN_WRITE without waiting; poll with poll_op()."""
        return self._async_submit_open(protocol.MICROSDEXP_CMD_OPEN_WRITE, path, op, OP_OPEN_WRITE)

    def begin_open_read(self, path, op):
        """Submit OPEN_READ without waiting; poll with poll_op()."""
        return self._async_submit_open(protocol.MICROSDEXP_CMD_OPEN_READ, path, op, OP_OPEN_READ)

    def begin_close(self, op):
        """Submit CLOSE_FLUSH without waiting; poll with poll_op()."""
        if self._async_pending or not self._file_open:
            return False
        if self._append_mode:  # append chunks are atomic; no module op
            self._file_open = False
            self._append_mode = False
            self._read_started = False
            self._last_error = MicroSDExpError.OK
            op.kind = OP_CLOSE
            op.complete = True  # closed here; poll_op() reports OK at once
            return True
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return False
        if not self._write(bytes([protocol.MICROSDEXP_CMD_CLOSE_FLUSH])):
            return False
        op.done_before = st.op_done
        op.kind = OP_CLOSE
        self._async_pending = True
        return True

    def begin_format(self, mode, op):
        """Submit FORMAT without waiting (destructive).

        ``mode`` is 0 (auto), 1 (force FAT) or 2 (force exFAT); any other
        value is refused with ``INVALID`` and no bus traffic.
        """
        if not self._guard_file_mode():
            return False
        if (not isinstance(mode, int) or isinstance(mode, bool)
                or mode not in (0, 1, 2) or self._async_pending):
            self._last_error = MicroSDExpError.INVALID
            return False
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return False
        if not self._write(bytes([protocol.MICROSDEXP_CMD_FORMAT, mode])):
            return False
        op.done_before = st.op_done
        op.kind = OP_FORMAT
        self._async_pending = True
        return True

    def begin_query(self, cmd, path, op):
        """Submit a queued command (optionally with a path) without waiting."""
        if not self._guard_file_mode():
            return False
        if self._async_pending:
            return False
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return False
        if path and not self._submit_filename(path):
            return False
        if not self._write(bytes([cmd])):
            return False
        op.done_before = st.op_done
        op.kind = OP_QUERY
        self._async_pending = True
        return True

    def poll_op(self, op):
        """One STATUS read: ASYNC_BUSY, ASYNC_OK, module error, or ASYNC_IOERR.

        The frame that finishes an operation is latched on the token, so a
        token is single-consumer: polling it again returns the same code and
        reads no further frame, and a later operation's status cannot be
        reported for this one. A STATUS read that fails leaves the operation
        pending, so the next poll can still see it finish.
        """
        if op.complete:
            return op.result
        st = self.read_status()
        if st is None:
            return ASYNC_IOERR
        if st.op_done == op.done_before:
            return ASYNC_BUSY
        op.complete = True
        if not self._async_pending:
            # The token was already released (reset, reboot or begin), so this
            # frame answers no live operation of ours.
            op.result = ASYNC_OK
            return ASYNC_OK
        self._async_pending = False
        if st.error != 0 and op.kind in (OP_OPEN_WRITE, OP_OPEN_READ):
            # The submit path set _file_open optimistically. Undo it when the
            # OPEN fails, and never prime a stream on a file that never opened.
            self._reset_file_state()
        elif op.kind == OP_OPEN_WRITE:
            self._base_written = st.result
            self._read_only = False
            self._can_read = False
            self._cursor = 0
            self._cursor_valid = True
            self._cursor_at = time.monotonic()
        elif op.kind == OP_OPEN_READ:
            # The stream is primed by the first read/read_now call, not here,
            # so seek() can run between open and read.
            self._base_written = st.result
            self._read_only = True
            self._can_read = True
            self._read_started = False
            self._cursor = 0
            self._cursor_valid = True
            self._cursor_at = time.monotonic()
        elif op.kind == OP_CLOSE:
            self._reset_file_state()
        if st.error == 0:
            self._last_error = MicroSDExpError.OK
        else:
            self._last_error = (MicroSDExpError.OPEN_FAIL
                                if st.error == protocol.MICROSDEXP_ERR_OPEN
                                else MicroSDExpError.CARD_ERR)
        op.result = st.error
        return st.error

    def write_now(self, data):
        """Push at most one chunk if RX has room now. Returns bytes accepted."""
        if not data or not self._file_open or self._async_pending:
            if not self._file_open:
                self._last_error = MicroSDExpError.NO_FILE
            return 0
        if self._read_only or self._read_started:
            self._last_error = MicroSDExpError.INVALID  # read handle is read-only
            return 0
        if self._append_mode:
            self._last_error = MicroSDExpError.INVALID
            return 0
        chunk = bytes(data[:config.CHUNK_BYTES])
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return 0
        if st.state == protocol.MICROSDEXP_ST_ERROR:
            self._last_error = MicroSDExpError.CARD_ERR
            self._reset_file_state()
            return 0
        if st.rx_free < len(chunk):
            return 0  # would block
        if not self._write(bytes([protocol.MICROSDEXP_CMD_WRITE]) + chunk):
            return 0
        self._written += len(chunk)
        if self._cursor_valid:
            self._cursor += len(chunk)
            self._cursor_at = time.monotonic()
        self._last_error = MicroSDExpError.OK
        return len(chunk)

    def read_now(self, n):
        """Drain only what is staged right now. Returns bytes (b"" = try later)."""
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            self._last_error = MicroSDExpError.INVALID
            return b""
        if n == 0 or not self._file_open or self._async_pending:
            return b""
        if self._append_mode or not self._can_read:
            return b""
        if not self._read_started:
            if not self._prime_read():
                return b""
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return b""
        if st.state == protocol.MICROSDEXP_ST_ERROR:
            self._last_error = MicroSDExpError.CARD_ERR
            self._reset_file_state()
            return b""
        if st.tx_avail == 0:
            return b""
        want = min(st.tx_avail, n, self._read_chunk)
        try:
            with self._device:
                got = bytearray(want)
                self._device.write_then_readinto(
                    bytes([protocol.MICROSDEXP_CMD_READ]), got
                )
            got_bytes = bytes(got)
        except OSError:
            # A bus error mid-drain is a card-side failure, not an empty answer:
            # keep it and return nothing. The stream is gone, so the file state
            # goes with it. Only a clean drain reports OK.
            self._last_error = MicroSDExpError.CARD_ERR
            self._reset_file_state()
            return b""
        self._cursor_valid = False  # prefetch advances the module cursor
        self._last_error = MicroSDExpError.OK
        return got_bytes

    def committed_bytes(self):
        """Committed byte count from one STATUS read (0 on I/O error)."""
        st = self.read_status()
        return st.result if st is not None else 0

    # ---- expansion pins + bit-bang engine ----
    def set_pin_mode(self, pin, mode):
        """Put an expansion pin in ``mode`` (0 = digital output).

        Applies immediately in RAM. Modes persist to the module EEPROM only on
        an explicit :meth:`save_pin_mode` -- the module never writes EEPROM on a
        mode change, so repeated identical applies are a library-side no-op. An
        out-of-range mode or a mode the pin does not advertise is rejected with
        no bus transaction.
        """
        cmd = _PIN_MODE_CMD.get(pin)
        if (cmd is None or not isinstance(mode, int) or isinstance(mode, bool)
                or not (0 <= mode < len(_PIN_MODE_LABELS))):
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self.pin_supports_mode(pin, mode):
            self._last_error = MicroSDExpError.INVALID
            return False
        # Dedup: only RAM applies, only an explicit save persists, so a
        # redundant apply writes nothing and never churns the EEPROM.
        if pin in self._pin_last_mode and self._pin_last_mode[pin] == mode:
            self._last_error = MicroSDExpError.OK  # the no-op is still a success
            return True
        if not self._write(bytes([cmd, mode])):
            return False
        # Cache only a confirmed ACK. A NACK (busy bit-bang engine, bus glitch,
        # module rebooting) must leave the cache alone so the next call retries.
        self._pin_last_mode[pin] = mode
        return True

    def save_pin_mode(self):
        """Persist the configured pin modes + I2C address to module EEPROM.

        Sends CMD_SAVEEEPROM (0x1A): STOP only, no payload. Pin modes already
        took effect in RAM via :meth:`set_pin_mode`; this writes them to EEPROM
        so they survive a reset/power loss. This is the only command that
        persists -- call it once when configuration is final to avoid wearing
        the EEPROM on dev-loop churn.
        """
        return self._write(bytes([protocol.MICROSDEXP_CMD_SAVEEEPROM]))

    def write_pin(self, pin, value):
        """Drive an output-mode expansion pin.

        In digital mode zero is low and any nonzero value is high. In PWM mode
        the same byte is the duty; prefer :meth:`pwm_write` for that.
        """
        cmd = _PIN_CONTROL_CMD.get(pin)
        if cmd is None:
            self._last_error = MicroSDExpError.INVALID
            return False
        return self._write(bytes([cmd, value & 0xFF]))

    def pwm_write(self, pin, duty):
        """Set PWM duty 0..255 on a pin already in PWM mode.

        The pin must advertise PWM mode in the capability frame. PA5, PA1
        and PA4 have PWM; PA6, PA7 and PA0 do not.
        """
        if (not self.pin_supports_mode(pin, protocol.MICROSDEXP_PIN_MODE_PWM_OUTPUT)
                or not (0 <= duty <= 255)):
            self._last_error = MicroSDExpError.INVALID
            return False
        cmd = _PIN_CONTROL_CMD[pin]
        return self._write(bytes([cmd, duty]))

    def bitbang_set_mode(self, pin):
        """Select the bit-bang engine's data pin (PA5 / PA6 / PA7).

        This only selects the pin for the engine; it does not set its
        direction -- call :meth:`set_pin_mode` first. A pin the engine cannot
        drive is refused with ``INVALID`` and no bus traffic.
        """
        if pin not in _BITBANG_PINS:
            self._last_error = MicroSDExpError.INVALID
            return False
        return self._write(bytes([protocol.MICROSDEXP_CMD_BITBANG_SET_MODE, pin]))

    def bitbang_buffer(self, offset, data, length=None):
        """Copy bytes into the module's 256 B workspace at ``offset``.

        Long payloads are split into ``config.BITBANG_MAX``-sized writes:
        the 3-byte header and the payload must travel in one transaction.
        A request that leaves the 256 B workspace is rejected locally with
        ``MicroSDExpError.INVALID`` instead of relying on the module to drop
        the extra bytes.
        """
        if not data:
            self._last_error = MicroSDExpError.INVALID
            return False
        buf = bytes(data)
        count = len(buf) if length is None else min(int(length), len(buf))
        if (
            count <= 0
            or offset < 0
            or offset >= protocol.BITBANG_WORKSPACE_SIZE
            or (offset + count) > protocol.BITBANG_WORKSPACE_SIZE
        ):
            self._last_error = MicroSDExpError.INVALID
            return False
        sent = 0
        while sent < count:
            chunk = count - sent
            if chunk > config.BITBANG_MAX:
                chunk = config.BITBANG_MAX
            at = offset + sent
            payload = bytes(
                [
                    protocol.MICROSDEXP_CMD_BITBANG_BUFFER,
                    at & 0xFF,
                    (at >> 8) & 0xFF,
                    chunk,
                ]
            ) + buf[sent : sent + chunk]
            if not self._write(payload):
                return False
            sent += chunk
        return True

    def bitbang_execute(self, profile):
        """Run a bit-bang profile (0x01 NeoPixel, 0x02 script).

        The module plays it from its own loop with interrupts masked, so
        it serves no I2C until the blit or script finishes.
        """
        return self._write(bytes([protocol.MICROSDEXP_CMD_BITBANG_EXECUTE, profile & 0xFF]))

    def bitbang_clear(self):
        """Zero the workspace and the module's buffered-length mark.

        Returns True on ACK, False on NACK (the workspace may then still hold
        the previous frame).
        """
        return self._write(bytes([protocol.MICROSDEXP_CMD_BITBANG_CLEAR]))

    def show_neopixels(self, pin, grb, pixel_count=None):
        """Push a WS2812B frame (raw GRB triplets) and latch it.

        ``grb`` holds three bytes per pixel, green first; ``pixel_count``
        defaults to ``len(grb) // 3``. A frame holds at most 85 pixels
        (255 of the 256 B workspace).

        The pin must already be a digital output
        (``set_pin_mode(pin, 0)``), and the sketch must leave a frame time
        (~30 us/pixel plus the latch reset) before the next I2C command --
        the module clocks the frame out after it ACKs the execute.
        """
        if not grb:
            self._last_error = MicroSDExpError.INVALID
            return False
        buf = bytes(grb)
        count = len(buf) // 3 if pixel_count is None else int(pixel_count)
        if count <= 0 or count * 3 > 255:
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self.bitbang_set_mode(pin):
            return False
        if not self.bitbang_buffer(0, buf[: count * 3]):
            return False
        return self.bitbang_execute(protocol.MICROSDEXP_BITBANG_PROFILE_NEOPIXEL)

    # ---- software RTC for FAT file timestamps ----
    def set_clock(self, year, month, day, hour, minute, second):
        """Set the module's software RTC used for FAT file timestamps.

        The module stores one 6-byte value via CMD_CLOCK (0x0E)::

            [year-2000, month, day, hour, minute, second]

        STOP applies the write. This is a software RTC used for FAT file
        timestamps; it keeps advancing once set. Set a realistic value at
        startup for correct file creation/modification times. The calendar
        ``year`` is converted to ``year - 2000`` on the wire (years 2000..2255).
        Out-of-range fields are rejected locally with ``INVALID`` and no bus
        transaction.

        Returns True on ACK, False on NACK or invalid input.
        """
        values = (year, month, day, hour, minute, second)
        for value in values:
            if not isinstance(value, int) or isinstance(value, bool):
                self._last_error = MicroSDExpError.INVALID
                return False
        if not (
            2000 <= year <= 2255
            and 1 <= month <= 12
            and 1 <= day <= 31
            and 0 <= hour <= 23
            and 0 <= minute <= 59
            and 0 <= second <= 59
        ):
            self._last_error = MicroSDExpError.INVALID
            return False
        ok = self._write(
            bytes(
                [
                    protocol.MICROSDEXP_CMD_CLOCK,
                    year - 2000,
                    month,
                    day,
                    hour,
                    minute,
                    second,
                ]
            )
        )
        self._last_error = MicroSDExpError.OK if ok else MicroSDExpError.NO_MODULE
        return ok

    def read_clock(self):
        """Return ``(year, month, day, hour, minute, second)``, or ``None``.

        Reads the same 6 bytes CMD_CLOCK (0x0E) answers and converts the year
        back from ``year-2000``. On a short frame (or bus error) returns
        ``None`` with ``INVALID``. The value is static — it does not advance
        with real time.
        """
        buf = bytearray(6)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_CLOCK]),
                                 6, buf) < 6:
            self._last_error = MicroSDExpError.INVALID
            return None
        self._last_error = MicroSDExpError.OK
        return (buf[0] + 2000, buf[1], buf[2], buf[3], buf[4], buf[5])

    def set_clock_time(self, year, month, day, hour, minute, second):
        """Deprecated alias of :meth:`set_clock`."""
        return self.set_clock(year, month, day, hour, minute, second)

    def reboot(self):
        """Reset the module. Returns True on ACK, False on NACK.

        A reset drops every in-flight op and closes whatever file the module
        had open, so the host file state is released either way. The cached
        capability frame is invalidated so the next capabilities() query reads
        the post-reboot storage mode from byte 21.
        """
        self._caps_ok = False
        ok = self._write(bytes([protocol.MICROSDEXP_CMD_REBOOT]))
        # The module drops every in-flight op on reset; an abandoned token
        # must not leave _async_pending set forever.
        self._reset_file_state()
        self._sector_count_cache = None
        self._last_error = MicroSDExpError.OK if ok else MicroSDExpError.NO_MODULE
        return ok

    # ---- storage mode and raw block device (firmware 0x50/0x51/0x53) ----
    def _raw_ready(self, feature_bit):
        """True only in raw mode, with the raw feature bit advertised and no
        host file/async session occupying the single slot."""
        caps = self.capabilities()
        if caps is None:
            return False
        if caps.current_storage_mode != 1:
            self._last_error = MicroSDExpError.WRONG_MODE
            return False
        if not (caps.features_a & feature_bit):
            self._last_error = MicroSDExpError.UNSUPPORTED
            return False
        if self._file_open or self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        return True

    def _raw_sector_count(self):
        cache = self._sector_count_cache
        if cache:
            return cache
        ci = self.card_info()
        if ci is None or ci.sector_count == 0:
            self._last_error = MicroSDExpError.CARD_ERR
            return 0
        self._sector_count_cache = ci.sector_count
        return self._sector_count_cache

    def _wait_raw_op(self, done_before, timeout_ms=None):
        """Return 0 on success, the firmware STATUS error code, or -1 on
        timeout/STATUS failure."""
        if timeout_ms is None:
            timeout_ms = self.scale_timeout(config.OP_TIMEOUT_MS)
        limit = timeout_ms / 1000.0
        t0 = time.monotonic()
        while (time.monotonic() - t0) < limit:
            st = self.read_status()
            if st is None:
                time.sleep(self._poll_ms / 1000.0)
                continue
            if st.op_done != done_before and st.state in _OP_DONE_STATES:
                return st.error if st.error else 0
            if st.state == protocol.MICROSDEXP_ST_ERROR:
                return st.error if st.error else protocol.MICROSDEXP_ERR_INVALID
            time.sleep(self._poll_ms / 1000.0)
        return -1

    def _map_raw_error(self, err):
        if err == -1:
            self._last_error = MicroSDExpError.TIMEOUT
        elif err == protocol.MICROSDEXP_ERR_INVALID:
            self._last_error = MicroSDExpError.INVALID
        else:
            self._last_error = MicroSDExpError.CARD_ERR

    def set_block_mode(self, mode):
        """Persist file (0) or raw block (1) mode via 0x53 and refresh caps.

        When the module already reports the requested mode, the call is a
        no-op and leaves an open file open. While raw mode is active the
        module file API is disabled and the host owns the card; only one side
        owns the filesystem at a time. Switch back to file mode only after
        unmounting and syncing any host filesystem, or when none was mounted.
        """
        if (not isinstance(mode, int) or isinstance(mode, bool)
                or mode not in (0, 1)):
            self._last_error = MicroSDExpError.INVALID
            return False
        caps = self.capabilities()
        if caps is None:
            return False
        if not (caps.features_a & protocol.MICROSDEXP_CAP_BLOCK_MODE) or not (
                caps.features_b & protocol.MICROSDEXP_CAPB_BLOCK_MODE_PERSIST):
            self._last_error = MicroSDExpError.UNSUPPORTED
            return False
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        if caps.current_storage_mode == mode:
            self._sector_count_cache = None
            self._last_error = MicroSDExpError.OK
            return True
        if self._file_open:
            if not self.close():
                return False
        if self.read_status() is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return False
        if not self._write(bytes([protocol.MICROSDEXP_CMD_BLOCK_MODE, mode])):
            self._last_error = MicroSDExpError.INVALID
            return False
        # The module persists slot 7, reboots, and rebuilds the capability
        # frame before I2C answers again.
        time.sleep(3.0)
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if self._query_capabilities():
                if self._caps.current_storage_mode == mode:
                    self._reset_file_state()
                    self._sector_count_cache = None
                    self._last_error = MicroSDExpError.OK
                    return True
                self._last_error = MicroSDExpError.CARD_ERR
                return False
            time.sleep(0.2)
        self._last_error = MicroSDExpError.TIMEOUT
        return False

    set_storage_mode = set_block_mode

    def _raw_lba_bytes(self, lba):
        if (not isinstance(lba, int) or isinstance(lba, bool)
                or not (0 <= lba <= 0xFFFFFFFF)):
            self._last_error = MicroSDExpError.INVALID
            return None
        return bytes((lba & 0xFF, (lba >> 8) & 0xFF,
                      (lba >> 16) & 0xFF, (lba >> 24) & 0xFF))

    def raw_read_sector(self, lba):
        """Read one 512-byte raw sector (raw mode only). Returns bytes or None."""
        lba_bytes = self._raw_lba_bytes(lba)
        if lba_bytes is None:
            return None
        if not self._raw_ready(protocol.MICROSDEXP_CAP_RAW_READ):
            return None
        sectors = self._raw_sector_count()
        if sectors == 0:
            return None
        if lba >= sectors:
            self._last_error = MicroSDExpError.INVALID
            return None
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return None
        done_before = st.op_done
        if not self._write(bytes([protocol.MICROSDEXP_CMD_RAW_READ_SECTOR]) + lba_bytes):
            self._last_error = MicroSDExpError.INVALID
            return None
        err = self._wait_raw_op(done_before)
        if err != 0:
            self._map_raw_error(err)
            return None
        out = bytearray()
        limit = self.scale_timeout(config.OP_TIMEOUT_MS) / 1000.0
        t0 = time.monotonic()
        while len(out) < protocol.MICROSDEXP_RAW_SECTOR_SIZE and (time.monotonic() - t0) < limit:
            st = self.read_status()
            if st is None:
                time.sleep(self._poll_ms / 1000.0)
                continue
            if st.state == protocol.MICROSDEXP_ST_ERROR:
                self._last_error = MicroSDExpError.CARD_ERR
                return None
            want = min(st.tx_avail,
                       protocol.MICROSDEXP_RAW_SECTOR_SIZE - len(out), 128)
            if want <= 0:
                time.sleep(self._poll_ms / 1000.0)
                continue
            got = self._write_then_read(self._cmd_read, want, self._shared)
            if got <= 0:
                break
            out.extend(self._shared[:got])
        if len(out) != protocol.MICROSDEXP_RAW_SECTOR_SIZE:
            self._last_error = MicroSDExpError.TIMEOUT
            return None
        self._last_error = MicroSDExpError.OK
        return bytes(out)

    def raw_write_sector(self, lba, data):
        """Write one 512-byte raw sector (raw mode only). Returns True/False."""
        lba_bytes = self._raw_lba_bytes(lba)
        if lba_bytes is None:
            return False
        if isinstance(data, str):
            self._last_error = MicroSDExpError.INVALID
            return False
        try:
            payload_data = bytes(data)
        except (TypeError, ValueError):
            self._last_error = MicroSDExpError.INVALID
            return False
        if len(payload_data) != protocol.MICROSDEXP_RAW_SECTOR_SIZE:
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self._raw_ready(protocol.MICROSDEXP_CAP_RAW_WRITE):
            return False
        sectors = self._raw_sector_count()
        if sectors == 0:
            return False
        if lba >= sectors:
            self._last_error = MicroSDExpError.INVALID
            return False
        st = self.read_status()
        if st is None:
            self._last_error = MicroSDExpError.NO_MODULE
            return False
        done_before = st.op_done
        if not self._write(bytes([protocol.MICROSDEXP_CMD_RAW_WRITE_SECTOR])
                           + lba_bytes + payload_data):
            self._last_error = MicroSDExpError.INVALID
            return False
        err = self._wait_raw_op(done_before)
        if err != 0:
            self._map_raw_error(err)
            return False
        self._last_error = MicroSDExpError.OK
        return True

    def format(self, mode=0):
        """Explicit-only format (no token — guards live in sketch/UI).

        ``mode`` is 0 (auto), 1 (force FAT) or 2 (force exFAT). Any other
        value, including a negative one, is refused with ``INVALID`` before any
        bus traffic. All modes destroy the card contents.
        """
        if not self._guard_file_mode():
            return False
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        if not isinstance(mode, int) or isinstance(mode, bool) or mode not in (0, 1, 2):
            # Only the three documented modes are sent; a negative value or a
            # value above 2 must never reach the wire as an unintended byte.
            self._last_error = MicroSDExpError.INVALID
            return False
        done_before = self._op_done_before()
        if done_before is None:
            return False
        if not self._write(bytes([protocol.MICROSDEXP_CMD_FORMAT, mode])):
            return False
        # A full FAT rebuild takes tens of seconds on a multi-GB card, so it
        # waits on its own 300 s budget instead of OP_TIMEOUT_MS.
        err = self.wait_for_op_complete(done_before, config.FORMAT_TIMEOUT_MS,
                                        scale=False)
        if err != 0:
            self._last_error = MicroSDExpError.TIMEOUT if err == -1 else MicroSDExpError.CARD_ERR
            return False
        self._last_error = MicroSDExpError.OK
        return True

    def list_dir(self, path, max_entries=64):
        """Enumerate a directory via the 0x08 TX-stream.

        Stream: 'F'/'D' + NUL basename + 4 B size LE; 0xFF terminates.
        Returns a list of DirEntry (capped at max_entries)."""
        if not self._guard_file_mode():
            return []
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return []
        if not self.valid_path(path) or max_entries == 0:
            return []
        st = self.read_status()
        if st is not None and st.state == protocol.MICROSDEXP_ST_ERROR:
            # The module latches an error and clears it by consuming the next
            # operation, throwing its result away. A listing submitted right
            # after a failed OPEN therefore came back empty although the
            # directory was fine, so spend that operation on a
            # throwaway listing of "/" and run the caller's afterwards.
            self._list_dir_once("/", 1)
        return self._list_dir_once(path, max_entries)

    def _list_dir_once(self, path, max_entries):
        done_before = self._op_done_before()
        if done_before is None:
            return []
        if not self._submit_filename(path):
            return []
        if not self._write(bytes([protocol.MICROSDEXP_CMD_LIST_DIR])):
            return []
        if self.wait_for_op_complete(done_before) != 0:
            self._barrier_close_flush()
            return []
        stchk = self.read_status()
        if stchk is not None and stchk.state == protocol.MICROSDEXP_ST_ERROR:
            self._barrier_close_flush()
            return []

        entries = []
        p_type, p_name, p_size = 0, 1, 2
        pstate = p_type
        is_dir = False
        sz_acc = 0
        sz_idx = 0
        name = bytearray()
        finished = False
        t0 = time.monotonic()
        limit = self.scale_timeout(config.COMMIT_TIMEOUT_MS) / 1000.0

        while not finished:
            if (time.monotonic() - t0) >= limit:
                self._last_error = MicroSDExpError.TIMEOUT
                break
            st = self.read_status()
            if st is None:
                time.sleep(self._poll_ms / 1000.0)
                continue
            if st.state == protocol.MICROSDEXP_ST_ERROR:
                self._last_error = MicroSDExpError.CARD_ERR
                entries = []
                break
            if st.tx_avail > 0:
                want = min(st.tx_avail, len(self._shared))
                n = self._write_then_read(bytes([protocol.MICROSDEXP_CMD_READ]), want, self._shared)
                for i in range(n):
                    if finished:
                        break
                    b = self._shared[i]
                    if pstate == p_type:
                        if b == protocol.LIST_END:
                            finished = True
                        elif b == 0x46 or b == 0x44:  # 'F'/'D'
                            is_dir = b == 0x44
                            name = bytearray()
                            sz_acc = 0
                            sz_idx = 0
                            pstate = p_name
                        else:
                            finished = True  # corrupt stream
                    elif pstate == p_name:
                        if b == 0x00:
                            pstate = p_size
                        else:
                            if len(name) < 63:
                                name.append(b)
                    else:  # p_size
                        sz_acc |= b << (8 * sz_idx)
                        sz_idx += 1
                        if sz_idx >= 4:
                            if len(entries) < max_entries:
                                entries.append(
                                    DirEntry(
                                        is_dir=is_dir,
                                        name=bytes(name).decode("utf-8", "replace"),
                                        size=0 if is_dir else sz_acc,
                                    )
                                )
                            pstate = p_type
                continue
            if st.state == protocol.MICROSDEXP_ST_COMPLETE:
                break
            time.sleep(self._poll_ms / 1000.0)

        preserved = self._last_error
        self._barrier_close_flush()
        # Preserve a drain error across the barrier (barrier resets lastError).
        if self._last_error == MicroSDExpError.OK and preserved != MicroSDExpError.OK:
            self._last_error = preserved
        return entries

    # ---- async file core ----
    def open_append(self, path):
        """Legacy append (0x04). No module OPEN: each 64 B chunk of write()
        becomes one APPEND transaction (0x01 + 0x04 + payload), committed
        before the next chunk. A multi-chunk write is not transactional."""
        if not self._guard_file_mode():
            return False
        if not self.valid_path(path):
            return False
        self._append_path = path
        self._append_mode = True
        self._file_open = True
        self._read_started = False
        self._read_only = False
        self._can_read = False
        self._written = 0
        self._last_error = MicroSDExpError.OK
        self._last_active = time.monotonic()
        return True

    def _append_chunk(self, data):
        if not self._guard_file_mode():
            return False
        done_before = self._op_done_before()
        if done_before is None:
            return False
        if not self._submit_filename(self._append_path):
            return False
        if not self._write(bytes([protocol.MICROSDEXP_CMD_APPEND_FILE]) + bytes(data)):
            return False
        err = self.wait_for_op_complete(done_before)
        if err != 0:
            self._last_error = MicroSDExpError.TIMEOUT if err == -1 else MicroSDExpError.CARD_ERR
            return False
        self._last_error = MicroSDExpError.OK
        return True

    def _open_via_cmd(self, cmd, path):
        if not self._guard_file_mode():
            return False
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self.valid_path(path):
            return False
        self._append_mode = False
        try:
            raw = path.encode("utf-8") + b"\x00"
        except (UnicodeEncodeError, AttributeError):
            self._last_error = MicroSDExpError.INVALID
            return False
        if len(raw) > config.PATH_MAX:  # max_path counts encoded bytes
            self._last_error = MicroSDExpError.INVALID
            return False
        for _attempt in range(6):
            self._barrier_close_flush()
            done_before = self._op_done_before()
            if done_before is None:
                return False      # cannot judge completion: do not submit
            if not self._write(bytes([cmd]) + raw):
                time.sleep(0.2)
                continue
            err = self.wait_for_op_complete(done_before)
            if err == 0:
                st2 = self.read_status()
                self._base_written = st2.result if st2 is not None else 0
                self._file_open = True
                self._read_started = False
                self._read_only = cmd == protocol.MICROSDEXP_CMD_OPEN_READ
                self._can_read = cmd in (protocol.MICROSDEXP_CMD_OPEN_READ,
                                         protocol.MICROSDEXP_CMD_OPEN_RDWR)
                if cmd == protocol.MICROSDEXP_CMD_OPEN_RDWR:
                    # A same-path resume restores the saved cursor; let
                    # position()/tell() learn the module's clamped value.
                    self._cursor_valid = False
                else:
                    self._cursor = 0
                    self._cursor_valid = True
                    self._cursor_at = time.monotonic()
                self._written = 0
                self._last_error = MicroSDExpError.OK
                return True
            self._last_error = MicroSDExpError.TIMEOUT if err == -1 else MicroSDExpError.OPEN_FAIL
            time.sleep(0.2)
        self._reset_file_state()
        return False

    def open_write(self, path):
        """OPEN_WRITE (truncate). 6 attempts, first barrier unconditional."""
        return self._open_via_cmd(protocol.MICROSDEXP_CMD_OPEN_WRITE, path)

    def open_read(self, path):
        """OPEN_READ (0x25). The first read() primes the TX stream.

        Not priming here lets ``open_read()`` be followed by ``seek()`` and
        then ``read()``; priming immediately would make the module refuse the
        seek while the stream is active.
        """
        return self._open_via_cmd(protocol.MICROSDEXP_CMD_OPEN_READ, path)

    def open_read_write(self, path):
        """OPEN_RDWR (0x3E): open read/write without truncating.

        A missing file is created. A same-path resume restores the preserved
        cursor clamped to the file size; a different path starts at 0. The
        first read() primes the read stream; write() works on the same handle.
        """
        if not self._guard_file_mode():
            return False
        if not self._require_capability(protocol.MICROSDEXP_CAP_SEEK):
            return False
        return self._open_via_cmd(protocol.MICROSDEXP_CMD_OPEN_RDWR, path)

    def _prime_read(self):
        """Start the read stream (READ 0x23 with STOP) on the first read call.

        A prime the module NACKs is not a primed stream: release the module's
        one open file, drop local state and report NO_FILE.
        """
        if not self._write(bytes([protocol.MICROSDEXP_CMD_READ])):
            self._write(bytes([protocol.MICROSDEXP_CMD_CLOSE_FLUSH]))
            self._reset_file_state()
            self._last_error = MicroSDExpError.NO_FILE
            return False
        self._read_started = True
        self._last_error = MicroSDExpError.OK
        return True

    def seek(self, offset, origin=0):
        """SEEK (0x3C): set the cursor to an absolute offset (origin 0).

        Only origin 0 (START) is defined; any other origin is refused with
        ``INVALID`` before bus traffic, as are a non-integer or out-of-range
        offset. With no open file the result is ``NO_FILE``; on an append
        handle it is ``INVALID``. The module refuses a seek past EOF on a
        write or read/write handle and while a read stream is active. A read
        handle may seek past EOF (the next read returns ``b""``).
        """
        if not self._guard_file_mode():
            return False
        if not self._require_capability(protocol.MICROSDEXP_CAP_SEEK):
            return False
        if (not isinstance(offset, int) or isinstance(offset, bool)
                or offset < 0 or offset > 0xFFFFFFFFFFFFFFFF):
            self._last_error = MicroSDExpError.INVALID
            return False
        if (not isinstance(origin, int) or isinstance(origin, bool)
                or origin != protocol.MICROSDEXP_SEEK_ORIGIN_START):
            self._last_error = MicroSDExpError.INVALID
            return False
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self._file_open:
            self._last_error = MicroSDExpError.NO_FILE
            return False
        if self._append_mode:
            self._last_error = MicroSDExpError.INVALID
            return False
        done_before = self._op_done_before()
        if done_before is None:
            return False
        payload = (bytes([protocol.MICROSDEXP_CMD_SEEK])
                   + offset.to_bytes(8, "little") + bytes([origin]))
        if not self._write(payload):
            return False
        err = self.wait_for_op_complete(done_before)
        if err < 0:
            self._last_error = MicroSDExpError.TIMEOUT
            return False
        if err != 0:
            if err == protocol.MICROSDEXP_ERR_NO_FILE:
                self._last_error = MicroSDExpError.NO_FILE
            elif err == protocol.MICROSDEXP_ERR_INVALID:
                self._last_error = MicroSDExpError.INVALID
            else:
                self._last_error = MicroSDExpError.CARD_ERR
            return False
        self._read_started = False  # the module accepted: no stream is active
        self._cursor = offset
        self._cursor_valid = True
        self._cursor_at = time.monotonic()
        self._last_error = MicroSDExpError.OK
        return True

    def tell(self):
        """TELL (0x3D): query the module cursor (8 B LE). None on failure.

        Valid with no file open (the module answers the last cursor). Always
        queries the module and updates the cursor cache.
        """
        if not self._guard_file_mode():
            return None
        if not self._require_capability(protocol.MICROSDEXP_CAP_TELL):
            return None
        buf = bytearray(8)
        if self._write_then_read(bytes([protocol.MICROSDEXP_CMD_TELL]),
                                 8, buf) < 8:
            self._last_error = MicroSDExpError.INVALID
            return None
        cursor = int.from_bytes(buf, "little")
        self._cursor = cursor
        self._cursor_valid = True
        self._cursor_at = time.monotonic()
        self._last_error = MicroSDExpError.OK
        return cursor

    def position(self):
        """Cached cursor in bytes. Refreshes with TELL when invalid or stale.

        The cache is refreshed after an idle gap of 5 s (the module's cursor
        is authoritative; a read prefetch or an idle close can move it).
        """
        if (self._cursor_valid
                and (time.monotonic() - self._cursor_at) <= 5.0):
            return self._cursor
        if self.tell() is not None:
            return self._cursor
        return self._cursor

    def write(self, data):
        """Flow-paced push. Returns bytes accepted."""
        if not data:
            self._last_error = MicroSDExpError.OK  # zero-length is a no-op
            return 0
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return 0
        if not self._file_open:
            self._last_error = MicroSDExpError.NO_FILE
            return 0
        if self._read_only or self._read_started:
            self._last_error = MicroSDExpError.INVALID  # read handle is read-only
            return 0
        if self._append_mode:
            off = 0
            buf = data if isinstance(data, bytes) else bytes(data)
            while off < len(buf):
                chunk = buf[off : off + config.CHUNK_BYTES]
                if not self._append_chunk(chunk):
                    self._written += off
                    return off
                off += len(chunk)
            self._written += off
            self._cursor_valid = False  # append writes land at EOF
            self._last_error = MicroSDExpError.OK
            return off
        buf = data if isinstance(data, bytes) else bytes(data)
        sent = self._push_write_bytes(memoryview(buf), 0, len(buf))
        self._written += sent
        if sent and self._cursor_valid:
            self._cursor += sent
            self._cursor_at = time.monotonic()
        if sent == len(buf):
            self._last_error = MicroSDExpError.OK
        return sent

    def _push_write_bytes(self, data, off, count):
        """ACK-paced write: push full chunks; on NACK check STATUS and retry."""
        sent = 0
        fails = 0
        stall = 0
        max_fails = 1200 if 0 < self.scl_hz < 50000 else 400
        device = self._device
        write_chunk = self._write_chunk
        while sent < count:
            n = write_chunk
            if n > count - sent:
                n = count - sent
            n1 = n + 1
            buf = self._wbuf
            if buf is None or len(buf) != n1:
                buf = bytearray(n1)
                self._wbuf = buf
            buf[0] = protocol.MICROSDEXP_CMD_WRITE
            buf[1:n1] = data[off + sent:off + sent + n]
            try:
                with device:
                    device.write(buf)
            except OSError:
                self._last_error = MicroSDExpError.NO_MODULE
                fails += 1
                if fails > max_fails:
                    self._last_error = MicroSDExpError.TIMEOUT
                    self._last_active = time.monotonic()
                    return sent
                st = self.read_status()
                if st is not None:
                    if st.state == protocol.MICROSDEXP_ST_ERROR:
                        self._last_error = MicroSDExpError.CARD_ERR
                        self._reset_file_state()
                        self._last_active = time.monotonic()
                        return sent
                    if st.rx_free > 0:
                        if sent == 0 and n > 64 and st.rx_free >= n:
                            stall += 1
                            if stall >= 4:
                                write_chunk = max(64, n // 2)
                                self._write_chunk = write_chunk
                                stall = 0
                        else:
                            stall = 0
                        continue
                time.sleep(self._flow_poll_ms / 1000.0)
                continue
            sent += n
            fails = 0
            stall = 0
        self._last_active = time.monotonic()
        return sent

    def read(self, n):
        """Read up to n bytes. Returns bytes (short at EOF).

        A negative or non-integer count is refused with ``INVALID`` before any
        bus traffic; zero is still a clean no-op.
        """
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            self._last_error = MicroSDExpError.INVALID
            return b""
        if n == 0:
            self._last_error = MicroSDExpError.OK  # zero-length is a no-op
            return b""
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return b""
        if not self._file_open:
            self._last_error = MicroSDExpError.NO_FILE
            return b""
        if self._append_mode:
            self._last_error = MicroSDExpError.INVALID
            return b""
        if not self._read_started and self._can_read:
            if not self._prime_read():
                return b""
        out = None
        total = 0
        deadline = 0.0
        first = True
        done = False
        chunk_max = self._read_chunk
        rx = self._rxbuf
        while total < n:
            if not first:
                if deadline == 0.0:
                    deadline = time.monotonic() + self.scale_timeout(
                        config.COMMIT_TIMEOUT_MS
                    ) / 1000.0
                elif time.monotonic() >= deadline:
                    self._last_error = MicroSDExpError.TIMEOUT
                    break
            first = False
            try:
                with self._device:
                    self._device.write_then_readinto(
                        self._cmd_status, self._shared, in_end=12
                    )
            except OSError:
                time.sleep(self._poll_ms / 1000.0)
                continue
            b = self._shared
            if b[1] == protocol.MICROSDEXP_ST_ERROR:
                self._last_error = MicroSDExpError.CARD_ERR
                self._reset_file_state()
                break
            tx_avail = b[6] | (b[7] << 8)
            if tx_avail > 0:
                want = tx_avail
                if want > n - total:
                    want = n - total
                if want > chunk_max:
                    want = chunk_max
                if rx is None or len(rx) < want:
                    rx = bytearray(want)
                    self._rxbuf = rx
                try:
                    with self._device:
                        self._device.write_then_readinto(
                            self._cmd_read, rx, in_end=want
                        )
                except OSError:
                    if want > 128:
                        # Ports that cap one transaction (nRF TWIM 255 B) drop
                        # to the always-safe 128 B and retry the drain.
                        self._read_chunk = 128
                        chunk_max = 128
                        continue
                    self._last_error = MicroSDExpError.CARD_ERR
                    self._reset_file_state()
                    break
                total += want
                if out is None:
                    if total >= n:
                        self._last_error = MicroSDExpError.OK
                        self._last_active = time.monotonic()
                        if want == len(rx):
                            return bytes(rx)
                        return bytes(memoryview(rx)[:want])
                    out = bytearray(memoryview(rx)[:want])
                else:
                    out.extend(memoryview(rx)[:want])
                continue
            if b[1] == protocol.MICROSDEXP_ST_COMPLETE:
                done = True
                break
            time.sleep(config.READ_POLL_MS / 1000.0)
        if out is None:
            out = b""
        elif isinstance(out, bytearray):
            out = bytes(out)
        # OK only when this call got everything it asked for or the module
        # reported the end of the stream. A wait that expired, or a card
        # error, leaves its code behind.
        if total == n or done:
            self._last_error = MicroSDExpError.OK
        if total > 0:
            self._last_active = time.monotonic()
        if total > 0 or done:
            self._cursor_valid = False  # prefetch advances the module cursor
        return out

    def sync(self):
        """Wait for committed bytes without closing.

        Returns ``True`` when the committed counter reached the bytes written;
        no polling and no new error when no file is open or the handle is
        append, read-only, or a pure read stream with zero bytes written. With
        a writable streaming handle and zero bytes written in this session, a
        latched error is kept and ``True`` is returned without polling. While
        an async operation is pending, returns ``False`` with ``INVALID`` and
        sends no transaction.
        """
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        if (not self._file_open or self._append_mode or self._read_only
                or (self._read_started and self._written == 0)):
            return True
        if self._written == 0 and self._last_error != MicroSDExpError.OK:
            return True
        target = self._base_written + self._written
        ok = self.wait_for_committed(target)
        if ok:
            self._last_error = MicroSDExpError.OK
        elif self._last_error == MicroSDExpError.OK:
            self._last_error = MicroSDExpError.TIMEOUT
        return ok

    def close(self):
        """Commit and close the open file. Returns True when it is closed.

        Every exit path releases the whole file state, so a failed close can
        never leave a handle behind that looks open.
        """
        if self._async_pending:
            self._last_error = MicroSDExpError.INVALID
            return False
        if not self._file_open:
            return True
        if self._append_mode:
            self._reset_file_state()
            self._last_error = MicroSDExpError.OK
            return True
        ok = self.sync()
        db = self._op_done_before()
        if db is None:
            self._reset_file_state()
            return False
        if not self._write(bytes([protocol.MICROSDEXP_CMD_CLOSE_FLUSH])):
            self._last_error = MicroSDExpError.CARD_ERR
            self._reset_file_state()
            return False
        cw = self.wait_for_op_complete(db)
        self._reset_file_state()
        if cw != 0:
            self._last_error = MicroSDExpError.TIMEOUT if cw == -1 else MicroSDExpError.CARD_ERR
            return False
        self._last_error = MicroSDExpError.OK
        return ok

    # ---- One-shot file helpers -----------------------------------------------
    def write_file(self, path, data):
        """Create/truncate, write, commit and close in one call."""
        if not self.open_write(path):
            return False
        data = bytes(bytearray(data)) if data else b""
        if data and self.write(data) != len(data):
            self.close()
            return False
        return self.close()

    def write_text(self, path, text):
        """One-shot write of a string (no length argument)."""
        return self.write_file(path, text.encode("utf-8") if isinstance(text, str) else bytes(text))

    def append_file(self, path, data):
        """Append bytes in 64 B committed chunks.

        Each chunk is committed and closed independently, so no ``close()``
        is needed. This is not a transaction for the whole buffer: a failure
        part-way leaves the earlier chunks in the file and returns ``False``.
        """
        if not self.open_append(path):
            return False
        data = bytes(bytearray(data)) if data else b""
        if data and self.write(data) != len(data):
            self.close()
            return False
        return self.close()

    def append_text(self, path, text):
        """One-shot append of a string (no length argument)."""
        return self.append_file(path, text.encode("utf-8") if isinstance(text, str) else bytes(text))

    # ---- File-style helpers (mirror C++ openFile) ----
    def open(self, path, mode="r"):
        """``open(path, "r"|"w"|"a")`` -> MicroSDExpFile or None.

        Mode is the first char (``r`` read, ``w`` write/truncate, ``a``
        append via legacy 0x04). Mirrors the C++ ``openFile()``. Any other
        mode, including a non-string, is refused with ``INVALID`` and no bus
        traffic instead of returning ``None`` silently.
        """
        if not isinstance(mode, str) or mode[:1].lower() not in ("r", "w", "a"):
            self._last_error = MicroSDExpError.INVALID
            return None
        m = mode[:1].lower()
        if m == "w":
            ok = self.open_write(path)
        elif m == "a":
            ok = self.open_append(path)
        else:
            ok = self.open_read(path)
        if not ok:
            return None
        return MicroSDExpFile(self, mode_code={"r": 0, "w": 1, "a": 2}.get(m, 0))


class MicroSDExpFile:
    """Single-file handle (module is single-file). Context-manager ready."""

    def __init__(self, microSDexp, mode_code=0):
        self._microSDexp = microSDexp
        self._open = True
        self.mode = mode_code  # 0=r, 1=w, 2=a

    @property
    def microSDexp(self):
        return self._microSDexp

    @property
    def is_open(self):
        return self._open

    def write(self, data):
        if not self._open or self._microSDexp is None:
            return 0
        if self.mode == 0:
            self._microSDexp._last_error = MicroSDExpError.INVALID
            return 0
        n = self._microSDexp.write(bytes(data))
        return n

    def read(self, n):
        if not self._open or self._microSDexp is None:
            return b""
        return self._microSDexp.read(n)

    def sync(self):
        if not self._open or self._microSDexp is None:
            return False
        return self._microSDexp.sync()

    def close(self):
        if not self._open or self._microSDexp is None:
            return False
        ok = self._microSDexp.close()
        self._open = False
        return ok

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self._open:
            self.close()
        return False


class I2CSDBlockDev:
    """Block device over the module's raw sector interface (raw mode only).

    Use with a filesystem layer or call ``readblocks``/``writeblocks``
    directly. Pass ``start_block`` and ``block_count`` to expose a bounded
    window; the default is the full card. While raw mode is active the module
    file API is disabled and the host owns the card; only one side owns the
    filesystem at a time. Unmount and sync a host filesystem before calling
    ``set_block_mode(0)``.
    """

    def __init__(self, microsd_dev, start_block=0, block_count=None):
        if (not isinstance(start_block, int) or isinstance(start_block, bool)
                or start_block < 0 or start_block > 0xFFFFFFFF):
            raise ValueError("invalid start_block")
        if block_count is not None:
            if (not isinstance(block_count, int) or isinstance(block_count, bool)
                    or block_count <= 0):
                raise ValueError("invalid block_count")
        self.dev = microsd_dev
        self.start_block = start_block
        self._window_blocks = block_count
        self._cached_total = None

    def _total_blocks(self):
        if self._window_blocks is not None:
            return self._window_blocks
        if self._cached_total is None:
            ci = self.dev.card_info()
            if ci is None or ci.sector_count == 0:
                self._cached_total = 0
            else:
                self._cached_total = ci.sector_count
        return self._cached_total

    def _check(self, block_num, offset, length, need_bit):
        if (not isinstance(block_num, int) or isinstance(block_num, bool)
                or block_num < 0 or not isinstance(offset, int)
                or isinstance(offset, bool) or offset < 0):
            self.dev.last_error = MicroSDExpError.INVALID
            return False
        if not self.dev._raw_ready(need_bit):
            return False
        total = self._total_blocks()
        if total == 0:
            return False
        if length == 0:
            return True
        first = block_num + offset // protocol.MICROSDEXP_RAW_SECTOR_SIZE
        last = block_num + (offset + length - 1) // protocol.MICROSDEXP_RAW_SECTOR_SIZE
        if first < 0 or last >= total:
            self.dev.last_error = MicroSDExpError.INVALID
            return False
        return True

    def readblocks(self, block_num, buf, offset=0):
        """Simple (block_num, buf) and extended (block_num, buf, offset)."""
        length = len(buf)
        if not self._check(block_num, offset, length,
                           protocol.MICROSDEXP_CAP_RAW_READ):
            return -22
        if length == 0:
            return None
        sec_size = protocol.MICROSDEXP_RAW_SECTOR_SIZE
        pos = 0
        while pos < length:
            abs_pos = offset + pos
            block_idx = block_num + abs_pos // sec_size
            sector_off = abs_pos % sec_size
            chunk = min(sec_size - sector_off, length - pos)
            sector = self.dev.raw_read_sector(self.start_block + block_idx)
            if sector is None:
                return -5
            buf[pos:pos + chunk] = sector[sector_off:sector_off + chunk]
            pos += chunk
        return None

    def writeblocks(self, block_num, buf, offset=None):
        """Simple (block_num, buf) and extended (block_num, buf, offset)."""
        length = len(buf)
        sec_size = protocol.MICROSDEXP_RAW_SECTOR_SIZE
        if offset is None:
            if length % sec_size != 0:
                self.dev.last_error = MicroSDExpError.INVALID
                return -22
            offset = 0
        if not self._check(block_num, offset, length,
                           protocol.MICROSDEXP_CAP_RAW_WRITE):
            return -22
        if length == 0:
            return None
        pos = 0
        while pos < length:
            abs_pos = offset + pos
            block_idx = block_num + abs_pos // sec_size
            sector_off = abs_pos % sec_size
            chunk = min(sec_size - sector_off, length - pos)
            if sector_off == 0 and chunk == sec_size:
                sector = bytes(buf[pos:pos + chunk])
            else:
                base = self.dev.raw_read_sector(self.start_block + block_idx)
                if base is None:
                    return -5
                sector = bytearray(base)
                sector[sector_off:sector_off + chunk] = bytes(buf[pos:pos + chunk])
            if not self.dev.raw_write_sector(self.start_block + block_idx, sector):
                return -5
            pos += chunk
        return None

    def ioctl(self, op, arg=0):
        if op in (1, 2):
            return 0 if self.dev._raw_ready(protocol.MICROSDEXP_CAP_RAW_READ) else -1
        if op == 4:
            if not self.dev._raw_ready(protocol.MICROSDEXP_CAP_RAW_READ):
                return 0
            return self._total_blocks()
        if op == 5:
            if not self.dev._raw_ready(protocol.MICROSDEXP_CAP_RAW_READ):
                return 0
            return protocol.MICROSDEXP_RAW_SECTOR_SIZE
        if op == 6:
            # SD accepts whole-sector overwrite; erase is a documented no-op.
            return 0 if self.dev._raw_ready(protocol.MICROSDEXP_CAP_RAW_WRITE) else -1
        if op == 3:
            return 0 if self.sync() is None else -1
        return -1

    def sync(self):
        if not self.dev._raw_ready(protocol.MICROSDEXP_CAP_RAW_WRITE):
            return -1
        st = self.dev.read_status()
        if st is None or st.state == protocol.MICROSDEXP_ST_ERROR:
            return -1
        return None


def open_file(microSDexp, path, mode="r"):
    """Module helper mirroring C++ ``openFile(&microSDexp, path, "r"|"w"|"a")``."""
    return microSDexp.open(path, mode)





