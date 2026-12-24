#!/usr/bin/env python3
"""video.py — 3D / motion video made step by step: script, storyboard, frames checked by another session, render.

A video is a folder inside the project (guide: docs/VIDEO.md):

  video.json      the spec and the script: size, fps, seconds, beats [{id, start, end, words, picture, key}]
  BRIEF.md        the brief and four questions the film must answer
  GUIDE.md        the steps, one session each (short: read it first)
  scene/          the scene: look.js (the one file a session edits) + engine.js (machinery) + index.html
  storyboard/     one still per beat, rendered from the scene at the beat's key time, with machine checks
  sheets/         contact sheets: sampled frames per beat, and every join
  assess/         the check rounds (organism assess: evidence per requirement, verdict by a different session)
  out/            the encoded film (MP4, or WebM where this machine has no H.264 encoder) and render.json

  organism video new <dir> --brief TEXT [--title T] [--seconds 16] [--fps 60] [--size 1920x1080] [--beats N]
  organism video script <dir>                rehearse the words: timing, reading time, one thing per beat
  organism video storyboard <dir> [--beat ID]  one still per beat + machine checks (empty/black frame, text contrast,
                                             text size, text cut by the edge, the beat's words on screen)
  organism video sheet <dir> [--per-beat 4] [--from-video]   contact sheet (from the scene, or decoded from out/)
  organism video check <dir> [--stage board|final] [--no-queue] [--max N (owner only)]
                                             start a check round: per-beat requirements, evidence with machine checks,
                                             the checker's task in parts of 3 beats; queues a separate checker session
                                             when run inside one. A scene edit (or a new render) opens a passed check
  organism video verdict <dir> --file VERDICT.json [--part K]   (the checker, one part at a time) record the
                                             verdict; when every part is in: PASS ends the stage, FAIL
                                             queues the fix with the open items, after the last round the owner is told
  organism video render <dir> [--draft] [--unchecked] [--encoder auto|webcodecs|ffmpeg]
                                             every frame at its exact time -> out/video.mp4 (needs the storyboard
                                             check passed; --draft: half size at <= 30 fps, for pace)
  organism video probe <dir|file> [--json]   fps, size, duration, frame count, frames not empty
  organism video status <dir> [--json]       where the video stands and the next step

Rendering runs the scene in the browser module's headless Chromium (integrations/browser; `organism browser setup`)
on a virtual clock, so a frame is captured at its exact time, never in real time. The scene may not use the network.
Nothing is written outside the video folder. Method adapted from Cinetic Studio (MIT, Copyright 2026 Leonxlnx;
THIRD_PARTY.md). Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "runtime")]

BROWSER = KIT / "integrations" / "browser" / "browser"
RENDER = HERE / "render.mjs"
TEMPLATE = HERE / "templates" / "scene"
DEFAULT_MAX = 4
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
READ_WPS = 3.0               # words a viewer reads per second on a moving picture (rehearsal; cinetic "reading window")
MIN_CONTRAST = 4.5           # text against what is behind it (WCAG AA; cinetic asks 7:1 for statements: noted below that)
GOOD_CONTRAST = 7.0
MIN_TEXT = 0.026             # smallest text, as a share of the frame height (28 px at 1080p)
EDGE = 0.03                  # text closer than this share of the frame to an edge is cut or about to be
FLAT_STD = 3.0               # a frame whose brightness varies less than this (0-255) is one flat colour: empty
BLACK_MEAN = 8.0
CROSSED = 0.015              # share of a text box where the background is as dark/light as the text: an object crosses it
POP = 40.0                   # mean brightness change between two consecutive frames inside a beat: a pop
HOLD_SEC = 0.6               # identical consecutive frames for longer than this: a dead hold
STUTTER = 3.0                # one frame changing this many times more than the frames around it: the motion skips
STUTTER_MIN = 1.0            # ... and by at least this much (0-255 mean brightness change), so stillness is not judged
CUT = 25.0                   # a change this big at a beat's first frame is a cut, not a skip
CLIP = 0.003                 # share of the frame that is pure white (a flat blown patch), unless the ground itself is white
WHITE_GROUND_LUMA = 245      # a starter ground this light (COLORS.ground in look.js) is white by design: its backdrop
                             # is pure white in the middle. Read from the scene, not guessed from pixels (check round
                             # test.2: border-brightness and white-area rules either let a blown close-up through or
                             # failed a white ground with a dark subject at the edge).
MIN_PSNR = 34.0              # decoded film vs the rendered frame (dB). Measured: 1080p 44-47, 320x180 38-42, starved 28-31
PART = 3                     # beats per checker session (a small model holds the task of three beats at once)
STEP_S = 120                 # the renderer's own limit per picture (render.mjs VIDEO_FRAME_TIMEOUT_S)


class VideoError(Exception):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ------------------------------------------------------------------ the folder
def project_roots() -> list[Path]:
    roots = [Path.cwd().resolve()]
    if os.environ.get("ORGANISM_ROOT"):
        roots.append(Path(os.environ["ORGANISM_ROOT"]).resolve())
    return roots


def folder(arg: str, must_exist: bool = True) -> Path:
    """The video folder: inside the project (the working folder or the organism), with no link on the way."""
    p = Path(arg)
    ab = (Path.cwd() / p) if not p.is_absolute() else p
    ab = Path(os.path.normpath(str(ab)))
    if not any(ab == r or r in ab.parents for r in project_roots()):
        # the project roots are resolved (/var -> /private/var on macOS): resolve the part of the argument that
        # exists above the folder, then compare again (links inside the project are still refused below)
        top, rest = ab, []
        while not top.exists() and top.parent != top:
            rest.insert(0, top.name)
            top = top.parent
        ab = Path(os.path.realpath(top)).joinpath(*rest)
    for r in project_roots():
        try:
            rel = ab.relative_to(r)
        except ValueError:
            continue
        if not rel.parts:
            break
        cur = r
        for part in rel.parts:
            cur = cur / part
            if cur.is_symlink():
                raise VideoError(f"{arg}: {cur} is a link; a video folder is a real folder inside the project")
        if must_exist and not (ab / "video.json").is_file():
            raise VideoError(f"{arg} is not a video folder (no video.json): organism video new {arg} --brief \"...\"")
        return ab
    raise VideoError(f"{arg} is outside the project ({project_roots()[0]}): keep the video folder inside it")


def inside(d: Path, rel: str) -> Path:
    """A path inside the video folder (refuses .., absolute paths and links)."""
    p = Path(os.path.normpath(str(d / rel)))
    if p != d and d not in p.parents:
        raise VideoError(f"{rel} is outside the video folder")
    cur = d
    for part in p.relative_to(d).parts:
        cur = cur / part
        if cur.is_symlink():
            raise VideoError(f"{rel}: {cur.name} is a link")
    return p


def write(d: Path, rel: str, text: str) -> Path:
    p = inside(d, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, p)
    return p


def read_json(p: Path, default=None):
    try:
        if p.is_symlink():
            return default
        return json.loads(p.read_text())
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        raise VideoError(f"{p.name} can't be read as JSON: fix or remove it")


def spec(d: Path) -> dict:
    s = read_json(d / "video.json")
    if not isinstance(s, dict):
        raise VideoError(f"{d}/video.json is not a JSON object")
    for k in ("width", "height", "fps", "seconds"):
        if not isinstance(s.get(k), (int, float)) or s[k] <= 0:
            raise VideoError(f"video.json: {k} must be a positive number")
    s["width"], s["height"], s["fps"] = int(s["width"]), int(s["height"]), int(s["fps"])
    if s["width"] % 2 or s["height"] % 2:
        raise VideoError("video.json: width and height must be even (video encoders need it)")
    if not 1 <= s["fps"] <= 120 or s["width"] > 3840 or s["height"] > 2160:
        raise VideoError("video.json: fps 1-120, size up to 3840x2160")
    if not isinstance(s.get("beats"), list):
        raise VideoError("video.json: beats must be a list")
    s.setdefault("scene", "scene/index.html")
    return s


def beat_key(b: dict) -> float:
    """The beat's key time: where its storyboard still is taken (its words have landed). beat.key overrides."""
    if isinstance(b.get("key"), (int, float)) and b["start"] <= b["key"] < b["end"]:
        return float(b["key"])
    dur = b["end"] - b["start"]
    if dur < 1.6:
        return round(b["start"] + 0.75 * dur, 4)
    return round(min(b["end"] - 0.4, max(b["start"] + 1.2, b["start"] + 0.6 * dur)), 4)


def words_of(b: dict) -> list[str]:
    return [w for w in re.sub(r"[*]", "", str(b.get("words") or "")).split() if w]


