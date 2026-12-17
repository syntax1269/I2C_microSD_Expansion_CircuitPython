# Expansion Pins Over Raw I²C

Besides storage, the module exposes spare pins. The board layout decides which
pins are present and which modes each pin accepts. You can drive them as digital
outputs, PWM outputs or inputs, sample PA5/PA4 with the ADC, and persist their
configuration to EEPROM. This page gives the raw commands; the host library
wraps them as `set_pin_mode()` / `write_pin()` / `pwm_write()`.

## Pin layouts

| Layout | Pins (wire slots 0..5) |
|---|---|
| Three-pin | PA5, PB2, PB3 |
| Six-pin | PA5, PA6, PA7, PA0, PA1, PA4 |

Logical pin IDs are `PA5 = 5`, ID `2 = 2`, ID `3 = 3`, `PA0 = 0`, `PA1 = 1`
and `PA4 = 4`. ID `7` is reserved. The names of IDs `2` and `3` depend on the
layout: **PB2** and **PB3** on the three-pin board, **PA6** and **PA7** on the
six-pin board. `PB2_SET_MODE` and `PB3_SET_MODE` are the legacy command names
for IDs `2` and `3`; on a six-pin board they address PA6 and PA7.

## Valid modes per pin

| Logical ID | Three-pin pin | Six-pin pin | Digital out | PWM | Digital in | Pull-up | Analog input | ADC read |
|---|---|---|---|---|---|---|---|---|
| `5` | PA5 | PA5 | yes | yes | yes | yes | yes | yes (`0x18`) |
| `2` | PB2 | PA6 | yes | three-pin only | yes | yes | six-pin only | no |
| `3` | PB3 | PA7 | yes | three-pin only* | yes | yes | six-pin only | no |
| `0` | absent | PA0 | yes | **no** | yes | yes | **no** | no |
| `1` | absent | PA1 | yes | yes | yes | yes | **no** | no |
| `4` | absent | PA4 | yes | yes | yes | yes | yes | yes (`0x34`) |

\* On the three-pin layout PB3 mode `1` is a threshold output, not true timer
PWM: duty `0..127` drives LOW and `128..255` drives HIGH. Use PA5 or PB2 for
real PWM there. On the six-pin layout PA6 and PA7 reject PWM mode `1` and
accept analog-input mode `4`; there is no ADC read command for them in this
protocol.

The capability frame (`CAPABILITIES 0x45`) reports `pin_name_scheme` in byte
`23` and six `pin_valid_modes[]` bitmasks in bytes `24`–`29`, in the same wire
order as `PIN_MODE_READ`. Bit `m` (0..4) means mode `m` is valid; a zero mask
means the pin is absent. The host library reads those bytes and validates modes
before sending a command.

## 1. Set a pin's mode

| Cmd | Name | Payload |
|---|---|---|
| `0x10` | `PA5_SET_MODE` | 1 byte mode |
| `0x12` | `PB2_SET_MODE` (ID 2: PB2 or PA6) | 1 byte mode |
| `0x14` | `PB3_SET_MODE` (ID 3: PB3 or PA7) | 1 byte mode |
| `0x32` | `PA0_SET_MODE` | 1 byte mode |
| `0x35` | `PA1_SET_MODE` | 1 byte mode |
| `0x37` | `PA4_SET_MODE` | 1 byte mode |

Modes: `0` digital output, `1` PWM output, `2` digital input, `3` input with
pull-up, `4` analog input. A mode the pin does not advertise is NACKed by the
module and rejected locally by the library.

```
W [0x10, 0x00]        # PA5 digital output
W [0x12, 0x00]        # ID 2 (PB2 or PA6) digital output
```

Key behaviors:

- The mode takes effect **immediately in RAM**.
- The module **never writes EEPROM on a mode change**. You can change modes as
  often as you like without wearing the EEPROM.
- A redundant "apply" of the mode already in RAM is a no-op on the module.
- A control write to a pin that is not in an output mode is NACKed.

## 2. Drive a pin

| Cmd | Name | Payload |
|---|---|---|
| `0x11` | `PA5_CONTROL` | mode-dependent value |
| `0x13` | `PB2_CONTROL` (ID 2) | mode-dependent value |
| `0x15` | `PB3_CONTROL` (ID 3) | mode-dependent value |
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

| Bit | Logical ID | Pin name |
|---|---|---|
| 0 | `5` | PA5 |
| 1 | `2` | PB2 (three-pin) / PA6 (six-pin) |
| 2 | `3` | PB3 (three-pin) / PA7 (six-pin) |
| 3 | `4` | PA4 |
| 4 | `0` | PA0 |
| 5 | `1` | PA1 |

```
R [0x1C] -> mask         # e.g. 0b001 = PA5 high
```

## 4. Analog input

`R [0x18] -> 2 bytes` returns the 12-bit ADC word from PA5. The six-pin board
adds `R [0x34] -> 2 bytes` for PA4. The ADC uses an internal `1.024 V`
reference, roughly `1 mV` per LSB. An unavailable channel is reported as
`0xFFFF`.

```
R [0x18] -> adc_word (LE)         # PA5, 0..4095, or 0xFFFF if unavailable
R [0x34] -> adc_word (LE)         # PA4, six-pin board only
```

PA6 and PA7 accept analog-input mode `4`, but this protocol has no ADC read
command for them. `R [0x19]` (legacy `ADC_READ_PB3`) always returns `0xFF`.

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
W [0x12, 0x00]        # ID 2 output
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
module — all six addresses are discoverable by the driver.

## 8. Blinking a pin from raw commands

```
W [0x14, 0x00]        # ID 3 (PB3 or PA7) = output
loop:
    W [0x15, 0x01]    # ID 3 high
    delay(200)
    W [0x15, 0x00]    # ID 3 low
    delay(200)
```

For precisely-timed pulses, generating edges over I²C is limited by bus latency.
Use the module-side [bit-bang script engine](Bit-Bang-Engine.md) instead — it runs
on the module and needs no host involvement.

## See also

- [Bit-Bang Engine](Bit-Bang-Engine.md) — timed pin edges and WS2812B
- [Protocol Reference](Protocol-Reference.md#expansion-pins-and-housekeeping) — command table
- [Error Codes](Error-Codes.md)
