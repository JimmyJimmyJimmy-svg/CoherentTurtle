#!/usr/bin/env python3
"""0.2 M3 Share: an artifact goes from one turtle to a linked one and lands in the other's quarantine (core/mesh/
share.py, core/turtle/meta_strip.py, mesh.py offer/got/withdraw notes).

Folder links run everywhere (pure Python, the real CLI as the app calls it). Internet links run when a turtle-net with
the relay feature is there (TURTLE_NET_BIN, as test_mesh3.py), everything on loopback. TURTLE_TEST_AUTO_RECEIVE=1 is
the stand-in for "tasks run in the macOS sandbox" off a Mac (on a Mac the real check decides; see test_auto_*).
"""
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import base64
import hashlib
import io
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "mesh"))
sys.path.insert(0, str(KIT / "core" / "turtle"))
import mesh as M  # noqa: E402
import share as S  # noqa: E402
import meta_strip as MS  # noqa: E402
import artifact_ledger as al  # noqa: E402
import quarantine as Q  # noqa: E402

sys.modules.setdefault("mesh", M)

JPEG8 = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxOUlNSMj5a"
    "YVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT0//wAARCAAI"
    "AAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJx"
    "FDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWW"
    "l5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAEC"
    "AwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2"
    "Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU"
    "1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDLooor6I+cP//Z")


def exif_app1(orient=6, gps=True, make=b"Apple\x00", artist=b"Jo Doe\x00") -> bytes:
    """A real EXIF APP1 (big-endian TIFF): Make, Artist, Orientation, a GPS IFD with a latitude ref."""
    entries, extra = [], b""
    n = 3 + (1 if gps else 0)
    ifd0 = 8
    data_at = ifd0 + 2 + 12 * n + 4
    blobs = []

    def ascii_entry(tag, val):
        nonlocal data_at
        if len(val) <= 4:
            return struct.pack(">HHI", tag, 2, len(val)) + val.ljust(4, b"\x00")
        e = struct.pack(">HHII", tag, 2, len(val), data_at)
        blobs.append(val)
        data_at += len(val)
        return e
    entries.append(ascii_entry(0x010F, make))
    entries.append(struct.pack(">HHI", 0x0112, 3, 1) + struct.pack(">HH", orient, 0))
    entries.append(ascii_entry(0x013B, artist))
    gps_at = None
    if gps:
        gps_at = data_at + sum(0 for _ in [])
        entries.append(struct.pack(">HHII", 0x8825, 4, 1, 0))     # patched below
    body = b"".join(blobs)
    gps_ifd = b""
    if gps:
        gps_at = data_at
        gps_ifd = struct.pack(">H", 1) + struct.pack(">HHI", 0x0001, 2, 2) + b"N\x00\x00\x00" + struct.pack(">I", 0)
        entries[-1] = struct.pack(">HHII", 0x8825, 4, 1, gps_at)
    tiff = b"MM\x00\x2a" + struct.pack(">I", ifd0) + struct.pack(">H", n) + b"".join(entries) + struct.pack(">I", 0) \
        + body + gps_ifd
    del extra
    seg = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(seg) + 2) + seg


def jpeg_with_details() -> bytes:
    xmp = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta><dc:creator>Jo Doe</dc:creator></x:xmpmeta>"
    com = b"taken at home"
    at = 2 + 2 + struct.unpack(">H", JPEG8[4:6])[0]                     # after SOI + JFIF APP0
    return JPEG8[:at] + exif_app1() + b"\xff\xe1" + struct.pack(">H", len(xmp) + 2) + xmp + \
        b"\xff\xfe" + struct.pack(">H", len(com) + 2) + com + JPEG8[at:]


def png_with_text(size_pad=0) -> bytes:
    def chunk(t, d):
        import zlib
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    import zlib
    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * 2 for _ in range(2))
    pad = os.urandom(size_pad) if size_pad else b""
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"tEXt", b"Author\x00Jo Doe") + \
        chunk(b"IDAT", zlib.compress(raw)) + (chunk(b"teSt", pad) if pad else b"") + chunk(b"IEND", b"")


def box(t, body):
    return struct.pack(">I", 8 + len(body)) + t + body


def mp4_with_location() -> bytes:
    udta = box(b"udta", box(b"\xa9xyz", b"\x00\x0c\x15\xc7+40.7-074.0/") + box(b"\xa9mak", b"\x00\x05\x00\x00Apple"))
    trak = box(b"trak", box(b"tkhd", bytes(84)) + box(b"meta", bytes(4) + box(b"hdlr", bytes(25))))
    moov = box(b"moov", box(b"mvhd", bytes(100)) + trak + udta)
    return box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2mp41") + moov + box(b"mdat", os.urandom(512))


def docx_with_author() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                   'officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/'
                   'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.'
                   'org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body>'
                   '</w:document>')
        z.writestr("docProps/core.xml", '<?xml version="1.0"?><cp:coreProperties xmlns:cp="x" xmlns:dc="y">'
                   '<dc:creator>Jo Doe</dc:creator><cp:lastModifiedBy>Jo Doe</cp:lastModifiedBy>'
                   '<dc:title>Plan</dc:title></cp:coreProperties>')
        z.writestr("docProps/app.xml", '<?xml version="1.0"?><Properties><Company>Doe Inc</Company></Properties>')
    return b.getvalue()


