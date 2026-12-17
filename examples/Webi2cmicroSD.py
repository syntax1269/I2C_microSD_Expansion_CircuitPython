# SPDX-FileCopyrightText: 2026 I2C microSD Expansion contributors
# SPDX-License-Identifier: MIT

"""Webi2cmicroSD — browse the card from any browser on the network.

WARNING: no authentication. Run this only on a network you control, and do not
ship it as-is.

WHAT YOU WILL LEARN
    * a small HTTP server on CircuitPython with ``socketpool``,
    * a listing as HTML and as JSON from the module's API,
    * escaping card names before a browser or a JSON reader sees them,
    * a download with Content-Length whose bytes are still streamed,
    * an upload written to the card while it is still arriving.

WHAT YOU NEED
    * a Wi-Fi CircuitPython board (ESP32, Pico W, ...),
    * the module with a FAT16/FAT32/exFAT card: SDA, SCL, GND, 3.3 V,
    * ``WEB_SD_SSID`` / ``WEB_SD_PASSWORD`` in settings.toml, or the two
      placeholders below filled in on your own copy.

WHAT YOU WILL SEE
    ``HTTP server on http://192.168.1.42/`` on the console; open it for the
    listing and the upload box, or use ``/api/version``, ``/api/info``,
    ``/api/list?DIR=/`` and ``POST /upload`` from a script.

KEEP IT SMALL
    CircuitPython compiles this file on the board and the whole source has to
    sit in RAM while it does: an ESP32 has about 90 KB free once the driver is
    imported, and a 25 KB file hard-faults before it runs. Keep it terse, and
    print gc.mem_free() after a change.
"""

import gc
import os
import time

import board
import busio
import socketpool
import wifi

from i2c_microsd_module import I2CmicroSD, MicroSDExpError

# 1. Settings ---------------------------------------------------------------
SSID = os.getenv("WEB_SD_SSID") or "YOUR_WIFI_SSID"
PASSWORD = os.getenv("WEB_SD_PASSWORD") or "YOUR_WIFI_PASSWORD"
ADDRESS = 0x6E       # module I2C address
SCL_HZ = 400000      # bus clock; 1 MHz also works and is ~30% faster
PORT = 80
MAX_ENTRIES = 16     # rows in one listing page
PATH_MAX = 260       # longest path the module accepts, including the NUL
IO_CHUNK = 256       # bytes per module read / socket write
STALL_LIMIT = 120    # seconds a read may wait for the card before giving up
REQUEST_MAX = 4096   # largest request header block we hold

# I2C pins: the board's own names where it has them, otherwise the ESP32
# reference wiring (SCL=IO22, SDA=IO21), then the pair the Qwiic driver
# falls back to (SCL=IO1, SDA=IO2, as on an ESP32-S3-Zero), then SCL=IO9,
# SDA=IO8. Change these two lines to match your own wiring.
if hasattr(board, "SCL") and hasattr(board, "SDA"):
    _SCL, _SDA = board.SCL, board.SDA
elif hasattr(board, "IO22"):
    _SCL, _SDA = board.IO22, board.IO21
elif hasattr(board, "IO2"):
    _SCL, _SDA = board.IO1, board.IO2
else:
    _SCL, _SDA = board.IO9, board.IO8

# 2. Escaping ---------------------------------------------------------------
# Each escaper stops one byte below PATH_MAX, so a path cannot grow past the
# module's own limit.
_H = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}
_J = {'"': '\\"', "\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t",
      "<": "\\u003c", ">": "\\u003e", "&": "\\u0026"}
_U = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
               "0123456789-_.~/")


def esc(text, limit=PATH_MAX - 1):
    """Markup text and attribute values: & < > " ' become entities."""
    out, size = [], 0
    for char in text:
        piece = _H.get(char, char)
        size += len(piece)
        if size > limit:
            break
        out.append(piece)
    return "".join(out)


def urlenc(text, limit=PATH_MAX - 1):
    """A URL or query component; '/' survives, so it is safe in an attribute."""
    out, size = [], 0
    for char in text:
        piece = char if char in _U else "".join(
            "%%%02X" % b for b in char.encode())
        size += len(piece)
        if size > limit:
            break
        out.append(piece)
    return "".join(out)


