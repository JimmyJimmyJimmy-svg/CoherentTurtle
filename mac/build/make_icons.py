#!/usr/bin/env python3
"""make_icons.py — draw the app's pictures: the app icon (1024 + hand-simplified 16/32/64 masters), the five
menu-bar template images, the turtle shown inside the app's windows (Resources/Turtle: still poses and four crawl
frames, 1x and 2x) and the disk-image background. Deterministic; needs Pillow, which the Mac build machine
does not have, so the outputs are committed and the build only copies them.

    python3 mac/build/make_icons.py [--sheet DIR]     # --sheet also writes a contact sheet for review

Every shape is one turtle, drawn once (turtle_shapes) and reused at every size.
"""
import io
import math
import os
import re
import struct
import sys
import zlib

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

MAC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(MAC, "Resources")

TEAL_TOP, TEAL_BOTTOM = (0x2B, 0xB3, 0xA3), (0x13, 0x7A, 0x6E)
SHELL_HI, SHELL_LO = (0xF6, 0xF0, 0xDF), (0xE3, 0xD6, 0xB4)
SHELL_SIDE = (0xC4, 0xB0, 0x82)
SCUTE_HI, SCUTE_LO = (0x4A, 0x9C, 0x8B), (0x36, 0x83, 0x74)
SKIN = (0xA8, 0xDC, 0xC6)
EYE = (0x12, 0x2E, 0x2A)
ANGLE = 32.0      # degrees clockwise: head points up and to the right
SQUASH = 0.86     # vertical foreshortening: the three-quarter view


# ---------------------------------------------------------------- geometry
def ellipse_pts(cx, cy, rx, ry, rot=0.0, n=160):
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    out = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x, y = rx * math.cos(t), ry * math.sin(t)
        out.append((cx + x * c - y * s, cy + x * s + y * c))
    return out


def hex_pts(cx, cy, r, sx=1.0):
    return [(cx + sx * r * math.sin(math.radians(60 * i)), cy - r * math.cos(math.radians(60 * i))) for i in range(6)]


def turtle_shapes(head_scale=1.0, leg_scale=1.0, step=0.0):
    """The turtle in its own frame (shell half-length 1, head towards -y). Convex polygons only.
    step (-1..1) is the crawl: one diagonal pair of legs (front right + back left) swings forward while the other
    swings back, and the head nods a little; 0 is the still pose every icon uses."""
    hs, ls = head_scale, leg_scale
    a, b = 0.16 * step, -0.16 * step                     # forward shift of the two diagonal pairs (shell units)
    hy = -0.03 * abs(step)                                # the head reaches out a little on each stride
    skin = [
        ellipse_pts(0, -0.98 + hy, 0.20 * hs, 0.26 * hs),                    # neck
        ellipse_pts(0, -1.08 - 0.20 * hs + hy, 0.28 * hs, 0.31 * hs),        # head, forward and a little raised
        ellipse_pts(0.80, -0.50 - a, 0.31 * ls, 0.20 * ls, -32 - 40 * step),  # front legs reach forward
        ellipse_pts(-0.80, -0.50 - b, 0.31 * ls, 0.20 * ls, 32 - 40 * step),
        ellipse_pts(0.70, 0.76 - b, 0.28 * ls, 0.19 * ls, 40 + 30 * step),   # back legs
        ellipse_pts(-0.70, 0.76 - a, 0.28 * ls, 0.19 * ls, -40 + 30 * step),
    ]
    shell = ellipse_pts(0, 0, 0.88, 1.0)
    head_c = (0, -1.08 - 0.20 * hs + hy)
    eye = ellipse_pts(head_c[0] + 0.12 * hs, head_c[1] - 0.06 * hs, 0.065 * hs, 0.065 * hs)
    return {"skin": skin, "shell": shell, "eye": eye}


