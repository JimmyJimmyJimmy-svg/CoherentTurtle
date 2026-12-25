"""meta_strip.py — hidden details removed from a file before it is shared (0.2 M3; owner decision 8: stripped by
default, shown before sending).

strip(src, dst, kind) writes a copy to dst and returns what was found in plain words:
  {"found": [...], "removed": [...], "kept": [...], "changed": bool}
  found    hidden details the file carried ("location", "camera and its settings", "date taken", "author", ...)
  removed  the ones taken out of the copy
  kept     the ones that could not be taken out of this kind of file (shown to the person before sending)

What is done, per kind of file (stdlib only; the original is never touched):
  JPEG      EXIF (location, camera, dates), XMP, IPTC/Photoshop and comment segments dropped; a picture that was
            turned by its EXIF orientation gets a minimal EXIF with that orientation only (so it is not shown sideways)
  PNG       text chunks (tEXt, zTXt, iTXt), eXIf and tIME dropped
  GIF       comment extensions and application extensions other than looping (NETSCAPE2.0/ANIMEXTS1.0) dropped
  WebP      EXIF and XMP chunks dropped, their flags cleared, the RIFF size fixed
  HEIC/AVIF Exif and XMP items overwritten with zeros in place (offsets stay valid; rotation lives elsewhere)
  MP4/MOV/M4A  'udta' and 'meta' boxes of the movie and its tracks renamed to 'free' (same size: offsets stay valid)
  docx/xlsx/pptx  author, last-modified-by, company and manager emptied in docProps; comment/tracked-change names kept;
            every picture stored inside (word/media, ppt/media, xl/media, the thumbnail, ...) stripped as above, and
            one that cannot be read reported kept (RC 020 A-M2: an Office file's photos carried their location)
  PDF       nothing removed (rewriting a PDF safely needs a PDF writer): its author/creator fields are reported kept,
            and so are the details (location, camera, date) of the photos written into it as they are
  others    copied as they are (plain text, tables, html, audio other than m4a: nothing hidden is looked for)
A file the stripper cannot read as its kind is copied unchanged and reported kept ("could not be checked").
Scope: known, common places only (F-CT-4): pixels and visible text are never changed, and a detail written into the
content itself (a name in a document's text, a street sign in a photo) is the content.
"""
from __future__ import annotations

import io
import re
import shutil
import struct
import zipfile
from pathlib import Path

LOCATION = "location"
CAMERA = "camera and its settings"
DATES = "date taken"
AUTHOR = "author or owner names"
SOFTWARE = "editing software"
COMMENTS = "comments"
XMP = "editing history and other hidden notes"
UNCHECKED = "hidden details (this kind of file could not be checked)"
EXTRA_IMAGE = "an extra picture stored inside it"
CUSTOM = "custom document properties"
NAMES = "names on comments or tracked changes"
PATHS = "the folder it was saved in"
PICTURES = "details inside its pictures that could not be checked (such as where they were taken)"
XMP_UUID = bytes.fromhex("be7acfcb97a942e89c71999491e3afac")


def _add(lst: list, w: str) -> None:
    if w not in lst:
        lst.append(w)


