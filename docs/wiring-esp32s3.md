# Wiring — ESP32-S3 Super Mini → I²C microSD Expansion module

Direct hookup. The module PCB carries its own 5 V / 3.3 V level handling
(NVT2002 bidirectional shifter); 3.3k pull-up resistors are fitted on the module (disable via underside trace cut);
module (disable via underside trace cut); use your host/MC internal pull-ups. Host hookup is **direct** (`SDA↔SDA`, `SCL↔SCL`,
common `GND`). **Do not add a discrete level shifter and do not add
external pull-ups.** The ESP32-S3 is 3.3 V logic, so it mates 1:1.

## Wiring

| Wire | ESP32-S3 Super Mini | module () |
|---|---|---|
| SDA | **IO2** (`board.IO2`) | **PA2** (SDA) |
| SCL | **IO1** (`board.IO1`) | **PA3** (SCL) |
| GND | **GND** | **GND** |
| Power (OR) | **3V3** (or 5 V — choose one) | module **5V *or* 3.3V in** |

Single USB supply: ESP32-S3 Super Mini powered by USB-C; module powered
from the Super Mini **3V3** pin (3.3 V direct feed — the HMIC5225 regulator
idles via reverse-leakage protection). Never feed 5 V into the 3.3 V net,
and never apply 5 V and 3.3 V power at the same time. Common ground is
mandatory. **Power is 5V *or* 3.3V, pick one, not both** — this bench used
the 3.3 V path; a 5 V host uses the regulator path the same way.

**Pull-ups: 3.3k fitted on module** — use host/MC internal pull-ups (disable via underside trace cut if host supplies its own). Add no external pull-ups.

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
from i2c_microsd_module import I2CmicroSD

# SCL = IO1, SDA = IO2. Frequency drives the bus;
# scl_hz only feeds timeout scaling in the library.
i2c = busio.I2C(board.IO1, board.IO2, frequency=400000)
microSDexp = I2CmicroSD(i2c, scl_hz=400000)  # device 1 @ 0x6E
microSDexp.begin()

f = microSDexp.open("HELLO.TXT", "w")
f.write(b"HELLO-WORLD")
f.close()
```

For 1 MHz: `frequency=1000000` and `scl_hz=1000000` (Fm+ on ESP32-S3).
Verified speeds on the Arduino bench: Sm 100 kHz / Fm 400 kHz / Fm+ 1 MHz.

Flashing note: the Super Mini uses **native USB** (no USB-serial chip).
Hold **BOOT** while plugging in USB to enter ROM download mode if the
`CIRCUITPY` drive does not appear.