def scute_polys(gap, level, r_one=0.46):
    """Filled scutes inside the shell rim: level 2 = centre hexagon + ring of six, 1 = centre only, 0 = none.
    gap is in shell units. Returns (positive polygons, negative polygons) to draw in order."""
    if level == 0:
        return [], []
    rim_rx, rim_ry = 0.88 - 0.14, 1.0 - 0.14
    r = 0.40 if level == 2 else r_one
    pos, neg = [], []
    if level == 2:
        pos.append(ellipse_pts(0, 0, rim_rx, rim_ry))
        neg.append(hex_pts(0, 0, r + gap, 0.92))
        for i in range(6):                         # radial gaps from each hexagon corner to the rim
            a = math.radians(60 * i)
            dx, dy = math.sin(a) * 0.92, -math.cos(a)
            nx, ny = -dy, dx
            nl = math.hypot(nx, ny); nx, ny = nx / nl * gap / 2, ny / nl * gap / 2
            p0 = (dx * r, dy * r); p1 = (dx * 1.6, dy * 1.6)
            neg.append([(p0[0] + nx, p0[1] + ny), (p1[0] + nx, p1[1] + ny), (p1[0] - nx, p1[1] - ny), (p0[0] - nx, p0[1] - ny)])
    pos2 = [hex_pts(0, 0, r, 0.92)]
    return pos, neg + [None] + pos2                # None marks "then draw these as positive"


class Frame:
    """Turtle frame -> canvas: rotate, foreshorten, then scale/translate so the whole figure fits a box."""

    def __init__(self, shapes, box, angle=ANGLE, squash=SQUASH, extra_down=0.0, mirror=False):
        self.a, self.sq, self.mir = math.radians(angle), squash, mirror
        pts = [self.raw(p) for poly in shapes["skin"] + [shapes["shell"]] for p in poly]
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts) + extra_down
        bx0, by0, bx1, by1 = box
        self.k = min((bx1 - bx0) / (x1 - x0), (by1 - by0) / (y1 - y0))
        self.ox = (bx0 + bx1) / 2 - self.k * (x0 + x1) / 2
        self.oy = (by0 + by1) / 2 - self.k * (y0 + y1) / 2

    def raw(self, p):
        x, y = p
        if self.mir:
            x = -x
        c, s = math.cos(self.a), math.sin(self.a)
        return (x * c - y * s, (x * s + y * c) * self.sq)

    def __call__(self, poly):
        return [(self.ox + self.k * x, self.oy + self.k * y) for x, y in map(self.raw, poly)]


def mask(size, polys, offset=(0, 0)):
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for p in polys:
        d.polygon([(x + offset[0], y + offset[1]) for x, y in p], fill=255)
    return m


def scute_mask(size, fr, gap, level, r_one=0.46):
    pos, rest = scute_polys(gap, level, r_one)
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for p in pos:
        d.polygon(fr(p), fill=255)
    fill = 0
    for p in rest:
        if p is None:
            fill = 255; continue
        d.polygon(fr(p), fill=fill)
    return m


def gradient(size, c0, c1):
    g = Image.linear_gradient("L").resize(size)
    return Image.composite(Image.new("RGB", size, c1), Image.new("RGB", size, c0), g)


def offset_poly(poly, d):
    """Move every vertex of a convex polygon inwards (d > 0) along its averaged normal."""
    n = len(poly)
    cx = sum(p[0] for p in poly) / n; cy = sum(p[1] for p in poly) / n
    out = []
    for i in range(n):
        (x0, y0), (x1, y1), (x2, y2) = poly[i - 1], poly[i], poly[(i + 1) % n]
        tx, ty = x2 - x0, y2 - y0
        nx, ny = ty, -tx
        if (cx - x1) * nx + (cy - y1) * ny < 0:
            nx, ny = -nx, -ny
        l = math.hypot(nx, ny) or 1
        out.append((x1 + nx / l * d, y1 + ny / l * d))
    return out


# ---------------------------------------------------------------- app icon
def squircle(size, cx, cy, half, n=5.0):
    pts = []
    for i in range(720):
        t = 2 * math.pi * i / 720
        c, s = math.cos(t), math.sin(t)
        pts.append((cx + half * math.copysign(abs(c) ** (2 / n), c), cy + half * math.copysign(abs(s) ** (2 / n), s)))
    return mask(size, [pts])


