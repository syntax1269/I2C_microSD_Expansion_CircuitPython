# Changelog

All notable changes to the CircuitPython host library for the I²C microSD Expansion. Follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-11-08

### Added

- CircuitPython port of the I²C microSD Expansion Arduino host library `v0.1.28`.
  Package `i2c_microsd_module` with `module.py` (async core + legacy queries +
  `list_dir` TX-stream + append `0x04`), `protocol.py`, `config.py`.
- Examples: `simpletest.py`, `basic_readwrite.py` (64 KB `D660AF09`),
  `append_and_list.py`.
- Desktop mock (`tests/mock_module.py` + `tests/test_local.py`) mirroring
  the module STATUS/OPEN/WRITE/READ/CLOSE state machine so CI can prove
  the 64 KB CRC without hardware.
- Dependency: `adafruit-circuitpython-busdevice>=5.2.17`. No `print()` in
  the library; all output is sketch-owned.




