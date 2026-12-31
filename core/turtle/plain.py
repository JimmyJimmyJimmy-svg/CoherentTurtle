"""Words the person reads (owner bug 2026-12-29, 0.2.4-test.5): a notification told them to "look at its HANDOFF.md
and walls", files they cannot open anywhere in the app. Everything Turtle shows the person (notices, a task's title,
reason, steps and last words) goes through here.

Two strengths (independent check 2026-12-29 #3):
- Turtle's own lines (notices; the step lines it writes about a session's actions): known lines become plain
  sentences; inside words (walls, handoff, HANDOFF.md, root, turns, browser_risky, organism commands) never remain.
- Anyone else's words (the person's request, a model's last words, a page title): only exact inside TOKENS are
  replaced (HANDOFF.md, paths into walls/ or .swarms/, a channel path such as root-to-owner/, browser_risky). Ordinary
  words stay as written: "Paint the kitchen wall", "London-to-Paris", "root cause", addresses and the person's paths.

"its notes" (what inside files become) is shown in the task's What happened (Its notes), so it points at something the
person can open. The organism's own words stay in its own records (notices.jsonl, the queue, prompts): only what is
shown is rewritten, at the moment it is shown."""
from __future__ import annotations

import re
import sys

# inside tokens: never in anything shown (tests/runtime/test_what_happened_024.py)
INSIDE = re.compile(r"(?i)(?:\bHANDOFF\.md\b|\.swarms/|\bowner-requests/|\bbrowser_(?:risky|send)\b|"
                    r"\bwalls/(?:[\w.-]+-to-[\w.-]+/|URGENT_|state\.json|quarantine/))")
# and, in Turtle's own lines, these words too
OWN_INSIDE = re.compile(r"(?i)\b(?:walls?|handoffs?|handovers?|root|turns?|organism)\b")


def _who(member: str, name: str) -> str:
    m = (member or "").strip()
    return name if m in ("", "root") else f"one of {name}'s helpers"


# (pattern on the organism's line, plain sentence; {who}/{n}/{x}/{y}/{k}/{name} filled from the match)
KNOWN = [
    (r"^(?P<m>[\w.-]+) made no progress in (?P<n>\d+) turns and is held\b.*",
     "{who} paused its own background work: its last {n} sessions changed nothing. Your requests still run. "
     "What happened shows what it tried."),
    (r"^(?P<m>[\w.-]+) is held: its last (?P<n>\d+) sessions crashed.*",
     "{who} paused its own background work: its last {n} sessions crashed. Your requests still run. "
     "What happened shows the last one."),
    (r"^(?P<m>[\w.-]+) (?:ran 8 turns in a row|is held: 8 turns in a row).*",
     "{who} paused its own background work: 8 sessions in a row changed nothing. Your requests still run."),
    (r"^(?P<m>[\w.-]+(?:, [\w.-]+)+) passed messages for 8 turns.*",
     "{name}'s helpers passed work to each other for 8 sessions without changing anything; they are paused. "
     "Your requests still run."),
    (r"^(?P<n>\d+) sessions in a row ended with an error.*",
     "{name} paused itself: its last {n} sessions ended with an error, so nothing more is spent. What happened shows "
     "the last one. Press Resume in the Turtle window when you are ready."),
    (r"^(?P<m>[\w.-]+) wrote its handover near your limit.*",
     "{name} stopped near your spending limit. It goes on when you raise the limit, move the end date, or the "
     "period starts again."),
    (r"^after a machine restart, (?P<n>\d+) half-written message file\(s\) were moved.*",
     "After your " + ("PC" if sys.platform == "win32" else "Mac") + " restarted, {name} set aside {n} unfinished note(s) of its own. Nothing of yours was affected."),
    (r"^(?P<m>[\w.-]+) could not be started \((?P<x>.*)\); it is held until fixed.*",
     "{who} could not start a session ({x}). It waits until this is fixed."),
    (r"^(?P<m>[\w.-]+) read something it did not make \((?P<x>.*?)\) and is held.*",
     "{who} read something it did not make ({x}) and is in safe mode."),
    (r"^A (?P<x>[\w ]+?) was attempted without your yes and was refused \((?P<y>.*)\)\.?$",
     "A step that needs your yes ({k}) was tried without it and was refused."),
    (r"^Port (?P<x>\d+) of this organism's model engine is held by another program.*",
     "Another program is using port {x}, which {name}'s model needs. Quit that program; {name} starts the model again "
     "on its own."),
    (r"^The local model server for .* is not answering.*",
     "{name}'s model is not answering. {name} starts it again before the next task; if this keeps happening, choose "
     "another model in Settings."),
    (r"^(?P<x>.*?) hit an error and keeps going \((?P<y>.*)\); details in .*",
     "{x} hit an error and keeps going ({y})."),
]

