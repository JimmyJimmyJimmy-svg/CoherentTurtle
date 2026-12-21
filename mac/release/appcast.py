#!/usr/bin/env python3
"""Sparkle updates for the Mac app: the signing key, the signature of a disk image, and appcast.xml.

  appcast.py keygen  --key-file F            make a new EdDSA (ed25519) key; F is written with mode 600 and must not
                                             exist yet. Prints the PUBLIC key only (it goes into mac/brand.env).
  appcast.py pubkey  --key-file F            print the public key of F
  appcast.py sign    --key-file F FILE       print the signature and length Sparkle checks (never the key)
  appcast.py verify  --public-key K --signature S FILE
  appcast.py update  --appcast A --key-file F --file DMG --url URL --version V --build N [--notes NOTES.md]
                     [--min-macos 14.0] [--expect-public-key K] [--title T]
                                             add (or replace) the item for build N in appcast A, signed with F; the
                                             signature is checked against the public key before anything is written

The key file holds the 32-byte ed25519 seed in base64, the same format Sparkle's own `generate_keys -x` exports and
`sign_update --ed-key-file` reads, so the key also works with Sparkle's tools on a Mac. The private key is never
printed, never passed on a command line and never written anywhere but the key file. Needs Python's `cryptography`.
"""
from __future__ import annotations

import base64
import html
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SPARKLE = "http://www.andymatuschak.org/xml-namespaces/sparkle"
DC = "http://purl.org/dc/elements/1.1/"
ET.register_namespace("sparkle", SPARKLE)
ET.register_namespace("dc", DC)


def _crypto():
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519
        from cryptography.hazmat.primitives import serialization
        return ed25519, serialization
    except ImportError:
        sys.exit("appcast.py: needs Python's 'cryptography' package (pip install cryptography)")


def _load(key_file: str):
    ed25519, _ = _crypto()
    p = Path(key_file)
    st = p.stat()
    if st.st_mode & 0o077:
        sys.exit(f"appcast.py: {p} is readable by others (mode {oct(st.st_mode & 0o777)}); chmod 600 it first")
    raw = base64.b64decode(p.read_text().strip(), validate=True)
    if len(raw) == 64:            # older Sparkle exports: seed followed by the public key
        raw = raw[:32]
    if len(raw) != 32:
        sys.exit(f"appcast.py: {p} does not hold an ed25519 key")
    return ed25519.Ed25519PrivateKey.from_private_bytes(raw)


def _pub_b64(priv) -> str:
    _, ser = _crypto()
    return base64.b64encode(priv.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).decode()


def keygen(key_file: str) -> str:
    ed25519, ser = _crypto()
    p = Path(key_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    priv = ed25519.Ed25519PrivateKey.generate()
    seed = priv.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption())
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)       # never overwrites an existing key
    except FileExistsError:
        sys.exit(f"appcast.py: {p} exists already; a new key would lock out every installed copy (not replaced)")
    with os.fdopen(fd, "w") as f:
        f.write(base64.b64encode(seed).decode() + "\n")
    return _pub_b64(priv)


def _read(path: str) -> bytes:
    return Path(path).read_bytes()


def sign(key_file: str, path: str) -> tuple[str, int]:
    data = _read(path)
    return base64.b64encode(_load(key_file).sign(data)).decode(), len(data)


def verify(public_key: str, signature: str, path: str) -> bool:
    ed25519, _ = _crypto()
    from cryptography.exceptions import InvalidSignature
    pub = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
    try:
        pub.verify(base64.b64decode(signature, validate=True), _read(path))
        return True
    except InvalidSignature:
        return False


def notes_html(md: str) -> str:
    """The release notes (short plain Markdown: paragraphs and '- ' lists) as the small HTML Sparkle's window shows."""
    out, items, para = [], [], []

    def inline(t: str) -> str:
        t = html.escape(t.strip(), quote=False)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        return re.sub(r"\[([^\]]+)\]\((https://[^)\s]+)\)", r'<a href="\2">\1</a>', t)

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for line in md.splitlines():
        s = line.strip()
        if s.startswith("#"):
            flush()
            out.append("<h3>" + inline(s.lstrip("#")) + "</h3>")
        elif s.startswith(("- ", "* ")):
            if para:
                flush()
            items.append(s[2:])
        elif not s:
            flush()
        elif items and line.startswith("  "):
            items[-1] += " " + s
        else:
            if items:
                flush()
            para.append(s)
    flush()
    return "\n".join(out)


