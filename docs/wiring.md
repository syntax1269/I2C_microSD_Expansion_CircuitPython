# Wiring Guide

The module needs four connections. It translates bus logic levels, so no external
level shifter is required.

**Where to buy:** the assembled [I²C microSD Expansion Module](https://www.tindie.com/products/uniquediscoveries/i2c-microsd-expansion-module/) is available from Unique Discoveries on Tindie.

## Basic connection

| Board pin | Module pin |
|---|---|
| SDA | SDA |
| SCL | SCL |
| GND | GND |
| 3.3 V **or** 5 V | Power (choose one) |

- Power from **5 V or 3.3 V, never both**. Use a short, decoupled lead — the SD
  card draws short current peaks during writes.
- The module has **3.3 kΩ pull-ups** fitted. Remove them via the underside trace
  cut if your host provides its own.
- Expansion pins are 3.3 V logic; a 5 V WS2812B strip needs a level shifter on
  DIN.

## Creating the bus

Pass the pins you wired to `busio.I2C(scl, sda, frequency=...)`. Common examples:

```python
import board, busio

# Boards that expose named SCL/SDA
i2c = busio.I2C(board.SCL, board.SDA, frequency=400000)

# ESP32-S3: IO1 = SCL, IO2 = SDA
i2c = busio.I2C(board.IO1, board.IO2, frequency=400000)

# RP2040: GP1 = SCL, GP0 = SDA
i2c = busio.I2C(board.GP1, board.GP0, frequency=1000000)
```

Then create the library object on that bus:

```python
from i2c_microsd_module import I2CmicroSD
microSDexp = I2CmicroSD(i2c, address=0x6E)
```

The clock is a property of the controller, not of the module: the library never
changes it and reads `i2c.frequency` for timeout scaling. Set the speed on
`busio.I2C(...)` once; every module instance on the bus uses the same value.
Pass `scl_hz=` only when the bus cannot report its frequency.

## Raspberry Pi hosts (clock stretching)

The module uses standard I²C clock stretching (a few microseconds per byte).
Raspberry Pi hosts built on the **Broadcom BSC** peripheral
(**BCM2835–BCM2711**, Pi 1/2/3/4 and matching Compute Modules) have a **silicon
bug** that can corrupt transactions when a slave stretches the clock. Add
`dtoverlay=i2c-gpio` to `/boot/config.txt` (`/boot/firmware/config.txt` on
Bookworm) and reboot to use the bit-banged bus, or use a Pi 5, whose RP1
southbridge uses Synopsys DesignWare I²C and is unaffected. See
[Clock stretching and Raspberry Pi hosts](../wiki/Protocol-Reference.md#clock-stretching-and-raspberry-pi-hosts).

## Expansion pins

The board layout determines the pin names and valid modes. Read them from the
`CAPABILITIES` frame (`capabilities()`), not from the logical ID alone.

| Logical ID | Three-pin layout | Six-pin layout | Valid modes |
|---|---|---|---|
| `5` | PA5 | PA5 | all five modes; ADC read (`0x18`) |
| `2` | PB2 | PA6 | three-pin: digital + PWM; six-pin: digital + analog input, no PWM |
| `3` | PB3 | PA7 | three-pin: digital + threshold PWM; six-pin: digital + analog input, no PWM |
| `0` | absent | PA0 | digital only |
| `1` | absent | PA1 | digital + PWM |
| `4` | absent | PA4 | all five modes; ADC read (`0x34`) |

ID `7` is reserved. Modes are `0` digital output, `1` PWM output, `2` digital
input, `3` input with pull-up and `4` analog input. PA6 and PA7 accept analog
input mode but have no ADC read command in this protocol. Import the IDs from
`i2c_microsd_module.protocol` as `MICROSDEXP_PIN_PA5`, `MICROSDEXP_PIN_PB2`,
`MICROSDEXP_PIN_PB3`, `MICROSDEXP_PIN_PA0`, `MICROSDEXP_PIN_PA1` and
`MICROSDEXP_PIN_PA4`.

## Before you start

If the card is unformatted or unknown, call `format(0)` once from your sketch —
the module rebuilds the filesystem in place, with no PC. Mode `0` selects
FAT16/FAT32 on cards up to 32 GiB and exFAT above 32 GiB; `format(1)` forces
FAT and `format(2)` forces exFAT (card at least 512 MiB). Then verify the module
answers at `0x6E` with an I²C scanner, and check `version()` / `card_info()`
from code before writing anything. See [Expansion Pins](../wiki/Expansion-Pins.md)
for raw pin commands.