def urldec(text):
    """%XX and '+' back to text. A query is decoded once, so a form field
    carries the raw path: the browser encodes it, this undoes it."""
    out, i, n = bytearray(), 0, len(text)
    while i < n:
        char = text[i]
        if char == "%" and i + 2 < n:
            try:
                out.append(int(text[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        elif char == "+":
            out.append(32)
            i += 1
            continue
        out.extend(char.encode())
        i += 1
    return out.decode("utf-8", "replace")


def jesc(text, limit=PATH_MAX - 1):
    """JSON string contents; < > & are escaped too, so a body can never be
    misread as markup if it is embedded in a page."""
    out, size = [], 0
    for char in text:
        piece = _J.get(char) or ("\\u%04x" % ord(char) if ord(char) < 32 else char)
        size += len(piece)
        if size > limit:
            break
        out.append(piece)
    return "".join(out)


# 3. The request ------------------------------------------------------------
def recv(sock, want):
    """Up to ``want`` bytes, or b"" at end of stream. socketpool has no
    recv(n): it fills a buffer you own (recv_into) and answers how much."""
    buf = bytearray(want)
    got = sock.recv_into(buf, want)
    return bytes(buf[:got]) if got else b""


class Body:
    """A body read a window at a time, so an upload never sits in RAM."""

    def __init__(self, conn, length, first=b""):
        self.conn, self.left, self.buf = conn, length - len(first), first

    def fill(self, want=512):
        if self.left <= 0:
            return False
        data = recv(self.conn, min(want, self.left))
        if not data:
            self.left = 0
            return False
        self.left -= len(data)
        self.buf += data
        return True

    def take(self, marker, sink=None, limit=4096):
        """Consume everything before ``marker``. With ``sink`` the bytes go to
        it as they arrive, holding back len(marker)-1 so a boundary split over
        two reads is still seen: that is what streams an upload."""
        keep = len(marker) - 1
        out = bytearray()
        while True:
            found = self.buf.find(marker)
            if found >= 0:
                piece = self.buf[:found]
                self.buf = self.buf[found + len(marker):]
                if sink is None:
                    return bytes(out + piece)
                if piece:
                    sink(piece)
                return True
            if sink is None:
                if len(self.buf) > limit:
                    break
            elif len(self.buf) > keep:
                cut = len(self.buf) - keep
                sink(self.buf[:cut])
                self.buf = self.buf[cut:]
            if not self.fill():
                break
        if sink is None:
            out.extend(self.buf)
            self.buf = b""
            return bytes(out)
        if self.buf:
            sink(self.buf)
        self.buf = b""
        return None

    def rest(self, limit=2048):
        """What is left of the body, for a small form-encoded request."""
        out = bytearray(self.buf[:limit])
        self.buf = b""
        while self.left > 0 and len(out) < limit:
            data = recv(self.conn, min(512, self.left))
            if not data:
                self.left = 0
                break
            self.left -= len(data)
            out.extend(data)
        return bytes(out[:limit])


class Request:
    __slots__ = ("method", "path", "args", "headers", "body")


def pairs(text):
    """``a=1&b=two`` -> {"a": "1", "b": "two"}, values decoded."""
    found = {}
    for pair in text.split("&"):
        if pair:
            key, _, value = pair.partition("=")
            found[urldec(key)] = urldec(value)
    return found


def read_request(conn):
    conn.settimeout(5)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = recv(conn, 512)
        if not chunk:
            return None
        data += chunk
        if len(data) > REQUEST_MAX:
            return None
    head, _, rest = data.partition(b"\r\n\r\n")
    lines = head.decode("utf-8", "replace").split("\r\n")
    words = lines[0].split(" ")
    if len(words) < 2:
        return None
    req = Request()
    req.method = words[0].upper()
    path, _, query = words[1].partition("?")
    req.path = urldec(path)
    req.args = pairs(query)
    req.headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        if name:
            req.headers[name.strip().lower()] = value.strip()
    try:
        length = int(req.headers.get("content-length", "0"))
    except ValueError:
        length = 0
    req.body = Body(conn, length, rest[:length])
    # The module can hold the card for seconds (a close flush, an open retry)
    # while the client's send window is shut, so a body waits far longer than
    # a header read: 5 s here cut a 512 KiB upload off mid-file.
    conn.settimeout(30)
    return req


def write_all(conn, data, size=1024, keep=None):
    """Write every byte, waiting out a send buffer that is full.

    The socket reports EAGAIN once a few kilobytes are queued, and sendall
    raises instead of waiting, which closes the connection mid-page: a browser
    shows that as a clipped response with a short body count.

    ``keep`` runs on every wait. The module closes a read stream that is not
    polled for about six seconds, and a client with a shut window can leave
    the loop waiting far longer than that, so the download passes a STATUS
    read here: the stream stays open for as long as the body is being sent.
    """
    piece = data if isinstance(data, (bytes, bytearray)) else bytes(data)
    sent = 0
    moved = time.monotonic()
    while sent < len(piece):
        try:
            count = conn.send(piece[sent:sent + size])
        except OSError as error:
            if error.args and error.args[0] in (11, 108):   # EAGAIN, EWOULDBLOCK
                if keep is not None:
                    keep()
                if time.monotonic() - moved > 60:
                    raise  # the client stopped reading: free the server
                time.sleep(0.005)
                continue
            raise
        if not count:
            if keep is not None:
                keep()
            if time.monotonic() - moved > 60:
                raise  # the client stopped reading: free the server
            time.sleep(0.005)
            continue
        sent += count
        moved = time.monotonic()


def respond(conn, status, kind, payload, extra=""):
    data = payload.encode() if isinstance(payload, str) else payload
    write_all(conn, ("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
                     "Connection: close\r\n%s\r\n" % (status, kind, len(data), extra)).encode())
    if data:
        write_all(conn, data)


def go_to(conn, where):
    respond(conn, "303 See Other", "text/plain", "", "Location: %s\r\n" % where)


# 4. The page ---------------------------------------------------------------
# Sent with the page: no .css file to copy to the board, no second request.
CSS = (
    "<style>:root{--bg:#f5f6f8;--fg:#16181d;--mut:#6b7280;--line:#e4e7ec;"
    "--card:#fff;--acc:#0f766e;--bad:#b42318}*{box-sizing:border-box}"
    "body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 "
    "system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}"
    ".wrap{max-width:840px;margin:0 auto;padding:22px 16px 48px}"
    "header{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}"
    "h1{margin:0;font-size:20px}h1 span{color:var(--acc)}"
    ".crumb{font:14px ui-monospace,Menlo,monospace;color:var(--mut);"
    "word-break:break-all}nav{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0 16px}"
    "nav a{font-size:13px;text-decoration:none;color:var(--acc);"
    "background:var(--card);border:1px solid var(--line);padding:4px 10px;"
    "border-radius:999px}nav a:hover{border-color:var(--acc)}"
    "nav a.up{background:var(--acc);border-color:var(--acc);color:#fff}"
    ".info{margin:0 0 16px;font-size:13px;color:var(--mut)}.info b{color:var(--fg)}"
    "#drop{margin:0 0 20px;padding:14px 16px;border:2px dashed var(--line);"
    "border-radius:12px;background:var(--card);font-size:14px}"
    "#drop b{font:13px ui-monospace,Menlo,monospace}"
    "button{font:inherit;font-size:13px;padding:5px 11px;border-radius:8px;"
    "border:1px solid var(--line);background:var(--card);cursor:pointer}"
    "button:hover{border-color:var(--acc);color:var(--acc)}"
    "button.primary{margin-left:6px;background:var(--acc);border-color:var(--acc);"
    "color:#fff}button.del{padding:2px 9px;font-size:12px;color:var(--bad);"
    "border-color:#f2d7d3}"
    "table{width:100%;border-collapse:collapse;background:var(--card);"
    "border:1px solid var(--line);border-radius:12px;font-size:14px}"
    "th{font-size:11px;letter-spacing:.07em;text-transform:uppercase;"
    "color:var(--mut);text-align:left;padding:9px 12px;background:#fafbfc;"
    "border-bottom:1px solid var(--line)}td{padding:9px 12px;"
    "border-bottom:1px solid var(--line)}th:first-child{width:46px}"
    "th:nth-child(2){width:74px}th:last-child{width:92px;text-align:right}"
    "tr:last-child td{border-bottom:0}"
    "td.n{text-align:right;color:var(--mut);white-space:nowrap}"
    "td.c{color:var(--mut);text-align:center}"
    ".tag{display:inline-block;min-width:22px;padding:2px 0;border-radius:6px;"
    "font-size:11px;font-weight:700;text-align:center}"
    ".tag.d{background:#e0f2fe;color:#075985}.tag.f{background:#eef2f6;color:#475569}"
    "a.name{color:var(--fg);text-decoration:none;word-break:break-all}"
    "a.name:hover{color:var(--acc);text-decoration:underline}"
    ".msg{color:var(--mut);text-align:center;font-size:13px;padding:18px}"
    "form.inline{display:inline}</style>")

HTML = "text/html; charset=utf-8"


def join(directory, name):
    return ("/" + name) if directory in ("", "/") else directory.rstrip("/") + "/" + name


def parent(path):
    cut = path.rfind("/")
    return "/" if cut <= 0 else path[:cut]


def rows(microSDexp, directory):
    """One <tr> per entry, or a row explaining an empty or unreadable folder."""
    entries = microSDexp.list_dir(directory, MAX_ENTRIES)
    if not entries:
        if not microSDexp.is_directory(directory):
            return ("<tr><td colspan='4' class='msg'>Cannot read this folder"
                    " (error %d)</td></tr>" % microSDexp.last_error)
        return "<tr><td colspan='4' class='msg'>This folder is empty</td></tr>"
    out = ""
    for entry in entries:
        full, name = join(directory, entry.name), esc(entry.name)
        if entry.is_dir:
            out += ("<tr><td><span class='tag d'>D</span></td>"
                    "<td class='c'>&mdash;</td><td><a class='name' href="
                    "'/listSDCard?DIR=%s'>%s/</a></td><td class='n'>&mdash;</td>"
                    "</tr>" % (urlenc(full), name))
        else:
            out += ("<tr><td><span class='tag f'>F</span></td><td><form "
                    "class='inline' method='POST' action='/deleteFile'><input "
                    "type='hidden' name='file' value='%s'><button class='del' "
                    "type='submit'>Del</button></form></td><td><a class='name' "
                    "href='/download?file=%s'>%s</a></td><td class='n'>%d</td>"
                    "</tr>" % (esc(full), urlenc(full), name, entry.size))
    if len(entries) >= MAX_ENTRIES:
        out += ("<tr><td colspan='4' class='msg'>first %d entries shown"
                " &middot; raise MAX_ENTRIES for more</td></tr>" % MAX_ENTRIES)
    return out


def render(microSDexp, directory):
    shown = esc(directory)
    page = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>microSD</title>", CSS,
            "</head><body><div class='wrap'><header><h1>micro<span>SD</span>"
            "</h1><span class='crumb'>%s</span></header><nav>" % shown]
    if directory != "/":
        page.append("<a class='up' href='/listSDCard?DIR=%s'>&uarr; up</a>"
                    % urlenc(parent(directory)))
    page.append("<a href='/'>home</a><a href='/api/info'>card</a>"
                "<a href='/api/version'>version</a><a href='/api/list'>list</a>"
                "</nav>")
    if directory == "/":
        banner = microSDexp.version()
        if banner:
            page.append("<p class='info'>module <b>0x%02X</b> &middot; firmware"
                        " <b>%s</b> &middot; I2C %d kHz</p>"
                        % (ADDRESS, esc(banner.splitlines()[0]), SCL_HZ // 1000))
    # The hidden dest field comes before the file input on purpose: this server
    # reads "dest" as it handles the start of the file part.
    page.append("<form id='up' method='POST' action='/upload' "
                "enctype='multipart/form-data'><div id='drop'>Upload to "
                "<b>%s</b> &middot; drag a file here or choose one" % shown)
    page.append("<input type='hidden' name='dest' value='%s'>" % shown)
    page.append("<input type='file' name='file'><button class='primary' "
                "type='submit'>Upload</button></div></form><table><thead><tr>"
                "<th>Type</th><th>Del</th><th>Name</th><th>Size</th></tr>"
                "</thead><tbody>")
    page.append(rows(microSDexp, directory))
    page.append("</tbody></table></div></body></html>")
    return "".join(page)


# 5. Downloads --------------------------------------------------------------
def reach(microSDexp, path, offset):
    """Open ``path`` again and read up to ``offset``.

    The module can end a read stream before the end of the file, and it
    has no seek, so the only way back is a fresh open walked up to the
    byte already sent. Two tries, then None: the download is no better
    than it was.
    """
    for _attempt in range(2):
        handle = microSDexp.open(path, "r")
        if handle is None:
            return None
        walked = 0
        while walked < offset:
            part = handle.read(min(4096, offset - walked))
            if not part:
                break
            walked += len(part)
        if walked == offset:
            return handle
        handle.close()
    return None


def download_name(path):
    """The name the browser saves: the last part of ``path``, without the
    characters that would break a header line."""
    name = path.replace("\\", "/").split("/")[-1]
    keep = []
    for char in name:
        if char >= " " and char != '"' and char != "\\":
            keep.append(char)
    return "".join(keep) or "file"


def send_file(conn, microSDexp, path, download):
    """The size is known, so it goes out as Content-Length and the browser can
    show progress; the body is copied out, never held whole."""
    if not microSDexp.exists(path):
        respond(conn, "404 Not Found", "text/plain", "Not found")
        return
    checked, size = microSDexp.file_size_checked(path)
    if not checked:
        respond(conn, "500 Internal Server Error", "text/plain", "size failed")
        return
    handle = microSDexp.open(path, "r")
    if handle is None:
        respond(conn, "500 Internal Server Error", "text/plain", "open failed")
        return
    kind = "application/octet-stream"
    if not download:
        lower = path.lower()
        if lower.endswith((".html", ".htm")):
            kind = "text/html"
        elif lower.endswith(".txt"):
            kind = "text/plain"
    saved = ("Content-Disposition: attachment; filename=\"%s\"\r\n"
             % download_name(path)) if download else ""
    # A blocking send waits inside the stack while the client's window is
    # shut. The module closes a read stream that goes unpolled for about six
    # seconds, so a stalled client used to end the file mid-way; the body goes
    # out non-blocking and every wait polls the module instead.
    conn.settimeout(0)
    keep = microSDexp.read_status
    write_all(conn, ("HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
                     "%sConnection: close\r\n\r\n"
                     % (kind, size, saved)).encode(), 1024, keep)
    sent, tries, stalled = 0, 0, time.monotonic()
    try:
        while sent < size:
            chunk = handle.read(min(IO_CHUNK, size - sent))
            if not chunk:
                if microSDexp.last_error == MicroSDExpError.TIMEOUT:
                    # The read's wait expired; the module never said the
                    # stream was finished, so it is still open and the bytes
                    # are still there. Keep reading the same stream: closing
                    # and reopening here threw a live stream away, re-walked
                    # the file from byte zero, and when that walk failed too
                    # the body was cut short after Content-Length had already
                    # been promised.
                    if time.monotonic() - stalled > STALL_LIMIT:
                        break
                    continue
                tries += 1  # the stream really ended: pick it up and go on
                if tries > 3:
                    break
                handle.close()
                handle = reach(microSDexp, path, sent)
                if handle is None:
                    break
                continue
            write_all(conn, chunk, 512, keep)
            sent += len(chunk)
            tries = 0  # bytes moved, so any later end is a new event
            stalled = time.monotonic()
    finally:
        if handle is not None:
            handle.close()


# 6. Uploads ----------------------------------------------------------------
def part_name(block):
    """The field name and, for a file part, the client's filename."""
    name, filename = "", None
    for line in block.decode("utf-8", "replace").split("\r\n"):
        if "content-disposition" not in line.lower():
            continue
        for piece in line.split(";"):
            piece = piece.strip()
            if piece.startswith("name="):
                name = piece[5:].strip('"')
            elif piece.startswith("filename="):
                filename = piece[9:].strip('"')
    return name, filename


def do_upload(conn, request, microSDexp):
    kind = request.headers.get("content-type", "")
    at = kind.find("boundary=")
    if at < 0:
        respond(conn, "400 Bad Request", "text/plain", "no boundary")
        return
    edge = b"--" + kind[at + 9:].strip().strip('"').encode()
    end = b"\r\n" + edge
    body = request.body
    body.take(edge)  # preamble before the first part

    fields, written, ok, handle = {}, 0, True, None
    try:
        while True:
            headers = body.take(b"\r\n\r\n", limit=2048)
            if not headers:
                break
            name, filename = part_name(headers)
            if filename is None:
                value = body.take(end)
                fields[name] = (value or b"")[:255].decode("utf-8", "replace")
            else:
                base = filename.replace("\\", "/").split("/")[-1].strip() or "u.bin"
                dest = fields.get("dest", "/")
                target = join(dest if dest.startswith("/") else "/", base)
                handle = microSDexp.open(target, "w")
                if handle is None:
                    ok = False
                    body.take(end, sink=lambda _data: None)
                else:
                    counted = [0, 0]  # bytes the module took, bytes offered

                    def sink(data, counted=counted, handle=handle):
                        got = handle.write(data)
                        counted[0] += len(data) if got is None else got
                        counted[1] += len(data)

                    body.take(end, sink=sink)
                    written = counted[0]
                    if written != counted[1]:  # a short write truncates
                        ok = False
                    if not handle.close():
                        ok = False
                    handle = None
            if (body.take(b"\r\n") or b"").startswith(b"--"):
                break
    finally:
        if handle is not None:
            handle.close()
    respond(conn, "200 OK" if ok else "500 Internal Server Error", "text/plain",
            "%s %d" % ("OK" if ok else "FAIL", written))


# 7. The JSON API -----------------------------------------------------------
def api_version(conn, microSDexp):
    banner = microSDexp.version()
    if not banner:
        respond(conn, "500 Internal Server Error", "text/plain", '{"error":"no-module"}')
    else:
        respond(conn, "200 OK", "application/json",
                '{"version":"%s"}' % jesc(banner.splitlines()[0]))


def api_info(conn, microSDexp):
    info = microSDexp.card_info()
    if info is None:
        respond(conn, "500 Internal Server Error", "text/plain", '{"error":"no-module"}')
        return
    free = info.free_bytes
    respond(conn, "200 OK", "application/json",
            '{"mounted":%d,"fatType":%d,"cardType":%d,"sectorCount":%d,'
            '"freeClusters":%d,"clusterCount":%d,"sckHz":%d,"freeBytes":%s,'
            '"totalBytes":%d}'
            % (info.mounted, info.fat_type, info.card_type, info.sector_count,
               info.free_clusters, info.cluster_count, info.sck_hz,
               "null" if free is None else str(free), info.sector_count * 512))


def api_list(conn, microSDexp, directory):
    entries = microSDexp.list_dir(directory, MAX_ENTRIES)
    out = ['{"dir":"%s","count":%d,"truncated":%s,"entries":['
           % (jesc(directory), len(entries),
              "true" if len(entries) >= MAX_ENTRIES else "false")]
    for index, entry in enumerate(entries):
        if index:
            out.append(",")
        out.append('{"isDir":%s,"name":"%s","size":%d}'
                   % ("true" if entry.is_dir else "false", jesc(entry.name),
                      entry.size))
    out.append("]}")
    respond(conn, "200 OK", "application/json", "".join(out))


# 8. The server loop --------------------------------------------------------
def handle(conn, microSDexp):
    req = read_request(conn)
    if req is None:
        return
    path = req.path or "/"

    if req.method == "GET":
        if path in ("/", "/listSDCard"):
            respond(conn, "200 OK", HTML, render(microSDexp, req.args.get("DIR", "/")))
        elif path == "/download":
            target = req.args.get("file", "")
            if target:
                send_file(conn, microSDexp, target, True)
            else:
                respond(conn, "400 Bad Request", "text/plain", "Missing file")
        elif path == "/api/version":
            api_version(conn, microSDexp)
        elif path == "/api/info":
            api_info(conn, microSDexp)
        elif path == "/api/list":
            api_list(conn, microSDexp, req.args.get("DIR", "/"))
        elif microSDexp.exists(path):
            send_file(conn, microSDexp, path, False)  # /HELLO.TXT works too
        else:
            respond(conn, "404 Not Found", "text/html", "Not found: %s" % esc(path))
        return

    if req.method != "POST":
        respond(conn, "405 Method Not Allowed", "text/plain", "Method Not Allowed")
        return
    if path == "/upload":
        do_upload(conn, req, microSDexp)
        return

    # Everything else reads a small form-encoded body.
    args = dict(req.args)
    args.update(pairs(req.body.rest().decode("utf-8", "replace")))

    if path == "/deleteFile":
        target = args.get("file", "")
        if not target:
            respond(conn, "400 Bad Request", "text/plain", "Missing file")
        elif not microSDexp.remove(target):
            respond(conn, "500 Internal Server Error", "text/plain", "Failed")
        else:
            go_to(conn, "/listSDCard?DIR=%s" % urlenc(parent(target)))
    elif path in ("/action/mkdir", "/action/rmdir"):
        directory = args.get("dir", "")
        if not directory:
            respond(conn, "400 Bad Request", "text/plain", "Missing dir")
        elif path == "/action/mkdir" and microSDexp.mkdir(directory):
            go_to(conn, "/listSDCard?DIR=%s" % urlenc(directory))
        elif path == "/action/rmdir" and microSDexp.rmdir(directory):
            go_to(conn, "/listSDCard?DIR=%s" % urlenc(parent(directory)))
        else:
            respond(conn, "500 Internal Server Error", "text/plain", "Failed")
    elif path == "/action/append":
        target = args.get("file", "")
        if not target:
            respond(conn, "400 Bad Request", "text/plain", "Missing file")
        elif microSDexp.append_text(target, args.get("text", "")):
            respond(conn, "200 OK", "text/plain", "appended")
        else:
            respond(conn, "500 Internal Server Error", "text/plain", "append failed")
    else:
        respond(conn, "404 Not Found", "text/plain", "Not found")


def serve(microSDexp):
    pool = socketpool.SocketPool(wifi.radio)
    server = pool.socket(pool.AF_INET, pool.SOCK_STREAM)
    server.setsockopt(pool.SOL_SOCKET, pool.SO_REUSEADDR, 1)
    server.bind(("0.0.0.0", PORT))
    server.listen(1)
    print("HTTP server on http://%s/" % wifi.radio.ipv4_address)
    while True:
        conn, _peer = server.accept()
        try:
            handle(conn, microSDexp)
        except Exception:  # one broken request must not stop the server
            pass
        finally:
            conn.close()
            gc.collect()


# 9. Startup ----------------------------------------------------------------
def main():
    if SSID.startswith("YOUR_"):
        raise SystemExit("set SSID and PASSWORD (or WEB_SD_SSID / WEB_SD_PASSWORD)")

    i2c = busio.I2C(_SCL, _SDA, frequency=SCL_HZ)
    microSDexp = I2CmicroSD(i2c, address=ADDRESS, scl_hz=SCL_HZ)
    if not microSDexp.begin():
        raise SystemExit("microSD expansion not found at 0x%02X" % ADDRESS)
    banner = microSDexp.version()
    print("module: %s" % (banner.splitlines()[0] if banner else "no banner"))

    # Joining is worth retrying: an ESP32 radio that was just reset often
    # answers the first connect with a generic failure.
    print("connecting to %s ..." % SSID)
    for attempt in range(3):
        try:
            wifi.radio.connect(SSID, PASSWORD)
            break
        except ConnectionError as error:
            print("connect failed (%s), attempt %d" % (error, attempt + 1))
            time.sleep(2)
    else:
        raise SystemExit("could not join %s - check SSID, password and 2.4 GHz" % SSID)
    print("WiFi connected: %s" % wifi.radio.ipv4_address)

    serve(microSDexp)


main()