KIND_WORDS = {"browser_risky": "a risky step in your browser", "browser_send": "sending in your browser",
              "browser": "a step in your browser", "one_change": "a change in One", "grant": "a step you approve"}


# a session's own commands, as Turtle describes them in a step line ("Ran: organism job result ...")
COMMANDS = [
    (r"organism job result\b.*", "Handed the answer back to One"),
    (r"organism one run (?P<x>[\w.]+).*", "Used One: {x}"),
    (r"organism one (?:tools|list)\b.*", "Looked at what it can do in One"),
    (r"(?:python3? \S*own\.py|organism (?:browser|own))\b.*", "Used your browser"),
    (r"organism (?:wall|handoff|turtle|registry|water|surprise|patch)\b.*", "Kept its own notes"),
    (r"organism\b.*", "Used a Turtle command"),
]


def _tokens(t: str) -> str:
    """Exact inside tokens out of anyone's words. A path is the person's unless it is Turtle's inside (.swarms/, a
    walls/<a>-to-<b>/ channel, HANDOFF.md): "/Users/me/walls/a.png" and "back-to-school/" stay (re-check #2/#3)."""
    t = re.sub(r"(?:[~\w./-]*/)?\bwalls/(?:[\w.-]+-to-[\w.-]+/[\w./-]*|URGENT_[\w.-]*|state\.json|quarantine/[\w./-]*)",
               "its notes", t)
    t = re.sub(r"(?:[~\w./-]*/)?\.swarms(?:/[\w./-]*)?", "its notes", t)
    t = re.sub(r"(?:[~\w./-]*/)?\bHANDOFF\.md\b", "its notes", t)
    t = re.sub(r"(?:[~\w./-]*/)?\bowner-requests/[\w./-]*", "your requests", t)
    # a pointer at its inside: only these compounds ("see wall handoff"), never "a wall", "the handoff to sales"
    t = re.sub(r"\b(?:[Tt]he |[Ii]ts |[Mm]y |[Aa] )?(?:walls? hand(?:off|over)s?|hand(?:off|over)s? walls?)\b", "its notes", t)
    t = re.sub(r"(?i)\bbrowser_(?:risky|send)\b", lambda m: KIND_WORDS[m.group(0).lower()], t)
    return t


def _tidy(t: str) -> str:
    t = re.sub(r"(its notes)(?:,? (?:and|or) its notes)+", r"\1", t)
    t = re.sub(r"\bits notes(?: notes)+", "its notes", t)
    t = re.sub(r"(?i)\b(?:its|the|a|an|his|her|their|your|my) its notes", "its notes", t)
    t = re.sub(r"\s+([;,.])", r"\1", t).rstrip(";, ")
    return re.sub(r"[ \t]{2,}", " ", t).strip()


PATHS = re.compile(r"(https?://\S+|(?<![\w.])(?:~|/)[^\s,;)]+)")