# ================================================================================================= units
class Units(unittest.TestCase):
    def test_piece_roundtrip_and_every_swap_refused(self):
        sec = os.urandom(32)
        data = os.urandom(S.CHUNK)
        blob = S.seal_piece(sec, "a", "0123456789abcdef", 3, 16, data)
        self.assertEqual(len(blob), S.CHUNK + S.SEAL_OVER)
        self.assertEqual(S.open_piece(sec, "a", "0123456789abcdef", 3, 16, blob), data)
        for args in (("b", "0123456789abcdef", 3, 16), ("a", "0123456789abcdee", 3, 16),
                     ("a", "0123456789abcdef", 4, 16), ("a", "0123456789abcdef", 3, 64)):
            with self.assertRaises(S.Refused):
                S.open_piece(sec, *args, blob)
        bad = bytearray(blob)
        bad[100] ^= 1
        with self.assertRaises(S.Refused):
            S.open_piece(sec, "a", "0123456789abcdef", 3, 16, bytes(bad))
        with self.assertRaises(S.Refused):
            S.open_piece(os.urandom(32), "a", "0123456789abcdef", 3, 16, blob)
        # no piece can be read as a mesh note and the reverse (different labels, different magic)
        with self.assertRaises(M.Refused):
            M.unseal(sec, "a", 1, blob[:2000])

    def test_sizes_are_padded_to_buckets(self):
        self.assertEqual(S.padded_count(1), 16)
        self.assertEqual(S.padded_count(16 * S.CHUNK), 16)
        self.assertEqual(S.padded_count(16 * S.CHUNK + 1), 64)
        self.assertEqual(S.padded_count(S.ARTIFACT_MAX) % 64, 0)
        self.assertLess(S.padded_count(S.ARTIFACT_MAX) * (S.CHUNK + S.SEAL_OVER), S.NET_DAY_BYTES)
        # the whole day's 1 GB of pieces fits the turtle-net budget the link is given while fetching (Rust ceiling)
        self.assertLessEqual(S.NET_DAY_BYTES, 1200 * 1024 * 1024)
        self.assertLessEqual(S.NET_DAY_FILES, 30000)
        self.assertLessEqual(S.CHUNK + S.SEAL_OVER, 65536)        # turtle-net's MAX_FILE

    def test_who_reads_shares(self):
        for v, ok in (("0.1.8", False), ("0.1.9", False), ("0.2.0-test.4", False), ("0.2.0-test.5", True),
                      ("0.2.0", True), ("0.2.1", True), ("0.3.0", True), ("garbage", False), (None, False)):
            self.assertEqual(S.reads_shares(v), ok, v)

    def test_offer_notes_are_typed(self):
        sec = os.urandom(32)

        def note(**kw):
            b = {"kind": "offer", "at": 1, "offer": "a" * 16, "what": "image", "title": "Plan", "bytes": 10,
                 "sha256": "b" * 64, "chunks": 16, "note": "hi", "via": ""}
            b.update(kw)
            return b
        self.assertEqual(M.unseal(sec, "a", 1, M.seal(sec, "a", 1, note()))["what"], "image")
        for bad in ({"what": "program"}, {"bytes": 0}, {"bytes": S.ARTIFACT_MAX + 1}, {"bytes": True},
                    {"sha256": "z" * 64}, {"offer": "a" * 15}, {"title": "x" * 81}, {"note": "x" * 501},
                    {"via": "x" * 20}, {"chunks": "16"}, {"extra": 1}):
            with self.subTest(bad=bad), self.assertRaises(M.Refused):
                M.unseal(sec, "a", 1, M.seal(sec, "a", 1, note(**bad)))
        self.assertEqual(M.unseal(sec, "a", 1, M.seal(sec, "a", 1, note(title="A\u202eB")))["title"], "AB")
        for bad in ({"result": "maybe"}, {"why": "x" * 201}):
            g = {"kind": "got", "at": 1, "offer": "a" * 16, "result": "received", "why": ""}
            g.update(bad)
            with self.assertRaises(M.Refused):
                M.unseal(sec, "a", 1, M.seal(sec, "a", 1, g))
        with self.assertRaises(M.Refused):
            M.unseal(sec, "a", 1, M.seal(sec, "a", 1, {"kind": "withdraw", "at": 1, "offer": "a" * 16, "delete": 1}))

    def test_strip_jpeg_location_camera_author_removed_orientation_kept(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "a.jpg").write_bytes(jpeg_with_details())
            r = MS.strip(d / "a.jpg", d / "s.jpg")
            for w in (MS.LOCATION, MS.CAMERA, MS.AUTHOR, MS.COMMENTS, MS.XMP):
                self.assertIn(w, r["removed"])
            out = (d / "s.jpg").read_bytes()
            self.assertNotIn(b"Apple", out)
            self.assertNotIn(b"Jo Doe", out)
            self.assertNotIn(b"taken at home", out)
            self.assertNotIn(b"xap/1.0", out)
            facts, orient = MS._exif_facts(out[out.index(b"Exif\x00\x00") + 6:])
            self.assertEqual(orient, 6)                      # still shown the right way up
            self.assertEqual(MS.strip(d / "s.jpg", d / "t.jpg")["removed"], [MS.CAMERA])   # orientation-only EXIF
            self.assertTrue(out.endswith(b"\xff\xd9") and out.startswith(b"\xff\xd8"))
            self.assertEqual(Q.inspect(d / "s.jpg")["kind"], "image")
        finally:
            shutil.rmtree(d)

    def test_strip_png_movie_office_pdf(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "a.png").write_bytes(png_with_text())
            r = MS.strip(d / "a.png", d / "s.png")
            self.assertIn(MS.AUTHOR, r["removed"])
            self.assertNotIn(b"Jo Doe", (d / "s.png").read_bytes())
            mp = mp4_with_location()
            (d / "a.mp4").write_bytes(mp)
            r = MS.strip(d / "a.mp4", d / "s.mp4")
            self.assertIn(MS.LOCATION, r["removed"])
            self.assertIn(MS.CAMERA, r["removed"])
            out = (d / "s.mp4").read_bytes()
            self.assertEqual(len(out), len(mp))              # same size: every offset in the movie stays valid
            self.assertNotIn(b"udta", out)
            self.assertNotIn(b"meta", out[:out.index(b"mdat")])
            (d / "a.docx").write_bytes(docx_with_author())
            r = MS.strip(d / "a.docx", d / "s.docx")
            self.assertIn(MS.AUTHOR, r["removed"])
            with zipfile.ZipFile(d / "s.docx") as z:
                core = z.read("docProps/core.xml")
                self.assertNotIn(b"Jo Doe", core)
                self.assertIn(b"<dc:title>Plan</dc:title>", core)       # the title is content, kept
                self.assertNotIn(b"Doe Inc", z.read("docProps/app.xml"))
                self.assertEqual(z.read("word/document.xml").count(b"Hello"), 1)
            self.assertEqual(Q.inspect(d / "s.docx")["kind"], "document")
            (d / "a.pdf").write_bytes(b"%PDF-1.4\n1 0 obj << /Author (Jo Doe) /Producer (X) >> endobj\n%%EOF\n")
            r = MS.strip(d / "a.pdf", d / "s.pdf")
            self.assertIn(MS.AUTHOR, r["kept"])               # said before sending, not silently sent
            self.assertEqual((d / "s.pdf").read_bytes(), (d / "a.pdf").read_bytes())
            (d / "a.txt").write_text("plain")
            self.assertEqual(MS.strip(d / "a.txt", d / "s.txt"), {"found": [], "removed": [], "kept": [],
                                                                  "changed": False})
            (d / "bad.jpg").write_bytes(b"\xff\xd8\xff\xe1\xff\xff" + b"x" * 10)
            r = MS.strip(d / "bad.jpg", d / "sb.jpg")
            self.assertEqual(r["kept"], [MS.UNCHECKED])       # a file it cannot read is never sent as "clean"
        finally:
            shutil.rmtree(d)

    def test_strip_heif_zeroes_exif_item_in_place(self):
        exif = b"\x00\x00\x00\x06Exif\x00\x00" + exif_app1()[10:]
        infe = box(b"infe", b"\x02\x00\x00\x00" + struct.pack(">HH", 7, 0) + b"Exif" + b"\x00")
        iinf = box(b"iinf", b"\x00\x00\x00\x00" + struct.pack(">H", 1) + infe)

        def build(off):
            iloc = box(b"iloc", b"\x00\x00\x00\x00" + bytes([0x44, 0x00]) + struct.pack(">H", 1) +
                       struct.pack(">HHH", 7, 0, 1) + struct.pack(">II", off, len(exif)))
            meta = box(b"meta", b"\x00\x00\x00\x00" + box(b"hdlr", bytes(25)) + iinf + iloc)
            return box(b"ftyp", b"heic\x00\x00\x00\x00mif1heic") + meta
        head = build(0)
        data = build(len(head) + 8) + box(b"mdat", exif)
        d = Path(tempfile.mkdtemp())
        try:
            (d / "a.heic").write_bytes(data)
            r = MS.strip(d / "a.heic", d / "s.heic")
            self.assertIn(MS.LOCATION, r["removed"])
            out = (d / "s.heic").read_bytes()
            self.assertEqual(len(out), len(data))
            self.assertNotIn(b"Apple", out)
            self.assertEqual(MS.strip(d / "s.heic", d / "t.heic")["found"], [])
        finally:
            shutil.rmtree(d)