# ------------------------------------------------------------------ script rehearsal
def rehearse(s: dict) -> tuple[list[str], list[str], list[dict]]:
    """(problems, notes, rows). Problems block the next step; notes are advice from the method."""
    bad, notes, rows = [], [], []
    beats = s["beats"]
    if not beats:
        return ["the script has no beats"], notes, rows
    ids = [b.get("id") for b in beats if isinstance(b, dict)]
    if len(ids) != len(beats) or len(set(ids)) != len(ids) or not all(isinstance(i, str) and ID.fullmatch(i) for i in ids):
        bad.append("every beat needs its own id (letters, digits, '_' or '-')")
    prev_end = 0.0
    for i, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = b.get("id", f"#{i + 1}")
        st, en = b.get("start"), b.get("end")
        if not isinstance(st, (int, float)) or not isinstance(en, (int, float)) or en <= st:
            bad.append(f"{bid}: start and end must be numbers with end after start")
            continue
        if abs(st - prev_end) > 1e-6:
            bad.append(f"{bid}: starts at {st} s but the beat before ends at {prev_end} s (no gaps or overlaps)")
        prev_end = en
        dur = en - st
        n = len(words_of(b))
        need = (n / READ_WPS + 0.5) if n else 0.0
        if dur < 0.8:
            bad.append(f"{bid}: {dur:.2f} s is too short to see anything; join it with a neighbour")
        if n > 12:
            bad.append(f"{bid}: {n} words is too many for one beat; split it (one thing to read a beat)")
        if n and need > dur:
            bad.append(f"{bid}: {n} words need about {need:.1f} s to read but the beat lasts {dur:.1f} s")
        if not str(b.get("picture") or "").strip():
            bad.append(f"{bid}: say what the viewer sees (picture), not only the words")
        if dur > 4.5:
            notes.append(f"{bid}: {dur:.1f} s is long for one beat: give it a second move or split it")
        rows.append({"id": bid, "start": st, "end": en, "words": str(b.get("words") or ""), "n": n,
                     "read_s": round(need, 1), "key": beat_key(b) if not bad or en > st else None})
    if abs(prev_end - float(s["seconds"])) > 1e-6:
        bad.append(f"the beats end at {prev_end} s but the film is {s['seconds']} s long")
    durs = [r["end"] - r["start"] for r in rows]
    if durs:
        mean = sum(durs) / len(durs)
        if not 1.4 <= mean <= 3.5:
            notes.append(f"mean beat {mean:.1f} s: films read best between about 1.4 and 3.5 s a beat")
    if rows and not rows[0]["n"] and not str(beats[0].get("picture") or "").strip():
        notes.append("start in action: the first two seconds should already show a change specific to the subject")
    return bad, notes, rows


def cmd_script(d: Path, a) -> int:
    s = spec(d)
    bad, notes, rows = rehearse(s)
    lines = ["# Script rehearsal", "", f"{s.get('title') or d.name}: {s['seconds']} s, {len(rows)} beats, "
             f"{s['width']}x{s['height']} at {s['fps']} fps", "",
             "| beat | time | words | to read | key frame |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['id']} | {r['start']:.2f}-{r['end']:.2f} s | {r['words'] or '(no words)'} | "
                     f"{r['read_s']} s | {r['key']} s |")
    lines += ["", "## Problems (fix before the storyboard)" if bad else "## No problems", ""]
    lines += [f"- {x}" for x in bad]
    if notes:
        lines += ["", "## Notes", ""] + [f"- {x}" for x in notes]
    lines += ["", "Read the words aloud at the film's pace with the timings above (cinetic: rehearse the copy before "
              "rendering). If a line is hard to say in its time, cut words, not time.", ""]
    write(d, "SCRIPT.md", "\n".join(lines))
    for r in rows:
        print(f"  {r['id']:<10} {r['start']:6.2f}-{r['end']:<6.2f} {r['words'][:60] or '(no words)'}")
    for x in bad:
        print(f"PROBLEM {x}")
    for x in notes:
        print(f"note    {x}")
    print(f"rehearsal written to {d / 'SCRIPT.md'}")
    return 1 if bad else 0


# ------------------------------------------------------------------ the browser half
FINISH_KEYS = {"ss": (1.0, 3.0), "blur": (1, 16), "shutter": (0.0, 1.0), "grain": (0.0, 4.0)}


def gpu_budget_bytes() -> int:
    """Render-target memory the finish may use: about 256 MB on a machine with 8 GB or less (a local model already
    holds about 2/3 of it in GPU memory on Apple silicon), 1.2 GB above. VIDEO_GPU_MB overrides. Unmeasured on a Mac."""
    if (os.environ.get("VIDEO_GPU_MB") or "").isdigit():
        return int(os.environ["VIDEO_GPU_MB"]) << 20
    try:
        ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        ram = 16 << 30
    return (256 << 20) if ram <= (8.5 * (1 << 30)) else (1200 << 20)


def finish_of(s: dict, w: int | None = None, h: int | None = None) -> dict:
    """The starter engine's finish (supersampling, motion-blur sub-frames, shutter, dither), from video.json "finish"
    and then VIDEO_FINISH (JSON, e.g. '{"ss":1,"blur":2}' for a quicker look on a slow machine). Unknown keys and
    out-of-range values are dropped; the engine's own defaults fill the rest (ss 2, blur 5, shutter 0.5, grain 1).
    ss is a whole number (1-3: each output pixel is the average of ss x ss rendered ones). ssMax caps it so the render
    targets (~64 bytes a rendered pixel: 4x MSAA half-float colour + depth, resolve, accumulation) fit the budget."""
    out = {}
    srcs = [s.get("finish")]
    try:
        srcs.append(json.loads(os.environ.get("VIDEO_FINISH") or "null"))
    except ValueError:
        pass
    for src in srcs:
        if not isinstance(src, dict):
            continue
        for k, (lo, hi) in FINISH_KEYS.items():
            v = src.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi:
                out[k] = int(round(v)) if k == "ss" else v
    w, h = w or s.get("width") or 1920, h or s.get("height") or 1080
    cap = 1
    for ss in (3, 2):
        if w * h * ss * ss * 64 <= gpu_budget_bytes():
            cap = ss
            break
    out["ssMax"] = cap
    return out


def job(d: Path, s: dict, body: dict, tag: str, steps: int | None = None) -> dict:
    """Run one render.mjs job through the browser module's Node.js; its JSON result. Progress goes to stderr."""
    if not BROWSER.is_file():
        raise VideoError("the browser module is missing (integrations/browser)", 5)
    work = inside(d, ".work")
    work.mkdir(exist_ok=True)
    jf = work / f"job_{tag}.json"
    full = {"root": str(d), "scene": s["scene"], "width": s["width"], "height": s["height"], "fps": s["fps"],
            "seconds": s["seconds"], "finish": finish_of(s, body.get("width"), body.get("height")), **body}
    jf.write_text(json.dumps(full))
    env = {**os.environ}
    env.setdefault("BROWSER_SLOT_WAIT", "3600")
    env.setdefault("VIDEO_FRAME_TIMEOUT_S", str(STEP_S))
    # the renderer stops a stuck picture itself; this outer limit (slot wait + start + every step) catches the rest
    n = steps if steps is not None else len(body.get("shots") or []) + len(body.get("rows") or []) + 1
    limit = int(env["BROWSER_SLOT_WAIT"]) + 300 + (n + 2) * (int(env["VIDEO_FRAME_TIMEOUT_S"]) + 30)
    proc = subprocess.Popen(["bash", str(BROWSER), "__node", str(RENDER), str(jf)], stdout=subprocess.PIPE, stderr=None,
                            text=True, env=env, cwd=str(d), start_new_session=True)
    try:
        stdout, _ = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, 9)
        except OSError:
            pass
        proc.communicate()
        jf.unlink(missing_ok=True)
        raise VideoError(f"the renderer did not finish within {limit} s and was stopped", 1)
    r = subprocess.CompletedProcess(proc.args, proc.returncode, stdout, None)
    jf.unlink(missing_ok=True)
    out = None
    for line in reversed((r.stdout or "").strip().splitlines()):
        try:
            out = json.loads(line)
            break
        except ValueError:
            continue
    if r.returncode == 5 or (out and out.get("kind") == "no_browser"):
        raise VideoError((out or {}).get("error") or "the browser is not set up: organism browser setup", 5)
    if not out:
        raise VideoError(f"the renderer stopped without a result (exit {r.returncode})", 1)
    if not out.get("ok"):
        raise VideoError(out.get("error") or "the renderer failed", 3 if out.get("kind") == "refused" else 1)
    return out


