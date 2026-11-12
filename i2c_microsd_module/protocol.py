# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""protocol — wire constants for I²C microSD Expansion rev 2 (fw >= 18.7.6).

Byte-for-byte mirror of ``protocol.h`` in the Arduino library.
"""

# ---- Legacy command family (0x01-0x0B, 0x0E) ----
MODULE_CMD_FILENAME = 0x01  # write: filename bytes; STOP stores path
MODULE_CMD_WRITE_FILE = 0x02  # write: payload + STOP -> create/overwrite, write, close
MODULE_CMD_READ_FILE = 0x03  # STOP -> open for read, stream via TX buffers
MODULE_CMD_APPEND_FILE = 0x04  # write: payload + STOP -> append, write, close
MODULE_CMD_FILE_SIZE = 0x05  # STOP -> size (4 B LE) in STATUS.result
MODULE_CMD_FILE_EXISTS = 0x06  # STOP -> 1=exists, 0=not found in STATUS.result
MODULE_CMD_IS_DIRECTORY = 0x07  # STOP -> 1=directory, 0=not in STATUS.result
MODULE_CMD_LIST_DIR = 0x08  # STOP -> TX-stream entries: 'F'/'D' + NUL basename + 4 B size LE, 0xFF term (v18.7.6)
MODULE_CMD_MAKE_DIR = 0x09  # STOP -> create directory at Filename
MODULE_CMD_REMOVE_DIR = 0x0A  # STOP -> remove empty directory
MODULE_CMD_REMOVE_FILE = 0x0B  # STOP -> delete file at Filename
MODULE_CMD_CLOCK_SET = 0x0E  # write: 6 B [Y,M,D,h,m,s]; STOP applies
MODULE_CMD_VERSION = 0x0F  # read: NUL-free version string ("18.7.6")

# ---- Pin / extension commands ----
MODULE_CMD_PA5_SET_MODE = 0x10
MODULE_CMD_PA5_CONTROL = 0x11
MODULE_CMD_PB2_SET_MODE = 0x12
MODULE_CMD_PB2_CONTROL = 0x13
MODULE_CMD_PB3_SET_MODE = 0x14
MODULE_CMD_PB3_CONTROL = 0x15
MODULE_CMD_I2C_SET_ADDR = 0x16
MODULE_CMD_TEMP_READ = 0x17  # read: temperature
MODULE_CMD_ADC_READ_PA5 = 0x18  # read: 12-bit ADC (PA5)
MODULE_CMD_ADC_READ_PB3 = 0x19
MODULE_CMD_PIN_STATE_READ = 0x1C

# ---- Async protocol (rev 2) ----
MODULE_CMD_STATUS = 0x20  # read: 12-byte status frame
MODULE_CMD_OPEN_WRITE = 0x21  # write: filename bytes; STOP enqueues OPEN (RDWR, truncate)
MODULE_CMD_WRITE = 0x22  # write: payload block -> RX buffers
MODULE_CMD_READ = 0x23  # write: request block; read: drain TX buffer
MODULE_CMD_CLOSE_FLUSH = 0x24  # write: STOP enqueues CLOSE (flush + close)
MODULE_CMD_OPEN_READ = 0x25  # write: filename bytes; STOP enqueues OPEN (read-only)
MODULE_CMD_DIAG = 0x26
MODULE_CMD_DIAG2 = 0x27
MODULE_CMD_FORMAT = 0x28  # write: 1 B mode (0=auto, 1=force FAT); STOP enqueues format
MODULE_CMD_CARD_INFO = 0x29  # read: 24-byte card/volume snapshot (LE always)
MODULE_CMD_SD_DIAG = 0x2A
MODULE_CMD_BITBANG_SET_MODE = 0x2B
MODULE_CMD_BITBANG_BUFFER = 0x2C
MODULE_CMD_BITBANG_EXECUTE = 0x2D
MODULE_CMD_BITBANG_CLEAR = 0x2E
MODULE_CMD_REBOOT = 0x2F  # write: reboot module (WDT reset from loop)

# ---- STATUS.state ----
MODULE_ST_IDLE = 0
MODULE_ST_ACCEPTED = 1
MODULE_ST_BUSY_RX = 2
MODULE_ST_BUSY_SD = 3
MODULE_ST_TX_READY = 4
MODULE_ST_COMPLETE = 5
MODULE_ST_ERROR = 6
MODULE_ST_OVERFLOW = 7

# ---- STATUS.error ----
MODULE_ERR_NONE = 0
MODULE_ERR_NO_FILE = 1
MODULE_ERR_OPEN = 2
MODULE_ERR_CARD = 3
MODULE_ERR_QUEUE = 4
MODULE_ERR_INVALID = 5
MODULE_ERR_OVERFLOW = 6

# listDir stream terminator
LIST_END = 0xFF




