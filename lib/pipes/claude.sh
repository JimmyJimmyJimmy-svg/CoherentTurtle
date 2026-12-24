# shellcheck shell=bash
# lib/pipes/claude.sh — Claude Code (`claude`). Sourced by core/water/water.sh.
# build_cmd_claude <model> <prompt> <organism_root> [resume_session_id]  -> DISPATCH_CMD, DISPATCH_KEYS
#   model: passed as --model when non-empty (any value; Claude Code validates it). Empty = the CLI's default.
#   Auth: whatever `claude` is logged in with. If ANTHROPIC_API_KEY is in the organism .env it is passed and the CLI
#   bills that API key; set CLAUDE_USE_SUBSCRIPTION=1 to drop it so the CLI uses its own login instead.
#   Output: one JSON object per line (stream-json).
build_cmd_claude() {
  local model="$1" prompt="$2" root="$3" resume="${4:-}"
  DISPATCH_KEYS=(ANTHROPIC_API_KEY)
  DISPATCH_CMD=()
  if [[ "${CLAUDE_USE_SUBSCRIPTION:-0}" == 1 ]]; then DISPATCH_CMD=(env -u ANTHROPIC_API_KEY); DISPATCH_KEYS=(); fi
  DISPATCH_CMD+=("${CLAUDE_BIN:-claude}")
  [[ -n "$resume" ]] && DISPATCH_CMD+=(--resume "$resume")
  [[ -n "$model" ]] && DISPATCH_CMD+=(--model "$model")
  # 0.2 M4 (Turtle): a network-locked task (own browser on Claude) also gets no web search/fetch run on Anthropic's
  # side (a page could have it fetch an address carrying what it read; review 020 test.6 B1b)
  [[ "${ORGANISM_NET_LOCKED:-0}" == 1 ]] && DISPATCH_CMD+=(--disallowedTools WebSearch WebFetch)
  DISPATCH_CMD+=(--dangerously-skip-permissions --add-dir "$root" --verbose --output-format stream-json -p "$prompt")
}