# ------------------------------------------------------------------ machine checks on one still
def ground_luma(d: Path, s: dict) -> float | None:
    """The starter's declared ground (COLORS.ground in the scene's look.js) as luma 0-255; None for any other scene or
    a ground not written as a plain #rgb / #rrggbb inside `COLORS = { ... }` (then the frame is judged as any other)."""
    scene = s.get("scene") if isinstance(s.get("scene"), str) else "scene/index.html"
    try:
        sd = os.path.dirname(scene)
        if not inside(d, os.path.join(sd, "engine.js")).is_file():
            return None
        text = inside(d, os.path.join(sd, "look.js")).read_text(errors="replace")
    except (OSError, VideoError, ValueError):
        return None
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    m = re.search(r"\bCOLORS\s*=\s*\{([^}]*)\}", text)
    m = m and re.search(r"(?<![\w$-])[\"']?ground[\"']?\s*:\s*[\"']#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})[\"']", m.group(1))
    if not m:
        return None
    h = m.group(1) if len(m.group(1)) == 6 else "".join(c * 2 for c in m.group(1))
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def judge_still(s: dict, b: dict | None, r: dict) -> list[str]:
    """Plain problems a machine can see on one picture: empty/black frame, text contrast, size, edge, words."""
    bad = []
    if r["std"] < FLAT_STD:
        bad.append("empty frame: the picture is one flat colour")
    elif r["mean"] < BLACK_MEAN and r["std"] < 12:
        bad.append("black frame")
    gl = r.get("ground_luma")
    white_ground = r.get("clipEdge", 0) >= 0.5 or (gl is not None and gl >= WHITE_GROUND_LUMA)
    if r.get("clip", 0) > CLIP and not white_ground:
        bad.append(f"blown highlights: {r['clip'] * 100:.1f}% of the frame is pure white; lower the key light or make "
                   "the subject's colour less white (e.g. #d9dee6) so its shading shows (a white logo or card that small reads "
                   "as a blown patch too: make it off-white, e.g. #f2f2f2)")
    if isinstance(r.get("psnr"), (int, float)) and r["psnr"] < MIN_PSNR:
        bad.append(f"the encoded film loses detail here ({r['psnr']} dB against the rendered frame, needs {MIN_PSNR}): "
                   "render again (a higher bitrate, VIDEO_BPP=0.3, or --encoder ffmpeg)")
    W, H = s["width"], s["height"]
    texts = r.get("texts")
    if texts is None:
        return bad
    for t in texts:
        if t.get("opacity", 1) < 0.5:
            continue                                   # entering or leaving: judged on the key frames only
        q = repr(t["text"][:40])
        if t["contrast"] < MIN_CONTRAST:
            bad.append(f"text {q} has contrast {t['contrast']}:1 against what is behind it (needs {MIN_CONTRAST}:1)")
        if t.get("crossed", 0) > CROSSED:
            bad.append(f"text {q}: something crosses the words ({t['crossed'] * 100:.0f}% of the box behind them "
                       "is as dark/light as the text)")
        if t["size"] < MIN_TEXT * H:
            bad.append(f"text {q} is {t['size']:.0f} px; the smallest legible size here is {MIN_TEXT * H:.0f} px")
        x, y, w, h = t["rect"]["x"], t["rect"]["y"], t["rect"]["w"], t["rect"]["h"]
        if x < EDGE * W or y < EDGE * H or x + w > (1 - EDGE) * W or y + h > (1 - EDGE) * H:
            bad.append(f"text {q} touches or crosses the frame edge")
    if b is not None and words_of(b):
        norm = lambda w: re.sub(r"\W", "", w.lower())      # noqa: E731
        seen = {norm(w) for t in texts if t.get("opacity", 1) >= 0.5 for w in t["text"].split()}
        missing = [w for w in words_of(b) if norm(w) and norm(w) not in seen]
        if missing:
            bad.append(f"the beat's words are not all on screen at its key frame (missing: {' '.join(missing[:6])})")
    return bad


def weak_notes(s: dict, r: dict) -> list[str]:
    return [f"text {t['text'][:40]!r} contrast {t['contrast']}:1 (statements read best at {GOOD_CONTRAST}:1)"
            for t in (r.get("texts") or []) if t.get("opacity", 1) >= 0.5 and MIN_CONTRAST <= t["contrast"] < GOOD_CONTRAST]


def need_script_ok(s: dict) -> None:
    bad, _, _ = rehearse(s)
    if bad:
        raise VideoError("the script has problems; run organism video script first:\n  - " + "\n  - ".join(bad[:8]), 1)


def cmd_storyboard(d: Path, a) -> dict:
    s = spec(d)
    need_script_ok(s)
    beats = [b for b in s["beats"] if not a.beat or b["id"] == a.beat]
    if not beats:
        raise VideoError(f"no beat {a.beat}")
    shots = [{"t": beat_key(b), "out": f"storyboard/{b['id']}.png", "text": True} for b in beats]
    out = job(d, s, {"cmd": "stills", "shots": shots}, "storyboard")
    res = {}
    gl = ground_luma(d, s)
    for b, r in zip(beats, out["shots"]):
        res[b["id"]] = {"t": r["t"], "file": r["out"], "sha256": r["sha256"], "mean": r["mean"], "std": r["std"],
                        "clip": r.get("clip"), "texts": r.get("texts", []),
                        "problems": judge_still(s, b, {**r, "ground_luma": gl}), "notes": weak_notes(s, r)}
    old = read_json(inside(d, "storyboard/checks.json"), {}) if a.beat else {}
    old = old if isinstance(old, dict) else {}
    old.update(res)
    write(d, "storyboard/checks.json", json.dumps({"made": now(), **{k: v for k, v in old.items() if k != "made"}}, indent=1))
    for bid, r in res.items():
        state = "ok" if not r["problems"] else "PROBLEM"
        print(f"  {bid:<10} {state:<8} {r['file']}  t={r['t']}s" + "".join(f"\n      - {x}" for x in r["problems"])
              + "".join(f"\n      note: {x}" for x in r["notes"]))
    if out.get("errors"):
        print("scene errors: " + "; ".join(out["errors"][:3]))
    return res


def sample_times(s: dict, b: dict, k: int) -> list[float]:
    st, en = b["start"], b["end"]
    fr = [0.08, 0.38, 0.68, 0.94] if k == 4 else [0.05 + 0.9 * i / max(1, k - 1) for i in range(k)]
    last = (s["seconds"] * s["fps"] - 1) / s["fps"]
    return [round(min(last, st + f * (en - st)), 4) for f in fr]


def join_times(s: dict, i: int) -> list[float]:
    """The whole move around the join into beat i: from 3 frames before to 6 after, at the film's frame rate."""
    t0, f = s["beats"][i]["start"], 1.0 / s["fps"]
    span = [-0.3, -2 * f, -f, 0.0, f, 2 * f, 0.15, 0.3, 0.6]
    last = (s["seconds"] * s["fps"] - 1) / s["fps"]
    return sorted({round(max(0.0, min(last, t0 + x)), 4) for x in span})


def cmd_sheet(d: Path, a) -> dict:
    """Contact sheet (rows = beats) + one join sheet per join + pop pairs inside beats. From the scene, or decoded
    from the rendered file (--from-video: what the viewer will see)."""
    s = spec(d)
    need_script_ok(s)
    k = max(2, min(8, a.per_beat))
    tag = "final" if a.from_video else "scene"
    shots, rows, idx, pairs, joins, texted = [], [], {}, [], [], []
    def add(t: float, out: str | None) -> int:
        shots.append({"t": t, "out": out})
        return len(shots) - 1
    for b in s["beats"]:
        cells = []
        for j, t in enumerate(sample_times(s, b, k)):
            n = add(t, f"sheets/{tag}/{b['id']}_{j + 1}.png")
            if not a.from_video and 0 < j < k - 1:
                shots[n]["text"] = True              # words are landed in the middle samples: check them there too
                texted.append((b["id"], n))
            cells.append({"path": shots[n]["out"], "label": f"{t:.2f} s"})
            nxt = round(t + 1.0 / s["fps"], 4)
            if nxt < b["end"] and nxt * s["fps"] < s["seconds"] * s["fps"] - 0.5:
                pairs.append((b["id"], t, n, add(nxt, None)))
        rows.append({"name": b["id"], "cells": cells})
        idx[b["id"]] = cells
    for i in range(1, len(s["beats"])):
        cells = []
        for t in join_times(s, i):
            n = add(t, f"sheets/{tag}/join_{s['beats'][i]['id']}_{t:.3f}.png")
            cells.append({"path": shots[n]["out"], "label": f"{t:.3f} s"})
            if not a.from_video and t >= s["beats"][i]["start"] + 0.15:
                shots[n]["text"] = True              # words rising at the join: nothing may cross them there either
                texted.append((s["beats"][i]["id"], n))
        joins.append({"beat": s["beats"][i]["id"], "cells": cells})
    diffs = [[p[2], p[3]] for p in pairs]
    body = {"cmd": "grab", "video": rendered(d, s)["file"]} if a.from_video else {"cmd": "stills"}
    out = job(d, s, {**body, "shots": shots, "diffs": diffs}, "sheet")
    dv = {(x["a"], x["b"]): x["diff"] for x in out["diffs"]}
    pops = [{"beat": bid, "t": t, "change": dv.get((n1, n2))} for bid, t, n1, n2 in pairs
            if dv.get((n1, n2)) is not None and dv[(n1, n2)] > POP]
    empties = [{"t": r["t"], "file": r.get("out")} for r in out["shots"] if r.get("out") and r["std"] < FLAT_STD]
    text_probs = [{"beat": bid, "t": out["shots"][n]["t"], "problem": x} for bid, n in texted
                  for x in judge_still(s, None, out["shots"][n]) if x.startswith("text ")]
    title = f"{s.get('title') or d.name} - {'decoded from the film' if a.from_video else 'from the scene'}"
    job(d, s, {"cmd": "sheet", "rows": rows, "out": f"sheets/{tag}_sheet.png", "title": title,
               "cellWidth": 384 if k <= 4 else 288}, "sheet_png")
    for jn in joins:
        half = (len(jn["cells"]) + 1) // 2
        job(d, s, {"cmd": "sheet", "rows": [{"name": f"into {jn['beat']}", "cells": jn["cells"][:half]},
                                            {"name": "", "cells": jn["cells"][half:]}],
                   "out": f"sheets/{tag}_join_{jn['beat']}.png", "title": "", "cellWidth": 320}, "sheet_join")
    rep = {"made": now(), "from": tag, "sheet": f"sheets/{tag}_sheet.png",
           "joins": {jn["beat"]: f"sheets/{tag}_join_{jn['beat']}.png" for jn in joins},
           "pops": pops, "empty": empties, "text": text_probs, "beats": idx}
    write(d, f"sheets/{tag}.json", json.dumps(rep, indent=1))
    print(f"contact sheet: {d / rep['sheet']}")
    for p in pops:
        print(f"  POP in {p['beat']} at {p['t']} s: the picture jumps by {p['change']} between two frames")
    for e in empties:
        print(f"  EMPTY frame at {e['t']} s ({e['file']})")
    for x in text_probs:
        print(f"  TEXT in {x['beat']} at {x['t']} s: {x['problem']}")
    return rep


