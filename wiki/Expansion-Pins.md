# Expansion Pins Over Raw I²C

Besides storage, the module exposes spare pins. Up to six are available —
**PA5**, **PB2**, **PB3**, **PA0**, **PA1** and **PA4** — depending on your board
variant. You can drive them as digital outputs or PWM, read their state,
sample PA5/PA4 with the ADC, and persist their configuration to EEPROM. This
page gives the raw commands; the host libraries wrap them as
`set_pin_mode()` / `write_pin()` / `pwm_write()`.

## Pin IDs vs. connector pins

| Signal | Pin ID | Digital | PWM | ADC |
|---|---|---|---|---|
| PA5 | `5` | yes | yes | yes |
| PB2 | `2` | yes | yes | no |
| PB3 | `3` | yes | threshold-only* | no |
| PA0 | `0` | yes | **no** | no |
| PA1 | `1` | yes | yes | no |
| PA4 | `4` | yes | yes | yes |

\* PB3 mode `1` is a threshold output, not true timer PWM: duty `0..127`
drives LOW and `128..255` drives HIGH. Use PA5, PB2, PA1 or PA4 for real PWM.

Pin IDs are the module port numbers, **not** the expansion-connector pin positions.
ID `7` is reserved.

## 1. Set a pin's mode

| Cmd | Name | Payload |
|---|---|---|
| `0x10` | `PA5_SET_MODE` | 1 byte mode |
| `0x12` | `PB2_SET_MODE` | 1 byte mode |
| `0x14` | `PB3_SET_MODE` | 1 byte mode |
| `0x32` | `PA0_SET_MODE` | 1 byte mode (digital only) |
| `0x35` | `PA1_SET_MODE` | 1 byte mode |
| `0x37` | `PA4_SET_MODE` | 1 byte mode |

Mode `0` = digital output, `1` = PWM output. A PWM request on PA0 is NACKed.

```
W [0x12, 0x00]        # set PB2 to digital output
```

Key behaviors:

- The mode takes effect **immediately in RAM**.
- The module **never writes EEPROM on a mode change**. You can change modes as
  often as you like without wearing the EEPROM.
- A redundant "apply" of the mode already in RAM is a no-op on the module.
- A control write to a pin that is not in output mode is NACKed.

## 2. Drive a pin

| Cmd | Name | Payload |
|---|---|---|
| `0x11` | `PA5_CONTROL` | mode-dependent value |
| `0x13` | `PB2_CONTROL` | mode-dependent value |
| `0x15` | `PB3_CONTROL` | mode-dependent value |
| `0x33` | `PA0_CONTROL` | level (digital only) |
| `0x36` | `PA1_CONTROL` | level or PWM duty |
| `0x38` | `PA4_CONTROL` | level or PWM duty |

In digital-output mode the control value is the level: `0` = low, `1` = high
(any non-zero is treated as high). In PWM mode the same byte is the duty
`0..255` (`0` off, `255` full).

```
W [0x10, 0x00]        # PA5 = digital output
W [0x11, 0x01]        # PA5 = high
W [0x11, 0x00]        # PA5 = low

W [0x35, 0x01]        # PA1 = PWM output
W [0x36, 0x80]        # PA1 = 128/255 duty (~50%)
```

## 3. Read pin state

`R [0x1C] -> 1 byte`, a bitmask of the current pin levels:

| Bit | Pin |
|---|---|
| 0 | PA5 |
| 1 | PB2 |
| 2 | PB3 |
| 3 | PA4 |
| 4 | PA0 |
| 5 | PA1 |

```
R [0x1C] -> mask         # e.g. 0b001 = PA5 high
```

## 4. Analog input

`R [0x18] -> 2 bytes` returns the 12-bit ADC word from PA5. The extended board
adds `R [0x34] -> 2 bytes` for PA4. The ADC uses an internal `1.024 V`
reference, roughly `1 mV` per LSB. An unavailable channel is reported as
`0xFFFF`.

```
R [0x18] -> adc_word (LE)         # PA5, 0..4095, or 0xFFFF if unavailable
R [0x34] -> adc_word (LE)         # PA4, extended board only
```

`R [0x19]` (PB3 ADC) always returns `0xFF` — that pin has no ADC on that pin.

## 5. Temperature

`R [0x17] -> 2-byte integer Kelvin (LE)`. This is the module die temperature
rounded to whole kelvin — **not** an ADC count and not a fixed-point value. The
host libraries expose it as `temperature_k()` / `temperatureK()`; subtract 273.15
for degrees Celsius (e.g. `294` ≈ 21 °C).
In the host libraries both the temperature and PA5 ADC calls use `0xFFFF`
as their error/unavailable sentinel.

## 6. Persist configuration to EEPROM

`W [0x1A]` with **no payload** (STOP only) writes the current pin modes **and the
I²C address** to the module's EEPROM so they survive reset/power loss.

```
W [0x10, 0x00]        # PA5 output
W [0x12, 0x00]        # PB2 output
...                    # final configuration
W [0x1A]              # persist once, at teardown
```

Because applies are RAM-only, call `0x1A` once when the configuration is final.
A redundant save (nothing changed since the last) is a harmless no-op. Expect a
brief NVM stall (~3 ms) while the EEPROM writes.

## 7. Change the module's I²C address

`W [0x16, addr]` changes the module's address live, applied from STOP. Valid
addresses are `0x6A`–`0x6F`. Persist the new address with `0x1A` so it survives a
reset.

```
W [0x16, 0x6C]        # module answers at 0x6C from now on
W [0x1A]              # persist it
```

Remember to update the address your master uses afterwards, and keep track of the
module — all six addresses are discoverable by the Qwiic driver.

## 8. Blinking a pin from raw commands

```
W [0x14, 0x00]        # PB3 = output
loop:
    W [0x15, 0x01]    # PB3 high
    delay(200)
    W [0x15, 0x00]    # PB3 low
    delay(200)
```

For precisely-timed pulses, generating edges over I²C is limited by bus latency.
Use the module-side [bit-bang script engine](Bit-Bang-Engine.md) instead — it runs
on the module and needs no host involvement.

## See also

- [Bit-Bang Engine](Bit-Bang-Engine.md) — timed pin edges and WS2812B
- [Protocol Reference](Protocol-Reference.md#expansion-pins-and-housekeeping) — command table
- [Error Codes](Error-Codes.md)
