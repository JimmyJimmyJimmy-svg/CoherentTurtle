#!/usr/bin/env python3
"""organism router: send ONE part of a job to a frontier model the owner connected, only after the owner says yes.

Local is the default; nothing here runs unless the owner connects a provider, sets a spend cap and agrees per job.
Rules (privacy review 2026-12-21, R1-R6):
  R1 what leaves = an exact file list the owner saw, built here (`ask`) and kept here; `send(job)` sends only that
     stored copy, re-reads each file, and refuses if one changed, became a link or now fails a rule. .env*, keys,
     certs, keychain files, git internals, git-ignored files and anything the secret scan matches are left out by
     rule (names compared without case). The owner may add a git-ignored file by name; a secret is never sent. If git
     can't say what it ignores, nothing in that repository is sent.
  R2 a spend cap per job and per week, held here (not the provider's own cap): the worst-case cost is reserved before
     the call and the call is refused if it would pass either cap. No cap set, or a damaged spend record = no send.
  R3 the reply is data: only files the part owns are taken from it, never HANDOFF.md, instructions, git or other rule
     files (names compared without case); it never gets credentials or tools; the part's own check runs before the
     join (caller).
  R4 revoke = delete the stored key + stop a send in progress + refuse new sends. A refused key (401/403) fails
     closed: no other provider is tried without a new ask. Redirects are never followed (the key stays with the
     provider's host).
  R5 one yes = one send of one job's stored ask. "Remember for this project" is a visible standing list (root,
     provider, model, files, owned files) the owner can drop; anything different is a new ask.
  R6 (owner): ChatGPT sign-in and its client id are not here yet; providers are API keys (OpenRouter, OpenAI,
     Anthropic, Google), each billed to the owner's own account.
Keys live in the macOS Keychain (service "Coherent Turtle router"), never in files, logs or command lines.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import signal
import stat
import tempfile
import subprocess
import sys
import uuid
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

KEYCHAIN_SERVICE = "Coherent Turtle router"
# OpenAI-compatible chat endpoints. Prices are the owner's to set per model (USD per million tokens, from the
# provider's price page): we fetch no price lists, and a model without a price can't be estimated, so it isn't sent.
PROVIDERS = {
    "openrouter": {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1"},
    "openai": {"name": "OpenAI (API key)", "base_url": "https://api.openai.com/v1"},
    "anthropic": {"name": "Anthropic (API key)", "base_url": "https://api.anthropic.com/v1"},
    "google": {"name": "Google AI Studio (API key)",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai"},
}
NOT_OFFERED = {"claude subscription": "Anthropic does not allow other apps to use Claude plan sign-ins",
               "gemini subscription": "Google does not allow other apps to use Gemini app sign-ins"}
MAX_FILE = 256 * 1024          # bytes per file sent
MAX_TOTAL = 1024 * 1024        # bytes per send (files + brief)
MAX_BRIEF = 32 * 1024          # bytes of brief
MAX_OUTPUT = 16384             # reply tokens asked for (the reservation assumes all of them)
SEND_TIMEOUT = 600
# compared lowercased (macOS disks ignore case)
NEVER_NAMES = [".git", ".env", ".env*", "*.env", ".envrc", "*.pem", "*.key", "*.p12", "*.pfx", "*.p8", "*.jks", "*.keystore",
               "*.der", "*.crt", "*.cer", "*.csr", "*.ppk", "*.asc", "*.gpg", "*.pgp", "*.kdbx", "*.keychain",
               "*.keychain-db", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".netrc", ".npmrc", ".pypirc",
               ".git-credentials", ".htpasswd", "credentials", "credentials.*", "*.tfstate", "*.tfstate.*",
               "*.tfvars", "*.sqlite", "*.sqlite3", "*.db", ".ds_store"]
NEVER_DIRS = {".git", ".ssh", ".aws", ".gnupg", ".organism", ".swarms", "node_modules", ".venv", "__pycache__",
              ".azure", ".kube", ".docker"}
SECRET_PATTERNS = [re.compile(p) for p in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----", r"PuTTY-User-Key-File", r"\bsk-[A-Za-z0-9_\-]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b", r"\bASIA[0-9A-Z]{16}\b", r"\bgh[pousr]_[A-Za-z0-9]{30,}", r"\bgithub_pat_[A-Za-z0-9_]{40,}",
    r"\bxox[abprs]-[A-Za-z0-9\-]{10,}", r"\bAIza[0-9A-Za-z_\-]{35}\b", r"\b[sr]k_live_[0-9A-Za-z]{20,}",
    r"\bglpat-[0-9A-Za-z_\-]{20,}", r"\bnpm_[A-Za-z0-9]{36}\b",
    r"\bsk-ant-[A-Za-z0-9_\-]{8,}", r"\b[sr]k_test_[0-9A-Za-z]{20,}", r"hooks\.slack\.com/services/[A-Za-z0-9/]+",
    r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.",                        # a JWT
    r"(?<![A-Za-z0-9+.\-])[A-Za-z][A-Za-z0-9+.\-]*://[^/\s:@'\"<>\[\]]+:[^@\s/'\"<>\[\]]{3,}@",                     # user:password@ in a URL
    r"\bhf_[A-Za-z0-9]{30,}", r"\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}", r"\bGOCSPX-[A-Za-z0-9_\-]{20,}",
    r"\b[0-9]{8,10}:AA[A-Za-z0-9_\-]{33}\b",                                            # a Telegram bot token
    # a quoted literal assigned to a secret-named key (any case): not an env-var NAME in capitals, not a read of one
    r"(?i)(?<![\w\-])[\w\-]*(?:password|passwd|passphrase|secret|api[_-]?key|apikey|access[_-]?token|auth[_-]?token|"
    r"private[_-]?key|client[_-]?secret|role[_-]?key|service[_-]?key)[\w\-]*['\"]?\s*[:=]\s*"
    r"['\"](?-i:(?![A-Z][A-Z0-9_]*['\"]))(?!\$\{|\{env:|\{\{)[^'\"\s]{8,}['\"]",
    # env-style lines (capital names only): a literal value, never a call, an index or a ${...} / env read
    # (a value with a digit in it: keys have them; attribute reads like token.ERRORTOKEN don't)
    r"(?m)^[ \t]*(?:export[ \t]+)?[A-Z0-9_]*(?:PASSWORD|PASSWD|PASSPHRASE|SECRET|API_?KEY|_KEY|TOKEN|PRIVATE_?KEY)"
    r"[A-Z0-9_]*[ \t]*[:=][ \t]*['\"]?(?=[A-Za-z0-9+/=_.\-]*[0-9])[A-Za-z0-9+/=_.\-]{12,}['\"]?[ \t]*(?:#.*)?$")]
PROTECTED = {"handoff.md", "claude.md", "agents.md", "agents.override.md", "canon.md", "gemini.md", "opencode.json",
             "opencode.jsonc", "makefile", "package.json", ".cursorrules", ".windsurfrules", ".clinerules"}
# reply paths never taken unless the part owns that exact path: agent config, CI, editor tasks, hooks (R3)
PROTECTED_DIRS = {".git", ".github", ".gitlab", ".opencode", ".claude", ".cursor", ".vscode", ".idea", ".husky",
                  ".circleci", ".devcontainer", ".organism", ".swarms"}


def fold(s: str) -> str:
    """Names compared the way a case-insensitive Mac disk might: NFC + casefold (so 'ſ' matches 's')."""
    return unicodedata.normalize("NFC", s).casefold()
WEEK = 7 * 86400
SENT_SHOWN = 20                # sent asks listed after the waiting ones (newest first)


class Refused(Exception):
    pass


class NotSent(Refused):
    """Refused before this call used the yes: nothing left, and an earlier send's result must not be touched."""


