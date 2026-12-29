"""Words the person reads (owner bug 2026-12-29, 0.2.4-test.5): a notification told them to "look at its HANDOFF.md
and walls", files they cannot open anywhere in the app. Everything Turtle shows the person (notices, a task's title,
reason and last words) goes through here: known internal lines become plain sentences, and no inside word (walls,
handoff, HANDOFF.md, member ids, turns, browser_risky, logs/...) is left in what remains.

The organism's own words stay in its own records (notices.jsonl, the queue, the model's prompts): only what is shown to
the person is rewritten, at the moment it is shown."""
from __future__ import annotations

import re

# words a person never needs (tests/runtime/test_plain_words_024.py checks every output against this list)
INSIDE = re.compile(r"(?i)\b(?:walls?|handoffs?|handovers?|HANDOFF(?:\.md)?|state\.json|owner[-_]requests?|"
                    r"browser_risky|browser_[a-z]+|logs/[\w./-]+|\.swarms[\w./-]*|[\w.]+-to-[\w.]+)\b")


def _who(member: str, name: str) -> str:
    m = (member or "").strip()
    return name if m in ("", "root") else f"{name}'s helper “{m}”"


# (pattern on the organism's line, plain sentence; {who}/{n}/{x} filled from the match)
KNOWN = [
    (r"^(?P<m>[\w.-]+) made no progress in (?P<n>\d+) turns and is held\b.*",
     "{who} paused its own background work: its last {n} sessions changed nothing. Your requests still run. "
     "What happened shows what it tried."),
    (r"^(?P<m>[\w.-]+) is held: its last (?P<n>\d+) sessions crashed.*",
     "{who} paused its own background work: its last {n} sessions crashed. Your requests still run."),
    (r"^(?P<m>[\w.-]+) (?:ran 8 turns in a row|is held: 8 turns in a row).*",
     "{who} paused its own background work: 8 sessions in a row changed nothing. Your requests still run."),
    (r"^(?P<m>[\w.-]+(?:, [\w.-]+)+) passed messages for 8 turns.*",
     "{name}'s helpers passed work to each other for 8 sessions without changing anything; they are paused. "
     "Your requests still run."),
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


def scrub(text: str | None, name: str = "Turtle", own_line: bool = False) -> str:
    """Inside words out of any line (the last pass of every rewrite; also for a model's own last words)."""
    t = str(text or "")
    t = re.sub(r"[\w./~-]*\bwalls/[\w./-]*", "its notes", t)        # a file among its notes
    t = re.sub(r"\b(?:a |the )?(?:wall |message )?(?:to |in )?[\w.]+-to-[\w.]+/?", "a message", t)   # root-to-owner
    t = re.sub(r"(?i)\bHANDOFF\.md\b", "its notes", t)
    t = re.sub(r"(?i)\b(?:wall )?hand(?:off|over)s?\b(?: (?:wall|file|note)s?)?", "its notes", t)
    t = re.sub(r"(?i)\b(?:the |its |a |in |see )?walls?\b(?: (?:file|message|handoff)s?)?",
               lambda m: (m.group(0).split()[0] + " " if m.group(0).split()[0].lower() in ("see", "in") else "")
               + "its notes", t)
    t = re.sub(r"(?i)\bowner[-_]requests?\b", "your requests", t)
    t = re.sub(r"(?i)\bbrowser_[a-z]+\b", lambda m: KIND_WORDS.get(m.group(0).lower(), "a step in your browser"), t)
    t = re.sub(r"(?i)\bstate\.json\b", "its notes", t)
    t = re.sub(r"(?:~?/[\w .-]+)*/?\.swarms(?:/[\w.-]+)*", "its notes", t)
    t = re.sub(r"\blogs/[\w./-]+", "its log", t)
    t = re.sub(r"\(pid \d+[^)]*\)", "", t)
    t = re.sub(r"\bpid \d+\b", "a process", t)
    if own_line:       # Turtle's own lines only (a model's or a person's words may say "root cause", "take turns")
        t = re.sub(r"\bi1\b", "safety", t)
        t = re.sub(r"\broot\b", name, t)          # Turtle's own lines name its main worker 'root'
        t = re.sub(r"\bturns\b", "sessions", t)
        t = re.sub(r"\bturn('s)?\b", r"session\1", t)
        t = re.sub(r"\bthis organism's\b", name + "'s", t)
        t = re.sub(r"[(:,;]?\s*`?organism [a-z][\w -]*`?[)]?", "", t)       # a command the person cannot type here
        t = re.sub(r"\borganism\b", name, t)
    t = re.sub(r"(its notes)(?:,? (?:and|or) its notes)+", r"\1", t)
    t = re.sub(r"\bits notes(?: notes)+", "its notes", t)
    t = re.sub(r"(?i)\b(?:its|the|a|an|his|her|their|your|my) its notes", "its notes", t)
    t = re.sub(r"\s+([;,.])", r"\1", t).rstrip(";, ")
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t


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