# ============================================================================================ folder links
class Base(unittest.TestCase):
    VERSIONS = {"a": "0.2.0-test.5", "b": "0.2.0-test.5"}

    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="test-share-"))
        (self.w / "home").mkdir()
        (self.w / "share").mkdir()
        self.files = self.w / "home" / "work"
        self.files.mkdir()

    def tearDown(self):
        shutil.rmtree(self.w, ignore_errors=True)

    def env(self, who, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ORGANISM_ROOT", "ORGANISM_TURN", "ORGANISM_MEMBER", "WATERING_DOMAIN", "ORGANISM_PIPE_USED")}
        env.update(MESH_HOME=str(self.w / who / "mesh"), HOME=str(self.w / "home"), TURTLE_TEST_AUTO_RECEIVE="1",
                   USERPROFILE=str(self.w / "home"),        # Windows' ~ (expanduser reads USERPROFILE, not HOME)
                   TURTLE_APP_VERSION=self.VERSIONS[who])
        env.update(extra)
        return env

    def mesh_(self, who, *args, ok=True, **extra):
        if args[:2] == ("share", "send") and "--seen" not in args:     # as the app: prepare first, send what was seen
            pre = subprocess.run([sys.executable, "-B", str(KIT / "core" / "mesh" / "mesh.py"), "share", "prepare",
                                  args[2], *(["--keep-details"] if any(x == "--keep-details" and args[i - 1] != "--note"
                                                    for i, x in enumerate(args)) else []), "--json"],
                                 capture_output=True, text=True, env=self.env(who, **extra), cwd=str(self.w),
                                 timeout=180, stdin=subprocess.DEVNULL)
            seen = json.loads(pre.stdout).get("seen", "") if pre.returncode == 0 else ""
            args = (*args, "--seen", seen)
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "mesh" / "mesh.py"), *args, "--json"],
                           capture_output=True, text=True, env=self.env(who, **extra), cwd=str(self.w), timeout=180,
                           stdin=subprocess.DEVNULL)
        if ok is None:
            return r
        if ok and r.returncode != 0:
            self.fail(f"{who} mesh {args}: {r.stderr}")
        if not ok:
            self.assertNotEqual(r.returncode, 0, f"{who} mesh {args} should be refused: {r.stdout}")
            return r.stderr
        return json.loads(r.stdout)

    def link(self):
        for who, name in (("a", "Ann"), ("b", "Bob")):
            self.mesh_(who, "on", "--agree", M.EXPLAIN_VERSION, "--name", name)
        inv = self.mesh_("a", "invite", "--folder", str(self.w / "share"))
        lb = self.mesh_("b", "join", "--code", inv["code"], "--folder", str(self.w / "share"))["id"]
        for who in ("a", "b", "a", "b"):
            self.mesh_(who, "sync")
        self.la, self.lb = inv["id"], lb
        return inv["id"], lb

    def art(self, who, name, data):
        p = self.files / name
        p.write_bytes(data)
        sd = self.w / who / "turtle"
        sd.mkdir(parents=True, exist_ok=True)
        row = al.file_row(str(p), "promoted", promoted=True)
        al._append(sd, [row])
        return row["id"]

    def lists(self, who):
        return self.mesh_(who, "share", "list")

    def received(self, who):
        return Q.overview(self.w / who / "turtle")