class HardLink(OSError):
    pass


# ------------------------------------------------------------------ store

def home() -> Path:
    env = os.environ.get("ROUTER_HOME")
    if env:
        d = Path(env)
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
        from organism_common import org_root
        d = org_root() / ".organism" / "router"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


@contextlib.contextmanager
def locked(name="router"):
    fd = os.open(home() / f".{name}.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def rj(name, default):
    try:
        return json.loads((home() / name).read_text())
    except (OSError, ValueError):
        return default


def wj(name, obj):
    p = home() / name
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if p.parent.is_symlink():
        raise Refused(f"{p.parent} is a link: nothing written")
    tmp = p.with_name(p.name + ".tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(obj, indent=1) + "\n")
    os.replace(tmp, p)


def _append(name, row):
    fd = os.open(home() / name, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def record(kind, **fields):
    """The owner's own record of every router event (what left, to whom, cost). Never contents or keys."""
    _append("record.jsonl", {"at": iso(), "kind": kind, **fields})


def now() -> float:
    return time.time()


def iso(t=None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now() if t is None else t))


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _job_name(job: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._\-]{0,79}", job or ""):
        raise Refused("a job id is 1-80 letters, digits, '.', '_' or '-'")
    return job


# ------------------------------------------------------------------ R1: the exact file list

def _org_secret_values() -> list[str]:
    """The organism's own .env values (never sent even if a file quotes them). Outside an organism: none."""
    env = os.environ.get("ORGANISM_ROOT")
    cands = [Path(env)] if env else [Path.cwd().resolve(), *Path.cwd().resolve().parents]
    root = next((c for c in cands if (c / ".organism" / "organism.json").is_file()), None)
    if root is None:
        return []
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
    import organism_secrets
    return organism_secrets.values(root)


CONFIG_NAMES = ["*.yml", "*.yaml", "*.ini", "*.cfg", "*.conf", "*.properties", "*.toml", "*.env.*", "*.envrc",
                "*.tf", "*.hcl", "dockerfile", "*.dockerfile", "*compose*", "*.json", "*.plist", "*.xml"]
# config-like files: any secret-named key in any case, "- " / "export " allowed in front, a literal of 6+ characters
# that is not a ${...} / {{...}} / {env:...} reference or an obvious placeholder
CONFIG_SECRET = re.compile(
    r"(?im)^[ \t]*(?:-[ \t]+|export[ \t]+)?['\"]?[\w.\-]*(?:password|passwd|passphrase|pwd|secret|api[_.\-]?key|apikey|"
    r"token|private[_.\-]?key|access[_.\-]?key|credential|auth[_.\-]?token|authorization)[\w.\-]*"
    r"(?<!existingsecret)(?<![_.\-]file)(?<![_.\-]path)(?<![_.\-]name)(?<![_.\-]type)(?<![_.\-]policy)(?<![_.\-]length)(?<![_.\-]format)"
    r"['\"]?[ \t]*[:=][ \t]*"
    r"(?!['\"]?(?:\$\{|\{\{|\{env:|<|changeme|change_me|your[_\-]|xxx|\.\.\.|null\b|none\b|true\b|false\b|~"
    r"|[0-9.]+['\"]?[ \t]*,?[ \t]*$|\$\(|`|[\w.]+\(|var\.|local\.|module\.|data\.|random_|!|/|\./))"
    r"['\"]?[^\s'\"#,}]{6,}")
XML_SECRET = re.compile(r"(?i)<(?:password|passwd|secret|api[_\-]?key|apikey|token|access[_\-]?key|private[_\-]?key)>"
                        r"[ \t]*(?!\$\{)[^<\s]{6,}[ \t]*</|<key>[^<]*(?:password|secret|api[_\-]?key|apikey|token)[^<]*</key>"
                        r"\s*<string>(?!\$\{)[^<\s]{6,}</string>")
CONN_SECRET = re.compile(r"(?i)\b(?:AccountKey|SharedAccessKey|aws_secret_access_key)\s*[=:]\s*[^\s;'\"]{8,}")


def is_config(rel: str) -> bool:
    """yml/yaml/ini/cfg/conf/properties/toml/.env.*/compose/json/plist/xml files and files with no extension."""
    n = fold(Path(rel).name)
    return "." not in n.lstrip(".") or any(fnmatch.fnmatchcase(n, p) for p in CONFIG_NAMES)


def secret_in(text: str, extra: list[str], config: bool = False) -> str | None:
    """A pattern scan: it leaves out what it recognises (keys, passwords, tokens, credentials in URLs). It can't
    recognise every secret, which is why the owner sees every file before anything leaves. Config-like files
    (config=True) get a wider rule: any secret-named key with a literal value."""
    joined = re.sub(r"""['"]\s*\+?\s*\n?\s*['"]""", "", text)   # a key split over two string literals
    for p in SECRET_PATTERNS:
        if p.search(text) or p.search(joined):
            return "looks like a key or password"
    if CONN_SECRET.search(text) or (config and (CONFIG_SECRET.search(text) or XML_SECRET.search(text))):
        return "looks like a key or password"
    for v in extra:
        if v and v in text:
            return "contains one of this turtle's own secrets"
    return None


def _repos_of(root: Path, rel: str) -> list[Path]:
    """Every folder holding .git at or above this file, nearest first."""
    return [d for d in (root / rel).parents if (d / ".git").exists()]


# git never runs a project's own hooks or fsmonitor command for us (a planted repository must not run code)
# --no-index: the index is never read, so a partial clone can't fetch a missing .gitignore through a command its
# config chooses (ssh/ext/uploadpack). Cost: a tracked file that matches an ignore rule is left out too (add by name).
GIT_SAFE = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.untrackedCache=false",
            "-c", "protocol.allow=never"]


def _git_env() -> dict:
    """The caller's environment without any GIT_* variable (GIT_DIR, GIT_INDEX_FILE, GIT_CONFIG_* ...)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"})
    return env


def _check_ignore(repo: Path, rels: list[str]):
    """(ignored set, ok, stderr). ok=False when git gave no usable answer."""
    try:                                     # "./" so a name like ':!x' is a path, never pathspec magic
        r = subprocess.run([*GIT_SAFE, "-C", str(repo), "check-ignore", "--no-index", "--stdin", "-z"],
                           input="".join("./" + x + "\0" for x in rels), capture_output=True, text=True, timeout=30,
                           env=_git_env())
    except subprocess.TimeoutExpired:
        return set(), False, "timed out"
    except (OSError, subprocess.SubprocessError) as e:
        return set(), False, str(e)
    if r.returncode not in (0, 1) or (r.returncode == 1 and r.stderr.strip()):
        return set(), False, r.stderr
    return {x[2:] if x.startswith("./") else x for x in r.stdout.split("\0") if x}, True, ""


def _git_ignored(root: Path, rels: list[str]) -> set[str]:
    """Files git ignores. Every repository from the file up is asked (one inside another, or below the project
    folder); a file any of them ignores is left out. Every repository must answer, or nothing is sent."""
    by_repo: dict[Path, list[str]] = {}
    for rel in rels:
        repos = _repos_of(root, rel)
        for repo in repos:
            by_repo.setdefault(repo, []).append(rel)
    out = set()
    for repo, group in by_repo.items():
        sub = {os.path.relpath(root / rel, repo): rel for rel in group}
        got, ok, err = _check_ignore(repo, list(sub))
        if not ok:          # with --no-index an outer repository answers for nested ones too, so any failure refuses
            shown = os.path.relpath(repo, root) if repo == root or root in repo.parents else str(repo)
            why = "git took too long to answer" if err == "timed out" else \
                "git could not say which files it ignores (is it damaged, or are the command line tools missing?)"
            raise Refused(f"repository at {shown}: {why}: nothing is sent")
        out |= {sub[x] for x in got if x in sub}
    return out


def rule_out(rel: str) -> str | None:
    parts = [fold(p) for p in Path(rel).parts]
    if any(p in NEVER_DIRS for p in parts[:-1]):
        return "inside a folder that is never sent"
    if any(fnmatch.fnmatchcase(parts[-1], pat) for pat in NEVER_NAMES):
        return "key, password or settings file: never sent"
    return None


def _read_regular(path: Path) -> bytes:
    """A regular file's bytes, never through a link, never blocking on a pipe or device."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file")
        if st.st_nlink > 1:
            raise HardLink()
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(MAX_FILE + 1)
    finally:
        os.close(fd)


def check_file(root: Path, rel: str, ignored: set[str], add_ignored, extra) -> tuple[bytes | None, str | None]:
    why = rule_out(rel)
    if not why and rel in ignored and rel not in set(add_ignored):
        why = "ignored by git: not sent (it can be added by name when the ask is made)"
    if why:
        return None, why
    p = root / rel
    if any(q.is_symlink() for q in [p, *p.parents] if q == root or root in q.parents):
        return None, "a link: never followed"
    try:
        data = _read_regular(p)
    except HardLink:
        return None, "a hard link (the same file may live outside the project): never sent"
    except OSError:
        return None, "not a readable regular file"
    if len(data) > MAX_FILE:
        return None, f"bigger than {MAX_FILE // 1024} KB"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "not a UTF-8 text file"
    if "\0" in text:
        return None, "not a text file"
    why = secret_in(text, extra, config=is_config(rel))
    return (None, why) if why else (data, None)


def build_list(root, wanted: list[str], add_ignored: list[str] = (), reserve_bytes: int = 0) -> dict:
    """The exact list of files that would leave, and what was left out and why (shown to the owner on the ask).
    wanted: paths relative to root (files or folders). add_ignored: git-ignored files the owner added by name."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise Refused(f"{root} is not a folder")
    extra = _org_secret_values()
    cand, out = [], []
    for w in wanted:
        p = root / w
        if any(q.is_symlink() for q in [p, *p.parents]):
            out.append({"path": w, "why": "a link: never followed"})
            continue
        rp = p.resolve()
        if rp != root and root not in rp.parents:
            out.append({"path": w, "why": "outside the project folder"})
            continue
        if rp.is_dir():
            for dp, dns, fns in os.walk(rp):
                dns[:] = sorted(d for d in dns if fold(d) not in NEVER_DIRS and not Path(dp, d).is_symlink())
                for fn in sorted(fns):
                    f = Path(dp, fn)
                    rel = str(f.relative_to(root))
                    (out.append({"path": rel, "why": "a link: never followed"}) if f.is_symlink() else cand.append(rel))
        elif rp.exists():
            cand.append(str(rp.relative_to(root)))
        else:
            out.append({"path": w, "why": "not found"})
    cand = sorted(dict.fromkeys(cand))
    ignored = _git_ignored(root, [c for c in cand if not rule_out(c)])   # ruled-out names never reach git
    files, total = [], reserve_bytes          # the brief counts against MAX_TOTAL too
    for rel in cand:
        data, why = check_file(root, rel, ignored, add_ignored, extra)
        if not why and total + len(data) > MAX_TOTAL:
            why = f"the send would pass {MAX_TOTAL // 1024} KB"
        if why:
            out.append({"path": rel, "why": why})
            continue
        total += len(data)
        files.append({"path": rel, "bytes": len(data), "sha256": sha(data)})
    return {"root": str(root), "files": files, "left_out": out, "bytes": total - reserve_bytes,
            "list_id": sha(json.dumps([[f["path"], f["sha256"]] for f in files]).encode())[:16]}


# ------------------------------------------------------------------ R2: spend caps

def _num(v, lo, hi) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise Refused("not a number")
    if not math.isfinite(f) or not (lo <= f <= hi):
        raise Refused(f"must be between {lo} and {hi}")
    return f


def caps() -> dict:
    return rj("caps.json", {})


def set_caps(job_usd: float | None, week_usd: float | None):
    with locked():
        c = caps()
        if job_usd is not None:
            c["job_usd"] = round(_num(job_usd, 0, 10000), 4)
        if week_usd is not None:
            c["week_usd"] = round(_num(week_usd, 0, 10000), 4)
        wj("caps.json", c)
    record("caps", **{k: c.get(k) for k in ("job_usd", "week_usd")})
    return c


def prices() -> dict:
    return rj("prices.json", {})


def set_price(provider: str, model: str, in_per_m: float, out_per_m: float):
    if provider not in PROVIDERS:
        raise Refused(f"unknown provider {provider}")
    if not re.fullmatch(r"[A-Za-z0-9._:/\-]{1,120}", model or ""):
        raise Refused("a model id is letters, digits and . _ : / -")
    pin, pout = _num(in_per_m, 0.000001, 1000), _num(out_per_m, 0.000001, 1000)
    with locked():
        p = prices()
        p[f"{provider}/{model}"] = {"in": pin, "out": pout}
        wj("prices.json", p)


def estimate(provider: str, model: str, in_bytes: int) -> dict:
    """Worst case: every byte one token in, MAX_OUTPUT tokens out. No price = no estimate = no send (R2)."""
    pr = prices().get(f"{provider}/{model}")
    if not pr:
        raise Refused(f"no price set for {provider}/{model}: add it from the provider's price page first")
    tin = in_bytes + 2000
    usd = tin * pr["in"] / 1e6 + MAX_OUTPUT * pr["out"] / 1e6
    return {"tokens_in_max": tin, "tokens_out_max": MAX_OUTPUT, "usd_max": round(usd, 4)}


def spent(job: str | None = None) -> dict:
    """Per reservation id its latest row; open reservations count at their reserved amount. A line we can't read
    makes the record 'damaged' (every send refused until the owner looks), never a lower total."""
    last, damaged = {}, False
    try:
        lines = (home() / "spend.jsonl").read_text().splitlines()
    except FileNotFoundError:
        lines = []
    except OSError:
        lines, damaged = [], True
    for x in lines:
        if not x.strip():
            continue
        try:
            r = json.loads(x)
            r["usd"] = _num(r["usd"], 0, 1e6)
            r["t"] = _num(r["t"], 0, now() + 60)
            if r.get("state") not in ("reserved", "settled", "released") or not isinstance(r.get("job"), str) \
                    or not isinstance(r.get("id"), str):
                raise ValueError("bad row")
            last[r["id"]] = r
        except (ValueError, KeyError, TypeError, AttributeError, Refused):
            damaged = True
    week = job_total = 0.0
    for r in last.values():
        amt = r["usd"] if r.get("state") in ("settled", "reserved") else 0.0
        if now() - r["t"] < WEEK:
            week += amt
        if job is not None and r.get("job") == job:
            job_total += amt
    return {"week_usd": round(week, 4), "job_usd": round(job_total, 4), "damaged": damaged}


def reserve(job: str, usd: float) -> str:
    with locked():
        c = caps()
        if "job_usd" not in c or "week_usd" not in c:
            raise Refused("set a spend cap per job and per week first (organism router cap --job USD --week USD)")
        s = spent(job)
        if s["damaged"]:
            raise Refused(f"the spend record has a line Turtle can't read, so nothing is sent until it is fixed "
                          f"(file: {home() / 'spend.jsonl'})")
        if s["job_usd"] + usd > c["job_usd"]:
            raise Refused(f"this would pass the cap for this job: up to ${usd:.2f} more on top of ${s['job_usd']:.2f}, "
                          f"cap ${c['job_usd']:.2f}")
        if s["week_usd"] + usd > c["week_usd"]:
            raise Refused(f"this would pass the weekly cap: up to ${usd:.2f} more on top of ${s['week_usd']:.2f}, "
                          f"cap ${c['week_usd']:.2f}")
        rid = uuid.uuid4().hex
        _append("spend.jsonl", {"id": rid, "job": job, "usd": usd, "state": "reserved", "t": now()})
        return rid


def settle(rid: str, job: str, usd: float):
    with locked():
        _append("spend.jsonl", {"id": rid, "job": job, "usd": round(usd, 6), "state": "settled", "t": now()})


def release(rid: str, job: str):
    with locked():
        _append("spend.jsonl", {"id": rid, "job": job, "usd": 0.0, "state": "released", "t": now()})


def cost(reply: dict, pr: dict, est: dict) -> float:
    """What the reply says it used, clamped to [0, reserved]; a missing or odd count is charged at the maximum."""
    u = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}

    def n(k, dflt):
        v = u.get(k)
        return float(v) if isinstance(v, (int, float)) and math.isfinite(v) and v >= 0 else dflt
    usd = n("prompt_tokens", est["tokens_in_max"]) * pr["in"] / 1e6 + n("completion_tokens", MAX_OUTPUT) * pr["out"] / 1e6
    return min(est["usd_max"], max(0.0, usd))


# ------------------------------------------------------------------ R4: keys (macOS Keychain) and the kill switch

def _test_mode() -> bool:
    # tests only (Linux CI has no Keychain): both must be set, and the store is a 0600 file inside ROUTER_HOME
    return os.environ.get("ROUTER_FAKE_KEYCHAIN") == "1" and bool(os.environ.get("ROUTER_HOME"))


def _fake(update=None) -> dict:
    f = home() / "fake_keychain.json"
    d = json.loads(f.read_text()) if f.exists() else {}
    if update:
        update(d)
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(d, fh)
    return d


def key_put(provider: str, secret: str):
    if provider not in PROVIDERS:
        raise Refused(f"unknown provider {provider}")
    secret = secret.strip()
    if not re.fullmatch(r"[A-Za-z0-9._~+/=:\-]{8,4096}", secret):
        raise Refused("that does not look like an API key")
    if _test_mode():
        _fake(lambda d: d.__setitem__(provider, secret))
        return
    if sys.platform != "darwin":
        raise Refused("keys are kept in the macOS Keychain; this is not a Mac")
    # `security -i` reads its command from stdin, so the key is never on a command line (ps shows argv); the key
    # and provider are restricted above to characters that need no quoting
    cmd = f'add-generic-password -U -s "{KEYCHAIN_SERVICE}" -a {provider} -w {secret}\n'
    r = subprocess.run(["/usr/bin/security", "-i"], input=cmd, capture_output=True, text=True, timeout=30)
    if r.returncode != 0 or key_get(provider) != secret:
        raise Refused("the Keychain did not store the key")


def key_get(provider: str) -> str | None:
    if _test_mode():
        return _fake().get(provider)
    if sys.platform != "darwin":
        return None
    r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", provider, "-w"],
                       capture_output=True, text=True, timeout=30)
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def key_delete(provider: str) -> bool:
    if _test_mode():
        had = provider in _fake()
        _fake(lambda d: d.pop(provider, None))
        return had
    if sys.platform != "darwin":
        return False
    r = subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", provider],
                       capture_output=True, text=True, timeout=30)
    return r.returncode == 0


def connect(provider: str, secret: str):
    key_put(provider, secret)
    with locked():
        st = rj("providers.json", {})
        st[provider] = {"connected": iso(), "revoked": None}
        wj("providers.json", st)
    record("connect", provider=provider)


def _revoked(provider: str) -> bool:
    st = rj("providers.json", {}).get(provider)
    return not st or bool(st.get("revoked"))


def _parent_of(pid: int) -> int | None:
    try:
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
        return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _stop(marker: dict) -> bool:
    """Stop the send child of a marker, only if it is still the child of the process that wrote the marker (a pid
    reused after a crash is never touched). The child leads its own process group."""
    pid, parent = marker.get("pid"), marker.get("parent")
    if not (isinstance(pid, int) and isinstance(parent, int)) or _parent_of(pid) != parent:
        return False
    with contextlib.suppress(OSError):
        os.killpg(pid, signal.SIGTERM)
        return True
    return False


def revoke(provider: str) -> dict:
    """Delete the key, stop a send in progress, refuse new sends (until the owner connects again)."""
    stopped = []
    with locked():
        st = rj("providers.json", {})
        st[provider] = {**st.get(provider, {}), "revoked": iso()}
        wj("providers.json", st)
        d = home() / "inflight"
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                m = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if m.get("provider") == provider and _stop(m):
                stopped.append(m.get("job"))
            elif isinstance(m.get("parent"), int) and not _alive(m["parent"]):
                with contextlib.suppress(OSError):
                    f.unlink()             # left by a crashed send
    deleted = key_delete(provider)
    record("revoke", provider=provider, key_deleted=deleted, stopped=len(stopped))
    return {"provider": provider, "key_deleted": deleted, "stopped": stopped}


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def usable(provider: str) -> str:
    if provider not in PROVIDERS:
        raise Refused(f"unknown provider {provider}")
    if _revoked(provider):
        raise Refused(f"{PROVIDERS[provider]['name']} is not connected")
    k = key_get(provider)
    if not k:
        raise Refused(f"{PROVIDERS[provider]['name']} has no key in the Keychain: connect it again")
    return k


# ------------------------------------------------------------------ R5: one stored ask, one yes, one send

def ask(job: str, provider: str, model: str, root, wanted, brief: str, owns: list[str], add_ignored=()) -> dict:
    """Build and keep the ask: the files that leave, what is left out, the brief, where it goes, the worst-case cost.
    Nothing is sent. A standing project list that matches exactly counts as the owner's yes."""
    _job_name(job)
    if provider not in PROVIDERS:
        raise Refused(f"unknown provider {provider}")
    if not isinstance(brief, str) or not brief.strip():
        raise Refused("the brief is empty")
    if len(brief.encode()) > MAX_BRIEF:
        raise Refused(f"the brief is longer than {MAX_BRIEF // 1024} KB")
    why = secret_in(brief, _org_secret_values())
    if why:
        raise Refused(f"the brief {why}: remove it first")
    owns = sorted({o for o in owns if isinstance(o, str) and o and not o.startswith("/") and ".." not in Path(o).parts})
    if not owns:
        raise Refused("the part owns no files, so nothing could come back")
    lst = build_list(root, wanted, add_ignored, reserve_bytes=len(brief.encode()))
    a = {"job": job, "provider": provider, "provider_name": PROVIDERS[provider]["name"], "model": model,
         "files": lst["files"], "left_out": lst["left_out"], "root": lst["root"], "list_id": lst["list_id"],
         "brief": brief, "brief_sha": sha(brief.encode())[:16], "owns": owns,
         "caps": caps(), "spent": spent(job), "add_ignored": sorted(add_ignored), "made": iso()}
    a["estimate"] = estimate(provider, model, in_bytes(a))
    a["ask_sha"] = _ask_sha(a)
    a["agreed"] = "standing" if _standing_match(a) else None
    with locked():
        old = rj(f"asks/{job}.json", None)
        if old and old.get("agreed") and not old.get("sent") and old.get("agreed") != "standing":
            raise Refused("you already said yes to this job's ask and it has not been sent: send it or cancel it "
                          "before asking again")
        wj(f"asks/{job}.json", a)
    if a["agreed"]:
        record("consent", job=job, provider=provider, model=model, list_id=a["list_id"], files=len(a["files"]),
               standing=True)
    return a


def _standing_key(a) -> str:
    return f"{a['root']}|{a['provider']}"


def _ask_sha(a) -> str:
    """One id for everything the owner is shown and agrees to: where, which model, which files (by content), the brief,
    which files may come back, which ignored files were added. Any change = a different ask."""
    files = [[f["path"], f["sha256"], int(f["bytes"])] for f in a["files"]]
    return sha(json.dumps([a["root"], a["provider"], a["model"], files, sha(a["brief"].encode()), a["owns"],
                           sorted(a.get("add_ignored") or []), a.get("left_out") or []], sort_keys=True).encode())[:24]


def _standing_match(a) -> bool:
    s = rj("consent.json", {}).get("standing", {}).get(_standing_key(a))
    return bool(s and s.get("ask_sha") == _ask_sha(a))


def agree(job: str, ask_sha: str, remember_project: bool = False) -> dict:
    """The owner's yes to the ask they saw (one send). ask_sha comes from the ask that was shown; if the stored ask is
    any different now (files, brief, model, provider, owned files, added files), the yes is refused."""
    with locked():
        a = rj(f"asks/{_job_name(job)}.json", None)
        if not a:
            raise Refused("nothing to agree to: make the ask first")
        try:
            now_sha = _ask_sha(a)
        except (KeyError, TypeError, ValueError, AttributeError):
            now_sha = None
        if not isinstance(ask_sha, str) or a.get("ask_sha") != ask_sha or now_sha != ask_sha:
            raise Refused("the ask changed after it was shown to you: look at it again")
        if a.get("sent"):
            raise Refused("this ask was sent already: ask again")
        a["agreed"] = iso()
        wj(f"asks/{job}.json", a)
        if remember_project:
            c = rj("consent.json", {"standing": {}})
            c.setdefault("standing", {})[_standing_key(a)] = {
                "ask_sha": a["ask_sha"], "list_id": a["list_id"], "model": a["model"], "owns": a["owns"],
                "files": [f["path"] for f in a["files"]], "at": iso()}
            wj("consent.json", c)
    record("consent", job=job, provider=a["provider"], model=a["model"], list_id=a["list_id"], files=len(a["files"]),
           standing=remember_project)
    return a


def cancel(job: str) -> bool:
    """Drop this job's stored ask (and any yes not yet used)."""
    with locked():
        f = home() / "asks" / f"{_job_name(job)}.json"
        d = home() / "inflight"
        for m in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                mk = json.loads(m.read_text())
            except (OSError, ValueError):
                continue
            if mk.get("job") == job and isinstance(mk.get("parent"), int) and _alive(mk["parent"]):
                raise Refused("this job is being sent now: revoke the provider to stop it, then cancel")
        cur = rj(f"asks/{job}.json", {}) or {}
        if cur.get("sent") and "result" not in cur and isinstance(cur.get("sent_by"), int) and _alive(cur["sent_by"]):
            raise Refused("this job is being sent now: revoke the provider to stop it, then cancel")
        had = f.exists() and not (rj(f"asks/{job}.json", {}) or {}).get("sent")
        with contextlib.suppress(FileNotFoundError):
            f.unlink()
    record("cancel", job=job)
    return had


def forget_project(root: str, provider: str) -> bool:
    with locked():
        c = rj("consent.json", {"standing": {}})
        had = c.setdefault("standing", {}).pop(f"{str(Path(root).resolve())}|{provider}", None) is not None
        wj("consent.json", c)
    record("forget", provider=provider)
    return had


# ------------------------------------------------------------------ the send (R1 bytes, R2 reserve, R3 reply, R4)

def _base_url(provider: str) -> str:
    t = os.environ.get("ROUTER_TEST_BASE_URL")     # tests only: a loopback proxy, and only in test mode
    if t and _test_mode() and re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}(/[A-Za-z0-9/_\-]*)?", t):
        return t.rstrip("/")
    return PROVIDERS[provider]["base_url"]