def app_icon(px, detail):
    """detail: dict(level, gap, head, legs, fit, side, light, shadow, hex). Drawn at 8x-16x and reduced."""
    ss = 16 if px <= 64 else (4 if px >= 512 else 8)
    S = px * ss
    size = (S, S)
    u = S / 1024.0                                         # one unit of the 1024 grid
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    body = squircle(size, S / 2, S / 2, 412 * u)
    if detail["shadow"]:
        sh = squircle(size, S / 2, S / 2 + 10 * u, 412 * u).filter(ImageFilter.GaussianBlur(14 * u))
        img.paste(Image.new("RGBA", size, (0, 0, 0, 255)), (0, 0), sh.point(lambda v: v * 0.30))
    bg = gradient(size, TEAL_TOP, TEAL_BOTTOM)
    img.paste(bg, (0, 0), body)
    if detail["light"]:                                     # soft light from the top
        hl = squircle(size, S / 2, S / 2 - 250 * u, 330 * u).filter(ImageFilter.GaussianBlur(90 * u))
        hl = ImageChops.multiply(hl, body).point(lambda v: v * 0.16)
        img.paste(Image.new("RGBA", size, (255, 255, 255, 255)), (0, 0), hl)

    sh = turtle_shapes(detail["head"], detail["legs"])
    f = detail["fit"] * u
    side_dy = (0.085 if detail["side"] else 0.0)
    fr = Frame(sh, (512 * u - f, 512 * u - f + 10 * u, 512 * u + f, 512 * u + f + 10 * u), angle=detail.get("angle", ANGLE),
               extra_down=side_dy)
    side_px = side_dy * fr.k
    skin_m = mask(size, [fr(p) for p in sh["skin"]])
    shell_m = mask(size, [fr(sh["shell"])])
    side_m = mask(size, [fr(sh["shell"])], (0, side_px)) if detail["side"] else Image.new("L", size, 0)
    sil = ImageChops.lighter(ImageChops.lighter(skin_m, shell_m), side_m)
    if detail["shadow"]:
        ts = sil.filter(ImageFilter.GaussianBlur(16 * u))
        ts = ImageChops.offset(ts, 0, int(22 * u))
        ts = ImageChops.multiply(ts, body).point(lambda v: v * 0.35)
        img.paste(Image.new("RGBA", size, (8, 50, 45, 255)), (0, 0), ts)
    img.paste(Image.new("RGBA", size, detail.get("skin", SKIN) + (255,)), (0, 0), skin_m)
    if detail["side"]:
        img.paste(Image.new("RGBA", size, SHELL_SIDE + (255,)), (0, 0), side_m)
    img.paste(gradient(size, SHELL_HI, SHELL_LO).convert("RGBA"), (0, 0), shell_m)
    sc = scute_mask(size, fr, detail["gap"] * u / fr.k, detail["level"], detail.get("hex", 0.46))
    sc = ImageChops.multiply(sc, shell_m)
    img.paste(gradient(size, SCUTE_HI, SCUTE_LO).convert("RGBA"), (0, 0), sc)
    img.paste(Image.new("RGBA", size, EYE + (255,)), (0, 0), mask(size, [fr(sh["eye"])]))
    return img.resize((px, px), Image.LANCZOS)


DETAIL = {
    1024: dict(level=2, gap=44, head=1.0, legs=1.0, fit=300, side=True, light=True, shadow=True),
    64: dict(level=2, gap=60, head=1.12, legs=1.1, fit=320, side=True, light=False, shadow=True),
    32: dict(level=1, gap=60, head=1.35, legs=1.35, fit=365, angle=60.0, side=False, light=False, shadow=False, hex=0.64),
    16: dict(level=0, gap=60, head=1.55, legs=1.6, fit=360, angle=84.0, skin=(0xF4, 0xEC, 0xD6), side=False, light=False, shadow=False, hex=0.66),
}


