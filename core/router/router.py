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
Prices (owner 2026-12-23): never typed. Connect checks the key by reading the provider's model list; OpenRouter's
list carries prices, the others' prices come from lib/install/model_prices.json (dated, updated each release). Lists
are read again after PRICE_MAX_AGE (on an ask, or `prices refresh`); a model with no known price is not sent.
Keys live in the macOS Keychain, never in files, logs or command lines: with the Mac app as the app's own items (handed to a
command on stdin, --keys-stdin; 0.1.8-test.6), with the toolkit alone as items of service "Coherent Turtle router".
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import fnmatch
import hashlib
import http.client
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
import urllib.parse
import urllib.request
from pathlib import Path

KEYCHAIN_SERVICE = "Coherent Turtle router"   # the /usr/bin/security items (toolkit alone; before 0.1.8-test.6)
Toolkit_INPUT_MAX = 8192      # the most stdin bytes the app passes (TurtleCore Toolkit.inputMax)
# OpenAI-compatible chat endpoints. Nobody types a price (owner 2026-12-23): on connect the key is checked by reading
# the provider's model list. OpenRouter's list carries its prices ("api"); OpenAI, Anthropic and Google list models
# without prices, so their prices come from the table shipped with each release (lib/install/model_prices.json,
# "list", with its date and source page). A model without a known price can't be estimated, so it isn't sent.
PROVIDERS = {
    "openrouter": {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "prices": "api",
                   "key_url": "https://openrouter.ai/api/v1/key",           # the models list is public: check the key
                   "models_url": "https://openrouter.ai/api/v1/models"},
    "openai": {"name": "OpenAI (API key)", "base_url": "https://api.openai.com/v1", "prices": "list",
               "models_url": "https://api.openai.com/v1/models"},
    "anthropic": {"name": "Anthropic (API key)", "base_url": "https://api.anthropic.com/v1", "prices": "list",
                  "models_url": "https://api.anthropic.com/v1/models?limit=1000"},
    "google": {"name": "Google AI Studio (API key)", "prices": "list",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "models_url": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"},
}
PRICE_MAX_AGE = 24 * 3600      # prices are read again when older than this (on an ask, and when the app's settings open)
PRICE_STALE_LIMIT = 7 * 86400  # prices from the provider older than this that can't be read again = no send
FETCH_TIMEOUT = 30             # seconds per model-list request
FETCH_MAX = 32 * 1024 * 1024   # bytes per model-list answer
FETCH_PAGES = 20
LIST_MAX_AGE_DAYS = 180       # the shipped table older than this (Turtle not updated) = its prices are not used
PRICE_STORE = "model_prices.json"   # read from the providers; the old hand-typed prices.json is never read
LIST_TABLE = Path(__file__).resolve().parents[2] / "lib" / "install" / "model_prices.json"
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


# ------------------------------------------------------------------ prices: read from the providers, never typed

def price_store() -> dict:
    """{provider: {"source": "api"|"list", "checked_at", "t", "models": {id: price or {}}, "error", "error_at"}}"""
    s = rj(PRICE_STORE, {})
    return s if isinstance(s, dict) else {}


def model_key(provider: str, model: str) -> str:
    """How a model id is matched against the shipped table. Lowercase always. Google: the API lists "models/<id>",
    chat uses "<id>", so the prefix is dropped. Anthropic: the page writes display names ("Opus N.M"); the API writes
    "claude-opus-N-M", a dated snapshot "claude-opus-N-M-YYYYMMDD" (same model, same rate) or an alias ending "-0",
    and some tools write "claude-opus-N.M": dots become hyphens and a -YYYYMMDD, -latest or trailing -0 is dropped.
    OpenAI ids are matched exactly (a dated OpenAI snapshot can have another rate, so it is not guessed)."""
    k = (model or "").strip().lower()
    if provider == "google" and k.startswith("models/"):
        k = k[len("models/"):]
    if provider == "anthropic":
        k = k.replace(".", "-")
        k = re.sub(r"-(?:\d{8}|latest)$", "", k)
        k = re.sub(r"(?<=\d)-0$", "", k)
    return k


_TABLE: dict = {}


def list_table() -> dict:
    """The shipped table, indexed: {"as_of", "providers": {provider: {"source", "rows": {key: row}}}}. A damaged or
    missing table = no listed prices (those models are refused, never guessed)."""
    if _TABLE.get("path") == str(LIST_TABLE):
        return _TABLE["t"]
    out = {"as_of": None, "providers": {}}
    try:
        d = json.loads(LIST_TABLE.read_text())
        out["as_of"] = d["as_of"] if isinstance(d.get("as_of"), str) else None
        for prov, v in (d.get("providers") or {}).items():
            rows = {}
            for r in v.get("models") or []:
                row = _row(r)
                if row and isinstance(r.get("id"), str):
                    rows[model_key(prov, r["id"])] = row
            out["providers"][prov] = {"source": v.get("source"), "rows": rows}
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        out = {"as_of": None, "providers": {}}
    _TABLE.update(path=str(LIST_TABLE), t=out)
    return out


def _rate(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and 0 <= f <= 100000 else None


def _row(r) -> dict | None:
    """A table row {in, out, [long: {over, in, out} | [...]], [changes: [{from, in, out, [long]}]]} in USD per million,
    checked; None when any part of it can't be read (then the model has no price, never a partial one)."""
    if not isinstance(r, dict):
        return None
    pin, pout = _rate(r.get("in")), _rate(r.get("out"))
    long = _tiers(r.get("long"))
    if pin is None or pout is None or long is None:
        return None
    out = {"in": pin, "out": pout, "long": long}
    ch = []
    for c in r.get("changes") or []:
        cin, cout = _rate((c or {}).get("in")), _rate((c or {}).get("out"))
        clong = _tiers(c.get("long", r.get("long"))) if isinstance(c, dict) else None
        if not (isinstance(c, dict) and isinstance(c.get("from"), str)
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["from"])) or cin is None or cout is None or clong is None:
            return None
        ch.append({"from": c["from"], "in": cin, "out": cout, "long": clong})
    if ch:
        out["changes"] = sorted(ch, key=lambda c: c["from"])
    return out


def _tiers(v) -> list | None:
    """Long-prompt rates: the whole request is charged at {in, out} when the prompt is over `over` tokens."""
    if v is None:
        return []
    out = []
    for t in (v if isinstance(v, list) else [v]):
        over = t.get("over") if isinstance(t, dict) else None
        tin, tout = _rate((t or {}).get("in")), _rate((t or {}).get("out"))
        if not isinstance(over, int) or isinstance(over, bool) or over < 0 or tin is None or tout is None:
            return None
        out.append({"over": over, "in": tin, "out": tout})
    return sorted(out, key=lambda t: t["over"])


def _per_m(per_token) -> float | None:
    """OpenRouter writes USD per token as a string; we keep USD per million."""
    f = _rate(per_token)
    return None if f is None else round(f * 1e6, 9)


def parse_models(provider: str, pages: list) -> dict:
    """The provider's model list -> {model id: price (api) or {} (listed, price from the table)}. Raises ValueError
    when the answer does not have the documented shape."""
    models = {}
    for page in pages:
        if not isinstance(page, dict):
            raise ValueError("not an object")
        items = page.get("models") if provider == "google" else page.get("data")
        if not isinstance(items, list):
            raise ValueError("no model list")
        for m in items:
            if not isinstance(m, dict):
                continue
            mid = m.get("name") if provider == "google" else m.get("id")
            if not isinstance(mid, str) or not re.fullmatch(r"[A-Za-z0-9._:/~\-]{1,200}", mid):
                continue
            if provider == "google" and mid.startswith("models/"):
                mid = mid[len("models/"):]
            models[mid] = _api_price(m.get("pricing")) if provider == "openrouter" else {}
    return models


def _api_price(p) -> dict:
    """OpenRouter's pricing block -> {in, out, long, [per_request]} per million, or {"in": None} when the price is
    missing, "-1" or unreadable (unknown, never free). Overrides with min_prompt_tokens are long-prompt tiers;
    they are taken to start AT min_prompt_tokens (one token early is the safe side)."""
    if not isinstance(p, dict):
        return {"in": None, "out": None}
    pin, pout = _per_m(p.get("prompt")), _per_m(p.get("completion"))
    if pin is None or pout is None:
        return {"in": None, "out": None}
    long, other = [], []
    for o in p.get("overrides") or []:
        if not isinstance(o, dict):
            return {"in": None, "out": None}
        mt = o.get("min_prompt_tokens")
        oin, oout = _per_m(o.get("prompt", p.get("prompt"))), _per_m(o.get("completion", p.get("completion")))
        if oin is None or oout is None or (mt is not None and (not isinstance(mt, int) or isinstance(mt, bool)
                                                                or mt < 1)):
            return {"in": None, "out": None}
        (long if mt is not None else other).append({"over": (mt or 1) - 1, "in": oin, "out": oout})
    # rates by time of day or weekday (utc_start/utc_end, utc_days): the dearest one is taken, every time (safe side)
    for o in other:
        pin, pout = max(pin, o["in"]), max(pout, o["out"])
    for t in long:
        for o in other:
            t["in"], t["out"] = max(t["in"], o["in"]), max(t["out"], o["out"])
    out = {"in": pin, "out": pout, "long": sorted(long, key=lambda t: t["over"])}
    req = _rate(p.get("request"))
    if p.get("request") not in (None, "", "0", 0) and req is None:
        return {"in": None, "out": None}
    if req:
        out["per_request"] = req
    return out


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(now()))