class Folder(Base):
    def test_share_arrives_in_quarantine_named_and_stripped(self):
        self.link()
        aid = self.art("a", "beach.jpg", jpeg_with_details())
        prep = self.mesh_("a", "share", "prepare", aid)
        self.assertTrue(prep["can_send"], prep)
        self.assertIn(MS.LOCATION, prep["details"]["removed"])
        self.assertEqual([(r["name"], r["can"]) for r in prep["recipients"]], [("Bob", True)])
        sent = self.mesh_("a", "share", "send", aid, "--to", self.la, "--note", "from the trip")
        self.assertEqual(sent["offers"][0]["state"], "sending")
        px = Path(self.w / "share" / "turtle-mesh")
        pieces = list(px.glob("*/a/x/*.c"))
        self.assertEqual(len(pieces), 16)                    # padded to the first bucket
        self.assertTrue(all(p.stat().st_size == S.CHUNK + S.SEAL_OVER for p in pieces))
        allp = b"".join(p.read_bytes() for p in pieces)
        self.assertNotIn(b"JFIF", allp)                   # sealed: the picture's own bytes are not there in clear
        self.assertNotIn(b"from the trip", allp)
        out = self.mesh_("b", "sync")
        self.assertEqual(out.get("shared_in"), 1, out)
        inn = self.lists("b")["in"]
        self.assertEqual([(x["name"], x["title"], x["state"], x["note"]) for x in inn],
                         [("Ann", "Beach", "received", "from the trip")])
        rec = self.received("b")
        item = rec["items"][0]
        self.assertEqual((item["shared_by"]["name"], item["kind"], item["ext"]), ("Ann", "image", "jpg"))
        self.assertEqual(item["id"], inn[0]["item"])
        got = Path(item["path"]).read_bytes()
        self.assertNotIn(b"Jo Doe", got)
        self.assertNotIn(b"Apple", got)
        self.assertNotIn(MS.LOCATION, MS.strip(item["path"], self.w / "x.jpg")["found"])
        # the sender's words stay out of the task-readable record (M2)
        rows = (self.w / "b" / "turtle" / "artifact_ledger.jsonl").read_text()
        self.assertNotIn("from the trip", rows)
        self.assertNotIn("Beach", rows)
        self.mesh_("a", "sync")
        o = self.lists("a")["out"][0]
        self.assertEqual((o["state"], o["name"]), ("delivered", "Bob"))
        self.assertEqual(list(px.glob("*/a/x/*.c")), [])     # pieces removed after the answer
        self.assertFalse(list((self.w / "a" / "mesh" / "share" / "out").glob("*.bin")))
        self.assertFalse(self.lists("a")["active"] or self.lists("b")["active"])

    def test_rc_made_in_safe_mode_cannot_be_shared_until_cleared(self):
        self.link()
        p = self.files / "summary.png"
        p.write_bytes(png_with_text())
        sd = self.w / "a" / "turtle"
        sd.mkdir(parents=True, exist_ok=True)
        row = al.file_row(str(p), "promoted", promoted=True)
        row["safe_mode"] = {"member": "root", "ts": time.time(), "why": "read a shared item"}
        al._append(sd, [row])
        self.assertIn("safe mode", self.mesh_("a", "share", "prepare", row["id"], ok=False))
        (sd / "taint.json").write_text(json.dumps({"v": 1, "members": {}, "refs": {}, "cleared": ["root"],
                                                   "cleared_at": {"root": time.time() + 1}}))
        self.assertTrue(self.mesh_("a", "share", "prepare", row["id"])["can_send"])

    def test_keep_details_sends_the_original(self):
        self.link()
        data = jpeg_with_details()
        aid = self.art("a", "keep.jpg", data)
        self.assertEqual(self.mesh_("a", "share", "prepare", aid, "--keep-details")["details"]["removed"], [])
        self.mesh_("a", "share", "send", aid, "--to", self.la, "--keep-details")
        self.mesh_("b", "sync")
        item = self.received("b")["items"][0]
        self.assertEqual(Path(item["path"]).read_bytes(), data)

    def test_ask_first_waits_for_accept_and_decline_tells_the_sender(self):
        self.link()
        self.mesh_("b", "share", "ask-first", self.lb, "on")
        a1 = self.art("a", "one.png", png_with_text())
        a2 = self.art("a", "two.png", png_with_text(100))
        self.mesh_("a", "share", "send", a1, "--to", self.la)
        self.mesh_("a", "share", "send", a2, "--to", self.la)
        self.assertEqual({o["title"]: o["state"] for o in self.lists("a")["out"]},
                         {"One": "sending", "Two": "queued"})                                  # one at a time
        self.mesh_("b", "sync")
        inn = self.lists("b")["in"]
        self.assertEqual([x["state"] for x in inn], ["ask"])
        self.assertEqual(self.received("b")["items"], [])
        self.mesh_("b", "share", "decline", inn[0]["offer"])
        self.mesh_("a", "sync")                               # declined -> the second goes now
        out = {o["title"]: o["state"] for o in self.lists("a")["out"]}
        self.assertEqual(out, {"One": "declined", "Two": "sending"})
        self.mesh_("b", "sync")
        inn = [x for x in self.lists("b")["in"] if x["state"] == "ask"]
        self.mesh_("b", "share", "accept", inn[0]["offer"])
        self.mesh_("b", "sync")
        self.assertEqual(len(self.received("b")["items"]), 1)
        self.mesh_("a", "sync")
        self.assertEqual({o["title"]: o["state"] for o in self.lists("a")["out"]}, {"One": "declined",
                                                                                   "Two": "delivered"})

    def test_auto_receive_off_without_the_mac_sandbox(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text())
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        self.mesh_("b", "sync", TURTLE_TEST_AUTO_RECEIVE="0")
        lst = self.mesh_("b", "share", "list", TURTLE_TEST_AUTO_RECEIVE="0")
        if sys.platform != "darwin":
            self.assertFalse(lst["auto_receive"])
            self.assertEqual(lst["in"][0]["state"], "ask")

    def test_old_turtles_and_early_test_builds_get_nothing(self):
        for v in ("0.1.8", "0.2.0-test.4"):
            with self.subTest(v=v):
                self.tearDown()
                self.setUp()
                self.VERSIONS = {"a": "0.2.0-test.5", "b": v}
                self.link()
                aid = self.art("a", "p.png", png_with_text())
                prep = self.mesh_("a", "share", "prepare", aid)
                self.assertEqual([r["can"] for r in prep["recipients"]], [False])
                self.assertIn("0.2", prep["recipients"][0]["why_not"])
                self.assertIn("older Turtle", self.mesh_("a", "share", "send", aid, "--to", self.la, ok=False))
                self.assertEqual(list(Path(self.w / "share").rglob("*.c")), [])
                self.mesh_("b", "sync")
                led = (self.w / "b" / "mesh" / "ledger.jsonl").read_text()
                self.assertNotIn('"offer"', led)

    def test_what_the_other_turtle_would_refuse_never_travels(self):
        self.link()
        for name, data in (("run.sh", b"#!/bin/sh\necho hi\n"), ("a.zip", b"PK\x05\x06" + bytes(18)),
                           ("x.exe", b"MZ" + bytes(200))):
            aid = self.art("a", name, data)
            prep = self.mesh_("a", "share", "prepare", aid)
            self.assertFalse(prep["can_send"], name)
            self.assertIn("would refuse", prep["why_not"])
            self.mesh_("a", "share", "send", aid, "--to", self.la, ok=False)
        self.assertEqual(list(Path(self.w / "share").rglob("*.c")), [])

    def test_too_big_links_and_secret_places_are_refused(self):
        self.link()
        big = self.files / "big.png"
        with open(big, "wb") as f:
            f.write(png_with_text())
            sparse_files.truncate(f, S.ARTIFACT_MAX + 1)
        sd = self.w / "a" / "turtle"
        sd.mkdir(parents=True, exist_ok=True)
        row = al.file_row(str(big), "promoted", promoted=True)
        al._append(sd, [row])
        self.assertIn("at most", self.mesh_("a", "share", "send", row["id"], "--to", self.la, ok=False))
        real = self.files / "real.png"
        real.write_bytes(png_with_text())
        ln = self.files / "link.png"
        ln.symlink_to(real)
        al._append(sd, [{"op": "add", "key": "file:" + str(ln), "id": "a_" + "1" * 16, "kind": "image",
                         "title": "link", "path": str(ln), "origin": "own", "promoted": True, "made_at": al.now()}])
        self.assertIn("link", self.mesh_("a", "share", "send", "a_" + "1" * 16, "--to", self.la, ok=False))
        ssh = self.w / "home" / ".ssh"
        ssh.mkdir()
        (ssh / "id.txt").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n")
        r2 = al.file_row(str(ssh / "id.txt"), "promoted", promoted=True)
        al._append(sd, [r2])
        self.assertIn(".ssh", self.mesh_("a", "share", "send", r2["id"], "--to", self.la, ok=False))

    def test_a_task_cannot_share_or_accept(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text())
        for args in (("share", "send", aid, "--to", self.la), ("share", "list"), ("share", "prepare", aid)):
            err = self.mesh_("a", *args, ok=False, ORGANISM_TURN="t1")
            self.assertIn("task", err)

    def test_tampered_piece_is_not_used_and_the_good_one_is(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text(70000))
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        pieces = sorted(Path(self.w / "share").glob("turtle-mesh/*/a/x/*.c"))
        keep = pieces[1].read_bytes()
        bad = bytearray(keep)
        bad[-40] ^= 0xFF
        pieces[1].write_bytes(bytes(bad))
        self.mesh_("b", "sync")
        inn = self.lists("b")["in"][0]
        self.assertEqual(inn["state"], "fetching")
        self.assertLess(inn["progress"], 1)
        self.assertEqual(self.received("b")["items"], [])
        pieces[1].write_bytes(keep)
        self.mesh_("b", "sync")
        self.assertEqual(self.lists("b")["in"][0]["state"], "received")

    def test_withdraw_before_and_ask_to_delete_after(self):
        self.link()
        a1 = self.art("a", "p.png", png_with_text())
        o = self.mesh_("a", "share", "send", a1, "--to", self.la)["offers"][0]["offer"]
        self.mesh_("a", "share", "withdraw", o)
        self.assertEqual(list(Path(self.w / "share").rglob("*.c")), [])
        self.mesh_("b", "sync")
        self.assertEqual([x["state"] for x in self.lists("b")["in"]], ["withdrawn"])
        self.assertEqual(self.received("b")["items"], [])
        a2 = self.art("a", "q.png", png_with_text(10))
        o2 = self.mesh_("a", "share", "send", a2, "--to", self.la)["offers"][0]["offer"]
        self.mesh_("b", "sync")
        self.mesh_("a", "sync")
        self.assertEqual(len(self.received("b")["items"]), 1)
        self.mesh_("a", "share", "withdraw", o2, "--delete")
        self.mesh_("b", "sync")
        self.assertEqual(self.received("b")["items"], [])
        self.assertIn("deleted", [x["state"] for x in self.lists("b")["in"]])

    def test_receiver_caps_pause_and_one_at_a_time(self):
        self.link()
        sd = self.w / "b" / "turtle"
        sd.mkdir(parents=True, exist_ok=True)
        qd = Q.qdir(sd)
        qd.mkdir(parents=True, exist_ok=True)
        (qd / "links.json").write_text(json.dumps({self.lb: {"day": Q._day(), "bytes": S.LINK_DAY - 10}}))
        aid = self.art("a", "p.png", png_with_text())
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        self.mesh_("b", "sync")
        self.assertEqual(self.lists("b")["in"][0]["state"], "refused")
        self.mesh_("a", "sync")
        o = self.lists("a")["out"][0]
        self.assertEqual(o["state"], "refused")
        self.assertIn("today", o["why"])
        (qd / "links.json").write_text(json.dumps({self.lb: {"paused": True}}))
        aid2 = self.art("a", "q.png", png_with_text(5))
        self.mesh_("a", "share", "send", aid2, "--to", self.la)
        self.mesh_("b", "sync")
        self.mesh_("a", "sync")
        self.assertEqual({o["title"]: o["state"] for o in self.lists("a")["out"]}, {"P": "refused", "Q": "declined"})

    def test_sender_day_cap_is_reserved_before_anything_is_written(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text())
        root = self.w / "a" / "mesh"
        out, inn = S.load(root)
        out["day"][S.today()] = {self.la: S.LINK_DAY - S.CHUNK}
        S.save(root, out, inn)
        self.assertIn("today's limit", self.mesh_("a", "share", "send", aid, "--to", self.la, ok=False))
        self.assertEqual(list(Path(self.w / "share").rglob("*.c")), [])

    def test_note_limits(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text())
        self.assertIn("500", self.mesh_("a", "share", "send", aid, "--to", self.la, "--note", "x" * 501, ok=False))
        jp = self.art("a", "flag.jpg", jpeg_with_details())       # a note that looks like an option is just a note
        self.mesh_("a", "share", "send", jp, "--to", self.la, "--note", "--keep-details")
        self.mesh_("b", "sync")
        self.mesh_("a", "sync")
        x = self.lists("b")["in"][0]
        self.assertEqual((x["note"], x["state"]), ("--keep-details", "received"))
        self.assertNotIn(b"Jo Doe", Path(self.received("b")["items"][0]["path"]).read_bytes())
        long_title = self.art("a", "\U0001F600" * 20 + ".png", png_with_text(3))
        # the worst case (20 emoji in the title, 125 in the note: JSON writes each as 12 bytes) still fits one 2 KB
        # sealed note; share.cmd_send refuses anything that would not (a safety net that the field caps keep unused)
        self.mesh_("a", "share", "send", long_title, "--to", self.la, "--note", "\U0001F600" * 125)
        self.mesh_("b", "sync")
        x = self.lists("b")["in"][0]
        self.assertEqual((x["note"], x["title"], x["state"]), ("\U0001F600" * 125, "\U0001F600" * 20, "received"))

    def test_reshare_carries_the_first_sender(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text())
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        self.mesh_("b", "sync")
        item = self.received("b")["items"][0]
        prep = self.mesh_("b", "share", "prepare", item["id"])
        self.assertTrue(prep["can_send"], prep)
        self.assertEqual(prep["artifact"]["origin"], "shared")
        self.mesh_("b", "share", "send", item["id"], "--to", self.lb)
        self.mesh_("a", "sync")
        x = self.lists("a")["in"][0]
        self.assertEqual(x["state"], "received")
        fp_a = self.mesh_("a", "card")["fingerprint"]
        self.assertEqual(x["via"], fp_a)

    def test_old_agreement_keeps_messages_sharing_needs_the_new_yes(self):
        self.link()
        for who in ("a",):
            cpath = self.w / who / "mesh" / "consent.json"
            c = json.loads(cpath.read_text())
            c["agreed"] = M.EXPLAIN_MESSAGES[0]
            cpath.write_text(json.dumps(c))
        self.mesh_("a", "message", self.la, "--text", "still works")
        aid = self.art("a", "p.png", png_with_text())
        prep = self.mesh_("a", "share", "prepare", aid)
        self.assertFalse(prep["recipients"][0]["can"])
        self.assertIn("agree", prep["recipients"][0]["why_not"])
        self.assertFalse(self.mesh_("a", "status")["consent"]["current"])     # the app asks once more


