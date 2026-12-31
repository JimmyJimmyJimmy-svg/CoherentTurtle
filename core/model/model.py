#!/usr/bin/env python3
"""model.py — the turtle's own model engines and models, so no model server app has to be installed.

  organism model recommend [--json]        the model that suits this machine (Apple silicon: by its whole memory)
  organism model advise [--job-tokens N] [--kind code|write] [--json]
                                           would another model or context on this machine give a better result for
                                           a job of that size (switch advice only from measured benchmark rows)
  organism model list [--json]             models you can get, models on this machine, the one this organism uses
  organism model get <id>                  download a model (checked against its sha256; an interrupted download resumes)
  organism model import <path> [--name N]  use a model you already have (GGUF file, or a safetensors folder); never copied
  organism model forget <id>               remove an imported model from the list (the file stays)
  organism model hub [--refresh] [--json]  models from trusted Hugging Face accounts (lib/install/hub_models.json):
                                           one recommended quant per model for this machine and the context it gets;
                                           'organism model use <hub id>' downloads (sha256 + size checked) and uses it
  organism model finder [--search TEXT] [--fits] [--tag coding|small] [--json]
                                           every model Turtle can get or has, with a family badge and whether it fits
                                           this Mac (fits / tight / won't fit, why); a suggestion only when it helps
  organism model unload [--json]           stop this turtle's model now (memory back to your apps; the next job loads it)
  organism model delete <id> [--yes] [--json]
                                           delete a model Turtle downloaded (size freed); an imported one is forgotten,
                                           never deleted; refuses the model in use or one an engine has loaded
  organism model found [--in DIR] [--json] models already on this machine, from the places other model apps keep them
                                           (Hugging Face cache, LM Studio, Ollama, Jan, GPT4All, llama.cpp, ...); read-only
  organism model use <id> [--context N] [--port N]
                                           this organism's open pipe runs on that model: installs the engine it needs,
                                           records the endpoint 'engine' (made the default) and lets the turtle start it
  organism model roster [add <id> [general|coding|image] | remove <id> | role <id> <role> | for <id> <member>...
                         | max-loaded N]
                                           the models the turtle may use: it picks one per step (by member and role)
                                           and switches between steps (one text model runs at a time); image models
                                           are made as their own step; max-loaded 1 (default) unloads the text model
                                           for every picture, 2 keeps it loaded when free memory allows
  organism model start | stop | status     start the engine now (waits until it answers) / stop it / what runs
                                           (one Turtle engine per model file: start stops another copy of it)
  organism model why [--json]              why the engine is or is not answering, its current log, what Turtle tried
  organism model restart [--timeout N]     stop the engine (and a leftover copy of it), start it, wait for an answer
  organism model serve                     run the engine in the foreground (what the turtle starts; replaces itself)
  organism model engines [install llama.cpp|mlx-lm]
                                           installed engines; install one now
  organism model bench [--url URL] [--key-env VAR] [--model ID] [--runs N] [--json]
                                           tokens per second of a server (default: this organism's engine)
  organism model ready [--timeout N] [--json]
                                           does this organism's model really answer: one tiny completion (not just
                                           /v1/models); records or clears the engine problem
  organism model problem [--json] | problem clear
                                           the engine's last problem (its own error line, kind, fix) or nothing
  organism model unsloth [--json]          Unsloth Studio's model server when it runs on this Mac (port, model);
                                           'organism model use unsloth' makes the turtle use it (nothing else started)

Engines (lib/install/engines.lock, sha256-pinned, never self-updating): llama.cpp llama-server for GGUF (Metal on
Apple silicon), mlx-lm for safetensors on Apple silicon (own Python from tools.lock, pip --require-hashes mlx.lock).
Files: engines and downloaded models under $SEEDLING_DATA_HOME (default ~/.local/share/seedling; an engine that came
with the toolkit, in <toolkit>/.engines, is used first); SEEDLING_PROGRESS=json prints download progress as JSON lines
({"progress": bytes, "total": bytes, "file": name}, about one a second) for front ends; the organism's choice
in the turtle's private state (members cannot change what the turtle starts: review C14); the engine's access key in
the organism's .env as ORGANISM_ENGINE_KEY (never printed, never on a command line). Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
sys.path.insert(0, str(KIT / "lib" / "install"))
sys.path.insert(0, str(KIT / "core" / "turtle"))
import organism_common as oc  # noqa: E402
import organism_proc as proc  # noqa: E402
import launch  # noqa: E402  (how to start the organism command on this OS)
import model_probe  # noqa: E402
import local_model  # noqa: E402
import machine  # noqa: E402
import slot as slotmod  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import found as fitmod  # noqa: E402  (the memory fit: one source for recommend, use, found models and the live view)
import lamq  # noqa: E402  (LookAtMyQuant models and their engine)

EP = "engine"                      # the endpoint name in the organism's open_endpoints.json
KEY_ENV = "ORGANISM_ENGINE_KEY"
PORT0 = 8481                       # first port tried for an organism's engine (a free one is picked from here)
UA = "organism-model"
GGUF_MAGIC = b"GGUF"


# ------------------------------------------------------------------ places

def _machine() -> str:
    """The person's computer in their words (independent check W025 M2: Windows read 'this Mac')."""
    return "PC" if sys.platform == "win32" else "Mac"

def data_home() -> Path:
    d = os.environ.get("SEEDLING_DATA_HOME") or str(
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "seedling")
    p = Path(d)
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    d = data_home() / "models"
    d.mkdir(exist_ok=True)
    return d


def engines_dir() -> Path:
    d = data_home() / "engines"
    d.mkdir(exist_ok=True)
    return d


def plat() -> str:
    if os.environ.get("SEEDLING_ENGINE_PLATFORM"):          # tests
        return os.environ["SEEDLING_ENGINE_PLATFORM"]
    s = ("darwin" if sys.platform == "darwin" else "linux" if sys.platform.startswith("linux")
         else "windows" if sys.platform == "win32" else sys.platform)
    m = platform.machine().lower()
    if s == "darwin" and m == "x86_64":      # an Intel Python under Rosetta on Apple silicon: the Mac is arm64 (D-M1)
        r = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True)
        if r.stdout.strip() == "1":
            m = "arm64"
    return f"{s}-{'arm64' if m in ('arm64', 'aarch64') else 'x64' if m in ('x86_64', 'amd64') else m}"


WIN = os.name == "nt"
EXE = ".exe" if WIN else ""
_BUILD: list = []


def llama_build() -> str | None:
    """Windows only: which llama.cpp build this PC runs (cpu / vulkan / cuda), chosen by the machine check from the
    graphics card and driver it finds (core/turtle/hwcheck.py, the same answer setup shows). Each build is its own
    pinned download and its own folder, so a driver installed later never mixes builds. None on macOS / Linux (one
    build per platform there). SEEDLING_LLAMA_BUILD picks one by hand (tests, a person who knows better)."""
    if not WIN:
        return None
    if not _BUILD:
        b = os.environ.get("SEEDLING_LLAMA_BUILD", "").strip().lower()
        if not b:
            hw = str(KIT / "core" / "turtle")
            if hw not in sys.path:
                sys.path.insert(0, hw)
            import hwcheck
            b = hwcheck.engine(hwcheck.probe())["build"]
        if b not in ("cpu", "vulkan", "cuda"):
            raise SystemExit(f"no llama.cpp build named '{b}' (cpu, vulkan or cuda)")
        _BUILD.append(b)
    return _BUILD[0]


def engine_plat(engine: str) -> str:
    """The engines.lock platform of this engine here: plat(), plus the build on Windows (windows-x64-cuda)."""
    b = llama_build() if engine == "llama.cpp" else None
    return f"{plat()}-{b}" if b else plat()


def lock(name: str) -> tuple[dict, dict]:
    """(versions, {(tool, platform): (sha256, url)}) from a lock file (engines.lock, tools.lock)."""
    env = {"engines.lock": "SEEDLING_ENGINES_LOCK", "tools.lock": "SEEDLING_TOOLS_LOCK"}.get(name, "")
    f = Path(os.environ.get(env) or KIT / "lib" / "install" / name)
    vers, rows = {}, {}
    for ln in f.read_text().splitlines():
        p = ln.split()
        if not p or p[0].startswith("#"):
            continue
        if p[0] == "version" and len(p) >= 3:
            vers[p[1]] = p[2]
        elif len(p) >= 4:
            rows[(p[0], p[1])] = (p[2], p[3])
    return vers, rows


def catalog() -> list[dict]:
    f = Path(os.environ.get("SEEDLING_MODELS_CATALOG") or KIT / "lib" / "install" / "models.json")
    return json.loads(f.read_text())["models"]


def index_path() -> Path:
    return models_dir() / "index.json"


def index() -> dict:
    try:
        j = json.loads(index_path().read_text())
        return j if isinstance(j.get("models"), dict) else {"models": {}}
    except (OSError, ValueError, AttributeError):
        return {"models": {}}


def save_index(ix: dict) -> None:
    tmp = index_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(ix, indent=1) + "\n")
    os.replace(tmp, index_path())


def choice_path(root: Path) -> Path:
    return slotmod.state_dir(root) / "engine.json"


def choice(root: Path) -> dict | None:
    try:
        j = json.loads(choice_path(root).read_text())
        return j if isinstance(j, dict) else None
    except (OSError, ValueError):
        return None


def root_or_none() -> Path | None:
    r = os.environ.get("ORGANISM_ROOT")
    if r and (Path(r) / ".organism" / "organism.json").is_file():
        return Path(r)
    d = Path.cwd().resolve()
    for c in [d, *d.parents]:
        if (c / ".organism" / "organism.json").is_file():
            return c
    return None


# ------------------------------------------------------------------ downloads
def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def download(url: str, dest: Path, sha256: str | None, size: int | None = None, quiet: bool = False) -> None:
    """Download url to dest through dest.part (resumed when it exists), refuse it unless its sha256 matches. A dropped
    connection keeps the .part and says how far it got (run again to resume); only a complete file is hashed.
    sha256 None: the caller checks the file (lamq: small files pinned by their git blob id)."""
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if size and have > size:
        part.unlink()
        have = 0

    def finish() -> None:
        if sha256 is not None and _sha256(part) != sha256:
            part.unlink()
            raise SystemExit(f"REFUSED: {dest.name} does not match its pinned sha256 (deleted; nothing used)")
        os.replace(part, dest)
    if size and have == size:
        return finish()
    req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Range": f"bytes={have}-"} if have else {})})
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have and not size:      # the server says nothing is left: check what we have
            return finish()
        if e.code == 416 and have:                   # the file there is not the one we started (recheck N10)
            part.unlink()
            raise SystemExit("download failed: the file on the server changed; the partial download was removed, "
                             "run the same command again")
        raise SystemExit(f"download failed: HTTP {e.code} from {url}" + (
            f" ({have >> 20} MB kept; run again to resume)" if have else ""))
    except (urllib.error.URLError, OSError) as e:
        raise SystemExit(f"download failed: {getattr(e, 'reason', e)} ({url})" + (
            f" ({have >> 20} MB kept; run again to resume)" if have else ""))
    resumed = have and getattr(r, "status", 200) == 206
    if not resumed:
        have = 0
    total = size or (have + int(r.headers.get("Content-Length") or 0)) or None
    last = 0.0
    lines = os.environ.get("SEEDLING_PROGRESS") == "json"
    cut = None
    with r, open(part, "ab" if resumed else "wb") as f:
        while True:
            try:
                b = r.read(1 << 20)
            except Exception as e:        # noqa: BLE001  (timeout, reset, IncompleteRead: keep what arrived)
                cut = e
                break
            if not b:
                break
            f.write(b)
            have += len(b)
            if not quiet and lines and time.time() - last > 1:          # the Mac app reads these (one per second)
                last = time.time()
                print(json.dumps({"progress": have, "total": total, "file": dest.name}), flush=True)
            elif not quiet and time.time() - last > 2 and sys.stderr.isatty():
                last = time.time()
                pct = f" {100 * have / total:.0f}%" if total else ""
                print(f"\r  {have // (1 << 20)} MB{pct}   ", end="", file=sys.stderr, flush=True)
    if not quiet and sys.stderr.isatty():
        print(file=sys.stderr)
    if cut is not None or (total and have < total):
        raise SystemExit(f"download interrupted at {have / 1048576:.1f} of {(total or 0) / 1048576:.1f} MB"
                         f"{' (' + type(cut).__name__ + ')' if cut else ''}; run the same command again to resume")
    finish()


# ------------------------------------------------------------------ engines
def engine_for(fmt: str) -> str:
    return "llama.cpp" if fmt == "gguf" else "lamq" if fmt == "lamq" else "mlx-lm"


def engine_home(engine: str) -> Path:
    """Where the pinned engine lives: inside the toolkit when it came with it (the Mac app ships llama.cpp in
    <toolkit>/.engines, signed with the app: nothing to download), else under the data folder."""
    vers, _ = lock("engines.lock")
    tag = vers.get(engine, "unknown")
    if engine == "llama.cpp" and llama_build():
        tag += "-" + llama_build()               # Windows: one folder per build (b13171-cuda)
    b = KIT / ".engines" / engine / tag
    if (b / ".complete").is_file():
        return b
    return engines_dir() / engine / tag


SD = "stable-diffusion.cpp"        # image models (organism image ...): sd-cli, run once per image


def engine_bin(engine: str) -> Path:
    h = engine_home(engine)
    if engine == SD:
        return h / ("sd-cli" + EXE)
    return h / ("llama-server" + EXE) if engine == "llama.cpp" else h / "python" / "bin" / "python3"


def engine_ok(engine: str) -> bool:
    b = engine_bin(engine)
    return b.is_file() and os.access(b, os.X_OK) and (engine_home(engine) / ".complete").is_file()


def _untar(tgz: Path, into: Path, strip: int = 1) -> None:
    """Unpack below `into` only: no absolute or '..' names, no links pointing out, no devices or hard links (checked
    here too, since Pythons without tarfile's data filter, e.g. 3.9-3.11, would follow them: P1 review m1).
    A link that climbs with '..' but lands on a plain file inside the archive (lookatmyquant has one) is written as a
    copy of that file, never as a link; one that lands outside, on a folder, on another link or on nothing is refused."""
    import posixpath
    top = into.resolve()
    links: list[str] = []
    copies: list[tuple[str, str]] = []
    with tarfile.open(tgz) as t:
        members = []
        for m in t.getmembers():
            parts = Path(m.name).parts[strip:]
            if not parts:
                continue
            if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir() or m.issym()):
                raise SystemExit(f"REFUSED: the archive holds an unsafe entry ({m.name}); nothing installed")
            m.name = str(Path(*parts))
            if any(m.name == ln or m.name.startswith(ln + "/") for ln in links):
                raise SystemExit(f"REFUSED: the archive writes through a link ({m.name}); nothing installed")
            if m.issym():
                target = posixpath.normpath(posixpath.join(posixpath.dirname(m.name), m.linkname))
                if (os.path.isabs(m.linkname) or "\\" in m.linkname or target == ".."
                        or target.startswith("../") or target == "."):
                    raise SystemExit(f"REFUSED: the archive links out of its folder ({m.name}); nothing installed")
                links.append(m.name)
                if ".." in Path(m.linkname).parts:
                    copies.append((m.name, target))      # written as a copy after the plain files are out
                    continue
            members.append(m)
        kinds = {m.name: m for m in members}
        for name, target in copies:
            tm = kinds.get(target)
            if tm is None or not tm.isfile():
                raise SystemExit(f"REFUSED: the archive links to something that is not a file in it ({name}); "
                                 "nothing installed")
        kw = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        t.extractall(into, members=members, **kw)
    for name, target in copies:
        src, dst = into / target, into / name
        dparent = dst.parent.resolve()
        if (src.is_symlink() or not src.is_file() or top not in src.resolve().parents
                or dparent != top.joinpath(*Path(name).parts[:-1])     # no link anywhere on the way to the copy
                or dst.exists() or dst.is_symlink()):
            raise SystemExit(f"REFUSED: the archive links out of its folder ({name}); nothing installed")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            os.chmod(dst, 0o644)
        except OSError as e:
            raise SystemExit(f"REFUSED: the archive's link {name} could not be copied ({e}); nothing installed")


def _unzip(zp: Path, into: Path) -> None:
    """Unpack a release zip below `into` only: no absolute or '..' names, no links (the sd.cpp zips have none), the
    owner's execute bits kept (zipfile drops them)."""
    import stat
    import zipfile
    with zipfile.ZipFile(zp) as z:
        for i in z.infolist():
            parts = Path(i.filename).parts
            mode = (i.external_attr >> 16) & 0o177777
            if i.filename.startswith("/") or ".." in parts or stat.S_ISLNK(mode):
                raise SystemExit(f"REFUSED: the archive holds an unsafe entry ({i.filename}); nothing installed")
        for i in z.infolist():
            out = into / i.filename
            if i.is_dir():
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            mode = (i.external_attr >> 16) & 0o777
            os.chmod(out, 0o755 if mode & 0o100 or out.name in ("sd-cli", "sd-server") else 0o644)