def price_of(provider: str, model: str) -> dict:
    """The price a send of this model is estimated and charged at: {in, out, long, [per_request], source, checked_at |
    as_of, [next_change]}. No price = Refused with the reason in plain words (R2: no estimate, no send)."""
    if provider not in PROVIDERS:
        raise Refused(f"unknown provider {provider}")
    name = PROVIDERS[provider]["name"]
    st = price_store().get(provider)
    if not isinstance(st, dict) or not isinstance(st.get("models"), dict) or not isinstance(st.get("t"), (int, float)):
        raise Refused(f"Turtle has not read {name}'s models and prices yet: connect it, or check prices now")
    if PROVIDERS[provider]["prices"] == "api":
        m = st["models"].get(model)
        if m is None:
            raise Refused(f"{name} does not list a model called {model}: check the model name")
        if not isinstance(m, dict) or _rate(m.get("in")) is None or _rate(m.get("out")) is None \
                or _tiers(m.get("long")) is None:
            raise Refused(f"{name} gives no price for {model}, so the most it could cost can't be worked out; "
                          "it is not sent")
        age = now() - st["t"]
        if age > PRICE_STALE_LIMIT:
            raise Refused(f"{name}'s prices were last read {int(age // 86400)} days ago and could not be read again: "
                          "check prices now before sending")
        pr = {"in": float(m["in"]), "out": float(m["out"]), "long": _tiers(m.get("long")), "source": "api",
              "checked_at": st.get("checked_at")}
        if _rate(m.get("per_request")):
            pr["per_request"] = _rate(m["per_request"])
        return pr
    key = model_key(provider, model)
    if key not in {model_key(provider, x) for x in st["models"]}:
        raise Refused(f"{name} does not list a model called {model} for this key: check the model name")
    tab = list_table()
    try:
        age_days = (time.mktime(time.strptime(_today(), "%Y-%m-%d"))
                    - time.mktime(time.strptime(tab["as_of"] or "", "%Y-%m-%d"))) / 86400
    except ValueError:
        age_days = math.inf
    if age_days > LIST_MAX_AGE_DAYS:
        raise Refused(f"the prices listed with this version of Turtle for {name} are from {tab['as_of'] or 'an unknown day'}, "
                      f"over {LIST_MAX_AGE_DAYS} days old, so they are not used: update Turtle to send to {name}")
    row = (tab["providers"].get(provider) or {}).get("rows", {}).get(key)
    if not row:
        raise Refused(f"Turtle has no listed price for {name}'s {model} ({name} does not give prices to apps), so the "
                      "most it could cost can't be worked out; it is not sent")
    cur, nxt = {k: row[k] for k in ("in", "out", "long")}, None
    for c in row.get("changes", []):
        if c["from"] <= _today():
            cur = {k: c[k] for k in ("in", "out", "long")}
        elif nxt is None:
            nxt = c
    pr = {**cur, "source": "list", "as_of": tab["as_of"]}
    if nxt:
        pr["next_change"] = {"from": nxt["from"], "in": nxt["in"], "out": nxt["out"]}
    return pr


