# The toolkit behind Coherent Turtle (Seedling)

Grow your own AI swarm organism on your own machine: a root, stewards and sub-roots, each a Claude Code, Codex,
Gemini CLI, Antigravity or OpenCode session with its own charter, memory and channels. The team that maintains this
toolkit runs on the same machinery every day. You get the working infrastructure, the integrations and the reasons
behind the rules on day one, so you don't have to build them yourself.

## What is in the box

| Part | What it gives you | Where |
|---|---|---|
| Runtime | `organism` command: init, speciate (grow members within bounds), water (start a session on any of 5 agent CLIs), failover switch, session cap | `bin/`, `core/`, `lib/pipes/` |
| Coordination | four channels: **walls** (routine handoffs), **patches** (structural changes), **surprises** (things nobody planned for), **archive** (append-only canon history), plus signed URGENT signals and dashboards | `core/pillars/` |
| Discipline | rules generated from one source into every session prompt and a pre-tool hook; drift sensor; wake gate for stalled work | `rules/`, `core/hooks/`, `core/sensors/`, `core/wake/` |
| Operations | crontab generator, host watchdogs, encrypted backup and restore, `doctor` | `core/cron/`, `core/backup/`, `core/doctor/` |
| Integrations | Stripe, Supabase, Vercel, Telegram, Resend, Namecheap DNS, Google (GA4 / Search Console), Cloudflare Tunnel, GitHub: each with setup guide, minimum permissions, read-only smoke test | `integrations/` |
| Browser checks | `organism browser`: headless Chromium for every member. Layout and legibility checks at 5 widths, route x state x width x theme capture, runtime errors, real user journeys that check the request body the page sends, an independent design-review loop with a 5-pass limit, shared browser slots with a memory guard. Bundled fixture site. Why: [docs/BROWSER.md](BROWSER.md) | `integrations/browser/` |
| Console | `organism serve`: a web console (the organism as a live map, decisions waiting on you, what members made, member actions, a concierge that proposes and never acts without your click), plus the HTTP API, live event stream and MCP tools behind it. Owner decisions (`organism decide`), stop, heartbeats, artifacts, event journal, usage ledger. One command registry for CLI, HTTP and MCP; owner-only verbs never reach agents. [docs/CONSOLE.md](CONSOLE.md) | `core/serve/` |
| Theory | why the rules are what they are: coherence and the three budgets, the seeding protocol, speciation triggers, coordination canon, patterns | `theory/` |

## Install: one command

```bash
curl -fsSL https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle/raw/HEAD/install.sh | bash
```

or, from a clone or an unpacked download: `./install.sh`. It checks and (after asking) installs everything the toolkit needs (system tools,
OpenCode for local models), puts `organism` on your PATH, finds the model server running on your machine and checks
it can call tools, creates your first organism in Coherent Turtle mode, runs `organism doctor`, and ends with what is
installed, what is missing and the command that fixes it. `./install.sh --dry-run` shows the plan and changes nothing;
`--help` lists the options. Linux and WSL (apt, dnf, pacman), and macOS 14 or newer (no developer tools or Homebrew
needed: `./install.sh --no-git`). Details:
[docs/TURTLE.md](TURTLE.md).

Without git: get the toolkit as a `.tar.gz`, unpack it and run `./install.sh` in the folder it makes (for one made
by `lib/install/make_tarball.sh`: `tar -xzf seedling.tar.gz && cd seedling && ./install.sh`). The `curl | bash` form
also works without git (it downloads the repository's `.tar.gz` archive with curl). git is optional everywhere:
without it your organism has no change history and patch bundles that carry `.patch` files cannot be applied;
everything else, including turtle turns, works the same. To make the `.tar.gz` from a copy of the toolkit:
`lib/install/make_tarball.sh [OUT_DIR]`.

## Quick start (by hand)

```bash
git clone https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle.git ~/seedling
export PATH="$HOME/seedling/bin:$PATH"
organism init ~/my-org --name my-org --binder "Keep the shop's orders, invoices and support running."
cd ~/my-org
organism doctor
organism speciate steward ops --binder "Keep billing and support working."
organism speciate subroot sub-billing --parent steward-ops --binder "Invoices go out correct and on time."
organism water sub-billing --task "Read your seed wall and write a handshake wall to steward-ops." --dry-run
```

Then follow [docs/QUICKSTART.md](QUICKSTART.md). Next steps: [docs/SPECIATION.md](SPECIATION.md) (when and
how to grow), [docs/OPERATIONS.md](OPERATIONS.md) (cron, hooks, backups, failover),
[docs/INTEGRATIONS.md](INTEGRATIONS.md) (keys and smoke tests), [docs/CONSOLE.md](CONSOLE.md) (the console gateway), [theory/README.md](../theory/README.md).

## Your keys

Keys go only in your organism's `.env` (mode 600, git-ignored). `organism env-example` lists every variable with a
one-line comment; each integration's `SETUP.md` says where to get the key and the minimum permissions. Smoke tests are
read-only unless you pass `--write`, `--send` or `--deploy`; payment smokes refuse live keys. See [SECURITY.md](../SECURITY.md).

## Two directories

The toolkit you cloned (the kit) is code only and is never written at run time; update it with `git pull` (or by
downloading a new `.tar.gz`). Your organism (made by `organism init`) holds your charters, canon, state and channels;
keep it in its own git repository if you use git.

## Always-on servers

This toolkit runs members as sessions under your user account. For a hardened, always-on multi-user box (systemd
dispatcher, sealed rules, key proxy) see the `harness/` directory of the One repository (https://github.com/JimmyJimmyJimmy-svg/one).

## Tests

`bash tests/run_all.sh` runs every test with stub agent CLIs and fake APIs: no network, no keys, about a minute.
The browser tests also need Chromium (`organism browser setup`); without it they print SKIP, and with
`BROWSER_TESTS_REQUIRED=1` a missing Chromium is a failure. With Chromium they add about four minutes.

## Licence

Apache License 2.0 ([LICENSE](../LICENSE), [NOTICE](../NOTICE)). Agent CLIs and services you connect have their own terms.
