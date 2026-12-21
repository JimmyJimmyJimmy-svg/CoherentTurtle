// lean.js — OpenCode plugin for models with a small context window (loaded by lib/pipes/open_config.py when the
// session's window is 32K or less; the same rule in both run modes, keyed on the model's budget, never on the mode).
// Owner 2026-12-21: a turtle on an 8K model "fails over and over because it runs out of context". Measured on
// 0.1.6.1 (Qwen3.5-4B tokenizer): OpenCode's first request was 8,388 tokens before any work: its own generic system
// prompt (~2.2K), the member's charter inlined (~2.3K), our task prompt (~1.5K) and the tool descriptions (~2.4K).
// An 8K window refused it. This plugin keeps what the model needs to act and moves the rest out of the start:
//   - OpenCode's generic system prompt -> a short one (the <env> block is kept as is)
//   - the charter files OpenCode inlines (AGENTS.md -> CLAUDE.md) -> their paths, to read when the task needs them
//     (the task prompt already names the member, its purpose and how to act)
//   - each tool's description -> one or two lines (parameters unchanged)
// Hooks verified with the pinned OpenCode 1.19.6: experimental.chat.system.transform (edit output.system in place;
// a new array is ignored) and tool.definition.

const SYSTEM = [
  "You are a careful agent that does the task in the user's message on this computer, using the tools.",
  "- Work in small steps. Check each step by running it (tests, the command, the page) before you call it done.",
  "- Read only what you need: search first (grep, glob), then read files in parts (offset, limit).",
  "- Put work in files, not in chat. Use absolute paths. Stay inside the folders you were given.",
  "- Keep messages short. When done, say in two or three lines what you did and what you checked.",
].join("\n")

const TOOLS = {
  bash: "Run a bash command and return its output. Use workdir instead of cd. For files prefer the file tools " +
        "(read, write/edit or apply_patch, grep, glob). Quote paths that contain spaces. Long output is cut.",
  read: "Read a file (absolute path). Lines come numbered. For a big file read a part: offset (first line) and limit.",
  write: "Create a file or replace all of it (absolute path). Read an existing file before replacing it.",
  edit: "Replace oldString with newString in a file (absolute path). oldString must match the file exactly (as read, " +
        "without line numbers) and be unique, or set replaceAll. Read the file first.",
  glob: "Find files by name pattern, e.g. **/*.py. Returns paths.",
  grep: "Search file contents with a regular expression. Returns matching files and lines. include filters files, " +
        "e.g. *.py.",
  // OpenCode offers apply_patch instead of edit/write for some model ids (gpt-*): keep it short too
  apply_patch: "Change files with a patch: add, update or delete files (absolute paths). Read a file before you " +
               "patch it; the context lines must match the file exactly.",
  // on only when the owner's web switch is on (Settings > What Turtle can do); the switch is never overridden here
  webfetch: "Read a web page (url) as text or markdown. Long pages are cut: ask for what you need.",
  websearch: "Search the web. Returns results with titles, links and short text.",
}

function lean(text) {
  if (typeof text !== "string") return text
  const env = text.match(/Here is some useful information about the environment[\s\S]*?<\/env>/)
  const files = [...text.matchAll(/^Instructions from: (.+)$/gm)].map((m) => m[1].trim())
  if (!env && !files.length) return text          // not OpenCode's main prompt: leave it
  const out = [SYSTEM]
  if (env) out.push(env[0])
  if (files.length) {
    out.push("Your charter and rules are in: " + files.join(", ") +
             ". The task below says what to do; read the charter only when the task needs its rules.")
  }
  return out.join("\n\n")
}

export const OrganismLean = async () => ({
  "experimental.chat.system.transform": async (_input, output) => {
    if (!output || !Array.isArray(output.system)) return
    for (let i = 0; i < output.system.length; i++) output.system[i] = lean(output.system[i])
  },
  "tool.definition": async (input, output) => {
    const d = TOOLS[input && input.toolID]
    if (d && output) output.description = d
  },
})