SYSTEM = ("You write files for one part of a project. Reply ONLY with whole files, each as a line "
          "'=== FILE: <relative path> ===' followed by its full content. Write only these files: {owns}.")


def in_bytes(a: dict) -> int:
    """Bytes of text the model reads for this ask: system line, brief, file headers and file contents (each byte at
    most one token). The ask screen, the ask and the send all estimate from this one number, so the reserve is never
    more than the cost that was shown (JSON escaping changes the request size, not what the model reads)."""
    sysline = SYSTEM.format(owns=", ".join(a["owns"]))
    heads = sum(len(f"=== FILE: {f['path']} ===\n\n".encode()) for f in a["files"])
    return len(sysline.encode()) + len(a["brief"].encode()) + len("\n\nFiles:\n") + heads \
        + sum(max(0, int(f["bytes"])) for f in a["files"])


def payload(a: dict, contents: dict[str, str]) -> dict:
    files_txt = "".join(f"=== FILE: {f['path']} ===\n{contents[f['path']]}\n" for f in a["files"])
    return {"model": a["model"], "max_tokens": MAX_OUTPUT,
            "messages": [{"role": "system", "content": SYSTEM.format(owns=", ".join(a["owns"]))},
                         {"role": "user", "content": a["brief"] + ("\n\nFiles:\n" + files_txt if files_txt else "")}]}


