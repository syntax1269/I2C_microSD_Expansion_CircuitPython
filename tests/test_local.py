# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""Desktop tests (no hardware). Run: python tests/test_local.py"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mock_module import MockI2CDevice
from i2c_microsd_module import I2CmicroSD


def crc_update(crc, data):
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (0xEDB88320 ^ (crc >> 1)) if (crc & 1) else (crc >> 1)
    return crc


def make_module():
    return I2CmicroSD(MockI2CDevice(), scl_hz=400000)


def test_begin():
    b = make_module()
    assert b.begin(), f"begin failed, last_error={b.last_error}"
    st = b.read_status()
    assert st.rev == 2
    assert b.version() == "18.7.6"
    info = b.card_info()
    assert info.mounted == 1
    assert info.sector_count == 8388608
    print("test_begin PASS")


def test_roundtrip_64k():
    b = make_module()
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
    b = make_module()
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


def test_timeout_scaling():
    b = I2CmicroSD(MockI2CDevice(), scl_hz=100000)
    assert b.scale_timeout(15000) == 15000
    b_low = I2CmicroSD(MockI2CDevice(), scl_hz=25000)
    assert b_low.scale_timeout(15000) == 60000  # 15s * 100k/25k = 60s (also >=2x)
    b_fast = I2CmicroSD(MockI2CDevice(), scl_hz=1000000)
    assert b_fast.scale_timeout(15000) == 15000
    print("test_timeout_scaling PASS")


def test_read_eof():
    b = make_module()
    assert b.begin()
    w = b.open("small.bin", "w")
    w.write(b"abc")
    w.close()
    r = b.open("small.bin", "r")
    data = r.read(10)
    assert data == b"abc", data
    r.close()
    print("test_read_eof PASS")


if __name__ == "__main__":
    test_begin()
    test_roundtrip_64k()
    test_append_and_queries()
    test_timeout_scaling()
    test_read_eof()
    print("ALL PASS")




