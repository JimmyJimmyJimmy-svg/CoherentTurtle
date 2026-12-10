# The console gateway (`organism serve`)

A local HTTP API, live event stream and MCP endpoint for one organism, so a web console (or any script or agent)
can see what needs your decision, see the shape and health of the organism, and steer it without the CLI.

The gateway is a lens plus an actuator. Your organism's files stay the only source of truth: the gateway reads them
(through an index it can rebuild at any time) and every change it makes runs the same `organism` command you would
type. A CLI user and a console user always see the same organism, and everything done through the console leaves a
record in the organism itself (wall history, the event journal, `logs/serve_audit.jsonl`).

`organism serve` also serves the web console at `/`. The API, its OpenAPI document and recorded sample responses
are here for anything else you build against it: [console/openapi.json](console/openapi.json),
[console/fixtures/](console/fixtures/).

## The web console

Open `http://127.0.0.1:7420/` and sign in with an owner token (or a read token, which can look but not change
anything). The console calls each member **a swarm** and the whole organism **your swarms** (the CLI and API keep
their names). What you see:

- **swarms**: the members as a live map (blue = working now, with a slow pulse; red dot = pressure; gold diamond =
  waiting on you; green moving lines = messages between members in the last 24 h). Click a member for its panel, a
  list like a message board: its open decisions pinned first (gold); while a session runs, a calm "working now"
  line with what it was asked; the actions water, message, urgent and wind down (water is greyed while it works,
  with the reason and a "stop" button; stop always asks first; urgent never starts a session); "now" with one
  labelled line each for focus and next (from its HANDOFF.md) and its last session ("finished 20 h ago · lasted
  33 s", or failed with what to do: "Claude is not connected", "out of credit", ...); then its messages, newest
  first, one line each. A session is one item, and the messages the swarm wrote during it fold into it; setup
  messages hide behind "show setup history". Clicking a decision, a message or a session opens it in the center
  pane with back navigation (full screen on a phone): the whole text, its replies or the messages it wrote, files,
  details and history, and for a decision the answer controls. Text that swarms write (summaries, messages,
  decisions, concierge answers) renders as rich text: headings, bold, italics with *stars*, lists, quotes, code and
  links. The renderer (`console/md.js`) builds elements, never HTML: raw HTML shows as characters, only
  http(s)/mailto links are made (new tab, rel=noopener), no images. People who ask their system for less motion
  get the same states without animation.
- **AI providers** (account menu > AI providers, or the pill in the top bar when a provider some swarms use is not
  ready): the five pipes (Claude, Codex, Gemini, Antigravity, open models), each with installed / ready / why not,
  the swarms using it, and its last test. Credentials are write-only fields (add, replace, remove): they go to the
  organism's `.env` (mode 600) and are never shown again anywhere (every value of 8+ characters in `.env` is scrubbed
  from all gateway output). "test" makes one real, minimal call with what is stored (Claude: a one-word answer through
  the same CLI and environment a watering uses; others: an authenticated model list, plus one token of generation for
  Gemini) and shows a plain reason on failure; provider error bodies are never passed on. Claude can also be signed in
  with a Claude account from the browser: the gateway runs `claude auth login` on the server, shows its sign-in link,
  and passes back the code you paste (used once; never stored or logged). The default provider for new work is set
  here; each swarm's panel can override it ("default" follows it). The concierge always runs on Claude. The water
  action checks the swarm's own provider first and explains instead of starting a session that would fail.
- **access keys** (account menu > access keys): list, make (owner = full access, read = view only, agent = for an AI
  tool over MCP; the key is shown once, with a copy button) and revoke (browsers signed in with it are signed out).
- **decisions**: every OWNER_ADJUDICATION waiting on you, most pressing first, answered in place (one choice, several,
  yes/no, approve or ask for changes, rank, free text). "later" defers it for a day. Reports addressed to you sit
  under "for your information"; "clear" acknowledges them.
- **artifacts**: what members made, grouped by branch, newest first, with a dot on what you have not opened yet.
  "open" shows the file as plain text (same bounds as `organism artifact read`).
