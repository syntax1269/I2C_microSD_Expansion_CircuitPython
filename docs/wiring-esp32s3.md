# Wiring — ESP32-S3 Super Mini → ATtiny3224 I2C SD Bridge

Direct hookup. The bridge PCB carries its own 5 V / 3.3 V level handling
lv bridge rail = 3.3 V native SD + 3.3 V logic. Host hookup is **direct**
(`SDA↔SDA`, `SCL↔SCL`, common `GND`). **Do not add a discrete level
shifter.** The ESP32-S3 is 3.3 V logic, so it mates 1:1.

## Wiring

| Wire | ESP32-S3 Super Mini | Bridge (ATtiny3224) |
|---|---|---|
| SDA | **IO2** (`board.IO2`) | **PA2** (SDA) |
| SCL | **IO1** (`board.IO1`) | **PA3** (SCL) |
| GND | **GND** | **GND** |
| Power | **3V3** | bridge **3V3** rail |

Single USB supply: ESP32-S3 Super Mini powered by USB-C; bridge powered
from the Super Mini **3V3** pin (the bridge rail is 3.3 V native — do not
feed 5 V into the 3V3 pin). Common ground is mandatory.

**Pull-ups (one set total):** `4.7 kΩ` SDA→3V3 and SCL→3V3 (use `2.4 kΩ`
for 1 MHz). The ESP32-S3's internal pull-ups alone are too weak at
400 kHz–1 MHz.

## Why IO1 / IO2

* IO1 and IO2 are **safe** ESP32-S3 pins (no boot strapping, no FSPI/
  flash duties, side-header exposed).
* Avoid: **IO0** (BOOT), **IO3** (JTAG strap), **IO9–IO14** (FSPI mux),
  **IO19/IO20** (native USB), **IO43/IO44** (default UART), **IO26–IO32**
  (flash), **IO45/IO46** (VDD_SPI / boot straps), **IO48** (on-board LED).
* Any safe pair works — CircuitPython `busio.I2C` accepts arbitrary GP
  pins. If IO1/IO2 are taken, `IO8` (SDA) + `IO7` (SCL) is an equivalent
  safe alternative.

## CircuitPython code

Board target: **Generic ESP32S3 Supermini** on circuitpython.org.

```python
import board
import busio
from i2c_sd_bridge import I2CSDBridge

# SCL = IO1, SDA = IO2. Frequency drives the bus;
# scl_hz only feeds timeout scaling in the library.
i2c = busio.I2C(board.IO1, board.IO2, frequency=400000)
bridge = I2CSDBridge(i2c, scl_hz=400000)  # device 1 @ 0x6E
bridge.begin()

f = bridge.open("HELLO.TXT", "w")
f.write(b"HELLO-WORLD")
f.close()
```

For 1 MHz: `frequency=1000000` and `scl_hz=1000000` (Fm+ on ESP32-S3).
Verified speeds on the Arduino bench: Sm 100 kHz / Fm 400 kHz / Fm+ 1 MHz.

Flashing note: the Super Mini uses **native USB** (no USB-serial chip).
Hold **BOOT** while plugging in USB to enter ROM download mode if the
`CIRCUITPY` drive does not appear.
