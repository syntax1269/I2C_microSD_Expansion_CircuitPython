# Changelog

All notable changes to the CircuitPython host library. Follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-11-08

### Added

- CircuitPython port of `ATtiny3224_I2C_SD_Bridge` `v0.1.28` (Arduino `Wire`).
  Package `i2c_sd_bridge` with `bridge.py` (async core + legacy queries +
  `list_dir` TX-stream + append `0x04`), `protocol.py`, `config.py`.
- Examples: `simpletest.py`, `basic_readwrite.py` (64 KB `D660AF09`),
  `append_and_list.py`.
- Desktop mock (`tests/mock_bridge.py` + `tests/test_local.py`) mirroring
  the bridge STATUS/OPEN/WRITE/READ/CLOSE state machine so CI can prove
  the 64 KB CRC without hardware.
- Dependency: `adafruit-circuitpython-busdevice>=5.2.17`. No `print()` in
  the library; all output is sketch-owned.
