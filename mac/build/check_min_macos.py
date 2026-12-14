#!/usr/bin/env python3
"""check_min_macos.py DIR [--min X.Y] — fail if a Mach-O file under DIR needs a newer macOS than the app says it runs on.

The app's minimum (LSMinimumSystemVersion, the docs, the site) comes from one place: mac/build/MIN_MACOS. Every program
the app ships (Python, jq, llama.cpp, OpenCode, the Swift binaries) carries its own minimum in its Mach-O header
(LC_BUILD_VERSION minos, or LC_VERSION_MIN_MACOSX). If any of them is newer than MIN_MACOS, the app would install on a
Mac where that program cannot run. Measured 2026-12-14 on the pinned files: jq 1.8.2 (both builds) needs 14.0,
llama.cpp b13171 13.3, OpenCode 13.0, Python 11.0 -> MIN_MACOS 14.0. Pure Python, runs on Linux too.
Prints one line per (top folder, minimum) and exits 1 on a file newer than the minimum.
"""
from __future__ import annotations

import os
import struct
import sys
from collections import Counter
from pathlib import Path

LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX, PLATFORM_MACOS = 0x32, 0x24, 1


def _thin(d: bytes) -> tuple[int, int, int] | None:
    if len(d) < 32 or struct.unpack("<I", d[:4])[0] != 0xFEEDFACF:      # 64-bit little-endian Mach-O only
        return None
    ncmds = struct.unpack("<I", d[16:20])[0]
    o = 32
    for _ in range(ncmds):
        if o + 8 > len(d):
            break
        cmd, size = struct.unpack("<II", d[o:o + 8])
        if cmd == LC_BUILD_VERSION and struct.unpack("<I", d[o + 8:o + 12])[0] == PLATFORM_MACOS:
            v = struct.unpack("<I", d[o + 12:o + 16])[0]
            return v >> 16, (v >> 8) & 255, v & 255
        if cmd == LC_VERSION_MIN_MACOSX:
            v = struct.unpack("<I", d[o + 8:o + 12])[0]
            return v >> 16, (v >> 8) & 255, v & 255
        if size <= 0:
            break
        o += size
    return None


def minos(p: Path) -> tuple[int, int, int] | None:
    """The newest minimum macOS among the file's slices, None for a file that is not a macOS Mach-O."""
    with open(p, "rb") as f:
        head = f.read(1 << 16)
        if len(head) < 8:
            return None
        if struct.unpack(">I", head[:4])[0] in (0xCAFEBABE, 0xCAFEBABF):      # universal binary
            n = struct.unpack(">I", head[4:8])[0]
            wide = struct.unpack(">I", head[:4])[0] == 0xCAFEBABF
            step, vs = (32, []) if wide else (20, [])
            for i in range(min(n, 16)):
                e = head[8 + step * i: 8 + step * (i + 1)]
                off = struct.unpack(">Q", e[8:16])[0] if wide else struct.unpack(">I", e[8:12])[0]
                f.seek(off)
                v = _thin(f.read(1 << 16))
                if v:
                    vs.append(v)
            return max(vs) if vs else None
    return _thin(head)


def scan(root: Path) -> list[tuple[str, tuple[int, int, int]]]:
    out = []
    for d, _, files in os.walk(root):
        for name in files:
            p = Path(d) / name
            if p.is_symlink() or not p.is_file():
                continue
            try:
                v = minos(p)
            except (OSError, struct.error):      # e.g. a Java .class also starts with CAFEBABE: not a Mach-O
                continue
            if v:
                out.append((str(p.relative_to(root)), v))
    return out


def read_min(text: str) -> tuple[int, int, int]:
    parts = [int(x) for x in text.strip().split(".")]
    return tuple((parts + [0, 0])[:3])          # type: ignore[return-value]


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = Path(argv[0])
    raw = argv[argv.index("--min") + 1] if "--min" in argv else (Path(__file__).parent / "MIN_MACOS").read_text()
    need = read_min(raw)
    rows = scan(root)
    groups: Counter = Counter()
    bad = []
    for rel, v in rows:
        groups[("/".join(rel.split("/")[:3]), v)] += 1
        if v > need:
            bad.append((rel, v))
    for (g, v), n in sorted(groups.items()):
        print(f"min macOS {'.'.join(map(str, v))}: {n} file(s) in {g}")
    if bad:
        for rel, v in bad[:20]:
            print(f"TOO NEW: {rel} needs macOS {'.'.join(map(str, v))}; the app says {'.'.join(map(str, need))} "
                  "(raise mac/build/MIN_MACOS or pin an older build)", file=sys.stderr)
        return 1
    print(f"ok: {len(rows)} Mach-O file(s), none needs more than macOS {'.'.join(map(str, need))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