# --------------------------------------------------------------------------------------------- EXIF (TIFF) reading
def _exif_facts(tiff: bytes) -> tuple[list[str], int]:
    """What an EXIF block carries (plain words) and its orientation (1 when absent/unreadable)."""
    facts: list[str] = []
    orient = 1
    try:
        if tiff[:2] == b"II":
            e = "<"
        elif tiff[:2] == b"MM":
            e = ">"
        else:
            return [CAMERA], 1
        off = struct.unpack(e + "I", tiff[4:8])[0]
        seen = 0
        todo = [(off, "0")]
        while todo and seen < 8:
            off, which = todo.pop()
            seen += 1
            if off + 2 > len(tiff):
                continue
            n = struct.unpack(e + "H", tiff[off:off + 2])[0]
            for i in range(min(n, 512)):
                p = off + 2 + 12 * i
                if p + 12 > len(tiff):
                    break
                tag, typ = struct.unpack(e + "HH", tiff[p:p + 4])
                if which == "0":
                    if tag == 0x0112:
                        orient = struct.unpack(e + "H", tiff[p + 8:p + 10])[0]
                    elif tag in (0x010F, 0x0110, 0xA434):
                        _add(facts, CAMERA)
                    elif tag in (0x013B, 0x8298):
                        _add(facts, AUTHOR)
                    elif tag == 0x0131:
                        _add(facts, SOFTWARE)
                    elif tag == 0x0132:
                        _add(facts, DATES)
                    elif tag == 0x8825:
                        _add(facts, LOCATION)
                    elif tag == 0x8769:
                        todo.append((struct.unpack(e + "I", tiff[p + 8:p + 12])[0], "exif"))
                elif which == "exif":
                    if tag in (0x9003, 0x9004):
                        _add(facts, DATES)
                    elif tag in (0x829A, 0x829D, 0x8827, 0x920A, 0xA432, 0xA433, 0xA434, 0xA431):
                        _add(facts, CAMERA)
                    elif tag == 0xA430:
                        _add(facts, AUTHOR)
    except (struct.error, IndexError):
        _add(facts, CAMERA)
    if not facts:
        facts.append(CAMERA)        # an EXIF block with none of the above still says what made the picture
    return facts, orient if 1 <= orient <= 8 else 1


def _orientation_exif(orient: int) -> bytes:
    """APP1 with a TIFF holding one tag: Orientation."""
    tiff = b"MM\x00\x2a" + struct.pack(">I", 8) + struct.pack(">H", 1) + \
        struct.pack(">HHI", 0x0112, 3, 1) + struct.pack(">HH", orient, 0) + struct.pack(">I", 0)
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


# -------------------------------------------------------------------------------------------------------- JPEG
def _jpeg(data: bytes, rep: dict) -> bytes:
    if data[:2] != b"\xff\xd8":
        raise ValueError("not jpeg")
    out = io.BytesIO()
    out.write(b"\xff\xd8")
    i = 2
    orient = 1
    while i < len(data):
        if data[i] != 0xFF:
            raise ValueError("bad marker")
        while i < len(data) and data[i] == 0xFF:
            i += 1
        if i >= len(data):
            raise ValueError("cut")
        m = data[i]
        i += 1
        if m in (0x01,) or 0xD0 <= m <= 0xD7:
            out.write(bytes([0xFF, m]))
            continue
        if m == 0xD9:
            out.write(b"\xff\xd9")
            if data[i:].strip(b"\x00"):
                _add(rep["found"], EXTRA_IMAGE)       # e.g. a second picture with its own location (check M4)
            break
        if i + 2 > len(data):
            raise ValueError("cut")
        ln = struct.unpack(">H", data[i:i + 2])[0]
        if ln < 2 or i + ln > len(data):
            raise ValueError("cut")
        seg = data[i + 2:i + ln]
        whole = bytes([0xFF, m]) + data[i:i + ln]
        i += ln
        if m == 0xDA:                  # start of scan: copied up to the picture's end marker, nothing after it
            out.write(whole)
            end = _jpeg_end(data, i)
            out.write(data[i:end])
            if data[end:].strip(b"\x00"):
                _add(rep["found"], EXTRA_IMAGE)
            break
        drop = False
        if m == 0xE1:
            if seg.startswith(b"Exif\x00\x00"):
                facts, o = _exif_facts(seg[6:])
                for f in facts:
                    _add(rep["found"], f)
                orient = o
                drop = True
            else:
                _add(rep["found"], XMP)
                drop = True
        elif m == 0xED:
            _add(rep["found"], AUTHOR if b"8BIM" in seg[:64] else XMP)
            drop = True
        elif m == 0xFE:
            if seg.strip(b"\x00 "):
                _add(rep["found"], COMMENTS)
            drop = True
        elif m == 0xE2 and seg.startswith(b"MPF\x00"):
            _add(rep["found"], EXTRA_IMAGE)          # the index of extra pictures stored after the end (dropped too)
            drop = True
        elif 0xE3 <= m <= 0xEC or m == 0xEF:
            _add(rep["found"], XMP)
            drop = True
        if drop:
            continue
        out.write(whole)
    body = out.getvalue()
    if orient != 1:                     # put a minimal orientation-only EXIF right after SOI (+ JFIF if any)
        at = 2
        if body[2:4] == b"\xff\xe0":
            at = 4 + struct.unpack(">H", body[4:6])[0]
        body = body[:at] + _orientation_exif(orient) + body[at:]
    return body


