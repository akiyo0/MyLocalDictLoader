"""MDict (.mdx / .mdd) reader with an on-disk SQLite key index.

The first time a file is opened its key table is extracted into a small SQLite
database (DATA_DIR/index/*.db).  Afterwards every lookup is a single indexed
SQL query plus decompression of one record block (cached in an LRU), so
lookups stay fast even for multi-GB resource files.

Supports engine versions 1.x and 2.x, zlib / uncompressed blocks
(LZO only if the optional ``lzo`` module is installed) and key-info
encryption (Encrypted="2").
"""

from __future__ import annotations

import html
import os
import re
import sqlite3
import struct
import threading
import zlib
from bisect import bisect_right
from collections import OrderedDict

INDEX_SCHEMA_VERSION = 3


class BlockCache:
    """One LRU of decompressed record blocks shared by all open files, with a total byte budget
    (so memory stays bounded however many dictionaries are loaded - important on a NAS)."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes
        self._data: OrderedDict = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            v = self._data.get(key)
            if v is not None:
                self._data.move_to_end(key)
            return v

    def put(self, key, value: bytes) -> None:
        with self._lock:
            if key in self._data:
                return
            self._data[key] = value
            self._bytes += len(value)
            while self._bytes > self.max_bytes and len(self._data) > 1:
                _, old = self._data.popitem(last=False)
                self._bytes -= len(old)

    def drop(self, owner) -> None:
        with self._lock:
            for k in [k for k in self._data if k[0] == owner]:
                self._bytes -= len(self._data.pop(k))


BLOCK_CACHE = BlockCache(int(os.environ.get("CACHE_MB", "96")) * 1024 * 1024)


class MDictError(Exception):
    pass


# --------------------------------------------------------------------------
# RIPEMD-128 (needed to decrypt the key-block-info of Encrypted="2" files)
# --------------------------------------------------------------------------

_R = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
      7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8,
      3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12,
      1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2]
_RP = [5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12,
       6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2,
       15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13,
       8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14]
_S = [11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8,
      7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13, 12,
      11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5,
      11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6, 5, 12]
_SP = [8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6,
       9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13, 11,
       9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5,
       15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5, 15, 8]
_M32 = 0xFFFFFFFF


def _f(j, x, y, z):
    if j < 16:
        return x ^ y ^ z
    if j < 32:
        return (x & y) | (z & ~x & _M32)
    if j < 48:
        return (x | (~y & _M32)) ^ z
    return (x & z) | (y & ~z & _M32)


def _k(j):
    return (0x00000000, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC)[j >> 4]


def _kp(j):
    return (0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x00000000)[j >> 4]


def _rol(s, x):
    return ((x << s) | (x >> (32 - s))) & _M32


def ripemd128(message: bytes) -> bytes:
    h0, h1, h2, h3 = 0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476
    msg = bytearray(message)
    bitlen = len(message) * 8
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    msg += struct.pack("<Q", bitlen)
    for off in range(0, len(msg), 64):
        x = struct.unpack("<16L", msg[off:off + 64])
        a, b, c, d = h0, h1, h2, h3
        ap, bp, cp, dp = h0, h1, h2, h3
        for j in range(64):
            t = _rol(_S[j], (a + _f(j, b, c, d) + x[_R[j]] + _k(j)) & _M32)
            a, d, c, b = d, c, b, t
            t = _rol(_SP[j], (ap + _f(63 - j, bp, cp, dp) + x[_RP[j]] + _kp(j)) & _M32)
            ap, dp, cp, bp = dp, cp, bp, t
        t = (h1 + c + dp) & _M32
        h1 = (h2 + d + ap) & _M32
        h2 = (h3 + a + bp) & _M32
        h3 = (h0 + b + cp) & _M32
        h0 = t
    return struct.pack("<4L", h0, h1, h2, h3)


def _fast_decrypt(data: bytes, key: bytes) -> bytes:
    b = bytearray(data)
    klen = len(key)
    previous = 0x36
    for i in range(len(b)):
        cur = b[i]
        t = ((cur >> 4) | (cur << 4)) & 0xFF
        b[i] = t ^ previous ^ (i & 0xFF) ^ key[i % klen]
        previous = cur
    return bytes(b)


def _decrypt_key_info(block: bytes) -> bytes:
    key = ripemd128(block[4:8] + struct.pack("<L", 0x3695))
    return block[:8] + _fast_decrypt(block[8:], key)


def _decompress(block: bytes, decomp_size: int | None = None) -> bytes:
    kind = block[:4]
    if kind == b"\x02\x00\x00\x00":
        return zlib.decompress(block[8:])
    if kind == b"\x00\x00\x00\x00":
        return block[8:]
    if kind == b"\x01\x00\x00\x00":
        try:
            import lzo  # type: ignore  # optional C implementation (faster)
        except ImportError:
            return lzo1x_decompress(block[8:], decomp_size)
        header = b"\xf0" + struct.pack(">I", decomp_size or 0)
        return lzo.decompress(header + block[8:])
    raise MDictError(f"unknown block compression {kind!r}")


def lzo1x_decompress(src: bytes, out_len: int | None = None) -> bytes:
    """Pure-Python LZO1X decompressor (older MDict files use LZO instead of zlib)."""
    dst = bytearray()
    ip = 0
    n = len(src)

    def run_length(base: int) -> int:
        nonlocal ip
        t = 0
        while src[ip] == 0:
            t += 255
            ip += 1
        t += base + src[ip]
        ip += 1
        return t

    def copy_match(dist: int, length: int) -> None:
        start = len(dst) - dist
        if start < 0:
            raise MDictError("corrupt LZO data (bad match offset)")
        if dist >= length:
            dst.extend(dst[start:start + length])
        else:  # overlapping copy (run-length style)
            for k in range(length):
                dst.append(dst[start + k])

    try:
        state = 0  # literals to copy after the current match (0..3); 4 = after a literal run
        t = src[ip]
        if t > 17:
            ip += 1
            t -= 17
            dst.extend(src[ip:ip + t])
            ip += t
            state = 4 if t >= 4 else t
        while ip < n:
            t = src[ip]
            ip += 1
            if t < 16:
                if state == 0:  # literal run
                    if t == 0:
                        t = run_length(15)
                    t += 3
                    dst.extend(src[ip:ip + t])
                    ip += t
                    state = 4
                    continue
                if state == 4:  # 3-byte match right after a literal run
                    dist = 1 + 0x0800 + (t >> 2) + (src[ip] << 2)
                    ip += 1
                    copy_match(dist, 3)
                else:  # 2-byte match
                    dist = 1 + (t >> 2) + (src[ip] << 2)
                    ip += 1
                    copy_match(dist, 2)
                state = src[ip - 2] & 3
            elif t >= 64:
                dist = 1 + ((t >> 2) & 7) + (src[ip] << 3)
                ip += 1
                copy_match(dist, (t >> 5) + 1)
                state = src[ip - 2] & 3
            elif t >= 32:
                length = t & 31
                if length == 0:
                    length = run_length(31)
                d = src[ip] | (src[ip + 1] << 8)
                ip += 2
                copy_match(1 + (d >> 2), length + 2)
                state = d & 3
            else:  # 16..31: far match or end of stream
                length = t & 7
                if length == 0:
                    length = run_length(7)
                d = src[ip] | (src[ip + 1] << 8)
                ip += 2
                dist = ((t & 8) << 11) + (d >> 2)
                if dist == 0:
                    break  # end-of-stream marker
                copy_match(dist + 0x4000, length + 2)
                state = d & 3
            if state:
                dst.extend(src[ip:ip + state])
                ip += state
    except IndexError as e:
        raise MDictError("corrupt LZO data (truncated)") from e
    if out_len is not None and len(dst) != out_len:
        raise MDictError(f"LZO size mismatch: {len(dst)} != {out_len}")
    return bytes(dst)


# --------------------------------------------------------------------------
# key normalisation
# --------------------------------------------------------------------------

_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)


def norm_key(s: str) -> str:
    return s.strip().lower()


def strip_key(s: str) -> str:
    """Looser key: no spaces / punctuation.  'Co-operate' -> 'cooperate'."""
    return _STRIP_RE.sub("", s.lower())


def norm_res(s: str) -> str:
    s = s.replace("/", "\\").lower()
    if not s.startswith("\\"):
        s = "\\" + s
    return s


# --------------------------------------------------------------------------
# reader
# --------------------------------------------------------------------------

class MDictFile:
    """One .mdx or .mdd file.  Call :meth:`open` before lookups."""

    def __init__(self, path: str, index_dir: str):
        self.path = path
        self.is_mdd = path.lower().endswith(".mdd")
        self.index_dir = index_dir
        self.header: dict[str, str] = {}
        self.encoding = "utf-8"
        self.version = 2.0
        self.num_entries = 0
        self._db: sqlite3.Connection | None = None
        self._db_lock = threading.Lock()
        self._file_lock = threading.Lock()
        self._fh = None
        self._blk_comp_off: list[int] = []
        self._blk_comp_size: list[int] = []
        self._blk_decomp_off: list[int] = []
        self._blk_decomp_size: list[int] = []
        self._cache_owner = object()  # identity key in the shared block cache

    # ---------------- header -------------------------------------------

    def _read_header(self, f) -> int:
        f.seek(0)
        n = struct.unpack(">I", f.read(4))[0]
        raw = f.read(n)
        f.read(4)  # adler32
        text = raw.decode("utf-16-le", errors="ignore").rstrip("\x00")
        self.header = {k: html.unescape(v) for k, v in re.findall(r'(\w+)="(.*?)"', text, re.S)}
        try:
            self.version = float(self.header.get("GeneratedByEngineVersion", "2.0"))
        except ValueError:
            self.version = 2.0
        if self.version >= 3.0:
            raise MDictError("MDict engine version 3 is not supported")
        if self.is_mdd:
            self.encoding = "utf-16-le"
        else:
            enc = (self.header.get("Encoding") or "utf-8").strip().lower()
            if enc in ("gbk", "gb2312", "gb18030"):
                enc = "gb18030"
            elif enc in ("utf-16", "utf16"):
                enc = "utf-16-le"
            elif enc in ("big5",):
                enc = "big5"
            elif not enc:
                enc = "utf-8"
            self.encoding = enc
        return 4 + n + 4

    def _encrypted(self) -> int:
        v = self.header.get("Encrypted", "0").strip().lower()
        if v == "yes":
            return 1
        if v in ("no", ""):
            return 0
        try:
            return int(v)
        except ValueError:
            return 0

    # ---------------- index building ----------------------------------

    def _index_path(self, signature: str) -> str:
        import hashlib
        # A new file version can be indexed while readers still hold the previous SQLite file.
        identity = f"{os.path.abspath(self.path)}:{signature}"
        h = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
        base = os.path.splitext(os.path.basename(self.path))[0]
        base = re.sub(r"[^\w.-]+", "_", base)[:40]
        ext = "mdd" if self.is_mdd else "mdx"
        return os.path.join(self.index_dir, f"{base}.{ext}.{h}.db")

    def _signature(self) -> str:
        st = os.stat(self.path)
        return f"{INDEX_SCHEMA_VERSION}:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}"

    def open(self) -> None:
        os.makedirs(self.index_dir, exist_ok=True)
        sig = self._signature()
        idx = self._index_path(sig)
        if not self._index_valid(idx, sig):
            self._build_index(idx, sig)
        db = sqlite3.connect(idx, check_same_thread=False)
        db.execute("PRAGMA query_only=1")
        meta = dict(db.execute("SELECT k, v FROM meta"))
        self.encoding = meta["encoding"]
        self.num_entries = int(meta["entries"])
        import json
        self.header = json.loads(meta["header"])
        rows = db.execute("SELECT comp_off, comp_size, decomp_off, decomp_size FROM blocks ORDER BY id").fetchall()
        self._blk_comp_off = [r[0] for r in rows]
        self._blk_comp_size = [r[1] for r in rows]
        self._blk_decomp_off = [r[2] for r in rows]
        self._blk_decomp_size = [r[3] for r in rows]
        self._db = db
        self._fh = open(self.path, "rb")

    def close(self) -> None:
        # take the locks so a lookup running in another thread never sees a half-closed file
        with self._db_lock:
            if self._db:
                self._db.close()
                self._db = None
        with self._file_lock:
            if self._fh:
                self._fh.close()
                self._fh = None
        BLOCK_CACHE.drop(self._cache_owner)

    @property
    def is_open(self) -> bool:
        return self._db is not None

    @staticmethod
    def _index_valid(idx: str, sig: str) -> bool:
        if not os.path.exists(idx):
            return False
        try:
            db = sqlite3.connect(idx)
            try:
                row = db.execute("SELECT v FROM meta WHERE k='sig'").fetchone()
                return bool(row) and row[0] == sig
            finally:
                db.close()
        except sqlite3.Error:
            return False

    def _build_index(self, idx: str, sig: str) -> None:
        import json
        tmp = idx + ".tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        with open(self.path, "rb") as f:
            key_off = self._read_header(f)
            if self._encrypted() & 1:
                raise MDictError("record-encrypted dictionary (needs registration code) is not supported")
            keys, record_off = self._read_keys(f, key_off)
            blocks = self._read_record_info(f, record_off)
        total = sum(b[3] for b in blocks)

        db = sqlite3.connect(tmp)
        try:
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            db.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
            db.execute("CREATE TABLE blocks (id INTEGER PRIMARY KEY, comp_off INTEGER, comp_size INTEGER,"
                       " decomp_off INTEGER, decomp_size INTEGER)")
            db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, key TEXT, norm TEXT, loose TEXT,"
                       " start INTEGER, end INTEGER)")
            db.executemany("INSERT INTO blocks VALUES (?,?,?,?,?)",
                           [(i,) + b for i, b in enumerate(blocks)])

            def rows():
                n = len(keys)
                for i, (start, key) in enumerate(keys):
                    end = keys[i + 1][0] if i + 1 < n else total
                    if self.is_mdd:
                        yield (i, key, norm_res(key), None, start, end)
                    else:
                        yield (i, key, norm_key(key), strip_key(key), start, end)

            db.executemany("INSERT INTO entries VALUES (?,?,?,?,?,?)", rows())
            db.execute("CREATE INDEX ix_norm ON entries(norm)")
            if not self.is_mdd:
                db.execute("CREATE INDEX ix_loose ON entries(loose)")
            db.executemany("INSERT INTO meta VALUES (?,?)", [
                ("sig", sig), ("encoding", self.encoding), ("entries", str(len(keys))),
                ("header", json.dumps(self.header, ensure_ascii=False)),
            ])
            db.commit()
        finally:
            db.close()
        os.replace(tmp, idx)

    def _read_keys(self, f, key_off: int):
        f.seek(key_off)
        v2 = self.version >= 2.0
        if v2:
            hdr = f.read(40)
            f.read(4)
            nkb, nent, kbi_decomp, kbi_size, kb_size = struct.unpack(">5Q", hdr)
        else:
            hdr = f.read(16)
            nkb, nent, kbi_size, kb_size = struct.unpack(">4I", hdr)
        kbi = f.read(kbi_size)
        infos = self._decode_key_block_info(kbi)
        kb_data = f.read(kb_size)
        record_off = f.tell()

        keys: list[tuple[int, str]] = []
        pos = 0
        for comp_size, decomp_size in infos:
            block = _decompress(kb_data[pos:pos + comp_size], decomp_size)
            pos += comp_size
            self._split_keys(block, keys)
        return keys, record_off

    def _decode_key_block_info(self, kbi: bytes):
        v2 = self.version >= 2.0
        if v2:
            if kbi[:4] != b"\x02\x00\x00\x00":
                raise MDictError("unexpected key block info compression")
            if self._encrypted() & 2:
                kbi = _decrypt_key_info(kbi)
            kbi = zlib.decompress(kbi[8:])
            nfmt, nw, bfmt, bw, term = ">Q", 8, ">H", 2, 1
        else:
            nfmt, nw, bfmt, bw, term = ">I", 4, ">B", 1, 0
        utf16 = self.encoding.startswith("utf-16")
        out = []
        i = 0
        L = len(kbi)
        while i < L:
            i += nw  # number of entries in block
            for _ in range(2):  # first key, last key
                size = struct.unpack(bfmt, kbi[i:i + bw])[0]
                i += bw
                i += (size + term) * 2 if utf16 else (size + term)
            comp = struct.unpack(nfmt, kbi[i:i + nw])[0]
            i += nw
            decomp = struct.unpack(nfmt, kbi[i:i + nw])[0]
            i += nw
            out.append((comp, decomp))
        return out

    def _split_keys(self, block: bytes, out: list) -> None:
        nfmt, nw = (">Q", 8) if self.version >= 2.0 else (">I", 4)
        utf16 = self.encoding.startswith("utf-16")
        enc = self.encoding
        i = 0
        L = len(block)
        unpack = struct.unpack
        while i < L:
            off = unpack(nfmt, block[i:i + nw])[0]
            i += nw
            if utf16:
                j = i
                while True:
                    j = block.find(b"\x00\x00", j)
                    if j < 0:
                        j = L
                        break
                    if (j - i) % 2 == 0:
                        break
                    j += 1
                key = block[i:j].decode("utf-16-le", errors="ignore")
                i = j + 2
            else:
                j = block.find(b"\x00", i)
                if j < 0:
                    j = L
                key = block[i:j].decode(enc, errors="ignore")
                i = j + 1
            out.append((off, key))

    def _read_record_info(self, f, record_off: int):
        f.seek(record_off)
        if self.version >= 2.0:
            nrb, nent, rbi_size, rb_size = struct.unpack(">4Q", f.read(32))
            fmt, w = ">Q", 8
        else:
            nrb, nent, rbi_size, rb_size = struct.unpack(">4I", f.read(16))
            fmt, w = ">I", 4
        rbi = f.read(rbi_size)
        start = f.tell()
        blocks = []
        comp_off = start
        decomp_off = 0
        for i in range(nrb):
            comp = struct.unpack(fmt, rbi[i * 2 * w:i * 2 * w + w])[0]
            decomp = struct.unpack(fmt, rbi[i * 2 * w + w:i * 2 * w + 2 * w])[0]
            blocks.append((comp_off, comp, decomp_off, decomp))
            comp_off += comp
            decomp_off += decomp
        return blocks

    # ---------------- lookup ------------------------------------------

    def _query(self, sql: str, args=()):
        with self._db_lock:
            if self._db is None:  # closed (dictionary removed by a rescan)
                return []
            return self._db.execute(sql, args).fetchall()

    def find(self, word: str, loose: bool = False) -> list[tuple[str, int, int]]:
        """Exact (case-insensitive) match -> [(key, start, end)]."""
        if self.is_mdd:
            return self._query("SELECT key, start, end FROM entries WHERE norm=? ORDER BY id", (norm_res(word),))
        if loose:
            k = strip_key(word)
            if not k:
                return []
            return self._query("SELECT key, start, end FROM entries WHERE loose=? ORDER BY id", (k,))
        return self._query("SELECT key, start, end FROM entries WHERE norm=? ORDER BY id", (norm_key(word),))

    def has(self, word: str) -> bool:
        return bool(self._query("SELECT 1 FROM entries WHERE norm=? LIMIT 1", (norm_key(word),)))

    def existing(self, words: list[str]) -> set[str]:
        """Which of the given words (normalised) exist, in one query."""
        norms = list({norm_key(w) for w in words if w.strip()})
        if not norms:
            return set()
        out = set()
        for i in range(0, len(norms), 400):
            chunk = norms[i:i + 400]
            q = "SELECT DISTINCT norm FROM entries WHERE norm IN (%s)" % ",".join("?" * len(chunk))
            out.update(r[0] for r in self._query(q, chunk))
        return out

    def prefix(self, prefix: str, limit: int = 10) -> list[str]:
        p = norm_key(prefix)
        if not p:
            return []
        hi = p + "\U0010ffff"
        rows = self._query("SELECT DISTINCT norm, key FROM entries WHERE norm>=? AND norm<? ORDER BY norm LIMIT ?",
                           (p, hi, limit * 2))
        seen, out = set(), []
        for n, k in rows:
            if n not in seen:
                seen.add(n)
                out.append(k.strip())
            if len(out) >= limit:
                break
        return out

    def _block(self, bi: int) -> bytes:
        key = (self._cache_owner, bi)
        data = BLOCK_CACHE.get(key)
        if data is not None:
            return data
        with self._file_lock:
            if self._fh is None:
                return b""
            self._fh.seek(self._blk_comp_off[bi])
            raw = self._fh.read(self._blk_comp_size[bi])
        data = _decompress(raw, self._blk_decomp_size[bi])
        BLOCK_CACHE.put(key, data)
        return data

    def read(self, start: int, end: int) -> bytes:
        parts = []
        pos = start
        while pos < end:
            bi = bisect_right(self._blk_decomp_off, pos) - 1
            if bi < 0:
                break
            base = self._blk_decomp_off[bi]
            block = self._block(bi)
            chunk = block[pos - base:min(end, base + len(block)) - base]
            if not chunk:
                break
            parts.append(chunk)
            pos += len(chunk)
        return b"".join(parts)

    def read_text(self, start: int, end: int) -> str:
        data = self.read(start, end)
        if self.encoding.startswith("utf-16"):
            return data.decode("utf-16-le", errors="ignore").rstrip("\x00")
        return data.decode(self.encoding, errors="ignore").rstrip("\x00")