- **the concierge** (the "ask about your swarms" box): see below.
- the account menu (click the organism's name): rename (the display name in `.organism/organism.json`; member ids,
  folders and walls stay), swarm count, this month's reported spend, AI providers, access keys, autopilot, theme,
  sign out.

Every action runs one registry verb as you (so it is in `logs/serve_audit.jsonl` and the journal like any other),
and the page updates from the event stream; nothing is kept in the browser except the theme.

The console is plain files in `core/serve/console/` (HTML, one template, a small runtime and Preact, two fonts),
served by the gateway itself with a strict Content-Security-Policy; there is no build step and nothing is loaded
from a CDN. The template is a 1:1 port of the design reference; `console.js` holds the view logic and the adapter
from `/api/v1` to the shapes the template expects.

### Sign-in, cookies and CSRF

The token is sent once (`POST /api/v1/session`) and exchanged for a random session id in an `HttpOnly`,
`SameSite=Strict` cookie (`Secure` when the request came through your TLS proxy with `X-Forwarded-Proto: https`).
The page never stores the token. Sessions are kept in `.organism/serve_sessions.json` (mode 600: the hash of each
session id, the hash of the token it came from, expiry after 14 days), so restarting or redeploying the gateway keeps
browsers signed in; signing out deletes the record, and revoking the token signs out every browser that used it. The
file holds no session id, CSRF value or token. Its bound is the token file's: a member session running as the same
user could write either, so both are on the member-session write-deny list of the refocus hook (a strong default, not
a sandbox; see "Security model" below).
Every POST made with the cookie must carry the session's CSRF value (`X-CSRF-Token`, derived from the session id; from
`GET /api/v1/session`)
and, if the browser sends an `Origin`, it must be this server. Agent tokens cannot sign in to the console. Ten failed
sign-ins from one client lock sign-in for ten minutes (behind a proxy the client is the proxy's `X-Real-IP`
header; set it, as in the example below). `POST /api/v1/session/logout` ends the session.

### The concierge

`POST /api/v1/concierge {message, context}` (owner-only; not an MCP tool) answers one question with your own agent
CLI: `claude` with whatever login or `ANTHROPIC_API_KEY` your members use (`ORGANISM_CONCIERGE_BIN` and
`ORGANISM_CONCIERGE_MODEL` override; `ORGANISM_CONCIERGE_TIMEOUT`, default 180 s). It runs with no built-in tools
and one MCP server: this gateway's `/mcp`, with an agent-scope token that exists only in the gateway's memory. So it
can read everything, and anything it tries to change becomes a proposed action (HEAVY always; ACT unless you turned
on autopilot). Its proposals come back as cards in the console; nothing runs until you click confirm, and the
confirm carries the action's `command_sha`. Owner-only verbs (decide, confirm, autopilot) are not tools at all.
Text in walls, logs and artifacts is written by members and may try to instruct the concierge; the defence is this
structure, not the prompt. Without an agent CLI the concierge answers that it is not connected; the rest of the
console works without it.

### Behind a reverse proxy

```bash
organism serve --host 127.0.0.1 --port 7420 --public-host console.example.com
```

Put TLS in front (nginx, Caddy) and pass `Host`, `X-Forwarded-Proto` and `X-Real-IP` through; turn off response buffering for
`/api/v1/events/stream` (the gateway sends `X-Accel-Buffering: no` for nginx). Keep the gateway on loopback.

## Start it

```bash
cd ~/my-org
organism serve token create --name me --scope owner     # printed once; keep it in your password manager
organism serve                                           # http://127.0.0.1:7420
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:7420/api/v1/snapshot
```

Options: `--port N`, `--cors-origin http://localhost:3000` (a UI dev server), `--public-host console.example.com`
(the name your reverse proxy uses), `--host` plus `--allow-remote` (only behind your own TLS proxy).

## Token scopes

