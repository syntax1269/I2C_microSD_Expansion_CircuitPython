# SPDX-FileCopyrightText: 2026 I2C SD Bridge contributors
# SPDX-License-Identifier: MIT

"""sweep_s3 — full performance sweep for ESP32-S3 Super Mini.

Runs 64 KB CRC round-trip at 100 kHz / 400 kHz / 1 MHz plus
legacy battery. Pattern b[i] = (i*7+3)&0xFF, CRC32 must be D660AF09.
"""

import binascii
import gc
import time

import board
import busio

from i2c_sd_bridge import I2CSDBridge

KBYTES = 65536
SPEEDS = (100000, 400000, 1000000)


def roundtrip(bridge, hz, path):
    bridge._scl_hz = hz  # timeout scaling must match bus freq
    t0 = time.monotonic()
    w = bridge.open(path, "w")
    if w is None:
        print(f"RESULT hz={hz} open_w FAIL err={bridge.last_error}")
        return
    # Prebuilt tile per 64B (pattern is periodic in 256B, tile per offset)
    tiles = {}
    for off in range(0, KBYTES, 64):
        tiles[off] = bytes((((off + i) * 7 + 3) & 0xFF) for i in range(64))
    for off in range(0, KBYTES, 64):
        if w.write(tiles[off]) != 64:
            print(f"RESULT hz={hz} write_short off={off} err={bridge.last_error}")
            return
    if not w.close():
        print(f"RESULT hz={hz} close_w FAIL err={bridge.last_error}")
        return
    wms = int((time.monotonic() - t0) * 1000)

    r = bridge.open(path, "r")
    if r is None:
        print(f"RESULT hz={hz} open_r FAIL err={bridge.last_error}")
        return
    crc = 0
    got = 0
    mism = 0
    # Expected stream (same pattern, built once)
    expect = bytes((((i) * 7 + 3) & 0xFF) for i in range(KBYTES))
    t1 = time.monotonic()
    while got < KBYTES:
        data = r.read(min(128, KBYTES - got))
        if not data:
            break
        crc = binascii.crc32(data, crc)
        if data != expect[got : got + len(data)]:
            mism += 1
        got += len(data)
    r.close()
    rms = int((time.monotonic() - t1) * 1000)
    hashv = crc & 0xFFFFFFFF
    ok = got == KBYTES and mism == 0 and hashv == 0xD660AF09
    wk = KBYTES / (wms / 1000.0) / 1024 if wms else 0
    rk = KBYTES / (rms / 1000.0) / 1024 if rms else 0
    print(
        f"RESULT hz={hz} Wms={wms} Rms={rms} WkB={wk:.1f} RkB={rk:.1f} "
        f"got={got} mism={mism} hash={hashv:08X} {'PASS' if ok else 'FAIL'}"
    )


i2c = busio.I2C(board.IO1, board.IO2, frequency=400000)
bridge = I2CSDBridge(i2c, scl_hz=400000, poll_ms=2, flow_poll_ms=1)
print("=== Sweep S3 ===")
if not bridge.begin():
    print("begin FAILED")
    raise SystemExit
st = bridge.read_status()
print(f"STATUS rev={st.rev} state={st.state}")
print(f"version={bridge.version()!r}")
ci = bridge.card_info()
if ci is not None:
    print(f"card mounted={ci.mounted} fat={ci.fat_type} sectors={ci.sector_count} free_clusters={ci.free_clusters}")

print("legacy battery ...")
ok = True
ok &= bridge.mkdir("CPTEST")
print(f"mkdir CPTEST -> {ok}")
print(f"isDir CPTEST -> {bridge.is_directory('CPTEST')}")
print(f"exists CPTEST -> {bridge.exists('CPTEST')}")
w = bridge.open("CPTEST/LEG.BIN", "w")
if w is not None:
    w.write(b"HELLO-WORLD")
    w.close()
f = bridge.open("CPTEST/LEG.BIN", "a")
if f is not None:
    f.write(b"!")
    f.close()
print(f"size LEG.BIN = {bridge.file_size('CPTEST/LEG.BIN')} (expect 12)")
print(f"exists LEG.BIN = {bridge.exists('CPTEST/LEG.BIN')}")
entries = bridge.list_dir("CPTEST")
print(f"list CPTEST = {len(entries)} entries")
for e in entries:
    print(f"  {'D' if e.is_dir else 'F'} {e.name!r} {e.size}")
bridge.remove("CPTEST/LEG.BIN")
bridge.rmdir("CPTEST")
print(f"cleanup mkdir/rmdir -> {bridge.last_error}")

for hz in SPEEDS:
    i2c.deinit()
    time.sleep(0.2)
    i2c = busio.I2C(board.IO1, board.IO2, frequency=hz)
    bridge = I2CSDBridge(i2c, scl_hz=hz, poll_ms=2, flow_poll_ms=1)
    if not bridge.begin():
        print(f"RESULT hz={hz} begin FAIL")
        continue
    gc.collect()
    roundtrip(bridge, hz, "SWEEP64.BIN")
    time.sleep(0.5)

print("=== Sweep S3 done ===")