def _owned(rel: str, pattern: str) -> bool:
    """Segment-wise glob: '*' never crosses '/', so 'src/*' owns src/a.py but not src/x/a.py ('src/**' owns all)."""
    rp, pp = Path(rel).parts, Path(pattern).parts
    if pp and pp[-1] == "**":
        return len(rp) > len(pp) - 1 and all(fnmatch.fnmatchcase(a, b) for a, b in zip(rp, pp[:-1]))
    return len(rp) == len(pp) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(rp, pp))


def parse_reply(text: str, owns: list[str]) -> tuple[dict, list[str]]:
    """Files from the reply that the part owns (owns: exact paths or globs). Everything else is dropped (R3): hidden
    paths, agent/CI/editor config and instruction files come back only when the part owns that exact path. The caller
    writes them with no-follow inside the resolved project folder, after the part's check."""
    got, dropped = {}, []
    blocks = re.split(r"^=== FILE: (.+?) ===[ \t]*$\n?", text, flags=re.M)
    exact = {fold(o) for o in owns}
    for i in range(1, len(blocks) - 1, 2):
        raw, body = blocks[i].strip(), blocks[i + 1]
        rel = "/".join(Path(raw).parts) if raw and not raw.startswith("/") else raw   # './a', 'a//b', 'a/./b' -> 'a/b'
        p = Path(rel)
        if not rel or raw.endswith("/"):
            dropped.append(raw)
            continue
        parts = [fold(x) for x in p.parts]
        hidden_or_config = (parts and (parts[-1] in PROTECTED or any(x in PROTECTED_DIRS for x in parts)
                                       or any(x.startswith(".") for x in parts)
                                       or fnmatch.fnmatchcase(parts[-1], "*instructions*.md")))
        bad = (not rel or p.is_absolute() or ".." in p.parts or "\\" in rel or "\0" in rel
               or any(ord(c) < 32 for c in rel) or bool(rule_out(rel))
               or (hidden_or_config and fold(rel) not in exact)
               or not any(_owned(rel, o) for o in owns))
        if not bad:
            try:
                body.encode("utf-8")
                bad = len(rel.encode()) > 1000 or any(len(x.encode()) > 255 for x in p.parts)
            except UnicodeEncodeError:
                bad = True
        if not bad:
            # two names the Mac disk sees as one, or a file that is also a folder: keep neither
            key = fold(rel)
            got.pop(rel, None)                  # the same name twice: the last copy wins
            clash = [k for k in got if fold(k) == key or fold(k).startswith(key + "/") or key.startswith(fold(k) + "/")]
            if clash:
                for k in clash:
                    got.pop(k)
                    dropped.append(k)
                bad = True
        if bad:
            dropped.append(rel)
        else:
            got[rel] = body
    return got, dropped