def install_engine(engine: str) -> Path:
    if engine_ok(engine):
        return engine_bin(engine)
    pl = plat()
    home = engine_home(engine)
    if engine in ("mlx-lm", "lamq") and pl != "darwin-arm64":
        raise SystemExit(f"{engine} runs only on Apple silicon Macs. On this machine use a GGUF model "
                         "(organism model list) with llama.cpp.")
    vers, rows = lock("engines.lock")
    tmpd = Path(tempfile.mkdtemp(prefix=".engine-", dir=engines_dir()))
    try:
        if engine == SD:
            if (SD, pl) not in rows:
                raise SystemExit(f"no pinned stable-diffusion.cpp build for {pl}: image models do not run on this "
                                 "machine (see lib/install/engines.lock)")
            sha, url = rows[(SD, pl)]
            print(f"model: installing stable-diffusion.cpp {vers.get(SD)} ({pl}) into {home} (sha256 checked)")
            zp = tmpd / "engine.zip"
            download(url, zp, sha)
            stage = tmpd / "x"
            stage.mkdir()
            _unzip(zp, stage)
            if not (stage / "sd-cli").is_file():
                raise SystemExit("the stable-diffusion.cpp download has no sd-cli; nothing installed")
        elif engine == "llama.cpp":
            pl = engine_plat(engine)
            if ("llama.cpp", pl) not in rows:
                raise SystemExit(f"no pinned llama.cpp build for {pl}; see lib/install/engines.lock")
            sha, url = rows[("llama.cpp", pl)]
            print(f"model: installing llama.cpp {vers.get('llama.cpp')} ({pl}) into {home} (sha256 checked)")
            stage = tmpd / "x"
            stage.mkdir()
            if url.endswith(".zip"):           # Windows builds: a flat zip of llama-server.exe and its DLLs
                zp = tmpd / "engine.zip"
                download(url, zp, sha)
                _unzip(zp, stage)
                zp.unlink()
                if ("llama.cpp-runtime", pl) in rows:     # CUDA: NVIDIA's runtime DLLs, a second pinned zip
                    rsha, rurl = rows[("llama.cpp-runtime", pl)]
                    print(f"model: and its CUDA runtime ({pl}, sha256 checked)")
                    zp = tmpd / "runtime.zip"
                    download(rurl, zp, rsha)
                    _unzip(zp, stage)
                    zp.unlink()
            else:
                tgz = tmpd / "engine.tgz"
                download(url, tgz, sha)
                _untar(tgz, stage)
            if not (stage / ("llama-server" + EXE)).is_file():
                raise SystemExit("the llama.cpp download has no llama-server; nothing installed")
        else:
            tv, trows = lock("tools.lock")
            if ("python", pl) not in trows:
                raise SystemExit(f"no pinned Python for {pl} in tools.lock")
            sha, url = trows[("python", pl)]
            print(f"model: installing {engine} {vers.get(engine)} into {home}: the toolkit's pinned Python "
                  f"{tv.get('python')} (sha256 checked), then its packages from lib/install/mlx.lock (each hash checked)")
            tgz = tmpd / "python.tgz"
            download(url, tgz, sha)
            stage = tmpd / "x"
            (stage / "python").mkdir(parents=True)
            _untar(tgz, stage / "python")
            py = stage / "python" / "bin" / "python3"
            locks = ["-r", os.environ.get("SEEDLING_MLX_LOCK") or str(KIT / "lib" / "install" / "mlx.lock")]
            if engine == "lamq":       # the same MLX packages, plus what lookatmyquant needs beyond mlx-lm (lamq.lock)
                locks += ["-r", str(KIT / "lib" / "install" / "lamq.lock")]
            r = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                                "--require-hashes", "--only-binary=:all:"] + locks)
            if r.returncode != 0:
                raise SystemExit(f"pip could not install {engine} from the pinned list; nothing installed")
            if engine == "lamq":       # lookatmyquant itself: its source at a pinned commit (sha256), no build step;
                if ("lamq", pl) not in rows:          # found by the engine's Python through a .pth file
                    raise SystemExit(f"no pinned lookatmyquant for {pl}; see lib/install/engines.lock")
                sha, url = rows[("lamq", pl)]
                src = tmpd / "lamq.tgz"
                download(url, src, sha)
                _untar(src, stage / "src")
                if not (stage / "src" / "runtime_mlx" / "cli.py").is_file():
                    raise SystemExit("the lookatmyquant download has no runtime_mlx; nothing installed")
                sp = next((stage / "python" / "lib").glob("python3.*/site-packages"), None)
                if sp is None:
                    raise SystemExit("the pinned Python has no site-packages folder; nothing installed")
                (sp / "lookatmyquant-src.pth").write_text(str(home / "src") + "\n")
        (stage / ".complete").write_text(f"{engine} {vers.get(engine)} {pl}\n")
        if home.exists():
            shutil.rmtree(home)
        home.parent.mkdir(parents=True, exist_ok=True)
        os.replace(stage, home)        # (console scripts pip wrote under python/bin keep the staging path: unused)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)
    if sys.platform == "darwin":    # files fetched here carry no browser mark; clear any a copied folder brought
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(home)], capture_output=True)
    print(f"model: {engine} ready")
    return engine_bin(engine)


# ------------------------------------------------------------------ formats
def detect(path: Path) -> dict:
    """What a model file or folder is: {format: gguf|safetensors, path, note} or {format: None, why}."""
    try:
        return _detect(path)
    except OSError as e:
        return {"format": None, "why": f"cannot read {path} ({e.strerror or e})"}


def _detect(path: Path) -> dict:
    p = path.expanduser()
    if not p.exists():
        return {"format": None, "why": f"{p} does not exist"}
    if p.is_file():
        try:
            with open(p, "rb") as f:
                head = f.read(4)
        except OSError as e:
            return {"format": None, "why": f"cannot read {p} ({e.strerror})"}
        if head == GGUF_MAGIC:
            if "mmproj" in p.name.lower():
                return {"format": None, "why": "this is a vision projector (mmproj), not a language model; import the "
                                              "model file next to it"}
            here = str(Path(__file__).resolve().parent)
            if here not in sys.path:
                sys.path.insert(0, here)
            import found as foundmod
            why = foundmod.split_problem(p) or not_a_text_model(p) or engine_cannot_run(p, other_ok=True)
            if why:
                return {"format": None, "why": why}
            if foundmod.SPLIT.search(p.name):
                # llama.cpp finds the other parts by the name it is given: a Hugging Face cache snapshot link is kept
                # as it is (its resolved blob path has no part names)
                return {"format": "gguf", "path": str(p.absolute())}
            return {"format": "gguf", "path": str(p.resolve())}
        if p.suffix == ".safetensors":
            return {"format": None, "why": "a single .safetensors file is only the weights; import the folder that "
                                          "holds it with config.json and the tokenizer files"}
        return {"format": None, "why": f"not a model file this toolkit can run yet (not GGUF; starts with {head!r}). "
                                      "Supported: GGUF files, and safetensors folders on Apple silicon"}
    li = lamq.info(p)
    if li:
        return {"format": "lamq", "path": str(p.resolve()), "note": lamq.STREAM_NOTE if li["streams"] else ""}
    st = sorted(p.glob("*.safetensors"))
    if st and (p / "config.json").is_file():
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import found as foundmod
        use = foundmod.st_use(p)
        why = foundmod.USE_WHY[use] if use != "chat" else mlx_cannot_run(p)     # m5: an embedding model is refused
        if why:
            return {"format": None, "why": why}
        return {"format": "safetensors", "path": str(p.resolve())}
    def runnable(g: Path) -> bool:
        m = re.search(r"-(\d{5})-of-\d{5}\.gguf$", g.name)
        return "mmproj" not in g.name.lower() and (not m or m[1] == "00001")
    gg = [g for g in sorted(p.glob("*.gguf")) if runnable(g)]
    if len(gg) == 1:
        return detect(gg[0])
    if len(gg) > 1:
        return {"format": None, "why": "this folder holds several GGUF models; import one file: "
                                      + ", ".join(g.name for g in gg[:6])}
    if st:
        return {"format": None, "why": "safetensors weights without config.json: import the model's whole folder"}
    seen = sorted({f.suffix or f.name for f in p.iterdir() if f.is_file()})[:8]
    return {"format": None, "why": "no model this toolkit can run in this folder (found: " + (", ".join(seen) or
                                   "no files") + "). Supported: GGUF files, and safetensors folders on Apple silicon"}


def not_a_text_model(p: Path) -> str | None:
    """Why a GGUF is not a language model, from its own header (general.architecture + tensors), or None."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import found as foundmod
    k = foundmod.kind_of(p)
    if k == "image":
        return ("this is a picture model (the part that draws), not a model to talk to; it is listed under "
                "Settings > Pictures (organism image models)")
    if k == "other":
        return "this file is a part of another model (a vision projector or an encoder), not a model to talk to"
    use = foundmod.gguf_use(p)
    if use in ("draft", "embedding"):
        return foundmod.USE_WHY[use]
    return None


def model_kind(e: dict) -> str:
    """'chat' | 'draft' | 'embedding' | ... for a present() entry (C4): only 'chat' is offered for Main / Coding."""
    if e.get("format") == "gguf" and e.get("path") and Path(e["path"]).is_file():
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import found as foundmod
        return foundmod.gguf_use(Path(e["path"]))
    return e.get("kind") or "chat"


# ------------------------------------------------------------------ MLX: which model types the pinned mlx-lm has code for
# mlx-lm picks its model code by config.json "model_type" (mlx_lm/utils.py _get_classes: MODEL_REMAPPING, then
# import mlx_lm.models.<type>; a missing module is "Model type X not supported."). A copy whose type has no module
# loads nothing: mlx_lm.server still answers /v1/models but every request fails ('generation thread died', owner's
# Mac 2026-12-14, qwen4_moe). The list below is the module list of the pinned wheel (mlx_lm-0.32.2-py3-none-any.whl,
# sha256 5c0991248cfff5872503d74f466d2532dd8cb7fb3670cb9be7a06d7305dadc04, = mlx.lock); an installed engine's own
# folder is read first. Checked 2026-12-14: 0.32.2 is the newest mlx-lm on PyPI; mlx-lm main has 'qwen4_exp' (not
# released) and no 'qwen4_moe', so no newer pin runs Qwen4 as MLX. Regenerate on any mlx-lm pin move
# (tests/runtime/test_engine_fit2.py checks the version matches engines.lock).
MLX_LM_LIST_VERSION = "0.32.2"
MLX_LM_MODELS = frozenset("""Klear afm7 afmoe apertus baichuan_m1 bailing_hybrid bailing_moe bailing_moe_linear
bailing_moe_v3 bitnet cohere cohere2 dbrx deepseek deepseek_v2 deepseek_v3 deepseek_v32 deepseek_v41 dots1 ernie4_5
ernie4_5_moe exaone exaone4 exaone_moe falcon_h1 gemma gemma2 gemma3 gemma3_text gemma3n gemma4 gemma4_text glm glm4
glm4_moe glm4_moe_lite glm_moe_dsa gpt2 gpt_bigcode gpt_neox gpt_oss gptj granite granitemoe granitemoehybrid helium
hunyuan hunyuan_v1_dense internlm2 internlm3 iquestloopcoder jamba kimi_k25 kimi_k3 kimi_linear kimi_vl laguna lfm2-vl
lfm2 lfm2_moe lille-130m llama llama4 llama4_text longcat_flash longcat_flash_ngram mamba mamba2 mellum mimo
mimo_v2_flash minicpm minicpm3 minimax minimax_m3_vl ministral3 mistral3 mistral4 mixtral nanbeige nanochat
nemotron-nas nemotron nemotron_h olmo olmo2 olmo3 olmo_hybrid olmoe openelm phi phi3 phi3small phimoe phixtral pixtral
plamo plamo2 plamo3 prism_hadamard_qwen35 qwen qwen2 qwen2_moe qwen2_vl qwen3 qwen3_5 qwen3_5_moe qwen3_moe qwen3_next
qwen3_vl qwen3_vl_moe recurrent_gemma rwkv7 seed_oss smollm3 solar_open spark2_5 stablelm starcoder2 step3p5 talkie
telechat3 youtu_llm""".split())
MLX_REMAP = {"mistral": "llama", "llava": "mistral3", "phi-msft": "phixtral", "falcon_mamba": "mamba",
             "joyai_llm_flash": "deepseek_v3", "kimi_k2": "deepseek_v3", "qwen2_5_vl": "qwen2_vl",
             "minimax_m2": "minimax", "iquestcoder": "llama", "xverse": "llama", "gemma4_unified": "gemma4",
             "deepseek_v41_text": "deepseek_v41"}
MLX_ARCH_REMAP = {("bailing_hybrid", "BailingMoeV3ForCausalLM"): "bailing_moe_v3"}


def mlx_model_types() -> tuple[str, frozenset]:
    """(mlx-lm version, model types it has code for): the installed engine's own models folder when there is one
    (ground truth), else the list of the pinned wheel above."""
    try:
        h = engine_home("mlx-lm")
        for d in sorted((h / "python" / "lib").glob("python3*/site-packages/mlx_lm/models")):
            names = {x.stem for x in d.glob("*.py")} | {x.name for x in d.iterdir() if (x / "__init__.py").is_file()}
            names -= {"__init__", "base", "cache", "rope_utils", "switch_layers", "activations"}
            if len(names) > 20:
                return lock("engines.lock")[0].get("mlx-lm", "?"), frozenset(names)
    except OSError:
        pass
    return MLX_LM_LIST_VERSION, MLX_LM_MODELS


def mlx_type(cfg: dict) -> str | None:
    """The module mlx-lm would import for this config.json (its own rule), or None without a model_type."""
    t = cfg.get("model_type")
    if not isinstance(t, str) or not t:
        return None
    arch = cfg.get("architectures") or ()
    for a in ([arch] if isinstance(arch, str) else arch):
        if (t, a) in MLX_ARCH_REMAP:
            return MLX_ARCH_REMAP[(t, a)]
    return MLX_REMAP.get(t, t)


def mlx_cannot_run(d: Path) -> str | None:
    """Why the pinned mlx-lm cannot load this safetensors folder (its model_type has no code there, or it is a TFQ
    copy), or None."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import found as foundmod
    try:
        cfg = json.loads((Path(d) / "config.json").read_text(errors="replace"))
    except (OSError, ValueError):
        return None
    if not isinstance(cfg, dict):
        return None
    if foundmod.is_tfq(Path(d), cfg):
        return foundmod.TFQ_WHY
    t = mlx_type(cfg)
    ver, have = mlx_model_types()
    if t and t not in have:
        tc = cfg.get("text_config") if isinstance(cfg.get("text_config"), dict) else {}
        inner = tc.get("model_type")
        more = f" (its text part is '{inner}')" if isinstance(inner, str) and inner and inner != t else ""
        return (f"this copy is model type '{t}'{more}, which Turtle's MLX engine (mlx-lm {ver}) cannot run yet "
                "(\"Model type " + t + " not supported\"); a GGUF copy of the same model runs on llama.cpp")
    return None


def engine_names() -> dict:
    """What the pinned llama.cpp loads, from lib/install/llama_archs.txt: {tag, arch, bpe, pre} (sets)."""
    out = {"tag": "", "arch": set(), "bpe": set(), "pre": set()}
    try:
        for ln in (KIT / "lib" / "install" / "llama_archs.txt").read_text().splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            k, _, v = ln.partition(" ")
            if k == "tag":
                out["tag"] = v.strip()
            elif k in ("arch", "bpe", "pre") and v.strip():
                out[k].add(v.strip())
            elif not v:
                out["arch"].add(k)             # an older list: one architecture per line
    except OSError:
        pass
    return out


def engine_archs() -> tuple[str, set]:
    """(llama.cpp tag, architectures it loads) from lib/install/llama_archs.txt."""
    n = engine_names()
    return n["tag"], n["arch"]


def _unknown_to(i: dict | None, names: dict) -> str | None:
    """Why an engine with these names (engine_names() shape) cannot load a model with this header, or None."""
    if not i or i.get("kind") != "text":
        return None
    arch = i.get("arch")
    if arch and names["arch"] and arch not in names["arch"]:
        return f"this model is built on '{arch}'"
    kv = i.get("kv") or {}
    tm, pre = kv.get("tokenizer.ggml.model"), kv.get("tokenizer.ggml.pre")
    if (isinstance(tm, str) and isinstance(pre, str) and pre and pre != "default" and names["pre"]
            and tm in (names["bpe"] or {"gpt2"}) and pre not in names["pre"]):
        return f"this model uses the '{pre}' tokenizer"
    return None