# ------------------------------------------------------------------ check rounds (shared core: core/runtime/assess.py)
def loop_path(d: Path) -> Path:
    return inside(d, "assess/loop.json")


def load_loop(d: Path) -> dict:
    lp = read_json(loop_path(d), {})
    lp = lp if isinstance(lp, dict) else {}
    lp.setdefault("stages", {})
    return lp


def save_loop(d: Path, lp: dict) -> None:
    lp["updated_at"] = now()
    write(d, "assess/loop.json", json.dumps(lp, indent=1))


def rendered(d: Path, s: dict) -> dict:
    r = read_json(inside(d, "out/render.json"), None)
    if not isinstance(r, dict) or not r.get("file") or not inside(d, r["file"]).is_file():
        raise VideoError("no rendered film yet: organism video render " + str(d), 1)
    return r


def _sha_file(p: Path, h) -> None:
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)


def stamp(d: Path, stage: str) -> dict:
    """What a check judged: the scene (every file in scene/ and the script) and, for the final stage, the film. A pass
    holds only while these are unchanged."""
    import hashlib
    h = hashlib.sha256()
    for f in sorted([inside(d, "video.json"), *[p for p in inside(d, "scene").rglob("*")]]):
        if f.is_file() and not f.is_symlink():
            h.update(str(f.relative_to(d)).encode() + b"\0")
            _sha_file(f, h)
    out = {"scene": h.hexdigest()[:32]}
    if stage == "final":
        r = read_json(inside(d, "out/render.json"), {}) or {}
        f = inside(d, r["file"]) if r.get("file") else None
        g = hashlib.sha256()
        if f and f.is_file():
            _sha_file(f, g)
        out["film"] = g.hexdigest()[:32] if f and f.is_file() else None
    return out


def refresh(d: Path, lp: dict) -> list[str]:
    """A stage whose scene (or film) changed after it was checked is open again: a pass on an older scene or film is
    not a pass of this one."""
    notes = []
    for stage, st in lp["stages"].items():
        if st.get("state") in ("passed", "checking", "fixing") and st.get("stamp") and st["stamp"] != stamp(d, stage):
            what = "the film was rendered again" if stage == "final" and st["stamp"].get("scene") == stamp(d, stage)["scene"] \
                else "the scene or script changed"
            notes.append(f"the {stage} check is open again: {what} after it was "
                         f"{'passed' if st['state'] == 'passed' else 'started'}")
            st["state"] = "changed"
            st["changed_at"] = now()
    if notes:
        save_loop(d, lp)
    return notes


def member() -> str:
    return os.environ.get("ORGANISM_MEMBER") or "root"


def is_owner() -> bool:
    import organism_common as oc
    return not oc.member_session()


def org_root_or_none():
    try:
        import organism_common as oc
        return oc.org_root()
    except (Exception, SystemExit):      # noqa: BLE001
        return None


def maybe_queue(d: Path, task: Path, no_queue: bool) -> str:
    """Inside a member's session the next session is queued the organism's way (app_review.queue_session: a turtle
    queue entry, or a session started when this one ends). Elsewhere: say what to start."""
    if no_queue:
        return f"start a separate session with the task in {task}"
    try:
        import organism_common as oc
        if not oc.member_session():
            return f"start a separate session with the task in {task}"
        root = oc.org_root()
        import app_review
        how = app_review.queue_session(root, member(), task)
        return f"next session {how} ({task.name})"
    except SystemExit as e:
        return f"could not queue the next session ({e}); start one with the task in {task}"
    except Exception as e:      # noqa: BLE001
        return f"could not queue the next session ({type(e).__name__}); start one with the task in {task}"


def tell_owner(d: Path, text: str, **kw) -> bool:
    """The owner-visible path app_review uses after its last round (an event in the owner's feed)."""
    root = org_root_or_none()
    if root is None:
        return False
    try:
        import app_review
        app_review.emit(root, text, video=str(d), **kw)
        return True
    except Exception:      # noqa: BLE001
        return False


CHECKER_RUBRIC = """\
Judge only what the pictures show (rubric adapted from Cinetic Studio, MIT). A beat passes when a viewer would call
it finished: one subject the eye goes to; a clean ground (flat colour or designed scene, no faint gradient or blur);
one light, solid 3D with soft shadows; one accent colour; big words, easy to read, nothing cut by the frame or an
object; the beat shows its picture line. A join passes when the new beat is a new composition in the same world, with
no one-frame pop, leftover or camera snap. Final stage: the film frame matches its storyboard still. A [machine: FAIL]
fails its requirement whatever it looks like; name it.
"""


def parts_of(s: dict) -> list[list[str]]:
    ids = [b["id"] for b in s["beats"]]
    return [ids[i:i + PART] for i in range(0, len(ids), PART)] or [[]]


def make_round(d: Path, s: dict, stage: str, n: int) -> tuple[Path, list[str]]:
    import assess
    rd = inside(d, f"assess/{stage}_{n}")
    if rd.exists():
        shutil.rmtree(rd)
    reqs = []
    def say(x) -> str:
        return " ".join(str(x or "").replace("|", "/").split())[:120]
    for i, b in enumerate(s["beats"]):
        bid = b["id"]
        reqs.append(f"{bid}.frame|beat {bid} key frame is a finished, designed picture: {say(b.get('picture'))}|both")
        if words_of(b):
            reqs.append(f"{bid}.words|beat {bid} words read clearly: {say(' '.join(words_of(b)))}|both")
        if i:
            reqs.append(f"{bid}.flow|beat {bid} follows from {s['beats'][i - 1]['id']}: new composition, same world, clean join|both")
        if stage == "final":
            reqs.append(f"{bid}.board|beat {bid} in the film matches its storyboard still|visual")
    reqs.append("film.sheet|the contact sheet reads as one film: pace, variety of compositions, one accent, a poster frame|visual")
    if stage == "final":
        reqs.append("film.file|the encoded file has the asked size, frame rate and duration, and its frames are not empty|dom")
    task = f"{s.get('title') or d.name}: {stage} check round {n}"
    assess.new(rd, task, [assess.parse_req(x) for x in reqs])
    return rd, reqs


def part_reqs(req: list[dict], beats: list[str], last: bool) -> list[dict]:
    return [q for q in req if q["id"].split(".")[0] in beats or (last and q["id"].startswith("film."))]