def _rates_for(pr: dict, tokens_in: float) -> tuple[float, float]:
    """The rates a request with this many prompt tokens is charged at (the highest long tier it passes)."""
    rin, rout = pr["in"], pr["out"]
    for t in pr.get("long") or []:
        if tokens_in > t["over"]:
            rin, rout = t["in"], t["out"]
    return rin, rout


def _estimate(provider: str, model: str, in_bytes: int) -> tuple[dict, dict]:
    pr = price_of(provider, model)
    tin = in_bytes + 2000
    # worst case over every rate a prompt of up to tin tokens could be charged at (a long tier is normally dearer;
    # if one were cheaper, a shorter prompt would cost more, and that is the case reserved)
    cands = [(pr["in"], pr["out"])] + [(t["in"], t["out"]) for t in pr.get("long") or [] if tin > t["over"]]
    usd = max(tin * a / 1e6 + MAX_OUTPUT * b / 1e6 for a, b in cands) + pr.get("per_request", 0.0)
    return {"tokens_in_max": tin, "tokens_out_max": MAX_OUTPUT, "usd_max": round(usd, 4)}, pr


def estimate(provider: str, model: str, in_bytes: int) -> dict:
    """Worst case: every byte one token in, MAX_OUTPUT tokens out. No price = no estimate = no send (R2)."""
    return _estimate(provider, model, in_bytes)[0]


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
    tin = n("prompt_tokens", est["tokens_in_max"])
    rin, rout = _rates_for(pr, tin)          # a prompt over a long-prompt threshold is charged at that tier, all of it
    usd = tin * rin / 1e6 + n("completion_tokens", MAX_OUTPUT) * rout / 1e6 + pr.get("per_request", 0.0)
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


# 0.1.8-test.6 (keys out of a task's reach): with the Mac app the keys are the APP's Keychain items, made by the signed
# app itself (only it may read them without asking the person); the app hands a command the one key it needs on stdin
# (--keys-stdin) and this module never runs /usr/bin/security (whose own items any process of the user could read, and
# which a task's sandbox may not run). Without the app (the toolkit alone on a Mac) the older /usr/bin/security items
# are used, never from inside a task. `router keys legacy` gives the app those older items once, then forgets them.
_SUPPLIED: dict = {}


