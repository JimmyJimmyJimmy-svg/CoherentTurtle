#!/usr/bin/env python3
"""Console round 3 (owner test): members' text renders as rich text through a safe renderer, sessions show whole,
and the panel/thread template holds together.

- md.js (in node): hostile member text never becomes markup: only known tags, only http/https/mailto links (with
  rel=noopener), raw HTML stays characters, odd link schemes are refused, huge or deeply nested input stays cheap.
- plain(): previews carry no markdown markers.
- dc-lite renders <sc-md> without innerHTML; every <sc-use> has its <sc-def>.
- log_summary keeps a session's whole summary (no 500-character cut) and still redacts secrets."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
CON = KIT / "core" / "serve" / "console"
sys.path.insert(0, str(KIT / "lib"))
sys.path.insert(0, str(KIT))
PASS = FAIL = 0


def check(desc, cond):
    global PASS, FAIL
    PASS, FAIL = (PASS + 1, FAIL) if cond else (PASS, FAIL + 1)
    print(f"  {'ok  ' if cond else 'FAIL'} {desc}")


HOSTILE = [
    "<script>window.__x=1</script>",
    "<img src=x onerror=alert(1)>",
    "[click](javascript:alert(1))",
    "[click](JaVaScRiPt:alert(1))",
    "[click]( javascript:alert(1))",
    "[click](data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==)",
    "[click](vbscript:msgbox(1))",
    "[click](&#106;avascript:alert(1))",
    "[click](//evil.example/x)",
    "[click](/api/v1/members)",
    "[x](https://ok.example/a\"onmouseover=\"alert(1))",
    "[x](https://ok.example/a'b)",
    "javascript:alert(1)",
    "https://ok.example/<script>",
    "**<b onclick=alert(1)>bold</b>**",
    "`<script>alert(1)</script>`",
    "```\n<script>alert(1)</script>\n```",
    "> <iframe src=javascript:alert(1)>",
    "# <svg onload=alert(1)>",
    "- [a](javascript:alert(1))\n  - [b](https://ok.example)",
    "![img](https://ok.example/x.png)",
    "<a href=\"javascript:alert(1)\">x</a>",
    "[[x](javascript:alert(1))](https://ok.example)",
    "*" * 5000,
    "**" * 3000 + "x",
    "_" * 4000,
    "[" * 3000 + "](" * 1000,
]
GOOD_TAGS = {"p", "ul", "ol", "li", "strong", "em", "code", "pre", "blockquote", "br", "hr", "a", "h3", "h4", "h5", "h6"}

NODE = r"""
const md = require(process.argv[1]);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = [];
const h = (tag, props, ...kids) => ({ tag, props: props || {}, kids: kids.flat(Infinity) });
function walk(n, acc) {
  if (n == null || typeof n === 'boolean') return;
  if (typeof n === 'string' || typeof n === 'number') { acc.text.push(String(n)); return; }
  acc.tags.push(n.tag); acc.props.push(n.props);
  n.kids.forEach(k => walk(k, acc));
}
for (const c of cases) {
  const t0 = Date.now();
  const acc = { tags: [], props: [], text: [] };
  md.render(h, md.toTree(c), 'k').forEach(n => walk(n, acc));
  out.push({ tags: acc.tags, props: acc.props, text: acc.text.join(''), ms: Date.now() - t0, plain: md.plain(c, 300) });
}
process.stdout.write(JSON.stringify(out));
"""


def run_md(cases):
    r = subprocess.run(["node", "-e", NODE, str(CON / "md.js")], input=json.dumps(cases), capture_output=True,
                       text=True, timeout=60)
    if r.returncode:
        print(r.stderr[-2000:])
        return None
    return json.loads(r.stdout)


def md_tests():
    if not shutil.which("node"):
        print("  skip md.js renderer tests (no node)")
        return
    res = run_md(HOSTILE)
    check("md.js runs in node on hostile input", res is not None and len(res) == len(HOSTILE))
    if not res:
        return
    bad_tags, bad_props, bad_href, no_rel, slow = [], [], [], [], []
    for c, r in zip(HOSTILE, res):
        bad_tags += [t for t in r["tags"] if t not in GOOD_TAGS]
        for p in r["props"]:
            extra = set(p) - {"key", "href", "target", "rel", "className"}
            if extra:
                bad_props.append((c[:40], sorted(extra)))
            if "href" in p:
                if not re.match(r"^(https?://|mailto:)", p["href"], re.I) or re.search(r"[\s<>\"'`]", p["href"]):
                    bad_href.append(p["href"])
                if "noopener" not in (p.get("rel") or "") or p.get("target") != "_blank":
                    no_rel.append(p["href"])
            if "className" in p and not re.fullmatch(r"md-h md-h[1-4]", p["className"]):
                bad_props.append((c[:40], p["className"]))
        if r["ms"] > 1000:
            slow.append((c[:20], r["ms"]))
    check("only known tags are produced (no script/img/iframe/svg/a-from-html)", not bad_tags or print(bad_tags))
    check("no attribute comes from the text (key/href/target/rel/heading class only)", not bad_props or print(bad_props))
    check("every link is http(s)/mailto with no quote or space", not bad_href or print(bad_href))
    check("every link opens in a new tab with rel noopener", not no_rel or print(no_rel))
    check("hostile and pathological inputs render in under 1 s each", not slow or print(slow))
    by = dict(zip(HOSTILE, res))
    check("raw <script> stays visible characters", "<script>window.__x=1</script>" in by[HOSTILE[0]]["text"])
    check("javascript: link renders as text, no anchor", "a" not in by["[click](javascript:alert(1))"]["tags"])
    check("data: and vbscript: links refused", all("a" not in by[c]["tags"] for c in HOSTILE[5:7]))
    check("protocol-relative and relative links refused", all("a" not in by[c]["tags"] for c in HOSTILE[8:10]))
    check("an image is not loaded (no img tag)", "img" not in by["![img](https://ok.example/x.png)"]["tags"])
    check("html anchor in text is not a link", "a" not in by['<a href="javascript:alert(1)">x</a>']["tags"])
    nested = by["- [a](javascript:alert(1))\n  - [b](https://ok.example)"]
    check("nested list keeps the safe link and drops the unsafe one",
          [p.get("href") for p in nested["props"] if "href" in p] == ["https://ok.example"])

    owner = ("The test session ran cleanly.\n\n**What I did:**\n- **Read** my rules, my notes file (`CANON.md`).\n"
             "- **Checked in with root:** a report at `walls/x.json`.\n\n**Still open:**\n- No research work yet.\n"
             "1. first\n2. second [docs](https://example.com/docs)")
    r = run_md([owner])[0]
    check("owner's example: bold, list items, inline code and a link render as elements",
          {"strong", "ul", "li", "code", "a", "p"} <= set(r["tags"]) and "ol" in r["tags"])
    check("owner's example: no asterisks or backticks left in the rendered text", "*" not in r["text"] and "`" not in r["text"])
    check("preview (plain) has no markdown markers", not re.search(r"\*\*|`|^- ", r["plain"]))
    check("preview keeps the words", "What I did: Read my rules" in r["plain"])
    check("escaped markers stay literal", run_md(["\\*not bold\\*"])[0]["text"] == "*not bold*")


def static_tests():
    md = re.sub(r"/\*.*?\*/|//[^\n]*", "", (CON / "md.js").read_text(), flags=re.S)   # code only, not comments
    dc = (CON / "dc-lite.js").read_text()
    tpl = (CON / "template.html").read_text()
    js = (CON / "console.js").read_text()
    check("md.js never touches innerHTML / dangerouslySetInnerHTML / eval",
          not re.search(r"innerHTML|dangerouslySetInnerHTML|\beval\(|new Function", md))
    check("dc-lite renders sc-md through md.js (no HTML injection)",
          "walkMd" in dc and "dangerouslySetInnerHTML" not in dc and "seedMd.render" in dc)
    uses = set(re.findall(r'<sc-use name="([^"]+)"', tpl)); defs = set(re.findall(r'<sc-def name="([^"]+)"', tpl))
    check("every sc-use has an sc-def", uses and uses <= defs)
    check("index.html loads md.js before dc-lite.js",
          (lambda s: 0 <= s.find("console/md.js") < s.find("console/dc-lite.js"))((CON / "index.html").read_text()))
    for k in ("th.body", "p.body", "c.context", "m.text"):
        check(f"{k} renders as rich text", re.search(r'<sc-md value="\{\{ ' + re.escape(k) + r' \}\}"', tpl) is not None)
    check("panel: pinned decisions come before the feed in the template",
          0 < tpl.find('data-test="pinned-decisions"') < tpl.find('data-test="now"') < tpl.find('data-test="feed"'))
    check("no side-panel message view left (messages open in the center)", "isWall" not in tpl and "isWall" not in js)
    check("reduced motion: animations off with static marks",
          "prefers-reduced-motion: reduce" in (CON / "console.css").read_text())
    check("water tile turns off while the swarm works", "(k === 'water' && working)" in js and "not-allowed" in js)


def log_tests():
    from core.registry import snapshot  # noqa: E402
    with tempfile.TemporaryDirectory() as d:
        root = Path(d); (root / "logs").mkdir(); (root / ".organism").mkdir()
        secret = "sk-ant-api03-" + "Z" * 40
        (root / ".env").write_text(f"ANTHROPIC_API_KEY={secret}\n")
        long = ("**Summary.** " + "word " * 900 + " key " + secret).strip()
        log = root / "logs" / "m1-2026-12-10T00-00-00Z.jsonl"
        log.write_text(json.dumps({"type": "result", "result": long, "is_error": False, "num_turns": 3}) + "\n")
        os.utime(log, (time.time(), time.time()))
        r = snapshot.log_summary(root, "m1")
        res = (r.get("result") or {}).get("result", "")
        check("log_summary keeps a long session summary whole (was cut at 500)", len(res) > 4000)
        check("log_summary still redacts secrets in the summary", secret not in res)
        check("log_summary says when it had to cut", r["result"].get("truncated") is False)
        log.write_text(json.dumps({"type": "result", "result": "x" * 9000}) + "\n")
        r = snapshot.log_summary(root, "m1")
        check("a runaway summary is capped at 8000 and marked", len(r["result"]["result"]) == 8000 and r["result"]["truncated"])


def sessions_tests():
    from core.registry import snapshot  # noqa: E402
    with tempfile.TemporaryDirectory() as d:
        root = Path(d); (root / "logs").mkdir(); (root / ".organism").mkdir()
        secret = "sk-ant-api03-" + "Q" * 40
        (root / ".env").write_text(f"ANTHROPIC_API_KEY={secret}\n")
        rows = []
        for i, (m, res) in enumerate([("m1", "first **ok**"), ("m2", "other"), ("m1", "second with " + secret)]):
            log = f"logs/{m}-2026-12-10T0{i}-00-00Z.jsonl"
            (root / log).write_text(json.dumps({"type": "result", "result": res}) + "\n")
            rows.append({"member": m, "started_at": f"2026-12-10T0{i}:00:00Z", "ended_at": f"2026-12-10T0{i}:01:00Z", "seconds": 60,
                         "rc": 0, "log": log, "task": "t" + str(i), "outcome": {"kind": "ok", "text": "the session finished", "next": "", "detail": res}})
        rows.append({"member": "m1", "started_at": "x", "log": "../../etc/passwd", "outcome": {}})
        (root / "logs" / "usage.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
        r = snapshot.member_sessions(root, "m1")["sessions"]
        check("member_sessions: only that member, newest first", [x["started_at"] for x in r] == ["x", "2026-12-10T02:00:00Z", "2026-12-10T00:00:00Z"])
        check("member_sessions: each carries its own summary", r[2]["result"] == "first **ok**")
        check("member_sessions: secrets redacted in summary and outcome", secret not in json.dumps(r))
        check("member_sessions: a log path outside logs/ is never read", r[0]["result"] is None)


def main() -> int:
    print("console round 3")
    md_tests(); static_tests(); log_tests(); sessions_tests()
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