def checker_task(d: Path, rd: Path, stage: str, n: int, mx: int, k: int, parts: list[list[str]]) -> str:
    req = json.loads((rd / "requirements.json").read_text())["requirements"]
    items = json.loads((rd / "evidence.json").read_text())["items"]
    mine = part_reqs(req, parts[k - 1], k == len(parts))
    vin = rd / f"verdict_in_{k}.json"
    task = [f"# Video check: {stage}, round {n} of {mx}, part {k} of {len(parts)} (beats {', '.join(parts[k - 1])})", "",
            "You are the checker; you did not make this video. Do not change it in this session.", "", CHECKER_RUBRIC]
    for q in mine:
        task.append(f"- **{q['id']}**: {q['says']}")
        for it in items:
            if it["req"] == q["id"]:
                mk = "" if it.get("ok") is None else (" [machine: PASS]" if it["ok"] else " [machine: FAIL]")
                task.append(f"    - {it['id']}{mk}: {it['fact'][:220]}" + (f" -> {rd / it['path']}" if it.get("path") else ""))
    looked = [q["id"] for q in mine if q["how"] != "dom"]
    task += ["", f"Answer in {vin}, one entry per requirement ({', '.join(looked)}):", "",
             '    {"per_req": [{"req": "<id>", "pass": true, "evidence": ["e1"], "why": "<what you saw>"}]}', "",
             f"then run: organism video verdict {d} --file {vin} --part {k}", "",
             "No vision in your model? Ask one: organism app look <picture.png> --ask \"...\" (say so in 'why').", ""]
    return "\n".join(task)


def cmd_check(d: Path, a) -> int:
    import assess
    s = spec(d)
    need_script_ok(s)
    stage = a.stage
    lp = load_loop(d)
    for x in refresh(d, lp):
        print(x)
    st = lp["stages"].setdefault(stage, {"rounds": [], "max": DEFAULT_MAX, "state": "new"})
    if a.max is not None:
        if not is_owner():
            raise VideoError("only the owner sets the round limit (--max): ask the owner, or end your session", 2)
        st["max"] = a.max
        save_loop(d, lp)
    if stage == "final" and lp["stages"].get("board", {}).get("state") != "passed" and not read_json(
            inside(d, "out/render.json"), {}).get("unchecked"):
        raise VideoError("the storyboard check has not passed for this scene: organism video check " + str(d), 1)
    if st["state"] == "passed":
        print(f"the {stage} check already passed for this {'film' if stage == 'final' else 'scene'} (round "
              f"{len(st['rounds'])}); a change to the scene{' or a new render' if stage == 'final' else ''} opens it again")
        return 0
    if st["state"] == "checking" and not a.max:
        print(f"round {len(st['rounds'])} is waiting for the checker ({st['rounds'][-1]['dir']}); a new round starts "
              "after its verdict")
        return 0
    if len(st["rounds"]) >= st["max"]:
        raise VideoError(f"the {stage} check used all {st['max']} rounds; the owner decides what happens next "
                         f"(the owner may run: organism video check {d} --stage {stage} --max {st['max'] + 2})", 1)
    n = len(st["rounds"]) + 1
    # evidence first (render the stills / decode the film), then the requirement list
    if stage == "board":
        stills = cmd_storyboard(d, type("A", (), {"beat": None})())
        sheet = cmd_sheet(d, type("A", (), {"per_beat": 4, "from_video": False})())
    else:
        r = rendered(d, s)
        p = probe_numbers(inside(d, r["file"]))
        stills = final_stills(d, s)
        sheet = cmd_sheet(d, type("A", (), {"per_beat": 4, "from_video": True})())
    rd, _ = make_round(d, s, stage, n)
    V = "video"
    for i, b in enumerate(s["beats"]):
        bid, r = b["id"], stills[b["id"]]
        img = str(inside(d, r["file"]))
        txt = [x for x in r["problems"] if x.startswith(("text ", "the beat's words"))]
        flat = [x for x in r["problems"] if x not in txt]        # empty/black frame, blown highlights, encoder loss
        assess.add(rd, f"{bid}.frame", "frame", f"key frame at {r['t']} s ({r['file']}); machine: " +
                   ("; ".join(flat) if flat else f"not empty (brightness {r['mean']}, variation {r['std']})" +
                    (f", {r['psnr']} dB against the rendered frame" if isinstance(r.get("psnr"), (int, float)) else "")),
                   file=img, ok=not flat, tool=V)
        if words_of(b):
            tx = ", ".join(f"{t['text'][:30]!r} {t['contrast']}:1 {t['size']:.0f}px" for t in r.get("texts", [])
                           if t.get("opacity", 1) >= 0.5)[:400]
            assess.add(rd, f"{bid}.words", "frame", f"text on the key frame: {tx or 'none'}; machine: " +
                       ("; ".join(txt) if txt else "contrast, size, edges and words all pass"), file=img, ok=not txt, tool=V)
            tp = [x for x in sheet.get("text", []) if x["beat"] == bid]
            if stage != "final":
                assess.add(rd, f"{bid}.words", "frame", f"the words through the beat (contact sheet row {bid}); machine: "
                           + ("; ".join(f"at {x['t']} s {x['problem']}" for x in tp)[:600] if tp else
                              "contrast, size and edges pass on the middle samples"),
                           file=str(inside(d, sheet["sheet"])), ok=not tp, tool=V)
        if i:
            jf = sheet["joins"].get(bid)
            pops = [p for p in sheet["pops"] if p["beat"] == bid]
            assess.add(rd, f"{bid}.flow", "frame", f"join into {bid}, every frame of the move ({jf}); machine: " + (
                "; ".join(f"pop at {p['t']} s (change {p['change']})" for p in pops) if pops else "no pop inside the beat"),
                file=str(inside(d, jf)), ok=not pops, tool=V)
        if stage == "final":
            sb = inside(d, f"storyboard/{bid}.png")
            if sb.is_file():
                assess.add(rd, f"{bid}.board", "frame", f"storyboard still of {bid}", file=str(sb))
                assess.add(rd, f"{bid}.board", "frame", f"the same moment decoded from the film ({r['file']})", file=img)
    assess.add(rd, "film.sheet", "frame", f"contact sheet ({sheet['sheet']}): rows are beats, 4 frames each",
               file=str(inside(d, sheet["sheet"])))
    if stage == "final":
        st_ = read_json(inside(d, "out/render.json"), {}).get("stutters") or []
        sk = [f"stutter at {x['t']} s ({x['ratio']}x the frames around it)" for x in st_[:6]]
        assess.add(rd, "film.file", "command", f"probe: {p['container']} {p['width']}x{p['height']} {p['fps']} fps "
                   f"{p['duration']} s {p['frames']} frames" + ("; " + "; ".join(p["problems"] + sk) if p["problems"] or sk
                                                              else "; motion continuous (no stutter)"),
                   ok=not p["problems"] and not sk, tool=V)
    parts = parts_of(s)
    for k in range(1, len(parts) + 1):
        write(d, f"assess/{stage}_{n}/CHECKER_{k}.md", checker_task(d, rd, stage, n, st["max"], k, parts))
    st["rounds"].append({"n": n, "dir": str(rd.relative_to(d)), "state": "checking", "at": now(), "by": assess.who(),
                         "member": member(), "parts": len(parts), "parts_done": {}, "stamp": stamp(d, stage)})
    st.update(state="checking", stamp=stamp(d, stage))
    save_loop(d, lp)
    j = assess.judge(rd)
    nreq = len(json.loads((rd / "requirements.json").read_text())["requirements"])
    print(f"{stage} check, round {n} of {st['max']}: {nreq} requirements in {len(parts)} part(s) of up to {PART} beats")
    for x in j["open"]:
        if "a check failed" in x:
            print(f"  machine check failed: {x}")
    print(maybe_queue(d, rd / "CHECKER_1.md", a.no_queue))
    return 0