def app_keys() -> bool:
    """The Mac app runs this command (Toolkit sets TURTLE_KEYS=app): the app holds the keys."""
    return os.environ.get("TURTLE_KEYS") == "app"


def _in_task() -> bool:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "turtle"))
    import owner_seal              # noqa: E402
    return owner_seal.in_session()


def supply_keys(raw: str) -> None:
    """--keys-stdin: one JSON line {"keys": {"<provider>": "<key>"}} from the app (never an argument or a file)."""
    try:
        d = json.loads(raw or "{}")
    except ValueError:
        raise Refused("the keys from the app could not be read")
    keys = d.get("keys") if isinstance(d, dict) else None
    if not isinstance(keys, dict):
        raise Refused("the keys from the app could not be read")
    for prov, k in keys.items():
        if prov in PROVIDERS and isinstance(k, str):
            _SUPPLIED[prov] = _clean_key(k)


WIN = sys.platform == "win32"


def _winsecret():
    """lib/win/winsecret.py: Credential Manager (the Windows counterpart of the /usr/bin/security items)."""
    p = str(Path(__file__).resolve().parents[2] / "lib" / "win")
    if p not in sys.path:
        sys.path.append(p)
    import winsecret
    return winsecret


def _target(provider: str) -> str:
    return f"{KEYCHAIN_SERVICE}/{provider}"


def _security_ok() -> bool:
    return sys.platform in ("darwin", "win32") and not app_keys() and not _in_task()


def key_put(provider: str, secret: str):
    if provider not in PROVIDERS:
        raise Refused(f"unknown provider {provider}")
    secret = _clean_key(secret)
    if _test_mode():
        _fake(lambda d: d.__setitem__(provider, secret))
        return
    if sys.platform in ("darwin", "win32") and _in_task():
        raise Refused("keys are connected by you in Settings, not by a task")
    if app_keys():
        return                     # the app keeps it in its own Keychain item after this command says it is good
    if WIN:
        # Windows Credential Manager (this PC only, no prompt). A task in a Windows jail cannot read it (measured, W5);
        # an UNJAILED process of the person can, so turns must run jailed on Windows (W4 gate) before this is relied on
        try:
            _winsecret().cred_put(_target(provider), secret.encode())
        except ValueError:
            raise Refused("that key is longer than Windows Credential Manager keeps (2560 bytes)")
        except OSError as e:
            raise Refused(f"Windows Credential Manager did not store the key ({e.strerror or e})")
        if key_get(provider) != secret:
            raise Refused("Windows Credential Manager did not store the key")
        return
    if sys.platform != "darwin":
        raise Refused("keys are kept in the macOS Keychain or Windows Credential Manager; this is neither")
    # `security -i` reads its command from stdin, so the key is never on a command line (ps shows argv); the key
    # and provider are restricted above to characters that need no quoting
    cmd = f'add-generic-password -U -s "{KEYCHAIN_SERVICE}" -a {provider} -w {secret}\n'
    r = subprocess.run(["/usr/bin/security", "-i"], input=cmd, capture_output=True, text=True, timeout=30)
    if r.returncode != 0 or key_get(provider) != secret:
        raise Refused("the Keychain did not store the key")


def key_get(provider: str) -> str | None:
    if provider in _SUPPLIED:
        return _SUPPLIED[provider]
    if _test_mode():
        return _fake().get(provider)
    return _legacy_get(provider) if _security_ok() else None


def key_delete(provider: str) -> bool:
    if _test_mode():
        had = provider in _fake()
        _fake(lambda d: d.pop(provider, None))
        return had
    if sys.platform not in ("darwin", "win32") or _in_task():
        return False
    if app_keys():                 # the app deletes its own item; an older /usr/bin/security one goes too
        _legacy_delete(provider)
        return True
    return _legacy_delete(provider)


def _legacy_get(provider: str) -> str | None:
    if WIN:
        try:
            v = _winsecret().cred_get(_target(provider))
        except OSError as e:           # e.g. a logon without a credential store (SSH, scheduled task): say why
            print(f"router: Windows Credential Manager could not be read ({e.strerror or e})", file=sys.stderr)
            return None
        if not v:
            return None
        try:                           # an item edited in Windows' own screen may come back as UTF-16 or anything:
            return _clean_key(v.decode("utf-8"))      # never hand on bytes that are not a key (review W5 m2)
        except (UnicodeDecodeError, Refused):
            print("router: the stored key is not in Turtle's format; connect it again in Settings", file=sys.stderr)
            return None
    r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", provider, "-w"],
                       capture_output=True, text=True, timeout=30)
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def legacy_keys(forget: bool = False) -> dict:
    """`router keys legacy`: the keys kept by builds before 0.1.8-test.6 (/usr/bin/security items), for the app to keep
    as its own items; --forget then deletes them. Only for the app, on a Mac, never from inside a task."""
    if _in_task():
        raise Refused("keys are handed over by the app, not by a task")
    if _test_mode():
        d = dict(_fake())
        if forget:
            _fake(lambda x: x.clear())
            return {"forgotten": sorted(d)}
        return {"keys": d}
    if sys.platform not in ("darwin", "win32"):
        return {"forgotten": []} if forget else {"keys": {}}
    if forget:
        return {"forgotten": [p for p in sorted(PROVIDERS) if _legacy_delete(p)]}
    out = {}
    for p in sorted(PROVIDERS):
        k = _legacy_get(p)
        if k:
            out[p] = k
    return {"keys": out}