class Findings(Base):
    """Regression tests for the independent check of test.5 (reports/CHECK_020_TEST5_M3.md)."""

    def test_M5_what_leaves_is_what_was_seen(self):
        self.link()
        aid = self.art("a", "beach.jpg", jpeg_with_details())
        seen = self.mesh_("a", "share", "prepare", aid)["seen"]
        (self.files / "beach.jpg").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n")
        err = self.mesh_("a", "share", "send", aid, "--to", self.la, "--seen", seen, ok=False)
        self.assertIn("changed after you looked", err)
        self.assertIn("looked", self.mesh_("a", "share", "send", aid, "--to", self.la, "--seen", "", ok=False))
        self.assertEqual(list(Path(self.w / "share").rglob("*.c")), [])

    def forged_offer(self, offer="f" * 16):
        with M.Store(self.w / "a" / "mesh") as st:
            M.send(st, self.la, "offer", offer=offer, what="image", title="Fake", bytes=100, sha256="0" * 64,
                   chunks=16, note="", via="")

    def test_M1_stuck_item_can_be_declined_expires_and_is_replaced(self):
        self.link()
        self.forged_offer()
        self.mesh_("b", "sync")
        inn = self.lists("b")["in"]
        self.assertEqual(inn[0]["state"], "fetching")
        self.mesh_("b", "share", "decline", inn[0]["offer"])          # cancel while it never arrives
        self.assertEqual(self.lists("b")["in"][0]["state"], "declined")
        self.forged_offer("e" * 16)
        self.mesh_("b", "sync")
        root = self.w / "b" / "mesh"
        out, inn = S.load(root)
        k = [k for k, o in inn["offers"].items() if o["state"] == "fetching"][0]
        inn["offers"][k]["at"] = "2000-01-01T00:00:00Z"
        S.save(root, out, inn)
        self.mesh_("b", "sync")
        self.assertEqual(S.load(root)[1]["offers"][k]["state"], "withdrawn")
        self.assertFalse(self.lists("b")["active"])
        # a new offer from the same turtle replaces one that never finished (an honest sender has one at a time)
        self.forged_offer("d" * 16)
        self.mesh_("b", "sync")
        aid = self.art("a", "p.png", png_with_text())
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        self.mesh_("b", "sync")
        states = {x["title"]: x["state"] for x in self.lists("b")["in"]}
        self.assertEqual(states["P"], "received", states)

    def test_M1_blocked_link_drops_what_was_arriving(self):
        self.link()
        self.forged_offer()
        self.mesh_("b", "sync")
        self.mesh_("b", "block", self.lb)
        self.mesh_("b", "sync")
        self.assertEqual(self.lists("b")["in"][0]["state"], "withdrawn")
        self.assertFalse(self.mesh_("b", "status")["share_active"])

    def test_M3_offer_note_pushed_out_is_sent_again(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text())
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        for i in range(21):
            self.mesh_("a", "message", self.la, "--text", f"m{i}")
        self.mesh_("a", "sync")                                        # notices and sends the offer again
        self.mesh_("b", "sync")
        self.assertEqual(self.lists("b")["in"][0]["state"], "received")
        self.mesh_("a", "sync")
        self.assertEqual(self.lists("a")["out"][0]["state"], "delivered")

    def test_M6_shared_items_carry_the_name_the_person_knew(self):
        self.link()
        p = self.w / "a" / "mesh" / "consent.json"
        c = json.loads(p.read_text())
        c["name"] = "Bob"                                              # Ann's turtle renames itself
        p.write_text(json.dumps(c))
        with M.Store(self.w / "a" / "mesh") as st:
            M.send_hello(st, self.la)
        self.mesh_("b", "sync")
        aid = self.art("a", "p.png", png_with_text())
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        self.mesh_("b", "sync")
        self.assertEqual(self.received("b")["items"][0]["shared_by"]["name"], "Ann")

    def test_M6_recheck_picker_and_lists_never_take_a_self_chosen_name(self):
        self.link()
        p = self.w / "a" / "mesh" / "consent.json"
        c = json.loads(p.read_text())
        c["name"] = "Mom"
        p.write_text(json.dumps(c))
        with M.Store(self.w / "a" / "mesh") as st:
            M.send_hello(st, self.la)
        self.mesh_("b", "sync")
        aid = self.art("b", "p.png", png_with_text())
        self.assertEqual([r["name"] for r in self.mesh_("b", "share", "prepare", aid)["recipients"]], ["Ann"])
        self.assertEqual(self.lists("b")["links"][self.lb]["name"], "Ann")
        l = [x for x in self.mesh_("b", "status")["links"] if x["id"] == self.lb][0]
        self.assertEqual((l["name"], l["says_name"]), ("Ann", "Mom"))

    def test_n1_removed_while_checking_does_not_break_sync(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text())
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        self.mesh_("b", "sync")
        root = self.w / "b" / "mesh"
        with M.Store(root) as st:
            S.record(st, {"key": "nobody:" + "0" * 16, "lid": "nobody"}, {"result": "refused", "why": "x"})
            S._answer(st, "nobody", "0" * 16, "refused")

    def test_m3_secret_places_any_case_and_hard_links(self):
        self.link()
        sd = self.w / "a" / "turtle"
        sd.mkdir(parents=True, exist_ok=True)
        for rel in (".GnuPG/k.txt", "Library/keychains/k.txt", ".git-credentials", "AppData/Roaming/Tool/k.txt",
                    ".ssh/deeper/k.txt"):
            p = self.w / "home" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("secret\n")
            r = al.file_row(str(p), "promoted", promoted=True)
            al._append(sd, [r])
            self.mesh_("a", "share", "prepare", r["id"])
            self.assertFalse(self.mesh_("a", "share", "prepare", r["id"])["can_send"], rel)
        src = self.w / "home" / ".GnuPG" / "k.txt"
        hl = self.files / "notes.txt"
        os.link(src, hl)
        r = al.file_row(str(hl), "promoted", promoted=True)
        al._append(sd, [r])
        self.assertIn("hard link", self.mesh_("a", "share", "prepare", r["id"])["why_not"])

    def test_M4_details_that_cannot_be_removed_are_reported_and_extra_pictures_dropped(self):
        d = Path(tempfile.mkdtemp())
        try:
            tif = b"MM\x00\x2a" + exif_app1()[10 + 8:]
            tif = exif_app1()[10:]                                     # a TIFF is an EXIF structure
            (d / "a.tif").write_bytes(tif)
            r = MS.strip(d / "a.tif", d / "s.tif")
            self.assertIn(MS.LOCATION, r["kept"])
            (d / "a.jpg").write_bytes(JPEG8 + jpeg_with_details())   # a second picture after the first one's end
            r = MS.strip(d / "a.jpg", d / "s.jpg")
            out = (d / "s.jpg").read_bytes()
            self.assertIn(MS.EXTRA_IMAGE, r["removed"])
            self.assertNotIn(b"Jo Doe", out)
            self.assertTrue(out.endswith(b"\xff\xd9") and out.count(b"\xff\xd8") == 1)
            xmp = box(b"uuid", MS.XMP_UUID + b"<x:xmpmeta><exif:GPSLatitude>40</exif:GPSLatitude></x:xmpmeta>")
            mp = mp4_with_location() + xmp
            (d / "a.mp4").write_bytes(mp)
            out = (d / "s.mp4").read_bytes() if MS.strip(d / "a.mp4", d / "s.mp4") else b""
            self.assertNotIn(b"uuid", out)
            (d / "a.webm").write_bytes(b"\x1a\x45\xdf\xa3" + b"\x00" * 40 + b"webm")
            self.assertEqual(MS.strip(d / "a.webm", d / "s.webm")["kept"], [MS.UNCHECKED])
            b = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(docx_with_author())) as zi, zipfile.ZipFile(b, "w") as zo:
                for i in zi.infolist():
                    zo.writestr(i, zi.read(i))
                zo.writestr("docProps/custom.xml", '<Properties><property name="mail"><vt:lpwstr>a private note</vt:lpwstr>'
                            '</property></Properties>')
            (d / "c.docx").write_bytes(b.getvalue())
            self.assertIn(MS.CUSTOM, MS.strip(d / "c.docx", d / "sc.docx")["kept"])
        finally:
            shutil.rmtree(d)

    def test_M2_many_placeholders_never_stall_the_next_item(self):
        self.link()
        aid = self.art("a", "p.png", png_with_text(200000))
        # the folder carrier reads the sender's pieces by name; fill the folder with other names first
        px = list(Path(self.w / "share").glob("turtle-mesh/*/a"))[0] / "x"
        px.mkdir(exist_ok=True)
        for i in range(6500):
            (px / f"{'c' * 16}-{i % 99999:05d}.c").write_bytes(b"")
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        self.mesh_("b", "sync")
        self.assertEqual(self.lists("b")["in"][0]["state"], "received")