def cmd_verdict(d: Path, a) -> int:
    import assess
    spec(d)
    lp = load_loop(d)
    for x in refresh(d, lp):
        print(x)
    stage = a.stage or next((k for k in ("final", "board") if lp["stages"].get(k, {}).get("state") == "checking"), None)
    st = lp["stages"].get(stage or "")
    if not st or st.get("state") != "checking" or not st["rounds"]:
        raise VideoError("no check round is waiting for a verdict (organism video check first; a scene or film that "
                         "changed after the round started needs a new round)", 1)
    rnd = st["rounds"][-1]
    rd = inside(d, rnd["dir"])
    if rnd.get("stamp") and rnd["stamp"] != stamp(d, stage):
        raise VideoError("the scene or film changed after this round's evidence was gathered: start a new round", 1)
    nparts = int(rnd.get("parts") or 1)
    done = rnd.setdefault("parts_done", {})
    k = a.part or next((i for i in range(1, nparts + 1) if str(i) not in done), None)
    if not k or not 1 <= k <= nparts:
        raise VideoError(f"part is 1 to {nparts}")
    if str(k) in done:
        raise VideoError(f"part {k} of this round is answered already (by {done[str(k)]}); answer another part")
    try:
        vdoc = json.loads(Path(a.file).read_text())
    except (OSError, ValueError) as e:
        raise VideoError(f"{a.file} can't be read as JSON ({type(e).__name__})")
    req = json.loads((rd / "requirements.json").read_text())["requirements"]
    allowed = {q["id"] for q in part_reqs(req, parts_of(spec(d))[k - 1], k == nparts)}
    per = vdoc.get("per_req") if isinstance(vdoc, dict) else None
    if not isinstance(per, list) or not per or any(not isinstance(p, dict) or p.get("req") not in allowed for p in per):
        raise VideoError(f"part {k} answers only its own requirements: {', '.join(sorted(allowed))}")
    try:
        me = assess.who()
    except assess.Refused as e:
        raise VideoError(str(e))
    items = json.loads((rd / "evidence.json").read_text())["items"]
    if me in {e.get("made_by") for e in items}:
        raise VideoError("this session gathered evidence here, so it can't judge it: a different session gives the verdict")
    write(d, f"{rnd['dir']}/verdict_parts/{k}.json", json.dumps({"per_req": per, "made_by": me, "at": now()}, indent=1))
    done[str(k)] = me
    left = [i for i in range(1, nparts + 1) if str(i) not in done]
    if left:
        save_loop(d, lp)
        print(f"part {k} of {nparts} recorded. " + maybe_queue(d, rd / f"CHECKER_{left[0]}.md", a.no_queue))
        return 0
    merged = []
    for i in range(1, nparts + 1):
        merged += (read_json(inside(d, f"{rnd['dir']}/verdict_parts/{i}.json"), {}) or {}).get("per_req", [])
    try:
        assess.verdict(rd, {"per_req": merged})
    except assess.Refused as e:
        done.pop(str(k), None)
        save_loop(d, lp)
        raise VideoError(str(e))
    j = assess.judge(rd)
    rnd.update(state="passed" if j["done"] else "failed", open=j["open"], judged_by=me, judged_at=now())
    n = rnd["n"]
    if j["done"]:
        st["state"] = "passed"
        save_loop(d, lp)
        nxt = (f"render the film: organism video render {d}" if stage == "board" else
               "the film is checked: out/ holds it; organism video status shows the summary")
        print(f"PASS: the {stage} check passed in round {n}. Next: {nxt}")
        return 0
    fix = [f"# Fix after the {stage} check, round {n} of {st['max']}", "", f"Video folder: {d}", "",
           "A different session found these open. Fix each one in scene/look.js or video.json, look at the picture "
           "again, then start the next round:", ""]
    fix += [f"- {x}" for x in j["open"]]
    fix += ["", f"Why, per requirement: {rd / 'verdict.json'}", "", f"When every item is fixed: organism video check {d}"
            + (" --stage final" if stage == "final" else ""), ""]
    tf = write(d, f"assess/{stage}_{n}/FIX.md", "\n".join(fix))
    if n >= st["max"]:
        st["state"] = "stopped"
        save_loop(d, lp)
        msg = (f"Video check of '{d.name}' stopped after {n} rounds ({stage}); still open: "
               + "; ".join(x[:80] for x in j["open"][:3]))
        told = tell_owner(d, msg, round=n, state="stopped", stage=stage)
        print(f"STOPPED: {msg}. " + ("The owner is told; end your session." if told else
              f"The owner decides (more rounds: organism video check {d} --max {n + 2}, run by the owner)."))
        return 1
    st["state"] = "fixing"
    save_loop(d, lp)
    print(f"FAIL: round {n} of {st['max']}; {len(j['open'])} open. " + maybe_queue(d, tf, a.no_queue))
    return 1


# ------------------------------------------------------------------ render + probe
MIN_BITRATE = 4_000_000       # small films get at least this (0.2 bits a pixel is far too little at 320x180)


def bpp() -> float:
    """Encoder bits per pixel per frame (WebCodecs): 0.2 keeps the dithered gradients and fine edges at 1080p
    (about 25 Mbit/s at 1080p60), and never less than MIN_BITRATE. VIDEO_BPP overrides both (0.02-1)."""
    try:
        v = float(os.environ.get("VIDEO_BPP") or 0.2)
    except ValueError:
        v = 0.2
    return min(1.0, max(0.02, v))


def find_stutters(jumps: list, cuts: set, fps: int) -> list[dict]:
    """Frames whose change from the frame before is STUTTER times the change around them (median of the two frames
    before and the two after): the motion skips (a camera that jumps at a join, an object that teleports). A big
    change at a beat's first frame is a cut and is not counted."""
    out = []
    for i in range(2, len(jumps) - 2):
        j = jumps[i]
        if j is None or j < STUTTER_MIN:
            continue
        nb = sorted(x or 0 for x in (jumps[i - 2], jumps[i - 1], jumps[i + 1], jumps[i + 2]))
        ref = max(0.25, (nb[1] + nb[2]) / 2)
        if j > STUTTER * ref and not (i in cuts and j > CUT):
            out.append({"frame": i, "t": round(i / fps, 3), "change": round(j, 2), "ratio": round(j / ref, 1)})
    return out