def _legacy_delete(provider: str) -> bool:
    if WIN:
        try:
            return _winsecret().cred_delete(_target(provider))
        except OSError as e:
            raise Refused(f"Windows Credential Manager did not delete the key ({e.strerror or e})")
    if sys.platform != "darwin":
        return False
    r = subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", provider],
                       capture_output=True, text=True, timeout=30)
    return r.returncode == 0


def _clean_key(secret: str) -> str:
    secret = (secret or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._~+/=:\-]{8,4096}", secret):
        raise Refused("that does not look like an API key")
    return secret


def connect(provider: str, secret: str) -> dict:
    """Check the key FIRST (the provider's model list must answer with it), then keep it. A refused or unchecked key
    is never stored and never shows as connected; an earlier key and state stay as they were. The list read here
    gives the models and (OpenRouter) their prices."""
    if provider not in PROVIDERS:
        raise Refused(f"unknown provider {provider}")
    secret = _clean_key(secret)
    t0 = now()
    models = fetch_models(provider, secret)
    with locked():
        st = rj("providers.json", {})
        rt = (st.get(provider) or {}).get("revoked_t")
        if isinstance(rt, (int, float)) and rt >= t0:     # revoked while the key was being checked: the revoke wins
            raise Refused(f"{PROVIDERS[provider]['name']} was revoked while the key was being checked: nothing was saved")
        key_put(provider, secret)
        st[provider] = {"connected": iso(), "revoked": None}
        wj("providers.json", st)
        _keep_models(provider, models)
    record("connect", provider=provider, models=len(models))
    return {"connected": provider, "models": len(models), "key_kept_by": "app" if app_keys() else "toolkit"}


# ------------------------------------------------------------------ reading model lists (the key only in headers)

def _test_base() -> str | None:
    t = os.environ.get("ROUTER_TEST_BASE_URL")     # tests only: a loopback proxy, and only in test mode
    if t and _test_mode() and re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}(/[A-Za-z0-9/_\-]*)?", t):
        return t.rstrip("/")
    return None


def _list_urls(provider: str) -> tuple[str | None, str]:
    """(key-check URL or None, model-list URL)."""
    p, tb = PROVIDERS[provider], _test_base()
    key_url, models_url = p.get("key_url"), p["models_url"]
    if tb:
        q = models_url.split("?", 1)
        key_url = tb + "/key" if key_url else None
        models_url = tb + "/models" + ("?" + q[1] if len(q) > 1 else "")
    return key_url, models_url


def _headers(provider: str, key: str | None) -> dict:
    h = {"Accept": "application/json"}
    if key is None:
        return h
    if provider == "anthropic":
        return {**h, "x-api-key": key, "anthropic-version": "2023-06-01"}
    if provider == "google":
        return {**h, "x-goog-api-key": key}
    return {**h, "Authorization": f"Bearer {key}"}


def _http_get(url: str, headers: dict) -> dict:
    """One GET; redirects are never followed (the key stays with the provider's host)."""
    req = urllib.request.Request(url, method="GET", headers=headers)
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(req, timeout=FETCH_TIMEOUT) as r:          # https provider URLs; tests: loopback
        data = r.read(FETCH_MAX + 1)
    if len(data) > FETCH_MAX:
        raise ValueError("answer too large")
    return json.loads(data)


_get = _http_get                                    # tests replace this (no network)


