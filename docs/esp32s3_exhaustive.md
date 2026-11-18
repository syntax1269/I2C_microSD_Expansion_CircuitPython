# Exhaustive command-table test — ESP32-S3 Super Mini

> This run (firmware 18.7.6) also proved the bit-bang command set the
> CircuitPython pin/NeoPixel API depends on: `0x2B` SET_MODE, `0x2C` BUFFER,
> `0x2D` EXECUTE and `0x2E` CLEAR all ACK. See `docs/metrics.md` for the
> performance picture by FAT type and card type.

Port of ESP32 bench `afulltest` (52 checks). Hardware run 2026-11-08 on
Generic ESP32S3 Supermini, CircuitPython 11.0.0-alpha.2, 400 kHz,
64 KB round-trip, I²C microSD Expansion microSDexp.

## Results: 53/53 PASS

```
[01] 0x0F VERSION            PASS 18.7.6
[02] 0x17 TEMP_READ          PASS ~295 K
[03] 0x18 ADC_READ_PA5       PASS 4095
[04] 0x19 ADC_READ_PB3       PASS ff
[05] 0x1C PIN_STATE_READ     PASS mask=0x00
[06] 0x20 STATUS             PASS state=5
[07] 0x29 CARD_INFO          PASS mounted=1 fat=16 sck=5000k
[08] 0x2A SD_DIAG            PASS shipping zeros
[09] 0x26 DIAG               PASS n=0 (shipping)
[10] 0x27 DIAG2              PASS n=0 (shipping)
[11] 0x10 PA5_SET_MODE       PASS 0-4 ACK, 5 NACK
[12] 0x11 PA5_CONTROL        PASS
[13] 0x12 PB2_SET_MODE       PASS
[14] 0x13 PB2_CONTROL        PASS
[15] 0x14 PB3_SET_MODE       PASS
[16] 0x15 PB3_CONTROL        PASS
[17] 0x0E CLOCK_SET          PASS 6B ACK, 7B NACK
[18] 0x21 OPEN_WRITE         PASS FullCmd.BIN (64 KB)
[19] 0x22 WRITE              PASS sent=65536
[20] 0x25 OPEN_READ          PASS
[21] 0x23 READ               PASS recv=65536 hash=D660AF09
[22] 0x24 CLOSE_FLUSH        PASS
[23] 0x09 MAKE_DIR           PASS
[24] 0x08 LIST_DIR           PASS
[25] 0x07 IS_DIRECTORY       PASS
[26] 0x01 FILENAME           PASS 260B NACK
[27] 0x02 WRITE_FILE         PASS 64B
[28] 0x06 FILE_EXISTS        PASS
[29] 0x06 FILE_EXISTS-miss   PASS
[30] 0x05 FILE_SIZE          PASS 64
[31] 0x07 IS_DIRECTORY-file  PASS
[32] 0x04 APPEND_FILE        PASS 32B
[33] 0x05 FILE_SIZE-append   PASS 96
[34] 0x03 READ_FILE          PASS
[35] 0x03 READ_FILE-content  PASS p1+p2
[36] 0x0B REMOVE_FILE        PASS
[37] 0x0A REMOVE_DIR         PASS
[38] 0x28 FORMAT-gate        PASS mode 2 NACK
[39] 0x28 FORMAT-submit      PASS mode 0
[40] 0x28 FORMAT             PASS mounted=True
[41] 0x29 FORMAT-sanity      PASS 1KB post-format
[42] 0x2E BITBANG_CLEAR-pre  PASS
[43] 0x2B BITBANG_SET_MODE   PASS PA5=5
[44] 0x2C BITBANG_BUFFER     PASS
[45] 0x2D BITBANG_EXECUTE    PASS SCRIPT
[46] 0x2E BITBANG_CLEAR      PASS
[47] 0x16 I2C_SET_ADDR-invalid PASS 0x00 NACK
[48] 0x16 I2C_SET_ADDR       PASS ->0x6A
[49] 0x16 I2C_SET_ADDR-verify6A PASS 18.7.6
[50] 0x16 I2C_SET_ADDR-restore PASS ->0x6E
[51] 0x16 I2C_SET_ADDR-restore2 PASS 18.7.6
[52] 0x2F REBOOT             PASS
[53] 0x2F REBOOT-verify      PASS 18.7.6
=== FULLCMD PASS all 53 checks ===
```

Extra check vs harness: [51] split into restore + restore2 (address
follow check), so 53 vs harness 52.

## Harness parity

* `afulltest` equivalent — 53/53 at 400 kHz (ESP32 bench: 52/52 @ 100k/400k/1MHz).
* `alegtest` — covered (checks 23-37 + 17 in original minus raw diag).
* `alistdir` — covered via `list_dir` in `append_and_list` + `exhaustive` 0x08.
* `aabrupt` (7 s silence recovery) — see `examples/abrupt_s3.py` (next step).
* `aspeed` (64 KB) — see `docs/esp32s3_sweep.md` (100k/400k/1MHz).

## Bug found & fixed

`set_address()` and `begin()` mutated `I2CDevice.device_address`,
which does not exist on the CircuitPython built-in `I2CDevice`
(C implementation, no `__dict__`). Address change now recreates the
device object. Without the fix, `I2C_SET_ADDR-verify6A` fails (host
stays at 0x6E after the module moves to 0x6A).




