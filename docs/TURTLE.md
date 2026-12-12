# Coherent Turtle: one AI session at a time

Coherent Turtle runs your swarms so that **only one AI session is alive on your machine at a time**. A small plain
program (the turtle — not an AI) runs in the background. Each round it looks at what is waiting, starts the one
swarm whose work is worth the most right now, waits for it to finish, checks what really changed, and picks again.

It is made for one machine running an open model locally: one model loaded, kept warm between turns, small memory,
and turns limited by work done as well as by minutes. Long unattended runs are the point: start it and let the machine
work. It also runs Claude Code, Codex, Gemini and Antigravity sessions the same way, one at a time.

## Install in one command

If you already run a model server on this machine (llama.cpp, Ollama, vLLM, LM Studio, Unsloth or any server that
speaks the OpenAI API):

```bash
curl -fsSL https://github.com/JimmyJimmyJimmy-svg/coherence-swarm/raw/HEAD/install.sh | bash      # or, from a clone: ./install.sh
```

It asks before every change and does this:

1. installs the system tools that are missing (`bash jq python3 curl flock setsid tar`, and `crontab` and `gpg`
   as recommended) with apt, dnf or pacman; sudo only after you say yes. git is optional and offered once (default
   no; `--no-git` never offers it): nothing in the turtle needs it;
2. installs OpenCode, the open-source coding agent the turtle runs your model with, at the version this toolkit is
   tested with (`lib/install/opencode.lock`), refusing the download unless its sha512 matches, never self-updating;
3. adds the toolkit's `bin/` to your PATH (one marked block in `~/.bashrc`, `~/.zshrc` or `~/.profile`);
4. finds your model server (the usual ports 8080, 11434, 8000, 1234, 30000 and other ports listening on 127.0.0.1; or give the address with --endpoint),
   lets you pick it and the model, sends one small request to check the model can call tools, and reads the context
   length from the server (or asks);
5. creates your organism (name and one-sentence purpose), switches it to turtle mode on that model and writes the
   server into its `.organism/open_endpoints.json`; offers to install the turtle as a background service;
6. runs `organism doctor` and prints what is installed, what is missing and the command that fixes it.

No git? Get the toolkit as a `.tar.gz` (one made with `lib/install/make_tarball.sh` unpacks to `seedling/`; a
GitHub archive of the repository unpacks to a folder named after the repository and branch) and run the installer
in the folder it unpacks to:

```bash
tar -xzf seedling.tar.gz && cd seedling && ./install.sh
```

The `curl | bash` form works without git too: it downloads the repository's `.tar.gz` archive with curl and unpacks
it to `~/seedling`. git is offered once (default no); `--no-git` never offers it, and `--yes` alone installs it. Without git an
organism has no change history and patch bundles with `.patch` files cannot be applied (`organism patch apply` says
so and leaves them as they are); turtle turns, the console and `organism doctor` work the same.

Then:

```bash
cd ~/my-org
organism turtle run                 # watch it work; or install the service and use organism turtle status
organism turtle urgent "Build a price list page for the shop and keep it up to date."
```

Run it again whenever you like: it repairs what is broken, upgrades OpenCode when the toolkit pins a new version,
and changes nothing that is already right. Useful options: `--dry-run` (show the plan, change nothing), `--yes`
(agree to every install in advance), `--org DIR --name N --purpose "..."`, `--endpoint URL --model ID --context N`
(skip the search), `--service`. It asks for no keys and sends nothing anywhere except the downloads it lists first.

**If tool calling does not work**, the installer says so and how to fix it: for llama.cpp-based servers (llama-server,
Unsloth) start the server with `--jinja`; for vLLM add `--enable-auto-tool-choice --tool-call-parser hermes`; on
Ollama pick a model whose page lists "tools" and set `OLLAMA_CONTEXT_LENGTH=32768`. Without tool calling the swarms
cannot read or write files.

**Not supported by the installer**: macOS (the turtle's one-session guard reads the Linux process table; use a Linux
VM such as OrbStack, UTM or Lima), and Linux without apt, dnf or pacman (it lists what to install by hand). On WSL
without systemd the turtle runs in a terminal (`organism turtle run`) or from cron instead of as a service.

## Start by hand in five steps

```bash
organism init ~/my-org --name my-org --binder "What this organism is for, in one sentence."
cd ~/my-org
organism turtle on --local          # turtle mode; new swarms use OpenCode with the local model server
organism turtle machine             # what this machine can run, and the model the turtle suggests
organism turtle install             # run the turtle as a background service (survives reboots)
```

Then write to root from the console (`organism serve`) or the command line:

```bash
organism turtle urgent "Build a price list page for the shop and keep it up to date."
```

Root plans, writes tasks for the swarms it needs, and ends. The turtle then runs those swarms one by one, root reads
their reports and plans the next round, and so on until nothing is waiting. Then it sleeps, and wakes within a second
when you write again or answer a question.

## What you see

In the console (`organism serve`), click **working** at the top right: the Coherent Turtle box at the top of that
list shows the same as `organism turtle status`:

- **now**: which swarm is working, why it was chosen, how long, how many steps, what it has cost;
- **next**: the next five, each with a one-line reason ("sub-billing — your answer arrived 4 min ago; 2 swarms wait
  on it; usually ~6 min on OpenCode");
- why it is resting, if it is ("nothing to do", "waiting for Claude's limit to reset at 15:00", "paused by you",
  "stopped at your spending limit");
- holds: swarms or providers that wait, and why;
- the last few turns and how they ended, and what you have spent this month against your limit.

Every finished turn is one line in `logs/turns.jsonl`: who, why, what it changed, how it ended, what it cost.
`organism turtle turns` prints the last ones.

## What you can do

| You want | Command (or the console button) |
|---|---|
| stop starting new turns / start again | `organism turtle pause` / `resume` |
| end the turn that is running now | `organism turtle stop-turn` |
| a swarm to go next | `organism turtle pin <swarm>` |
| a swarm to wait / stop waiting | `organism turtle hold <swarm>` / `release <swarm>` |
| tell root something now | `organism turtle urgent "..." [--now]` (`--now` winds the current turn down first) |
| a spending limit | `organism turtle set spend_cap_usd 50` (`spend_period`: day, week, month (default), total) |
| longer or shorter turns | `organism turtle set turn_minutes_local 90`, `turn_steps_local 80` |
| root after every turn | `organism turtle set root_cadence every` (default `needed`) |
| try a provider again after fixing it | `organism turtle retry-pipe` |

In the console the same box has buttons for these: **pause** / **resume**, **stop this turn** (it asks first; the
swarm wraps up and writes its handover), **do next** and **hold** on each waiting swarm, **release** on held ones,
**try again now** on a provider that is waiting out a limit, **spending limit** and **turn length**. Nothing needs a
terminal once the turtle is installed.

Only you can use these: inside a swarm's session they refuse.

To watch it work before installing the service, run `organism turtle run` in a terminal (Ctrl-C stops it; the turn that
is running is wound down first).

## How it decides

Each candidate is worth more when you are waiting on it (your message or your answer counts most), when other swarms
wait on it, when it is marked urgent, and the longer it has waited; it is worth less when it costs more (a hosted model
more than a local one) and when its last turns changed nothing. Rules on top: your "do next" wins; anything never
looked at for 6 hours goes first; no swarm gets more than 3 turns in a row while others wait; a message handed to its
swarm twice without being done goes to root instead of being handed over again; swarms that only send each other
messages for 8 turns without doing any work are held and root is told.

When a swarm asks you a question, only that piece of its work waits for your answer; its other work and every other
swarm continue. Your answer is run next.

## Safety

- **One session, checked by watching processes**: the turtle looks at the machine's processes every two seconds. An
  AI session started from inside a turn is stopped and recorded; while any other AI session of your organisms is open
  (one you opened yourself, say), the turtle waits until it closes. Locks and one-time launch tickets make this rare.
  Your swarms run as your own user, so they are not sandboxed: the process check limits a mistake to seconds, it does
  not make one impossible. For a hard boundary run members under a separate user (the One harness does this).
- **Money**: the turtle counts each turn's cost while it runs (the provider's own figure, else tokens times a dated
  price table, else minutes times a cautious rate) and stops a turn before it passes your limit. At 75% of the limit
  only your requests, urgent work and recovery run; at 90% root writes a handover once; at the limit nothing starts
  until you raise it or the month rolls over. Local models cost $0; a subscription is tracked but not counted as money.
- **Provider limits**: when a provider says "limit reached, resets at 15:00", that provider waits until 15:00; other
  providers keep working. An overloaded provider gets a few minutes. A missing or expired login waits until you fix it
  (checked again every 6 hours).
- **Crashes and reboots**: every turn is written down before it starts and closed after; a turn interrupted by a crash
  or a reboot is closed on restart and its swarm is told to check for half-written files. As a service the turtle
  restarts by itself; `organism turtle ensure` (installed in cron) restarts a loop that hung.
- **Machine**: low memory makes it careful; a nearly full disk parks it; old session logs are compressed after 2 days
  and removed after 30.

## Memory

The turtle itself is a small Python program with nothing loaded between turns. There is one model server on the
machine. `organism turtle machine` shows the memory and GPU it finds and the model size that fits:

| Machine | Suggested model | Context |
|---|---|---|
| 8 GB RAM, no GPU | a 4B model, 4-bit | 16k |
| 16 GB RAM, no GPU | a 9B model, 4-bit | 32k |
| 8 GB GPU memory | a 9B model, 4-bit | 32k |
| 16 GB GPU memory | a 9B model, 4-bit | 64k |
| 2 x 16 GB GPU memory | a 35B mixture-of-experts model, 4-bit | 64k |

These are starting points; each turn records the memory it really used, so you can see what your machine achieved.

## Turning it off

`organism turtle uninstall` stops the service; `organism turtle off` returns the organism to normal (several sessions
at once). Everything the swarms wrote stays.
