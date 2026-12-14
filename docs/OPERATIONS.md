# Operations

How a running organism is kept healthy: sessions, channels, hooks, rules, sensors, schedule, backup and failover.
Every command here is exercised by `tests/runtime/`.

## Sessions (`organism water`)

`organism water <member> --task "..."` is the one way to start a member. It:

1. picks the pipe: `--pipe` > `ORGANISM_PIPE_OVERRIDE` > the member's `pipe` in the registry;
2. builds the prompt: who the member is, the reading order (root charter → parent charters → own charter → CANON.md →
   HANDOFF.md → state.json), the channel commands, the canon pre-flight, the standing rules, then the task;
3. refuses if the member already has a live session (exit 2; `--force` replaces it), if the organism already has
   `ORGANISM_MAX_SESSIONS` live sessions (default 4; exit 4), or if free memory is below `ORGANISM_MIN_FREE_MB`
   (default 500; exit 3);
4. exports from `.env` only the keys that pipe needs, starts the CLI in the member's directory, logs to
   `logs/<member>-<time>.jsonl`, and records the session in `.organism/run/active.json` and `logs/water_audit.jsonl`.

`--dry-run` prints the exact command and starts nothing. `--wait` stays in the foreground and returns the session's
exit code. `--model` picks a model (each pipe forwards only its own model names). `--resume <session-id>` continues a
Claude Code session.

| Pipe | CLI | Output |
|---|---|---|
| `claude` | `claude -p` | JSON per line |
| `codex` | `codex exec --json` | JSON per line |
| `gemini` | `gemini -p -o stream-json` | JSON per line |
| `antigravity` | `agy -p --output-format stream-json` | JSON per line |
| `open`, `open:<endpoint>` | `opencode run --format json` | JSON per line |

`organism status` shows each member's live sessions and pending walls. To reach a running session, send an URGENT
(below); to ask it to close cleanly, `organism urgent send <member> --message "..." --wind-down`.

## Context budget: how much one session may hold

A session can hold only as much as its model's context. The budget is that context minus a safety buffer, and it
comes from the model, never from the run mode (with Turtle or without, the same):

- **Where the number comes from.** A model server on this machine is asked what it actually loaded (llama.cpp and
  Unsloth: `/props` `n_ctx`, the context after `--fit`; LM Studio: `loaded_context_length`; vLLM: `max_model_len`).
  If it does not say, the context it is started with is used. A hosted open endpoint: its `context` setting. Claude,
  Codex, Gemini, Antigravity: the harness's usual window (a Claude model named `...[1m]`: 1,000,000).
  `ORGANISM_CONTEXT_WINDOW=<tokens>` (e.g. `131072` or `128K`) in `.env` sets it by hand, never above what a local
  engine reports.
- **Buffer.** `ORGANISM_CONTEXT_BUFFER` (default `0.10`; `15%` or `15` read as 15%; at most half).
- **What it limits.** OpenCode is told the budget as the model's context, so prompt, reads, tool output and answers
  fit; one answer may be half of it. Every prompt states the budget and, once measured, how much of it the harness's
  own prompt and tools take (median of the last sessions on that pipe).
- **Ending cleanly.** After every model step the session runner reads how much context is in use (Claude subagent
  lines are not counted). Counting from the session's own start (its first request), at 60% of the room left it sends
  an URGENT signal to write `.swarms/HANDOFF.md` and end (Claude through its hook, OpenCode through the plugin
  `lib/pipes/opencode/urgent.js`; a signal already waiting is never overwritten, and an unread one is withdrawn when
  the session ends). At 80% of the room (never past 93% of the budget) it ends the session at the next step boundary
  (OpenCode: after the step's tools ran; Claude: after every tool result of the message): TERM to the agent and
  every process it started (on Linux the runner is a subreaper, so tools in their own session are found too), KILL
  after 20 s. The exit record says outcome `context_budget`, and the next session of the member continues from the
  handoff: started by the runner, or queued by the turtle. At most 8 in a row. A member you stopped (`organism stop`)
  is not continued. A model so small that the harness's start alone takes 70% of the budget is not split (event
  `context_too_small`; `organism context` says so); choose a model with more context. Codex, Gemini and Antigravity
  logs do not report context use, so their sessions are told the budget but not ended by it.
- **Splitting work.** The prompt tells a session to size its work to the budget using the organism's canon: if a job
  needs more than about half of the room, plan it, write the shared core first (SA-4), then give parts with disjoint
  files and their own checks (SA-1) to members, `organism speciate subroot ... --owns ...` (at most 5 children,
  depth 3), or to existing members by wall.

`organism context [member] [--json]` prints the budget and where its number comes from.

## The four channels

| Channel | Write | Read | Lifecycle |
|---|---|---|---|
| walls | `organism wall write --from A --to B --type T --cite ... --anti-binder ... --why-rejected ... --resurrection ...` | `organism wall list --to B --status PENDING` | PENDING → ACCEPTED → IN_PROGRESS → COMPLETED / FAILED → RETRY (max 3) → ESCALATED, via `organism wall ack <file> --status S` |
| patches | `organism patch create ...`, then add `*.patch` files and list them in the manifest | `organism patch list` | PENDING → REVIEWED → APPLIED / REJECTED, via `organism patch apply <bundle>` |
| surprises | `organism surprise file --originator X --direction "..." --urgency routine/elevated/critical --anti-binder "..."` | `organism surprise list` | REPORTED → ACKNOWLEDGED → INTEGRATED / DEFERRED, via `organism surprise triage <file> --status S` |
| archive | `organism archive` (hourly by cron) | `archive/<member>/`, `archive/index.jsonl` | append-only |