def update(a: dict) -> None:
    priv = _load(a["key-file"])
    pub = _pub_b64(priv)
    if a.get("expect-public-key") and a["expect-public-key"] != pub:
        sys.exit("appcast.py: this key is not the one the app trusts (SUPublicEDKey in mac/brand.env); nothing written")
    sig, length = sign(a["key-file"], a["file"])
    if not verify(pub, sig, a["file"]):
        sys.exit("appcast.py: the signature did not verify; nothing written")
    build, version = str(a["build"]), str(a["version"])
    local = a["url"].startswith(("http://127.0.0.1", "http://localhost"))
    # a test build's version (0.1.5-test, 0.1.7-test.1) is accepted only for a local test feed, never for the real appcast
    vpat = r"\d+(\.\d+){1,3}(-test(\.?\d+)?)?" if local else r"\d+(\.\d+){1,3}"
    if not re.fullmatch(r"\d+", build) or not re.fullmatch(vpat, version):
        sys.exit("appcast.py: --build must be a number and --version like 0.1.1 (a -test version only with a local test URL)")
    if not (local or a["url"].startswith("https://")):
        sys.exit("appcast.py: the download URL must be https (http only for a local test server)")
    ap = Path(a["appcast"])
    if ap.exists():
        tree = ET.parse(ap)
        rss = tree.getroot()
        ch = rss.find("channel")
    else:
        rss = ET.Element("rss", {"version": "2.0"})
        ch = ET.SubElement(rss, "channel")
        ET.SubElement(ch, "title").text = a.get("title") or "Coherent Turtle"
        tree = ET.ElementTree(rss)
    for it in list(ch.findall("item")):
        if (it.findtext(f"{{{SPARKLE}}}version") or "") == build:
            ch.remove(it)
    it = ET.Element("item")
    ET.SubElement(it, "title").text = f"Version {version}"
    ET.SubElement(it, "pubDate").text = __import__("email.utils").utils.formatdate(usegmt=True)
    ET.SubElement(it, f"{{{SPARKLE}}}version").text = build
    ET.SubElement(it, f"{{{SPARKLE}}}shortVersionString").text = version
    ET.SubElement(it, f"{{{SPARKLE}}}minimumSystemVersion").text = a.get("min-macos") or "14.0"
    if a.get("notes"):
        ET.SubElement(it, "description").text = notes_html(Path(a["notes"]).read_text())
    ET.SubElement(it, "enclosure", {"url": a["url"], "length": str(length), "type": "application/octet-stream",
                                    f"{{{SPARKLE}}}edSignature": sig})
    items = ch.findall("item") + [it]
    for x in ch.findall("item"):
        ch.remove(x)
    for x in sorted(items, key=lambda e: int(e.findtext(f"{{{SPARKLE}}}version") or 0), reverse=True):
        ch.append(x)
    ET.indent(tree, space="  ")
    tmp = ap.with_suffix(".tmp")
    tree.write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, ap)
    print(f"appcast: {ap}: version {version} (build {build}), {length} bytes, signature checked against {pub}")


def _opts(av: list[str]) -> tuple[dict, list[str]]:
    o, pos, i = {}, [], 0
    while i < len(av):
        if av[i].startswith("--") and i + 1 < len(av):
            o[av[i][2:]] = av[i + 1]
            i += 2
        else:
            pos.append(av[i])
            i += 1
    return o, pos


def main(av: list[str]) -> int:
    if not av or av[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if av else 2
    cmd, (o, pos) = av[0], _opts(av[1:])
    if cmd == "keygen":
        print(keygen(o["key-file"]))
    elif cmd == "pubkey":
        print(_pub_b64(_load(o["key-file"])))
    elif cmd == "sign":
        s, n = sign(o["key-file"], pos[0])
        print(f'sparkle:edSignature="{s}" length="{n}"')
    elif cmd == "verify":
        ok = verify(o["public-key"], o["signature"], pos[0])
        print("signature ok" if ok else "signature does NOT match")
        return 0 if ok else 1
    elif cmd == "update":
        for k in ("appcast", "key-file", "file", "url", "version", "build"):
            if k not in o:
                sys.exit(f"appcast.py update: --{k} is required")
        update(o)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
