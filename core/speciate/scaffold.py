"""scaffold.py — write the standard files of one member: CLAUDE.md (+ AGENTS.md symlink), CANON.md,
.swarms/state.json, .swarms/HANDOFF.md, outputs/ (the member's artifacts). Used by `organism init` (root) and `organism speciate` (stewards, sub-roots).
Existing files are never overwritten."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE), str(KIT / "rules")]
import organism_common as oc  # noqa: E402
import tmpl  # noqa: E402
import render as rules_render  # noqa: E402

CHARTER = {"root": "root/CLAUDE.md.tmpl", "steward": "steward/CLAUDE.md.tmpl", "subroot": "subroot/CLAUDE.md.tmpl"}


def _write_new(p: Path, text: str, created: list) -> None:
    if p.exists() or p.is_symlink():
        return
    oc.atomic_write(p, text)
    created.append(p)


def mirror_agents_md(d: Path) -> str:
    """AGENTS.md -> CLAUDE.md symlink, so codex / opencode / agy load the same charter. Returns the state."""
    a, c = d / "AGENTS.md", d / "CLAUDE.md"
    if not c.exists():
        return "NO_CLAUDE_MD"
    if a.is_symlink():
        if os.readlink(a) == "CLAUDE.md":
            return "SYMLINK_OK"
        return "WRONG_TARGET"
    if a.exists():
        return "MANUAL"
    a.symlink_to("CLAUDE.md")
    return "CREATED"


def write_member(root: Path, m: dict, *, name: str, anti_binder: str, parent_claude: str = "") -> list[Path]:
    d = root / m["dir"]
    d.mkdir(parents=True, exist_ok=True)
    (d / ".swarms").mkdir(exist_ok=True)
    created: list[Path] = []
    if not (d / "outputs").exists():          # artifact convention: what this member produces for others
        (d / "outputs").mkdir()
        (d / "outputs" / ".keep").touch()
    owns = m.get("owns", [])
    v = {"ID": m["id"], "NAME": name, "KIT": str(KIT), "BINDER": m["binder"], "PARENT": m.get("parent") or "owner",
         "PARENT_CLAUDE": parent_claude, "PIPE": m["pipe"] if m["pipe"] != "default" else "the organism default (see: organism pipe)", "LEVEL": m["level"], "CREATED_AT": m["created_at"],
         "OWNS": "\n".join(owns), "ANTI_BINDER": anti_binder, "KIND": m["kind"],
         "PARENT_JSON": json.dumps(m.get("parent")), "BINDER_JSON": json.dumps(m["binder"]),
         "ANTI_BINDER_JSON": json.dumps(anti_binder), "OWNS_JSON": json.dumps(owns)}
    charter = rules_render.apply_block(tmpl.render(CHARTER[m["kind"]], v))
    _write_new(d / "CLAUDE.md", charter, created)
    mirror_agents_md(d)
    _write_new(d / "CANON.md", tmpl.render("CANON.md.tmpl", v), created)
    state = tmpl.render("state.json.tmpl", v)
    json.loads(state)  # the template must stay valid JSON after filling
    _write_new(d / ".swarms" / "state.json", state, created)
    _write_new(d / ".swarms" / "HANDOFF.md", tmpl.render("HANDOFF.md.tmpl", v), created)
    return created
