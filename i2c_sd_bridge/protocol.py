# SPDX-FileCopyrightText: 2026 I2C SD Bridge contributors
# SPDX-License-Identifier: MIT

"""protocol — wire constants for ATtiny3224 I2C SD Bridge rev 2 (fw >= 18.7.6).

Byte-for-byte mirror of ``protocol.h`` in the Arduino library.
"""

# ---- Legacy command family (0x01-0x0B, 0x0E) ----
CMD_FILENAME = 0x01  # write: filename bytes; STOP stores path
CMD_WRITE_FILE = 0x02  # write: payload + STOP -> create/overwrite, write, close
CMD_READ_FILE = 0x03  # STOP -> open for read, stream via TX buffers
CMD_APPEND_FILE = 0x04  # write: payload + STOP -> append, write, close
CMD_FILE_SIZE = 0x05  # STOP -> size (4 B LE) in STATUS.result
CMD_FILE_EXISTS = 0x06  # STOP -> 1=exists, 0=not found in STATUS.result
CMD_IS_DIRECTORY = 0x07  # STOP -> 1=directory, 0=not in STATUS.result
CMD_LIST_DIR = 0x08  # STOP -> TX-stream entries: 'F'/'D' + NUL basename + 4 B size LE, 0xFF term (v18.7.6)
CMD_MAKE_DIR = 0x09  # STOP -> create directory at Filename
CMD_REMOVE_DIR = 0x0A  # STOP -> remove empty directory
CMD_REMOVE_FILE = 0x0B  # STOP -> delete file at Filename
CMD_CLOCK_SET = 0x0E  # write: 6 B [Y,M,D,h,m,s]; STOP applies
CMD_VERSION = 0x0F  # read: NUL-free version string ("18.7.6")

# ---- Pin / extension commands ----
CMD_PA5_SET_MODE = 0x10
CMD_PA5_CONTROL = 0x11
CMD_PB2_SET_MODE = 0x12
CMD_PB2_CONTROL = 0x13
CMD_PB3_SET_MODE = 0x14
CMD_PB3_CONTROL = 0x15
CMD_I2C_SET_ADDR = 0x16
CMD_TEMP_READ = 0x17  # read: temperature
CMD_ADC_READ_PA5 = 0x18  # read: 12-bit ADC (PA5)
CMD_ADC_READ_PB3 = 0x19
CMD_PIN_STATE_READ = 0x1C

# ---- Async protocol (rev 2) ----
CMD_STATUS = 0x20  # read: 12-byte status frame
CMD_OPEN_WRITE = 0x21  # write: filename bytes; STOP enqueues OPEN (RDWR, truncate)
CMD_WRITE = 0x22  # write: payload block -> RX buffers
CMD_READ = 0x23  # write: request block; read: drain TX buffer
CMD_CLOSE_FLUSH = 0x24  # write: STOP enqueues CLOSE (flush + close)
CMD_OPEN_READ = 0x25  # write: filename bytes; STOP enqueues OPEN (read-only)
CMD_DIAG = 0x26
CMD_DIAG2 = 0x27
CMD_FORMAT = 0x28  # write: 1 B mode (0=auto, 1=force FAT); STOP enqueues format
CMD_CARD_INFO = 0x29  # read: 24-byte card/volume snapshot (LE always)
CMD_SD_DIAG = 0x2A
CMD_BITBANG_SET_MODE = 0x2B
CMD_BITBANG_BUFFER = 0x2C
CMD_BITBANG_EXECUTE = 0x2D
CMD_BITBANG_CLEAR = 0x2E
CMD_REBOOT = 0x2F  # write: reboot bridge (WDT reset from loop)

# ---- STATUS.state ----
ST_IDLE = 0
ST_ACCEPTED = 1
ST_BUSY_RX = 2
ST_BUSY_SD = 3
ST_TX_READY = 4
ST_COMPLETE = 5
ST_ERROR = 6
ST_OVERFLOW = 7

# ---- STATUS.error ----
ERR_NONE = 0
ERR_NO_FILE = 1
ERR_OPEN = 2
ERR_CARD = 3
ERR_QUEUE = 4
ERR_INVALID = 5
ERR_OVERFLOW = 6

# listDir stream terminator
LIST_END = 0xFF
