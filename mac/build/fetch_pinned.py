#!/usr/bin/env python3
"""fetch_pinned.py <toolkit-dir> [--cache DIR] [--platform darwin-arm64]

Puts the pinned programs the app ships into a copy of the toolkit, each checked against its lock file before use
(the same files the installer and `organism model` read; nothing newer, nothing unchecked):
  .tools/python/ + .tools/bin/python3   standalone CPython (lib/install/tools.lock, sha256)
  .tools/bin/jq                         jq (tools.lock, sha256)
  .engines/llama.cpp/<version>/         llama-server + its libraries (lib/install/engines.lock, sha256; marked complete,
                                        so `organism model` uses it and downloads nothing)
  .tools/opencode/opencode              OpenCode (lib/install/opencode.lock, sha512 = npm integrity)
  .tools/opencode/config-seed/          its plugin packages (lib/install/opencode_config/package-lock.json, sha512 each)
Downloads are kept in --cache (default ~/.cache/coherent-turtle-build) and re-checked on every use.
Reuses core/model/model.py: download (sha256, resume) and _untar (refuses unsafe archive entries).
"""
from __future__ import annotations

import base64
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    kit = Path(argv[0]).resolve()
    cache = Path(argv[argv.index("--cache") + 1]) if "--cache" in argv else Path.home() / ".cache" / "coherent-turtle-build"
    plat = argv[argv.index("--platform") + 1] if "--platform" in argv else "darwin-arm64"
    cache.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(kit / "core" / "model"))
    os.environ.setdefault("SEEDLING_DATA_HOME", str(cache / "data"))
    import model  # the toolkit's own pinned-download code

    def get(url: str, sha256: str, name: str) -> Path:
        dest = cache / name
        if dest.is_file() and model._sha256(dest) == sha256:
            print(f"fetch: {name} (cached, sha256 ok)")
            return dest
        model.download(url, dest, sha256, quiet=True)
        print(f"fetch: {name} (sha256 ok)")
        return dest

    tv, trows = model.lock("tools.lock")
    ev, erows = model.lock("engines.lock")

    # Python
    sha, url = trows[("python", plat)]
    tgz = get(url, sha, f"python-{tv['python']}-{plat}.tar.gz")
    pyd = kit / ".tools" / "python"
    shutil.rmtree(pyd, ignore_errors=True)
    pyd.mkdir(parents=True)
    model._untar(tgz, pyd)
    (kit / ".tools" / "bin").mkdir(parents=True, exist_ok=True)
    link = kit / ".tools" / "bin" / "python3"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to("../python/bin/python3")
    if not (pyd / "bin" / "python3").exists():
        raise SystemExit("fetch: the Python archive has no bin/python3")

    # jq
    sha, url = trows[("jq", plat)]
    jq = get(url, sha, f"jq-{tv['jq']}-{plat}")
    shutil.copyfile(jq, kit / ".tools" / "bin" / "jq")
    os.chmod(kit / ".tools" / "bin" / "jq", 0o755)

    # llama.cpp (the engine for GGUF models; Metal on Apple silicon)
    sha, url = erows[("llama.cpp", plat)]
    tgz = get(url, sha, f"llama.cpp-{ev['llama.cpp']}-{plat}.tar.gz")
    home = kit / ".engines" / "llama.cpp" / ev["llama.cpp"]
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    model._untar(tgz, home)
    if not (home / "llama-server").is_file():
        raise SystemExit("fetch: the llama.cpp archive has no llama-server")
    (home / ".complete").write_text(f"llama.cpp {ev['llama.cpp']} {plat} (shipped with the app)\n")

    # OpenCode (npm package; the lock holds the npm integrity string, sha512 base64)
    oc_lock = (kit / "lib" / "install" / "opencode.lock").read_text().splitlines()
    ver = next(ln.split()[1] for ln in oc_lock if ln.startswith("version "))
    row = next(ln.split() for ln in oc_lock if ln.split()[:1] == [plat])
    sri, url = row[1], row[2]
    dest = cache / f"opencode-{ver}-{plat}.tgz"

    def sri_of(p: Path) -> str:
        h = hashlib.sha512()
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        return "sha512-" + base64.b64encode(h.digest()).decode()

    if not (dest.is_file() and sri_of(dest) == sri):
        tmp = dest.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        if sri_of(tmp) != sri:
            tmp.unlink()
            raise SystemExit("fetch: REFUSED: OpenCode does not match its pinned sha512")
        os.replace(tmp, dest)
    print(f"fetch: opencode {ver} (sha512 ok)")
    od = kit / ".tools" / "opencode"
    shutil.rmtree(od, ignore_errors=True)
    od.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as t, tarfile.open(dest) as tf:
        m = tf.getmember("package/bin/opencode")
        if not m.isfile():
            raise SystemExit("fetch: the OpenCode package has no bin/opencode file")
        tf.extract(m, t, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        shutil.copyfile(Path(t) / "package" / "bin" / "opencode", od / "opencode")
    os.chmod(od / "opencode", 0o755)
    (od / "VERSION").write_text(ver + "\n")
    # OpenCode's plugin packages, pinned; copied into OpenCode's config folder before a session (water.sh), so a first
    # session downloads nothing from npm (lib/install/opencode_deps.py)
    sys.path.insert(0, str(kit / "lib" / "install"))
    import opencode_deps
    opencode_deps.fetch(plat, od / opencode_deps.SEED, cache / "npm", kit / "lib" / "install" / "opencode_config")
    print(f"fetch: done into {kit}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
