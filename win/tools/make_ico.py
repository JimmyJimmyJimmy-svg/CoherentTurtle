"""Make the Windows app icon (.ico) from the Mac app's PNGs (mac/Resources/AppIcon-16/32/64.png).

ICO entries may hold PNG data as they are (Windows Vista and later), so no image library is needed: the file is a
6-byte header, one 16-byte entry per image, then the PNG bytes. Standard library only.

  python win/tools/make_ico.py <out.ico> <png> [<png> ...]
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path


def png_size(b: bytes) -> tuple[int, int]:
    if b[:8] != b"\x89PNG\r\n\x1a\n" or b[12:16] != b"IHDR":
        raise SystemExit("not a PNG")
    return struct.unpack(">II", b[16:24])


def main(out: str, pngs: list[str]) -> None:
    imgs = []
    for p in pngs:
        b = Path(p).read_bytes()
        w, h = png_size(b)
        if w > 256 or h > 256:
            raise SystemExit(f"{p}: {w}x{h} is larger than an icon entry can say (256)")
        imgs.append((w, h, b))
    imgs.sort(key=lambda t: t[0])
    head = struct.pack("<HHH", 0, 1, len(imgs))
    off = 6 + 16 * len(imgs)
    entries, data = b"", b""
    for w, h, b in imgs:
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(b), off + len(data))
        data += b
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(head + entries + data)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2:])
