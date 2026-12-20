# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""mock_module — desktop in-memory module for tests (no hardware).

Implements the subset of ``I2CDevice`` the library uses:

* ``device_address`` (mutable for the begin() scan),
* ``write(payload)`` — STOP transactions (0x01/0x21/0x22/0x24/0x25/0x28/0x2F/
  CLOCK 0x0E/legacy),
* ``write_then_readinto(out, inn)`` — repeated-START reads (STATUS 0x20,
  VERSION 0x0F, CLOCK 0x0E, MODULE_CLOCK 0x1B, PIN_MODE_READ 0x1E,
  VOLUME_NAME 0x1F, READ 0x23, CARD_INFO 0x29, CAPABILITIES 0x45,
  TEMP 0x17, ADC 0x18),
* ``__enter__/__exit__`` (lock no-op).

State machine mirrors the real module closely enough for the suite:

* files are ``dict[path, bytearray]`` (paths normalized Casefold + strip
  leading slash, trailing slash treated as dir in legacy ops),
* ``op_done`` advances on every STOP op; STATUS latches ``result``,
* WRITE appends to the open write file and ``result`` reports committed
  bytes after CLOSE (sync polls ``result >= base+written``),
* READ returns the file content from the TX buffer; txAvail = remaining,
* LIST_DIR streams 'F'/'D'+NUL+size LE, 0xFF terminated,
* append (0x04) appends without opening a module file (open+close per chunk).
"""

from i2c_microsd_module import protocol


_PIN_SLOTS = {
    protocol.MICROSDEXP_PIN_PA5: 0,
    protocol.MICROSDEXP_PIN_PA6: 1,
    protocol.MICROSDEXP_PIN_PA7: 2,
    protocol.MICROSDEXP_PIN_PA0: 3,
    protocol.MICROSDEXP_PIN_PA1: 4,
    protocol.MICROSDEXP_PIN_PA4: 5,
}
_DEFAULT_PIN_MASKS = {
    protocol.MICROSDEXP_PIN_PA5: 0x1F,
    protocol.MICROSDEXP_PIN_PA6: 0x1F,
    protocol.MICROSDEXP_PIN_PA7: 0x1F,
    protocol.MICROSDEXP_PIN_PA0: 0x1F,
    protocol.MICROSDEXP_PIN_PA1: 0x1F,
    protocol.MICROSDEXP_PIN_PA4: 0x1F,
}
_MODE_CMD_PIN = {
    protocol.MICROSDEXP_CMD_PA5_SET_MODE: protocol.MICROSDEXP_PIN_PA5,
    protocol.MICROSDEXP_CMD_PA6_SET_MODE: protocol.MICROSDEXP_PIN_PA6,
    protocol.MICROSDEXP_CMD_PA7_SET_MODE: protocol.MICROSDEXP_PIN_PA7,
    protocol.MICROSDEXP_CMD_PA0_SET_MODE: protocol.MICROSDEXP_PIN_PA0,
    protocol.MICROSDEXP_CMD_PA1_SET_MODE: protocol.MICROSDEXP_PIN_PA1,
    protocol.MICROSDEXP_CMD_PA4_SET_MODE: protocol.MICROSDEXP_PIN_PA4,
}
_PIN_MODE_ATTR = {
    protocol.MICROSDEXP_PIN_PA5: "_pa5_mode",
    protocol.MICROSDEXP_PIN_PA6: "_pa6_mode",
    protocol.MICROSDEXP_PIN_PA7: "_pa7_mode",
    protocol.MICROSDEXP_PIN_PA0: "_pa0_mode",
    protocol.MICROSDEXP_PIN_PA1: "_pa1_mode",
    protocol.MICROSDEXP_PIN_PA4: "_pa4_mode",
}


class MockI2CDevice:
    def __init__(self, address=0x6E):
        self.device_address = address
        self._files = {}
        self._dirs = {"/"}
        self._filename = ""
        self._open_path = None
        self._open_mode = None  # "w", "r", "rw", "readfile", "list"
        self._cursor = 0
        self._read_primed = False
        self._saved_path = None
        self._saved_cursor = 0
        self._saved_valid = False
        self._rw_written = 0
        self._size64_path = ""
        self._op_done = 0
        self._state = protocol.MICROSDEXP_ST_IDLE
        self._pending_result = 0
        self._committed = 0
        self._error = protocol.MICROSDEXP_ERR_NONE
        # NUL-terminated 3-line banner (CMD_VERSION / 0x0F).
        self._version = (
            b"v1.0.0\n"
            b"I2C microSD Expansion\n"
            b"Copyright (C) 2026 syntax1269@gmail.com\x00"
        )
        self._module_clock = 20000000  # CMD_MODULE_CLOCK / 0x1B
        self._volume_name = b"I2C_SDCARD"  # CMD_VOLUME_NAME / 0x1F
        # CMD_CLOCK / 0x0E: software RTC [Y-2000, M, D, h, m, s] for FAT timestamps.
        # Boots with 2026-11-01 00:00:00; keeps advancing once set.
        self._clock = bytes([26, 11, 1, 0, 0, 0])
        self._short_read = 0  # bytes to truncate the next read by (0=off)
        self._caps_frame = None  # optional 32-byte CAPABILITIES reply
        self._format_modes = []  # FORMAT mode bytes accepted
        # Test hooks: NACK one command byte on the write path, or one
        # repeated-START read, so a bus error can be injected at a chosen point.
        self.nack_cmds = []
        self.nack_read_cmds = []
        # CMD_PIN_MODE_READ / 0x1E wire order; 0xFF = pin absent on this board.
        self._pa5_mode = 0
        self._pa6_mode = 0
        self._pa7_mode = 0
        self._pa0_mode = 0xFF
        self._pa1_mode = 0xFF
        self._pa4_mode = 0xFF
        self.control_values = {}  # control command -> last raw byte
        # EEPROM: only set once an explicit save command has been received.
        self._eeprom_saved = False
        # Bit-bang engine state (256 B workspace, buffered-length mark).
        self._bb_pin = 0
        self._bb_ws = bytearray(protocol.BITBANG_WORKSPACE_SIZE)
        self._bb_len = 0
        self._bb_profile = 0
        self.hold_ops = False
        self._held = None
        self.transactions = 0

    # ---- lock ----
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    # ---- helpers ----
    def _norm(self, path):
        p = path.strip()
        if p.startswith("/"):
            p = p[1:]
        return p

    def _bump(self, result=None):
        if self.hold_ops:
            self._held = result
            self._error = protocol.MICROSDEXP_ERR_NONE
            return
        self._error = protocol.MICROSDEXP_ERR_NONE
        self._op_done = (self._op_done + 1) & 0xFF
        if result is not None:
            self._pending_result = result
            self._committed = result

    def release_held(self):
        self.hold_ops = False
        held = self._held
        self._held = None
        self._bump(held)

    def _status_bytes(self):
        tx_avail = 0
        if (self._open_mode in ("r", "rw", "readfile")
                and self._open_path is not None and self._read_primed):
            data = self._files.get(self._open_path, bytearray())
            rem = len(data) - self._cursor
            tx_avail = min(128, max(0, rem))  # module TX buffer, 16-bit field
        if self._open_mode == "list":
            rem = len(getattr(self, "_list_payload", b"")) - getattr(self, "_list_pos", 0)
            tx_avail = min(128, max(0, rem))
        rx_free = 128 if self._open_mode in ("w", "rw") else 0
        st = self._state
        err = self._error
        out = bytearray(12)
        out[0] = 2  # rev
        out[1] = st
        out[2] = self._op_done
        out[3] = err
        out[4] = rx_free & 0xFF
        out[5] = (rx_free >> 8) & 0xFF
        out[6] = tx_avail & 0xFF
        out[7] = (tx_avail >> 8) & 0xFF
        r = self._pending_result
        out[8] = r & 0xFF
        out[9] = (r >> 8) & 0xFF
        out[10] = (r >> 16) & 0xFF
        out[11] = (r >> 24) & 0xFF
        return bytes(out)

    def _pin_mask(self, pin):
        """Advertised modes for one pin; old mock defaults when no frame."""
        if self._caps_frame is not None and len(self._caps_frame) >= 30:
            raw = tuple(self._caps_frame[24 + i] & 0x1F for i in range(6))
            if any(raw):
                return raw[_PIN_SLOTS[pin]]
        return _DEFAULT_PIN_MASKS[pin]

    def _seed_file(self, path, data):
        self._files[self._norm(path)] = bytearray(data)

    # ---- writes (STOP) ----
    def write(self, payload, start=0, end=None):
        self.transactions += 1
        if end is None:
            end = len(payload)
        if not payload:
            raise OSError(2, "NACK")  # empty probe -> probe retry
        cmd = payload[start]
        data = bytes(payload[start + 1 : end])
        if cmd in self.nack_cmds:
            self.nack_cmds.remove(cmd)
            raise OSError(3, "NACK injected")

        if cmd == protocol.MICROSDEXP_CMD_FILENAME:
            if len(data) > 259:
                raise OSError(3, "NACK filename overflow")
            self._filename = data.split(b"\x00")[0].decode("utf-8", "replace")
            return
        # Pin / extension mode commands (NACK a mode the pin does not allow).
        if cmd in _MODE_CMD_PIN:
            pin = _MODE_CMD_PIN[cmd]
            value = data[0] if data else 0
            if value > 4 or not (self._pin_mask(pin) & (1 << value)):
                raise OSError(3, "NACK mode")
            setattr(self, _PIN_MODE_ATTR[pin], value)
            return
        if cmd in (protocol.MICROSDEXP_CMD_PA5_CONTROL, protocol.MICROSDEXP_CMD_PA6_CONTROL,
                   protocol.MICROSDEXP_CMD_PA7_CONTROL, protocol.MICROSDEXP_CMD_PA0_CONTROL,
                   protocol.MICROSDEXP_CMD_PA1_CONTROL, protocol.MICROSDEXP_CMD_PA4_CONTROL):
            mode = {protocol.MICROSDEXP_CMD_PA5_CONTROL: getattr(self, "_pa5_mode", 0),
                    protocol.MICROSDEXP_CMD_PA6_CONTROL: getattr(self, "_pa6_mode", 0),
                    protocol.MICROSDEXP_CMD_PA7_CONTROL: getattr(self, "_pa7_mode", 0),
                    protocol.MICROSDEXP_CMD_PA0_CONTROL: getattr(self, "_pa0_mode", 0),
                    protocol.MICROSDEXP_CMD_PA1_CONTROL: getattr(self, "_pa1_mode", 0),
                    protocol.MICROSDEXP_CMD_PA4_CONTROL: getattr(self, "_pa4_mode", 0)}[cmd]
            if mode >= 2:
                raise OSError(3, "NACK control in input mode")
            self.control_values[cmd] = data[0] if data else 0
            return
        if cmd == protocol.MICROSDEXP_CMD_I2C_SET_ADDR:
            if not data or data[0] not in (0x6A, 0x6B, 0x6C, 0x6D, 0x6E, 0x6F):
                raise OSError(3, "NACK addr")
            self.device_address = data[0]
            return
        if cmd == protocol.MICROSDEXP_CMD_SAVEEEPROM:
            # STOP-only: latch that the current config has been committed.
            self._eeprom_saved = True
            return
        if cmd == protocol.MICROSDEXP_CMD_OPEN_WRITE:
            path = data.split(b"\x00")[0].decode("utf-8", "replace")
            self._files[self._norm(path)] = bytearray()
            self._open_path = self._norm(path)
            self._open_mode = "w"
            self._cursor = 0
            self._read_primed = False
            self._rw_written = 0
            self._state = protocol.MICROSDEXP_ST_BUSY_SD
            self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_OPEN_READ:
            path = data.split(b"\x00")[0].decode("utf-8", "replace")
            n = self._norm(path)
            if n not in self._files:
                self._state = protocol.MICROSDEXP_ST_ERROR
                self._bump(0)
                self._error = protocol.MICROSDEXP_ERR_OPEN
                return
            self._open_path = n
            self._open_mode = "r"
            self._cursor = 0
            self._read_primed = False
            self._state = protocol.MICROSDEXP_ST_COMPLETE
            self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_OPEN_RDWR:
            path = data.split(b"\x00")[0].decode("utf-8", "replace")
            n = self._norm(path)
            f = self._files.setdefault(n, bytearray())
            if self._saved_valid and self._saved_path == n:
                self._cursor = min(self._saved_cursor, len(f))
            else:
                self._cursor = 0
            self._open_path = n
            self._open_mode = "rw"
            self._read_primed = False
            self._rw_written = 0
            self._state = protocol.MICROSDEXP_ST_COMPLETE
            self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_WRITE:
            if self._open_mode not in ("w", "rw") or self._open_path is None:
                raise OSError(3, "NACK data")
            f = self._files[self._open_path]
            if len(data) > 128:
                raise OSError(3, "NACK data")
            if self._cursor > len(f):
                raise OSError(3, "NACK write past EOF")
            end = self._cursor + len(data)
            if end > len(f):
                f.extend(bytes(end - len(f)))
            f[self._cursor:end] = data
            self._cursor = end
            # Surface progress via STATUS.result so sync() can complete.
            self._rw_written += len(data)
            self._pending_result = self._rw_written
            self._committed = self._pending_result
            return
        if cmd == protocol.MICROSDEXP_CMD_READ:
            # STOP variant primes the read stream (no payload).
            if (self._open_mode in ("r", "rw", "readfile")
                    and self._open_path is not None):
                self._read_primed = True
                f = self._files.get(self._open_path, bytearray())
                self._state = (protocol.MICROSDEXP_ST_TX_READY
                               if self._cursor < len(f)
                               else protocol.MICROSDEXP_ST_COMPLETE)
            return
        if cmd == protocol.MICROSDEXP_CMD_SEEK:
            if len(data) != 9:
                self._state = protocol.MICROSDEXP_ST_ERROR
                self._bump(0)
                self._error = protocol.MICROSDEXP_ERR_INVALID
                return
            offset = int.from_bytes(data[:8], "little")
            origin = data[8]
            if origin != 0:
                self._state = protocol.MICROSDEXP_ST_ERROR
                self._bump(0)
                self._error = protocol.MICROSDEXP_ERR_INVALID
                return
            if self._open_path is None or self._open_mode not in ("w", "r", "rw"):
                self._state = protocol.MICROSDEXP_ST_ERROR
                self._bump(0)
                self._error = protocol.MICROSDEXP_ERR_NO_FILE
                return
            f = self._files.get(self._open_path, bytearray())
            if (self._read_primed and self._cursor < len(f)):
                self._state = protocol.MICROSDEXP_ST_ERROR
                self._bump(0)
                self._error = protocol.MICROSDEXP_ERR_INVALID
                return
            size = len(f)
            if self._open_mode != "r" and offset > size:
                self._state = protocol.MICROSDEXP_ST_ERROR
                self._bump(0)
                self._error = protocol.MICROSDEXP_ERR_INVALID
                return
            self._cursor = offset
            self._read_primed = False
            self._state = protocol.MICROSDEXP_ST_COMPLETE
            self._bump()
            return
        if cmd == protocol.MICROSDEXP_CMD_FILE_SIZE64:
            path = data.split(b"\x00")[0].decode("utf-8", "replace")
            self._size64_path = self._norm(path)
            self._state = protocol.MICROSDEXP_ST_IDLE
            self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_CLOSE_FLUSH:
            if self._open_mode in ("w", "r", "rw") and self._open_path is not None:
                self._saved_path = self._open_path
                self._saved_cursor = self._cursor
                self._saved_valid = True
                self._pending_result = len(self._files[self._open_path])
                self._committed = self._pending_result
            self._open_path = None
            self._open_mode = None
            self._read_primed = False
            self._state = protocol.MICROSDEXP_ST_IDLE
            self._bump(self._pending_result)
            return
        if cmd == protocol.MICROSDEXP_CMD_APPEND_FILE:
            p = self._norm(self._filename)
            self._files.setdefault(p, bytearray())
            self._files[p].extend(data)
            self._pending_result = len(self._files[p])
            self._bump(self._pending_result)
            return
        if cmd in (
            protocol.MICROSDEXP_CMD_FILE_SIZE,
            protocol.MICROSDEXP_CMD_FILE_EXISTS,
            protocol.MICROSDEXP_CMD_IS_DIRECTORY,
            protocol.MICROSDEXP_CMD_LIST_DIR,
            protocol.MICROSDEXP_CMD_MAKE_DIR,
            protocol.MICROSDEXP_CMD_REMOVE_DIR,
            protocol.MICROSDEXP_CMD_REMOVE_FILE,
        ):
            p = self._norm(self._filename)
            if cmd == protocol.MICROSDEXP_CMD_FILE_SIZE:
                self._bump(len(self._files.get(p, bytearray())))
            elif cmd == protocol.MICROSDEXP_CMD_IS_DIRECTORY:
                self._bump(1 if (p == "" or ("/" + p) in self._dirs) else 0)
                self._state = protocol.MICROSDEXP_ST_IDLE
            elif cmd == protocol.MICROSDEXP_CMD_FILE_EXISTS:
                self._bump(1 if p in self._files or ("/" + p) in self._dirs else 0)
                if p not in self._files and self._filename != "/":
                    # keep result sticky, state idle
                    self._state = protocol.MICROSDEXP_ST_IDLE
            elif cmd == protocol.MICROSDEXP_CMD_MAKE_DIR:
                if p and p not in self._files:
                    self._dirs.add("/" + p)
                self._bump(0)
            elif cmd == protocol.MICROSDEXP_CMD_REMOVE_FILE:
                self._files.pop(p, None)
                self._bump(0)
            elif cmd == protocol.MICROSDEXP_CMD_REMOVE_DIR:
                self._dirs.discard("/" + p)
                self._bump(0)
            elif cmd == protocol.MICROSDEXP_CMD_LIST_DIR:
                self._list_payload = self._build_list()
                self._list_pos = 0
                self._open_mode = "list"
                self._open_path = p
                self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_WRITE_FILE:
            p = self._norm(self._filename)
            self._files[p] = bytearray(data)
            self._pending_result = len(data)
            self._bump(len(data))
            return
        if cmd == protocol.MICROSDEXP_CMD_APPEND_FILE:
            p = self._norm(self._filename)
            self._files.setdefault(p, bytearray())
            self._files[p].extend(data)
            self._pending_result = len(self._files[p])
            self._bump(self._pending_result)
            return
        if cmd == protocol.MICROSDEXP_CMD_READ_FILE:
            p = self._norm(self._filename)
            if p not in self._files:
                self._state = protocol.MICROSDEXP_ST_ERROR
                self._bump(0)
                return
            self._open_path = p
            self._open_mode = "readfile"
            self._cursor = 0
            self._read_primed = True
            self._state = protocol.MICROSDEXP_ST_TX_READY
            self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_FORMAT:
            if data and data[0] > 2:
                raise OSError(3, "NACK format mode")
            self._format_modes.append(data[0] if data else 0)
            self._files = {}
            self._saved_path = None
            self._saved_cursor = 0
            self._saved_valid = False
            self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_CLOCK:
            # Same byte as the legacy MICROSDEXP_CMD_CLOCK_SET name.
            if len(data) != 6:
                raise OSError(3, "NACK clock len")
            _year, month, day, hour, minute, second = data
            if not (1 <= month <= 12 and 1 <= day <= 31 and hour <= 23
                    and minute <= 59 and second <= 59):
                raise OSError(3, "NACK clock range")
            self._clock = bytes(data)
            self._bump(0)
            return
        if cmd == protocol.MICROSDEXP_CMD_REBOOT:
            self._bump(0)
            return
        if cmd in (protocol.MICROSDEXP_CMD_BITBANG_CLEAR, protocol.MICROSDEXP_CMD_BITBANG_SET_MODE,
                   protocol.MICROSDEXP_CMD_BITBANG_BUFFER, protocol.MICROSDEXP_CMD_BITBANG_EXECUTE):
            if cmd == protocol.MICROSDEXP_CMD_BITBANG_SET_MODE:
                if not data or data[0] not in (2, 3, 5):
                    raise OSError(3, "NACK bitbang pin")
                self._bb_pin = data[0]
                return
            if cmd == protocol.MICROSDEXP_CMD_BITBANG_BUFFER:
                # [offLSB, offMSB, len, ...] — require exact shape
                if len(data) < 3 or len(data) != 3 + data[2]:
                    raise OSError(3, "NACK bitbang buffer")
                off = data[0] | (data[1] << 8)
                for i in range(data[2]):
                    if off + i < protocol.BITBANG_WORKSPACE_SIZE:
                        self._bb_ws[off + i] = data[3 + i]
                end = min(protocol.BITBANG_WORKSPACE_SIZE, off + data[2])
                if end > self._bb_len:
                    self._bb_len = end
                return
            if cmd == protocol.MICROSDEXP_CMD_BITBANG_EXECUTE:
                if not data:
                    raise OSError(3, "NACK bitbang profile")
                self._bb_profile = data[0]
                return
            # CLEAR: zero the workspace, drop the buffered-length mark
            self._bb_ws = bytearray(protocol.BITBANG_WORKSPACE_SIZE)
            self._bb_len = 0
            return
        raise OSError(3, "unknown cmd 0x%02x" % cmd)

    def _build_list(self):
        out = bytearray()
        names = sorted(self._files.values(), key=lambda b: bytes(b).hex())
        # Re-emit per file name (stable order)
        for name in sorted(self._files):
            out.append(0x46)  # 'F'
            out.extend(name.encode("utf-8"))
            out.append(0x00)
            sz = len(self._files[name])
            out.extend(bytes([sz & 0xFF, (sz >> 8) & 0xFF, (sz >> 16) & 0xFF, (sz >> 24) & 0xFF]))
        out.append(protocol.LIST_END)
        return bytes(out)

    # ---- reads (repeated START) ----
    def write_then_readinto(self, out_buffer, in_buffer, out_start=0, out_end=None, in_start=0, in_end=None):
        self.transactions += 1
        if out_end is None:
            out_end = len(out_buffer)
        if in_end is None:
            in_end = len(in_buffer)
        cmd = out_buffer[out_start] if out_end - out_start >= 1 else None
        want = in_end - in_start
        if cmd in self.nack_read_cmds:
            self.nack_read_cmds.remove(cmd)
            raise OSError(3, "NACK injected (read)")

        if cmd == protocol.MICROSDEXP_CMD_STATUS:
            data = self._status_bytes()
        elif cmd == protocol.MICROSDEXP_CMD_CLOCK:
            data = self._clock  # mock returns the last value written
        elif cmd == protocol.MICROSDEXP_CMD_VERSION:
            data = self._version
        elif cmd == protocol.MICROSDEXP_CMD_MODULE_CLOCK:
            data = self._module_clock.to_bytes(4, "little")
        elif cmd == protocol.MICROSDEXP_CMD_PIN_MODE_READ:
            data = bytes(
                (getattr(self, name, 0xFF) & 0xFF)
                for name in ("_pa5_mode", "_pa6_mode", "_pa7_mode",
                             "_pa0_mode", "_pa1_mode", "_pa4_mode")
            )
        elif cmd == protocol.MICROSDEXP_CMD_VOLUME_NAME:
            data = (self._volume_name + bytes(16))[:16]
        elif cmd == protocol.MICROSDEXP_CMD_TEMP_READ:
            data = bytes([0x10, 0x01])  # 0x0110 = 272 raw
        elif cmd == protocol.MICROSDEXP_CMD_ADC_READ_PA4:
            data = bytes([0x78, 0x56, 0x00])  # deterministic 0x5678
        elif cmd == protocol.MICROSDEXP_CMD_ADC_READ_PA5:
            data = bytes([0x34, 0x12, 0x00])
        elif cmd == protocol.MICROSDEXP_CMD_ADC_READ_PA7:
            data = b"\xff"
        elif cmd == protocol.MICROSDEXP_CMD_CARD_PRESENT:
            data = b"\x00" if not getattr(self, "_card_present", True) else b"\x01"
        elif cmd == protocol.MICROSDEXP_CMD_PIN_STATE_READ:
            data = b"\x00"
        elif cmd == protocol.MICROSDEXP_CMD_CAPABILITIES:
            if self._caps_frame is None:
                raise OSError(3, "NACK (no capability frame)")
            data = bytes(self._caps_frame)
        elif cmd == protocol.MICROSDEXP_CMD_TELL:
            if (self._open_path is not None
                    and self._open_mode in ("w", "r", "rw")):
                cur = self._cursor
            elif self._saved_valid:
                cur = self._saved_cursor
            else:
                cur = 0
            data = cur.to_bytes(8, "little")
        elif cmd == protocol.MICROSDEXP_CMD_FILE_SIZE64:
            p = self._norm(self._size64_path)
            data = len(self._files.get(p, bytearray())).to_bytes(8, "little")
        elif cmd == protocol.MICROSDEXP_CMD_CARD_INFO:
            data = bytes(
                [
                    1,  # mounted
                    32,  # FAT32 filesystem type value
                    2,  # sdhc
                    0,
                ]
            ) + (8388608).to_bytes(4, "little") + (1048576).to_bytes(4, "little") + (4096).to_bytes(2, "little") + (0).to_bytes(2, "little") + (2097152).to_bytes(4, "little") + (5000000).to_bytes(4, "little")
        elif cmd == protocol.MICROSDEXP_CMD_READ:
            if self._open_mode == "list":
                data = self._list_payload[self._list_pos : self._list_pos + want]
                self._list_pos += len(data)
                if self._list_pos >= len(self._list_payload):
                    self._open_mode = None
            elif (self._open_mode in ("r", "rw", "readfile")
                    and self._open_path is not None and self._read_primed):
                f = self._files[self._open_path]
                remaining = len(f) - self._cursor
                take = min(want, max(0, remaining))
                if self._short_read:
                    take = max(0, take - self._short_read)
                    self._short_read = 0
                data = bytes(f[self._cursor : self._cursor + take])
                self._cursor += len(data)
                if self._cursor >= len(f):
                    self._state = protocol.MICROSDEXP_ST_COMPLETE
                else:
                    self._state = protocol.MICROSDEXP_ST_TX_READY
            else:
                data = b""
        else:
            raise OSError(3, "unknown read cmd 0x%02x" % (cmd or 0))

        n = min(len(data), want)
        in_buffer[in_start : in_start + n] = data[:n]
        in_buffer[in_start + n : in_end] = bytes(in_end - in_start - n)