def _jpeg_end(data: bytes, i: int) -> int:
    """The end of the picture: just after the EOI that closes the scans starting at i (markers inside entropy-coded
    data are byte-stuffed, so FF D9 not preceded by a stuffing pattern is the end; later scans and tables are walked)."""
    j = i
    n = len(data)
    while j < n - 1:
        k = data.find(b"\xff", j)
        if k < 0 or k + 1 >= n:
            return n
        b = data[k + 1]
        if b == 0xD9:
            return k + 2
        if b == 0x00 or b == 0xFF or 0xD0 <= b <= 0xD7:
            j = k + 1 if b == 0xFF else k + 2
            continue
        if k + 4 > n:                               # another segment between scans (DHT, SOS, DRI...): skip it
            return n
        j = k + 2 + struct.unpack(">H", data[k + 2:k + 4])[0]
    return n


# --------------------------------------------------------------------------------------------------------- PNG
PNG_DROP = {b"tEXt": XMP, b"zTXt": XMP, b"iTXt": XMP, b"eXIf": CAMERA, b"tIME": DATES}


def _png(data: bytes, rep: dict) -> bytes:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not png")
    out = io.BytesIO()
    out.write(data[:8])
    i = 8
    while i + 8 <= len(data):
        ln = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8]
        end = i + 12 + ln
        if end > len(data):
            raise ValueError("cut")
        if typ in PNG_DROP:
            what = PNG_DROP[typ]
            if typ == b"eXIf":
                for f in _exif_facts(data[i + 8:i + 8 + ln])[0]:
                    _add(rep["found"], f)
            elif typ in (b"tEXt", b"iTXt", b"zTXt"):
                key = data[i + 8:i + 8 + min(ln, 80)].split(b"\x00")[0].lower()
                what = {b"author": AUTHOR, b"copyright": AUTHOR, b"software": SOFTWARE, b"creation time": DATES,
                        b"comment": COMMENTS, b"description": COMMENTS}.get(key, XMP)
                _add(rep["found"], what)
            else:
                _add(rep["found"], what)
        else:
            out.write(data[i:end])
        i = end
        if typ == b"IEND":
            break
    return out.getvalue()


# --------------------------------------------------------------------------------------------------------- GIF
def _gif(data: bytes, rep: dict) -> bytes:
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise ValueError("not gif")
    out = io.BytesIO()
    flags = data[10]
    i = 13 + ((3 * (2 << (flags & 7))) if flags & 0x80 else 0)
    out.write(data[:i])

    def blocks(j: int) -> int:
        while True:
            if j >= len(data):
                raise ValueError("cut")
            n = data[j]
            j += 1 + n
            if n == 0:
                return j
    while i < len(data):
        b = data[i]
        if b == 0x3B:
            out.write(b"\x3b")
            break
        if b == 0x2C:
            f = data[i + 9]
            j = i + 10 + ((3 * (2 << (f & 7))) if f & 0x80 else 0)
            j = blocks(j + 1)          # LZW minimum code size, then data sub-blocks
            out.write(data[i:j])
            i = j
            continue
        if b == 0x21:
            label = data[i + 1]
            j = blocks(i + 2)
            if label == 0xFE:
                _add(rep["found"], COMMENTS)
            elif label == 0xFF and data[i + 3:i + 14] not in (b"NETSCAPE2.0", b"ANIMEXTS1.0"):
                _add(rep["found"], XMP)
            else:
                out.write(data[i:j])
            i = j
            continue
        raise ValueError("bad block")
    return out.getvalue()


