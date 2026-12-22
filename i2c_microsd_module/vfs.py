# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""vfs — filesystem-style facade over the CircuitPython I2CmicroSD driver.

CircuitPython has no pluggable ``vfs.mount()`` API. This module exposes the
same VFS-style surface used by the MicroPython adapter (``mount``, ``umount``,
``open``, ``ilistdir``/``listdir``, ``stat``, ``statvfs``, ``mkdir``,
``remove``, ``rmdir`` and ``ioctl``) plus a standard file-like handle. It keeps
the module's single-open-file limit and maps driver results to ``OSError``.

Only file mode (storage mode 0) is supported. While the module is in raw block
mode the module file API is disabled and the host owns the card; do not use
this facade and a host-mounted filesystem at the same time. Unmount and sync a
host filesystem before switching back to file mode. ``rename`` is unavailable
until firmware rename exists; timestamps are reported as zero until metadata
support exists.
"""

ENOENT = 2
EIO = 5
EINVAL = 22
EMFILE = 24
EROFS = 30
ENOTSUP = 95

_S_IFDIR = 0x4000
_S_IFREG = 0x8000


class _I2CFile:
    """File-like handle returned by :meth:`I2CmicroSDVfs.open`."""

    def __init__(self, vfs, inner, path, mode, size=None):
        self._vfs = vfs
        self._inner = inner
        self._path = path
        self._mode = mode
        self._readable = mode in ("r", "rb")
        self._writable = mode in ("w", "wb", "a", "ab")
        self._closed = False
        self._size = size
        self._pos = 0

    @property
    def closed(self):
        return self._closed

    @property
    def name(self):
        return self._path

    @property
    def mode(self):
        return self._mode

    def _check_open(self):
        if self._closed:
            raise OSError(EINVAL, "I/O operation on closed file")

    def readable(self):
        return self._readable and not self._closed

    def writable(self):
        return self._writable and not self._closed

    def read(self, size=-1):
        if self._closed or not self._readable:
            if self._closed:
                self._check_open()
            raise OSError(9, "file is not readable")
        if self._size is not None:
            remaining = self._size - self._pos
            if remaining <= 0:
                return b""
            if size is None or size < 0 or size > remaining:
                size = remaining
        if size == 0:
            return b""
        if size is None or size < 0:
            chunks = []
            while True:
                part = self._inner.read(256)
                if not part:
                    break
                chunks.append(bytes(part))
                self._pos += len(part)
            return b"".join(chunks)
        data = self._inner.read(size)
        self._pos += len(data)
        return data

    def readinto(self, buf):
        data = self.read(len(buf))
        n = len(data)
        buf[:n] = data
        return n

    def write(self, data):
        self._check_open()
        if not self._writable:
            raise OSError(9, "file is not writable")
        if isinstance(data, str):
            data = data.encode("utf-8")
        elif type(data) is not bytes and not isinstance(data, bytearray):
            data = bytes(data)
        if not data:
            return 0
        n = self._inner.write(data)
        if n != len(data):
            raise OSError(EIO, "short write")
        return len(data)

    def flush(self):
        self._check_open()
        if self._writable and not self._inner.sync():
            self._closed = True
            try:
                self._inner.close()
            except Exception:
                pass
            finally:
                self._vfs._file_in_use = False
            raise OSError(EIO, "flush failed")

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            ok = self._inner.close()
        finally:
            self._vfs._file_in_use = False
        if not ok:
            raise OSError(EIO, "close failed")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False


class I2CmicroSDVfs:
    """VFS-style wrapper around an :class:`I2CmicroSD` instance.

    The driver must already be initialized with ``begin()``. One file may be
    open at a time, matching the firmware's single session handle.
    """

    def __init__(self, microsd_dev):
        self.dev = microsd_dev
        self._file_in_use = False
        self._readonly = False

    # ---- MicroPython-compatible VFS protocol methods ----
    def mount(self, readonly=False, mkfs=False):
        if mkfs:
            raise OSError(ENOTSUP, "mkfs is not supported by the VFS facade")
        if self._file_in_use:
            raise OSError(EMFILE, "a file is already open")
        self._check_file_mode()
        self._readonly = bool(readonly)
        return None

    def umount(self):
        if self._file_in_use:
            try:
                self.dev.close()
            finally:
                self._file_in_use = False

    def _check_file_mode(self):
        caps = getattr(self.dev, "_caps", None)
        if caps is not None and getattr(caps, "current_storage_mode", 0) != 0:
            raise OSError(EINVAL, "module is not in file mode")

    def _norm(self, path):
        if path is None:
            raise OSError(EINVAL, "invalid path")
        if isinstance(path, bytes):
            path = path.decode("utf-8")
        if not isinstance(path, str):
            raise OSError(EINVAL, "invalid path")
        p = path.replace("\\", "/")
        while "//" in p:
            p = p.replace("//", "/")
        if not p.startswith("/"):
            p = "/" + p
        if len(p) > 1 and p.endswith("/"):
            p = p[:-1]
        return p

    def _parse_mode(self, mode):
        if not isinstance(mode, str):
            raise OSError(EINVAL, "invalid mode")
        m = mode.lower()
        if m not in ("r", "rb", "w", "wb", "a", "ab"):
            raise OSError(EINVAL, "unsupported mode")
        if self._readonly and m not in ("r", "rb"):
            raise OSError(EROFS, "filesystem is read-only")
        return m

    def open(self, path, mode="r"):
        m = self._parse_mode(mode)
        if self._file_in_use or getattr(self.dev, "file_open", False):
            raise OSError(EMFILE, "module supports one open file at a time")
        self._check_file_mode()
        p = self._norm(path)
        read_size = None
        if m[0] == "r" and p != "/":
            ok, exists = self.dev.exists_checked(p)
            if not ok:
                raise OSError(EIO, "exists query failed")
            if not exists:
                raise OSError(ENOENT, "file not found")
            ok, read_size = self.dev.file_size_checked(p)
            if not ok:
                raise OSError(EIO, "size query failed")
        inner = self.dev.open(p, m[0])
        if inner is None:
            if m[0] == "r":
                raise OSError(ENOENT, "file not found")
            raise OSError(EIO, "open failed")
        self._file_in_use = True
        return _I2CFile(self, inner, p, m, read_size)

    def ilistdir(self, path="/"):
        """Yield MicroPython-style ``(name, type, inode, size)`` tuples."""
        p = self._norm(path)
        self._check_file_mode()
        entries = self.dev.list_dir(p)
        for entry in entries:
            ftype = _S_IFDIR if entry.is_dir else _S_IFREG
            yield (entry.name, ftype, 0, 0 if entry.is_dir else entry.size)

    def listdir(self, path="/"):
        """Return a list of entry names."""
        return [entry[0] for entry in self.ilistdir(path)]

    def stat(self, path="/"):
        """Return a 10-tuple stat result for a file or directory."""
        p = self._norm(path)
        self._check_file_mode()
        if p == "/":
            return (_S_IFDIR, 0, 0, 1, 0, 0, 0, 0, 0, 0)
        ok, exists = self.dev.exists_checked(p)
        if not ok:
            raise OSError(EIO, "exists query failed")
        if not exists:
            raise OSError(ENOENT, "no such file or directory")
        ok, is_dir = self.dev.is_directory_checked(p)
        if not ok:
            raise OSError(EIO, "directory query failed")
        size = 0
        if not is_dir:
            ok, size = self.dev.file_size_checked(p)
            if not ok:
                raise OSError(EIO, "size query failed")
        mode = _S_IFDIR if is_dir else _S_IFREG
        return (mode, 0, 0, 1, 0, 0, size, 0, 0, 0)

    def statvfs(self, path="/"):
        """Return a 10-tuple statvfs result derived from CARD_INFO."""
        self._check_file_mode()
        info = self.dev.card_info()
        if info is None or not getattr(info, "mounted", 0):
            raise OSError(EIO, "card is not mounted")
        sector_count = int(getattr(info, "sector_count", 0) or 0)
        free_clusters = int(getattr(info, "free_clusters", 0) or 0)
        cluster_count = int(getattr(info, "cluster_count", 0) or 0)
        bsize = 512
        blocks = sector_count
        bfree = 0
        if sector_count > 0 and cluster_count > 0 and free_clusters > 0:
            cluster_bytes = (((sector_count * bsize) // cluster_count + 256) // 512) * 512
            if cluster_bytes < bsize:
                cluster_bytes = bsize
            bfree = free_clusters * (cluster_bytes // bsize)
        namemax = 255
        try:
            caps = self.dev.capabilities()
        except Exception:
            caps = None
        if caps is not None and getattr(caps, "max_file_name", 0) > 0:
            namemax = caps.max_file_name
        return (bsize, bsize, blocks, bfree, bfree, 0, 0, 0, 0, namemax)

    def mkdir(self, path):
        p = self._norm(path)
        self._check_file_mode()
        if not self.dev.mkdir(p):
            self._raise_io_error()
        return None

    def remove(self, path):
        p = self._norm(path)
        self._check_file_mode()
        if not self.dev.remove(p):
            self._raise_io_error()
        return None

    def rmdir(self, path):
        p = self._norm(path)
        self._check_file_mode()
        if not self.dev.rmdir(p):
            self._raise_io_error()
        return None

    def rename(self, old_path, new_path):
        raise OSError(ENOTSUP, "rename is not supported until firmware rename exists")

    def sync(self):
        self._check_file_mode()
        if getattr(self.dev, "file_open", False) and not self.dev.sync():
            raise OSError(EIO, "sync failed")
        return None

    def ioctl(self, op, arg=0):
        if op == 1:
            self._check_file_mode()
            return 0
        if op == 2:
            self.umount()
            return 0
        if op == 3:
            self.sync()
            return 0
        raise OSError(ENOTSUP, "unsupported ioctl")

    def _raise_io_error(self):
        err = getattr(self.dev, "last_error", None)
        if err == 6:  # MicroSDExpError.INVALID
            raise OSError(EINVAL, "invalid operation")
        if err == 9:  # MicroSDExpError.NO_CARD
            raise OSError(ENOENT, "no card")
        raise OSError(EIO, "operation failed")