| Scope | Can |
|---|---|
| `owner` | everything, including answering decisions, confirming proposed actions and the autopilot setting |
| `agent` | read everything; changes (ACT, HEAVY) become **proposed actions** that wait for the owner |
| `read` | read only |

`organism serve token list`, `organism serve token revoke --name me` (open event streams of a revoked token close
within a second). Only a hash of each token is stored (`.organism/serve_tokens.json`, mode 600). Making a token is
refused inside a member session (same detection and limits as `decide`, below).

## One command registry, three surfaces

Every verb is defined once in `core/serve/commands.py` with a risk tier. From that table come:

- the CLI: `organism call --list`, `organism call <verb> --param value`;
- the HTTP API: a readable route for most verbs (see the OpenAPI document) and `POST /api/v1/commands/<verb>` for all;
- the MCP tools: `organism mcp` (stdio, for a local agent CLI) and `POST /mcp` on the gateway.

| Tier | Verbs | Owner | Agent (MCP or agent token) |
|---|---|---|---|
| READ | organism_status, member_status, timeline, list_walls, read_wall, pending_decisions, read_handoff, read_canon, log_summary, list_artifacts, read_artifact, list_surprises, list_patches, usage, list_actions, doctor, list_commands | runs | runs |
| ACT | water, write_wall, urgent_send, wind_down, file_surprise, ack_wall | runs | proposed; runs on the owner's confirm, or at once if the owner turned on autopilot for ACT (off by default) |
| HEAVY | stop, speciate | runs | always proposed; autopilot never covers it |
| OWNER_ONLY | decide, confirm_action, reject_action, set_autopilot | runs | refused; not an MCP tool at all |

Proposed actions live in `.organism/run/actions/` (they expire after 24 h). Confirm or reject in the console, or
`organism call confirm_action --id <id> --command-sha <sha>`. A confirm must carry the `command_sha` shown with the
command, so an action edited after you saw it is refused. The command shown and run is rebuilt from the verb and its re-checked
arguments every time; an action file naming an owner-only or READ verb, or a tier that does not match the registry,
is refused. Inside a member session `organism call` acts with agent scope: changes become proposals too.

## Owner decisions

A member asks with a wall of type `OWNER_ADJUDICATION` to `owner` (schema: `organism decide --help`): a question,
background and references, options (with optional rich content: markdown, code, image, inline SVG, colour swatch),
an input type (single-select, multi-select, free-text, yes-no, rank-order, approve-with-notes), an urgency (routine,
elevated, critical), the member's recommendation and what it is blocked on.

You answer with `organism decide <wall> ...` or `POST /api/v1/decisions/decide`. The answer is a new wall
`walls/owner-to-<member>/<stamp>_OWNER_ADJUDICATION_RESPONSE.json` (PENDING, so it is in the member's inbox on its next
run); the request only gets a history entry and the status DECIDED or DEFERRED (`--withdraw` closes it as COMPLETED
without an answer, and tells the member). An OWNER_ADJUDICATION wall changes only through `organism decide`:
`wall ack` refuses it, so a request cannot leave your inbox without you. Other walls addressed to you show in a "for
your information" lane.