def fetch_models(provider: str, key: str) -> dict:
    """The models this key can use ({id: price} for OpenRouter, {id: {}} for the others). A refused key, an error or a
    list Turtle can't read raises Refused in plain words; the key never appears in it (it is only in headers)."""
    name = PROVIDERS[provider]["name"]
    key_url, url = _list_urls(provider)
    try:
        if key_url:                                  # OpenRouter: its model list is public, so check the key itself
            _get(key_url, _headers(provider, key))
            pages = [_get(url, _headers(provider, None))]
        else:
            pages = [_get(url, _headers(provider, key))]
            for _ in range(FETCH_PAGES - 1):
                last = pages[-1] if isinstance(pages[-1], dict) else {}
                sep = "&" if "?" in url else "?"
                if provider == "anthropic" and last.get("has_more") and isinstance(last.get("last_id"), str):
                    nxt = url + sep + "after_id=" + urllib.parse.quote(last["last_id"], safe="")
                elif provider == "google" and isinstance(last.get("nextPageToken"), str) and last["nextPageToken"]:
                    nxt = url + sep + "pageToken=" + urllib.parse.quote(last["nextPageToken"], safe="")
                else:
                    break
                pages.append(_get(nxt, _headers(provider, key)))
        return parse_models(provider, pages)
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):            # Google answers a bad key with 400 (API_KEY_INVALID)
            raise Refused(f"{name} refused the key ({e.code}), so it was not saved")
        raise Refused(_http_words(name, e.code))
    except TimeoutError:
        raise Refused(f"{name} did not answer in time: try again")
    except http.client.HTTPException:            # IncompleteRead, BadStatusLine, LineTooLong, ...
        raise Refused(f"could not reach {name}: check the internet connection")
    except (urllib.error.URLError, OSError) as e:
        if isinstance(getattr(e, "reason", None), TimeoutError):
            raise Refused(f"{name} did not answer in time: try again")
        raise Refused(f"could not reach {name}: check the internet connection")
    except (ValueError, TypeError, AttributeError):
        raise Refused(f"{name}'s list of models was not understood")


def _keep_models(provider: str, models: dict):
    """Store a fresh list (caller holds the lock)."""
    s = price_store()
    s[provider] = {"source": PROVIDERS[provider]["prices"], "checked_at": iso(), "t": now(), "models": models}
    wj(PRICE_STORE, s)


def refresh_prices(provider: str | None = None, if_older: bool = False) -> dict:
    """Read the model lists (and OpenRouter's prices) again for one provider or every connected one. if_older: only
    those last read more than PRICE_MAX_AGE ago. One provider asked by name: its failure is the answer (Refused).
    All: each failure is kept on the provider (shown in Settings) and the others still run."""
    names = [provider] if provider else [p for p in PROVIDERS if not _revoked(p)]
    out = []
    for p in names:
        if p not in PROVIDERS:
            raise Refused(f"unknown provider {p}")
        st = price_store().get(p) or {}
        if if_older and isinstance(st.get("t"), (int, float)) and now() - st["t"] < PRICE_MAX_AGE \
                and not st.get("error"):
            out.append({"provider": p, "checked_at": st.get("checked_at"), "skipped": True})
            continue
        try:
            models = fetch_models(p, usable(p))
        except Refused as e:
            with locked():
                s = price_store()
                s[p] = {**(s.get(p) or {}), "error": str(e), "error_at": iso()}
                wj(PRICE_STORE, s)
            record("prices", provider=p, ok=False)
            if provider:
                raise
            out.append({"provider": p, "error": str(e)})
            continue
        with locked():
            _keep_models(p, models)
        record("prices", provider=p, ok=True, models=len(models))
        out.append({"provider": p, "checked_at": price_store()[p]["checked_at"], "models": len(models)})
    return {"checked": out}


def _fresh_enough(provider: str, model: str):
    """Before an ask: read the provider's list again when it is older than PRICE_MAX_AGE, never read, or does not
    know this model (a new model). Best effort: on failure the stored list is used (price_of says why if it can't)."""
    st = price_store().get(provider) or {}
    known = isinstance(st.get("models"), dict) and (
        model in st["models"] if PROVIDERS[provider]["prices"] == "api"
        else model_key(provider, model) in {model_key(provider, x) for x in st["models"]})
    if isinstance(st.get("t"), (int, float)) and now() - st["t"] < PRICE_MAX_AGE and known:
        return
    if _revoked(provider) or not key_get(provider):
        return
    with contextlib.suppress(Refused):
        refresh_prices(provider)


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
        st[provider] = {**st.get(provider, {}), "revoked": iso(), "revoked_t": now()}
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
    if not re.fullmatch(r"[A-Za-z0-9._:/~\-]{1,200}", model or ""):
        raise Refused("a model name is letters, digits and . _ : / ~ -")
    lst = build_list(root, wanted, add_ignored, reserve_bytes=len(brief.encode()))
    _fresh_enough(provider, model)             # prices older than a day (or a model not seen yet): read them again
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


def _core_sha(a) -> str:
    """Everything the owner agrees to except the price: where, which model, which files (by content), the brief,
    which files may come back, which ignored files were added."""
    files = [[f["path"], f["sha256"], int(f["bytes"])] for f in a["files"]]
    return sha(json.dumps([a["root"], a["provider"], a["model"], files, sha(a["brief"].encode()), a["owns"],
                           sorted(a.get("add_ignored") or []), a.get("left_out") or []], sort_keys=True).encode())[:24]


def _agreed_usd(a) -> float:
    """The most it can cost, as shown on the ask (the yes covers this amount, never more)."""
    return _num(a["estimate"]["usd_max"], 0, 1e6)