# ---------------------------------------------------------------- the turtle inside the app's windows
# The app icon's turtle without its tile, on a transparent background, for the panel header, the task list and the
# crawl while a task runs. Same colours; a thin dark-teal rim keeps the pale shell and skin readable on a light
# window, and the pale fills carry it on a dark one. Each picture comes at 1x and 2x pixels for its point size.
RIM = (0x0E, 0x5A, 0x51)
ART = {
    # name: (points, angle); the detail follows the pixel size (art_detail)
    "turtle": (32, ANGLE),                         # the icon's pose: panel header
    "turtle-small": (16, 60.0),                    # task list row ("working"); turned like the 32 px icon
    "crawl": (24, 90.0),                           # heading right, frames crawl-0..3 (see CRAWL_STEPS)
}
CRAWL_STEPS = (0.0, 1.0, 0.0, -1.0)                # one full stride: still, left pair forward, still, right pair


def art_detail(px):
    """Fewer, bigger parts as the picture gets smaller (as the hand-simplified icon masters do)."""
    if px >= 48:
        return dict(level=2, gap=0.17, head=1.08, legs=1.08, side=True, rim=0.045)
    if px >= 28:
        return dict(level=1, gap=0.2, head=1.25, legs=1.25, side=True, rim=0.07, hex=0.6)
    return dict(level=1, gap=0.2, head=1.45, legs=1.45, side=False, rim=0.10, hex=0.64)


def turtle_art(px, angle, step=0.0):
    d = art_detail(px)
    ss = 16
    S = px * ss
    size = (S, S)
    rim = d["rim"]                                         # in shell units
    still = turtle_shapes(d["head"], d["legs"])            # framed on the still pose so the crawl frames line up
    sh = turtle_shapes(d["head"], d["legs"], step)
    side_dy = 0.085 if d["side"] else 0.0
    pad = S * 0.03
    fr = Frame(still, (pad, pad, S - pad, S - pad), angle=angle, extra_down=side_dy + 2 * rim)
    # Frame fits the bare figure; shrink so the rim fits inside the canvas too
    k0 = fr.k
    fr.k = k0 / (1 + 2.4 * rim)
    fr.ox = S / 2 - (S / 2 - fr.ox) * fr.k / k0
    fr.oy = S / 2 - (S / 2 - fr.oy) * fr.k / k0
    side_px = side_dy * fr.k
    skin_p = [fr(p) for p in sh["skin"]]
    shell_p = fr(sh["shell"])
    r = rim * fr.k
    skin_m = mask(size, skin_p)
    shell_m = mask(size, [shell_p])
    side_m = mask(size, [shell_p], (0, side_px)) if d["side"] else Image.new("L", size, 0)
    outline = [offset_poly(p, -r) for p in skin_p + [shell_p]]
    rim_m = mask(size, outline)
    if d["side"]:
        rim_m = ImageChops.lighter(rim_m, mask(size, [offset_poly(shell_p, -r)], (0, side_px)))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.paste(Image.new("RGBA", size, RIM + (255,)), (0, 0), rim_m)
    img.paste(Image.new("RGBA", size, SKIN + (255,)), (0, 0), skin_m)
    if d["side"]:
        img.paste(Image.new("RGBA", size, SHELL_SIDE + (255,)), (0, 0), side_m)
    # the rim between shell and legs/head, so the shell reads as lying on top of them
    img.paste(Image.new("RGBA", size, RIM + (255,)), (0, 0),
              ImageChops.subtract(mask(size, [offset_poly(shell_p, -r * 0.6)]), shell_m))
    img.paste(gradient(size, SHELL_HI, SHELL_LO).convert("RGBA"), (0, 0), shell_m)
    sc = scute_mask(size, fr, d["gap"], d["level"], d.get("hex", 0.46))
    sc = ImageChops.multiply(sc, shell_m)
    img.paste(gradient(size, SCUTE_HI, SCUTE_LO).convert("RGBA"), (0, 0), sc)
    img.paste(Image.new("RGBA", size, EYE + (255,)), (0, 0), mask(size, [fr(sh["eye"])]))
    return img.resize((px, px), Image.LANCZOS)


def art_images():
    """{file stem: image}: <name>.png at 1x and <name>-2x.png at 2x pixels ('-2x', not '@2x': see png_bytes)."""
    out = {}
    for name, (pt, angle) in ART.items():
        steps = [(name + "-%d" % i, s) for i, s in enumerate(CRAWL_STEPS)] if name == "crawl" else [(name, 0.0)]
        for stem, s in steps:
            out[stem] = turtle_art(pt, angle, s)
            out[stem + "-2x"] = turtle_art(pt * 2, angle, s)
    return out