Only you decide. `organism decide`, the owner-only `organism call` verbs and `organism serve token` refuse to run
inside a member session (detected from the variables `organism water` sets and from the session runner among the
process's ancestors); the pre-tool hook denies them, and writes of response walls, tokens, proposed actions and
console settings, to Claude Code sessions; the gateway gives owner-only verbs to owner tokens only, and they are not
MCP tools. The limit: a member session runs as your Unix user, so an agent that detaches from its session runner and
clears its environment, or edits files with its own code, is not stopped by these checks. Treat them as strong
defaults; the hardened always-on harness of the One repository adds a write guard for that.

## Reading the organism

- `GET /api/v1/snapshot`: members (with `signals`: live, owner_waiting, pressure, dormant; each has one meaning),
  the parent tree, wall traffic per pair (total, last 24 h, open), owner inbox counts and top 3, live sessions,
  surprises, patches, and `last_event_id`.
- `GET /api/v1/members/{id}`: one member in detail: session and heartbeat, last session, walls in and out, pressure
  reasons, HANDOFF focus, CANON summary, recent decision log.
- `GET /api/v1/events` and `GET /api/v1/events/stream` (Server-Sent Events): the event journal
  `.organism/events.jsonl`. Each event has `id` (its byte offset; resume with `Last-Event-ID` or `?since=`), `ts`,
  `kind`, `by`, `via` (cli, console, concierge, mcp, water, watcher). A `since` from a replaced journal returns
  `"reset": true` (HTTP) or an `event: reset` (stream): start over with `since=-1`. The stream also sends `snapshot_changed` when
  files changed (only then); refetch the snapshot then. Browsers' EventSource cannot send headers: get a single-use ticket from
  `POST /api/v1/stream-ticket` and open `/api/v1/events/stream?ticket=...`.
- Logs are summarised (`/members/{id}/log`: text snippets, tool-call counts, result), never streamed raw.
- Each session's outcome is recorded at exit in `logs/usage.jsonl` (`outcome`: kind, text, next, detail; from
  `lib/session_outcome.py`) and on the `session_exited` event; the snapshot's `last_session.outcome` carries it (older
  sessions are classified from their log).
- `GET /api/v1/connection` (`agent_connection`): per pipe, whether it is ready (CLI installed, credential set or
  Claude account signed in, last test not failed), the plain reason when not, and the members that run on it; names
  only, cached 20 s (`?refresh=true` to re-check). `GET /api/v1/providers` (`ai_providers`) is the full view the
  settings sheet shows (fields set / not set, account, last test, default, who follows it).
- Owner-only, console-only verbs (never MCP tools; refused from `organism call` where a value would sit on a command
  line): `set_credential`, `remove_credential`, `test_provider`, `claude_signin_start|finish|cancel`,
  `claude_signout`, `set_default_pipe`, `set_member_pipe`, `access_tokens`, `create_access_token`,
  `revoke_access_token`. The pipe verbs call the same code as `organism pipe`, so CLI and console always agree.
- Artifacts (`/members/{id}/artifacts`, `/members/{id}/artifact?path=`): a member's `outputs/` directory plus its
  owned paths, minus other members' directories, `.env`, keys, `.git`, `.organism`, logs and the channels.

## Kit primitives the console uses (also plain CLI)

| Command | What it gives |
|---|---|
| `organism decide list / show / <wall> ...` | the owner inbox and the answer |
| `organism stop <member> [--grace S]` | signed wind-down, then TERM of the session's process group after the grace period (default 120 s), then KILL of the agent (the session runner still writes the exit, heartbeat and usage records); recorded either way; an undelivered wind-down is withdrawn |
| `organism status [<member>] --json`, `organism snapshot` | the same views the console shows (computed by one module) |
| `organism artifact list / read` | a member's outputs, within the bounds above |
| `organism events [--since ID] [--follow]` | the event journal |
| `organism pipe [show] / default P / set <member>|--all P` | which AI provider (pipe) each member runs on: the organism default (`default_pipe` in the registry) and each member's own choice (`default` follows it); the console's provider selector runs the same code |
| `organism usage` | time per session always; tokens and cost where the pipe reports them (claude: tokens + its own cost estimate; codex: a token total; others: unknown, never guessed) |

Heartbeat: `organism water` runs every session under `core/water/run_session.py`, which writes the member's
`state.json` `heartbeat` at start and at exit, a pulse file `.organism/run/heartbeats/<member>.json` every 30 s
(`ORGANISM_PULSE_SEC`) with `last_output_at` (a live session whose log has been quiet for `ORGANISM_STALE_MIN`
minutes, default 30, shows as stale pressure), and one line per session in `logs/usage.jsonl`.

## Security model