def send(job: str, post=None, stamp: dict | None = None) -> dict:
    """Send the stored ask of this job, exactly, once. Returns {files, dropped, usd}; the caller stages the files for
    the part's check (never writes them into the project before the check passes)."""
    with locked():
        a = rj(f"asks/{_job_name(job)}.json", None)
        if not a or not a.get("agreed"):
            raise NotSent("no yes from you for this job")
        if a.get("sent"):
            raise NotSent("this yes was used already: ask again")
        try:
            same = a.get("ask_sha") == _ask_sha(a)
        except (KeyError, TypeError, ValueError, AttributeError):
            same = False
        if not same:
            raise NotSent("the stored ask does not match what you agreed to: ask again")
        if a["agreed"] == "standing" and not _standing_match(a):
            raise NotSent("the remembered project list changed: ask again")
        a["sent"] = iso()                       # one yes, one send, even if the send fails below
        a["sent_id"] = uuid.uuid4().hex         # which send a result belongs to (never another ask's)
        a["sent_by"] = os.getpid()              # cancel waits for this process (marker comes later, after git)
        wj(f"asks/{job}.json", a)
        if stamp is not None:
            stamp["sent_id"] = a["sent_id"]
    key = usable(a["provider"])
    root = Path(a["root"])
    extra = _org_secret_values()
    ignored = _git_ignored(root, [f["path"] for f in a["files"]])
    contents = {}
    for f in a["files"]:                        # R1: re-check every listed file now; changed = new ask
        data, why = check_file(root, f["path"], ignored, a.get("add_ignored", []), extra)
        if why or sha(data) != f["sha256"] or len(data) != f["bytes"]:
            raise Refused(f"{f['path']} changed since you agreed ({why or 'new content'}): ask again")
        contents[f["path"]] = data.decode("utf-8")
    body = json.dumps(payload(a, contents)).encode()
    est = estimate(a["provider"], a["model"], in_bytes(a))
    rid = reserve(a["job"], est["usd_max"])
    settled = False
    d = home() / "inflight"
    d.mkdir(mode=0o700, exist_ok=True)
    marker = d / f"{rid}.json"
    marker.write_text(json.dumps({"pid": None, "parent": os.getpid(), "job": job, "provider": a["provider"]}))
    try:
        record("send", job=job, provider=a["provider"], model=a["model"], list_id=a["list_id"],
               files=[f["path"] for f in a["files"]], bytes=len(body), reserved_usd=est["usd_max"])
        url = _base_url(a["provider"]) + "/chat/completions"
        try:
            reply = post(url, key, body) if post else _post(url, key, body, marker, a["provider"])
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                record("auth_refused", provider=a["provider"], code=e.code)
                raise Refused(f"{PROVIDERS[a['provider']]['name']} refused the key ({e.code}); nothing else was "
                              "tried. Connect it again or choose another provider.")
            raise Refused(_http_words(PROVIDERS[a['provider']]['name'], e.code))
        except TimeoutError:
            raise Refused(f"{PROVIDERS[a['provider']]['name']} did not answer in time")
        except (urllib.error.URLError, OSError) as e:
            if str(e) == "the send was stopped":
                raise Refused("the send was stopped")
            raise Refused(f"could not reach {PROVIDERS[a['provider']]['name']}: check the internet connection")
        if not isinstance(reply, dict):
            raise Refused("the provider's answer was not understood")
        usd = cost(reply, prices()[f"{a['provider']}/{a['model']}"], est)
        settle(rid, job, usd)
        settled = True
        try:
            text = reply["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            text = ""
        got, dropped = parse_reply(text if isinstance(text, str) else "", a["owns"])
        record("reply", job=job, provider=a["provider"], files=sorted(got), dropped=len(dropped), usd=round(usd, 6))
        return {"files": got, "dropped": dropped, "usd": round(usd, 6)}
    finally:
        if not settled:
            release(rid, job)
        with contextlib.suppress(OSError):
            marker.unlink()


def _http_words(name: str, code: int) -> str:
    if code == 429:
        return f"{name} said too many requests or your account's limit is reached (429): try again later"
    if code in (400, 404, 422):
        return f"{name} did not accept the request ({code}): check the model name and the price you set for it"
    if code == 402:
        return f"{name} says your account has no credit left (402)"
    if 300 <= code < 400:
        return f"{name} tried to send the request elsewhere ({code}); Turtle does not follow that"
    if code >= 500:
        return f"{name} had a problem on its side ({code}): try again later"
    return f"{name} answered with an error ({code})"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirects are not followed", headers, fp)


def _post(url: str, key: str, body: bytes, marker: Path, provider: str) -> dict:
    """The HTTP call runs in a child process (its own process group), so revoke can stop it without touching the
    caller (which may be the Turtle's own loop). The key and body go to the child on stdin, never its command line."""
    child = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "_post"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    with locked():
        m = json.loads(marker.read_text())
        marker.write_text(json.dumps({**m, "pid": child.pid}))
        if _revoked(provider):                 # a revoke between the key read and now: stop before anything leaves
            child.kill()
            child.wait()
            raise OSError("the send was stopped")
    try:
        out, _ = child.communicate(json.dumps({"url": url, "key": key, "body": body.decode()}).encode(),
                                   timeout=SEND_TIMEOUT + 30)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
        raise TimeoutError("no answer in time")
    if child.returncode != 0:
        raise OSError("the send was stopped" if child.returncode < 0 else "the send failed")
    try:
        r = json.loads(out or b"{}")
    except ValueError:
        raise OSError("the send failed")
    if "http_error" in r:
        raise urllib.error.HTTPError(url, int(r["http_error"]), "refused", None, None)
    if "error" in r:
        raise OSError(r["error"])
    return r.get("reply")


def _post_child() -> int:
    a = json.loads(sys.stdin.buffer.read())
    req = urllib.request.Request(a["url"], data=a["body"].encode(), method="POST",
                                 headers={"Authorization": f"Bearer {a['key']}", "Content-Type": "application/json"})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=SEND_TIMEOUT) as r:     # https provider URLs; tests: loopback
            out = {"reply": json.loads(r.read(8 * 1024 * 1024))}
    except urllib.error.HTTPError as e:
        out = {"http_error": e.code}
    except (urllib.error.URLError, OSError, ValueError) as e:
        out = {"error": str(getattr(e, "reason", e))[:200]}
    sys.stdout.write(json.dumps(out))
    return 0