def cmd_render(d: Path, a) -> int:
    s = spec(d)
    need_script_ok(s)
    lp = load_loop(d)
    for x in refresh(d, lp):
        print(x)
    board = lp["stages"].get("board", {}).get("state")
    if a.unchecked and not is_owner():
        raise VideoError("--unchecked is the owner's choice (from your own Terminal); a session renders only after "
                         "the storyboard check passed, or --draft", 1)
    if not a.draft and board != "passed" and not a.unchecked:
        raise VideoError("the storyboard check has not passed for this scene: run organism video check first (a "
                         "separate session judges the stills), or --draft for a rough cut to judge the pace", 1)
    w, h, fps, out = s["width"], s["height"], s["fps"], "out/video.mp4"
    if a.draft:
        w, h, fps, out = (s["width"] // 4) * 2, (s["height"] // 4) * 2, min(30, s["fps"]), "out/draft.mp4"
    keep = [{"t": beat_key(b), "out": f"frames/{'draft_' if a.draft else ''}{b['id']}.png"} for b in s["beats"]]
    for old in ("out/video.mp4", "out/video.webm") if not a.draft else ("out/draft.mp4", "out/draft.webm"):
        p = inside(d, old)
        if p.is_file():
            p.unlink()
    t0 = time.time()
    total = round(s["seconds"] * fps)
    r = job(d, s, {"cmd": "render", "width": w, "height": h, "fps": fps, "out": out, "keep": keep,
                   "encoder": a.encoder, "prefer": a.container, "draft": bool(a.draft), "bitsPerPixel": bpp(),
                   "minBitrate": 0 if os.environ.get("VIDEO_BPP") else MIN_BITRATE},
            "render", steps=total + len(keep))
    got = probe_numbers(inside(d, r["file"]), {**s, "width": w, "height": h, "fps": fps})
    if got["problems"]:
        inside(d, r["file"]).unlink(missing_ok=True)
        raise VideoError("the encoded file is not what was asked: " + "; ".join(got["problems"]), 1)
    cuts = {round(b["start"] * fps) for b in s["beats"]}
    pops, holds, run = [], [], 0
    for i, row in enumerate(r["stats"]):           # [mean, std, change, change without the words]
        jump = row[2]
        if i and jump > POP and i not in cuts:
            pops.append({"frame": i, "t": round(i / fps, 3), "change": jump})
        run = run + 1 if i and jump == 0 else 0
        if run == int(HOLD_SEC * fps):
            holds.append({"from_t": round((i - run) / fps, 3)})
    empty = [i for i, row in enumerate(r["stats"]) if row[1] < FLAT_STD]
    # skips are judged without the words (they may change at a join); pops and dead holds on the whole picture
    stutters = find_stutters([x[3] if len(x) > 3 else x[2] for x in r["stats"]], cuts, fps)
    rep = {"made": now(), "file": r["file"], "draft": bool(a.draft), "unchecked": bool(a.unchecked and board != "passed"),
           "encoder": r["encoder"], "container": r["container"], "codec": r["codec"], "width": w, "height": h,
           "fps": fps, "frames": r["frames"], "seconds": r["seconds"], "elapsed_s": round(time.time() - t0, 1),
           "pops": pops, "stutters": stutters, "dead_holds": holds, "empty_frames": empty[:50], "empty_count": len(empty),
           "scene_errors": r.get("errors", [])[:5], "frame_sha256": r["hashes"]}
    write(d, "out/render.json" if not a.draft else "out/draft.json", json.dumps(rep, indent=1))
    if not a.draft:
        refresh(d, load_loop(d))                  # a new film opens a passed final check again
    print(f"rendered {r['frames']} frames {w}x{h} at {fps} fps -> {d / r['file']} ({r['container']}, {r['codec']}, "
          f"{r['encoder']}) in {rep['elapsed_s']} s")
    for p in pops[:10]:
        print(f"  POP at {p['t']} s (frame {p['frame']}): the picture jumps by {p['change']}")
    for x in stutters[:10]:
        print(f"  STUTTER at {x['t']} s (frame {x['frame']}): the picture changes {x['ratio']}x more than the frames "
              "around it (a skip in the camera or the subject; motion should be continuous)")
    for hd in holds[:10]:
        print(f"  dead hold from {hd['from_t']} s: nothing moves for {HOLD_SEC} s or more")
    if empty:
        print(f"  {len(empty)} empty frame(s), first at {empty[0] / fps:.2f} s")
    if not a.draft:
        print(f"Next: the final frame study by another session: organism video check {d} --stage final")
    return 0


def _boxes(b: bytes, off: int, end: int):
    while off + 8 <= end:
        size, kind = struct.unpack(">I4s", b[off:off + 8])
        hdr = 8
        if size == 1:
            size, hdr = struct.unpack(">Q", b[off + 8:off + 16])[0], 16
        elif size == 0:
            size = end - off
        if size < hdr:
            return
        yield kind.decode("latin-1"), off + hdr, off + size
        off += size


def parse_mp4(b: bytes) -> dict:
    info = {"container": "mp4"}
    def walk(off, end, path):
        for kind, s0, e0 in _boxes(b, off, end):
            if kind in ("moov", "trak", "mdia", "minf", "stbl"):
                walk(s0, e0, path + [kind])
            elif kind == "mvhd":
                v = b[s0]
                ts, du = (struct.unpack(">IQ", b[s0 + 20:s0 + 32]) if v == 1 else struct.unpack(">II", b[s0 + 12:s0 + 20]))
                info["duration"] = du / ts if ts else 0
            elif kind == "tkhd":
                v = b[s0]
                o = s0 + (88 if v == 1 else 76)
                w, h = struct.unpack(">II", b[o:o + 8])
                if w and h:
                    info["width"], info["height"] = w >> 16, h >> 16
            elif kind == "mdhd" and "video_ts" not in info:
                v = b[s0]
                ts, du = (struct.unpack(">IQ", b[s0 + 20:s0 + 32]) if v == 1 else struct.unpack(">II", b[s0 + 12:s0 + 20]))
                info["_mdhd"] = (ts, du)
            elif kind == "hdlr" and b[s0 + 8:s0 + 12] == b"vide":
                info["video_ts"] = info.get("_mdhd")
            elif kind == "stsd" and "codec" not in info:
                info["codec"] = b[s0 + 12:s0 + 16].decode("latin-1")
            elif kind == "stts" and "frames" not in info:
                n = struct.unpack(">I", b[s0 + 4:s0 + 8])[0]
                fr = 0
                for k in range(n):
                    c, _ = struct.unpack(">II", b[s0 + 8 + 8 * k:s0 + 16 + 8 * k])
                    fr += c
                info["frames"] = fr
    walk(0, len(b), [])
    ts = info.pop("video_ts", None) or info.get("_mdhd")
    info.pop("_mdhd", None)
    if ts and ts[0]:
        info["duration"] = ts[1] / ts[0]
    return info


def _vint(b: bytes, o: int, strip: bool):
    first = b[o]
    n = 1
    while n <= 8 and not first & (0x80 >> (n - 1)):
        n += 1
    if n > 8:
        raise ValueError("bad EBML")
    v = first & ((0xFF >> n) if strip else 0xFF)
    for k in range(1, n):
        v = (v << 8) | b[o + k]
    unknown = strip and v == (1 << (7 * n)) - 1
    return v, n, unknown


def parse_webm(b: bytes) -> dict:
    info = {"container": "webm", "frames": 0}
    masters = {0x18538067, 0x1549A966, 0x1654AE6B, 0xAE, 0xE0, 0x1F43B675, 0xA0}
    scale = [1000000]
    def walk(off, end):
        while off < end:
            eid, n1, _ = _vint(b, off, False)
            size, n2, unknown = _vint(b, off + n1, True)
            s0 = off + n1 + n2
            e0 = end if unknown else min(end, s0 + size)
            if eid in masters:
                walk(s0, e0)
            elif eid == 0x2AD7B1:
                scale[0] = int.from_bytes(b[s0:e0], "big")
            elif eid == 0x4489:
                info["_dur"] = struct.unpack(">f" if e0 - s0 == 4 else ">d", b[s0:e0])[0]
            elif eid == 0x86 and "codec" not in info:
                info["codec"] = b[s0:e0].decode("latin-1")
            elif eid == 0xB0:
                info["width"] = int.from_bytes(b[s0:e0], "big")
            elif eid == 0xBA:
                info["height"] = int.from_bytes(b[s0:e0], "big")
            elif eid == 0xE7:
                cluster[0] = int.from_bytes(b[s0:e0], "big")
            elif eid in (0xA3, 0xA1):
                info["frames"] += 1
                _, tn, _ = _vint(b, s0, True)
                stamps.append(cluster[0] + struct.unpack(">h", b[s0 + tn:s0 + tn + 2])[0])
            off = e0
    cluster, stamps = [0], []
    walk(0, len(b))
    dur = info.pop("_dur", None)
    if len(stamps) >= 2 and max(stamps) > min(stamps):
        # a WebM stores when each frame starts; the film lasts one frame longer than the last start
        step = (max(stamps) - min(stamps)) / (len(stamps) - 1)
        info["duration"] = (max(stamps) - min(stamps) + step) * scale[0] / 1e9
    elif dur is not None:
        info["duration"] = dur * scale[0] / 1e9
    return info


def probe_numbers(p: Path, s: dict | None = None) -> dict:
    if not p.is_file():
        raise VideoError(f"no file {p}", 1)
    b = p.read_bytes()
    try:
        info = parse_mp4(b) if b[4:8] == b"ftyp" else parse_webm(b) if b[:4] == b"\x1a\x45\xdf\xa3" else None
    except (struct.error, ValueError, IndexError) as e:
        raise VideoError(f"{p.name} can't be read as a video ({type(e).__name__})", 1)
    if info is None:
        raise VideoError(f"{p.name} is neither MP4 nor WebM", 1)
    dur, fr = info.get("duration") or 0, info.get("frames") or 0
    info["fps"] = round(fr / dur, 3) if dur else 0
    info["duration"] = round(dur, 4)
    info["bytes"] = len(b)
    probs = []
    if not fr:
        probs.append("the file holds no frames")
    if s:
        want_fps, want_frames = s["fps"], round(s["seconds"] * s["fps"])
        if (info.get("width"), info.get("height")) != (s["width"], s["height"]):
            probs.append(f"size {info.get('width')}x{info.get('height')}, asked {s['width']}x{s['height']}")
        if abs(info["fps"] - want_fps) > 0.05:
            probs.append(f"{info['fps']} fps, asked {want_fps}")
        if fr != want_frames:
            probs.append(f"{fr} frames, asked {want_frames}")
        if abs(dur - s["seconds"]) > 1.5 / want_fps:
            probs.append(f"{dur:.3f} s long, asked {s['seconds']} s")
    info["problems"] = probs
    return info


def final_stills(d: Path, s: dict) -> dict:
    """The key frame of every beat decoded from the rendered file (what the viewer sees), with the machine checks
    the scene can still answer (text boxes come from the scene at the same time)."""
    r = rendered(d, s)
    shots = [{"t": beat_key(b), "out": f"frames/final_{b['id']}.png"} for b in s["beats"]]
    for x, b in zip(shots, s["beats"]):                 # the same frame as the renderer drew it: what encoding lost
        if not r.get("draft") and inside(d, f"frames/{b['id']}.png").is_file():
            x["ref"] = f"frames/{b['id']}.png"
    out = job(d, s, {"cmd": "grab", "video": r["file"], "shots": shots}, "final")
    txt = job(d, s, {"cmd": "stills", "shots": [{"t": x["t"], "out": None, "text": True} for x in shots]}, "final_text")
    res = {}
    for b, g, t in zip(s["beats"], out["shots"], txt["shots"]):
        g = {**g, "texts": t.get("texts", [])}
        res[b["id"]] = {"t": g["t"], "file": g["out"], "mean": g["mean"], "std": g["std"], "texts": g["texts"],
                        "psnr": g.get("psnr"), "problems": judge_still(s, b, {**g, "ground_luma": ground_luma(d, s)})}
    return res


def cmd_probe(arg: str, as_json: bool) -> int:
    p = Path(arg)
    s, d = None, None
    if p.is_dir():
        d = folder(arg)
        s = spec(d)
        r = rendered(d, s)
        p = inside(d, r["file"])
        if r.get("draft"):
            s = None
    info = probe_numbers(p, s)
    if d is not None and s is not None:
        try:
            shots = [{"t": beat_key(b), "out": None} for b in s["beats"]][:12]
            g = job(d, s, {"cmd": "grab", "video": str(p.relative_to(d)), "shots": shots}, "probe")
            info["decoded"] = {"width": g["meta"]["width"], "height": g["meta"]["height"], "duration": g["meta"]["duration"]}
            empty = [x["t"] for x in g["shots"] if x["std"] < FLAT_STD]
            info["frames_checked"] = len(g["shots"])
            if empty:
                info["problems"].append(f"empty frames at {', '.join(str(t) for t in empty)} s")
        except VideoError as e:
            if e.code != 5:
                raise
            info["frames_checked"] = 0
            info["note"] = "frames not decoded: the browser is not set up (organism browser setup)"
    if as_json:
        print(json.dumps(info, indent=1))
    else:
        print(f"{p.name}: {info['container']} {info.get('codec')} {info.get('width')}x{info.get('height')} "
              f"{info['fps']} fps {info['duration']} s {info.get('frames')} frames"
              + (f", {info['frames_checked']} decoded frames checked" if info.get("frames_checked") else ""))
        for x in info["problems"]:
            print(f"  PROBLEM {x}")
        if info.get("note"):
            print(f"  note: {info['note']}")
    return 1 if info["problems"] else 0


# ------------------------------------------------------------------ new + status
BRIEF = """\
# Brief: {title}

{brief}

Answer in one line each before the storyboard (from Cinetic Studio's method; a film that cannot answer is not ready):
- The story in one sentence (use "until", "then" or "so"):
- The poster frame (a crafted image, not a centred line):
- The film's one material or picture:
- Where its contrast of scale is:

Format: {w}x{h}, {fps} fps, {sec} s. No sound is added by this tool.
"""


def cmd_new(a) -> int:
    d = folder(a.dir, must_exist=False)
    if d.exists() and any(d.iterdir()):
        raise VideoError(f"{a.dir} exists and is not empty: choose a new folder")
    m = re.fullmatch(r"(\d+)x(\d+)", a.size or "")
    if not m:
        raise VideoError("--size is WIDTHxHEIGHT, e.g. 1920x1080")
    w, h = int(m.group(1)), int(m.group(2))
    sec = float(a.seconds)
    if not 1 <= sec <= 600:
        raise VideoError("--seconds 1 to 600")
    n = a.beats or max(1, min(16, round(sec / 2.2)))
    edges = [round(sec * i / n, 3) for i in range(n + 1)]
    beats = [{"id": f"b{i + 1}", "start": edges[i], "end": edges[i + 1], "words": "", "picture": ""} for i in range(n)]
    s = {"title": a.title or d.name, "brief": a.brief, "width": w, "height": h, "fps": int(a.fps), "seconds": sec,
         "scene": "scene/index.html", "beats": beats, "made": now()}
    d.mkdir(parents=True, exist_ok=True)
    try:
        write(d, "video.json", json.dumps(s, indent=1))
        spec(d)
    except VideoError:
        shutil.rmtree(d, ignore_errors=True)
        raise
    shutil.copytree(TEMPLATE, inside(d, "scene"))
    rel = os.path.relpath(d)
    write(d, "BRIEF.md", BRIEF.format(title=s["title"], brief=a.brief, w=w, h=h, fps=s["fps"], sec=sec))
    guide = (HERE / "templates" / "GUIDE.md").read_text().replace("{dir}", rel).replace("{max}", str(DEFAULT_MAX))
    write(d, "GUIDE.md", guide)
    print(f"video folder {d}: {w}x{h}, {s['fps']} fps, {sec} s, {n} empty beats")
    print(f"Next: read {rel}/GUIDE.md (step 1: the script)")
    return 0


def cmd_status(d: Path, as_json: bool) -> int:
    s = spec(d)
    bad, _, rows = rehearse(s)
    lp = load_loop(d)
    changed = refresh(d, lp)
    rr = read_json(inside(d, "out/render.json"), None)
    sb = [b["id"] for b in s["beats"] if inside(d, f"storyboard/{b['id']}.png").is_file()]
    stages = {k: {"state": v.get("state"), "rounds": len(v.get("rounds", [])), "max": v.get("max"),
                  "open": (v.get("rounds") or [{}])[-1].get("open", [])} for k, v in lp["stages"].items()}
    if bad:
        nxt = f"fix the script: organism video script {d}"
    elif len(sb) < len(s["beats"]):
        nxt = f"make the storyboard: organism video storyboard {d}"
    elif stages.get("board", {}).get("state") != "passed":
        st = stages.get("board", {}).get("state")
        nxt = {"checking": "a separate session is checking the storyboard",
               "fixing": "fix the open items (assess/board_<n>/FIX.md), then organism video check again",
               "changed": f"the scene changed since its check: organism video check {d}",
               "stopped": "the owner decides: the storyboard check used all its rounds"}.get(st, f"organism video check {d}")
    elif not rr or rr.get("draft"):
        nxt = f"render the film: organism video render {d}"
    elif stages.get("final", {}).get("state") != "passed":
        st = stages.get("final", {}).get("state")
        nxt = {"checking": "a separate session is studying the final frames",
               "fixing": "fix the open items, re-render, then organism video check --stage final",
               "changed": f"the film or scene changed since its check: organism video check {d} --stage final",
               "stopped": "the owner decides: the final check used all its rounds"}.get(st, f"organism video check {d} --stage final")
    else:
        nxt = f"done: {rr['file']}"
    out = {"title": s.get("title"), "size": f"{s['width']}x{s['height']}", "fps": s["fps"], "seconds": s["seconds"],
           "beats": len(s["beats"]), "script_problems": bad, "storyboard": sb, "checks": stages,
           "changed": changed, "render": {k: rr[k] for k in ("file", "container", "codec", "encoder", "frames", "unchecked", "elapsed_s")
                      if k in rr} if rr else None, "next": nxt}
    if as_json:
        print(json.dumps(out, indent=1))
        return 0
    print(f"{out['title']}: {out['size']} {out['fps']} fps {out['seconds']} s, {out['beats']} beats")
    print(f"  script: {'ok' if not bad else str(len(bad)) + ' problem(s)'}; storyboard stills: {len(sb)}/{len(s['beats'])}")
    for k, v in stages.items():
        print(f"  {k} check: {v['state']} (round {v['rounds']} of {v['max']})")
    if rr:
        print(f"  film: {rr.get('file')} ({rr.get('container')}, {rr.get('encoder')})")
    for x in changed:
        print(f"  {x}")
    print(f"Next: {nxt}")
    return 0


# ------------------------------------------------------------------ CLI
def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="organism video", description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog="guide: docs/VIDEO.md")
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("dir")
    n.add_argument("--brief", required=True)
    n.add_argument("--title")
    n.add_argument("--seconds", type=float, default=16.0)
    n.add_argument("--fps", type=int, default=60)
    n.add_argument("--size", default="1920x1080")
    n.add_argument("--beats", type=int)
    for name in ("script", "status", "probe"):
        p = sub.add_parser(name)
        p.add_argument("dir")
        if name != "script":
            p.add_argument("--json", action="store_true")
    p = sub.add_parser("storyboard")
    p.add_argument("dir")
    p.add_argument("--beat")
    p = sub.add_parser("sheet")
    p.add_argument("dir")
    p.add_argument("--per-beat", type=int, default=4)
    p.add_argument("--from-video", action="store_true")
    p = sub.add_parser("check")
    p.add_argument("dir")
    p.add_argument("--stage", choices=("board", "final"), default="board")
    p.add_argument("--max", type=int)
    p.add_argument("--no-queue", action="store_true")
    p = sub.add_parser("verdict")
    p.add_argument("dir")
    p.add_argument("--file", required=True)
    p.add_argument("--stage", choices=("board", "final"))
    p.add_argument("--part", type=int)
    p.add_argument("--no-queue", action="store_true")
    p = sub.add_parser("render")
    p.add_argument("dir")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--unchecked", action="store_true")
    p.add_argument("--encoder", choices=("auto", "webcodecs", "ffmpeg"), default=os.environ.get("VIDEO_ENCODER", "auto"))
    p.add_argument("--container", choices=("mp4", "webm"), default="mp4")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "new":
            return cmd_new(a)
        if a.cmd == "probe":
            return cmd_probe(a.dir, a.json)
        d = folder(a.dir)
        if a.cmd == "script":
            return cmd_script(d, a)
        if a.cmd == "status":
            return cmd_status(d, a.json)
        if a.cmd == "storyboard":
            res = cmd_storyboard(d, a)
            return 1 if any(r["problems"] for r in res.values()) else 0
        if a.cmd == "sheet":
            rep = cmd_sheet(d, a)
            return 1 if rep["pops"] or rep["empty"] or rep["text"] else 0
        if a.cmd == "check":
            if a.max is not None and not 1 <= a.max <= 12:
                raise VideoError("--max 1 to 12")
            return cmd_check(d, a)
        if a.cmd == "verdict":
            return cmd_verdict(d, a)
        if a.cmd == "render":
            return cmd_render(d, a)
    except VideoError as e:
        print(f"video: {e}", file=sys.stderr)
        return e.code
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