def _ask_sha(a) -> str:
    """One id for everything the owner is shown and agrees to, the most it can cost included. Any change = a
    different ask."""
    return sha(json.dumps([_core_sha(a), round(_agreed_usd(a), 6)]).encode())[:24]


def _standing_match(a) -> bool:
    """A remembered list counts as the yes for the same ask at the same or a lower most-it-can-cost."""
    s = rj("consent.json", {}).get("standing", {}).get(_standing_key(a))
    try:
        return bool(s and s.get("core_sha") == _core_sha(a)
                    and _agreed_usd(a) <= _num(s.get("usd_max"), 0, 1e6))
    except (Refused, KeyError, TypeError, ValueError, AttributeError):
        return False


PRICE_UP = "the price went up since you said yes: look at it again"


def agree(job: str, ask_sha: str, remember_project: bool = False) -> dict:
    """The owner's yes to the ask they saw (one send). ask_sha comes from the ask that was shown; if the stored ask is
    any different now (files, brief, model, provider, owned files, added files), the yes is refused."""
    with locked():
        a = rj(f"asks/{_job_name(job)}.json", None)
        if not a:
            raise Refused("nothing to agree to: make the ask first")
        try:
            now_sha = _ask_sha(a)
        except (KeyError, TypeError, ValueError, AttributeError, Refused):
            now_sha = None
        if not isinstance(ask_sha, str) or a.get("ask_sha") != ask_sha or now_sha != ask_sha:
            raise Refused("the ask changed after it was shown to you: look at it again")
        if a.get("sent"):
            raise Refused("this ask was sent already: ask again")
        try:
            usd_now = estimate(a["provider"], a["model"], in_bytes(a))["usd_max"]
        except Refused:
            usd_now = None                        # no price now: the send says why
        if usd_now is not None and usd_now > _agreed_usd(a):
            raise Refused("the price went up since this ask was made: it has to be asked again")
        a["agreed"] = iso()
        wj(f"asks/{job}.json", a)
        if remember_project:
            c = rj("consent.json", {"standing": {}})
            c.setdefault("standing", {})[_standing_key(a)] = {
                "ask_sha": a["ask_sha"], "core_sha": _core_sha(a), "usd_max": _agreed_usd(a),
                "list_id": a["list_id"], "model": a["model"], "owns": a["owns"],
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
    return _test_base() or PROVIDERS[provider]["base_url"]


SYSTEM = ("You write files for one part of a project. Reply ONLY with whole files, each as a line "
          "'=== FILE: <relative path> ===' followed by its full content. Write only these files: {owns}.")


def in_bytes(a: dict) -> int:
    """Bytes of text the model reads for this ask: system line, brief, file headers and file contents (each byte at
    most one token). The ask screen, the ask and the send all estimate from this one number, so the reserve is never
    more than the cost that was shown (JSON escaping changes the request size, not what the model reads). The amount
    shown is part of the ask's id; if prices went up since, the send is refused, so the reserve never passes it."""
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
    a0 = rj(f"asks/{_job_name(job)}.json", None)
    if isinstance(a0, dict) and a0.get("provider") in PROVIDERS and isinstance(a0.get("model"), str) \
            and a0.get("agreed") and not a0.get("sent"):
        _fresh_enough(a0["provider"], a0["model"])   # prices over a day old: read again (best effort) before reserving
    with locked():
        a = rj(f"asks/{_job_name(job)}.json", None)
        if not a or not a.get("agreed"):
            raise NotSent("no yes from you for this job")
        if a.get("sent"):
            raise NotSent("this yes was used already: ask again")
        try:
            same = a.get("ask_sha") == _ask_sha(a)
        except (KeyError, TypeError, ValueError, AttributeError, Refused):
            same = False
        if not same:
            raise NotSent("the stored ask does not match what you agreed to: ask again")
        if a["agreed"] == "standing" and not _standing_match(a):
            raise NotSent("the remembered project list changed: ask again")
        try:
            est, pr = _estimate(a["provider"], a["model"], in_bytes(a))   # the price is fixed here, before anything leaves
        except Refused as e:
            raise NotSent(str(e))
        if est["usd_max"] > _agreed_usd(a):     # the yes covers the amount shown, never more
            raise NotSent(PRICE_UP)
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
        usd = cost(reply, pr, est)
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
        return f"{name} did not accept the request ({code}): check the model name"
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
            "not_offered": NOT_OFFERED, "caps": caps(), "spent": spent(), "prices": _used_prices(),
            "price_sources": price_sources(),
            "standing": rj("consent.json", {}).get("standing", {}),
            "waiting": _waiting()}


