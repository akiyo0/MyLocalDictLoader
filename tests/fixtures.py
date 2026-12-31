"""Small, original, single-block MDict v2 fixtures. No third-party data required."""

import struct
import zlib
from pathlib import Path


def write_mdx(path: Path, entries: dict[str, str]) -> None:
    _write_file(path, {key: text.encode() + b"\0" for key, text in entries.items()}, "utf-8")


def write_mdd(path: Path, resources: dict[str, bytes]) -> None:
    _write_file(path, resources, "utf-16-le")


def _write_file(path: Path, entries: dict[str, bytes], encoding: str) -> None:
    def block(raw):
        return b"\x02\x00\x00\x00" + struct.pack(">I", zlib.adler32(raw)) + zlib.compress(raw)

    terminator = "\0".encode(encoding)

    def boundary(key):
        value = key.encode(encoding)
        return struct.pack(">H", len(value) // len(terminator)) + value + terminator

    header = '<Dictionary GeneratedByEngineVersion="2.0" Encoding="UTF-8"/>\0'.encode("utf-16-le")
    names = sorted(entries)
    keys = bytearray()
    records = bytearray()
    for key in names:
        keys.extend(struct.pack(">Q", len(records)) + key.encode(encoding) + terminator)
        records.extend(entries[key])
    key_block, record_block = block(keys), block(records)
    info = (struct.pack(">Q", len(names)) + boundary(names[0]) + boundary(names[-1])
            + struct.pack(">2Q", len(key_block), len(keys)))
    info_block = block(info)
    key_header = struct.pack(">5Q", 1, len(names), len(info), len(info_block), len(key_block))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join([
        struct.pack(">I", len(header)), header, struct.pack("<I", zlib.adler32(header)),
        key_header, struct.pack(">I", zlib.adler32(key_header)), info_block, key_block,
        struct.pack(">4Q", 1, len(names), 16, len(record_block)),
        struct.pack(">2Q", len(record_block), len(records)), record_block,
    ]))