Rules the tools enforce: every wall has `citations` and a full `anti_binder`; a patch is applied only after
`git apply --check` passes (bundles with `.patch` files need git; bundles with only new files do not), and is
rolled back if a verification gate fails; a surprise filed with `--key` updates
the open one with that key instead of piling up copies.

`organism refresh` rebuilds the dashboards: `walls/state.json` (pending per channel, oldest pending, reply fraction,
malformed walls), `patches/state.json`, `surprises/state.json` (open by urgency; 7-day arrivals against
integrations, rule SW-4), `archive/state.json`. `organism prune` moves finished walls older than 7 days into
`walls/.pruned/` (nothing is deleted).

## URGENT signals

```bash
organism urgent send sub-billing --message "stop invoicing until the tax fix lands" --from steward-ops
organism urgent send all --message "read the new canon section on refunds"
```

The file `walls/URGENT_<member>.json` is signed with `.organism/urgent_hmac.key`. The urgency hook shows it to that
member at its next tool call and moves it to `walls/consumed/`. A broadcast (`all`) reaches each member once.
Signals with a missing or wrong signature are moved to `walls/consumed/rejected/` and never shown.

## Hooks

`organism hooks install` writes two PreToolUse hooks into `.claude/settings.json` of the organism root and of every
member directory (project settings only; your `~/.claude` is untouched; other settings are kept):

- `core/hooks/urgency_hook.sh` (every tool call): delivers signed URGENT signals;
- `core/hooks/refocus_hook.sh` (Bash, Write, Edit): denies writing a new wall file without `anti_binder`, and prints
  the rule ids to cite on wall writes and session starts.

These hooks run in Claude Code. The other pipes do not run Claude Code hooks; for them the same rules reach the
session through the prompt, and the tools (`organism wall write` and the rest) refuse malformed input.

## Rules: one source

`rules/source.json` is the only place the rule text lives (SW-7). `rules/render.py` generates `theory/FORMULAS.md`,
the standing block in every prompt (`rules/generated/standing.txt`), the hook banner, and the rule block in every
member's `CLAUDE.md`.

```bash
organism rules check     # exit 1 if any copy is stale (hourly by cron; a stale copy files a surprise)
organism rules render    # refresh the rule block in every member charter (after `git pull` of the toolkit)
```

Toolkit maintainers edit `rules/source.json`, then run `organism rules render --kit` and commit the result.

## Sensors

| Sensor | Command | What it watches |
|---|---|---|
| host watchdog | `organism sensors host` | free memory, free disk, size of `logs/`; critical surprise on breach |
| drift | `organism sensors drift` | per member: share of its walls with a full anti_binder and with rule-id citations; one surprise per member and condition; groups breaches by pipe when drift is organism-wide |
| wake | `organism wake` | members with walls PENDING longer than one round trip (100 min) and no live session; dry run unless `--apply` |
| wall check | `organism wall check` | malformed walls |
| doctor | `organism doctor` | everything above plus tools, logins, hooks, rules, stale dashboards, uncertified members |

Thresholds are environment variables named in each command's `--help`; their defaults are conventions to refit.
Set `ORGANISM_ALERT_CMD` to a command (for example an integration's send script) to be called with host alerts.
Every sensor's own liveness is checked by something else: `doctor` warns when the dashboards or the host watchdog log
are more than an hour old (rule SW-10).

## Schedule

```bash
organism cron print            # the block for this organism, absolute paths
organism cron install --yes    # merge it into your user crontab (only this organism's block is replaced)
organism cron remove --yes
```

Default: dashboards every 15 minutes; archive, rules check, wall check and wake hourly; host watchdog every
10 minutes; drift every 6 hours; prune daily. Wake only starts sessions when `ORGANISM_WAKE_APPLY=1` is set in the
crontab environment; run it in dry-run mode for a few days first and read `logs/wake.jsonl`.

## Backup and restore

```bash
organism backup --dest /mnt/backup                                # plain: keys left out
organism backup --dest /mnt/backup --passphrase-file ~/.org-pass  # encrypted with gpg, keys included
organism restore /mnt/backup/organism-my-org-<time>.tar.gz --into ~/my-org-restored
```

Logs, run files and `.git/` are left out (push your organism's git history to a remote of your own if you want it).
Each archive has a `.json` sidecar with its sha256; restore refuses a damaged archive, a non-empty target, and archive
entries that would land outside the target. After a plain restore, copy your keys back into `.env`. `--keep N` keeps
only the newest N archives of this organism in the destination.

## Failover between pipes

Every pipe is a different company's CLI (or, for `open`, your own model server). If one stops working, route all
sessions through another for a while:

```bash
export ORGANISM_PIPE_OVERRIDE=open:local     # or codex, gemini, antigravity, claude
organism water sub-billing --task "..." --dry-run
```

Members marked `"pipe_locked": true` in the registry keep their pipe under an override unless you also set
`ORGANISM_PIPE_FAILOVER_ACK=owner`; use the lock for members whose judgement you have only checked on one pipe.
The `open` pipe with the `local` endpoint runs the model on the machine (a llama.cpp, Ollama or vLLM server); the
only outside calls are web searches (Exa's hosted search, no key) and page reads, which are on by default as for the
other pipes: `ORGANISM_WEB_SEARCH=0` and `ORGANISM_WEB_FETCH=0` in `.env` switch them off. Expect it to be slower and weaker, and treat its output on judgement-heavy members as PRELIMINARY.
Endpoints are in `lib/pipes/open_endpoints.json`; copy it to `.organism/open_endpoints.json` to change them for one
organism.

`organism agents-md` repairs the `AGENTS.md → CLAUDE.md` symlinks that let codex, OpenCode and Antigravity load
the same charters as Claude Code.
