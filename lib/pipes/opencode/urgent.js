// urgent.js — OpenCode plugin (loaded by lib/pipes/open_config.py for every open-pipe session, both run modes).
// Delivers walls/URGENT_<member>.json to an OpenCode session exactly as the Claude pipe's PreToolUse hook does: before
// each tool call it runs core/hooks/urgency_hook.sh; when that exits 2 (a signed signal for this member), the tool
// call is refused with the signal's text, so the model reads it (owner 2026-12-14: "approaching its budget writes
// its handoff and ends cleanly"; before this, the wind-down reached only Claude sessions).
import { spawnSync } from "node:child_process"
import { fileURLToPath } from "node:url"
import path from "node:path"

const HOOK = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../core/hooks/urgency_hook.sh")

export const OrganismUrgent = async () => ({
  "tool.execute.before": async () => {
    if (!process.env.ORGANISM_ROOT) return
    const r = spawnSync("bash", [HOOK], { input: "", env: process.env, encoding: "utf8", timeout: 10000 })
    if (r.status === 2) {
      throw new Error((r.stderr || "URGENT signal").trim() + "\n(This tool call was not run; act on the signal first.)")
    }
  },
})