# ---------------------------------------------------------------- menu bar templates (36 x 36, alpha only)
MB_HEAD, MB_LEGS, MB_ANGLE = 1.55, 1.6, 84.0
def menubar(state):
    px, ss = 36, 16
    S = px * ss
    size = (S, S)
    sh = turtle_shapes(MB_HEAD, MB_LEGS)
    fr = Frame(sh, (1 * ss, 5 * ss, 35 * ss, 35 * ss), angle=MB_ANGLE)
    stroke = 3.0 * ss                                      # 1.5 pt
    gap = 2.0 * ss
    skin = [fr(p) for p in sh["skin"]]
    shell = fr(sh["shell"])
    # head and legs solid, set off from the shell by a thin gap; the shell is a ring (outline) or solid (filled)
    m = ImageChops.subtract(mask(size, skin), mask(size, [offset_poly(shell, -gap)]))
    m = ImageChops.lighter(m, mask(size, [shell]))
    if state in ("resting", "paused"):
        m = ImageChops.subtract(m, mask(size, [offset_poly(shell, stroke)]))
    bx, by = 29.5 * ss, 6.5 * ss                           # badge centre, top right
    if state == "needs":
        r = 4.6 * ss
        m = ImageChops.subtract(m, mask(size, [ellipse_pts(bx, by, r + gap, r + gap)]))
        m = ImageChops.lighter(m, mask(size, [ellipse_pts(bx, by, r, r)]))
    elif state == "problem":
        r = 6.3 * ss
        m = ImageChops.subtract(m, mask(size, [ellipse_pts(bx, by, r + gap, r + gap)]))
        badge = mask(size, [ellipse_pts(bx, by, r, r)])
        d = ImageDraw.Draw(badge)
        w = 1.25 * ss
        d.rounded_rectangle((bx - w, by - 4.2 * ss, bx + w, by + 1.0 * ss), radius=w, fill=0)
        d.ellipse((bx - w, by + 2.2 * ss, bx + w, by + 2.2 * ss + 2 * w), fill=0)
        m = ImageChops.lighter(m, badge)
    elif state == "paused":
        bw, bh, sp = 2.4 * ss, 9.0 * ss, 2.2 * ss
        x0 = bx - sp / 2 - bw; y0 = by - bh / 2
        cut = Image.new("L", size, 0)
        ImageDraw.Draw(cut).rounded_rectangle((x0 - gap, y0 - gap, bx + sp / 2 + bw + gap, y0 + bh + gap), radius=gap, fill=255)
        m = ImageChops.subtract(m, cut)
        bars = Image.new("L", size, 0)
        db = ImageDraw.Draw(bars)
        db.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=bw / 2.5, fill=255)
        db.rounded_rectangle((bx + sp / 2, y0, bx + sp / 2 + bw, y0 + bh), radius=bw / 2.5, fill=255)
        m = ImageChops.lighter(m, bars)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.putalpha(m)
    return out.resize((px, px), Image.LANCZOS)


# ---------------------------------------------------------------- disk-image background (points: 600 x 400)
FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/Library/Fonts", "/System/Library/Fonts/Supplemental"]


def font(bold, pt):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for d in FONT_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return ImageFont.truetype(p, pt)
    raise SystemExit("font not found: " + name)