# ------------------------------------------------------------------ CLI

def status() -> dict:
    st = rj("providers.json", {})
    return {"providers": [{"id": p, "name": v["name"], "connected": not _revoked(p),
                           "since": (st.get(p) or {}).get("connected")} for p, v in PROVIDERS.items()],
            "not_offered": NOT_OFFERED, "caps": caps(), "spent": spent(), "prices": prices(),
            "standing": rj("consent.json", {}).get("standing", {}),
            "waiting": _waiting()}


def _waiting() -> int:
    try:
        return sum(1 for a in asks()["asks"] if not a.get("sent"))
    except Exception:
        return 0


def _live(a: dict) -> dict:
    """What the ask screen shows next to the stored ask: today's caps, spend, estimate and connection, and the one
    reason (if any) a send would be refused now. Display only: send() checks everything again."""
    c, s = caps(), spent(a["job"])
    live = {"caps": c, "spent": s, "connected": not _revoked(a["provider"]), "blocked": None}
    try:
        live["estimate"] = estimate(a["provider"], a["model"], in_bytes(a))
    except Refused as e:
        live["estimate"], live["blocked"] = None, str(e)
    if live["blocked"]:
        pass
    elif not live["connected"]:
        live["blocked"] = f"{a['provider_name']} is not connected"
    elif "job_usd" not in c or "week_usd" not in c:
        live["blocked"] = "set a spend cap per job and per week first"
    elif s["damaged"]:
        live["blocked"] = "the spend record has a line Turtle can't read"
    elif s["job_usd"] + live["estimate"]["usd_max"] > c["job_usd"]:
        live["blocked"] = "this would pass the cap for this job"
    elif s["week_usd"] + live["estimate"]["usd_max"] > c["week_usd"]:
        live["blocked"] = "this would pass the weekly cap"
    if a.get("agreed") == "standing" and not _standing_match(a):
        live["blocked"] = "the remembered project list changed: ask again"
    return live


