# I²C microSD Expansion — CircuitPython Host Library

**SD-card storage for any CircuitPython board over just 2 wires (I²C).**

The I²C microSD Expansion module gives your CircuitPython board full FAT file
storage on a micro-SD card — create, append, list, and stream files — without
running a FAT stack, SPI driver, or level shifter on your host. The module
owns the card; your code speaks plain I²C.

## 1. What it does

| You want… | Without the module | With the module |
|---|---|---|
| Write a file | FAT library + SPI + 4+ pins + shifter | `module.open("log.csv", "a") → write() → close()` |
| Read a file | Same, plus RAM for buffers | `module.open("data.bin", "r") → read()` |
| List a directory | FAT directory parsing | `module.list_dir("/")` returns entries |
| Check card info | Mount volume, read CSD | `module.card_info()` returns capacity + FAT type |
| Long filenames | LFN support adds code size | Works out of the box (259 char paths) |

One file is open at a time (by design). `close()` waits until the data is
actually committed to the card — no surprises on power-off.

## 2. Quick start

```python
import board, busio
from i2c_microsd_module import I2CmicroSD

# ESP32-S3 Super Mini: IO1=SCL, IO2=SDA (RP2040: GP1/GP0)
i2c = busio.I2C(board.IO1, board.IO2, frequency=400000)
module = I2CmicroSD(i2c, scl_hz=400000)

if not module.begin():
    raise SystemExit("module not found")

# Write a file
f = module.open("HELLO.TXT", "w")
f.write(b"HELLO-WORLD")
f.close()

# Read it back
r = module.open("HELLO.TXT", "r")
print(r.read(32))  # b'HELLO-WORLD'
r.close()
```

The module answers at I²C address `0x6E` by default. Use
`I2CmicroSD(i2c, address=..., scl_hz=...)` to set a different address or
clock (100 kHz / 400 kHz / 1 MHz).

## 3. Install

1. Copy `i2c_microsd_module/` into `lib/` on your `CIRCUITPY` drive.
2. `adafruit_bus_device` is built into CircuitPython >= 6.3 — if your board
   lacks `lib/adafruit_bus_device/`, add it from the official bundle.
3. Save your sketch as `code.py` (or `*.py`).

**Bundle** (for library authors / a single zip):

```sh
pip install circuitpython-build-tools==1.21.0
circuitpython-build-tools pyproject.toml --library-depth 1 --frozen -o bundles
```

Produces `bundles/i2c_microsd_module-py-v0.1.0.zip`. Copy the
`lib/i2c_microsd_module/` inside onto the `CIRCUITPY` drive.

## 4. Wiring

Connect your board to the module with just 4 wires:

| Board | module |
|---|---|
| SDA | SDA |
| SCL | SCL |
| GND | GND |
| 3.3 V or 5 V | Power (one only, never both) |

- **No external level shifter** — the module handles 3.3 V / 5 V logic.
- **Pull-ups:** 3.3k fitted on module (disable via underside trace cut if host supplies its own); 3.3k chosen over 4.7k for FM+ (1 MHz) I2C. — use your host/MCU internal pull-ups.
- **Power: 5 V *or* 3.3 V, pick one** — never tie both to the same bus.

### ESP32-S3 Super Mini (validated)

| Wire | ESP32-S3 Super Mini | module |
|---|---|---|
| SDA | IO2 (`board.IO2`) | SDA |
| SCL | IO1 (`board.IO1`) | SCL |
| GND | GND | GND |
| Power | 3V3 (or 5 V — choose one) | Power (one only) |

## 5. API reference

### `I2CmicroSD(i2c, address=0x6E, scl_hz=400000, ...)`

Create a module instance. `i2c` is a `busio.I2C` bus you create and own.
`address` is the I²C address (default `0x6E`). `scl_hz` feeds timeout scaling.

```python
module = I2CmicroSD(i2c, address=0x6E, scl_hz=400000)
```

Or use the convenience builder:

```python
module = I2CmicroSD.from_bus(i2c, address=0x6E)
```

### `begin()`

Probe the module on the I²C bus. Returns `True` when the module responds.

```python
if not module.begin():
    raise SystemExit("module not found")
```

### `open(path, mode)`

Open a file. Mode is `"r"` (read), `"w"` (write/create), or `"a"` (append).
Returns a `ModuleFile` or `None`.

```python
f = module.open("data.log", "w")
f.write(b"sensor reading\n")
f.close()

r = module.open("data.log", "r")
print(r.read(64))
r.close()
```

### `ModuleFile.write(data)` / `read(n)`

Read or write bytes to the open file. Writes are flow-paced automatically.

```python
f.write(b"hello world")
data = r.read(128)
```

### `ModuleFile.sync()` / `close()`

`sync()` waits until all written bytes are committed to the card.
`close()` closes the file (and syncs if writing).

### `exists(path)` / `file_size(path)` / `is_directory(path)`

Query the card without opening a file.

```python
if module.exists("data.bin"):
    sz = module.file_size("data.bin")
    if not module.is_directory("data.bin"):
        # it's a file
```

### `mkdir(path)` / `rmdir(path)` / `remove(path)`

Create directories, remove empty directories, or delete files.

```python
module.mkdir("logs")
module.remove("temp.tmp")
```

### `list_dir(path, max_entries=64)`

List a directory. Returns a list of `DirEntry` (name, size, is_dir).

```python
entries = module.list_dir("/", max_entries=32)
for e in entries:
    kind = "D" if e.is_dir else "F"
    print(f"{kind} {e.name} {e.size}")
```

### `version()` / `temperature_k()` / `adc_pa5()` / `card_info()`

Read module status and card information.

```python
ver = module.version()           # version string
temp = module.temperature_k()    # die temperature raw
adc  = module.adc_pa5()          # PA5 ADC raw

info = module.card_info()        # mounted, FAT type, sectors, free clusters
```

### `set_clock_time(...)` / `reboot()` / `format(mode)`

Set the module clock, reboot the module, or format the card (destructive).

### `last_error` / `file_open`

Check the last error code or whether a file is currently open.

```python
if module.last_error != 0:
    # handle error
if module.file_open:
    module.close()
```

## 6. Examples

| Example | What it demonstrates |
|---|---|
| `basic_readwrite.py` | 64 KB round-trip with CRC verification |
| `append_and_list.py` | Append writes, directory listing, queries |
| `simpletest.py` | module probe, version, card info, temperature |
| `sweep_s3.py` | Performance sweep at 100k / 400k / 1 MHz |
| `exhaustive_s3.py` | Full command table test |
| `abrupt_s3.py` | Survive mid-write power loss |

## 7. Error codes

| Code | Meaning |
|---|---|
| 0 `OK` | No error |
| 1 `NO_MODULE` | module not responding |
| 2 `NO_FILE` | No file open |
| 3 `OPEN_FAIL` | Open rejected |
| 4 `CARD_ERR` | Card/filesystem error |
| 5 `QUEUE_FULL` | module queue full |
| 6 `INVALID` | Bad argument |
| 7 `OVERFLOW` | module buffers full |
| 8 `TIMEOUT` | Operation timed out |

## 8. License

MIT. Not affiliated with the SD Association.