def engine_cannot_run(p: Path, other_ok: bool = False) -> str | None:
    """Why the pinned llama.cpp cannot load this GGUF (its architecture or tokenizer is newer than the engine), from
    the file's own header; None when it can, or when the header cannot tell (the engine then says).
    other_ok: None also when another llama.cpp on this Mac (Unsloth's, never changed by Turtle) knows the model; the
    choice then records that engine (see other_engine)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import found as foundmod
    sp = foundmod.split_problem(p)
    if sp:
        return sp + " (organism model import <path> again)" if not foundmod.SPLIT.search(p.name) else sp
    names = engine_names()
    why = _unknown_to(foundmod.gguf_info(p), names)
    if not why:
        return None
    o = other_engine(p)
    if other_ok and o and o.get("knows"):
        return None
    tail = f", which Turtle's model engine (llama.cpp {names['tag']}) does not know yet; it needs a newer engine"
    if o and not o.get("knows"):
        tail += f" (Unsloth's engine on this Mac, {o['version']}, does not know it either)"
    return why + tail


# ------------------------------------------------------------------ another engine already on this Mac (Unsloth's)
# Unsloth Studio / Unsloth Desktop install their own llama.cpp build (github.com/unslothai/llama.cpp, MIT: upstream
# llama.cpp plus their changes) at ~/.unsloth/llama.cpp (or $UNSLOTH_HOME/llama.cpp), with build/bin/llama-server and
# UNSLOTH_PREBUILT_INFO.json naming the release. When the owner's model needs an engine newer than Turtle's pinned one
# and that build knows it, Turtle runs that binary as it is: found, its version shown, never downloaded, updated,
# copied or changed by Turtle (Unsloth keeps it up to date). Turtle's own pinned engine stays the default.
UNSLOTH_MARKER = "UNSLOTH_PREBUILT_INFO.json"


_UNSLOTH_CACHE: dict = {}


def unsloth_engine() -> dict | None:
    """{bin, dir, version, source} for Unsloth's llama-server in ~/.unsloth/llama.cpp (where Unsloth Studio and
    Unsloth Desktop install it by default), or None. Only that fixed place: never a path from the environment, so the
    Mac app, the turtle and Terminal all see the same binary."""
    d = Path.home() / ".unsloth" / "llama.cpp"
    for b in (d / "build" / "bin" / "llama-server", d / "llama-server"):
        try:
            st = b.stat()
            if not (b.is_file() and os.access(b, os.X_OK)) or st.st_size < 4096:
                continue          # (Unsloth may leave a small launcher script at the root: the real binary only)
        except OSError:
            continue
        key = (str(b), st.st_mtime_ns, st.st_size)
        if key in _UNSLOTH_CACHE:
            return _UNSLOTH_CACHE[key]
        ver, src = "", "Unsloth"
        try:
            mk = json.loads((d / UNSLOTH_MARKER).read_text())
            ver = str(mk.get("release_tag") or mk.get("tag") or "")
            src = str(mk.get("published_repo") or "unslothai/llama.cpp")
        except (OSError, ValueError, AttributeError):
            pass
        if not ver:
            ver = _bin_version(b)
        r = {"bin": str(b), "dir": str(b.parent), "version": ver or "version unknown", "source": src}
        _UNSLOTH_CACHE[key] = r
        return r
    return None


def file_sha256(p: Path) -> str | None:
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
    except OSError:
        return None
    return h.hexdigest()


def _bin_version(b: Path) -> str:
    try:
        r = subprocess.run([str(b), "--version"], capture_output=True, text=True, timeout=15,
                           stdin=subprocess.DEVNULL)
        m = re.search(r"version:\s*(\d+)\s*\(([0-9a-f]+)\)", r.stdout + r.stderr)
        return f"b{m[1]} ({m[2]})" if m else ""
    except (OSError, subprocess.SubprocessError):
        return ""


_KNOWS_CACHE: dict = {}


def _binary_knows(d: Path, words: list[str]) -> bool:
    """Whether the llama.cpp build in folder d carries these names (architecture / tokenizer strings in libllama or the
    server binary). A hint, not a proof (llama.cpp reuses some names for architectures, tokenizers and chat templates):
    the engine's own load decides, and the turtle then says which engine could not load it."""
    import mmap
    files, seen = [], set()
    for f in sorted([*d.glob("libllama*.dylib"), *d.glob("libllama*.so*"), d / "llama-server",
                     *(d.glob("llama*.dll") if WIN else []), *([d / "llama-server.exe"] if WIN else [])]):
        try:
            rp = os.path.realpath(f)
            if rp in seen or not os.path.isfile(rp):
                continue
            seen.add(rp)
            files.append((rp, os.stat(rp).st_mtime_ns))
        except OSError:
            continue
    key = (str(d), tuple(words), tuple(files))
    if key in _KNOWS_CACHE:
        return _KNOWS_CACHE[key]
    pats = [re.compile(rb"(?<![A-Za-z0-9_.-])" + re.escape(w.encode()) + rb"\x00") for w in words]
    left = set(range(len(pats)))
    for rp, _ in files:
        try:
            with open(rp, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                left = {i for i in left if not pats[i].search(mm)}
        except (OSError, ValueError):
            continue
        if not left:
            break
    _KNOWS_CACHE[key] = not left
    return not left


def engine_label(p: Path) -> str:
    """'' when Turtle's own engine runs this GGUF; "Unsloth's engine <version>" when only Unsloth's does."""
    o = other_engine(p)
    return f"Unsloth's engine {o['version']}" if o and o.get("knows") else ""


def other_engine(p: Path) -> dict | None:
    """Unsloth's engine for a model Turtle's pinned engine cannot load: {bin, version, source, knows} or None when
    there is no such engine here or the model does not need one."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import found as foundmod
    i = foundmod.gguf_info(p)
    if not _unknown_to(i, engine_names()):
        return None
    u = unsloth_engine()
    if not u:
        return None
    kv = i.get("kv") or {}
    words = [w for w in (i.get("arch"), kv.get("tokenizer.ggml.pre")) if isinstance(w, str) and w]
    return dict(u, knows=_binary_knows(Path(u["dir"]), words))


ARCH_RE = re.compile(r"unknown model architecture: '([^']+)'")
PRE_RE = re.compile(r"unknown pre-tokenizer type: '([^']+)'")
# lines that mean the engine could not load the model and stopped (not a request error on a running engine)
FATAL = re.compile(r"(unknown model architecture|unknown pre-tokenizer|error loading model|failed to load model|unable to load model|"
                   r"exiting due to model loading error|out of memory|failed to allocate|wrong number of tensors|"
                   r"invalid magic|missing tensor|has wrong shape|key not found in model|"
                   # mlx-lm (engine fit 2): its model code missing, or its generation thread gone
                   r"Model type \S+ not supported|generation thread died|insufficient memory)", re.I)
START = re.compile(r"(^main: loading model|^build: \d+|^system info:|starting the server|^keyed_proxy: starting)", re.I)
LOAD_ERR = FATAL


def load_failure(log: Path, n: int = 80) -> str | None:
    """Why the engine stopped while loading, from the last start in its log (an earlier run's error never counts),
    in plain words when known; None when that start shows no load failure."""
    try:
        with open(log, "rb") as fh:
            fh.seek(max(0, os.path.getsize(log) - 131072))
            lines = [x.strip() for x in fh.read().decode("utf-8", "replace").splitlines() if x.strip()][-n:]
    except OSError:
        return None
    starts = [i for i, ln in enumerate(lines) if START.search(ln)]
    lines = lines[starts[-1]:] if starts else lines
    eng = f"Turtle's model engine (llama.cpp {engine_archs()[0]})"
    try:                           # logs/model-<ep>.log of an organism: name the engine that actually ran
        ch = choice(log.parent.parent) or {}
        if ch.get("engine_bin") and _same_run(ch, lines):
            eng = f"Unsloth's engine on this Mac ({ch.get('engine_version')})"
    except (OSError, ValueError, SystemExit):
        pass
    for ln in lines:
        m = ARCH_RE.search(ln)
        if m:
            return f"the model is built on '{m.group(1)}', which {eng} does not know yet; it needs a newer engine"
        m = PRE_RE.search(ln)
        if m:
            return f"the model uses the '{m.group(1)}' tokenizer, which {eng} does not know yet; it needs a newer engine"
        m = MLX_TYPE_RE.search(ln)
        if m:
            return (f"the model is model type '{m.group(1)}', which Turtle's MLX engine (mlx-lm "
                    f"{lock('engines.lock')[0].get('mlx-lm')}) cannot run yet; use a GGUF copy of the same model")
    hits = [ln for ln in lines if FATAL.search(ln)]
    return hits[0] if hits else None


def _same_run(ch: dict, lines: list[str]) -> bool:
    """Whether the logged start was the choice's Unsloth engine (its folder appears in the start lines, as llama.cpp
    prints where it loads its backends from) or, when the log does not say, assume the current choice ran."""
    d = os.path.dirname(ch.get("engine_bin") or "")
    said = [ln for ln in lines if "/llama.cpp/" in ln or "/engines/llama.cpp/" in ln]
    return not said or any(d and d in ln for ln in said)


def slug(s: str) -> str:
    s = re.sub(r"\.gguf$", "", s, flags=re.I)
    return re.sub(r"[^a-z0-9.]+", "-", s.lower()).strip("-")[:60] or "model"


# ------------------------------------------------------------------ models on this machine
def lamq_dir(mid: str) -> Path:
    return models_dir() / "lamq" / mid


def present() -> dict:
    """id -> entry for every model on this machine (downloaded catalog models + imports), files that still exist.
    Entries that are not chat models carry kind ('draft', 'embedding'); they are never used (C4)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import found as foundmod
    out = {}
    for c in catalog():
        if c.get("format") == "lamq":
            d = lamq_dir(c["id"])
            if (d / ".complete").is_file():
                out[c["id"]] = {"id": c["id"], "path": str(d), "format": "lamq", "source": "downloaded",
                                "context": c["context"], "name": c["name"]}
            continue
        f = models_dir() / c["file"]
        if f.is_file():
            out[c["id"]] = {"id": c["id"], "path": str(f), "format": c["format"], "source": "downloaded",
                            "context": c["context"], "name": c["name"]}
    for mid, e in index()["models"].items():
        pe = Path(e.get("path", ""))
        if pe.exists():
            if e.get("format") == "gguf" and pe.is_file():
                use = foundmod.gguf_use(pe)
                if use in ("image", "projector", "other"):
                    continue    # imported before picture models were told apart: never offered as a text model
                if use != "chat":
                    e = dict(e, kind=use)       # a draft head / embedding model imported earlier: shown, never used
            elif e.get("format") == "safetensors" and pe.is_dir() and foundmod.st_use(pe) != "chat":
                e = dict(e, kind="embedding")   # m5: an MLX embedding model imported earlier: shown, never used
            out.setdefault(mid, dict(e, id=mid))
    return out


GPU_MIN_VRAM_MB = 7500         # hw_tiers.json fit.gpu_min_vram_mb: below this a graphics card does not decide the model


def gpu_vram_mb(m: dict) -> int:
    """Memory of the biggest separate graphics card Turtle's engine will use (0: none, or a Mac's shared memory).
    machine.gpus() only asks nvidia-smi; on Windows the machine check (hwcheck) also finds AMD and Intel cards and
    knows whether the engine build uses the card at all (a 'cpu' build does not)."""
    if any(g.get("unified") for g in m.get("gpus") or []):
        return 0
    v = max([int(g.get("vram_mb") or 0) for g in m.get("gpus") or []] or [0])
    if WIN and not v:
        try:
            hw = str(KIT / "core" / "turtle")
            if hw not in sys.path:
                sys.path.insert(0, hw)
            import hwcheck
            e = hwcheck.engine(hwcheck.probe())
            if e.get("build") != "cpu":
                v = int((e.get("gpu") or {}).get("vram_mb") or 0)
        except Exception:           # no answer from the machine check: decide by system memory, as before
            v = 0
    return v


def gpu_budget_mb(vram_mb: int) -> int:
    """What a model (weights + KV cache + engine buffers) may use on a graphics card: all but the desktop's share
    (the screen, the browser and the driver keep ~1 GB, more on big cards)."""
    return int(vram_mb - max(1024, vram_mb * 0.08))


def recommend_gpu(m: dict, vram: int) -> dict | None:
    """Windows/Linux with a graphics card of >= GPU_MIN_VRAM_MB (the design median: a 16 GB gaming card): the biggest
    catalog model whose weights + KV cache fit the card at the working context (WORK_CTX, or the model's own if
    smaller) and whose weights fit the system memory too (the file is mapped from it). A model that spills out of
    the card runs several times slower, so the card decides, not the system memory. None: nothing fits the card."""
    total = m.get("ram_mb") or 0
    budget = gpu_budget_mb(vram)
    best, ctx = None, None
    for c in sorted(catalog(), key=lambda c: c["size"]):
        if c.get("experimental") or c.get("format") != "gguf":
            continue
        w = c["size"] / (1 << 20)
        if total and w > fitmod.model_budget_mb(total):
            continue
        want = int(c.get("context") or fitmod.WORK_CTX)
        floor = min(fitmod.WORK_CTX, want)
        cx = next((x for x in [want] + [s for s in fitmod.CTX_STEPS if s < want]
                   if x >= floor and fitmod.need_mb(w, c.get("kv_mb_per_1k"), x) <= budget), None)
        if cx:
            best, ctx = c, cx
    if not best:
        return None
    return {"model": best, "why": f"fits this computer's graphics card ({round(vram / 1024)} GB) at a {ctx // 1024}K context",
            "total_mb": total, "vram_mb": vram, "apple_silicon": False, "context": ctx, "fits": True}


def recommend(m: dict | None = None) -> dict:
    """The biggest catalog model this machine is meant for (min_total_mb) that also fits its model budget at a context
    of at least 16k (found.fit_context), and the context to start it with. Small Macs: <= 55% of memory (owner
    2026-12-17: the 4B at 32k froze an 8 GB Mac). A separate graphics card of >= GPU_MIN_VRAM_MB decides instead
    (recommend_gpu; owner 2026-12-26: model choice for the 16 GB-VRAM median)."""
    m = m or machine.detect()
    vram = gpu_vram_mb(m)
    r = _recommend_ram(m)
    if vram < GPU_MIN_VRAM_MB:
        return r
    # Coherent Turtle binder (owner 2026-12-21): result quality first, speed second. The card never talks Turtle
    # into a smaller model than the system memory allows; it only says whether the choice runs fully on the card.
    g = recommend_gpu(m, vram)
    if g and (not r["fits"] or g["model"]["size"] >= r["model"]["size"]):
        return g
    w = r["model"]["size"] / (1 << 20)
    on_card = fitmod.need_mb(w, r["model"].get("kv_mb_per_1k"), r["context"] or fitmod.MIN_CTX) <= gpu_budget_mb(vram)
    return {**r, "vram_mb": vram, "on_card": on_card,
            "why": r["why"] + ("" if on_card else f"; it is bigger than the graphics card's {round(vram / 1024)} GB, "
                               "so part of it runs on the processor: slower, but better results than a smaller model")}


def _recommend_ram(m: dict) -> dict:
    """recommend() by system memory (the rule before graphics cards counted; Macs always)."""
    total = m.get("ram_mb") or 0
    apple = any(g.get("unified") for g in m.get("gpus") or [])
    best, ctx, small = None, None, None
    for c in sorted(catalog(), key=lambda c: c["min_total_mb"]):
        if c["min_total_mb"] > total or c.get("experimental") or c.get("format") != "gguf":
            continue
        small = small or c
        cx = fitmod.fit_context(c["size"] / (1 << 20), c.get("kv_mb_per_1k"), total, c.get("context"),
                                c["size"] * float(c.get("expert_share") or 0) / (1 << 20))
        # never a model above its own budget (0.1.6): only models that fit at some context count; a bigger one wins
        # when it fits at >= 16k (or at its own smaller context), or when nothing smaller fits at all; 0.1.8-test.4:
        # above small Macs never one below WORK_CTX (32K) when a smaller one reaches it
        if fitmod.below_floor(cx, total) and best is not None:
            continue
        if cx and (best is None or cx >= min(fitmod.SMALL_CTX, c.get("context") or fitmod.SMALL_CTX)):
            best, ctx = c, cx
    fits = best is not None
    if not fits:                # nothing fits this machine's budget: the smallest, said plainly
        best, ctx = small or catalog()[0], fitmod.MIN_CTX
    why = (f"fits this Mac's {total // 1024} GB of memory" if apple else
           f"this machine has {total // 1024} GB of memory" + ("" if m.get("gpus") else " and no GPU (slow)"))
    if not fits and total:
        why = (f"the smallest model; it needs more memory than this machine's {total // 1024} GB leave for models, "
               "so it may slow the machine down")
    return {"model": best, "why": why, "total_mb": total, "apple_silicon": apple, "context": ctx, "fits": fits}


def fitted_context(path: str | None, fmt: str | None, want: int | None, ram_mb: int | None = None) -> int:
    """The context to start a model with on this machine: its own (want) or less, so weights + KV cache + engine stay
    inside the model budget (found.model_budget_mb). A model too big for this machine gets the smallest context."""
    ram = ram_mb if ram_mb is not None else (proc.memory().get("total_mb") or 0)
    want = int(want or fitmod.LAUNCH_CTX)
    p = Path(path or "")
    if fmt == "lamq":           # the build's own peak memory already holds its cache for its context
        return min(want, fitmod.SMALL_CTX) if ram and ram <= fitmod.SMALL_MAC_MB else want
    try:
        if fmt == "gguf" and p.is_file():
            fit = fitmod.gguf_fit(p, sum(x.stat().st_size for x in fitmod.split_parts(p) if x.is_file()), ram, want)
            c = fit.get("context") if fit.get("ok") else fitmod.MIN_CTX
            return min(want, int(c or want))
        size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else 0
    except OSError:
        return want
    return min(want, fitmod.fit_context(size / (1 << 20), None, ram, want) or fitmod.MIN_CTX)


def refit(root: Path, ch: dict | None = None, say=print) -> dict | None:
    """Before an engine start: a context the person did not set (context_by != 'you') follows this machine's fit and
    the memory guard's cap (context_cap, set by downshift). Rewrites the choice and the endpoint when it changes
    (0.1.5 choices on 8 GB Macs carried 32k). Returns the choice."""
    ch = ch or choice(root)
    if not ch or ch.get("engine") in ("unsloth", None) or ch.get("context_by") == "you":
        return ch
    cat = {c["id"]: c for c in catalog()}
    want = int(ch.get("context_want") or (cat.get(ch.get("model")) or {}).get("context") or ch.get("context")
               or fitmod.LAUNCH_CTX)
    # 0.1.8-test.4: choices made before kept the old ceilings (catalog 32K/64K, 32K for files from other apps); the
    # model's own context now counts (the fit below still lowers it to what this machine holds)
    own = (cat.get(ch.get("model")) or {}).get("context") or (
        fitmod.native_context(Path(ch.get("path") or "")) if ch.get("format", "gguf") == "gguf" else None)
    if own and int(own) > want and (ch.get("model") in cat or want == fitmod.LAUNCH_CTX):
        want = int(own)
    new = fitted_context(ch.get("path"), ch.get("format"), want)
    if ch.get("context_cap") and not _cap_expired(ch):
        new = min(new, int(ch["context_cap"]))
    if not ch.get("context_by") and ch.get("context"):
        new = min(new, int(ch["context"]))     # a choice from before 0.1.7: lowered to fit, never raised (it may be
                                               # a context the person set)
    if new == ch.get("context"):
        return ch
    old = ch.get("context")
    ch = dict(ch, context=new, context_want=want, context_by="fit")
    _write_choice(root, ch)
    say(f"model: {ch['model']} starts with a {new // 1024}k context on this machine (was {(old or 0) // 1024}k) so "
        "it stays inside the memory it can use")
    return ch


CAP_DAYS = 7        # the memory guard's lower context holds this long (a spike from other apps does not last forever)


def _cap_expired(ch: dict) -> bool:
    import datetime as dt
    try:
        t = dt.datetime.strptime(str(ch.get("downshifted_at")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return False
    return time.time() - t.timestamp() > CAP_DAYS * 86400


def restart_if_refit(root: Path, ch: dict, say=print) -> dict:
    """Refit, and when the context changed while this organism's engine runs with the old one (a warm 0.1.5 engine
    at 32k on an 8 GB Mac), stop it so the next start uses the new context."""
    new = refit(root, ch, say=say) or ch
    if new.get("context") != ch.get("context") and ch.get("port"):
        ours, _ = holders(root, ch)
        if ours:
            _stop_pids(ours, root, ch, by="the turtle (a smaller context, to fit this Mac's memory)")
    return new


def downshift(root: Path, why: str) -> int | None:
    """The memory guard (turtle): the Mac ran short of memory with this engine loaded. Lower the context one step
    (never below MIN_CTX); the next start uses it. None when it is already at the smallest: a smaller model is the
    fix (engine problem out_of_memory, choose_model)."""
    ch = choice(root)
    if not ch or ch.get("engine") in ("unsloth", None):
        return None
    cur = int(ch.get("context") or fitmod.LAUNCH_CTX)
    lower = [s for s in fitmod.CTX_STEPS if s < cur and s >= fitmod.MIN_CTX]
    if not lower:
        set_engine_problem(root, model=ch.get("model"), engine=ch.get("engine"), kind="out_of_memory", fix="choose_model",
                           line=f"this {_machine()} ran short of memory with {ch.get('model')} loaded ({why}); a "
                                f"smaller model runs without slowing the {_machine()} down")
        return None
    ch = dict(ch, context=lower[0], context_cap=lower[0], context_by="memory guard",
              downshifted_at=oc.utc_now(), downshift_why=why)
    _write_choice(root, ch)
    return lower[0]


def _write_choice(root: Path, ch: dict) -> None:
    """Choice + the endpoint the harness reads (context and output follow the context)."""
    if ch.get("port"):
        local_model.write(root, EP, f"http://127.0.0.1:{ch['port']}/v1", ch.get("api_model") or ch["model"],
                          int(ch["context"]), KEY_ENV,
                          where="the toolkit's own engine (" + str(ch.get("engine")) + ") running " + str(ch["model"])
                          + "; the turtle starts it when a turn needs it and keeps it warm (organism model "
                          "status|stop|use)")
    tmp = choice_path(root).with_suffix(".tmp")
    tmp.write_text(json.dumps(ch, indent=1) + "\n")
    os.replace(tmp, choice_path(root))


# ------------------------------------------------------------------ the organism's choice
def free_port(start: int = PORT0) -> int:
    busy = set(proc.listening_ports())
    for p in range(start, start + 200):
        if p in busy:
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise SystemExit("no free local port for the engine")


def turtle_set_start(root: Path, command: str | None) -> None:
    v = f"{EP}={command or ''}"
    r = subprocess.run([sys.executable, str(KIT / "core" / "turtle" / "turtle.py"), "set", "model_start", v],
                       env=dict(os.environ, ORGANISM_ROOT=str(root)), capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("could not record how the turtle starts the engine: " + (r.stderr or r.stdout).strip()[-300:])


def serve_command(root: Path) -> str:
    """The engine's start command the turtle keeps (owner setting model_start). Windows: a command line for cmd.exe
    (the toolkit's Python running bin/organism.py; Windows has no bash of its own, and `bash` on PATH is WSL's)."""
    if WIN:
        return subprocess.list2cmdline([*launch.organism(KIT), "model", "serve", "--org", str(root)])
    return f"exec {shlex.quote(str(KIT / 'bin' / 'organism'))} model serve --org {shlex.quote(str(root))}"


def owner_only(what: str) -> None:
    """What the turtle starts is the owner's choice, not a member session's (review C14; same rule as turtle set)."""
    if os.environ.get("ORGANISM_TURN") or oc.member_session():
        raise SystemExit(f"organism model {what} is the owner's (the console or the owner's own shell), "
                         "not a member session's")


# Where Turtle's own engine binaries live: <data>/engines/<engine>/<version>/ (downloaded) or <toolkit>/.engines/...
# (shipped inside the Mac app). The leading dot matters: the app's engine is in .engines, and a pattern without it
# took the engine setup had just started for 'another program' on its own port (owner's Mac 2026-12-14, U2 D2).
LLAMA_EXE_RE = (re.compile(r"[/\\]\.?engines[/\\]llama\.cpp[/\\][^/\\]+[/\\]llama-server\.exe$", re.I) if WIN
                else re.compile(r"/\.?engines/llama\.cpp/[^/]+/llama-server$"))
MLX_EXE_RE = re.compile(r"/\.?engines/mlx-lm/[^/]+/python/bin/python3[.0-9]*$")
LAMQ_EXE_RE = re.compile(r"/\.?engines/lamq/[^/]+/python/bin/python3[.0-9]*$")


def _exe_path(pid: int) -> str:
    """The program a process runs (kernel's record), without Linux's ' (deleted)' mark: an engine started by an
    older app version keeps running after the update replaced its file, and is still Turtle's engine."""
    exe = proc.exe(pid) or ""
    return exe[:-len(" (deleted)")] if exe.endswith(" (deleted)") else exe        # (3.8: no removesuffix)


def _key_arg(av: list[str]) -> Path | None:
    flag = "--api-key-file" if "--api-key-file" in av else "--key-file" if "--key-file" in av else None
    if not flag:
        return None
    i = av.index(flag)
    return Path(av[i + 1]) if i + 1 < len(av) else None


def turtle_engine_kind(pid: int, av: list[str] | None = None) -> str | None:
    """'llama.cpp' / 'mlx-lm' when the kernel says this process runs one of Turtle's own engine binaries (any version,
    downloaded or shipped with the app, also one whose file an update has replaced), else None. Its argv alone never
    counts (a process can claim any name: recheck N3)."""
    av = proc.argv(pid) if av is None else av
    av = av or []
    exe = _exe_path(pid)
    real = os.path.realpath(exe) if exe else ""      # resolved: a link named like the engine does not count
    if real and LLAMA_EXE_RE.search(real):
        return "llama.cpp"
    if real and MLX_EXE_RE.search(real) and any(x.endswith("/core/model/keyed_proxy.py") for x in av[1:3]):
        return "mlx-lm"
    if real and LAMQ_EXE_RE.search(real) and any(x.endswith("/core/model/keyed_proxy.py") for x in av[1:3]):
        return "lamq"
    test_py = os.environ.get("SEEDLING_TEST_ENGINE_INTERPRETER")      # tests: a stand-in engine is a Python script
    if test_py and real == os.path.realpath(test_py) and len(av) > 1 and LLAMA_EXE_RE.search(av[1]):
        return "llama.cpp"
    return None


def is_ours(pid: int, root: Path, ch: dict) -> bool:
    """This organism's engine, by the program the kernel says it runs (not its argv): a toolkit engine of any installed
    version (an upgrade must not orphan the running one: recheck N1), started with this organism's key file. A server
    someone else runs on the same port is never ours (never stopped, never sent the key: review M2, N3)."""
    av = proc.argv(pid) or []
    kf = _key_arg(av)
    if kf is None or kf.name != "engine.key" or kf.parent.name != "turtle" or kf.parent.parent.name != slotmod.org_id(root):
        return False
    kind = turtle_engine_kind(pid, av)
    if ch.get("engine") in ("mlx-lm", "lamq"):
        return kind == ch["engine"]
    if kind == "llama.cpp":
        return True
    exe = _exe_path(pid)
    if ch.get("engine_bin") and exe and os.path.basename(exe) == "llama-server" and \
            os.path.dirname(exe) in {os.path.dirname(ch["engine_bin"]), os.path.dirname(os.path.realpath(ch["engine_bin"]))}:
        return True               # Unsloth's llama-server started by this organism (its key file checked above), even
                                  # if Unsloth replaced the file on disk while it runs
    return False


def _arg(av: list[str], *names: str) -> str | None:
    for n in names:
        if n in av:
            i = av.index(n)
            if i + 1 < len(av):
                return av[i + 1]
    return None


def turtle_engines() -> list[dict]:
    """Every engine of Turtle's running for this user, whichever organism, toolkit copy or version started it:
    {pid, kind, organism_id, key_file, model_path, port}. Recognised by the program it runs (turtle_engine_kind) and a
    key file named <id>/turtle/engine.key in this home, wherever the state folder was (another XDG_STATE_HOME, an older
    layout)."""
    out = []
    home = os.path.realpath(Path.home())
    for pid in proc.pids():
        if pid == os.getpid():
            continue
        av = proc.argv(pid) or []
        kf = _key_arg(av)
        if kf is None or kf.name != "engine.key" or kf.parent.name != "turtle":
            continue
        if not os.path.realpath(kf).startswith(home + os.sep):
            continue        # a key outside this home: another HOME's Turtle (a test's, a second account's setup)
        kind = turtle_engine_kind(pid, av)
        if not kind:
            continue
        if kind == "mlx-lm":
            tail = av[av.index("--") + 1:] if "--" in av else av
            mp, port = _arg(tail, "--model"), _arg(av, "--listen")
        elif kind == "lamq":          # ... -- python -m runtime_mlx.cli serve <dir> ...
            tail = av[av.index("--") + 1:] if "--" in av else av
            mp, port = _arg(tail, "serve"), _arg(av, "--listen")
        else:
            mp, port = _arg(av, "-m", "--model"), _arg(av, "--port")
        out.append({"pid": pid, "kind": kind, "organism_id": kf.parent.parent.name, "key_file": str(kf),
                    "model_path": mp, "port": int(port) if port and port.isdigit() else None})
    return out


def _same_file(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.realpath(a) == os.path.realpath(b)


def _turn_running(key_file: str | Path) -> bool:
    """Is a turn of the engine's organism running now (its loop's fresh heartbeat, kept next to the engine's key file
    in that organism's private state, wherever it is, says 'working')? Its engine is then in use and never stopped.
    No state folder (moved or deleted: an orphan) or no heartbeat (its loop never ran) = no turn."""
    try:
        hb = json.loads((Path(key_file).parent / "heartbeat.json").read_text())
    except (OSError, ValueError):
        return False
    import calendar
    try:
        at = calendar.timegm(time.strptime(str(hb.get("at"))[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return False
    return hb.get("status") == "working" and time.time() - at < 90 and proc.alive(int(hb.get("pid") or 0))


def duplicate_engines(root: Path, ch: dict) -> list[dict]:
    """Turtle engines running the same model file as this organism's choice that are not this organism's engine on its
    port: a second 13 GB copy of one model in memory (owner's Mac 2026-12-14, U2 D5). One Turtle engine per model file:
    the caller stops them before starting (an engine starts again when its organism next needs it)."""
    if ch.get("engine") not in ("llama.cpp", "mlx-lm", "lamq") or not ch.get("path"):
        return []
    ours = set(holders(root, ch)[0]) if ch.get("port") else set()
    return [e for e in turtle_engines() if e["pid"] not in ours and _same_file(e["model_path"], ch["path"])]


def end_engines(pids: list[int], grace: float = 15.0) -> list[int]:
    """SIGTERM each engine (its group when it leads one: the keyed proxy's mlx server), SIGKILL after grace. The pids
    still alive afterwards (none, normally)."""
    for p in pids:
        _signal(p, signal.SIGTERM)
    end = time.time() + grace
    while time.time() < end and any(proc.alive(p) for p in pids):
        time.sleep(0.2)
    for p in pids:
        if proc.alive(p):
            _signal(p, signal.SIGKILL)
    end = time.time() + 5
    while time.time() < end and any(proc.alive(p) for p in pids):
        time.sleep(0.2)
    return [p for p in pids if proc.alive(p)]


def stop_duplicates(root: Path, ch: dict, say=print) -> list[int]:
    """Stop the other Turtle engines of this model file (duplicate_engines), except one whose organism is running a
    turn on it right now. The pids stopped."""
    dup = [e for e in duplicate_engines(root, ch) if not _turn_running(e["key_file"])]
    if not dup:
        return []
    pids = [e["pid"] for e in dup]
    end_engines(pids)
    say(f"model: stopped another Turtle engine of the same model file (pid {', '.join(map(str, pids))}; "
        "one copy of a model in memory at a time)")
    return pids


def holders(root: Path, ch: dict) -> tuple[list[int], list[int]]:
    """(ours, others): processes listening on the choice's port."""
    ours, others = [], []
    for p in proc.port_pids(int(ch["port"])):
        (ours if is_ours(p, root, ch) else others).append(p)
    return ours, others


def leftovers_on_port(root: Path, ch: dict) -> list[int]:
    """Copies of Turtle's own engine (its binary, started with a Turtle key file) holding this organism's port that
    are not this organism's engine now: one left by an earlier setup or another Turtle folder, idle (no turn of
    theirs running). Turtle owns their lifecycle, so the start stops them instead of calling the port 'held by
    another program' (U2 D2). A server of any other program is never touched."""
    if ch.get("engine") == "unsloth" or not ch.get("port"):
        return []
    _, others = holders(root, ch)
    out = []
    for p in others:
        av = proc.argv(p) or []
        kf = _key_arg(av)
        if turtle_engine_kind(p, av) and kf is not None and kf.name == "engine.key" and kf.parent.name == "turtle" \
                and not _turn_running(kf):
            out.append(p)
    return out


def foreign_holder(root: Path) -> str | None:
    """A sentence when the port of this organism's engine is held by a program that is not its engine (the turtle
    then neither uses nor stops it), else None."""
    ch = choice(root)
    if not ch or ch.get("engine") == "unsloth":      # Unsloth Studio's server is used as it is, never ours
        return None
    ours, others = holders(root, ch)
    if ours:
        return None
    if others or int(ch["port"]) in proc.listening_ports():     # another user's server shows no pid (recheck N2)
        who = f" (pid {others[0]}: {os.path.basename((proc.argv(others[0]) or ['?'])[0])})" if others else ""
        return (f"port {ch['port']} of this organism's model engine is held by another program{who}; it is not used "
                f"and no key is sent to it. Stop that program, or pick another port: "
                f"organism model use {ch['model']} --port <free port>")
    return None


def _signal(p: int, sig: int) -> None:
    """The engine and what it started (the keyed proxy's mlx server): its group when it leads one."""
    try:
        if os.getpgid(p) == p:
            os.killpg(p, sig)
        else:
            os.kill(p, sig)
    except OSError:
        pass


def _stop_pids(pids: list[int], root: Path, ch: dict, by: str = "organism model") -> None:
    if pids:
        note_run(root, stopped_by=by, stopped_at=oc.utc_now())
    for p in pids:
        _signal(p, signal.SIGTERM)
    end = time.time() + 20
    while time.time() < end and holders(root, ch)[0]:
        time.sleep(0.5)
    for p in holders(root, ch)[0]:
        _signal(p, signal.SIGKILL)


def cmd_use(root: Path, mid: str, context: int | None, port: int | None) -> int:
    owner_only("use")
    activate(root, mid, context, port)
    roster_add(root, mid, None, context, front=True)   # the model you choose is the main one (first in the roster)
    print("  the turtle starts it before the next turn on the open pipe; to start it now: organism model start")
    return 0


def activate(root: Path, mid: str, context: int | None = None, port: int | None = None, say=print) -> dict:
    """Make `mid` the model this organism's engine runs (stops the one running now; same port and key). Used by
    `organism model use` and by the turtle when the next step needs another model from the roster."""
    if mid == UNSLOTH_ID:
        return activate_unsloth(root, say=say)
    have = present()
    cat = {c["id"]: c for c in catalog()}
    if mid in have and model_kind(have[mid]) != "chat":
        import found as foundmod
        raise SystemExit(f"model: cannot use {mid}: " + foundmod.USE_WHY.get(model_kind(have[mid]), "not a chat model"))
    if mid in have and have[mid].get("format") == "safetensors":
        why = mlx_cannot_run(Path(have[mid]["path"]))
        if why:
            raise SystemExit(f"model: cannot use {mid}: {why}")
    if (have.get(mid) or cat.get(mid) or {}).get("format") == "lamq":
        li = lamq.info(Path(have[mid]["path"])) if mid in have else None
        res = (li or {}).get("resident_mb") or (cat.get(mid) or {}).get("resident_mb")
        f = lamq.fit(res or 0, proc.memory().get("total_mb") or 0, plat() == "darwin-arm64")
        if not res or not f["ok"] and not os.environ.get("SEEDLING_LAMQ_ANY"):    # (measurement runs only)
            raise SystemExit(f"model: cannot use {mid}: " + (f["why"] or "not a LookAtMyQuant folder this version "
                                                                         "can read"))
    if mid not in have:
        import hub as hubmod
        if mid in cat:
            cmd_get(mid)
            have = present()
        elif hubmod.parse_id(mid):     # 0.1.8-test.4: a quant from a trusted Hugging Face account (core/model/hub.py)
            owner_only("get")
            hubmod.get(sys.modules[__name__], mid)
            have = present()
        else:
            raise SystemExit(f"no model '{mid}' here (organism model list; organism model import <path>)")
    e = have[mid]
    other = None
    if e["format"] == "gguf":
        why = engine_cannot_run(Path(e["path"]), other_ok=True)
        if why:
            raise SystemExit(f"model: cannot use {mid}: {why}")
        other = other_engine(Path(e["path"]))
        if other and other.get("knows"):
            say(f"model: {mid} needs a newer engine than Turtle's (llama.cpp {engine_names()['tag']}); using Unsloth's "
                f"engine on this Mac ({other['version']}, {other['bin']}) as it is (Turtle never changes it)")
        else:
            other = None
    eng = engine_for(e["format"])
    if not other:
        install_engine(eng)
    old = choice(root) or {}
    busy = set(proc.listening_ports())
    if port and port in busy and not (old.get("port") == port and holders(root, old)[0]):
        raise SystemExit(f"port {port} is in use by another program; pick a free one (or leave --port out)")
    if old.get("port"):           # switching model or context: the engine this organism runs now is stopped first
        ours, _ = holders(root, old)
        if ours:
            _stop_pids(ours, root, old)
            print(f"model: stopped the previous engine ({old.get('model')}) on port {old['port']}")
            busy = set(proc.listening_ports())
    if port:
        if port in busy:
            raise SystemExit(f"port {port} is in use by another program; pick a free one (or leave --port out)")
    else:
        port = old.get("port") if old.get("port") and old["port"] not in busy else free_port()
    want = int(e.get("context") or (cat.get(mid) or {}).get("context")
               or (fitmod.native_context(Path(e["path"])) if e.get("format") == "gguf" else None) or fitmod.LAUNCH_CTX)
    # a context you give is used as it is; otherwise the largest that fits this machine (owner 2026-12-17: 8 GB Macs)
    ctx = int(context) if context else fitted_context(e["path"], e["format"], want)
    if not model_probe.key_ok(local_model.getenv(root, KEY_ENV)):
        local_model.setenv(root, KEY_ENV, secrets.token_urlsafe(32))
    base = f"http://127.0.0.1:{port}/v1"
    # the name requests carry: llama-server answers to its alias (-a); for mlx-lm the keyed proxy sets 'default_model'
    api_model = mid if eng == "llama.cpp" else "default_model"
    local_model.write(root, EP, base, api_model, ctx, KEY_ENV,
                      where="the toolkit's own engine (" + eng + ") running " + mid + "; the turtle starts it when a "
                      "turn needs it and keeps it warm (organism model status|stop|use)")
    ch = {"model": mid, "api_model": api_model, "path": e["path"], "format": e["format"], "engine": eng, "port": port,
          "context": ctx, "context_want": want, "context_by": "you" if context else "fit", "set_at": oc.utc_now()}
    if other:
        ch.update(engine_bin=other["bin"], engine_version=other["version"], engine_source=other["source"],
                  engine_sha256=file_sha256(Path(other["bin"])))
    tmp = choice_path(root).with_suffix(".tmp")
    tmp.write_text(json.dumps(ch, indent=1) + "\n")
    os.replace(tmp, choice_path(root))
    turtle_set_start(root, serve_command(root))
    say(f"model: {root.name} now uses {mid} on {eng} at {base} (endpoint '{EP}', the default for the open pipe)")
    return ch


def stop_ours(root: Path) -> list[int]:
    """Stop this organism's engine if it runs (before an image step, or a model switch). The pids stopped."""
    ch = choice(root) or {}
    if not ch.get("port"):
        return []
    ours, _ = holders(root, ch)
    if ours:
        _stop_pids(ours, root, ch, by="the turtle (another model or a picture needed the memory)")
    return ours


# ------------------------------------------------------------------ the roster: models the turtle may use
ROLES = ("general", "coding", "image")
CODING = re.compile(r"(dev|code|coder|coding|build|engineer|test|fix|frontend|backend)", re.I)


def roster_path(root: Path) -> Path:
    return slotmod.state_dir(root) / "roster.json"


def roster(root: Path) -> dict:
    """{models: [{id, role, context?, members?}], max_loaded}. Without a roster file: the model in use, as 'general'."""
    try:
        r = json.loads(roster_path(root).read_text())
        if isinstance(r, dict) and isinstance(r.get("models"), list):
            r.setdefault("max_loaded", 1)
            return r
    except (OSError, ValueError):
        pass
    ch = choice(root)
    return {"models": [{"id": ch["model"], "role": "general"}] if ch else [], "max_loaded": 1}


def save_roster(root: Path, r: dict) -> None:
    r["updated_at"] = oc.utc_now()
    tmp = roster_path(root).with_suffix(".tmp")
    tmp.write_text(json.dumps(r, indent=1) + "\n")
    os.replace(tmp, roster_path(root))


def roster_add(root: Path, mid: str, role: str | None, context: int | None = None, front: bool = False) -> dict:
    """Add (or update) a roster entry. front=True (organism model use): it becomes the main model, the first one
    pick_for gives members without a more specific choice (review M2: 'use' must not be undone by the roster)."""
    r = roster(root)
    e = next((m for m in r["models"] if m.get("id") == mid), None)
    if e is None:
        e = {"id": mid, "role": role or "general"}
        r["models"].append(e)
    elif role:
        e["role"] = role
    if front:        # its role stays (review N-M2): a coding model you use stays the coding model
        r["models"] = [e] + [m for m in r["models"] if m is not e]
    if context:
        e["context"] = int(context)
    save_roster(root, r)
    return r


def mem_need_mb(path: str | None, context: int | None) -> int | None:
    """Memory a text model needs loaded: its weights, the KV cache (q8_0, from the GGUF header when it tells) and the
    engine's buffers (found.need_mb)."""
    try:
        p = Path(path or "")
        if p.is_file():
            size = sum(x.stat().st_size for x in fitmod.split_parts(p) if x.is_file())    # all parts of a split
        else:
            size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    except OSError:
        return None
    return fitmod.need_mb(size / 1048576, fitmod.kv_mb_per_1k(p) if p.is_file() else None, context or 32768)


def text_models(root: Path) -> list[dict]:
    return [m for m in roster(root)["models"] if m.get("role") != "image"]


def pick_for(root: Path, member: str, mtext: str = "") -> str | None:
    """The roster model a member's next step runs on, or None when there is nothing to choose (0-1 text models).
    A model the owner named for the member wins; then 'coding' models for members whose name or role is about
    building or fixing; then the first 'general' model; then the first one."""
    have = present()
    ms = [m for m in text_models(root) if m.get("id") in have        # models this machine can run (review m2)
          and (have[m["id"]].get("format") == "gguf" or plat() == "darwin-arm64")
          and model_kind(have[m["id"]]) == "chat"]                    # never a draft head or embedding model (C4)
    if len(ms) <= 1:
        return None
    for m in ms:
        if member in (m.get("members") or []):
            return m["id"]
    if CODING.search(f"{member} {mtext}"):
        for m in ms:
            if m.get("role") == "coding":
                return m["id"]
    for m in ms:
        if m.get("role") == "general":
            return m["id"]
    return ms[0]["id"]


def cmd_roster(root: Path, a: list[str], context: int | None, as_json: bool) -> int:
    """organism model roster [add <id> [general|coding|image] | remove <id> | role <id> <role> | for <id> <member>...
    | max-loaded N]"""
    if a:
        owner_only("roster " + a[0])
    r = roster(root)
    if a[:1] == ["add"] and len(a) in (2, 3):
        role = a[2] if len(a) == 3 else None
        if role and role not in ROLES:
            raise SystemExit(f"role must be one of {', '.join(ROLES)}")
        if role == "image":
            import image as imagemod
            if not imagemod.known(a[1]):
                raise SystemExit(f"no image model '{a[1]}' (organism image models)")
        elif a[1] not in present():
            raise SystemExit(f"no model '{a[1]}' on this machine (organism model list; get or import it first)")
        roster_add(root, a[1], role, context)
    elif a[:1] == ["remove"] and len(a) == 2:
        r["models"] = [m for m in r["models"] if m.get("id") != a[1]]
        save_roster(root, r)
    elif a[:1] == ["role"] and len(a) == 3:
        if a[2] not in ROLES:
            raise SystemExit(f"role must be one of {', '.join(ROLES)}")
        roster_add(root, a[1], a[2])
    elif a[:1] == ["for"] and len(a) >= 2:
        e = next((m for m in r["models"] if m.get("id") == a[1]), None)
        if not e:
            raise SystemExit(f"'{a[1]}' is not in the roster (organism model roster add {a[1]})")
        e["members"] = a[2:]
        save_roster(root, r)
    elif a[:1] == ["max-loaded"] and len(a) == 2 and a[1].isdigit() and int(a[1]) >= 1:
        r["max_loaded"] = int(a[1])
        save_roster(root, r)
    elif a:
        raise SystemExit("usage: organism model roster [add <id> [general|coding|image] | remove <id> | role <id> "
                         "<role> | for <id> [member ...] | max-loaded N]")
    r = roster(root)
    have = present()
    ch = choice(root) or {}
    loaded = ch.get("model") if ch.get("port") and holders(root, ch)[0] else None
    rows = []
    for m in r["models"]:
        e = have.get(m["id"]) or {}
        rows.append(dict(m, present=bool(e) or m.get("role") == "image", path=e.get("path"),
                         mem_mb=mem_need_mb(e.get("path"), m.get("context") or e.get("context"))
                         if m.get("role") != "image" else None, loaded=m["id"] == loaded,
                         engine=engine_label(Path(e["path"])) if e.get("format") == "gguf" and e.get("path") else ""))
    mem = proc.memory()
    out = {"models": rows, "max_loaded": r["max_loaded"], "loaded": loaded,
           "memory": {k: mem.get(k) for k in ("total_mb", "available_mb")},
           "swaps": _swap_stats(root)}
    if as_json:
        print(json.dumps(out, indent=1))
        return 0
    if not rows:
        print("model: no models in the roster yet (organism model roster add <id> [general|coding|image])")
    for m in rows:
        print(f"  {m['id']:<28} {m.get('role', 'general'):<8}"
              + (f" ~{m['mem_mb'] / 1024:.1f} GB" if m.get("mem_mb") else "")
              + (" loaded" if m["loaded"] else "") + ("" if m["present"] else " (file missing)")
              + (f" for {', '.join(m['members'])}" if m.get("members") else ""))
    print(f"  at most {r['max_loaded']} loaded at once (only one engine runs; the turtle switches between steps)")
    sw = out["swaps"]
    if sw.get("n"):
        print(f"  switches measured: {sw['n']}, median {sw['median_sec']} s")
    return 0


def _swap_stats(root: Path) -> dict:
    try:
        st = json.loads((slotmod.state_dir(root) / "stats.json").read_text())
    except (OSError, ValueError):
        return {}
    xs = sorted(float(x.get("seconds") or 0) for x in st.get("model_swaps") or [] if isinstance(x, dict))
    return {"n": len(xs), "median_sec": round(xs[len(xs) // 2], 1) if xs else None}


def _key_file(root: Path) -> Path:
    k = local_model.getenv(root, KEY_ENV)
    if not model_probe.key_ok(k):
        raise SystemExit(f"{KEY_ENV} is missing from .env: organism model use <id> sets it")
    f = slotmod.state_dir(root) / "engine.key"
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(k + "\n")
    os.chmod(f, 0o600)
    return f


def choice_bin(ch: dict) -> Path:
    """The llama-server this choice runs: Turtle's pinned one, or the Unsloth binary recorded when the model was chosen
    (run only while its sha256 is the one recorded then: a changed or missing file is named, never run)."""
    if not ch.get("engine_bin"):
        return engine_bin(ch["engine"])
    if ch.get("path") and Path(ch["path"]).exists():
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import found as foundmod
        if not _unknown_to(foundmod.gguf_info(Path(ch["path"])), engine_names()):
            return engine_bin(ch["engine"])      # Turtle's own engine knows this model now (after a Turtle update)
    b = Path(ch["engine_bin"])
    if not b.is_file():
        raise SystemExit(f"model: {ch.get('model')} runs on Unsloth's engine, which is no longer at {b} (Unsloth "
                         f"moved or removed it): organism model use {ch.get('model')} looks for it again")
    if ch.get("engine_sha256") and file_sha256(b) != ch["engine_sha256"]:
        raise SystemExit(f"model: Unsloth's engine at {b} changed since you chose it for {ch.get('model')} (Unsloth "
                         f"updated it); organism model use {ch.get('model')} accepts the new one")
    return b


def projector_for(ch: dict) -> Path | None:
    """The vision projector (mmproj .gguf) made for this model, sitting next to the model file: with it llama.cpp lets
    the model see pictures (the design check of apps Turtle builds asks it about screenshots:
    core/runtime/app_review.py look). Only one that belongs to this model: it is a vision projector, its output size
    equals the model's embedding size (llama.cpp refuses others) and it names the same model (general.basename or the
    base model's name). A projector of another model in a shared folder is ignored, so the model starts as before.
    SEEDLING_VISION=0 turns this off. Prefers F16, then BF16, then the rest."""
    if os.environ.get("SEEDLING_VISION", "1") == "0" or not ch.get("path"):
        return None
    try:
        mp = Path(ch["path"])
        d = mp.parent
        found = [f for f in d.iterdir() if "mmproj" in f.name.lower() and f.name.lower().endswith(".gguf")
                 and f.is_file()]
    except OSError:
        return None
    if not found:
        return None
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import found as foundmod
    mi = foundmod.gguf_info(mp) or {}
    mkv = mi.get("kv") or {}
    emb = mkv.get(f"{mi.get('arch')}.embedding_length")

    def names(kv: dict) -> set:
        return {" ".join(str(kv.get(k) or "").lower().replace("-", " ").split())
                for k in ("general.basename", "general.base_model.0.name")} - {""}

    def fits(f: Path) -> bool:
        pi = foundmod.gguf_info(f) or {}
        kv = pi.get("kv") or {}
        if (pi.get("arch") or "").lower() != "clip" or not kv.get("clip.has_vision_encoder"):
            return False
        return bool(emb) and kv.get("clip.vision.projection_dim") == emb and bool(names(kv) & names(mkv))
    rank = {"f16": 0, "bf16": 1}
    found.sort(key=lambda f: (next((v for k, v in rank.items() if f"-{k}." in f.name.lower()), 2), f.name))
    return next((f for f in found if fits(f)), None)


def serve_argv(root: Path, ch: dict) -> list[str]:
    eng = ch["engine"]
    kf = _key_file(root)
    extra = shlex.split(os.environ.get("SEEDLING_ENGINE_ARGS", ""))
    if eng == "unsloth":
        raise SystemExit(f"model: {ch.get('model')} is Unsloth Studio's server; Turtle does not start it (start the "
                         "model in Unsloth Studio)")
    if eng == "llama.cpp":
        b = choice_bin(ch)
        # how llama.cpp loads big models (engine fit 2): with --fit it puts as many layers / experts on the GPU as fit
        # and leaves the rest mapped from the file; a fixed -ngl 99 makes --fit give up ("n_gpu_layers already set by
        # user", common/fit.cpp b13171), so a model a little bigger than GPU memory failed. Engines without --fit
        # (older builds) keep -ngl 99.
        place = ["--fit", "on"] if engine_has_fit(b) else ["-ngl", "99"]
        # one request slot on every machine (the turtle sends one request at a time; 0.1.8: bigger Macs ran 4) and a
        # bounded prompt cache (llama-server keeps up to 8 GB by default: bench v4 engines grew +7.6 GB), only from
        # memory left after the model at its context (found.prompt_cache_mb; measurement there). Small Macs (owner 2026-12-17, 8 GB froze): also smaller
        # batches. Measured 2026-12-17 (4B at 16k, llama.cpp b13171, CPU box): peak 4165-4343 MB -> 3714 MB.
        ram = proc.memory().get("total_mb") or 0
        ncm = _cpu_moe_for(ch, ram)
        if ncm and not _binary_knows(Path(b).parent, ["--n-cpu-moe"]):
            raise SystemExit(f"model: {ch.get('model')} needs part of its experts on the CPU at "
                             f"{int(ch.get('context') or 0) // 1024}K of context and this engine ({b}) cannot do that; "
                             "choose a smaller version of the model or a smaller context")
        if ncm:
            # 0.1.8-test.4 (owner: Unsloth Studio ran the 35B-A3B at ~200K on 32 GB, Turtle at ~14K): on Apple silicon
            # the experts of the first N layers stay in the mapped file on the CPU so the context fits under Metal's
            # wired line (found.moe_plan). Placement is set here, not by --fit (it would re-decide it, and 0.1.7's crash
            # came from a model placed whole on the GPU)
            place = ["-ngl", "999", "--n-cpu-moe", str(ncm)] + (["--fit", "off"] if engine_has_fit(b) else [])
        place += ["-np", "1"]
        if _binary_knows(Path(b).parent, ["--cache-ram"]):
            place += ["--cache-ram", str(_prompt_cache_for(ch, ram))]
        if ram and ram <= fitmod.SMALL_MAC_MB:
            place += ["-ub", "256", "-b", "1024"]
        return [str(b), "-m", ch["path"], "--host", "127.0.0.1", "--port", str(ch["port"]),
                "-c", str(ch["context"])] + place + ["--jinja", "-a", ch["model"], "--no-webui",
                "-ctk", "q8_0", "-ctv", "q8_0", "--api-key-file", str(kf)] + (
                    ["--mmproj", str(projector_for(ch))] if projector_for(ch) else []) + extra
    # mlx_lm.server has no key: the toolkit's keyed proxy owns the public port and starts it on a private one
    up = free_port(int(ch["port"]) + 1000)
    py = str(engine_bin(eng))
    if eng == "lamq":            # lamq serve (loopback, no key of its own) behind the same keyed proxy
        return [py, str(KIT / "core" / "model" / "keyed_proxy.py"), "--listen", str(ch["port"]), "--key-file", str(kf),
                "--upstream-port", str(up), "--", py] + lamq.serve_args(
                    ch["path"], up, ch["context"],
                    small=0 < (proc.memory().get("total_mb") or 0) <= fitmod.SMALL_MAC_MB) + extra
    return [py, str(KIT / "core" / "model" / "keyed_proxy.py"), "--listen", str(ch["port"]), "--key-file", str(kf),
            "--upstream-port", str(up), "--", py, "-m", "mlx_lm.server", "--model", ch["path"], "--host", "127.0.0.1",
            "--port", str(up), "--allowed-origins", "http://127.0.0.1:1"] + extra


def _projector_mb(ch: dict) -> float:
    """MB of the vision projector started next to this choice (--mmproj), 0 when none."""
    try:
        pj = projector_for(ch) if ch.get("format", "gguf") == "gguf" else None
        return pj.stat().st_size / (1 << 20) if pj else 0.0
    except (OSError, KeyError, TypeError):
        return 0.0


def _cpu_moe_for(ch: dict, ram: int, apple: bool | None = None) -> int:
    """--n-cpu-moe for this choice on this machine: Apple silicon and a mixture-of-experts GGUF only (found.moe_at at
    the choice's context, which metal_guard has already checked); 0 when everything fits on the GPU, for dense models,
    other machines and unreadable headers."""
    apple = fitmod.APPLE_SILICON if apple is None else apple
    if not apple or not ram or ch.get("format", "gguf") != "gguf":
        return 0
    p = Path(ch.get("path") or "")
    try:
        size = fitmod.charged_bytes(p) + int(_projector_mb(ch) * (1 << 20))
        m = fitmod.moe_split(p) if p.is_file() else None
    except OSError:
        return 0
    if not m or not size:
        return 0
    pl = fitmod.moe_at(size / (1 << 20), fitmod.kv_mb_per_1k(p), ram, int(ch.get("context") or fitmod.LAUNCH_CTX),
                       m["expert_bytes"] / (1 << 20), [b / (1 << 20) for b in m.get("layer_expert_bytes") or []] or None)
    return int(pl["n_cpu_moe"]) if pl else 0


def _prompt_cache_for(ch: dict, ram: int) -> int:
    """--cache-ram for this choice on this machine (found.prompt_cache_mb); 0 when the model's size cannot be read."""
    p = Path(ch.get("path") or "")
    try:
        w = fitmod.charged_bytes(p) / (1 << 20)
    except OSError:
        return 0
    if not w:
        return 0
    try:                       # a vision projector is loaded next to the model (--mmproj): counted with it
        pj = projector_for(ch)
        w += pj.stat().st_size / (1 << 20) if pj else 0
    except OSError:
        pass
    return fitmod.prompt_cache_mb(w, fitmod.kv_mb_per_1k(p), int(ch.get("context") or fitmod.LAUNCH_CTX), ram)


def engine_has_fit(b: Path) -> bool:
    """Whether this llama-server build has --fit (the option's name is in its common library or the binary; b13171
    ships it in libllama-common, verified 2026-12-14). A hint read from the files, cached by their mtimes."""
    return _binary_knows(Path(b).parent, ["--fit-target"])


def _need_choice(root: Path) -> dict:
    ch = choice(root)
    if not ch:
        raise SystemExit("this organism has no model of its own yet: organism model recommend, then organism model use <id>")
    if ch.get("engine") == "unsloth":
        return ch
    if not Path(ch["path"]).exists():
        raise SystemExit(f"the model file is gone: {ch['path']} (organism model use <id> picks another)")
    if ch.get("engine_bin"):
        choice_bin(ch)            # Unsloth's engine still where it was (else a plain message)
    elif not engine_ok(ch["engine"]):
        install_engine(ch["engine"])
    return ch


def cmd_serve(root: Path) -> int:
    ch = _need_choice(root)
    if ch["port"] in proc.listening_ports():
        raise SystemExit(foreign_holder(root) or f"port {ch['port']} is already in use (organism model status)")
    ch = metal_guard(root, ch)
    a = serve_argv(root, ch)
    env = dict(os.environ)
    if ch["engine"] in ("mlx-lm", "lamq"):
        env.update(lamq.env())
    sys.stdout.flush()
    if WIN:
        # Windows has no exec: os.execve starts a new process and ends this one, so whoever started `model serve` would
        # see it end at once. The engine runs as this process's child instead, in the same group (start_new_session
        # made one: lib/win), so stopping the group ends both; engines are found by the program they run, not this pid
        p = subprocess.Popen(a, env=env, stdin=subprocess.DEVNULL)
        try:
            return p.wait()
        except KeyboardInterrupt:
            p.kill()
            return 130
    os.execve(a[0], a, env)       # the turtle's start command becomes the engine itself (same pid: kept warm, stopped)
    return 1


def metal_guard(root: Path, ch: dict, apple: bool | None = None, ram_mb: int | None = None) -> dict:
    """Before an engine starts on Apple silicon (gate, not advice): a GGUF whose weights + cache + engine would pass
    Metal's working-set limit is started at the largest context that stays under it, or not at all (engine problem
    out_of_memory, choose a smaller model). The owner's 32 GB M1 Max went down loading a 21 GB model (2026-12-21)."""
    apple = (sys.platform == "darwin" and platform.machine() == "arm64") if apple is None else apple
    if not apple or ch.get("engine") == "unsloth":
        return ch
    p = Path(ch.get("path") or "")
    if ch.get("format") in ("lamq", "safetensors") or ch.get("engine") in ("mlx-lm", "lamq"):
        # MLX keeps its buffers wired too. A LookAtMyQuant build says what stays resident (streaming builds keep only
        # part of the model in memory); other MLX folders count in full
        li = lamq.info(p) if p.is_dir() else None
        try:
            size = (float(li["resident_mb"]) + lamq.PROC_MB if li and li.get("resident_mb")
                    else (sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir()
                          else p.stat().st_size) / (1 << 20) + fitmod.SERVER_MB)
        except (OSError, TypeError, ValueError):
            return ch
        ram = ram_mb if ram_mb is not None else (proc.memory().get("total_mb") or 0)
        if ram and size > fitmod.metal_limit_mb(ram):
            line = (f"{ch.get('model')} needs about {int(size) // 1024 + 1} GB and this Mac can "
                    f"safely give a model about {fitmod.metal_limit_mb(ram) // 1024} GB; starting it could stall or "
                    "restart the Mac. Choose a smaller model")
            set_engine_problem(root, model=ch.get("model"), engine=ch.get("engine"), kind="out_of_memory",
                               fix="choose_model", line=line)
            raise SystemExit(f"model: not started: {line}")
        return ch
    if ch.get("format", "gguf") != "gguf":
        return ch
    try:       # 0.1.8-test.4: lookup tables read from disk on demand (Qwen4's n-gram table) are not loaded; a vision
        w = fitmod.charged_bytes(p) / (1 << 20)          # projector started next to the model is (check B1)
        w += _projector_mb(ch)
    except OSError:
        return ch
    ram = ram_mb if ram_mb is not None else (proc.memory().get("total_mb") or 0)
    if not w or not ram:
        return ch
    want = int(ch.get("context") or fitmod.LAUNCH_CTX)
    kv1k = fitmod.kv_mb_per_1k(p)
    m = fitmod.moe_split(p) if p.is_file() else None
    if m:     # 0.1.8-test.4: part of the experts may stay on the CPU, only the rest is wired (found.moe_plan)
        em, lm = m["expert_bytes"] / (1 << 20), [b / (1 << 20) for b in m.get("layer_expert_bytes") or []] or None
        pl = fitmod.moe_at(w, kv1k, ram, want, em, lm) or fitmod.moe_plan(w, kv1k, ram, want, em, lm)
        c = pl["context"] if pl else None
    else:
        c = fitmod.metal_context(w, kv1k, ram, want)
    if c is None:
        need = fitmod.need_mb(w, kv1k, fitmod.MIN_CTX)
        line = (f"{ch.get('model')} needs about {need // 1024 + 1} GB and this Mac can safely give a model about "
                f"{fitmod.metal_limit_mb(ram) // 1024} GB; starting it could stall or restart the Mac. Choose a smaller "
                "model")
        set_engine_problem(root, model=ch.get("model"), engine=ch.get("engine"), kind="out_of_memory",
                           fix="choose_model", line=line)
        raise SystemExit(f"model: not started: {line}")
    if c < want:
        ch = dict(ch, context=c, context_cap=c, context_by="metal limit")
        _write_choice(root, ch)
        print(f"model: {ch.get('model')} starts at {c // 1024}K of context so it stays inside this Mac's GPU memory",
              file=sys.stderr)
    return ch


def _key(root: Path, ch: dict) -> str | None:
    return local_model.getenv(root, KEY_ENV) or None


def engine_pids(root: Path, ch: dict) -> list[int]:
    if ch.get("engine") == "unsloth":
        return []                   # not Turtle's process: never waited on as loading, never stopped
    return holders(root, ch)[0]


# ------------------------------------------------------------------ one engine start, one log (U2 D4)
def engine_log(root: Path) -> Path:
    return root / "logs" / f"model-{EP}.log"


def run_path(root: Path) -> Path:
    return slotmod.state_dir(root) / "engine_run.json"


def engine_run(root: Path) -> dict:
    try:
        j = json.loads(run_path(root).read_text())
        return j if isinstance(j, dict) else {}
    except (OSError, ValueError):
        return {}


def note_run(root: Path, **kw) -> None:
    """Record what was done with the engine last (who started it and when, the turtle's last check and its result):
    what Show Details says Turtle tried."""
    j = engine_run(root)
    j.update(kw)
    try:
        oc.atomic_write(run_path(root), json.dumps(j, indent=1) + "\n")
    except OSError:
        pass


def open_engine_log(root: Path, by: str, ch: dict | None = None):
    """The log for an engine about to start: the previous start's log becomes model-engine.prev.log (an engine still
    running from it keeps writing there), so logs/model-engine.log is always the current engine's own (the owner's
    Show Details showed the run before Start Fresh). The first line says who started it and when."""
    lg = engine_log(root)
    try:
        import organism_events
        organism_events.unlink_dir_links(lg)      # a link a task left at logs/ is removed, never followed
    except (ImportError, OSError):
        pass
    lg.parent.mkdir(parents=True, exist_ok=True)
    try:
        if lg.is_file() and not lg.is_symlink() and lg.stat().st_size > 0:
            os.replace(lg, lg.with_name(f"model-{EP}.prev.log"))
    except OSError:
        pass
    fh = oc.open_append(lg)
    ch = ch or {}
    fh.write(f"turtle: engine start {oc.utc_now()} by {by} (model {ch.get('model')}, port {ch.get('port')})\n")
    fh.flush()
    return fh


def log_tail(root: Path, n: int = 12) -> list[str]:
    """The current engine log's last lines for Show Details: never through a link a task left there, and with the
    secrets the organism knows (.env values) redacted."""
    try:
        fd = os.open(engine_log(root), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as fh:
            fh.seek(max(0, os.fstat(fd).st_size - 65536))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = [x.strip() for x in lines if x.strip()][-n:]
    try:
        import organism_secrets
        out = organism_secrets.redact(root, "\n".join(out)).splitlines()
    except Exception:      # noqa: BLE001  (never show unredacted lines)
        return ["(the engine log could not be shown safely; open logs/model-engine.log)"]
    return [x[:300] for x in out]


WHY_STATES = ("answering", "not_running", "starting", "port_held", "key_refused", "crashed", "out_of_memory",
              "waiting_on_memory", "unsupported_model")


def engine_why(root: Path, probe: bool = True) -> dict | None:
    """Why the organism's own engine is or is not answering, in plain words: {state, text[, pct, pid, holder, line]}.
    state: answering | not_running | starting | port_held | key_refused | crashed | out_of_memory |
    waiting_on_memory | unsupported_model. None when the organism has no engine of its own (or uses Unsloth's server).
    """
    ch = choice(root)
    if not ch or ch.get("engine") == "unsloth" or not ch.get("port"):
        return None
    port = int(ch["port"])
    ours, others = holders(root, ch)
    c1 = engine_problem(root)
    if ours:
        out = {"pid": ours[0]}
        try:
            import model_live
            ls = model_live.load_status(root) or {}
        except Exception:      # noqa: BLE001
            ls = {}
        st = model_probe.models(f"http://127.0.0.1:{port}/v1", _key(root, ch))[0] if probe else 0
        if st in (401, 403):
            return {**out, "state": "key_refused",
                    "text": "the model engine is running but refuses Turtle's key (Restart the Model fixes it)"}
        if st == 200 and not c1:
            return {**out, "state": "answering", "text": "the model is loaded and answering"}
        if c1 and c1.get("kind") in ("unsupported_model", "out_of_memory", "load_failed"):
            return {**out, "state": "out_of_memory" if c1["kind"] == "out_of_memory" else "unsupported_model"
                    if c1["kind"] == "unsupported_model" else "crashed", "line": c1.get("line"),
                    "text": f"the model engine could not run the model: {c1.get('line')}"}
        pct = ls.get("pct")
        return {**out, "state": "starting", "pct": pct,
                "text": "the model is loading into memory" + (f" ({pct}%)" if pct else "")
                        + (f", {ls['detail']}" if ls.get("detail") else "")}
    if others or port in proc.listening_ports():
        who = None
        if others:
            av = proc.argv(others[0]) or []
            kind = turtle_engine_kind(others[0], av)
            kf = _key_arg(av)
            if kind and kf is not None:
                who = (f"pid {others[0]}: another copy of Turtle's model engine, started for "
                       f"{'this organism under an earlier setup' if kf.parent.parent.name == slotmod.org_id(root) else 'another Turtle folder'}")
            else:
                who = f"pid {others[0]}: {os.path.basename((av or ['?'])[0])}"
        return {"state": "port_held", "holder": who,
                "text": f"port {port}, where Turtle runs this model, is used by another program"
                        + (f" ({who})" if who else " (of another user of this Mac)")
                        + "; Restart the Model stops it if it is Turtle's own, else choose another model"}
    if c1 and c1.get("kind") == "out_of_memory":
        return {"state": "out_of_memory", "line": c1.get("line"),
                "text": f"the model engine ran out of memory: {c1.get('line')}"}
    if c1 and c1.get("kind") == "unsupported_model":
        return {"state": "unsupported_model", "line": c1.get("line"),
                "text": f"the model engine cannot run this model: {c1.get('line')}"}
    run = engine_run(root)
    mem = proc.memory()
    if run.get("released_for_memory_at") and mem.get("pressure") in ("warn", "critical"):
        return {"state": "waiting_on_memory",
                "text": "Turtle stopped the model to give memory back (" + ("Windows reported low memory"
                        if sys.platform == "win32" else f"macOS memory pressure {mem.get('pressure')}") + "); "
                        "it starts again when memory is free"}
    # a crash only with the engine's own error line from this start (its log is rotated per start); an engine that
    # ended without one (a restart of the Mac, quit in Activity Monitor, stopped for another folder) is not running
    line = engine_error_line(engine_log(root)) or (c1 or {}).get("line")
    same_boot = not run.get("boot_id") or run.get("boot_id") == proc.boot_id()
    if line and same_boot:
        line = _redact_line(root, line)
        kind = classify(line)
        return {"state": "out_of_memory" if kind == "out_of_memory" else "crashed", "line": line,
                "text": ("the model engine ran out of memory: " if kind == "out_of_memory"
                         else "the model engine stopped; its last error: ") + line}
    return {"state": "not_running", "text": "the model engine is not running (Turtle starts it before the next task)"}


def _redact_line(root: Path, line: str) -> str:
    try:
        import organism_secrets
        return organism_secrets.redact(root, line)
    except Exception:      # noqa: BLE001
        return "(the engine's error line could not be shown safely)"


# ------------------------------------------------------------------ C1: the engine's problem, in its own words
# <turtle private state>/engine_problem.json {at, model, engine, line, kind, fix}; written when the engine cannot
# serve the model (readiness failed), removed when it next answers a real completion. The turtle (C3) and the app read
# it: a turn failing while it exists is the model's problem, not a crash of the member.
KINDS = ("unsupported_model", "load_failed", "out_of_memory", "not_ready")
FIXES = ("choose_model", "use_unsloth", "free_memory")
UNSUPPORTED_RE = re.compile(r"(not supported|unknown model architecture|unknown pre-tokenizer|does not know)", re.I)
OOM_RE = re.compile(r"(out of memory|failed to allocate|insufficient memory|outofmemory|cannot allocate|"
                    r"unable to allocate)", re.I)


def problem_path(root: Path) -> Path:
    return slotmod.state_dir(root) / "engine_problem.json"


def engine_problem(root: Path) -> dict | None:
    try:
        j = json.loads(problem_path(root).read_text())
        return j if isinstance(j, dict) and j.get("line") is not None else None
    except (OSError, ValueError):
        return None


def set_engine_problem(root: Path, *, model: str | None = None, engine: str | None = None, line: str = "",
                       kind: str | None = None, fix: str | None = None) -> dict:
    """Record the engine's problem (C1). kind/fix are worked out from the line when not given."""
    line = " ".join(str(line or "").split())[:300]
    kind = kind if kind in KINDS else classify(line)
    if fix not in FIXES:
        fix = "free_memory" if kind == "out_of_memory" else (
            "use_unsloth" if kind == "unsupported_model" and unsloth_servers(reachable=True) else "choose_model")
    if engine not in ("llama.cpp", "mlx-lm", "lamq", "unsloth"):
        engine = "llama.cpp"
    j = {"at": oc.utc_now(), "model": model, "engine": engine, "line": line, "kind": kind, "fix": fix}
    oc.atomic_write(problem_path(root), json.dumps(j, indent=1) + "\n")
    return j


def clear_engine_problem(root: Path) -> None:
    try:
        problem_path(root).unlink()
    except OSError:
        pass


def classify(line: str) -> str:
    if OOM_RE.search(line or ""):
        return "out_of_memory"
    if UNSUPPORTED_RE.search(line or ""):
        return "unsupported_model"
    return "load_failed" if line else "not_ready"


MLX_TYPE_RE = re.compile(r"Model type (\S+?)\.? not supported", re.I)


def engine_error_line(log: Path, n: int = 120) -> str | None:
    """The engine's own error line from its last start in the log (C1 'line'): an unsupported model type or
    architecture first, then the first fatal line; None when that start shows none."""
    try:
        with open(log, "rb") as fh:
            fh.seek(max(0, os.path.getsize(log) - 131072))
            lines = [x.strip() for x in fh.read().decode("utf-8", "replace").splitlines() if x.strip()][-n:]
    except OSError:
        return None
    starts = [i for i, ln in enumerate(lines) if START.search(ln)]
    lines = lines[starts[-1]:] if starts else lines
    for rx in (MLX_TYPE_RE, ARCH_RE, PRE_RE):
        for ln in lines:
            if rx.search(ln):
                return ln[:300]
    hits = [ln for ln in lines if FATAL.search(ln)]
    return hits[0][:300] if hits else None


def probe_completion(base: str, key: str | None, model: str | None, timeout: float = 120.0) -> tuple[int, str | None]:
    """One real 1-token completion (C2): (200, None) when the model answered; else (HTTP status or 0, the server's
    own message). A server whose /v1/models answers but whose model never loaded fails here (mlx: 404 'generation
    thread died'; llama.cpp: 503 while loading)."""
    body = {"model": model or "default_model", "max_tokens": 1, "temperature": 0, "stream": False,
            "messages": [{"role": "user", "content": "Say OK."}]}
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(), method="POST",
                                 headers={**model_probe.headers(key, ua=UA), "Content-Type": "application/json"})
    try:
        with model_probe.urlopen(req, timeout=timeout) as r:
            raw = r.read(1_000_000)
        try:
            j = json.loads(raw)
        except ValueError:
            return 502, "the model server answered with something that is not JSON"
        if isinstance(j, dict) and isinstance(j.get("choices"), list) and j["choices"]:
            return 200, None
        return 502, _msg(j) or "the model server answered without a completion"
    except urllib.error.HTTPError as e:
        try:
            raw = e.read(20_000)
        except Exception:      # noqa: BLE001
            raw = b""
        try:
            m = _msg(json.loads(raw))
        except ValueError:
            m = raw.decode("utf-8", "replace").strip()
        return e.code, (m or f"HTTP {e.code}")[:300]
    except Exception as e:      # noqa: BLE001  (refused, reset, timeout)
        return 0, f"no answer ({type(e).__name__})"


def _msg(j) -> str | None:
    if isinstance(j, dict):
        e = j.get("error")
        if isinstance(e, dict):
            return str(e.get("message") or e.get("type") or "")[:300] or None
        if isinstance(e, str):
            return e[:300]
        if j.get("detail") or j.get("message"):
            return str(j.get("detail") or j.get("message"))[:300]
    return None


def endpoint_of(root: Path, ch: dict) -> tuple[str, str | None, str]:
    """(base URL, key, model name requests carry) of the organism's engine choice."""
    if ch.get("engine") == "unsloth":
        return ch["base_url"], unsloth_key(ch), ch.get("api_model") or ch["model"]
    return f"http://127.0.0.1:{ch['port']}/v1", _key(root, ch), ch.get("api_model") or ch["model"]


def check_ready(root: Path, timeout: float = 120.0, poll: float = 2.0, started=None, tick=None) -> dict | None:
    """C2: the organism's engine is ready only when a real 1-token completion succeeded. Waits while it is loading
    (503, nothing listening yet) up to timeout. None = ready (and C1 cleared); else the C1 problem it wrote.
    started: the Popen of a start command just launched (its exit ends the wait). For the turtle's ensure_model."""
    ch = choice(root)
    if not ch:
        return None
    eng = ch.get("engine") or "llama.cpp"
    if eng == "unsloth":
        ch = refresh_unsloth(root, ch) or ch
    base, key, api = endpoint_of(root, ch)
    log = root / "logs" / f"model-{EP}.log"
    end = time.time() + timeout
    st, msg = 0, None
    while True:
        if tick:
            tick()
        st, msg = probe_completion(base, key, api, timeout=max(5.0, min(120.0, end - time.time())))
        if st == 200:
            clear_engine_problem(root)
            return None
        if st in (401, 403):
            return set_engine_problem(root, model=ch.get("model"), engine=eng, kind="not_ready", fix="choose_model",
                                      line=f"the model server refused the key ({msg})")
        loading = st in (0, 503)
        if loading and eng == "unsloth" and not unsloth_servers(reachable=False):
            return set_engine_problem(root, model=ch.get("model"), engine=eng, kind="not_ready", fix="choose_model",
                                      line="Unsloth Studio's model server is not running (start the model in Unsloth "
                                           "Studio, or choose another model)")
        gone = loading and eng != "unsloth" and (
            (started is not None and started.poll() is not None) or (started is None and not engine_pids(root, ch)))
        if not loading or gone or time.time() >= end:
            line = (engine_error_line(log) if eng != "unsloth" else None) or (
                msg if not loading else None)
            if gone and not line:
                line = "the model engine stopped while loading"
            if not line:
                return set_engine_problem(root, model=ch.get("model"), engine=eng, kind="not_ready",
                                          line=f"the model did not answer within {timeout:.0f} s ({msg})")
            return set_engine_problem(root, model=ch.get("model"), engine=eng, line=line)
        time.sleep(poll)


def stale_engine(root: Path, ch: dict) -> list[int]:
    """This organism's engine processes that run another build than the one the choice runs now (an engine started
    by an older Turtle and kept warm across an app update: the owner's Mac ran b12815 after b13171 was pinned). The
    caller stops them so the next start runs the pinned build."""
    if ch.get("engine") != "llama.cpp":
        return []
    try:
        want = os.path.realpath(choice_bin(ch))
    except SystemExit:
        return []
    out = []
    for p in holders(root, ch)[0]:
        exe = proc.exe(p) or ""
        exe = exe[:-len(" (deleted)")] if exe.endswith(" (deleted)") else exe
        if os.environ.get("SEEDLING_TEST_ENGINE_INTERPRETER"):          # tests: the engine is a script under Python
            av = proc.argv(p) or []
            exe = av[1] if len(av) > 1 else exe
        if exe and os.path.realpath(exe) != want:
            out.append(p)
    return out


def cmd_start(root: Path, timeout: float) -> int:
    ch = _need_choice(root)
    if ch.get("engine") == "unsloth":
        prob = check_ready(root, timeout=min(timeout, 60))
        if prob:
            print(f"model: {prob['line']}", file=sys.stderr)
            return 1
        print(f"model: {ch['model']} answers at {ch['base_url']} (Unsloth Studio's server)")
        return 0
    ch = restart_if_refit(root, ch)
    base = f"http://127.0.0.1:{ch['port']}/v1"
    lo = leftovers_on_port(root, ch)
    if lo:
        left = end_engines(lo)
        print(f"model: stopped a leftover copy of Turtle's engine on port {ch['port']} (pid {', '.join(map(str, lo))})"
              + (f"; still running: {left}" if left else ""))
    fh = foreign_holder(root)
    if fh:
        print("model: " + fh, file=sys.stderr)
        return 1
    old = stale_engine(root, ch)
    if old:
        _stop_pids(old, root, ch)
        print(f"model: stopped an engine of another build (pid {', '.join(map(str, old))}); starting the current one")
    stop_duplicates(root, ch)
    loading = bool(engine_pids(root, ch))
    if loading and model_probe.models(base, _key(root, ch))[0] == 200 and not check_ready(root, timeout=30):
        print(f"model: {ch['model']} already answers at {base}")
        return 0
    (root / "logs").mkdir(exist_ok=True)
    t0 = time.time()
    sp = None
    if loading:                    # still loading (recheck N7): wait for it, do not start a second one
        print(f"model: {ch['model']} is loading; waiting ...", flush=True)
    else:
        with open_engine_log(root, "organism model start", ch) as lf:
            # Windows: the organism command itself (no bash needed to start a Python program; lib/launch.py)
            sp = subprocess.Popen([*launch.organism(KIT), "model", "serve", "--org", str(root)] if WIN else
                                  ["bash", "-c", serve_command(root)], cwd=str(root), stdout=lf,
                                  stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        note_run(root, pid=sp.pid, started_at=oc.utc_now(), by="organism model start", model=ch.get("model"),
                 port=ch.get("port"), log=str(engine_log(root)), stopped_by=None, released_for_memory_at=None,
                 boot_id=proc.boot_id())
        print(f"model: starting {ch['model']} on {ch['engine']} (log: logs/model-{EP}.log) ...", flush=True)
    prob = check_ready(root, timeout=timeout, started=sp)
    if prob is None:
        print(f"model: {ch['model']} answers at {base} ({time.time() - t0:.0f} s; a real completion succeeded)")
        return 0
    lg = root / "logs" / f"model-{EP}.log"
    try:
        tail = lg.read_text(errors="replace").splitlines()[-8:]
    except OSError:
        tail = []
    why = load_failure(lg)
    print(f"model: {ch['model']} is not ready: {prob['line']}" + (f"\n  ({why})" if why and why != prob["line"] else "")
          + "\nlast log lines:\n  " + "\n  ".join(tail), file=sys.stderr)
    return 1


def cmd_ready(root: Path, timeout: float, as_json: bool) -> int:
    prob = check_ready(root, timeout=timeout)
    if as_json:
        print(json.dumps({"ready": prob is None, "engine_problem": prob}))
    else:
        print("model: ready (a real completion succeeded)" if prob is None else f"model: not ready: {prob['line']}")
    return 0 if prob is None else 1


def cmd_problem(root: Path, a: list[str], as_json: bool) -> int:
    if a[:1] == ["clear"]:
        owner_only("problem clear")
        clear_engine_problem(root)
        print("model: engine problem cleared")
        return 0
    p = engine_problem(root)
    if as_json:
        print(json.dumps(p))
    else:
        print("model: no engine problem" if not p else f"model: {p['engine']} ({p['model']}): {p['line']} "
              f"[{p['kind']}; fix: {p['fix']}]")
    return 0


# ------------------------------------------------------------------ C5: Unsloth Studio's own running server
# Unsloth Studio starts its llama.cpp build (~/.unsloth/llama.cpp/build/bin/llama-server) as an OpenAI-compatible
# server on a port of its choosing, keyed by a file under ~/.unsloth/studio/auth/. When the owner already runs a model
# there, Turtle can use that server as it is: engine 'unsloth', nothing started, stopped or changed by Turtle. Found
# from the process list (its command line names port, alias, model and key file); its key is read from that file at
# each use (never copied into the organism's files).
UNSLOTH_ID = "unsloth"


def unsloth_servers(reachable: bool = True) -> list[dict]:
    """[{pid, port, base_url, alias, model_path, key_file, context}] for Unsloth's llama-servers running on this Mac
    (reachable=True: only those that answer /v1/models with their key)."""
    home = os.path.realpath(Path.home() / ".unsloth")
    auth = os.path.join(home, "studio", "auth")
    out = []
    try:
        pids = proc.pids()
    except Exception:      # noqa: BLE001
        return out
    for pid in pids:
        av = proc.argv(pid) or []
        if not av:
            continue
        b = av[0]
        if os.environ.get("SEEDLING_TEST_ENGINE_INTERPRETER") and len(av) > 1 and av[1].endswith("llama-server"):
            b, av = av[1], av[1:]               # tests: the stand-in server is a script run by Python
        if os.path.basename(b) != "llama-server" or not os.path.realpath(b).startswith(home + os.sep):
            continue

        def opt(*names):
            for n in names:
                if n in av and av.index(n) + 1 < len(av):
                    return av[av.index(n) + 1]
            return None
        port, kf = opt("--port"), opt("--api-key-file")
        if not (port and port.isdigit()):
            continue
        if kf and not os.path.realpath(kf).startswith(auth + os.sep):
            continue                            # a key file outside Unsloth's auth folder: not Unsloth Studio's
        host = opt("--host") or "127.0.0.1"
        if host in ("0.0.0.0", "::", "localhost"):
            host = "127.0.0.1"
        r = {"pid": pid, "port": int(port), "base_url": f"http://{host}:{port}/v1", "alias": opt("-a", "--alias"),
             "model_path": opt("-m", "--model"), "key_file": kf, "context": int(opt("-c", "--ctx-size") or 0) or None}
        if not model_probe.is_local(r["base_url"]):
            continue
        if reachable and model_probe.models(r["base_url"], _read_key(kf))[0] != 200:
            continue
        out.append(r)
    return out


def _read_key(kf: str | None) -> str | None:
    if not kf:
        return None
    try:
        k = Path(kf).read_text().strip()
        return k or None
    except OSError:
        return None


def unsloth_key(ch: dict) -> str | None:
    return _read_key(ch.get("key_file"))


def refresh_unsloth(root: Path, ch: dict) -> dict | None:
    """Unsloth Studio picks a new port and key file each time it starts a model: follow the running server that
    serves the same model (or the only one), update the choice and the organism's endpoint. None when none runs."""
    sv = unsloth_servers(reachable=True)
    if not sv:
        return None
    s = next((x for x in sv if x["alias"] == ch.get("api_model") or x["model_path"] == ch.get("path")), None) or (
        sv[0] if len(sv) == 1 else None)
    if not s:
        return None
    if s["base_url"] == ch.get("base_url") and s["key_file"] == ch.get("key_file"):
        return ch
    return _write_unsloth_choice(root, s)


def _write_unsloth_choice(root: Path, s: dict) -> dict:
    ctx = int(s.get("context") or 32768)
    api = s.get("alias") or Path(s.get("model_path") or "model").stem
    # the session (OpenCode) and the turtle read an endpoint's key from the organism's .env, as for Turtle's own
    # engine (ORGANISM_ENGINE_KEY): Unsloth's current key goes there, refreshed when Unsloth starts with a new one
    k = _read_key(s.get("key_file"))
    if k and model_probe.key_ok(k) and local_model.getenv(root, UNSLOTH_KEY_ENV) != k:
        local_model.setenv(root, UNSLOTH_KEY_ENV, k)
    local_model.write(root, EP, s["base_url"], api, ctx, UNSLOTH_KEY_ENV,
                      where="Unsloth Studio's own model server on this Mac (" + api + "); Turtle does not start or "
                      "stop it (organism model unsloth)")
    ch = {"model": UNSLOTH_ID, "api_model": api, "path": s.get("model_path") or "", "format": "gguf",
          "engine": "unsloth", "port": s["port"], "base_url": s["base_url"], "key_file": s.get("key_file"),
          "context": ctx, "set_at": oc.utc_now()}
    oc.atomic_write(choice_path(root), json.dumps(ch, indent=1) + "\n")
    return ch


UNSLOTH_KEY_ENV = "ORGANISM_UNSLOTH_KEY"


def activate_unsloth(root: Path, say=print) -> dict:
    sv = unsloth_servers(reachable=True)
    if not sv:
        raise SystemExit("model: Unsloth Studio's model server is not running on this Mac (load a model in Unsloth "
                         "Studio first; organism model unsloth shows what is found)")
    stop_ours(root)                 # one model at a time: Turtle's own engine gives its memory back
    ch = _write_unsloth_choice(root, sv[0])
    turtle_set_start(root, None)    # nothing for the turtle to start
    say(f"model: {root.name} now uses Unsloth Studio's server ({ch['api_model']}) at {ch['base_url']}; Turtle does "
        "not start, stop or change it")
    return ch


def cmd_unsloth(as_json: bool) -> int:
    sv = unsloth_servers(reachable=True)
    rows = [{"id": UNSLOTH_ID, "engine": "unsloth", "name": s["alias"] or Path(s["model_path"] or "").name,
             "base_url": s["base_url"], "port": s["port"], "model_path": s["model_path"], "context": s["context"],
             "kind": "chat", "runs_here": True, "why": ""} for s in sv]
    if as_json:
        print(json.dumps(rows, indent=1))
        return 0
    if not rows:
        print("model: Unsloth Studio's model server is not running here")
    for r in rows:
        print(f"  unsloth  {r['name']}  at {r['base_url']}  (use it: organism model use unsloth)")
    return 0


def cmd_stop(root: Path | None, port: int | None) -> int:
    owner_only("stop")
    if not root:
        raise SystemExit("not inside an organism (cd into it, or --org DIR)")
    ch = choice(root) or {}
    if port:
        ch = dict(ch, port=port)
    if not ch.get("port"):
        raise SystemExit("no engine recorded for this organism (organism model status)")
    ours, others = holders(root, ch)
    if not ours:
        print(f"model: no engine of this organism running on port {ch['port']}"
              + (" (another program holds that port; it was left alone)" if others else ""))
        return 0
    _stop_pids(ours, root, ch, by="organism model stop")
    print(f"model: stopped the engine on port {ch['port']} (the turtle starts it again when a turn needs it)")
    return 0


def cmd_why(root: Path, as_json: bool) -> int:
    """Show Details for 'the model isn't answering': the engine's state and why, its current log, what Turtle tried."""
    ch = choice(root)
    w = engine_why(root) if ch else None
    run = engine_run(root) if ch else {}
    out = {"model": (ch or {}).get("model"), "port": (ch or {}).get("port"), "why": w, "log": str(engine_log(root)),
           "log_tail": log_tail(root, 20), "engine_run": run, "engine_problem": engine_problem(root),
           "duplicates": duplicate_engines(root, ch) if ch else [], "memory": proc.memory()}
    if as_json:
        print(json.dumps(out, indent=1))
        return 0
    if not ch:
        print("model: this organism has no model engine of its own")
        return 0
    print(f"Model: {ch.get('model')} on {ch.get('engine')}, port {ch.get('port')}")
    if w:
        print(f"Now: {w['text']}")
    if run.get("started_at"):
        print(f"Last start: {run['started_at']} by {run.get('by')} (pid {run.get('pid')})"
              + (f"; stopped {run.get('stopped_at')} by {run['stopped_by']}" if run.get("stopped_by") else ""))
    lc = run.get("last_check") or {}
    if lc:
        print(f"Turtle last checked it at {lc.get('at')}: {lc.get('result')}")
    for d in out["duplicates"]:
        print(f"Another Turtle engine of the same model file: pid {d['pid']} on port {d['port']} "
              f"(Restart the Model stops it)")
    m = out["memory"]
    if m.get("total_mb"):
        print(f"Memory: {m.get('available_mb')} of {m['total_mb']} MB available"
              + (f", pressure {m['pressure']}" if m.get("pressure") else ""))
    print(f"Engine log ({out['log']}), last lines:")
    for ln in out["log_tail"] or ["(empty: the engine has not written anything yet)"]:
        print("  " + ln)
    return 0


def cmd_restart(root: Path, timeout: float) -> int:
    """Restart the Model: stop this organism's engine, any other Turtle engine of the same model file and a leftover
    copy of Turtle's engine holding its port, forget the last engine problem, start it and wait for a real answer."""
    owner_only("restart")
    ch = _need_choice(root)
    if ch.get("engine") == "unsloth":
        return cmd_start(root, timeout)
    ours, _ = holders(root, ch)
    if ours:
        _stop_pids(ours, root, ch, by="organism model restart")
        print(f"model: stopped the engine (pid {', '.join(map(str, ours))})")
    clear_engine_problem(root)
    return cmd_start(root, timeout)        # stops leftover copies on the port and of the same model file first


def cmd_status(root: Path | None, as_json: bool) -> int:
    out: dict = {"engines": {e: engine_ok(e) for e in ("llama.cpp", "mlx-lm", "lamq", SD)}, "data_home": str(data_home())}
    ch = choice(root) if root else None
    if ch and ch.get("engine") == "unsloth":
        sv = unsloth_servers(reachable=True)
        out.update({"organism": str(root), "model": ch["api_model"], "engine": "unsloth", "base_url": ch["base_url"],
                    "state": "answering" if sv else "not running", "pids": [], "model_path": ch.get("path"),
                    "context": ch.get("context"), "engine_version": "Unsloth Studio", "engine_bin": ""})
        out["engine_problem"] = engine_problem(root)
        if as_json:
            print(json.dumps(out, indent=1))
        else:
            print(f"model: {ch['api_model']} on Unsloth Studio's server at {ch['base_url']}: {out['state']}")
        return 0
    if ch:
        base = f"http://127.0.0.1:{ch['port']}/v1"
        st = model_probe.models(base, _key(root, ch))[0] if engine_pids(root, ch) else 0
        pids, others = holders(root, ch)
        state = model_probe.state(st) if pids else ("port held by another program" if others else "not running")
        out.update({"organism": str(root), "model": ch["model"], "engine": ch["engine"], "base_url": base,
                    "state": state, "pids": pids, "rss_mb": machine.rss_mb(pids) if pids else 0,
                    "model_path": ch["path"], "context": ch["context"],
                    "engine_version": ch.get("engine_version") or (engine_names()["tag"] if ch["engine"] == "llama.cpp"
                                                                   else lock("engines.lock")[0].get(ch["engine"])),
                    "engine_bin": ch.get("engine_bin") or ""})
    mem = proc.memory()
    out["memory"] = {k: mem.get(k) for k in ("total_mb", "available_mb", "pressure")}
    out["engine_problem"] = engine_problem(root) if root else None
    if ch and root:
        out["why"] = engine_why(root)
        out["log"] = str(engine_log(root))
        out["log_tail"] = log_tail(root)
        out["engine_run"] = engine_run(root)
        out["duplicates"] = duplicate_engines(root, ch)
    if as_json:
        print(json.dumps(out, indent=1))
        return 0
    if not ch:
        print("model: this organism has no model of its own (organism model recommend)" if root else
              "model: not inside an organism (--org DIR)")
    else:
        print(f"model: {ch['model']} on {ch['engine']} at {out['base_url']}: {out['state']}"
              + (f", {out['rss_mb']} MB in use (pid {', '.join(map(str, pids))})" if pids else ""))
        if out.get("why") and out["why"].get("state") != "answering":
            print(f"  why: {out['why']['text']}")
        for d in out.get("duplicates") or []:
            print(f"  another Turtle engine of the same model file: pid {d['pid']} (port {d['port']}); "
                  "organism model restart stops it")
        print(f"  file: {ch['path']}  context: {ch['context']}")
        if ch.get("engine_bin"):
            print(f"  engine: Unsloth's llama.cpp {ch.get('engine_version')} at {ch['engine_bin']} (found on this Mac; "
                  "Turtle never changes it)")
    print("  engines installed: " + (", ".join(e for e, ok in out["engines"].items() if ok) or "none"))
    m = out["memory"]
    if m.get("total_mb"):
        print(f"  memory: {m.get('available_mb')} of {m['total_mb']} MB available"
              + (f", macOS pressure {m['pressure']}" if m.get("pressure") else ""))
    return 0


# ------------------------------------------------------------------ catalog commands
def cmd_get(mid: str) -> int:
    owner_only("get")
    cat = {c["id"]: c for c in catalog()}
    if mid not in cat:
        raise SystemExit(f"no model '{mid}' to get; choose one of: {', '.join(cat)}")
    c = cat[mid]
    if c.get("format") == "lamq":
        if plat() != "darwin-arm64":
            raise SystemExit("LookAtMyQuant models run on Apple silicon Macs only")
        d = lamq_dir(mid)
        if (d / ".complete").is_file() and not lamq.missing(mid, d):
            print(f"model: {mid} is already here ({d})")
            return 0
        lamq.get(c, d, download)
        print(f"model: {mid} ready (every file matches its pinned hash)")
        return 0
    dest = models_dir() / c["file"]
    if dest.is_file():
        print(f"model: {mid} is already here ({dest})")
        return 0
    need = c["size"] - ((dest.with_name(dest.name + ".part")).stat().st_size if dest.with_name(dest.name + ".part").exists() else 0)
    free = shutil.disk_usage(models_dir()).free
    if free < need + (2 << 30):
        raise SystemExit(f"not enough disk: {mid} needs {need >> 30} GB more and {free >> 30} GB are free")
    print(f"model: downloading {c['name']} ({c['size'] / (1 << 30):.1f} GB, licence {c['licence']}) to {dest}; "
          "an interrupted download resumes when you run this again", flush=True)
    download(c["url"], dest, c["sha256"], c["size"])
    print(f"model: {mid} ready (sha256 matches)")
    return 0


def cmd_import(path: str, name: str | None) -> int:
    owner_only("import")
    d = detect(Path(path))
    if not d.get("format"):
        raise SystemExit(f"model: cannot use {path}: {d['why']}")
    if d["format"] == "safetensors" and plat() != "darwin-arm64":
        print("model: note: safetensors models run on Apple silicon Macs (mlx-lm); on this machine use a GGUF file")
    # the name the person sees: the path they gave (a Hugging Face snapshot link names the file; its target is a blob)
    given = Path(path).expanduser()
    mid = slug(name or (given.name if given.is_file() or given.suffix.lower() == ".gguf" else Path(d["path"]).name))
    if mid in {c["id"] for c in catalog()}:
        mid = "my-" + mid
    ix = index()
    for oid, oe in ix["models"].items():
        if oe.get("path") == d["path"] and oid != mid:
            print(f"model: this file is already here as {oid}")
            return 0
    if mid in ix["models"] and ix["models"][mid].get("path") != d["path"]:
        try:                       # the same file reached another way (a split model saved earlier by its blob path)
            if os.path.realpath(ix["models"][mid]["path"]) == os.path.realpath(d["path"]):
                ix["models"][mid]["path"] = d["path"]
                save_index(ix)
                print(f"model: {mid} = {d['path']} (now used from this path)")
                return 0
        except (OSError, KeyError):
            pass
    if mid in ix["models"] and ix["models"][mid].get("path") != d["path"]:
        raise SystemExit(f"model: the name {mid} is taken by {ix['models'][mid]['path']}; give another: --name <name>")
    ix["models"][mid] = {"path": d["path"], "format": d["format"], "source": "imported", "name": name or
                         (given.name if given.suffix.lower() == ".gguf" else Path(d["path"]).name), "added": oc.utc_now()}
    save_index(ix)
    print(f"model: {mid} = {d['path']} ({d['format']}; linked, not copied). Use it: organism model use {mid}")
    return 0


def cmd_forget(mid: str) -> int:
    owner_only("forget")
    ix = index()
    if mid not in ix["models"]:
        raise SystemExit(f"no imported model '{mid}' (organism model list)")
    ix["models"].pop(mid)
    save_index(ix)
    print(f"model: forgot {mid} (your file was not touched)")
    return 0


def cmd_list(root: Path | None, as_json: bool) -> int:
    have = present()
    ch = choice(root) if root else None
    r0 = recommend()
    rec = r0["model"]["id"] if r0.get("fits") else None    # F10: a model that does not fit is never "recommended"
    rows = []
    mach = None
    for c in catalog():
        row = {"id": c["id"], "name": c["name"], "format": c["format"], "size_gb": round(c["size"] / (1 << 30), 1),
               "here": c["id"] in have, "recommended": c["id"] == rec, "for": c["for"], "kind": "chat"}
        if c.get("format") == "lamq":        # the picker's memory tiers: whether it fits this Mac, and a plain note
            mach = mach or recommend()
            f = lamq.fit(c["resident_mb"], mach["total_mb"], plat() == "darwin-arm64", c.get("streams", False))
            row.update(runs_here=f["ok"], why=f["why"], note=f["note"], experimental=True,
                       memory_gb=round(c["resident_mb"] / 1024, 1), disk_free_gb=round(
                           shutil.disk_usage(models_dir()).free / (1 << 30), 1))
        rows.append(row)
    import found as foundmod
    for mid, e in have.items():
        if e.get("source") == "imported":
            kind = model_kind(e)
            if kind != "chat":
                why = foundmod.USE_WHY.get(kind, "not a model to talk to")
            elif e["format"] == "gguf":
                why = engine_cannot_run(Path(e["path"]), other_ok=True)
            elif e["format"] == "lamq":
                li = lamq.info(Path(e["path"]))
                why = (lamq.fit(li["resident_mb"], recommend()["total_mb"], plat() == "darwin-arm64")["why"] if li
                       else "not a LookAtMyQuant folder this version can read")
            else:
                why = mlx_cannot_run(Path(e["path"]))
            rows.append({"id": mid, "name": e.get("name"), "format": e["format"], "here": True, "imported": True,
                         "path": e["path"], "runs_here": not why, "why": why or "", "kind": kind,
                         "engine": "" if why or e["format"] != "gguf" else engine_label(Path(e["path"]))})
    if ch and ch.get("engine") == "unsloth":
        rows.append({"id": UNSLOTH_ID, "name": ch.get("api_model"), "format": "server", "here": True, "kind": "chat",
                     "engine": "unsloth", "runs_here": True, "why": "", "path": ch.get("path")})
    for r in rows:
        r["in_use"] = bool(ch and ch.get("model") == r["id"])
    if as_json:
        print(json.dumps(rows, indent=1))
        return 0
    for r in rows:
        flags = [f for f, on in (("in use", r["in_use"]), ("recommended", r.get("recommended")),
                                 ("here", r["here"] and not r.get("imported")), ("yours", r.get("imported"))) if on]
        size = f"{r['size_gb']} GB, " if r.get("size_gb") else ""
        print(f"  {r['id']:<22} {r['format']:<12} {size}{r.get('for') or r.get('path')}"
              + (f"  [{', '.join(flags)}]" if flags else ""))
    return 0


def cmd_found(extra: str | None, as_json: bool) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import found as foundmod
    r = recommend()
    rows = foundmod.found([extra] if extra else None, r.get("total_mb") or 0, bool(r.get("apple_silicon")),
                          lambda q: engine_cannot_run(q, other_ok=True), mlx_cannot_run)
    for s in unsloth_servers(reachable=True):        # C5: a model Unsloth Studio is serving right now
        rows.insert(0, {"path": f"unsloth:{s['port']}", "format": "server", "source": "Unsloth Studio (running)",
                        "name": s["alias"] or Path(s["model_path"] or "").name, "engine": "unsloth", "kind": "chat",
                        "size_bytes": 0, "size_gb": 0, "runs_here": True, "why": "", "use_id": UNSLOTH_ID,
                        "model_path": s["model_path"], "base_url": s["base_url"]})
    for e in rows:
        if e.get("runs_here") and e.get("format") == "gguf":
            e["engine"] = engine_label(Path(e["path"]))
    have = {e.get("path"): mid for mid, e in index()["models"].items()}
    for e in rows:
        try:
            e["imported_as"] = have.get(e["path"]) or have.get(str(Path(e["path"]).resolve()))
        except OSError:
            e["imported_as"] = None
    if as_json:
        print(json.dumps(rows, indent=1))
        return 0
    if not rows:
        print("model: no models found in the usual places" + (f" or in {extra}" if extra else "")
              + "; use one by its path: organism model import <path>")
        return 0
    src = None
    for e in rows:
        if e["source"] != src:
            src = e["source"]
            print(src)
        mark = "" if e["runs_here"] else f"  [{e['why']}]"
        print(f"  {e['name']}  ({e['format']}, {e['size_gb']} GB){mark}\n    {e['path']}")
    print("use one: organism model import <path> [--name N], then organism model use <id>")
    return 0


def cmd_recommend(as_json: bool) -> int:
    r = recommend()
    if as_json:
        print(json.dumps(r, indent=1))
        return 0
    c = r["model"]
    print(f"model: {c['id']} ({c['name']}, {c['size'] / (1 << 30):.1f} GB download): {c['for']}; {r['why']}")
    print(f"  get and use it: organism model use {c['id']}")
    return 0


# ------------------------------------------------------------------ bench
def bench(base: str, key: str | None, model: str | None, runs: int = 3, max_tokens: int = 256) -> dict:
    """Measured the same way for every server (P1 review M4): streamed, so time to first token = reading the prompt
    and generating = tokens after the first / time after the first. Each run's prompt is new (no cache)."""
    if not model:
        st, j = model_probe.models(base, key)
        if st != 200:
            return {"ok": False, "detail": f"{base} is {model_probe.state(st)}"}
        data = (j or {}).get("data") or []
        model = data[0]["id"] if data else "local-model"
    filler = " ".join(f"Item {i}: a short note about planning, testing and checking a change." for i in range(60))
    res = []
    for i in range(max(1, runs)):
        prompt = (f"Run {i} {secrets.token_hex(4)}. Read these notes, then explain in about 200 words how a careful "
                  f"engineer plans a small software change.\n{filler}")
        body = {"model": model, "max_tokens": max_tokens, "temperature": 0, "stream": True, "cache_prompt": False,
                "stream_options": {"include_usage": True}, "messages": [{"role": "user", "content": prompt}]}
        req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={**model_probe.headers(key, ua=UA), "Content-Type": "application/json"},
                                     method="POST")
        t0 = time.time()
        first = None
        chunks = 0
        usage = {}
        try:
            with model_probe.urlopen(req, timeout=900) as r:
                for line in r:
                    line = line.strip()
                    if not line.startswith(b"data:") or line == b"data: [DONE]":
                        continue
                    try:
                        j = json.loads(line[5:])
                    except ValueError:
                        continue
                    usage = j.get("usage") or usage
                    d = ((j.get("choices") or [{}])[0].get("delta") or {})
                    if d.get("content") or d.get("reasoning_content") or d.get("tool_calls"):
                        chunks += 1
                        if first is None:
                            first = time.time()
        except urllib.error.HTTPError as e:
            return {"ok": False, "detail": f"HTTP {e.code} from {base}"}
        except Exception as e:      # noqa: BLE001
            return {"ok": False, "detail": f"no answer from {base} ({type(e).__name__})"}
        end = time.time()
        toks = usage.get("completion_tokens") or chunks
        ptoks = usage.get("prompt_tokens")
        ttft = (first or end) - t0
        res.append({"seconds": round(end - t0, 2), "first_token_s": round(ttft, 2), "completion_tokens": toks,
                    "prompt_tokens": ptoks,
                    "gen_tps": round((toks - 1) / (end - first), 2) if first and end > first and toks > 1 else None,
                    "prompt_tps": round(ptoks / ttft, 1) if ptoks and ttft > 0 else None})
    last = res[1:] or res          # the first run pays for loading / warm-up
    avg = lambda k: round(sum(r[k] for r in last if r[k]) / max(1, sum(1 for r in last if r[k])), 2)  # noqa: E731
    return {"ok": True, "base_url": base, "model": model, "runs": res, "gen_tps": avg("gen_tps"),
            "prompt_tps": avg("prompt_tps"), "method": "streamed; first run excluded; fresh prompt each run"}


def cmd_bench(root: Path | None, url: str | None, key_env: str | None, model: str | None, runs: int,
              as_json: bool) -> int:
    key = None
    if url:
        if not model_probe.is_local(url) and not os.environ.get("SEEDLING_BENCH_REMOTE"):
            raise SystemExit("bench only measures servers on this machine")
        if key_env:
            key = os.environ.get(key_env) or (local_model.getenv(root, key_env) if root else "") or None
            if not key:
                raise SystemExit(f"{key_env} is not set (in the environment or the organism's .env)")
        base = url.rstrip("/")
    else:
        if not root:
            raise SystemExit("not inside an organism: give --url (and --key-env) or --org")
        ch = _need_choice(root)
        base, key, api = endpoint_of(root, ch)
        model = model or api
    r = bench(base, key, model, runs)
    if as_json:
        print(json.dumps(r))
    elif not r["ok"]:
        print(f"bench: {r['detail']}")
    else:
        print(f"bench: {r['model']} at {r['base_url']}: {r['gen_tps']} tokens/s generating"
              + (f", {r['prompt_tps']} tokens/s reading the prompt" if r.get("prompt_tps") else "")
              + f" ({len(r['runs'])} runs, the first not counted; same method for every server)")
    return 0 if r["ok"] else 1


def cmd_engines(a: list[str]) -> int:
    if a[:1] == ["install"]:
        if len(a) != 2 or a[1] not in ("llama.cpp", "mlx-lm", "mlx", "lamq", SD):
            raise SystemExit("usage: organism model engines install llama.cpp|mlx-lm|lamq|stable-diffusion.cpp")
        install_engine("mlx-lm" if a[1] == "mlx" else a[1])
        return 0
    vers, rows = lock("engines.lock")
    for e in ("llama.cpp", "mlx-lm", "lamq", SD):
        ok = engine_ok(e)
        avail = e in ("llama.cpp", SD, "lamq") and (e, engine_plat(e)) in rows or e == "mlx-lm" and plat() == "darwin-arm64"
        print(f"  {e:<10} {vers.get(e, '?'):<8} {'installed at ' + str(engine_home(e)) if ok else 'not installed'}"
              + ("" if ok or avail else f" (none for {plat()})"))
    return 0


# ------------------------------------------------------------------ main
def main(argv: list[str]) -> int:
    a = list(argv)
    as_json = "--json" in a
    a = [x for x in a if x != "--json"]

    def opt(name: str, cast=str):
        if name in a:
            i = a.index(name)
            if i + 1 >= len(a):
                raise SystemExit(f"{name} needs a value")
            v = a[i + 1]
            del a[i:i + 2]
            try:
                return cast(v)
            except ValueError:
                raise SystemExit(f"{name}: '{v}' is not a {cast.__name__}")
        return None
    org = opt("--org")
    if org:
        os.environ["ORGANISM_ROOT"] = str(Path(org).expanduser().resolve())
    ctx, port, url, kenv = opt("--context", int), opt("--port", int), opt("--url"), opt("--key-env")
    model, runs, name, timeout = opt("--model"), opt("--runs", int), opt("--name"), opt("--timeout", float)
    look_in = opt("--in")
    cmd = a[0] if a else "status"
    rest = a[1:]
    root = root_or_none()

    def need_root() -> Path:
        if not root:
            raise SystemExit("not inside an organism (cd into it, or --org DIR)")
        return root
    if cmd in ("help", "-h", "--help"):
        print(__doc__)
        return 0
    if cmd == "found":
        return cmd_found(look_in, as_json)
    if cmd == "recommend":
        return cmd_recommend(as_json)
    if cmd == "advise":          # 0.1.7 A3: would another model/context here give a better result (core/model/advice.py)
        import advice
        return advice.cli(root, rest, as_json)
    if cmd == "list":
        return cmd_list(root, as_json)
    if cmd == "hub":             # 0.1.8-test.4: trusted Hugging Face accounts, one quant per model (core/model/hub.py)
        import hub
        return hub.cli(sys.modules[__name__], rest, as_json)
    if cmd in ("finder", "unload", "delete"):     # 0.1.7 M2: Settings > Model (core/model/finder.py)
        import finder
        return finder.cli(sys.modules[__name__], cmd, root, rest, as_json)
    if cmd == "get" and len(rest) == 1:
        return cmd_get(rest[0])
    if cmd == "forget" and len(rest) == 1:
        return cmd_forget(rest[0])
    if cmd == "import" and len(rest) == 1:
        return cmd_import(rest[0], name)
    if cmd == "use" and len(rest) == 1:
        return cmd_use(need_root(), rest[0], ctx, port)
    if cmd == "roster":
        return cmd_roster(need_root(), rest, ctx, as_json)
    if cmd in ("serve", "start", "restart"):
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        import app_update
        if app_update.held():      # the app is being replaced: an engine started now would run from the old copy
            print("model: the app is being updated; the model starts again when the new version opens", file=sys.stderr)
            return 4
    if cmd == "serve":
        return cmd_serve(need_root())
    if cmd == "start":
        return cmd_start(need_root(), timeout or 600)
    if cmd == "stop":
        return cmd_stop(root, port)
    if cmd == "status":
        return cmd_status(root, as_json)
    if cmd == "why":
        return cmd_why(need_root(), as_json)
    if cmd == "restart":
        return cmd_restart(need_root(), timeout or 600)
    if cmd == "engines":
        return cmd_engines(rest)
    if cmd == "bench":
        return cmd_bench(root, url, kenv, model, runs or 3, as_json)
    if cmd == "ready":
        return cmd_ready(need_root(), timeout or 120, as_json)
    if cmd == "problem":
        return cmd_problem(need_root(), rest, as_json)
    if cmd == "unsloth":
        return cmd_unsloth(as_json)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