def _load_ask(f: Path) -> dict | None:
    """One stored ask as the screen sees it, or None when it can't be read (shape checked; ask id recomputed)."""
    try:
        a = json.loads(f.read_text())
        _job_name(a["job"])
        ok = (f.stem == a["job"] and isinstance(a.get("brief"), str) and isinstance(a.get("model"), str)
              and isinstance(a.get("files"), list) and isinstance(a.get("owns"), list) and a["owns"]
              and all(isinstance(o, str) for o in a["owns"])
              and isinstance(a.get("add_ignored", []), list)
              and all(isinstance(x, dict) and isinstance(x.get("path"), str) and isinstance(x.get("bytes"), int)
                      and x["bytes"] >= 0 for x in a["files"]))
        if not ok:
            return None
        a["provider_name"] = PROVIDERS[a["provider"]]["name"]
        a["made"] = a["made"] if isinstance(a.get("made"), str) else ""
        a["unreadable"] = a.get("ask_sha") != _ask_sha(a)
        return a
    except Exception:
        return None


def _with_live(a: dict) -> dict:
    try:
        a["live"] = _live(a)
    except Exception:
        a["live"] = {"blocked": "Turtle can't read this ask", "estimate": None}
    if a["unreadable"]:
        a["live"]["blocked"] = "this ask was changed after Turtle made it: cancel it"
    return a


def asks() -> dict:
    """Every stored ask, newest first, each with its live block. Sent asks stay listed (newest SENT_SHOWN)."""
    d = home() / "asks"
    out = [a for a in (_load_ask(f) for f in (sorted(d.glob("*.json")) if d.is_dir() else [])) if a]
    out.sort(key=lambda a: a["made"], reverse=True)       # one bad file never hides the rest (or the revoke button)
    waiting = [a for a in out if not a.get("sent")]
    return {"asks": [_with_live(a) for a in waiting + [a for a in out if a.get("sent")][:SENT_SHOWN]]}


