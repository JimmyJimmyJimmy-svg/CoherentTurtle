#!/usr/bin/env bash
# refocus_hook.sh — Claude Code PreToolUse hook (installed by `organism hooks install`).
#  - Write of a NEW wall file (walls/<a>-to-<b>/*.json) without an "anti_binder" field: denied (F-DRIFT-5, SW-11).
#  - Any other write under walls/: prints the rule ids to cite (F-DRIFT-3).
#  - A Bash call that starts a member (`organism water`): prints the dispatch rule ids (F-CT-7, F-CT-6, F-CT-14).
#  - Inside a member session: owner-only commands (`organism decide` other than list/show/--help, `organism call
#    decide|confirm_action|reject_action|set_autopilot`, `organism serve token`) and writes of an
#    OWNER_ADJUDICATION_RESPONSE, the gateway's tokens, proposed actions or console settings: denied (F-CT-6).
# Never blocks anything else; always exits 0. Citation strings come from rules/generated/banner.sh (SW-7).
set -u
KIT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf %s "${BASH_SOURCE[0]}")")/../.." && pwd)"
RULES_VERSION="?"; RULES_CITE_WALL_WRITE="F-DRIFT-3 + F-DRIFT-5"; RULES_CITE_DISPATCH="F-CT-7 + F-CT-6 + F-CT-14"
# shellcheck source=../../rules/generated/banner.sh
[[ -r "$KIT/rules/generated/banner.sh" ]] && source "$KIT/rules/generated/banner.sh"

INPUT="$(cat 2>/dev/null || true)"
TOOL=""
if [[ "$INPUT" == *'"tool_name"'* ]]; then
  TOOL="${INPUT#*\"tool_name\"}"; TOOL="${TOOL#*\"}"; TOOL="${TOOL%%\"*}"
fi

banner() { printf '=== RULES [%s] cite: %s (%s; full text: %s/theory/FORMULAS.md)\n' "$1" "$2" "$RULES_VERSION" "$KIT" >&2; exit 0; }

case "$TOOL" in
  Write|Edit)
    FP=""
    if [[ "$INPUT" == *'"file_path"'* ]]; then FP="${INPUT#*\"file_path\"}"; FP="${FP#*\"}"; FP="${FP%%\"*}"; fi
    if [[ "$TOOL" == Write && "$FP" =~ /walls/[^/]+-to-[^/]+/[^/]+\.json$ && ! -e "$FP" && "$INPUT" != *anti_binder* ]]; then
      printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"F-DRIFT-5: every wall needs \"anti_binder\": {\"statement\", \"why_rejected\", \"resurrection_condition\"}. Add it and write again (or use: organism wall write ...)."}}'
      exit 0
    fi
    if [[ -n "${ORGANISM_MEMBER:-}${WATERING_DOMAIN:-}${ORGANISM_PIPE_USED:-}" && ( "$FP" == *OWNER_ADJUDICATION_RESPONSE* \
          || "$FP" == */.organism/serve_tokens.json || "$FP" == */.organism/serve_sessions.json || "$FP" == */.organism/run/actions/* || "$FP" == */.organism/console.json ) ]]; then
      printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"F-CT-6: only the owner answers an OWNER_ADJUDICATION wall (organism decide, from the owner'"'"'s own shell or the console). Explain or recommend instead."}}'
      exit 0
    fi
    [[ "$FP" == */walls/* ]] && banner WALL_WRITE "$RULES_CITE_WALL_WRITE"
    ;;
  Bash)
    owner_cmd=0
    if [[ ( "$INPUT" == *'organism decide'* || "$INPUT" == *'adjudication.py'* ) && "$INPUT" != *'decide list'* \
          && "$INPUT" != *'decide show'* && "$INPUT" != *'decide --help'* ]]; then owner_cmd=1; fi
    [[ "$INPUT" =~ (decide|confirm_action|reject_action|set_autopilot|serve\ token|serve/server\.py\ token|OWNER_ADJUDICATION_RESPONSE|serve_tokens\.json|serve_sessions\.json|run/actions/|console\.json) ]] \
      && [[ "$INPUT" == *'organism call'* || "$INPUT" == *'commands.py'* || "$INPUT" == *'serve'* \
            || "$INPUT" == *OWNER_ADJUDICATION_RESPONSE* || "$INPUT" == *'.organism/'* ]] && owner_cmd=1
    if [[ -n "${ORGANISM_MEMBER:-}${WATERING_DOMAIN:-}${ORGANISM_PIPE_USED:-}" && $owner_cmd == 1 ]]; then
      printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"F-CT-6: only the owner answers an OWNER_ADJUDICATION wall. A member can list, explain and recommend, never decide."}}'
      exit 0
    fi
    [[ "$INPUT" == *'organism water'* || "$INPUT" == *'core/water/water.sh'* ]] && banner DISPATCH "$RULES_CITE_DISPATCH"
    ;;
esac
exit 0
