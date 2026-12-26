# shellcheck shell=bash
# lib/pipes/open.sh — OpenCode (MIT, `opencode run`) against any OpenAI-compatible endpoint: open-weight models on
# llama.cpp, Ollama, vLLM or SGLang, or a hosted provider. With a local endpoint the model runs on this machine; web
# search (Exa's hosted search) and page reading are on unless ORGANISM_WEB_SEARCH=0 / ORGANISM_WEB_FETCH=0 (.env, or
# the turtle's Settings > What Turtle can do), the same in both run modes.
# build_cmd_open <model> <prompt> <organism_root> [endpoint]  -> DISPATCH_CMD, DISPATCH_KEYS
#   endpoint: 4th argument (from pipe 'open:<name>'), else $OPEN_PIPE_ENDPOINT, else the registry default.
#   model: 'open:<model-id>' overrides the endpoint's model; any other value is ignored.
#   The provider config is generated (lib/pipes/open_config.py) and passed in OPENCODE_CONFIG_CONTENT; the key is
#   referenced as {env:VAR}. Auto-update, the model catalogue fetch and LSP downloads are off, and its plugin packages
#   are copied in from a pinned set before a session (water.sh, lib/install/opencode_deps.py), so the harness talks
#   only to the chosen endpoint. OpenCode loads the member's AGENTS.md (-> CLAUDE.md). Output: JSON per line.
build_cmd_open() {
  local model="$1" prompt="$2" root="$3" endpoint="${4:-}" mo="" resolved
  [[ "$model" == open:* ]] && mo="${model#open:}"
  resolved="$(python3 -B "$(dirname "${BASH_SOURCE[0]}")/open_config.py" "$endpoint" "$mo" "$root")" || return 1
  local key_env cfg pm
  key_env="$(sed -n 1p <<<"$resolved")"; cfg="$(sed -n 2p <<<"$resolved")"; pm="$(sed -n 3p <<<"$resolved")"
  DISPATCH_KEYS=(); [[ -n "$key_env" ]] && DISPATCH_KEYS=("$key_env")
  local exa=(); [[ "$cfg" == *'"websearch":true'* ]] && exa=(OPENCODE_ENABLE_EXA=1)    # search on (open_config decided, .env included)
  DISPATCH_CMD=(env "OPENCODE_CONFIG_CONTENT=$cfg" ${exa[@]+"${exa[@]}"} OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1
    OPENCODE_DISABLE_LSP_DOWNLOAD=1 "${OPENCODE_BIN:-opencode}" run --format json --auto --title organism-dispatch
    ${ORGANISM_OPENCODE_DEBUG:+--print-logs --log-level DEBUG} -m "$pm" "$prompt")     # debug: tests / diagnosis only
}
