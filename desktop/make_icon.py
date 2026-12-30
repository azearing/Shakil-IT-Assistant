"""Writes src-tauri/icons/icon.ico (a 256x256 PNG-in-ICO). Standard library only, so CI needs no image tools."""
import struct
import zlib
from pathlib import Path


def png(size):
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            # Simple blue tile with a lighter square in the middle.
            inner = size // 4 <= x < size - size // 4 and size // 4 <= y < size - size // 4
            row += bytes((79, 140, 255, 255) if inner else (20, 40, 90, 255))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


data = png(256)
header = struct.pack("<HHH", 0, 1, 1)
entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(data), 6 + 16)
out = Path(__file__).parent / "src-tauri" / "icons" / "icon.ico"
out.write_bytes(header + entry + data)
print("wrote", out, len(data) + 22, "bytes")
