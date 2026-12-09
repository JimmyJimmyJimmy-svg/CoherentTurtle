# shellcheck shell=bash
# lib/pipes/codex.sh — OpenAI Codex CLI (`codex exec`). Sourced by core/water/water.sh.
# build_cmd_codex <model> <prompt> <organism_root>  -> DISPATCH_CMD, DISPATCH_KEYS
#   model: forwarded as -c model=<m> only for codex names (gpt-*, o3*, o4*, codex-*); otherwise codex's default.
#   Headless: prompt is positional; --skip-git-repo-check avoids the trusted-directory prompt; the sandbox is
#   workspace-write (member directory) plus --add-dir for the organism root so walls and surprises can be written.
#   Auth: OPENAI_API_KEY from the organism .env (passed to codex exec as CODEX_API_KEY), else ~/.codex/auth.json
#   (one-time: printenv OPENAI_API_KEY | codex login --with-api-key).
#   Output: one JSON event per line (--json). One-shot: no session resume.
build_cmd_codex() {
  local model="$1" prompt="$2" root="$3"
  DISPATCH_KEYS=(OPENAI_API_KEY CODEX_API_KEY)
  DISPATCH_CMD=("${CODEX_BIN:-codex}" exec --json --skip-git-repo-check -s workspace-write --add-dir "$root")
  case "$model" in gpt-*|o3*|o4*|codex-*) DISPATCH_CMD+=(-c "model=$model") ;; esac
  DISPATCH_CMD+=("$prompt")
}
