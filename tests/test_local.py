# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""Desktop tests (no hardware). Run: python tests/test_local.py"""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mock_module import MockI2CDevice
from i2c_microsd_module import (
    I2CmicroSD,
    I2CSDBlockDev,
    I2CmicroSDVfs,
    MicroSDExpError,
    AsyncOp,
    ASYNC_BUSY,
    ASYNC_IOERR,
    config,
    protocol,
)


FIRMWARE_BANNER = (
    "v1.0.0\n"
    "I2C microSD Expansion\n"
    "Copyright (C) 2026 syntax1269@gmail.com"
)


def crc_update(crc, data):
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (0xEDB88320 ^ (crc >> 1)) if (crc & 1) else (crc >> 1)
    return crc


def make_microSDexp():
    return I2CmicroSD(MockI2CDevice(), scl_hz=400000)


def caps_crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def build_caps_frame(pin_count=6, scheme=1,
                     masks=(0x1F, 0x0F, 0x0F, 0x00, 0x00, 0x00),
                     storage_mode=0, features_a=0, features_b=0):
    frame = bytearray(32)
    frame[0] = 2
    frame[1] = 1
    frame[4:8] = features_a.to_bytes(4, "little")
    frame[8:12] = features_b.to_bytes(4, "little")
    frame[12] = 259 & 0xFF
    frame[13] = 259 >> 8
    frame[14] = 128
    frame[16] = 128
    frame[18] = pin_count
    frame[19] = 0
    frame[20] = 1
    frame[21] = storage_mode
    frame[22] = 255
    frame[23] = scheme
    frame[24:30] = bytes(masks)
    crc = caps_crc16(frame[:30])
    frame[30] = crc & 0xFF
    frame[31] = (crc >> 8) & 0xFF
    return bytes(frame)


SIX_PIN_MASKS = (0x1F, 0x1D, 0x1D, 0x0D, 0x0F, 0x1F)


def test_begin():
    b = make_microSDexp()
    assert b.begin(), f"begin failed, last_error={b.last_error}"
    st = b.read_status()
    assert st.rev == 2
    assert b.version() == FIRMWARE_BANNER
    assert b.version() == b.firmware_banner()
    info = b.card_info()
    assert info.mounted == 1
    assert info.sector_count == 8388608
    print("test_begin PASS")


def _make_decoy(rev, banner=None):
    """A device at 0x6A, with the real module at 0x6E."""
    dev = MockI2CDevice()
    dev.device_address = 0x6A  # stale bound address
    inner = dev.write_then_readinto

    def routed(out_buffer, in_buffer, out_start=0, out_end=None,
               in_start=0, in_end=None):
        end = len(out_buffer) if out_end is None else out_end
        stop = len(in_buffer) if in_end is None else in_end
        cmd = bytes(out_buffer[out_start:end])[:1]
        if dev.device_address == 0x6A:
            if cmd == bytes([protocol.MICROSDEXP_CMD_STATUS]):
                for i in range(in_start, stop):
                    in_buffer[i] = 0
                in_buffer[in_start] = rev
                in_buffer[in_start + 1] = 5
                return stop - in_start
            if cmd == bytes([protocol.MICROSDEXP_CMD_VERSION]) and banner is not None:
                data = banner + b"\x00"
                for i in range(in_start, stop):
                    in_buffer[i] = 0
                for i, value in enumerate(data[:stop - in_start]):
                    in_buffer[in_start + i] = value
                return min(len(data), stop - in_start)
            return 0
        if dev.device_address != 0x6E:
            return 0  # nothing else on the bus answers
        return inner(out_buffer, in_buffer, out_start, out_end, in_start, in_end)

    dev.write_then_readinto = routed
    return dev


def _bind_decoy(b, dev):
    real_set = b.set_address

    def route_set(addr):
        dev.device_address = addr
        real_set(addr)

    b.set_address = route_set


def test_begin_rejects_bad_banner():
    """Rev 2 alone is not enough; the banner must name the product."""
    dev = _make_decoy(2, b"v9.9.9\nSome other device")
    b = I2CmicroSD(dev, scl_hz=400000, address=0x6A)
    _bind_decoy(b, dev)
    assert b.begin(), f"begin failed, last_error={b.last_error}"
    assert b._device_address == 0x6E, hex(b._device_address)
    print("test_begin_rejects_bad_banner PASS")


def test_begin_rejects_decoy():
    """A twelve-byte answer at 0x6A must not be adopted."""
    dev = _make_decoy(1)
    b = I2CmicroSD(dev, scl_hz=400000, address=0x6A)
    _bind_decoy(b, dev)
    assert b.begin(), f"begin failed, last_error={b.last_error}"
    assert b._device_address == 0x6E, hex(b._device_address)
    assert b.firmware_banner().startswith("v1.0.0")
    print("test_begin_rejects_decoy PASS")


def test_adc_requests_two_bytes():
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    sizes = []
    inner = dev.write_then_readinto

    def recorded(out_buffer, in_buffer, out_start=0, out_end=None,
                 in_start=0, in_end=None):
        end = len(out_buffer) if out_end is None else out_end
        if bytes(out_buffer[out_start:end])[:1] == bytes([protocol.MICROSDEXP_CMD_ADC_READ_PA5]):
            sizes.append((len(in_buffer) if in_end is None else in_end) - in_start)
        return inner(out_buffer, in_buffer, out_start, out_end, in_start, in_end)

    dev.write_then_readinto = recorded
    b.adc_pa5()
    assert sizes == [2], sizes
    print("test_adc_requests_two_bytes PASS")


def test_write_on_read_handle_is_rejected():
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    w = b.open("RO.TXT", "w")
    w.write(b"abc")
    w.close()
    r = b.open("RO.TXT", "r")
    assert r.write(b"x") == 0
    assert b.last_error == MicroSDExpError.INVALID, b.last_error
    r.close()
    print("test_write_on_read_handle_is_rejected PASS")


def test_set_pin_mode_dedup_sets_ok():
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA5, 0)
    b._last_error = MicroSDExpError.TIMEOUT
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA5, 0)
    assert b.last_error == MicroSDExpError.OK, b.last_error
    print("test_set_pin_mode_dedup_sets_ok PASS")


def test_read_now_keeps_card_error():
    """A failed drain must not report OK."""
    b = make_microSDexp()
    assert b.begin()
    assert b.open_write("ERRNOW.TXT")
    assert b.write(b"ABCDEFGH") == 8
    assert b.close()
    assert b.open_read("ERRNOW.TXT")
    b._device.nack_read_cmds = [protocol.MICROSDEXP_CMD_READ]
    assert b.read_now(4) == b""
    assert b.last_error == MicroSDExpError.CARD_ERR
    print("test_read_now_keeps_card_error PASS")


def test_open_read_prime_nack_is_not_success():
    """open_read is lazy; a NACKed prime on the first read() is not success."""
    b = make_microSDexp()
    assert b.begin()
    assert b.open_write("PRIME.TXT")
    assert b.write(b"hello") == 5
    assert b.close()
    # open_read does not send READ or prime the stream.
    assert b.open_read("PRIME.TXT") is True
    assert b.last_error == MicroSDExpError.OK
    assert not b._read_started
    # The first read sends the STOP prime; NACK it once.
    b._device.nack_cmds = [protocol.MICROSDEXP_CMD_READ]
    assert b.read(4) == b""
    assert b.last_error == MicroSDExpError.NO_FILE
    assert not b.file_open and not b._read_started
    print("test_open_read_prime_nack_is_not_success PASS")