# -------------------------------------------------------------------------------------------------------- WebP
def _webp(data: bytes, rep: dict) -> bytes:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not webp")
    chunks = []
    i = 12
    while i + 8 <= len(data):
        cc = data[i:i + 4]
        ln = struct.unpack("<I", data[i + 4:i + 8])[0]
        end = i + 8 + ln + (ln & 1)
        if i + 8 + ln > len(data):
            raise ValueError("cut")
        chunks.append([cc, bytearray(data[i + 8:i + 8 + ln])])
        i = end
    keep = []
    for cc, body in chunks:
        if cc == b"EXIF":
            for f in _exif_facts(bytes(body[6:] if body[:6] == b"Exif\x00\x00" else body))[0]:
                _add(rep["found"], f)
            continue
        if cc == b"XMP ":
            _add(rep["found"], XMP)
            continue
        keep.append([cc, body])
    for cc, body in keep:
        if cc == b"VP8X" and body:
            body[0] &= ~(0x08 | 0x04) & 0xFF
    out = io.BytesIO()
    for cc, body in keep:
        out.write(cc + struct.pack("<I", len(body)) + bytes(body) + (b"\x00" if len(body) & 1 else b""))
    payload = b"WEBP" + out.getvalue()
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


# ----------------------------------------------------------------------------------------------- ISO BMFF boxes
def _boxes(buf, start: int, end: int):
    """(type, box start, header length, box end) for each box in [start, end)."""
    i = start
    n = 0
    while i + 8 <= end and n < 100000:
        n += 1
        size = struct.unpack(">I", buf[i:i + 4])[0]
        typ = bytes(buf[i + 4:i + 8])
        hdr = 8
        if size == 1:
            if i + 16 > end:
                raise ValueError("cut")
            size = struct.unpack(">Q", buf[i + 8:i + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - i
        if size < hdr or i + size > end:
            raise ValueError("bad box")
        yield typ, i, hdr, i + size
        i += size


def _movie(data: bytes, rep: dict) -> bytes:
    """MP4/MOV/M4A: the movie's and its tracks' udta/meta boxes renamed to 'free' (same size, offsets intact)."""
    buf = bytearray(data)
    hit = False

    def mark(s: int, e: int) -> None:
        nonlocal hit
        part = bytes(buf[s:e])
        if b"\xa9xyz" in part or b"location.ISO6709" in part or b"location" in part[:4096] or b"loci" in part:
            _add(rep["found"], LOCATION)
        if b"\xa9mak" in part or b"\xa9mod" in part or b"quicktime.make" in part or b"quicktime.model" in part:
            _add(rep["found"], CAMERA)
        if b"\xa9day" in part or b"creationdate" in part:
            _add(rep["found"], DATES)
        if b"\xa9ART" in part or b"\xa9aut" in part or b"author" in part:
            _add(rep["found"], AUTHOR)
        if b"\xa9too" in part or b"\xa9swr" in part or b"software" in part:
            _add(rep["found"], SOFTWARE)
        hit = True
    top = list(_boxes(buf, 0, len(buf)))
    if not top or top[0][0] not in (b"ftyp", b"wide", b"free", b"mdat", b"moov", b"skip", b"pnot"):
        raise ValueError("not a movie")
    for typ, s, h, e in top:
        if typ == b"uuid" and bytes(buf[s + h:s + h + 16]) == XMP_UUID or typ == b"meta":
            mark(s, e)                              # XMP (creator, location) at the top level
            if not rep["found"]:
                rep["found"].append(XMP)
            buf[s + 4:s + 8] = b"free"
            continue
        if typ != b"moov":
            continue
        for t2, s2, h2, e2 in list(_boxes(buf, s + h, e)):
            if t2 in (b"udta", b"meta"):
                mark(s2, e2)
                buf[s2 + 4:s2 + 8] = b"free"
            elif t2 == b"trak":
                for t3, s3, h3, e3 in list(_boxes(buf, s2 + h2, e2)):
                    if t3 in (b"udta", b"meta"):
                        mark(s3, e3)
                        buf[s3 + 4:s3 + 8] = b"free"
    if hit and not rep["found"]:
        rep["found"].append(XMP)
    return bytes(buf)


def _heif(data: bytes, rep: dict) -> bytes:
    """HEIC/AVIF: Exif and XMP items zeroed in place (iinf names them, iloc says where their bytes are)."""
    buf = bytearray(data)
    meta = next(((s, h, e) for t, s, h, e in _boxes(buf, 0, len(buf)) if t == b"meta"), None)
    if not meta:
        return data
    ms, mh, me = meta
    kids = {t: (s, h, e) for t, s, h, e in _boxes(buf, ms + mh + 4, me)}      # meta is a full box (+4)
    if b"iinf" not in kids or b"iloc" not in kids:
        return data
    s, h, e = kids[b"iinf"]
    ver = buf[s + h]
    p = s + h + 4
    p += 2 if ver == 0 else 4
    wanted: dict[int, str] = {}
    for t, bs, bh, be in _boxes(buf, p, e):
        if t != b"infe" or len(wanted) > 64:
            continue
        v = buf[bs + bh]
        q = bs + bh + 4
        if v < 2:
            continue
        iid = struct.unpack(">H", buf[q:q + 2])[0] if v == 2 else struct.unpack(">I", buf[q:q + 4])[0]
        q += 2 if v == 2 else 4
        q += 2                                                              # protection index
        itype = bytes(buf[q:q + 4])
        if itype == b"Exif":
            wanted[iid] = "exif"
        elif itype == b"mime" and b"xmp" in bytes(buf[q:be]).lower():
            wanted[iid] = "xmp"
    if not wanted:
        return data
    s, h, e = kids[b"iloc"]
    ver = buf[s + h]
    p = s + h + 4
    osz, lsz = buf[p] >> 4, buf[p] & 15
    bsz, isz = buf[p + 1] >> 4, (buf[p + 1] & 15) if ver in (1, 2) else 0
    p += 2

    def rd(n: int) -> int:
        nonlocal p
        if n == 0:
            return 0
        v = int.from_bytes(buf[p:p + n], "big")
        p += n
        return v
    count = rd(2 if ver < 2 else 4)
    for _ in range(min(count, 100000)):
        iid = rd(2 if ver < 2 else 4)
        method = rd(2) & 15 if ver in (1, 2) else 0
        rd(2)                                                               # data reference index
        base = rd(bsz)
        ext = rd(2)
        for _ in range(min(ext, 10000)):
            if isz:
                rd(isz)
            off = rd(osz)
            ln = rd(lsz)
            if iid in wanted and method == 0 and 0 < base + off and base + off + ln <= len(buf):
                part = bytes(buf[base + off:base + off + ln])
                if not part.strip(b"\x00"):
                    continue                                                # already emptied
                if wanted[iid] == "exif":
                    t = part.find(b"MM\x00\x2a")
                    t = part.find(b"II\x2a\x00") if t < 0 else t
                    for f in (_exif_facts(part[t:])[0] if t >= 0 else [CAMERA]):
                        _add(rep["found"], f)
                else:
                    _add(rep["found"], XMP)
                buf[base + off:base + off + ln] = bytes(ln)
    return bytes(buf)


# ------------------------------------------------------------------------------------------------------ Office
OFFICE_EMPTY = [(b"dc:creator", AUTHOR), (b"cp:lastModifiedBy", AUTHOR), (b"Company", AUTHOR), (b"Manager", AUTHOR),
                (b"cp:lastPrinted", DATES)]


ODF_EMPTY = [(b"meta:initial-creator", AUTHOR), (b"dc:creator", AUTHOR), (b"meta:printed-by", AUTHOR),
             (b"meta:generator", SOFTWARE)]
ABS_PATH = re.compile(rb"<x15ac:absPath\b[^>]*/>|<x15ac:absPath\b[^>]*>.*?</x15ac:absPath>", re.S)


def _office(src: Path, dst: Path, rep: dict) -> None:
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w") as zo:
        names = zi.namelist()
        for info in zi.infolist():
            raw = zi.read(info)
            if info.filename == "xl/workbook.xml" and ABS_PATH.search(raw):
                _add(rep["found"], PATHS)
                raw = ABS_PATH.sub(b"", raw)
            if info.filename == "meta.xml":            # OpenDocument
                for tag, what in ODF_EMPTY:
                    pat = re.compile(rb"(<" + re.escape(tag) + rb"(?:\s[^>]*)?>)([^<]+)(</" + re.escape(tag) + rb">)")
                    if pat.search(raw):
                        _add(rep["found"], what)
                        raw = pat.sub(rb"\1\3", raw)
            if info.filename == "docProps/custom.xml" and b"<property" in raw:
                _add(rep["found"], CUSTOM)
                _add(rep["kept"], CUSTOM)
            if info.filename.startswith("word/") and info.filename.endswith(".xml") and \
                    re.search(rb"<w:(ins|del|moveFrom|moveTo)\b[^>]*w:author=", raw):
                _add(rep["found"], NAMES)
                _add(rep["kept"], NAMES)
            if not info.is_dir() and _image_fn(raw) is not None:     # a picture stored inside: stripped like one
                raw = _inner_picture(raw, rep)
            if info.filename in ("docProps/core.xml", "docProps/app.xml"):
                for tag, what in OFFICE_EMPTY:
                    pat = re.compile(rb"(<" + re.escape(tag) + rb"(?:\s[^>]*)?>)([^<]+)(</" + re.escape(tag) + rb">)")
                    if pat.search(raw):
                        _add(rep["found"], what)
                        raw = pat.sub(rb"\1\3", raw)
            zo.writestr(info, raw)
        if any(n.endswith("comments.xml") or n.endswith("people.xml") or "/comments/" in n for n in names):
            _add(rep["found"], NAMES)
            _add(rep["kept"], NAMES)


def _inner_picture(raw: bytes, rep: dict) -> bytes:
    """A picture inside another file (an Office zip): its stripped bytes; what it carried goes into rep (found).
    One that cannot be read stays as it is and is reported kept."""
    fn = _image_fn(raw)
    sub: dict = {"found": [], "removed": [], "kept": []}
    try:
        out = fn(raw, sub) if fn else raw
    except (ValueError, struct.error, IndexError):
        _add(rep["found"], PICTURES)
        _add(rep["kept"], PICTURES)
        return raw
    for f in sub["found"]:
        _add(rep["found"], f)
    for f in sub["kept"]:
        _add(rep["kept"], f)
    return out


def _image_fn(data: bytes):
    """The stripper for a picture's bytes (None when they are not a picture it rewrites; TIFF is reported only)."""
    if data[:2] == b"\xff\xd8":
        return _jpeg
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return _png
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return _gif
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp
    if data[4:8] == b"ftyp" and data[8:12] in HEIF_BRANDS:
        return _heif
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return _tiff_report
    return None


def _tiff_report(data: bytes, rep: dict) -> bytes:
    """TIFF / DNG: the picture IS an EXIF structure; not rewritten, what it carries is reported kept."""
    for f in _exif_facts(data)[0]:
        _add(rep["found"], f)
        _add(rep["kept"], f)
    return data


HEIF_BRANDS = (b"heic", b"heix", b"mif1", b"msf1", b"heim", b"heis", b"avif", b"avis", b"hevc", b"hevx")


# --------------------------------------------------------------------------------------------------------- PDF
def _pdf_report(data: bytes, rep: dict) -> None:
    head = data[:2 * 1024 * 1024] + data[-2 * 1024 * 1024:]
    for key, what in ((rb"/Author\s*[(<]", AUTHOR), (rb"/Creator\s*[(<]", SOFTWARE), (rb"/Producer\s*[(<]", SOFTWARE),
                      (rb"/CreationDate\s*[(<]", DATES), (rb"/Type\s*/Metadata", XMP)):
        if re.search(key, head):
            _add(rep["found"], what)
            _add(rep["kept"], what)
    i = data.find(b"Exif\x00\x00")                    # photos are written into a PDF as they are (DCT streams):
    n = 0                                              # their EXIF travels with it and is not removed (RC 020 A-M2)
    while i >= 0 and n < 256:
        n += 1
        t = data[i + 6:i + 6 + 65536]
        facts = _exif_facts(t)[0] if t[:4] in (b"II*\x00", b"MM\x00*") else []
        for f in facts:
            _add(rep["found"], f)
            _add(rep["kept"], f)
        i = data.find(b"Exif\x00\x00", i + 6)


# ---------------------------------------------------------------------------------------------------- dispatch
def strip(src, dst, kind: str = "", ext: str = "") -> dict:
    """A stripped copy of src at dst; what was found / removed / kept. Never raises on a file it cannot parse."""
    src, dst = Path(src), Path(dst)
    rep: dict = {"found": [], "removed": [], "kept": [], "changed": False}
    data = src.read_bytes()
    ext = (ext or src.suffix.lstrip(".")).lower()
    fn = None
    if data[:2] == b"\xff\xd8":
        fn = _jpeg
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        fn = _png
    elif data[:6] in (b"GIF87a", b"GIF89a"):
        fn = _gif
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        fn = _webp
    elif data[4:8] == b"ftyp" and data[8:12] in HEIF_BRANDS:
        fn = _heif
    elif data[4:8] in (b"ftyp", b"moov", b"wide", b"mdat", b"free", b"skip"):
        fn = _movie
    if data[:4] == b"PK\x03\x04" and (ext in ("docx", "xlsx", "pptx", "docm", "xlsm", "pptm", "odt", "ods", "odp")
                                       or b"docProps/" in data[:65536] or b"meta.xml" in data[-65536:]):
        try:
            tmp = dst.with_name(dst.name + ".zip-tmp")
            _office(src, tmp, rep)
            tmp.replace(dst)
            rep["removed"] = [f for f in rep["found"] if f not in rep["kept"]]
            rep["changed"] = bool(rep["removed"])
            return rep
        except (zipfile.BadZipFile, OSError, ValueError, KeyError, RuntimeError):
            dst.with_name(dst.name + ".zip-tmp").unlink(missing_ok=True)
            rep = {"found": [UNCHECKED], "removed": [], "kept": [UNCHECKED], "changed": False}
            shutil.copyfile(src, dst)
            return rep
    if data[:5] == b"%PDF-":
        _pdf_report(data, rep)
    if data[:4] in (b"II*\x00", b"MM\x00*"):          # TIFF / DNG: the picture IS an EXIF structure; not rewritten
        facts = _exif_facts(data)[0]
        for f in facts:
            _add(rep["found"], f)
            _add(rep["kept"], f)
    if data[:4] == b"\x1a\x45\xdf\xa3":                # WebM / MKV: tags not rewritten
        _add(rep["found"], UNCHECKED)
        _add(rep["kept"], UNCHECKED)
    if fn is None:
        dst.write_bytes(data)
        return rep
    try:
        out = fn(data, rep)
    except (ValueError, struct.error, IndexError):
        dst.write_bytes(data)
        return {"found": [UNCHECKED], "removed": [], "kept": [UNCHECKED], "changed": False}
    dst.write_bytes(out)
    rep["removed"] = [f for f in rep["found"] if f not in rep["kept"]]
    rep["changed"] = out != data
    return rep
