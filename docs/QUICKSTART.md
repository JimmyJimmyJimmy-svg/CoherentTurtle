# Quickstart

From an empty machine to an organism with a steward and two sub-roots, and a first session started. About ten
minutes. Every command below is run by the toolkit's own tests (`tests/runtime/`).

## The short way

```bash
curl -fsSL https://github.com/JimmyJimmyJimmy-svg/coherence-swarm/raw/HEAD/install.sh | bash      # or, from a clone: ./install.sh
```

installs or checks everything below, sets up your first organism and runs `organism doctor`
([TURTLE.md](TURTLE.md) says what it does, step by step). The rest of this page is the same by hand.

## 0. What you need

- Linux (or WSL) with `bash`, `jq`, `python3` (3.8+), `curl`, `flock`, `setsid`. Optional: `git` (history of your
  organism, patch files), `gpg` (encrypted backups), `crontab` (scheduled sensors).
- Or a Mac with macOS 13 or newer: nothing to install first. `./install.sh --no-git` puts what is missing (Python,
  jq) in the toolkit's own folder; no developer tools, no Homebrew. Details: [TURTLE.md, On a Mac](TURTLE.md#on-a-mac).
- At least one agent CLI, logged in: Claude Code (`claude`), OpenAI Codex (`codex`), Gemini CLI (`gemini`),
  Google Antigravity (`agy`) or OpenCode (`opencode`, for open-weight models). Install them from their own
  publishers; the toolkit bundles none of them.

## 1. Get the toolkit and put it on your PATH

```bash
git clone https://github.com/JimmyJimmyJimmy-svg/coherence-swarm.git ~/seedling
export PATH="$HOME/seedling/bin:$PATH"     # add this line to ~/.bashrc to keep it
organism help
```

Without git, get the toolkit as a `.tar.gz` instead of cloning (one made with `lib/install/make_tarball.sh` unpacks to
`seedling/`; a GitHub archive of the repository unpacks to a folder named after the repository and branch):
`tar -xzf seedling.tar.gz -C ~` gives `~/seedling`; then the same `export PATH` line.

The toolkit directory (KIT) is never written at run time; update it with `git pull` (or a new download).

## 2. Create an organism

```bash
organism init ~/my-org --name my-org --binder "Keep the shop's orders, invoices and support running."
cd ~/my-org
```

This makes the root member (`CLAUDE.md`, `CANON.md`, `.swarms/state.json`), the member registry
(`.organism/registry.json`), the four channels (`walls/ patches/ surprises/ archive/`), a `.env` for your keys
(mode 600, git-ignored), the hooks in `.claude/settings.json`, and a git repository (when git is installed; without it, init says so once
and everything else is the same).

Open `CLAUDE.md` and read it: it is the root's charter. The binder is the one sentence everything serves.

## 3. Add keys and check

Put only the keys you use into `.env` (one `NAME=value` per line). The pipes need:

| Pipe | Login |
|---|---|
| claude | `claude` logged in (its own login), or `ANTHROPIC_API_KEY=` in `.env` |
| codex | once: `printenv OPENAI_API_KEY \| codex login --with-api-key` |
| gemini, antigravity | `GEMINI_API_KEY=` in `.env` |
| open | an OpenAI-compatible server; see `lib/pipes/open_endpoints.json` (`local` needs no key) |

Integration keys (payments, email, DNS, ...) are listed by `organism env-example`; see `docs/INTEGRATIONS.md`.

```bash
organism doctor
```

`doctor` changes nothing and calls no API. Fix every FAIL; WARN lines are advice.

## 4. Grow: a steward and two sub-roots

```bash
organism speciate steward ops --binder "Keep billing and support working."
organism speciate subroot sub-billing --parent steward-ops --binder "Invoices go out correct and on time."
organism speciate subroot sub-support --parent steward-ops --binder "Support mail answered within a day."
organism status
```

Each member gets its own directory (`stewards/ops/`, `stewards/ops/sub-roots/sub-billing/`, ...) with a charter,
canon, state, hooks, and a seed wall from its parent. The tool refuses growth past the bounds (depth 3, five
children per parent, overlapping ownership). When to grow at all: `docs/SPECIATION.md`.

## 5. Start a session

See exactly what would run, without running it:

```bash
organism water sub-billing --task "Read your seed wall and write a handshake wall to steward-ops." --dry-run
```

Then run it. `--wait` keeps it in the foreground; without it the session runs in the background and the command
returns at once with its pid and log path.

```bash
organism water sub-billing --task "Read your seed wall and write a handshake wall to steward-ops." --wait
organism wall list --to steward-ops
```

Use another pipe for one run with `--pipe codex` (or `gemini`, `antigravity`, `open`, `open:<endpoint>`); set a
member's default pipe in `.organism/registry.json` (`"pipe"`). Logs: `logs/<member>-<time>.jsonl`.

## 6. Keep it alive

```bash
organism cron print            # read it first
organism cron install --yes    # dashboards, archive, rule check, sensors, pruning
```

Day to day: talk to root (start Claude Code in `~/my-org`, or `organism water root --task "..."`), read
`organism status` and `organism surprise list`, and let root and the stewards start the members.

Next: `docs/OPERATIONS.md` (channels, hooks, backup, failover) and `docs/SPECIATION.md`.