def test_pin_mode_retries_after_nack():
    """A NACKed mode change must not poison the dedup cache."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    pin = protocol.MICROSDEXP_PIN_PA6
    dev.nack_cmds = [protocol.MICROSDEXP_CMD_PA6_SET_MODE]
    assert b.set_pin_mode(pin, 1) is False
    # The retry must reach the bus, not short-circuit on the failed apply.
    assert b.set_pin_mode(pin, 1) is True
    assert dev._pa6_mode == 1
    assert b.pin_mode(pin) == 1
    print("test_pin_mode_retries_after_nack PASS")


def test_roundtrip_64k():
    b = make_microSDexp()
    assert b.begin()
    w = b.open("Example64K.BIN", "w")
    assert w is not None
    chunk = bytearray(64)
    for off in range(0, 65536, 64):
        for i in range(64):
            chunk[i] = ((off + i) * 7 + 3) & 0xFF
        assert w.write(chunk) == 64
    assert w.close()
    r = b.open("Example64K.BIN", "r")
    assert r is not None
    crc = 0xFFFFFFFF
    got = 0
    mism = 0
    while got < 65536:
        data = r.read(min(128, 65536 - got))
        if not data:
            break
        for i, byte in enumerate(data):
            if byte != (((got + i) * 7 + 3) & 0xFF):
                mism += 1
        crc = crc_update(crc, data)
        got += len(data)
    r.close()
    hashv = crc ^ 0xFFFFFFFF
    assert got == 65536 and mism == 0 and hashv == 0xD660AF09, (
        f"got={got} mism={mism} hash={hashv:08X}"
    )
    print("test_roundtrip_64k PASS (D660AF09)")


def test_append_and_queries():
    b = make_microSDexp()
    assert b.begin()
    w = b.open("NANO.TXT", "w")
    assert w is not None
    w.write(b"HELLO-WORLD")
    w.close()
    a = b.open("NANO.TXT", "a")
    assert a is not None
    a.write(b"!")
    a.close()
    assert b.file_size("NANO.TXT") == 12, b.file_size("NANO.TXT")
    assert b.exists("NANO.TXT")
    assert b.is_directory("/")
    entries = b.list_dir("/")
    assert any(e.name == "NANO.TXT" for e in entries), entries
    print("test_append_and_queries PASS")


def test_non_ascii_path_roundtrip():
    """Protocol 9.1: bytes pass through untouched; non-ASCII names are UTF-8.

    A name created through MicroPython, Arduino or a C port must therefore
    open, size, list and remove here instead of failing locally with INVALID.
    """
    b = make_microSDexp()
    assert b.begin()
    name = "di\u00e1-with-acute.txt"
    payload = b"utf-8 name\n"
    assert b.valid_path(name)

    w = b.open(name, "w")
    assert w is not None, f"open(w) rejected the path, last_error={b.last_error}"
    assert w.write(payload) == len(payload)
    assert w.close()
    assert b.exists(name), f"exists failed, last_error={b.last_error}"
    assert b.file_size(name) == len(payload)

    r = b.open(name, "r")
    assert r is not None, f"open(r) failed, last_error={b.last_error}"
    assert r.read(len(payload)) == payload
    r.close()

    entries = b.list_dir("/")
    assert [(e.name, e.size) for e in entries] == [(name, len(payload))], entries

    assert b.remove(name)
    assert not b.exists(name)
    assert b.last_error == MicroSDExpError.OK

    # max_path counts encoded bytes, not characters: 200 x 'e-acute' is 400 B.
    # valid_path() must reject what the senders reject, on the same measure.
    assert not b.valid_path("/" + "\u00e9" * 200)
    assert b.last_error == MicroSDExpError.INVALID
    assert not b.exists("/" + "\u00e9" * 200)
    assert b.last_error == MicroSDExpError.INVALID
    print("test_non_ascii_path_roundtrip PASS")


def test_shared_path_semantics():
    """Path bytes reach the bus unchanged; bad paths never reach it."""
    class _RecordingDevice(MockI2CDevice):
        def __init__(self):
            super().__init__()
            self.sent = []

        def write(self, payload, start=0, end=None):
            if end is None:
                end = len(payload)
            self.sent.append(bytes(payload[start:end]))
            return super().write(payload, start=start, end=end)

    dev = _RecordingDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()

    def last_filename_frame(path):
        return bytes([protocol.MICROSDEXP_CMD_FILENAME]) + path.encode("utf-8") + b"\x00"

    for bad in ("", "/" + "a" * 259):
        before = len(dev.sent)
        assert b.exists(bad) is False
        assert b.last_error == MicroSDExpError.INVALID
        assert len(dev.sent) == before, (bad[:8], dev.sent[before:])

    paths = (
        "/DIR/Sub/",
        "DIR\\SUB\\FILE.TXT",
        "/" + "a" * 258,
        "MixedCase-Long-File.Txt",
        "./A.TXT",
        "../B.TXT",
        "/",
    )
    for path in paths:
        before = len(dev.sent)
        b.exists(path)
        frame = last_filename_frame(path)
        assert frame in dev.sent[before:], (path, dev.sent[before:])
    print("test_shared_path_semantics PASS")


def test_capability_malformed_and_reserved():
    """Bad frames fall back to baseline; reserved bits never enable features."""
    # Short frame and bad CRC are discarded.
    for frame in (
        build_caps_frame(6, 1, SIX_PIN_MASKS)[:20],
        bytes(bytearray(build_caps_frame(6, 1, SIX_PIN_MASKS)[:30])
              + bytearray(b"\x00\x00")),
    ):
        dev = MockI2CDevice()
        dev._caps_frame = frame
        b = I2CmicroSD(dev, scl_hz=400000)
        assert b.begin()
        assert b.capabilities() is None
        assert b.pin_supports_mode(protocol.MICROSDEXP_PIN_PA6, 4)

    # Reserved bitmap bits and high pin-mask bits do not change known bits.
    dev = MockI2CDevice()
    reserved_frame = build_caps_frame(
        6, 1, tuple(0x80 | m for m in SIX_PIN_MASKS),
        features_a=1 << 31, features_b=1 << 31)
    dev._caps_frame = reserved_frame
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    caps = b.capabilities()
    assert caps is not None
    assert caps.pin_valid_modes == SIX_PIN_MASKS, caps.pin_valid_modes
    assert not caps.features_a & (1 << 2)
    assert not caps.features_b & (1 << 4)
    assert not b.pin_supports_mode(protocol.MICROSDEXP_PIN_PA6, 1)

    # Non-zero masks win over pin count; any scheme byte normalizes to 1.
    edge_masks = (0x1F, 0x1D, 0x0F, 0x07, 0x03, 0x01)
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(2, 7, edge_masks)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    edge_caps = b.capabilities()
    assert edge_caps is not None
    assert edge_caps.pin_name_scheme == 1
    assert edge_caps.pin_valid_modes == edge_masks

    # Absent optional bit refuses raw access locally, with no bus write.
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(
        6, 1, SIX_PIN_MASKS, storage_mode=0, features_a=0)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    before = dev.transactions
    assert b.raw_read_sector(0) is None
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert dev.transactions == before

    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(
        6, 1, SIX_PIN_MASKS, storage_mode=1, features_a=0)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    before = dev.transactions
    assert b.raw_read_sector(0) is None
    assert b.last_error == MicroSDExpError.UNSUPPORTED
    assert dev.transactions == before
    print("test_capability_malformed_and_reserved PASS")


def test_pins_and_bitbang():
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()

    # Pin control: mode 0 = digital output, then a level write.
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, 0)
    assert b.write_pin(protocol.MICROSDEXP_PIN_PA6, 1)
    assert dev._pa6_mode == 0
    assert not b.set_pin_mode(99, 0) and b.last_error == MicroSDExpError.INVALID

    # NeoPixel frame: 4 px, one GRB triplet per pixel.
    frame = bytes([0, 40, 0] * 4)
    assert b.show_neopixels(protocol.MICROSDEXP_PIN_PA5, frame)
    assert dev._bb_pin == protocol.MICROSDEXP_PIN_PA5
    assert dev._bb_profile == protocol.MICROSDEXP_BITBANG_PROFILE_NEOPIXEL
    assert bytes(dev._bb_ws[:12]) == frame and dev._bb_len == 12

    # 85 px = 255 B is the frame limit and splits into 120/120/15 writes.
    big = bytes((i * 5 + 1) & 0xFF for i in range(85 * 3))
    assert b.show_neopixels(protocol.MICROSDEXP_PIN_PA7, big)
    assert bytes(dev._bb_ws[: len(big)]) == big and dev._bb_len == 255

    # 86 px would need 258 B: rejected before any bus traffic.
    assert not b.show_neopixels(protocol.MICROSDEXP_PIN_PA5, bytes(86 * 3))
    assert b.last_error == MicroSDExpError.INVALID

    # Script profile: SET_HIGH, DELAY_MS 200, SET_LOW, DELAY_MS 200, LOOP 5.
    script = bytes([0x01, 0x04, 200, 0x02, 0x04, 200, 0x05, 0x00, 5])
    b.bitbang_clear()
    assert dev._bb_len == 0
    assert b.bitbang_buffer(0, script)
    assert b.bitbang_execute(protocol.MICROSDEXP_BITBANG_PROFILE_SCRIPT)
    assert bytes(dev._bb_ws[: len(script)]) == script
    assert dev._bb_profile == protocol.MICROSDEXP_BITBANG_PROFILE_SCRIPT

    assert not b.bitbang_set_mode(7) and b.last_error == MicroSDExpError.INVALID
    print("test_pins_and_bitbang PASS")


def test_save_pin_mode_on_command_only():
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    dev = b._device
    assert dev._eeprom_saved is False
    # save before anything else is a no-op on state, still no auto-persist:
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, 0)
    assert dev._eeprom_saved is False  # setting a mode never writes EEPROM
    assert b.save_pin_mode()             # explicit -> save is recorded
    assert dev._eeprom_saved is True
    # idempotent: saving again after more churn is still just the command.
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA7, 1)
    assert b.save_pin_mode()
    assert dev._eeprom_saved is True
    print("test_save_pin_mode_on_command_only PASS")


def test_done_before_aborts_on_status_failure():
    """A failed STATUS pre-read must abort, never baseline on 0."""
    b = make_microSDexp()
    assert b.begin()
    sent = []
    real_write = b._write

    def spy(cmd, *args, **kwargs):
        sent.append(bytes(cmd))
        return real_write(cmd, *args, **kwargs)

    b._write = spy
    b.read_status = lambda: None      # transient pre-read failure
    assert b._op_done_before() is None
    before = len(sent)
    assert b.list_dir("/") == []
    # The visible symptom of the old defect: a legacy op claimed success.
    assert b._legacy_op(protocol.MICROSDEXP_CMD_OPEN_READ, "/x") == (102, 0)
    # Nothing was submitted with a guessed baseline, so a later nonzero op_done
    # cannot be mistaken for this operation's completion.
    assert len(sent) == before
    print("test_done_before_aborts_on_status_failure PASS")


def test_timeout_scaling():
    b = I2CmicroSD(MockI2CDevice(), scl_hz=100000)
    assert b.scale_timeout(15000) == 15000
    b_low = I2CmicroSD(MockI2CDevice(), scl_hz=25000)
    assert b_low.scale_timeout(15000) == 60000  # 15s * 100k/25k = 60s (also >=2x)
    b_fast = I2CmicroSD(MockI2CDevice(), scl_hz=1000000)
    assert b_fast.scale_timeout(15000) == 15000
    print("test_timeout_scaling PASS")


class _BusWithFrequency:
    """Minimal stand-in for the busio.I2C ``frequency`` property."""

    def __init__(self, hz):
        self.frequency = hz


def test_scl_hz_follows_bus():
    # No scl_hz: the timeout clock follows the bus, so changing the bus
    # frequency at runtime cannot leave a stale per-module value behind.
    dev = MockI2CDevice()
    dev._i2c = _BusWithFrequency(100000)
    b = I2CmicroSD(dev)
    assert b.scl_hz == 100000
    assert b.scale_timeout(15000) == 15000
    dev._i2c.frequency = 25000
    assert b.scl_hz == 25000
    assert b.scale_timeout(15000) == 60000
    # An explicit override is still honoured (hosts whose bus cannot report).
    assert I2CmicroSD(dev, scl_hz=400000).scl_hz == 400000
    print("test_scl_hz_follows_bus PASS")


def test_read_eof():
    b = make_microSDexp()
    assert b.begin()
    w = b.open("small.bin", "w")
    w.write(b"abc")
    w.close()
    r = b.open("small.bin", "r")
    data = r.read(10)
    assert data == b"abc", data
    r.close()
    print("test_read_eof PASS")



def test_bitbang_workspace_bounds():
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    # The whole 256 B workspace is addressable.
    assert b.bitbang_buffer(0, bytes(protocol.BITBANG_WORKSPACE_SIZE))
    before = b._device._bb_len
    # Anything leaving it must fail locally, with no bus traffic.
    for offset, count in ((200, 100), (256, 1), (0xFFFF, 1), (-1, 1)):
        assert not b.bitbang_buffer(offset, bytes(count))
        assert b.last_error == MicroSDExpError.INVALID
        assert b._device._bb_len == before
    print("test_bitbang_workspace_bounds PASS")


def test_sticky_error():
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    assert b.sticky_error == MicroSDExpError.OK
    assert not b.bitbang_set_mode(7)          # INVALID, no bus traffic
    assert b.last_error == MicroSDExpError.INVALID
    assert b.version()                        # a later, successful call
    assert b.last_error == MicroSDExpError.OK
    assert b.sticky_error == MicroSDExpError.INVALID
    b.clear_error()
    assert b.sticky_error == MicroSDExpError.OK
    assert b.last_error == MicroSDExpError.OK
    print("test_sticky_error PASS")


def test_failed_open_does_not_leave_phantom_file():
    """poll_op() must undo the optimistic _file_open when OPEN fails."""
    from i2c_microsd_module.module import OP_OPEN_WRITE, OP_OPEN_READ

    class DoneWithError:
        def __init__(self, done, err):
            self.op_done, self.error, self.result = done, err, 0

    for kind in (OP_OPEN_WRITE, OP_OPEN_READ):
        b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
        assert b.begin()
        op = AsyncOp()
        op.done_before = b.read_status().op_done
        op.kind = kind
        b._async_pending = True
        b._file_open = True  # what the submit path sets optimistically
        b._read_started = False

        writes = []
        b._write = lambda data: (writes.append(bytes(data)), True)[1]
        b.read_status = lambda: DoneWithError((op.done_before + 1) & 0xFF,
                                              protocol.MICROSDEXP_ERR_OPEN)

        rc = b.poll_op(op)
        assert rc == protocol.MICROSDEXP_ERR_OPEN
        assert not b.file_open, f"kind={kind}: phantom file left open"
        assert not b._read_started, f"kind={kind}: stream marked started"
        assert writes == [], f"kind={kind}: spurious command after failed OPEN"

    print("test_failed_open_does_not_leave_phantom_file PASS")


def test_begin_close_on_append_completes_immediately():
    """An append handle closes without a module op; the token polls OK."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    assert b.open_append("APPEND.TXT")
    op = AsyncOp()
    assert b.begin_close(op)
    assert b.last_error == MicroSDExpError.OK
    assert not b.file_open
    assert b.poll_op(op) == 0
    assert b.poll_op(op) == 0
    print("test_begin_close_on_append_completes_immediately PASS")


def test_async_abandonment_recovers():
    """Two busy polls, abandon, then reboot/begin must clear the op."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()

    class Busy:
        def __init__(self, done):
            self.op_done, self.error, self.result = done, 0, 0

    orig = b.read_status

    op = AsyncOp()
    assert b.begin_open_write("ABANDON.TXT", op)
    b.read_status = lambda: Busy(op.done_before)  # op never completes
    assert b.poll_op(op) == ASYNC_BUSY
    assert b.poll_op(op) == ASYNC_BUSY
    assert b._async_pending and b.file_open

    # Synchronous calls while an op is pending are rejected, not interleaved.
    assert b.write(b"x") == 0
    assert b.read(8) == b""
    assert not b.close()
    assert not b.sync()
    assert not b.format()
    assert not b.open_write("OTHER.TXT")
    assert b.last_error == MicroSDExpError.INVALID

    # reboot() wipes the module's RAM and must clear the abandoned op.
    b.reboot()
    assert not b._async_pending and not b.file_open
    b.read_status = orig
    op2 = AsyncOp()
    assert b.begin_open_write("AFTER.TXT", op2)

    # begin() (e.g. after a power cycle) also recovers without a reboot.
    b2 = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b2.begin()
    orig2 = b2.read_status
    op3 = AsyncOp()
    assert b2.begin_open_write("ABANDON2.TXT", op3)
    b2.read_status = lambda: Busy(op3.done_before)
    assert b2.poll_op(op3) == ASYNC_BUSY
    b2.read_status = orig2  # the bus answers again; the op is still pending
    assert b2.begin()
    assert not b2._async_pending and not b2.file_open

    print("test_async_abandonment_recovers PASS")


def test_single_handle_guardrails():
    """Mutating housekeeping rejects while a file is open; switch auto-closes."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    assert b.mkdir("DIR")

    w = b.open("B.TXT", "w")
    assert w.write(b"BBBB") == 4
    assert w.close()

    a = b.open("A.TXT", "w")
    assert a.write(b"PAYLOAD") == 7  # left open on purpose

    # Mutating housekeeping must not disturb the open file.
    assert not b.mkdir("D2")
    assert not b.rmdir("DIR")
    assert not b.remove("B.TXT")
    assert b.last_error == MicroSDExpError.INVALID
    # Metadata queries are refused locally while a writable stream is open.
    assert not b.exists("B.TXT")
    assert b.last_error == MicroSDExpError.INVALID

    # Switching to a read auto-closes A cleanly; A's bytes survive.
    r = b.open("B.TXT", "r")
    assert r.read(8) == b"BBBB"
    assert r.close()
    chk = b.open("A.TXT", "r")
    assert chk.read(16) == b"PAYLOAD"
    chk.close()
    ok, present = b.exists_checked("B.TXT")
    assert ok and present

    print("test_single_handle_guardrails PASS")