def show(job: str) -> dict:
    f = home() / "asks" / f"{_job_name(job)}.json"
    if not f.exists():
        raise Refused("no ask for this job")
    a = _load_ask(f)
    if not a:
        raise Refused("Turtle can't read this ask: cancel it")
    return _with_live(a)


def stage(job: str, got: dict) -> str:
    """Write the reply's files into the router's own staging folder (never the project): fresh folder, no links
    followed, nothing outside it. The part's check runs on these before anything joins the project (caller)."""
    base = home() / "staged"
    if base.is_symlink():
        raise Refused(f"{base} is a link: nothing is staged")
    base.mkdir(mode=0o700, exist_ok=True)
    d = base / _job_name(job)
    for old in base.glob(f".{job}~*"):         # left by a staging that was killed ('~' is not in job names)
        if old.is_symlink() or not old.is_dir():
            old.unlink()
        else:
            shutil.rmtree(old, ignore_errors=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{job}~", dir=base))
    try:
        _stage_into(tmp, got)
        if d.is_symlink() or d.is_file():
            d.unlink()
        elif d.exists():
            shutil.rmtree(d)
        os.rename(tmp, d)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return str(d)


def _stage_into(d: Path, got: dict):
    for rel, body in sorted(got.items()):
        parts = Path(rel).parts
        cur = d
        for x in parts[:-1]:
            cur = cur / x
            if cur.is_symlink():
                raise Refused(f"{rel}: a link inside the staging folder")
            cur.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(cur / parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)


def send_and_stage(job: str) -> dict:
    """send(job) + stage the reply; the outcome (or the reason it failed) is kept on the ask for the ask screen."""
    stamp = {}
    try:
        r = send(job, stamp=stamp)
    except NotSent:
        raise                                   # this call sent nothing: an earlier result stays as it is
    except Refused as e:
        r = {"error": str(e)}
    if "error" in r:
        res = {"error": r["error"], "at": iso()}
    else:
        res = {"files": sorted(r["files"]), "dropped": r["dropped"], "usd": r["usd"], "at": iso()}
        try:
            cur = rj(f"asks/{_job_name(job)}.json", None) or {}
            if cur.get("sent_id") != stamp.get("sent_id"):
                raise Refused("the ask was replaced while this send ran")
            res["staged"] = stage(job, r["files"])
        except Exception as e:                  # the answer is paid for: say so plainly, keep nothing half-written
            res = {"error": f"the answer came back (${r['usd']:.2f}) but Turtle could not keep its files "
                            f"({e if isinstance(e, Refused) else type(e).__name__}); nothing was written", "usd": r["usd"],
                   "at": iso()}
    with locked():
        a = rj(f"asks/{_job_name(job)}.json", None)
        if a and a.get("sent") and a.get("sent_id") == stamp.get("sent_id"):
            a["result"] = res
            wj(f"asks/{job}.json", a)
    if "error" in res:
        raise Refused(res["error"])
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(prog="organism router", description=__doc__.split("\n")[0])
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    c = sub.add_parser("connect", help="store an API key (read from stdin, never an argument)")
    c.add_argument("provider", choices=sorted(PROVIDERS))
    r = sub.add_parser("revoke")
    r.add_argument("provider", choices=sorted(PROVIDERS))
    cp = sub.add_parser("cap")
    cp.add_argument("--job", type=float)
    cp.add_argument("--week", type=float)
    pp = sub.add_parser("price", help="USD per million tokens, from the provider's price page")
    pp.add_argument("provider", choices=sorted(PROVIDERS))
    pp.add_argument("model")
    pp.add_argument("--in", dest="pin", type=float, required=True)
    pp.add_argument("--out", dest="pout", type=float, required=True)
    fl = sub.add_parser("files", help="show exactly what would leave (nothing is sent)")
    fl.add_argument("root")
    fl.add_argument("paths", nargs="+")
    fl.add_argument("--add-ignored", action="append", default=[])
    fg = sub.add_parser("forget", help="drop a remembered project list")
    fg.add_argument("root")
    fg.add_argument("provider", choices=sorted(PROVIDERS))
    sub.add_parser("asks", help="every stored ask, newest first, with what a send would cost now")
    sh = sub.add_parser("show", help="one job's ask")
    sh.add_argument("job")
    ak = sub.add_parser("ask", help="make the ask for one part (nothing is sent; the brief is read from stdin)")
    ak.add_argument("job")
    ak.add_argument("--provider", required=True, choices=sorted(PROVIDERS))
    ak.add_argument("--model", required=True)
    ak.add_argument("--root", required=True)
    ak.add_argument("--owns", action="append", required=True, help="a file or glob the reply may write (repeat)")
    ak.add_argument("--add-ignored", action="append", default=[])
    ak.add_argument("paths", nargs="+")
    ag = sub.add_parser("agree", help="your yes to the ask you saw (one send)")
    ag.add_argument("job")
    ag.add_argument("--ask-sha", required=True)
    ag.add_argument("--remember", action="store_true", help="also remember this exact list for the project")
    cn = sub.add_parser("cancel")
    cn.add_argument("job")
    sd = sub.add_parser("send", help="send an agreed ask once; the reply's files are staged, not written")
    sd.add_argument("job")
    argv = list(sys.argv[1:] if argv is None else argv)
    want_json = bool(argv) and (argv[0] == "--json" or argv[-1] == "--json")   # first or last (the app puts it last)
    if want_json:
        argv = argv[1:] if argv[0] == "--json" else argv[:-1]
    a = ap.parse_args(argv)
    a.json = want_json
    try:
        if a.cmd == "status":
            out = status()
        elif a.cmd == "connect":
            connect(a.provider, sys.stdin.readline())
            out = {"connected": a.provider}
        elif a.cmd == "revoke":
            out = revoke(a.provider)
        elif a.cmd == "cap":
            out = set_caps(a.job, a.week)
        elif a.cmd == "price":
            set_price(a.provider, a.model, a.pin, a.pout)
            out = {"price": f"{a.provider}/{a.model}", "in": a.pin, "out": a.pout}
        elif a.cmd == "files":
            out = build_list(a.root, a.paths, a.add_ignored)
        elif a.cmd == "forget":
            out = {"forgot": forget_project(a.root, a.provider)}
        elif a.cmd == "asks":
            out = asks()
        elif a.cmd == "show":
            out = show(a.job)
        elif a.cmd == "ask":
            brief = sys.stdin.read(MAX_BRIEF + 1)
            out = ask(a.job, a.provider, a.model, a.root, a.paths, brief, a.owns, a.add_ignored)
        elif a.cmd == "agree":
            out = agree(a.job, a.ask_sha, a.remember)
        elif a.cmd == "cancel":
            out = {"cancelled": cancel(a.job)}
        else:
            out = send_and_stage(a.job)
    except Refused as e:
        print(json.dumps({"error": str(e)}) if a.json else f"router: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(_post_child() if sys.argv[1:] == ["_post"] else main())