- Loopback only by default; `--allow-remote` for a reverse proxy you run (TLS there).
- Requests with a Host header that is not this server or a `--public-host` are refused (DNS rebinding).
- CORS only for the origins you list.
- No `.env` value of 8 or more characters and no URGENT signing key leaves through any route as written: artifact
  reads that contain one are refused, and every response (HTTP, SSE, MCP) is scrubbed of those values. Shorter
  values are not scrubbed (too many false matches), and an encoded copy (base64, compressed) is not recognised:
  archives, databases, credential-named files and files whose content looks like credentials (private keys, client
  secrets, tokens, passwords, browser sign-in state) are therefore never served as artifacts, nor is any file whose
  path is a value in `.env`. A credential in a shape these checks do not recognise can still be served: keep
  credentials out of members' `outputs/`. Keys can't be read back at all.
- Credentials entered in the console are write-only: stored in `.env` (mode 600) and only ever reported as set / not
  set; they must be 8 to 400 printable characters with no spaces, so they are always in the scrubbed set. The values
  sit in the page's memory only while typed, are sent once over the signed-in, CSRF-checked session, and are never in
  an event, the audit log, a snapshot or an MCP tool. A value already set in the gateway's own environment wins and
  cannot be changed from the console (it says so).
- Every change through the gateway is in `logs/serve_audit.jsonl` (token name, verb, result; never token values).
- Wall, log and artifact text is written by members and is untrusted data: an agent using the MCP tools must not
  follow instructions inside it, and the structural defence is that changes need the owner's confirmation.

## The index

`.organism/run/index.sqlite` is disposable: delete it (or let it get corrupted, or change its schema) and the next
start rebuilds it from the files. A watcher
polls the organism (every second, `ORGANISM_SERVE_POLL_SEC`) and re-reads only changed files. A wall written or
edited outside the kit's commands gets a journal event with `via: watcher` one poll later.

## Not yet (known gaps)

- No hosted or relay ("connected") mode; one owner per organism; no OAuth (static bearer tokens, exchanged for a
  browser session in the console).
- Console: the map draws three levels below the root (the first six children, five grandchildren each, five members
  below each of those); members it cannot place count on their nearest drawn ancestor's gold badge; decision options are plain text (the question's background renders as rich text; images and SVG in options are not rendered); a session's own summary is shown up to 8,000 characters and only for the latest session;
  the concierge answers one question at a time (no streaming) and does not draft decision answers; key
  replacement is done from the shell (the menu shows the two commands); one organism per console.
- No scheduler verbs (`schedule`, `cancel_schedule`) and no `retire` command yet.
- `write_wall` and `ack_wall` through the gateway record the console in history, but the kit itself does not stop a
  member from writing `--from owner` on the CLI; treat the `via`/`by` fields as a record, not proof.
- Patch bundles are not applied through the console or by agents. A bundle's gate commands are the source member's
  code and run with your permissions when you apply it, so read the bundle and apply it from your own shell
  (`organism patch apply`). Bundles may not write, rename or delete anything under `.organism/`, `.claude/`, `.git/`,
  `.env*` or URGENT signals, and may not create symlinks; gate output is scrubbed of secrets and gateway tokens in
  the bundle's log and in the outcome wall that goes back to the member.
- `organism stop` signals the session's process group. An agent CLI that starts its tool commands in their own
  sessions can leave those running after a stop; check with `ps` after stopping a member that ran long jobs.
- An agent's `write_wall` (a member on the CLI or MCP, or an agent-scope token over HTTP or `/mcp`) goes out under
  its own name; an agent token must be named after the member it serves (other names, `owner`, or asking for another
  sender are refused). Only
  the gateway's built-in concierge writes from `owner`, since it acts for you. Every `urgent_send` still goes out
  from `owner`; the event journal records who asked, but the URGENT signal itself does not say which agent sent it.
- Yes-no decisions whose options do not clearly say yes and no (or whose id and label disagree, such as id `yes`
  with the label "No problem, ship it") are not answered in the console: it tells you to use
  `organism decide <wall> --yes | --no` rather than guess.
- While a proposal waits, the concierge thread opens on each page load.
- The pre-tool hook matches command text; it is a reminder for well-behaved sessions, not a barrier.
- Polling, not file notifications: the watcher's cost grows with the number of wall files; not yet measured above a
  few thousand.