def test_zero_length_and_chunk_boundaries():
    """Zero-length calls are clean no-ops; boundary sizes round-trip at 64/16 B."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()

    assert b.write(b"") == 0 and b.last_error == MicroSDExpError.OK
    assert b.read(0) == b"" and b.last_error == MicroSDExpError.OK

    original = config.CHUNK_BYTES
    try:
        for chunk in (64, 16):  # full build and tiny-build chunk sizes
            config.CHUNK_BYTES = chunk
            for size in (1, 63, 64, 65, 255, 256):
                payload = bytes((i * 7 + 3) & 0xFF for i in range(size))
                w = b.open("BOUND.BIN", "w")
                assert w.write(payload) == size, (chunk, size)
                assert w.close()
                r = b.open("BOUND.BIN", "r")
                got = b""
                while len(got) < size:
                    part = r.read(min(64, size - len(got)))
                    if not part:
                        break
                    got += part
                assert got == payload, (chunk, size, len(got))
                r.close()
    finally:
        config.CHUNK_BYTES = original

    print("test_zero_length_and_chunk_boundaries PASS")


def test_chaotic_sequence():
    """500 seeded calls in random order: no exceptions, consistent error state.

    This is a host-side state-machine fuzz (the desktop mock has no hardware to
    flood). Every call must either succeed or report an error through
    last_error/last_ok; nothing may raise or leave the two out of sync.
    """
    random.seed(42)
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()

    original_op = config.OP_TIMEOUT_MS
    original_commit = config.COMMIT_TIMEOUT_MS
    config.OP_TIMEOUT_MS = 100       # keep chaotic waits short in a mock
    config.COMMIT_TIMEOUT_MS = 100
    payload = bytes((i * 7 + 3) & 0xFF for i in range(64))
    calls = [
        lambda: b.open_write("FUZZ.TXT"),
        lambda: b.write(payload),
        lambda: b.sync(),
        lambda: b.close(),
        lambda: b.open_read("FUZZ.TXT"),
        lambda: b.read(16),
        lambda: b.exists("FUZZ.TXT"),
        lambda: b.list_dir("/"),
        lambda: b.adc_pa5(),
        lambda: b.show_neopixels(protocol.MICROSDEXP_PIN_PA5, bytes(12), 4),
    ]
    try:
        for i in range(500):
            try:
                calls[random.randrange(len(calls))]()
            except (OSError, ValueError, IndexError, TypeError) as exc:
                raise AssertionError(f"iteration {i}: unexpected {exc!r}")
            assert b.last_ok == (b.last_error == MicroSDExpError.OK), i
            assert isinstance(b.file_open, bool) and b.file_open == b._file_open, i
    finally:
        config.OP_TIMEOUT_MS = original_op
        config.COMMIT_TIMEOUT_MS = original_commit

    # Iteration 501: a clean, valid round trip must still work completely.
    original = bytes((i * 11 + 5) & 0xFF for i in range(256))
    w = b.open("FUZZ_FINAL.BIN", "w")
    assert w is not None and w.write(original) == len(original)
    assert w.close()
    r = b.open("FUZZ_FINAL.BIN", "r")
    got = b""
    while len(got) < len(original):
        part = r.read(min(64, len(original) - len(got)))
        if not part:
            break
        got += part
    r.close()
    assert got == original, (len(got), len(original))
    expected_crc = crc_update(0xFFFFFFFF, original) ^ 0xFFFFFFFF
    actual_crc = crc_update(0xFFFFFFFF, got) ^ 0xFFFFFFFF
    assert actual_crc == expected_crc, (hex(actual_crc), hex(expected_crc))
    print("test_chaotic_sequence PASS")


def test_one_shot_file_helpers():
    """write_*/append_* commit and leave no open file behind."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()

    assert b.write_text("T.TXT", "hello")
    assert not b._file_open
    assert b.append_text("T.TXT", " more")
    assert not b._file_open
    assert b.write_file("B.BIN", bytes([1, 2, 3]))
    assert not b._file_open
    assert b.append_file("B.BIN", bytes([4, 5]))
    assert not b._file_open
    print("test_one_shot_file_helpers PASS")


def test_extra_user_pins():
    """PA0/PA1/PA4 are addressable through the generic pin API."""
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(6, 1, SIX_PIN_MASKS)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()

    # PA0: digital only.
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA0, 0)
    assert not b.set_pin_mode(protocol.MICROSDEXP_PIN_PA0, 1)  # no PWM
    assert b.write_pin(protocol.MICROSDEXP_PIN_PA0, 1)

    # PA1: digital + PWM. The duty byte must reach the wire unchanged.
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA1, 1)
    assert b.pwm_write(protocol.MICROSDEXP_PIN_PA1, 128)
    assert b._device.control_values[protocol.MICROSDEXP_CMD_PA1_CONTROL] == 128
    assert b.write_pin(protocol.MICROSDEXP_PIN_PA1, 200)
    assert b._device.control_values[protocol.MICROSDEXP_CMD_PA1_CONTROL] == 200

    # PA4: digital + PWM + ADC (AIN24).
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA4, 4)
    assert b.adc_pin(protocol.MICROSDEXP_PIN_PA4) == 0x5678

    # Legacy pin IDs still work; unsupported ADC IDs report the sentinel.
    assert b.adc_pa5() == 0x1234
    assert b.adc_pin(protocol.MICROSDEXP_PIN_PA1) == 0xFFFF
    assert b.last_error == MicroSDExpError.INVALID

    assert b.card_present() and b.last_ok
    b._device._card_present = False
    assert not b.card_present()
    assert b.last_error == MicroSDExpError.NO_CARD
    print("test_extra_user_pins PASS")


def test_module_clock():
    """0x1B returns a 4-byte LE Hz value; firmware_clock_hz is an alias."""
    b = make_microSDexp()
    assert b.begin()
    assert b.module_clock_hz() == 20000000
    assert b.firmware_clock_hz() == 20000000
    assert b.last_error == MicroSDExpError.OK

    # A short frame is a bad frame: 0 Hz + INVALID.
    orig = b._write_then_read
    def short(payload, n, out):
        if payload[0] == protocol.MICROSDEXP_CMD_MODULE_CLOCK:
            return 0
        return orig(payload, n, out)
    b._write_then_read = short
    assert b.module_clock_hz() == 0
    assert b.last_error == MicroSDExpError.INVALID
    print("test_module_clock PASS")


def test_clock():
    """0x0E writes/reads the 6-byte software RTC used for FAT timestamps."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()

    # Boot default from firmware: 2026-11-01 00:00:00.
    assert b.read_clock() == (2026, 11, 1, 0, 0, 0)
    assert b.last_error == MicroSDExpError.OK

    # Calendar year is sent as year-2000; read converts it back.
    assert b.set_clock(2026, 11, 22, 14, 30, 45)
    assert b.last_error == MicroSDExpError.OK
    assert dev._clock == bytes([26, 11, 22, 14, 30, 45])
    assert b.read_clock() == (2026, 11, 22, 14, 30, 45)

    # Legacy alias stays usable.
    assert b.set_clock_time(2027, 1, 2, 3, 4, 5)
    assert dev._clock == bytes([27, 1, 2, 3, 4, 5])
    assert b.read_clock() == (2027, 1, 2, 3, 4, 5)

    # Out-of-range input: INVALID, no bus traffic, stored value untouched.
    before = bytes(dev._clock)
    bad = (
        (1999, 1, 1, 0, 0, 0), (2256, 1, 1, 0, 0, 0),
        (2026, 0, 1, 0, 0, 0), (2026, 13, 1, 0, 0, 0),
        (2026, 1, 0, 0, 0, 0), (2026, 1, 32, 0, 0, 0),
        (2026, 1, 1, 24, 0, 0), (2026, 1, 1, 0, 60, 0),
        (2026, 1, 1, 0, 0, 60),
    )
    for args in bad:
        assert not b.set_clock(*args), args
        assert b.last_error == MicroSDExpError.INVALID, args
        assert bytes(dev._clock) == before, args

    # Short answer frame: None + INVALID.
    orig = b._write_then_read
    def short(payload, n, out):
        if payload[0] == protocol.MICROSDEXP_CMD_CLOCK:
            return 0
        return orig(payload, n, out)
    b._write_then_read = short
    assert b.read_clock() is None
    assert b.last_error == MicroSDExpError.INVALID
    print("test_clock PASS")


def test_diagnostics_clock_na():
    """A failed RTC read shows n/a without shifting the other diagnostics rows."""
    b = make_microSDexp()
    assert b.begin()
    orig = b._write_then_read
    def no_clock(payload, n, out):
        if payload[0] == protocol.MICROSDEXP_CMD_CLOCK:
            return 0
        return orig(payload, n, out)
    b._write_then_read = no_clock
    lines = b.diagnostics().split("\n")
    assert lines[2] == "Module detected:   yes"
    assert lines[3] == "Current Date/Time: n/a", lines[3]
    assert lines[4] == "Protocol version:  2"
    assert b.last_error == MicroSDExpError.OK  # diagnostics preserves it
    print("test_diagnostics_clock_na PASS")


def test_pin_modes():
    """0x1E supplies all six modes in wire order; 0xFF means absent."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()

    names = ["PA5", "PA6", "PA7", "PA0", "PA1", "PA4"]
    modes = b.pin_modes()
    assert list(modes) == names, modes
    assert modes == {"PA5": 0, "PA6": 0, "PA7": 0,
                     "PA0": None, "PA1": None, "PA4": None}, modes

    assert b.pin_mode(protocol.MICROSDEXP_PIN_PA5) == 0
    assert b.pin_mode(protocol.MICROSDEXP_PIN_PA6) == 0
    assert b.pin_mode(protocol.MICROSDEXP_PIN_PA7) == 0
    assert b.pin_mode(protocol.MICROSDEXP_PIN_PA0) == 0xFF
    assert b.pin_mode(protocol.MICROSDEXP_PIN_PA1) == 0xFF
    assert b.pin_mode(protocol.MICROSDEXP_PIN_PA4) == 0xFF
    assert b.pin_mode(99) == 0xFF
    assert b.last_error == MicroSDExpError.INVALID

    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA5, 4)
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, 3)
    dev._pa0_mode = 1
    dev._pa1_mode = 2
    dev._pa4_mode = 4
    assert b.pin_modes() == {"PA5": 4, "PA6": 3, "PA7": 0,
                             "PA0": 1, "PA1": 2, "PA4": 4}

    # Short frame: empty mapping + INVALID.
    orig = b._write_then_read
    def short(payload, n, out):
        if payload[0] == protocol.MICROSDEXP_CMD_PIN_MODE_READ:
            return 0
        return orig(payload, n, out)
    b._write_then_read = short
    assert b.pin_mode(protocol.MICROSDEXP_PIN_PA5) == 0xFF
    assert b.pin_modes() == {}
    assert b.last_error == MicroSDExpError.INVALID
    print("test_pin_modes PASS")


def test_volume_name():
    """0x1F returns a 16-byte NUL-padded label, empty when unset."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.volume_name() == "I2C_SDCARD"
    assert b.last_error == MicroSDExpError.OK

    dev._volume_name = b"ABC"
    assert b.volume_name() == "ABC"  # NUL padding stripped
    dev._volume_name = b""
    assert b.volume_name() == ""
    assert b.last_error == MicroSDExpError.OK

    orig = b._write_then_read
    def short(payload, n, out):
        if payload[0] == protocol.MICROSDEXP_CMD_VOLUME_NAME:
            return 0
        return orig(payload, n, out)
    b._write_then_read = short
    assert b.volume_name() == ""
    assert b.last_error == MicroSDExpError.INVALID
    print("test_volume_name PASS")


def test_diagnostics_layout():
    """Exact field order, including the multi-line firmware banner."""
    b = make_microSDexp()
    assert b.begin()
    expected = "\n".join([
        "I2C microSD Expansion",
        "---------------------",
        "Module detected:   yes",
        "Current Date/Time: 2026-11-01 00:00:00",
        "Protocol version:  2",
        "Firmware version:  v1.0.0",
        "I2C microSD Expansion",
        "Copyright (C) 2026 syntax1269@gmail.com",
        "SD card detected:  yes",
        "Filesystem:        FAT32",
        "Volume Name:       I2C_SDCARD",
        "Capacity:          4096.0 MiB / 4.00 GiB",
        "Free space:        2048.0 MiB / 2.00 GiB",
        "I2C address:       0x6E",
        "I2C speed:         400 kHz (bus)",
        "Module Clock:      20000000 Hz",
        "PIN PA5:           DIGITAL_OUTPUT",
        "PIN PA6:           DIGITAL_OUTPUT",
        "PIN PA7:           DIGITAL_OUTPUT",
        "PIN PA0:           absent",
        "PIN PA1:           absent",
        "PIN PA4:           absent",
        "Communication:     OK",
    ])
    report = b.diagnostics()
    assert report == expected, "\n" + report

    # The call must not disturb last_error (including a pre-existing fault).
    b._last_error = MicroSDExpError.INVALID
    assert b.diagnostics() == expected
    assert b.last_error == MicroSDExpError.INVALID
    print("test_diagnostics_layout PASS")


def test_bad_banner_is_invalid():
    b = make_microSDexp()
    assert b.begin()
    dev = b._device
    saved = dev._version
    dev._version = b"v1.0.0\x00"
    assert b.version() == ""
    assert b.last_error == MicroSDExpError.INVALID
    dev._version = saved
    assert b.version() == FIRMWARE_BANNER
    print("test_bad_banner_is_invalid PASS")


def test_error_slot_needs_no_instance_dict():
    """last_error must not need a writable instance __dict__.

    CircuitPython exposes an instance __dict__ as a read-only mapping, so a
    descriptor that writes through it raises TypeError on hardware while
    CPython accepts it. A __slots__ host has no __dict__ at all, which makes
    that dependency fail here too.
    """

    class Host:
        __slots__ = ("_last_error_value", "_sticky_error")

    slot = I2CmicroSD.__dict__["_last_error"]
    host = Host()
    slot.__set__(host, MicroSDExpError.CARD_ERR)
    assert slot.__get__(host) == MicroSDExpError.CARD_ERR
    assert host._sticky_error == MicroSDExpError.CARD_ERR

    clean = Host()
    slot.__set__(clean, MicroSDExpError.OK)
    assert slot.__get__(clean) == MicroSDExpError.OK
    assert not hasattr(clean, "_sticky_error")
    print("test_error_slot_needs_no_instance_dict PASS")


def test_poll_op_is_single_consumer():
    """A finished token latches its answer; a repeat poll reads no STATUS."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    op = AsyncOp()
    assert b.begin_open_write("LATCH.TXT", op)
    assert b.poll_op(op) == 0
    assert op.complete and op.result == 0

    # A second poll must not read a frame: with STATUS NACKed it still answers
    # the latched code instead of ASYNC_IOERR, and never a later op's error.
    b._device.nack_read_cmds = [protocol.MICROSDEXP_CMD_STATUS]
    assert b.poll_op(op) == 0
    assert b.poll_op(op) == 0
    # The NACK is still queued, so neither poll opened a STATUS frame: a fresh
    # read would have consumed it and answered ASYNC_IOERR instead.
    assert b._device.nack_read_cmds == [protocol.MICROSDEXP_CMD_STATUS]
    assert b.close()
    print("test_poll_op_is_single_consumer PASS")