def price_sources() -> dict:
    """Per connected provider: where its prices come from and when they were read (Settings shows one line each)."""
    out, tab = {}, list_table()
    for p in PROVIDERS:
        if _revoked(p):
            continue
        st = price_store().get(p) or {}
        models = st.get("models") if isinstance(st.get("models"), dict) else {}
        row = {"source": PROVIDERS[p]["prices"], "checked_at": st.get("checked_at"), "models": len(models),
               "error": st.get("error"), "error_at": st.get("error_at")}
        if PROVIDERS[p]["prices"] == "api":
            row["priced"] = sum(1 for m in models.values() if isinstance(m, dict) and _rate(m.get("in")) is not None)
        else:
            rows = (tab["providers"].get(p) or {}).get("rows", {})
            row["priced"] = len({model_key(p, m) for m in models} & set(rows))
            row["as_of"] = tab["as_of"]
            row["page"] = (tab["providers"].get(p) or {}).get("source")
        out[p] = row
    return out


def _all_prices(only: str | None) -> dict:
    """Every model a connected provider listed, with its price or why it has none (CLI `prices`)."""
    out = {}
    for p in ([only] if only else [x for x in PROVIDERS if not _revoked(x)]):
        models = (price_store().get(p) or {}).get("models") or {}
        for m in sorted(models):
            try:
                out[f"{p}/{m}"] = price_of(p, m)
            except Refused as e:
                out[f"{p}/{m}"] = {"error": str(e)}
    return out


def _used_prices() -> dict:
    """Prices of the models in stored asks and remembered lists ("<provider>/<model>": price), read-only."""
    pairs = set()
    d = home() / "asks"
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        a = rj(f"asks/{f.name}", {})
        if isinstance(a, dict) and a.get("provider") in PROVIDERS and isinstance(a.get("model"), str):
            pairs.add((a["provider"], a["model"]))
    for k, v in (rj("consent.json", {}).get("standing", {}) or {}).items():
        prov = k.rsplit("|", 1)[-1]
        if prov in PROVIDERS and isinstance(v, dict) and isinstance(v.get("model"), str):
            pairs.add((prov, v["model"]))
    out = {}
    for prov, model in sorted(pairs):
        with contextlib.suppress(Refused):
            out[f"{prov}/{model}"] = price_of(prov, model)
    return out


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
        live["estimate"], live["price"] = _estimate(a["provider"], a["model"], in_bytes(a))
    except Refused as e:
        live["estimate"], live["price"], live["blocked"] = None, None, str(e)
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
    if not live["blocked"] and live["estimate"] and live["estimate"]["usd_max"] > _agreed_usd(a):
        live["blocked"] = "the price went up since this ask was made: it has to be asked again"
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
    c = sub.add_parser("connect", help="check an API key with the provider, then store it (read from stdin, never "
                                       "an argument)")
    c.add_argument("provider", choices=sorted(PROVIDERS))
    r = sub.add_parser("revoke")
    r.add_argument("provider", choices=sorted(PROVIDERS))
    cp = sub.add_parser("cap")
    cp.add_argument("--job", type=float)
    cp.add_argument("--week", type=float)
    pp = sub.add_parser("prices", help="model prices as read from the providers (refresh: read them again now)")
    pp.add_argument("action", nargs="?", choices=["show", "refresh"], default="show")
    pp.add_argument("provider", nargs="?", choices=sorted(PROVIDERS))
    pp.add_argument("--if-older", action="store_true", help=f"only lists read more than {PRICE_MAX_AGE // 3600} h ago")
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
    sd.add_argument("--keys-stdin", action="store_true", help="the app hands the key on stdin (one JSON line)")
    pp.add_argument("--keys-stdin", action="store_true", help="the app hands the keys on stdin (one JSON line)")
    kl = sub.add_parser("keys", help="(the app) keys kept by builds before 0.1.8-test.6")
    kl.add_argument("action", choices=["legacy"])
    kl.add_argument("--forget", action="store_true")
    argv = list(sys.argv[1:] if argv is None else argv)
    want_json = bool(argv) and (argv[0] == "--json" or argv[-1] == "--json")   # first or last (the app puts it last)
    if want_json:
        argv = argv[1:] if argv[0] == "--json" else argv[:-1]
    a = ap.parse_args(argv)
    a.json = want_json
    try:
        if getattr(a, "keys_stdin", False):
            supply_keys(sys.stdin.readline(Toolkit_INPUT_MAX))
        if a.cmd == "status":
            out = status()
        elif a.cmd == "connect":
            out = connect(a.provider, sys.stdin.readline())
        elif a.cmd == "revoke":
            out = revoke(a.provider)
        elif a.cmd == "cap":
            out = set_caps(a.job, a.week)
        elif a.cmd == "prices":
            if a.action == "refresh":
                out = refresh_prices(a.provider, if_older=a.if_older)
            else:
                out = {"sources": price_sources(), "models": _all_prices(a.provider)}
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
        elif a.cmd == "keys":
            out = legacy_keys(a.forget)
        else:
            out = send_and_stage(a.job)
    except Refused as e:
        print(json.dumps({"error": str(e)}) if a.json else f"router: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(_post_child() if sys.argv[1:] == ["_post"] else main())