def dmg_background(scale, app_name):
    W, H = 600 * scale, 400 * scale
    ss = 4
    S = (W * ss, H * ss)
    k = scale * ss
    img = gradient(S, (0xFB, 0xFA, 0xF5), (0xEC, 0xF4, 0xF1)).convert("RGBA")
    # two soft spots where the icons sit, so the eye goes there first
    for cx in (150, 450):
        spot = mask(S, [ellipse_pts(cx * k, 180 * k, 70 * k, 70 * k)]).filter(ImageFilter.GaussianBlur(18 * k))
        img.paste(Image.new("RGBA", S, (0x2B, 0xB3, 0xA3, 255)), (0, 0), spot.point(lambda v: v * 0.10))
    # the arrow: app -> Applications
    d = ImageDraw.Draw(img)
    col = (0x1C, 0x8E, 0x80, 255)
    y = 180 * k
    x0, x1 = 222 * k, 368 * k
    d.rounded_rectangle((x0, y - 5 * k, x1 - 26 * k, y + 5 * k), radius=5 * k, fill=col)
    d.polygon([(x1, y), (x1 - 34 * k, y - 22 * k), (x1 - 34 * k, y + 22 * k)], fill=col)
    # a small arrow from the second line to the Read Me First icon at (300, 320)
    y = 321 * k
    d.rounded_rectangle((238 * k, y - 1.6 * k, 246 * k, y + 1.6 * k), radius=1.6 * k, fill=col)
    d.polygon([(254 * k, y), (244 * k, y - 6 * k), (244 * k, y + 6 * k)], fill=col)
    img = img.resize((W, H), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    ink, soft = (0x1F, 0x2A, 0x28, 255), (0x4A, 0x57, 0x54, 255)
    f1 = font(True, 19 * scale)
    t1 = "Drag %s to Applications." % app_name
    d.text((W / 2, 52 * scale), t1, font=f1, fill=ink, anchor="mm")
    # second line sits next to the Read Me First icon (300, 320) and points at it
    f2 = font(False, 14 * scale)
    d.text((230 * scale, 311 * scale), "Then open “Read Me First”", font=f2, fill=soft, anchor="rm")
    d.text((230 * scale, 331 * scale), "for one extra step.", font=f2, fill=soft, anchor="rm")
    return img.convert("RGB")


# ---------------------------------------------------------------- output
# byte runs that the release's text scanners (prices, addresses) could read as words in compressed pixels:
# currency signs, a dollar sign before a digit, money words, something@host.
TEXTLIKE = re.compile(
    rb"\$\d|\xc2\xa3|\xe2\x82\xac|@[\w-]+\."
    rb"|usd|price|allowance|top.?up|fee|paid|dollar|credit|month|/\s?mo|eur|cad|gbp",
    re.I)


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png_bytes(img):
    """PNG with only IHDR/IDAT/IEND and no TEXTLIKE run: the release checks read every file as text. The
    compressed pixels are cut into several IDAT chunks inside any such run (a valid PNG may have any number of
    IDAT chunks), so the chunk header lands in the middle of it."""
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    raw = buf.getvalue()
    pos, ihdr, idat = 8, b"", b""
    while pos < len(raw):
        n = struct.unpack(">I", raw[pos:pos + 4])[0]
        kind, data = raw[pos + 4:pos + 8], raw[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            ihdr = data
        elif kind == b"IDAT":
            idat += data
        pos += 12 + n
    # cut inside every run; then each piece is checked on its own (a run cannot cross a chunk boundary: the next
    # chunk's length starts with byte 0), and a piece whose checksum makes a new run is split once more
    cuts = [0] + sorted({m.start() + 1 for m in TEXTLIKE.finditer(idat)}) + [len(idat)]
    body = b""
    for a, b in zip(cuts, cuts[1:]):
        seg = idat[a:b]
        for k in [0] + [len(seg) * j // 17 for j in range(1, 17)] + list(range(1, min(len(seg), 400))):
            enc = b"".join(_chunk(b"IDAT", x) for x in ((seg[:k], seg[k:]) if k else (seg,)) if x)
            if not TEXTLIKE.search(enc):
                body += enc
                break
        else:
            raise SystemExit("could not encode without a text-like run")
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + body + _chunk(b"IEND", b"")
    assert not TEXTLIKE.search(out)
    return out


def save(img, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = png_bytes(img)                                 # no text chunks: nothing but pixels
    with open(path, "wb") as f:
        f.write(data)
    assert Image.open(path).tobytes() == img.tobytes(), path
    print("wrote", os.path.relpath(path, MAC), img.size)


def contact_sheet(out_dir, icons, bars):
    os.makedirs(out_dir, exist_ok=True)
    sizes = [1024, 128, 64, 32, 16]
    W = 1024 + 40 + 128 + 30 + 64 + 30 + 32 + 30 + 16 + 40
    sheet = Image.new("RGB", (W, max(1064, 200 + 256 + 192 + 192 + 60) + 2 * 220), (236, 236, 236))
    x = 20
    for s in sizes:
        sheet.paste(icons[s], (x, 20), icons[s]); x += s + 30
    # small ones again, enlarged with nearest-neighbour, to judge the actual pixels
    y = 200
    for s_, z in ((64, 4), (32, 6), (16, 12)):
        big = icons[s_].resize((s_ * z,) * 2, Image.NEAREST)
        sheet.paste(big, (20 + 1024 + 30, y), big); y += big.size[1] + 20
    for row, (bgc, fg) in enumerate((((246, 246, 246), (0, 0, 0)), ((30, 30, 30), (255, 255, 255)))):
        y0 = 1064 + row * 220
        sheet.paste(bgc, (0, y0, W, y0 + 210))
        x = 20
        for name in bars:
            a = bars[name].getchannel("A")
            tile = Image.new("RGB", (36, 36), bgc); tile.paste(fg, (0, 0), a)
            sheet.paste(tile.resize((18, 18), Image.LANCZOS), (x, y0 + 10))      # real size at 1x
            sheet.paste(tile, (x + 30, y0 + 10))                                 # real pixels at 2x
            sheet.paste(tile.resize((144, 144), Image.NEAREST), (x, y0 + 56))
            x += 190
    sheet.save(os.path.join(out_dir, "sheet.png"))
    for s in sizes:
        icons[s].save(os.path.join(out_dir, "icon_%d.png" % s))
    print("contact sheet:", os.path.join(out_dir, "sheet.png"))


def art_sheet(out_dir, art):
    """The in-app turtles on a light and a dark window background: real size, then 6x nearest-neighbour."""
    names = [n for n in art if not n.endswith("-2x")]
    W, z = 40 + sum(art[n + "-2x"].size[0] * 3 + 30 for n in names), 3
    sheet = Image.new("RGB", (W, 2 * 230), (0, 0, 0))
    for row, bgc in enumerate(((0xEC, 0xEC, 0xEC), (0x28, 0x28, 0x28))):
        y0 = row * 230
        sheet.paste(bgc, (0, y0, W, y0 + 230))
        x = 20
        for n in names:
            one, two = art[n], art[n + "-2x"]
            sheet.paste(one, (x, y0 + 10), one)
            sheet.paste(two, (x + one.size[0] + 8, y0 + 10), two)
            big = two.resize((two.size[0] * z, two.size[1] * z), Image.NEAREST)
            sheet.paste(big, (x, y0 + 30 + two.size[1]), big)
            x += big.size[0] + 30
    sheet.save(os.path.join(out_dir, "inapp.png"))
    print("in-app sheet:", os.path.join(out_dir, "inapp.png"))


def main():
    sheet_dir = None
    if "--sheet" in sys.argv:
        sheet_dir = sys.argv[sys.argv.index("--sheet") + 1]
    with open(os.path.join(MAC, "brand.env")) as f:
        app_name = [ln.split("=", 1)[1].strip().strip('"') for ln in f if ln.startswith("APP_NAME=")][0]
    icons = {}
    icons[1024] = app_icon(1024, DETAIL[1024])
    save(icons[1024], os.path.join(RES, "AppIcon.png"))
    for s in (64, 32, 16):
        icons[s] = app_icon(s, DETAIL[s])
        save(icons[s], os.path.join(RES, "AppIcon-%d.png" % s))
    icons[128] = icons[1024].resize((128, 128), Image.LANCZOS)   # what sips makes from the 1024
    bars = {}
    for st in ("resting", "working", "needs", "problem", "paused"):
        bars[st] = menubar(st)
        save(bars[st], os.path.join(RES, "MenuBar", st + ".png"))
    art = art_images()
    for stem, img in art.items():
        save(img, os.path.join(RES, "Turtle", stem + ".png"))
    save(dmg_background(1, app_name), os.path.join(RES, "DMGBackground.png"))
    save(dmg_background(2, app_name), os.path.join(RES, "DMGBackground-2x.png"))
    if sheet_dir:
        contact_sheet(sheet_dir, icons, bars)
        art_sheet(sheet_dir, art)


if __name__ == "__main__":
    main()