def test_poll_op_latches_failure():
    """A failed op reports the same error on every poll of its token."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    op = AsyncOp()
    assert b.begin_open_read("MISSING.TXT", op)  # the mock answers ERR_OPEN
    assert b.poll_op(op) == protocol.MICROSDEXP_ERR_OPEN
    assert op.complete and op.result == protocol.MICROSDEXP_ERR_OPEN
    assert not b.file_open and not b._read_started
    b._device.nack_read_cmds = [protocol.MICROSDEXP_CMD_STATUS]
    assert b.poll_op(op) == protocol.MICROSDEXP_ERR_OPEN
    print("test_poll_op_latches_failure PASS")


def test_poll_op_status_read_failure_keeps_op_pending():
    """A failed repeated-START read leaves the async open pending, not open."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    op = AsyncOp()
    assert b.begin_open_write("IOERR.TXT", op)
    b._device.nack_read_cmds = [protocol.MICROSDEXP_CMD_STATUS]
    assert b.poll_op(op) == ASYNC_IOERR
    assert not op.complete
    assert b._async_pending and b.file_open
    # The next poll sees the real completion and consumes it exactly once.
    assert b.poll_op(op) == 0
    assert op.complete and not b._async_pending and b.file_open
    assert b.write(b"x") == 1
    assert b.close()
    print("test_poll_op_status_read_failure_keeps_op_pending PASS")


def test_poll_op_across_op_done_wraparound():
    """Completion is op_done != baseline, so 0xFF -> 0x00 is a finish."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    dev._op_done = 0xFF
    op = AsyncOp()
    assert b.begin_open_write("WRAP.TXT", op)
    assert op.done_before == 0xFF, op.done_before
    assert dev._op_done == 0x00, dev._op_done  # advanced and wrapped
    assert op.done_before != dev._op_done
    assert b.poll_op(op) == 0
    assert op.complete and op.result == 0
    assert not b._async_pending  # the wrap counted as a completion, once
    print("test_poll_op_across_op_done_wraparound PASS")


def test_async_open_read_prime_nack_is_not_success():
    """poll_op opens lazily; a NACKed prime on the first read_now fails."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    assert b.open_write("APRIME.TXT")
    assert b.write(b"hello") == 5
    assert b.close()

    op = AsyncOp()
    assert b.begin_open_read("APRIME.TXT", op)
    assert b.poll_op(op) == 0
    assert op.complete and op.result == 0
    assert b.file_open and not b._read_started
    b._device.nack_cmds = [protocol.MICROSDEXP_CMD_READ]
    assert b.read_now(4) == b""
    assert b.last_error == MicroSDExpError.NO_FILE
    assert not b.file_open and not b._read_started
    print("test_async_open_read_prime_nack_is_not_success PASS")


def test_format_mode_is_validated():
    """Only 0, 1 and 2 reach the wire; other values are refused locally."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    dev = b._device
    before = dev._op_done
    for bad in (-1, 3, 255, 1.0, "0", True, None):
        assert not b.format(bad), bad
        assert b.last_error == MicroSDExpError.INVALID, bad
        op = AsyncOp()
        assert not b.begin_format(bad, op), bad
        assert b.last_error == MicroSDExpError.INVALID, bad
    assert dev._op_done == before, "an invalid mode reached the bus"
    assert dev._format_modes == []

    op = AsyncOp()
    assert b.begin_format(2, op)
    assert b.poll_op(op) == 0
    assert b.format(2)
    assert b.format(0)
    assert b.format(1)
    assert dev._format_modes == [2, 2, 0, 1], dev._format_modes
    print("test_format_mode_is_validated PASS")


def test_pin_mode_and_bitbang_pin_are_validated():
    """Out-of-range modes and unwired bit-bang pins never reach the bus."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    before = dev._op_done
    for bad in (-1, 5, 255, 1.0, "0", None):
        assert not b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, bad), bad
        assert b.last_error == MicroSDExpError.INVALID, bad
    assert dev._op_done == before, "an invalid mode reached the bus"
    assert dev._pa6_mode == 0

    for pin in (protocol.MICROSDEXP_PIN_PA0, protocol.MICROSDEXP_PIN_PA1,
                protocol.MICROSDEXP_PIN_PA4, 7, 99):
        assert not b.bitbang_set_mode(pin), pin
        assert b.last_error == MicroSDExpError.INVALID, pin
    assert dev._op_done == before
    for pin in (protocol.MICROSDEXP_PIN_PA5, protocol.MICROSDEXP_PIN_PA6,
                protocol.MICROSDEXP_PIN_PA7):
        assert b.bitbang_set_mode(pin), pin
        assert dev._bb_pin == pin
    print("test_pin_mode_and_bitbang_pin_are_validated PASS")


def test_bitbang_clear_and_reboot_report_result():
    """Both transmit-only commands answer True on ACK and False on NACK."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.bitbang_buffer(0, b"\x01\x02")
    assert b.bitbang_clear() is True
    assert b.last_error == MicroSDExpError.OK
    assert dev._bb_len == 0

    dev.nack_cmds = [protocol.MICROSDEXP_CMD_BITBANG_CLEAR]
    assert b.bitbang_clear() is False
    assert b.last_error == MicroSDExpError.NO_MODULE

    assert b.reboot() is True
    assert b.last_error == MicroSDExpError.OK
    dev.nack_cmds = [protocol.MICROSDEXP_CMD_REBOOT]
    assert b.reboot() is False
    assert b.last_error == MicroSDExpError.NO_MODULE
    print("test_bitbang_clear_and_reboot_report_result PASS")


def test_reboot_invalidates_capability_cache():
    """reboot() drops the cached frame so byte 21 reflects the new mode."""
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(storage_mode=0)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    caps = b.capabilities()
    assert caps is not None and caps.current_storage_mode == 0

    dev._caps_frame = build_caps_frame(storage_mode=1)
    assert b.reboot() is True
    caps = b.capabilities()
    assert caps is not None and caps.current_storage_mode == 1

    dev._caps_frame = build_caps_frame(storage_mode=0)
    assert b.reboot() is True
    caps = b.capabilities()
    assert caps is not None and caps.current_storage_mode == 0
    print("test_reboot_invalidates_capability_cache PASS")


def test_path_mode_and_read_are_validated():
    """Embedded NULs, unknown open modes and negative reads are refused."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()

    for bad in ("BAD\x00NAME.TXT", "/a\x00", "\x00"):
        assert not b.valid_path(bad), bad
        assert b.last_error == MicroSDExpError.INVALID, bad
        assert b.open(bad, "w") is None, bad
        assert b.last_error == MicroSDExpError.INVALID, bad
    assert b.file_open is False

    for mode in ("x", "", 1, None):  # only the first char counts; "rw" is "r"
        assert b.open("OK.TXT", mode) is None, mode
        assert b.last_error == MicroSDExpError.INVALID, mode
    assert b.file_open is False

    assert b.open_write("OK.TXT")
    for bad in (-1, -255):
        # clear_error() first: a stale INVALID from the call before would make
        # the next assert pass even if the guard were missing.
        b.clear_error()
        assert b.read(bad) == b"", bad
        assert b.last_error == MicroSDExpError.INVALID, bad
        assert b.read_now(bad) == b"", bad
        assert b.last_error == MicroSDExpError.INVALID, bad
    assert b.write(b"AB") == 2
    assert b.close()
    print("test_path_mode_and_read_are_validated PASS")