def _outside_paths(t: str, fn) -> str:
    """fn on the words only: addresses and file paths (the person's) are never rewritten."""
    parts = PATHS.split(t)
    return "".join(x if i % 2 else fn(x) for i, x in enumerate(parts))


def scrub(text: str | None, name: str = "Turtle", own_line: bool = False) -> str:
    """Anyone's words: tokens only. own_line (Turtle's own lines): also the inside words (never inside a path or an
    address)."""
    t = _tokens(str(text or ""))
    if own_line:
        t = _outside_paths(t, lambda x: _own_words(x, name))
    return _tidy(t)


def _own_words(t: str, name: str) -> str:
    """Turtle's own words about its inside (never applied to a path or an address)."""
    if t:
        t = re.sub(r"`?\borganism [a-z][\w ./=-]*`?", lambda m: _command(m.group(0).strip("`")), t)
        t = re.sub(r"(?i)\b(?:wall )?hand(?:off|over)s?\b(?: (?:wall|file|note)s?)?", "its notes", t)
        t = re.sub(r"(?i)\b(?:the |its |a )?walls?\b(?: (?:file|message|handoff)s?)?", "its notes", t)
        t = re.sub(r"\b[a-z][\w.]*-to-(?:owner|root|[a-z][\w.]*-(?:former|swarm|root))\b", "a message", t)
        t = re.sub(r"(?i)\bowner[-_]requests?\b", "your requests", t)
        t = re.sub(r"\blogs/[\w./-]+", "its log", t)
        t = re.sub(r"\(pid \d+[^)]*\)", "", t)
        t = re.sub(r"\bpid \d+\b", "a process", t)
        t = re.sub(r"\bi1\b", "safety", t)
        t = re.sub(r"\broot\b", name, t)          # Turtle's own lines name its main worker 'root'
        t = re.sub(r"\bturns\b", "sessions", t)
        t = re.sub(r"\bturn('s)?\b", r"session\1", t)
        t = re.sub(r"\bthis organism's\b", name + "'s", t)
        t = re.sub(r"\borganism\b", name, t)
    return t


def _command(cmd: str) -> str:
    for pat, out in COMMANDS:
        m = re.match(pat, cmd.strip())
        if m:
            return out.format(**{k: (v or "") for k, v in m.groupdict().items()})
    return "Used a Turtle command"


CMD_ANY = re.compile(r"(?:^|[\s;&|'\"(`])(?:\S*/)?(organism (?:job|one|wall|handoff|turtle|registry|water|surprise|"
                     r"patch|browser|own)\b[^;&|'\"`)]*)")


def step(text: str | None, name: str = "Turtle") -> str:
    """One step line of a session: Turtle's words about the model's action. A command of Turtle's own (anywhere in
    the line, also behind cd/bash -c/a full path) reads as what it did; the browser helper as 'Used your browser'.
    Other commands lose inside words (never inside a path or address); a step on the person's files or pages keeps
    their words."""
    t = str(text or "").strip()
    if re.match(r"^(?:Ran|Running)\b", t):
        m = CMD_ANY.search(t)
        if m:
            return _command(m.group(1))
        if re.search(r"browser_own/own\.py", t):
            return "Used your browser"
        return scrub(t, name, own_line=True)
    return scrub(t, name)


def notice(text: str | None, kind: str | None = None, name: str = "Turtle") -> str:
    """The plain sentence for one notice line."""
    t = " ".join(str(text or "").split())
    for pat, out in KNOWN:
        m = re.match(pat, t, re.I)
        if m:
            g = m.groupdict()
            k = KIND_WORDS.get((g.get("x") or "").strip().lower(), "a step you approve")
            line = out.format(who=_who(g.get("m") or "", name), n=g.get("n") or "", x=g.get("x") or "",
                              y=g.get("y") or "", k=k, name=name)
            return scrub(line[0].upper() + line[1:], name, own_line=True)
    t = scrub(t, name, own_line=True)
    return t[:1].upper() + t[1:]