# =========================================================================================== internet links
BIN = Path(os.environ.get("TURTLE_NET_BIN") or KIT / "core" / "mesh" / "turtle-net" / "target" / "debug" / "turtle-net")
HAVE_NET = BIN.is_file() and subprocess.run([str(BIN), "relay"], capture_output=True,
                                            text=True).stderr.find("--http") >= 0


if os.environ.get("CI") and os.environ.get("TURTLE_NET_BIN") and not HAVE_NET:
    raise SystemExit(f"TURTLE_NET_BIN={BIN} is set on CI but is not a turtle-net with the relay feature")


@unittest.skipUnless(HAVE_NET, "needs turtle-net built with the relay feature (TURTLE_NET_BIN)")
class Internet(Base):
    def setUp(self):
        super().setUp()
        self.relay = subprocess.Popen([str(BIN), "relay", "--http", "127.0.0.1:0", "--bind", "127.0.0.1:0",
                                       "--key", str(self.w / "relay")], stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True)
        up = json.loads(self.relay.stdout.readline())
        self.relay_url, self.rv = up["relay"], up["rendezvous"]

    def tearDown(self):
        for who in ("a", "b"):
            if (self.w / who / "mesh").exists():
                self.mesh_(who, "project", "net", "stop", ok=None)
        self.relay.send_signal(signal.SIGTERM)
        self.relay.wait(timeout=10)
        super().tearDown()

    def env(self, who, **extra):
        env = super().env(who, **extra)
        env.update(TURTLE_NET_BIN=str(BIN), TURTLE_NET_RELAY=self.relay_url, TURTLE_NET_RENDEZVOUS=self.rv,
                   TURTLE_NET_BIND="127.0.0.1:0")
        return env

    def link(self):
        for who, name in (("a", "Ann"), ("b", "Bob")):
            c = self.mesh_(who, "consent")
            self.mesh_(who, "on", "--agree-all", c["version"], "--name", name)
        inv = self.mesh_("a", "connect", "invite")
        self.mesh_("b", "connect", "join", "--code", inv["code"])
        for who in ("a", "b", "a", "b"):
            self.mesh_(who, "sync")
        self.la = [l for l in self.mesh_("a", "status")["links"] if not l.get("is_jimmy")][0]["id"]
        self.lb = [l for l in self.mesh_("b", "status")["links"] if not l.get("is_jimmy")][0]["id"]
        self.assertTrue([l for l in self.mesh_("a", "status")["links"] if l["id"] == self.la][0]["reads_shares"])

    def test_a_3_mb_item_crosses_turtle_net_and_lands_in_quarantine(self):
        self.link()
        data = png_with_text(3 * 1024 * 1024)
        aid = self.art("a", "big.png", data)
        self.mesh_("a", "share", "send", aid, "--to", self.la, "--note", "over the net")
        t0 = time.time()
        for _ in range(30):
            self.mesh_("b", "sync")
            st = self.lists("b")["in"]
            if st and st[0]["state"] == "received":
                break
        self.assertEqual(st[0]["state"], "received", st)
        took = time.time() - t0
        item = self.received("b")["items"][0]
        stripped = self.w / "expect.png"
        MS.strip(self.files / "big.png", stripped)
        self.assertEqual(hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest(),
                         hashlib.sha256(stripped.read_bytes()).hexdigest())
        # pieces read are emptied (placeholders: never fetched again), and the sender cleans up after the answer
        net_b = list((self.w / "b" / "mesh" / "net" / "turtle-project").glob("*/a/x/*.c"))
        self.assertTrue(net_b and all(p.stat().st_size == 0 for p in net_b))
        self.mesh_("a", "sync")
        self.assertEqual(self.lists("a")["out"][0]["state"], "delivered")
        self.assertEqual(list((self.w / "a" / "mesh" / "net" / "turtle-project").glob("*/a/x/*.c")), [])
        print(f"\n  3 MB over loopback turtle-net in {took:.1f} s", file=sys.stderr)

    @unittest.skipUnless(os.environ.get("TURTLE_SHARE_BIG") == "1", "the 100 MB run: TURTLE_SHARE_BIG=1")
    def test_the_full_100_mb_cap_crosses_in_several_syncs(self):
        self.link()
        data = png_with_text(S.ARTIFACT_MAX - 200)
        aid = self.art("a", "max.png", data)
        t0 = time.time()
        self.mesh_("a", "share", "send", aid, "--to", self.la)
        t_send = time.time() - t0
        rounds = 0
        for rounds in range(1, 60):
            r = self.mesh_("b", "sync")
            if os.environ.get("TURTLE_SHARE_BIG_TRACE"):
                print("  sync", rounds, json.dumps(r.get("internet"))[:300], file=sys.stderr)
            st = self.lists("b")["in"]
            if st and st[0]["state"] in ("received", "refused"):
                break
        self.assertEqual(st[0]["state"], "received", st)
        print(f"\n  100 MB: send (strip+check+seal) {t_send:.1f} s, then {rounds} syncs, {time.time() - t0:.1f} s total",
              file=sys.stderr)


if __name__ == "__main__":
    res = unittest.main(exit=False, verbosity=1).result
    n = res.testsRun
    bad = len(res.failures) + len(res.errors)
    print(f"{n - bad}/{n} passed" if not bad else f"{bad} of {n} FAILED")
    sys.exit(1 if bad else 0)