def test_state_cleanup_is_centralized():
    """A closed or failed handle leaves no file state behind, in any path."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()

    def assert_clean(label):
        assert not b._file_open, label
        assert not b._append_mode, label
        assert not b._read_started, label
        assert not b._read_only, label
        assert not b._can_read, label
        assert not b._async_pending, label
        assert not b._cursor_valid, label
        assert b._written == 0 and b._base_written == 0, label

    # A failed synchronous open.
    assert not b.open_read("NOPE.TXT")
    assert_clean("failed open_read")

    # An append handle that is closed.
    assert b.open_append("APP.TXT")
    assert b.write(b"x") == 1
    assert b.close()
    assert_clean("closed append")

    # A card error during a drain drops the stream with the state.
    assert b.open_write("CE.TXT")
    assert b.write(b"DATA") == 4
    assert b.close()
    assert b.open_read("CE.TXT")
    assert b.read(1) == b"D"  # first read primes the stream
    b._device._state = protocol.MICROSDEXP_ST_ERROR
    assert b.read(4) == b""
    assert b.last_error == MicroSDExpError.CARD_ERR
    assert_clean("card error in read")
    b._device._state = protocol.MICROSDEXP_ST_IDLE

    # reset_async_state() clears the append mode too, not just the handle.
    assert b.open_append("APP2.TXT")
    b.reset_async_state()
    assert_clean("reset_async_state")
    print("test_state_cleanup_is_centralized PASS")


def test_capability_pin_names_and_modes():
    """Bytes 23..29 select names and validate pin modes per board layout."""
    # Six-pin layout: PA5, PA6, PA7, PA0, PA1, PA4.
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(6, 1, SIX_PIN_MASKS)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    caps = b.capabilities()
    assert caps is not None
    assert caps.pin_name_scheme == 1, caps.pin_name_scheme
    assert caps.pin_valid_modes == SIX_PIN_MASKS, caps.pin_valid_modes
    assert caps.pin_names() == ("PA5", "PA6", "PA7", "PA0", "PA1", "PA4")
    assert caps.pin_name(protocol.MICROSDEXP_PIN_PA6) == "PA6"
    assert caps.pin_name(protocol.MICROSDEXP_PIN_PA7) == "PA7"
    assert caps.pin_mode_mask(protocol.MICROSDEXP_PIN_PA0) == 0x0D
    assert not caps.pin_supports_mode(protocol.MICROSDEXP_PIN_PA6, 1)
    assert caps.pin_supports_mode(protocol.MICROSDEXP_PIN_PA6, 4)
    assert b.pin_names() == ("PA5", "PA6", "PA7", "PA0", "PA1", "PA4")
    assert b.pin_name(protocol.MICROSDEXP_PIN_PA6) == "PA6"
    assert b.pin_name(99) == ""

    # PA6/PA7: no PWM, analog input accepted. PA0 digital only; PA1 no ADC.
    assert not b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, 1)
    assert b.last_error == MicroSDExpError.INVALID
    assert dev._pa6_mode == 0
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, 4)
    assert dev._pa6_mode == 4
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA7, 4)
    assert not b.pwm_write(protocol.MICROSDEXP_PIN_PA6, 128)
    assert b.last_error == MicroSDExpError.INVALID
    assert not b.set_pin_mode(protocol.MICROSDEXP_PIN_PA0, 1)
    assert not b.set_pin_mode(protocol.MICROSDEXP_PIN_PA0, 4)
    assert not b.set_pin_mode(protocol.MICROSDEXP_PIN_PA1, 4)
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA1, 1)
    assert b.pwm_write(protocol.MICROSDEXP_PIN_PA1, 128)
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA4, 4)
    assert b.adc_pin(protocol.MICROSDEXP_PIN_PA4) == 0x5678

    # pin_modes() reports the six-pin names in wire order.
    dev._pa5_mode, dev._pa0_mode = 0, 0
    dev._pa1_mode, dev._pa7_mode = 1, 2
    modes = b.pin_modes()
    assert list(modes) == ["PA5", "PA6", "PA7", "PA0", "PA1", "PA4"], modes
    assert modes == {"PA5": 0, "PA6": 4, "PA7": 2,
                     "PA0": 0, "PA1": 1, "PA4": 4}, modes

    # Any scheme byte other than 1 normalizes to the six-pin names.
    dev3 = MockI2CDevice()
    dev3._caps_frame = build_caps_frame(6, 7, SIX_PIN_MASKS)
    b3 = I2CmicroSD(dev3, scl_hz=400000)
    assert b3.begin()
    caps3 = b3.capabilities()
    assert caps3 is not None
    assert caps3.pin_name_scheme == 1 and caps3.pin_valid_modes == SIX_PIN_MASKS
    assert caps3.pin_names() == ("PA5", "PA6", "PA7", "PA0", "PA1", "PA4")
    assert caps3.pin_name(protocol.MICROSDEXP_PIN_PA6) == "PA6"
    assert caps3.pin_name(protocol.MICROSDEXP_PIN_PA7) == "PA7"

    print("test_capability_pin_names_and_modes PASS")


def test_capability_zero_mask_fallback():
    """A pre-extension frame (zero bytes 23..29) falls back by pin count."""
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(6, 0, (0, 0, 0, 0, 0, 0))
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    caps = b.capabilities()
    assert caps is not None
    assert not caps.pin_modes_advertised
    assert caps.pin_name_scheme == 1 and caps.pin_valid_modes == SIX_PIN_MASKS
    assert caps.pin_name(protocol.MICROSDEXP_PIN_PA6) == "PA6"
    assert not b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, 1)
    assert b.last_error == MicroSDExpError.INVALID

    dev3 = MockI2CDevice()
    dev3._caps_frame = build_caps_frame(3, 1, (0, 0, 0, 0, 0, 0))
    b3 = I2CmicroSD(dev3, scl_hz=400000)
    assert b3.begin()
    caps3 = b3.capabilities()
    assert caps3 is not None
    assert caps3.pin_name_scheme == 1 and caps3.pin_valid_modes == (0, 0, 0, 0, 0, 0)
    assert not caps3.pin_supports_mode(protocol.MICROSDEXP_PIN_PA6, 1)

    # Counts other than 6 are not guessed: scheme 1, every slot absent.
    for count in (0, 4, 5):
        devu = MockI2CDevice()
        devu._caps_frame = build_caps_frame(count, 1, (0, 0, 0, 0, 0, 0))
        bu = I2CmicroSD(devu, scl_hz=400000)
        assert bu.begin()
        capsu = bu.capabilities()
        assert capsu is not None
        assert capsu.pin_name_scheme == 1, count
        assert capsu.pin_valid_modes == (0, 0, 0, 0, 0, 0), count
        assert bu.pin_mode_mask(protocol.MICROSDEXP_PIN_PA5) == 0
        assert not bu.pin_supports_mode(protocol.MICROSDEXP_PIN_PA5, 0)
        assert not bu.set_pin_mode(protocol.MICROSDEXP_PIN_PA5, 0)
        assert bu.last_error == MicroSDExpError.INVALID
    print("test_capability_zero_mask_fallback PASS")


def test_no_retired_pin_names_or_scheme_tables():
    """Only the six-pin names exist; no scheme or table yields retired pads."""
    import i2c_microsd_module as pkg

    retired = ("PB" + "2", "PB" + "3")
    for mod in (pkg, protocol):
        for attr in dir(mod):
            upper = attr.upper()
            for bad in retired:
                assert bad not in upper, (mod.__name__, attr)
    for scheme in range(8):
        dev = MockI2CDevice()
        dev._caps_frame = build_caps_frame(6, scheme, SIX_PIN_MASKS)
        b = I2CmicroSD(dev, scl_hz=400000)
        assert b.begin()
        caps = b.capabilities()
        assert caps is not None
        assert caps.pin_name_scheme == 1
        assert caps.pin_names() == ("PA5", "PA6", "PA7", "PA0", "PA1", "PA4")
        assert caps.pin_name(protocol.MICROSDEXP_PIN_PA6) == "PA6"
        assert caps.pin_name(protocol.MICROSDEXP_PIN_PA7) == "PA7"
        for pin in range(6):
            for bad in retired:
                assert caps.pin_name(pin) != bad, (scheme, pin)
    print("test_no_retired_pin_names_or_scheme_tables PASS")


def test_legacy_op_result_failure_is_not_success():
    """A result read that fails after a good op is a failure, not (0, 0)."""
    b = I2CmicroSD(MockI2CDevice(), scl_hz=400000)
    assert b.begin()
    assert b.write_text("L.TXT", "abc")

    # The op completes, but its answer frame cannot be read.
    b._op_done_before = lambda: 3
    b.wait_for_op_complete = lambda *args, **kwargs: 0
    b.read_status = lambda: None
    err, res = b._legacy_op(protocol.MICROSDEXP_CMD_FILE_SIZE, "L.TXT", want_result=True)
    assert (err, res) == (103, 0), (err, res)
    assert b.last_error == MicroSDExpError.NO_MODULE
    assert b.file_size_checked("L.TXT") == (False, 0)
    assert b.exists_checked("L.TXT") == (False, False)
    print("test_legacy_op_result_failure_is_not_success PASS")


def test_vfs_stat_refused_during_write_session():
    """stat() raises EIO while a writable facade handle owns the latch."""
    dev = MockI2CDevice()
    dev._seed_file("OTHER.TXT", b"x")
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    vfs = I2CmicroSDVfs(b)
    vfs.mount()
    handle = vfs.open("/W.TXT", "w")
    assert handle.write(b"AB") == 2
    try:
        vfs.stat("/OTHER.TXT")
    except OSError as exc:
        assert exc.args[0] == 5, exc.args
    else:
        raise AssertionError("stat did not raise EIO during write session")
    handle.close()
    assert b.open_read_write("/W.TXT")
    assert b.write(b"CD") == 2
    assert b.seek(0)
    assert len(b.read(2)) == 2
    try:
        vfs.stat("/OTHER.TXT")
    except OSError as exc:
        assert exc.args[0] == 5, exc.args
    else:
        raise AssertionError("stat did not raise EIO after write-then-read")
    assert b.close()
    assert vfs.stat("/OTHER.TXT")[0] == 0x8000


def test_vfs_facade():
    """VFS facade: open r/w/a, single-file guard, stat/statvfs, dirs."""
    b = make_microSDexp()
    assert b.begin()
    vfs = I2CmicroSDVfs(b)
    vfs.mount()

    with vfs.open("/DATA.TXT", "w") as f:
        assert f.write(b"hello") == 5
        assert f.write(" world") == 6
        f.flush()
        assert not f.readable() and f.writable()
    assert vfs.stat("/DATA.TXT")[0] == 0x8000
    assert vfs.stat("/DATA.TXT")[6] == 11
    with vfs.open("DATA.TXT", "a") as f:
        assert f.write(b"!") == 1
    with vfs.open("/DATA.TXT", "rb") as f:
        buf = bytearray(5)
        assert f.readinto(buf) == 5 and bytes(buf) == b"hello"
        assert f.read() == b" world!"
    assert "DATA.TXT" in vfs.listdir("/")
    entries = list(vfs.ilistdir("/"))
    assert any(e[0] == "DATA.TXT" and e[1] == 0x8000 and e[3] == 12 for e in entries), entries

    # One open file at a time, matching the firmware session limit.
    holder = vfs.open("/DATA.TXT", "r")
    try:
        vfs.open("/DATA.TXT", "r")
    except OSError as exc:
        assert exc.args[0] == 24
    else:
        raise AssertionError("second open did not raise EMFILE")
    holder.close()

    # Directories and missing paths.
    vfs.mkdir("/DIR")
    assert vfs.stat("/DIR")[0] == 0x4000
    vfs.rmdir("/DIR")
    with vfs.open("/TMP.TXT", "w") as f:
        f.write(b"x")
    vfs.remove("/TMP.TXT")
    try:
        vfs.stat("/TMP.TXT")
    except OSError as exc:
        assert exc.args[0] == 2
    else:
        raise AssertionError("removed file still exists")
    try:
        vfs.open("/MISSING.TXT", "r")
    except OSError as exc:
        assert exc.args[0] == 2
    else:
        raise AssertionError("missing file did not raise ENOENT")

    # statvfs: free blocks from CARD_INFO and f_namemax from byte 22.
    st = vfs.statvfs("/")
    assert len(st) == 10 and st[0] == 512 and st[2] > 0 and st[3] > 0 and st[9] == 255, st

    # rename is deliberately unsupported until firmware rename exists.
    try:
        vfs.rename("/DATA.TXT", "/NEW.TXT")
    except OSError as exc:
        assert exc.args[0] == 95
    else:
        raise AssertionError("rename did not raise ENOTSUP")

    # Raw mode guard when a capability frame is cached.
    class _Caps:
        current_storage_mode = 1
        max_file_name = 255
    b._caps = _Caps()
    try:
        vfs.open("/DATA.TXT", "r")
    except OSError as exc:
        assert exc.args[0] == 22
    else:
        raise AssertionError("raw mode did not raise EINVAL")
    vfs.umount()
    print("test_vfs_facade PASS")


def test_vfs_support_table():
    """Pin every supported VFS operation and documented OSError mapping."""
    dev = make_microSDexp()
    assert dev.begin()
    vfs = I2CmicroSDVfs(dev)

    def expect(errno, fn):
        try:
            fn()
        except OSError as exc:
            assert exc.args[0] == errno, (exc.args, errno)
            return
        raise AssertionError("expected OSError(%d)" % errno)

    expect(95, lambda: vfs.mount(mkfs=True))
    expect(95, lambda: vfs.rename("/A.TXT", "/B.TXT"))
    expect(95, lambda: vfs.ioctl(99))
    vfs.mount()
    for bad_mode in ("x", "r+", "w+", "a+"):
        expect(22, lambda m=bad_mode: vfs.open("/A.TXT", m))
    vfs.mount(readonly=True)
    expect(30, lambda: vfs.open("/A.TXT", "w"))
    vfs.mount()

    with vfs.open("/S.TXT", "w") as handle:
        assert handle.write(b"hi") == 2
        handle.flush()
        assert handle.writable() and not handle.readable()
    with vfs.open("/S.TXT", "a") as handle:
        assert handle.write(b"!") == 1
    with vfs.open("/S.TXT", "rb") as handle:
        buf = bytearray(1)
        assert handle.readinto(buf) == 1 and bytes(buf) == b"h"
        assert handle.read() == b"i!"
    holder = vfs.open("/S.TXT", "r")
    expect(24, lambda: vfs.open("/S.TXT", "r"))
    holder.close()
    assert vfs.listdir("/") == ["S.TXT"]
    assert list(vfs.ilistdir("/"))[0][0] == "S.TXT"
    assert vfs.stat("/S.TXT")[0] == 0x8000
    assert vfs.statvfs("/")[0] == 512
    vfs.mkdir("/D")
    vfs.rmdir("/D")
    vfs.remove("/S.TXT")
    vfs.sync()
    assert vfs.ioctl(1) == 0
    assert vfs.ioctl(3) == 0

    # Failed flush maps to EIO, closes the handle and releases the host guard.
    handle = vfs.open("/F.TXT", "w")
    handle.write(b"a")
    original_sync = handle._inner.sync
    handle._inner.sync = lambda: False
    expect(5, handle.flush)
    handle._inner.sync = original_sync
    assert handle.closed and not vfs._file_in_use
    with vfs.open("/F.TXT", "r") as reopened:
        assert reopened.read() == b"a"

    # Failed close maps to EIO and releases the guard so a reopen succeeds.
    handle = vfs.open("/C.TXT", "w")
    handle.write(b"c")
    original_close = handle._inner.close

    def bad_close():
        original_close()
        return False

    handle._inner.close = bad_close
    expect(5, handle.close)
    assert handle.closed and not vfs._file_in_use
    with vfs.open("/C.TXT", "r") as reopened:
        assert reopened.read() == b"c"
    vfs.remove("/F.TXT")
    vfs.remove("/C.TXT")

    # Raw mode refuses every file VFS call with EINVAL before bus traffic.
    saved_caps = dev._caps

    class _Caps:
        current_storage_mode = 1
        max_file_name = 255

    dev._caps = _Caps()
    for action in (
        lambda: vfs.mount(),
        lambda: vfs.open("/X.TXT", "r"),
        lambda: vfs.listdir("/"),
        lambda: list(vfs.ilistdir("/")),
        lambda: vfs.stat("/"),
        lambda: vfs.statvfs("/"),
        lambda: vfs.mkdir("/X"),
        lambda: vfs.remove("/X.TXT"),
        lambda: vfs.rmdir("/X"),
        lambda: vfs.sync(),
    ):
        expect(22, action)
    dev._caps = saved_caps
    assert vfs.ioctl(2) == 0
    print("test_vfs_support_table PASS")


def test_raw_mode_guard():
    """Cached raw-mode capability frame rejects file-tier calls without bus I/O."""
    assert protocol.MICROSDEXP_CMD_RAW_READ_SECTOR == 0x50
    assert protocol.MICROSDEXP_CMD_RAW_WRITE_SECTOR == 0x51
    assert protocol.MICROSDEXP_CMD_BLOCK_MODE == 0x53
    assert protocol.MICROSDEXP_RAW_SECTOR_SIZE == 512
    assert protocol.MICROSDEXP_CAP_RAW_READ == (1 << 20)
    assert protocol.MICROSDEXP_CAP_RAW_WRITE == (1 << 21)
    assert protocol.MICROSDEXP_CAP_BLOCK_MODE == (1 << 23)
    assert protocol.MICROSDEXP_CAPB_BLOCK_MODE_PERSIST == (1 << 4)

    b = make_microSDexp()
    assert b.begin()
    class _Caps:
        current_storage_mode = 1
        max_file_name = 255
    b._caps = _Caps()
    b._caps_ok = True
    assert not b.open_write("/X.BIN")
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.open_read("/X.BIN")
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert b.open("/X.BIN", "r") is None
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.write_file("/X.BIN", b"data")
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.append_file("/X.BIN", b"data")
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.mkdir("/DIR")
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert b.exists_checked("/X.BIN") == (False, False)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert b.file_size_checked("/X.BIN") == (False, 0)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert b.list_dir("/") == []
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.format(0)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    op = AsyncOp()
    assert not b.begin_open_write("/X.BIN", op)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.begin_format(0, op)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.begin_query(protocol.MICROSDEXP_CMD_FILE_EXISTS, "/X.BIN", op)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.open_read_write("/X.BIN")
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert not b.seek(0)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert b.tell() is None
    assert b.last_error == MicroSDExpError.WRONG_MODE
    assert b.file_size64_checked("/X.BIN") == (False, 0)
    assert b.last_error == MicroSDExpError.WRONG_MODE
    print("test_raw_mode_guard PASS")


def test_set_block_mode_noop_keeps_open_file():
    """set_block_mode(0) in file mode is a no-op and keeps the open file."""
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(
        features_a=protocol.MICROSDEXP_CAP_BLOCK_MODE,
        features_b=protocol.MICROSDEXP_CAPB_BLOCK_MODE_PERSIST,
        storage_mode=0)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_write("KEEP.TXT")
    assert b.file_open
    before = dev._op_done
    assert b.set_block_mode(0) is True
    assert b.last_error == MicroSDExpError.OK
    assert b.file_open
    assert dev._open_mode == "w"
    assert dev._open_path == "KEEP.TXT"
    assert dev._op_done == before
    assert b.write(b"x") == 1
    assert b.close()
    print("test_set_block_mode_noop_keeps_open_file PASS")


def test_blockdev():
    """I2CSDBlockDev: mode gate, geometry, bounds and sector round trip."""
    class _FakeSD:
        def __init__(self, mode):
            self.mode = mode
            self.last_error = MicroSDExpError.OK
            self.sectors = {}

        def _raw_ready(self, bit):
            if self.mode != 1:
                self.last_error = MicroSDExpError.WRONG_MODE
                return False
            return True

        def raw_read_sector(self, lba):
            data = self.sectors.get(lba)
            if data is None:
                self.last_error = MicroSDExpError.INVALID
                return None
            return data

        def raw_write_sector(self, lba, data):
            self.sectors[lba] = bytes(data)
            return True

        def read_status(self):
            class _St:
                state = protocol.MICROSDEXP_ST_COMPLETE
            return _St()

    f0 = _FakeSD(0)
    bd0 = I2CSDBlockDev(f0, start_block=10, block_count=2)
    assert bd0.ioctl(4) == 0 and f0.last_error == MicroSDExpError.WRONG_MODE
    assert bd0.readblocks(0, bytearray(512)) == -22
    assert bd0.writeblocks(0, bytes(512)) == -22

    f1 = _FakeSD(1)
    bd = I2CSDBlockDev(f1, start_block=10, block_count=2)
    assert bd.ioctl(4) == 2 and bd.ioctl(5) == 512 and bd.ioctl(6) == 0
    payload = bytes((i * 3) & 0xFF for i in range(1024))
    assert bd.writeblocks(0, payload) is None
    assert 10 in f1.sectors and 11 in f1.sectors
    out = bytearray(1024)
    assert bd.readblocks(0, out) is None and bytes(out) == payload
    assert bd.writeblocks(2, bytes(512)) == -22
    assert bd.writeblocks(0, b"x" * 513) == -22
    assert bd.ioctl(3) == 0
    print("test_blockdev PASS")



def test_seek_tell_open_read_write():
    """SEEK/TELL/OPEN_RDWR: offset I/O, resume, clamp and refusals."""
    assert protocol.MICROSDEXP_CMD_SEEK == 0x3C
    assert protocol.MICROSDEXP_CMD_TELL == 0x3D
    assert protocol.MICROSDEXP_CMD_OPEN_RDWR == 0x3E
    assert protocol.MICROSDEXP_CMD_FILE_SIZE64 == 0x3F
    assert protocol.MICROSDEXP_SEEK_ORIGIN_START == 0
    assert protocol.MICROSDEXP_CAP_SEEK == (1 << 2)
    assert protocol.MICROSDEXP_CAP_TELL == (1 << 3)

    b = make_microSDexp()
    assert b.begin()
    assert b.open_write("POS.BIN")
    assert b.write(b"0123456789") == 10
    assert b.close()

    # open_read does not prime: seek then read works.
    assert b.open_read("POS.BIN")
    assert not b._read_started
    assert b.seek(4)
    assert b.tell() == 4
    assert b.read(3) == b"456"
    assert b.tell() == 7
    # read() invalidated the cache; position() refreshes via TELL.
    assert b.position() == 7
    assert b.read(100) == b"789"
    assert b.last_error == MicroSDExpError.OK
    assert b.read(10) == b""
    # The stream reached EOF, so seek is accepted again.
    assert b.seek(8)
    assert b.read(100) == b"89"
    # Seek past EOF on a read handle is allowed; the next read is empty.
    assert b.seek(500)
    assert b.tell() == 500
    assert b.read(4) == b""
    assert b.last_error == MicroSDExpError.OK
    assert b.close()

    # Closed handle and invalid arguments are refused locally (no bus op).
    assert not b.seek(0)
    assert b.last_error == MicroSDExpError.NO_FILE
    assert b.open_read("POS.BIN")
    ops_before = b._device._op_done
    assert not b.seek(0, 1)
    assert b.last_error == MicroSDExpError.INVALID
    assert not b.seek(0, 2)
    assert not b.seek(-1)
    assert not b.seek(1 << 64)
    assert not b.seek(True)
    assert b._device._op_done == ops_before
    # An active read stream refuses seek (module ERR_INVALID).
    assert b.read(2) == b"01"
    assert not b.seek(5)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.tell() == 2
    # Close preserves the cursor; TELL works with no file open.
    assert b.close()
    assert b.tell() == 2

    # Append handle refuses seek.
    assert b.open_append("POS.BIN")
    assert not b.seek(0)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.close()

    # Write handle: seek up to EOF, refuse past EOF.
    assert b.open_write("W.BIN")
    assert b.write(b"abc") == 3
    assert not b.seek(4)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.seek(3)
    assert b.tell() == 3
    assert b.seek(1)
    assert b.write(b"Z") == 1
    assert b.close()
    assert b.open_read("W.BIN")
    assert b.read(10) == b"aZc"
    assert b.close()

    # OPEN_RDWR resumes a same-path cursor, clamps to size and never truncates.
    assert b.open_read("POS.BIN")
    assert b.seek(3)
    assert b.close()
    assert b.open_read_write("POS.BIN")
    assert b.file_size64("POS.BIN") == 0
    assert b.last_error == MicroSDExpError.INVALID
    assert b.position() == 3
    assert b.seek(6)
    assert b.write(b"ABC") == 3
    assert b.tell() == 9
    assert b.write(b"XYZ") == 3  # extends past the old EOF
    assert b.tell() == 12
    assert b.close()
    assert b.open_read("POS.BIN")
    assert b.read(100) == b"012345ABCXYZ"
    assert b.close()

    # A different path starts at 0; a missing file is created.
    assert b.open_read("W.BIN")
    assert b.seek(2)
    assert b.close()
    assert b.open_read_write("NEW.BIN")
    assert b.tell() == 0
    assert b.write(b"new") == 3
    assert b.close()
    assert b.open_read("NEW.BIN")
    assert b.read(10) == b"new"
    assert b.close()

    # Same-path resume clamps a saved cursor past EOF to the file size.
    assert b.open_read("W.BIN")
    assert b.seek(500)
    assert b.close()
    assert b.open_read_write("W.BIN")
    assert b.position() == 3
    assert b.tell() == 3
    assert b.close()

    # position(): a fresh cache answers without TELL; a 5 s gap refreshes.
    assert b.open_read_write("POS.BIN")
    assert b.seek(2)
    assert b.position() == 2
    b._device._cursor = 9
    assert b.position() == 2
    b._cursor_at -= 6.0
    assert b.position() == 9
    assert b.close()
    print("test_seek_tell_open_read_write PASS")


def test_file_size64_and_capability_gate():
    """FILE_SIZE64 present/missing/short, 0x05 kept, capability gating."""
    b = make_microSDexp()
    assert b.begin()
    assert b.open_write("SZ.BIN")
    assert b.write(b"12345") == 5
    assert b.close()
    assert b.file_size64_checked("SZ.BIN") == (True, 5)
    assert b.last_error == MicroSDExpError.OK
    assert b.file_size64("SZ.BIN") == 5
    assert b.file_size64_checked("MISSING.BIN") == (True, 0)
    assert b.last_error == MicroSDExpError.OK
    assert b.file_size("SZ.BIN") == 5  # deprecated 0x05 still works
    assert b.file_size64_checked("BAD\x00NAME") == (False, 0)
    assert b.last_error == MicroSDExpError.INVALID

    # A short 8-byte answer is invalid, not a size.
    real = b._write_then_read

    def short(payload, n, out):
        if bytes(payload[:1]) == bytes([protocol.MICROSDEXP_CMD_FILE_SIZE64]):
            out[0:3] = b"\x01\x02\x03"
            return 3
        return real(payload, n, out)

    b._write_then_read = short
    assert b.file_size64_checked("SZ.BIN") == (False, 0)
    assert b.last_error == MicroSDExpError.INVALID
    b._write_then_read = real

    # Cached capability frame without bits 2/3 refuses locally, no bus op.
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(features_a=0)
    c = I2CmicroSD(dev, scl_hz=400000)
    assert c.begin()
    assert not c.supports_a(protocol.MICROSDEXP_CAP_SEEK)
    assert c.file_size64_checked("SZ.BIN") == (False, 0)
    assert c.last_error == MicroSDExpError.UNSUPPORTED
    assert c.open_read_write("X.BIN") is False
    assert c.last_error == MicroSDExpError.UNSUPPORTED
    assert c.tell() is None
    assert c.last_error == MicroSDExpError.UNSUPPORTED
    op_count = dev._op_done
    assert c.seek(0) is False
    assert c.last_error == MicroSDExpError.UNSUPPORTED
    assert dev._op_done == op_count

    # With the bits set, the same calls reach the module.
    dev2 = MockI2CDevice()
    dev2._caps_frame = build_caps_frame(
        features_a=protocol.MICROSDEXP_CAP_SEEK | protocol.MICROSDEXP_CAP_TELL)
    d = I2CmicroSD(dev2, scl_hz=400000)
    assert d.begin()
    assert d.open_read_write("NEW64.BIN")
    assert d.tell() == 0
    assert d.seek(0)
    assert d.file_size64_checked("NEW64.BIN") == (False, 0)
    assert d.last_error == MicroSDExpError.INVALID
    assert d.close()
    assert d.file_size64_checked("NEW64.BIN") == (True, 0)
    print("test_file_size64_and_capability_gate PASS")


def test_supports_b_uses_wire_bits():
    dev = MockI2CDevice()
    c = I2CmicroSD(dev, scl_hz=400000)

    class _Caps:
        features_b = (1 << 8) | (1 << 24)

    c._caps = _Caps()
    c._caps_ok = True
    assert c.supports_b(1 << 8)
    assert not c.supports_b(1 << 24)


def test_lazy_read_open():
    """open_read is lazy: READ is sent by the first read(), not the open."""
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_write("LAZY.TXT")
    assert b.write(b"abcdef") == 6
    assert b.close()

    log = []
    real_write = dev.write
    real_read = dev.write_then_readinto

    def rec_write(payload, *args, **kwargs):
        log.append(("w", bytes(payload)[:1]))
        return real_write(payload, *args, **kwargs)

    def rec_read(out_buffer, in_buffer, *args, **kwargs):
        log.append(("r", bytes(out_buffer)[:1]))
        return real_read(out_buffer, in_buffer, *args, **kwargs)

    dev.write = rec_write
    dev.write_then_readinto = rec_read

    log.clear()
    assert b.open_read("LAZY.TXT")
    assert ("w", bytes([protocol.MICROSDEXP_CMD_READ])) not in log, log
    assert not b._read_started
    # write()/write_now() on a read handle are still refused.
    assert b.write(b"X") == 0
    assert b.last_error == MicroSDExpError.INVALID
    assert b.write_now(b"X") == 0
    assert b.last_error == MicroSDExpError.INVALID
    assert b.sync() is True
    assert dev._files["LAZY.TXT"] == bytearray(b"abcdef")
    # The first read() primes the stream.
    assert b.read(2) == b"ab"
    assert ("w", bytes([protocol.MICROSDEXP_CMD_READ])) in log, log
    assert b._read_started
    assert b.close()

    # Closing a lazy handle that was never read sends no READ.
    assert b.open_read("LAZY.TXT")
    log.clear()
    assert b.close()
    assert not any(v == bytes([protocol.MICROSDEXP_CMD_READ]) for _, v in log), log

    # The VFS facade still reads through a lazy open.
    vfs = I2CmicroSDVfs(b)
    vfs.mount()
    with vfs.open("/LAZY.TXT", "rb") as f:
        assert f.read(3) == b"abc"
        assert f.read() == b"def"
    vfs.umount()
    print("test_lazy_read_open PASS")


def test_capability_missing_frame_baseline():
    """No CAPABILITIES frame: baseline allows all modes on every pin slot."""
    dev = MockI2CDevice()          # _caps_frame is None -> CAPABILITIES NACKs
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.capabilities() is None
    pins = (protocol.MICROSDEXP_PIN_PA5, protocol.MICROSDEXP_PIN_PA6,
            protocol.MICROSDEXP_PIN_PA7, protocol.MICROSDEXP_PIN_PA0,
            protocol.MICROSDEXP_PIN_PA1, protocol.MICROSDEXP_PIN_PA4)
    assert b.pin_names() == ("PA5", "PA6", "PA7", "PA0", "PA1", "PA4")
    for pin in pins:
        assert b.pin_mode_mask(pin) == 0x1F, pin
        for mode in range(5):
            assert b.pin_supports_mode(pin, mode), (pin, mode)
    assert b.set_pin_mode(protocol.MICROSDEXP_PIN_PA6, 4)
    assert b.last_error == MicroSDExpError.OK
    print("test_capability_missing_frame_baseline PASS")


def test_metadata_queries_refused_during_write_session():
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_write("/X.TXT")
    assert b.write(b"ABCD") == 4
    before = dev.transactions
    assert b.exists("/X.TXT") is False
    assert b.last_error == MicroSDExpError.INVALID
    assert b.file_size("/X.TXT") == 0
    assert b.last_error == MicroSDExpError.INVALID
    assert b.file_size64("/X.TXT") == 0
    assert b.last_error == MicroSDExpError.INVALID
    assert b.is_directory("/X.TXT") is False
    assert b.last_error == MicroSDExpError.INVALID
    assert dev.transactions == before
    assert b.sync() is True
    assert b.write(b"EF") == 2
    assert b.close() is True
    assert b.open_read("/X.TXT") is True
    assert b.file_size64("/X.TXT") == 6
    assert b.read(6) == b"ABCDEF"
    print("test_metadata_queries_refused_during_write_session PASS")


def test_metadata_queries_refused_after_write_then_read():
    """Write-then-read is still a writable session for the query guard."""
    dev = MockI2CDevice()
    dev._seed_file("RW.TXT", b"S" * 16)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_read_write("RW.TXT")
    assert b.write(b"W" * 100) == 100
    assert b.seek(0)
    assert len(b.read(8)) == 8
    before = dev.transactions
    assert b.exists("/OTHER.BIN") is False
    assert b.last_error == MicroSDExpError.INVALID
    assert b.file_size("/OTHER.BIN") == 0
    assert b.last_error == MicroSDExpError.INVALID
    assert b.file_size64("/OTHER.BIN") == 0
    assert b.last_error == MicroSDExpError.INVALID
    assert b.is_directory("/OTHER.BIN") is False
    assert b.last_error == MicroSDExpError.INVALID
    assert dev.transactions == before
    assert b.close() is True


def test_sync_waits_after_write_then_read():
    """sync() targets the bytes written before a read starts on a read/write handle."""
    dev = MockI2CDevice()
    dev._seed_file("RW.TXT", b"S" * 16)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_read_write("RW.TXT")
    assert b.write(b"W" * 100) == 100
    assert b.seek(0)
    assert len(b.read(8)) == 8
    seen = []
    original = b.wait_for_committed
    b.wait_for_committed = lambda target, timeout_ms=5: (
        seen.append(target), False
    )[1]
    try:
        assert b.sync() is False
    finally:
        b.wait_for_committed = original
    assert seen == [100]
    assert b._written == 100
    assert b.close() is True


def test_metadata_queries_allowed_on_read_and_after_failed_query():
    dev = MockI2CDevice()
    dev._seed_file("READ.TXT", b"READ")
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_read("READ.TXT") is True
    assert b.exists("READ.TXT") is True
    assert b.file_size("READ.TXT") == 4
    assert b.is_directory("READ.TXT") is False
    assert b.file_size64("READ.TXT") == 4
    assert b.read(2) == b"RE"
    dev.nack_cmds.append(protocol.MICROSDEXP_CMD_FILE_SIZE)
    assert b.file_size_checked("READ.TXT") == (False, 0)
    assert b.last_error != MicroSDExpError.OK
    assert b.read(2) == b"AD"  # failed query did not disturb the read cursor
    assert b.close() is True
    print("test_metadata_queries_allowed_on_read_and_after_failed_query PASS")


def test_zero_write_sync_preserves_failed_seek_error():
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_write("ZS.TXT") is True
    assert b.seek(2) is False
    assert b.last_error == MicroSDExpError.INVALID
    before = dev.transactions
    assert b.sync() is True
    assert b.last_error == MicroSDExpError.INVALID
    assert dev.transactions == before
    assert b.close() is True
    print("test_zero_write_sync_preserves_failed_seek_error PASS")


def test_sync_preserves_card_error():
    dev = MockI2CDevice()
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b.open_write("/SYNCERR.TXT")
    assert b.write(b"data") == 4
    target = b._base_written + b._written
    assert target > 0
    dev._state = protocol.MICROSDEXP_ST_ERROR
    dev._pending_result = target - 1
    assert b.sync() is False
    assert b.last_error == MicroSDExpError.CARD_ERR
    print("test_sync_preserves_card_error PASS")


def test_wait_helpers_ignore_reboot():
    b = make_microSDexp()
    assert b.begin()

    class _St:
        def __init__(self, done, state=protocol.MICROSDEXP_ST_COMPLETE, error=0):
            self.op_done = done
            self.state = state
            self.error = error

    state = [_St(0, protocol.MICROSDEXP_ST_IDLE)]
    b.read_status = lambda: state[0]
    assert b.wait_for_op_complete(41, timeout_ms=5, scale=False) == -1
    assert b.last_error == MicroSDExpError.TIMEOUT
    assert b._wait_raw_op(41, timeout_ms=5) == -1
    state[0] = _St(42)
    assert b.wait_for_op_complete(41, timeout_ms=50, scale=False) == 0
    assert b.last_error == MicroSDExpError.OK
    state[0] = _St(42, protocol.MICROSDEXP_ST_TX_READY)
    assert b._wait_raw_op(41, timeout_ms=50) == 0
    print("test_wait_helpers_ignore_reboot PASS")


def test_pending_async_refuses_legacy_queries():
    """While an async op is pending, legacy queries refuse locally."""
    dev = MockI2CDevice()
    dev._caps_frame = build_caps_frame(
        6, 1, SIX_PIN_MASKS,
        features_a=(protocol.MICROSDEXP_CAP_SEEK
                    | protocol.MICROSDEXP_CAP_BLOCK_MODE),
        features_b=protocol.MICROSDEXP_CAPB_BLOCK_MODE_PERSIST)
    dev._seed_file("PRE.TXT", b"x")
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    dev.hold_ops = True
    op = AsyncOp()
    assert b.begin_open_write("PENDING.TXT", op)
    assert b.poll_op(op) == ASYNC_BUSY
    before = dev.transactions
    assert b.exists_checked("PRE.TXT") == (False, False)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.is_directory_checked("PRE.TXT") == (False, False)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.file_size_checked("PRE.TXT") == (False, 0)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.file_size64_checked("PRE.TXT") == (False, 0)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.list_dir("/") == []
    assert b.last_error == MicroSDExpError.INVALID
    for call in (
        lambda: b.open_write("OTHER.TXT"),
        lambda: b.open_read("OTHER.TXT"),
        lambda: b.open_read_write("OTHER.TXT"),
        lambda: b.seek(0),
        lambda: b.format(0),
        lambda: b.set_block_mode(0),
        lambda: b.sync(),
        lambda: b.close(),
    ):
        assert call() is False
        assert b.last_error == MicroSDExpError.INVALID
    assert dev.transactions == before, "a refused query touched the bus"
    assert b._async_pending
    dev.release_held()
    assert b.poll_op(op) == 0
    assert b.exists_checked("PRE.TXT") == (False, False)
    assert b.last_error == MicroSDExpError.INVALID
    assert b.close()
    assert b.exists_checked("PRE.TXT") == (True, True)
    print("test_pending_async_refuses_legacy_queries PASS")


# ---- Shared conformance scenarios (tests/conformance/run.py) --------------

def test_scenario_status_failed_short():
    """status-failed-short: a failed STATUS read aborts the operation and is not success."""
    test_done_before_aborts_on_status_failure()
    test_poll_op_status_read_failure_keeps_op_pending()


def test_scenario_nack_during_write():
    """nack-during-write: a failed WRITE reports an error and a retry commits cleanly."""
    b = make_microSDexp()
    assert b.begin()
    assert b.open_write("NACK.TXT")
    dev = b._device
    dev.nack_cmds = [protocol.MICROSDEXP_CMD_WRITE]
    dev._state = protocol.MICROSDEXP_ST_ERROR
    dev._error = protocol.MICROSDEXP_ERR_CARD
    assert b.write(b"abc") == 0
    assert b.last_error == MicroSDExpError.CARD_ERR
    assert not b.file_open
    dev._state = protocol.MICROSDEXP_ST_COMPLETE
    dev._error = protocol.MICROSDEXP_ERR_NONE
    assert b.write_file("NACK.TXT", b"retry")
    assert b.open_read("NACK.TXT")
    assert b.read(16) == b"retry"
    assert b.close()


def test_scenario_interrupted_append():
    """interrupted-append: a failed append leaves the committed prefix and later retry succeeds."""
    b = make_microSDexp()
    assert b.begin()
    assert b.write_file("AP.TXT", b"abc")
    assert b.open_append("AP.TXT")
    b._device.nack_cmds = [protocol.MICROSDEXP_CMD_APPEND_FILE]
    assert b.write(b"def") == 0
    assert b.last_error != MicroSDExpError.OK
    assert b.close()
    assert b.open_read("AP.TXT")
    assert b.read(16) == b"abc"
    assert b.close()
    assert b.open_append("AP.TXT")
    assert b.write(b"def") == 3
    assert b.close()
    assert b.open_read("AP.TXT")
    assert b.read(16) == b"abcdef"
    assert b.close()


def test_scenario_repeated_close_sync():
    """repeated-close-sync: sync and close are idempotent and preserve committed bytes."""
    b = make_microSDexp()
    assert b.begin()
    assert b.open_write("CS.TXT")
    assert b.write(b"hi") == 2
    assert b.sync()
    assert b.sync()
    assert b.close()
    assert b.close()
    assert b.sync()
    assert b.open_read("CS.TXT")
    assert b.read(8) == b"hi"
    assert b.close()


def test_scenario_seek_eof_read():
    """seek-eof-read: seek past EOF on a read handle is allowed and reads empty."""
    test_seek_tell_open_read_write()
    test_read_eof()


def test_scenario_mixed_read_write():
    """mixed-read-write: read/write handle seeks, overwrites and preserves other bytes."""
    test_seek_tell_open_read_write()


def test_scenario_capability_reserved():
    """capability-reserved: truncated or reserved capability frames fail cleanly."""
    test_capability_malformed_and_reserved()


def test_scenario_reboot_pending():
    """reboot-pending: reboot and abandoned async state clear pending work and caps."""
    test_async_abandonment_recovers()
    test_reboot_invalidates_capability_cache()


def test_scenario_pending_query_refusal():
    """pending-query-refusal: pending async op refuses queries and sync file calls."""
    test_pending_async_refuses_legacy_queries()


def test_scenario_mode_switch():
    """mode-switch: storage-mode guard refuses file calls and same-mode switch is a no-op."""
    test_raw_mode_guard()
    test_set_block_mode_noop_keeps_open_file()


def test_scenario_multiple_addresses():
    """multiple-addresses: modules at other runtime addresses keep independent state."""
    d1 = MockI2CDevice(0x6E)
    d2 = MockI2CDevice(0x6C)
    b1 = I2CmicroSD(d1, scl_hz=400000)
    b2 = I2CmicroSD(d2, scl_hz=400000)
    assert b1.begin()
    assert b2.begin()
    assert d1.device_address == 0x6E
    assert d2.device_address == 0x6C
    assert b1.write_file("ONE.TXT", b"one")
    assert b2.write_file("TWO.TXT", b"two")
    assert b1.open_read("ONE.TXT")
    assert b1.read(8) == b"one"
    assert b1.close()
    assert b2.open_read("TWO.TXT")
    assert b2.read(8) == b"two"
    assert b2.close()


def test_scenario_timeout_retry():
    """timeout-retry: a wait timeout reports TIMEOUT and a later wait succeeds."""
    b = make_microSDexp()
    assert b.begin()

    class _St:
        def __init__(self, done):
            self.op_done = done
            self.state = protocol.MICROSDEXP_ST_COMPLETE
            self.error = 0
            self.result = 0

    state = [_St(0)]
    b.read_status = lambda: state[0]
    assert b.wait_for_op_complete(0, timeout_ms=1, scale=False) == -1
    assert b.last_error == MicroSDExpError.TIMEOUT
    state[0] = _St(7)
    assert b.wait_for_op_complete(0, timeout_ms=50, scale=False) == 0
    assert b.last_error == MicroSDExpError.OK


def test_scenario_malformed_stream():
    """malformed-stream: a short stream frame fails with INVALID and sends nothing else."""
    test_capability_malformed_and_reserved()
    b = make_microSDexp()
    assert b.begin()
    orig = b._write_then_read

    def short_clock(payload, n, out):
        if payload[0] == protocol.MICROSDEXP_CMD_CLOCK:
            return 0
        return orig(payload, n, out)

    b._write_then_read = short_clock
    assert b.read_clock() is None
    assert b.last_error == MicroSDExpError.INVALID


def test_scenario_unexpected_bus_response():
    """unexpected-bus-response: a wrong-answer device is rejected and not adopted."""
    test_begin_rejects_decoy()


def test_scenario_metadata_query_guard():
    """metadata-query-guard: writable stream refuses metadata queries locally."""
    test_metadata_queries_refused_during_write_session()
    test_metadata_queries_allowed_on_read_and_after_failed_query()


def test_scenario_write_then_read_guard():
    """write-then-read-guard: write-then-read session keeps the query guard and commit wait."""
    test_metadata_queries_refused_after_write_then_read()
    test_sync_waits_after_write_then_read()


def test_scenario_zero_write_sync():
    """zero-write-sync: zero-write sync preserves a latched error and sends nothing."""
    test_zero_write_sync_preserves_failed_seek_error()


def test_scenario_opdone_wrap():
    """opdone-wrap: opDone 255 -> 0 completes; reset-to-0 IDLE still times out."""
    b = make_microSDexp()
    assert b.begin()

    class _St:
        def __init__(self, done, state=protocol.MICROSDEXP_ST_COMPLETE, error=0):
            self.op_done = done
            self.state = state
            self.error = error
            self.result = 0

    frames = iter([_St(255), _St(0)])
    b.read_status = lambda: next(frames)
    assert b.wait_for_op_complete(255, timeout_ms=50, scale=False) == 0
    assert b.last_error == MicroSDExpError.OK
    b.read_status = lambda: _St(0, protocol.MICROSDEXP_ST_IDLE)
    assert b.wait_for_op_complete(0, timeout_ms=2, scale=False) == -1
    assert b.last_error == MicroSDExpError.TIMEOUT


def test_scenario_queue_full_overflow():
    """queue-full-overflow: STATUS QUEUE/OVERFLOW map and retry keeps data intact."""
    b = make_microSDexp()
    assert b.begin()
    assert b.write_file("Q.TXT", b"data")
    real_status = b.read_status

    class _St:
        def __init__(self, done, error=0):
            self.op_done = done
            self.state = protocol.MICROSDEXP_ST_COMPLETE
            self.error = error
            self.result = 0

    for wire, expected in (
        (protocol.MICROSDEXP_ERR_QUEUE, MicroSDExpError.QUEUE_FULL),
        (protocol.MICROSDEXP_ERR_OVERFLOW, MicroSDExpError.OVERFLOW),
    ):
        frames = iter([_St(10), _St(11, wire)])
        b.read_status = lambda frames=frames: next(frames)
        assert b.file_size64_checked("Q.TXT") == (False, 0)
        assert b.last_error == expected
    b.read_status = real_status
    assert b.file_size64_checked("Q.TXT") == (True, 4)
    assert b.open_read("Q.TXT")
    assert b.read(8) == b"data"
    assert b.close()


def test_scenario_interrupted_streaming_write():
    """interrupted-streaming-write: failed second chunk keeps the readable prefix."""
    b = make_microSDexp()
    assert b.begin()
    assert b.open_write("IS.TXT")
    first = b"FIRST-"
    assert b.write(first) == len(first)
    dev = b._device
    dev._state = protocol.MICROSDEXP_ST_ERROR
    dev._error = protocol.MICROSDEXP_ERR_CARD
    dev.nack_cmds = [protocol.MICROSDEXP_CMD_WRITE]
    assert b.write(b"SECOND") == 0
    assert b.last_error == MicroSDExpError.CARD_ERR
    assert not b.file_open
    dev._state = protocol.MICROSDEXP_ST_COMPLETE
    dev._error = protocol.MICROSDEXP_ERR_NONE
    assert b.close()
    assert b.open_read("IS.TXT")
    assert b.read(32) == first
    assert b.close()
    assert b.write_file("IS.TXT", b"retry")
    assert b.open_read("IS.TXT")
    assert b.read(32) == b"retry"
    assert b.close()


def test_scenario_read_prefetch_seek():
    """read-prefetch-seek: cursor advances on read and seek back reads exact bytes."""
    b = make_microSDexp()
    assert b.begin()
    assert b.write_file("PREF.TXT", b"0123456789ABCDEF")
    assert b.open_read("PREF.TXT")
    assert b.seek(4)
    assert b.tell() == 4
    assert b.read(4) == b"4567"
    assert b.tell() == 8
    assert b.read(64) == b"89ABCDEF"
    assert b.seek(2)
    assert b.tell() == 2
    assert b.read(4) == b"2345"
    assert b.tell() == 6
    assert b.close()


def test_scenario_stale_capability_cache():
    """stale-capability-cache: reboot/malformed refresh clears and valid refresh restores."""
    dev = MockI2CDevice()
    good = build_caps_frame(
        6, 1, SIX_PIN_MASKS,
        features_a=(protocol.MICROSDEXP_CAP_SEEK | protocol.MICROSDEXP_CAP_TELL),
    )
    dev._caps_frame = build_caps_frame(6, 1, SIX_PIN_MASKS, features_a=0)
    b = I2CmicroSD(dev, scl_hz=400000)
    assert b.begin()
    assert b._caps_ok
    before = dev.transactions
    assert b.file_size64_checked("S.TXT") == (False, 0)
    assert b.last_error == MicroSDExpError.UNSUPPORTED
    assert dev.transactions == before
    assert b.reboot()
    assert not b._caps_ok
    dev._caps_frame = good[:12]
    assert b.capabilities() is None
    assert not b._caps_ok
    dev._caps_frame = good
    assert b.capabilities() is not None
    assert b._caps_ok
    assert b.write_file("S.TXT", b"12")
    assert b.file_size64_checked("S.TXT") == (True, 2)


def test_scenario_one_open_file():
    """one-open-file: guarded second open and pending async submit refuse locally."""
    b = make_microSDexp()
    assert b.begin()
    vfs = I2CmicroSDVfs(b)
    vfs.mount()
    holder = vfs.open("/ONE.TXT", "w")
    dev = b._device
    before = dev.transactions
    try:
        vfs.open("/TWO.TXT", "w")
    except OSError as exc:
        assert exc.args[0] == 24
    else:
        raise AssertionError("second open did not raise EMFILE")
    assert dev.transactions == before
    holder.close()
    reopened = vfs.open("/TWO.TXT", "w")
    reopened.close()

    dev2 = MockI2CDevice()
    b2 = I2CmicroSD(dev2, scl_hz=400000)
    assert b2.begin()
    dev2.hold_ops = True
    op = AsyncOp()
    assert b2.begin_open_write("P1.TXT", op)
    before = dev2.transactions
    op2 = AsyncOp()
    assert b2.begin_open_write("P2.TXT", op2) is False
    assert b2.last_error == MicroSDExpError.INVALID
    assert dev2.transactions == before
    dev2.release_held()
    assert b2.poll_op(op) == 0
    assert b2.close()


if __name__ == "__main__":
    test_begin()
    test_roundtrip_64k()
    test_append_and_queries()
    test_begin_close_on_append_completes_immediately()
    test_pins_and_bitbang()
    test_save_pin_mode_on_command_only()
    test_timeout_scaling()
    test_done_before_aborts_on_status_failure()
    test_scl_hz_follows_bus()
    test_read_eof()
    test_bitbang_workspace_bounds()
    test_sticky_error()
    test_failed_open_does_not_leave_phantom_file()
    test_async_abandonment_recovers()
    test_single_handle_guardrails()
    test_zero_length_and_chunk_boundaries()
    test_chaotic_sequence()
    test_extra_user_pins()
    test_one_shot_file_helpers()
    test_module_clock()
    test_clock()
    test_diagnostics_clock_na()
    test_pin_modes()
    test_volume_name()
    test_diagnostics_layout()
    test_bad_banner_is_invalid()
    test_non_ascii_path_roundtrip()
    test_error_slot_needs_no_instance_dict()
    test_begin_rejects_bad_banner()
    test_begin_rejects_decoy()
    test_adc_requests_two_bytes()
    test_write_on_read_handle_is_rejected()
    test_set_pin_mode_dedup_sets_ok()
    test_read_now_keeps_card_error()
    test_open_read_prime_nack_is_not_success()
    test_pin_mode_retries_after_nack()
    test_poll_op_is_single_consumer()
    test_poll_op_latches_failure()
    test_poll_op_status_read_failure_keeps_op_pending()
    test_poll_op_across_op_done_wraparound()
    test_async_open_read_prime_nack_is_not_success()
    test_format_mode_is_validated()
    test_pin_mode_and_bitbang_pin_are_validated()
    test_bitbang_clear_and_reboot_report_result()
    test_reboot_invalidates_capability_cache()
    test_path_mode_and_read_are_validated()
    test_state_cleanup_is_centralized()
    test_capability_pin_names_and_modes()
    test_capability_zero_mask_fallback()
    test_no_retired_pin_names_or_scheme_tables()
    test_legacy_op_result_failure_is_not_success()
    test_vfs_facade()
    test_vfs_stat_refused_during_write_session()
    test_vfs_support_table()
    test_seek_tell_open_read_write()
    test_file_size64_and_capability_gate()
    test_supports_b_uses_wire_bits()
    test_lazy_read_open()
    test_raw_mode_guard()
    test_set_block_mode_noop_keeps_open_file()
    test_blockdev()
    test_pending_async_refuses_legacy_queries()
    test_capability_missing_frame_baseline()
    test_sync_preserves_card_error()
    test_metadata_queries_refused_during_write_session()
    test_metadata_queries_refused_after_write_then_read()
    test_sync_waits_after_write_then_read()
    test_metadata_queries_allowed_on_read_and_after_failed_query()
    test_zero_write_sync_preserves_failed_seek_error()
    test_wait_helpers_ignore_reboot()
    test_scenario_status_failed_short()
    test_scenario_nack_during_write()
    test_scenario_interrupted_append()
    test_scenario_repeated_close_sync()
    test_scenario_seek_eof_read()
    test_scenario_mixed_read_write()
    test_scenario_capability_reserved()
    test_scenario_reboot_pending()
    test_scenario_pending_query_refusal()
    test_scenario_mode_switch()
    test_scenario_multiple_addresses()
    test_scenario_timeout_retry()
    test_scenario_malformed_stream()
    test_scenario_unexpected_bus_response()
    test_scenario_metadata_query_guard()
    test_scenario_write_then_read_guard()
    test_scenario_zero_write_sync()
    test_scenario_opdone_wrap()
    test_scenario_queue_full_overflow()
    test_scenario_interrupted_streaming_write()
    test_scenario_read_prefetch_seek()
    test_scenario_stale_capability_cache()
    test_scenario_one_open_file()
    print("ALL PASS")




