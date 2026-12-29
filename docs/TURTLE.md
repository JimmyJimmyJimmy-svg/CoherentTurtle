# Coherent Turtle: one AI session at a time

Coherent Turtle runs your swarms so that **only one AI session is alive on your machine at a time**. A small plain
program (the turtle — not an AI) runs in the background. Each round it looks at what is waiting, starts the one
swarm whose work is worth the most right now, waits for it to finish, checks what really changed, and picks again.

It is made for one machine running an open model locally: one model loaded, kept warm between turns, small memory,
and turns limited by work done as well as by minutes. Long unattended runs are the point: start it and let the machine
work. It also runs Claude Code, Codex, Gemini and Antigravity sessions the same way, one at a time.

**The one difference.** A session the turtle runs is the same session the organism runs: the same charters, the same
root and member prompts, the same commands (walls, surprises, patches, canon, speciation, asking the owner), the same
planning and delegation. The turtle only decides *which* session runs next. What it adds is limited to three things:
the queue (one session at a time, which one next, and the "never wait inside a session: end and be started again"
rule that follows from it), limits per turn (minutes, steps, spending), and plumbing for a local model (loading it,
the output cap, continuing a cut-off answer, watching its progress). Anything else a turtle session is told or does
differently from an organism session is a bug. The prompt a session gets depends on the model (a small-context model
gets the short prompt, with every channel), never on the run mode; `tests/runtime/test_turtle_parity.py` checks it.

## Install in one command

If you already run a model server on this machine (llama.cpp, Ollama, vLLM, LM Studio, Unsloth or any server that
speaks the OpenAI API):

```bash
curl -fsSL https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle/raw/HEAD/install.sh | bash      # or, from a clone: ./install.sh
```

It asks before every change and does this:

1. installs the system tools that are missing (`bash jq python3 curl flock setsid tar`, and `crontab` and `gpg`
   as recommended) with apt, dnf or pacman; sudo only after you say yes. git is optional and offered once (default
   no; `--no-git` never offers it): nothing in the turtle needs it. On a Mac it is different: see
   [On a Mac](#on-a-mac);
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
(skip the search), `--api-key-env NAME`, `--service`. It sends nothing anywhere except the downloads it lists first.

**A model server that wants a key** (Unsloth Studio, `llama-server --api-key`, `vllm serve --api-key`): the installer
asks for the key on the terminal, with typing hidden. It sends the key only to that server, checks the server accepts
it, and stores it only in the organism's `.env` (mode 600, as `<ENDPOINT>_API_KEY`, for example `LLAMACPP_API_KEY`). The
endpoint names that variable in `.organism/open_endpoints.json` (`key_env`), never the key itself. It never prints the
key. The turtle, `organism doctor` and OpenCode send it with every request to that server. For an unattended install,
put the key in an exported variable and name it: `read -rs MODEL_KEY && export MODEL_KEY`, then
`./install.sh --yes --org ~/my-org --api-key-env MODEL_KEY`; the key is stored under that name. Running the installer
again reuses the stored key. If the server's key changes, run `./install.sh --org ~/my-org` again: it says the old key
was refused and asks for the new one.

**The background service is offered only when it has something to run**: the organism in turtle mode, and its model
server answering. A service installed earlier for an organism that is not in turtle mode yet starts no AI sessions.
It waits, writes one line to `logs/turtle.log` saying why, and becomes the running turtle as soon as turtle mode is
switched on (re-running `./install.sh --org ~/my-org` does that). The turtle never starts a session on an agent
program that is not installed (for example `claude` on a machine that only has OpenCode); it says so instead.

**If tool calling does not work**, the installer says so and how to fix it: for llama.cpp-based servers (llama-server,
Unsloth) start the server with `--jinja`; for vLLM add `--enable-auto-tool-choice --tool-call-parser hermes`; on
Ollama pick a model whose page lists "tools" and set `OLLAMA_CONTEXT_LENGTH=32768`. Without tool calling the swarms
cannot read or write files.

**Not supported by the installer**: Linux without apt, dnf or pacman (it lists what to install by hand). On WSL
without systemd the turtle runs in a terminal (`organism turtle run`) or from cron instead of as a service.

## On a Mac

**The Mac app** (Apple silicon, macOS 14+): a menu-bar app with the toolkit, Python, the model engine and OpenCode
inside; install from the disk image and choose a model, nothing to type. See [MAC_APP.md](MAC_APP.md). The steps
below are the Terminal way, which also works on Intel Macs.

macOS 14 or newer, Apple Silicon or Intel. You need no developer tools, no Homebrew, no git and no administrator
password. Start your model server first (LM Studio's local server, Ollama, `mlx_lm.server`, `llama-server`, or the one
you use with Unsloth), then in Terminal:

```bash
cd ~ && tar -xzf ~/Downloads/seedling.tar.gz && cd seedling && ./install.sh --no-git
```

If Safari already unpacked it (a `seedling` folder in Downloads, no `.tar.gz`), run
`cd ~/Downloads/seedling && ./install.sh --no-git` instead. If macOS says `install.sh` cannot be opened, type
`bash install.sh --no-git`. Keep the toolkit and your organism outside Desktop, Documents, Downloads and iCloud Drive:
macOS keeps background services out of those folders, so the installer offers to move a toolkit it finds there to
`~/seedling`.

What the installer does differently on a Mac:

- **Python and jq**: it uses your own Python 3.8 or newer if you have one (Homebrew, python.org, conda, uv). If not, it
  downloads a standalone Python 3.12 (about 25 MB) into the toolkit's own `.tools/` folder, and jq (1 MB) the same way
  unless macOS has it (macOS 15 does). Each download is refused unless its checksum matches the one in
  `lib/install/tools.lock`. It never runs `/usr/bin/python3` or `/usr/bin/git` on a Mac without Apple's developer
  tools: those only open Apple's "install developer tools" window.
- **OpenCode**: the Mac build, signed by the people who make it (an Apple Developer ID signature). Files the installer downloads with curl are not marked as
  coming from the internet, so no security window should appear.
- **Model servers**: found on any port of this Mac, whatever made them. For tool calling: `llama-server` needs
  `--jinja`; in LM Studio load a model marked for tool use; on Ollama pick a model whose page lists "tools"; for
  `mlx_lm.server` use a recent mlx-lm and a Qwen3 model.
- **Background service**: a launchd agent (`~/Library/LaunchAgents/to.organism.turtle.<id>.plist`). It restarts the
  turtle after a crash and starts it when you log in (not before you log in), and a second agent checks every 5
  minutes that the loop is not stuck. macOS shows a "Background Items Added" notice; leave the item switched on in
  System Settings > General > Login Items, or the turtle does not start. When the Mac sleeps, the turtle sleeps with
  it; a turn that was running may be stopped right after the Mac wakes, as over its time limit. `organism turtle
  uninstall` removes both agents. The 5-minute check also runs the jobs Linux runs from cron, on the same spacing:
  host watchdog (free memory and disk, about every 10 minutes), dashboard refresh (15 minutes), archive (hourly),
  pruning old walls (daily); their output goes to `logs/cron.log`. Not run on a Mac: the hourly rules and wall checks
  and the drift sensor (run them by hand: `organism rules check`, `organism wall check`, `organism sensors drift`).
- **One session at a time**: the same check every two seconds, reading the same facts about each process (program,
  folder, environment, parent) through macOS's own interfaces; `organism doctor` checks that this Mac shows them.
  Differences from Linux:
  - Linux hands the turtle every process a turn leaves behind. macOS has nothing like that; the turtle follows each
    turn's processes as they start, and every process in the turn's process group, instead. So an AI session started
    from inside a turn through a short-lived in-between process that also leaves the process group (setsid), with
    its environment cleared and its folder outside the organism, is usually caught on Linux and usually not seen on a
    Mac. A session started any other way is found as on Linux.
  - If the console crashes while it is talking to a model, its session ends with it on Linux; on a Mac it runs to its
    end, and no new turn starts meanwhile.
  - The turtle sees only your own user's processes on a Mac (on Linux it can also see other users').

To check a Mac and send the result back: `bash ~/seedling/tests/mac/owner_check.sh` writes
`~/seedling-mac-check.txt` (it changes nothing; the file lists folder paths, which include your user name).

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

**While it works on a local model** (`organism turtle live`, the Mac app's Watch window), there is never a silent
wait: before the task starts it says it is loading the model into memory, with the share already read and the time;
then "Reading your request" with the engine's own progress through it; then the words as the model writes them, with
tokens per second, and between answers the steps the agent takes. When memory is why it is slow (the model is bigger
than what fits, so parts are read from the disk), it says so. A task counts as stuck only when nothing at all comes:
no token, no progress from the engine, no step. The words come from a small pass-through in front of the local model
server for the length of the turn (`lib/live_tap.py`): requests and answers pass unchanged; it records only the last
few hundred characters, token counts and times, in the turtle's private folder. The engine's progress comes from its
own log (`logs/model-engine.log`). `organism turtle loading --json` shows the model loading (the Mac app's setup uses
it for its last step).

**Long answers.** One answer of a model on your machine may be as long as its context allows: half the context, at most
32,000 tokens (a 32K-context model: 16,384; before it was 8,192). A hosted endpoint keeps its own limit; `output_limit`
in an endpoint (`.organism/open_endpoints.json`) sets one by hand. Every session on such a model is told the limit
and to write long files in parts. If an answer still stops at the limit (OpenCode reports the step ended with
`length`), the work is not lost and not counted as a crash: your request stays open with the reason ("The model's
answer reached its length limit ... continues it in the next turn"), and the same member is started again to continue
from what it wrote. After 8 such continuations the request ends with a plain reason instead of looping
(`lib/pipes/open_limits.py`, `tests/runtime/test_turtle_cutoff.py`).

Every finished turn is one line in `logs/turns.jsonl`: who, why, what it changed, how it ended, what it cost.
`organism turtle turns` prints the last ones.

## What you can do

| You want | Command (or the console button) |
|---|---|
| stop starting new turns / start again | `organism turtle pause` / `resume` |
| end the turn that is running now | `organism turtle stop-turn` (a turn you stop is not picked up again by itself; Try Again starts it anew) |
| drop a task for good: nothing of it is resumed, even after a restart | `organism turtle abandon <task id> [--reason "..."]`; undo: `organism turtle resume-task <task id>`; list: `organism turtle abandoned` |
| a swarm to go next | `organism turtle pin <swarm>` |
| a swarm to wait / stop waiting | `organism turtle hold <swarm>` / `release <swarm>` |
| tell root something now | `organism turtle urgent "..." [--now]` (`--now` winds the current turn down first) |
| a spending limit | `organism turtle set spend_cap_usd 50` (`spend_period`: day, week, month (default), total) |
| longer or shorter turns | `organism turtle set turn_minutes_local 90`, `turn_steps_local 80` |
| root after every turn | `organism turtle set root_cadence every` (default `needed`) |
| call your turtle something else | `organism turtle set name "Shelly"` (1-24 characters, one line; `none` goes back to Turtle; the app, its notifications and `status` use it) |
| try a provider again after fixing it | `organism turtle retry-pipe` |

In the console the same box has buttons for these: **pause** / **resume**, **stop this turn** (it asks first; the
swarm wraps up and writes its handover), **do next** and **hold** on each waiting swarm, **release** on held ones,
**try again now** on a provider that is waiting out a limit, **spending limit** and **turn length**. Nothing needs a
terminal once the turtle is installed.

Only you can use these: inside a swarm's session they refuse.

**Abandon Task** (0.1.8): every task in the app's list, the running task in the panel and the Watch window have
Abandon. It stops the task if it is running (at once, without a handover) and closes everything that could bring it
back: its queued continuations, the steps its turns queued for other swarms, the walls they wrote, its plan and the
plan's next step, its waiting pictures, a recovery turn, and the handover and open loops (`HANDOFF.md`,
`active_loops` in `state.json`) it was the last to write, which are kept aside in Turtle's private state. Turtle
records the task and every turn of it in its private state (a task cannot change that record) and skips all of it from
then on: this is a check in the loop, not an instruction to the model. Typing "stop working on the snake game" or
"don't finish the haiku" in the task box asks whether to abandon that task (or send the words as a new task). **Resume**
on the abandoned row (`organism turtle resume-task`) reopens what was closed and puts the handover back (next to a newer
one if one was written since).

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
  restarts by itself; `organism turtle ensure` (installed in cron; on a Mac, a second launchd agent) restarts a loop
  that hung.
- **Machine**: low memory makes it careful; a nearly full disk parks it; old session logs are compressed after 2 days
  and removed after 30.
- **Safety checks (0.2)**: Turtle watches for something that is not you, and not Turtle doing what you asked, acting
  on it, and tells you in plain words with one suggested action (`core/turtle/immune.py`; Settings > Safety in the app,
  with one line in the Turtle window while an alert is open;
  `organism turtle immune ...`). Checked: the files that make your turtle itself (charters, the helper roster, the
  organism settings, the rules, and what the AI programs load: `AGENTS.md` links, `.claude/settings.json` hooks,
  `.mcp.json`, `GEMINI.md`, `CLAUDE.local.md`, `opencode.json`) changing while no task runs, changing in a task in
  safe mode, or a helper changing another helper's or the turtle's files (put the earlier version back with one click;
  a task's changes to its own files and your own setting changes are recorded, not alerted); Turtle's own program
  files changing without an update; the checks' own records being damaged or removed; many tasks a day that serve no
  request of yours; a safe-mode or own-browser task trying to reach anything but its model; bursts or many new sites
  in your browser, and a step that needs your yes right after a page gave orders to an AI; items other turtles sent
  that were refused. The checks run every 5 minutes in the background service and around every task; the app says so
  when they stop running. Nothing is done for you automatically: you decide. They catch known patterns, not
  everything: a change made from outside while a task runs is counted as that task's; an outside change to the
  settings just before you change a setting yourself is counted as yours; a change to Turtle's program files that
  comes with a new version number is taken as an update; and a program of your own user outside the sandbox can
  change the checks' files too. On a Mac their files are shut to every task; on Linux there is no
  task sandbox, so a task could reach them.
- **Tasks that may not use the internet** (safe mode; tasks using your own browser): on a Mac they reach the internet
  only through Turtle's own proxy, which opens connections to their model's company and nothing else (a task on the
  model on your Mac gets none), and ports other programs already listen on (a local proxy, a tunnel, any user's) are
  shut to them. A helper in safe mode on a cloud model still waits for you (through its model's company it could
  still reach someone else's account there). **Also with cloud models** (off by default, under Use your own browser)
  lets Claude use your browser too, with Claude's own web search off; the pages it reads go to Anthropic, and Turtle
  cannot see inside that connection, so a page could trick the task into sending what it read to someone else's
  Anthropic account; and a task could start its own Claude session or use the key in its settings to have
  Anthropic fetch pages for it, which Turtle cannot block from here. Leave it off for banking, email and similar
  sites. Codex and Gemini: not yet. While such a task runs, Turtle's own apps cannot read the web either (an app's web
  reads are refused until the task ends) and no new app is served, so a task cannot route the internet through them.
- **Safe mode** (a helper that read a received item or pages in your browser): besides no internet, it cannot change
  its instructions, Turtle's settings, git's own hooks and settings (`git init` fails; `git add` and `git commit`
  work), the common hook managers' files, `.envrc` or editor settings. Other tools can still run files it wrote (a
  project's scripts, lint configs), so look at what a safe-mode helper changed before you commit or run it; what it made is marked **Made in safe mode** in Artifacts and opens only as a preview
  (or in the sealed window for a page) and cannot be shared until you clear safe mode. Clear it under Settings >
  Safety > In safe mode, or `organism turtle clear-taint <helper>`, which lists the files it lets go. Clear it only if
  you trust what the helper read: a file or page can still have steered what it made. In your browser, a site you
  already allowed can still receive data a page talked the helper into putting in the address itself (not in `?...`,
  which waits for your yes), and a link or redirect can reach a site you never allowed before Turtle pauses to ask:
  allow sites in safe mode with that in mind. If a helper is cleared while its task is still running, what that task
  makes stays marked; clear it again after the task ends (`organism turtle clear-taint <helper>` in Terminal).
- **Programs that start other programs** (on a Mac, every task): a task cannot open apps, files or web pages through
  macOS (`open`, AppleScript, launch jobs), also not from a copy of those programs, so it cannot start something
  outside its sandbox. A task run by Claude Code signed in with your Claude account still reaches the Keychain
  (see Turtle mesh, "Where the keys live").
- **Snapshots, password and moving to another Mac (0.2)**: Turtle keeps snapshots of what makes your turtle itself
  (charters, the helper roster, settings, rules, your settings in Turtle's private folder, its identity and
  connections to other turtles), never your work files, models, logs or the API keys you connected in Turtle (they
  stay in your Keychain; a key or token written into an AI tool's own settings file, such as `.mcp.json`,
  `.claude/settings.json` or `opencode.json`, is in the snapshot with that file) (`core/turtle/dna.py`; Settings >
  Snapshots in the app; `organism turtle dna ...`). Each one is encrypted and signed with keys the Mac app keeps in your
  Keychain. One is taken within the hour after something changed, never while a task runs or a safety alert about
  these files is open; Turtle keeps the ten newest, plus one for each day of the last week and each week of the last
  month; the safety checks run first, and a change they have not looked at is never snapshotted. **Restore** puts
  charters, helper settings, rules, folders, loops and AI tool settings back as they were: Turtle first takes a
  snapshot of now (so you can undo), files added since are moved aside (never deleted), and files too big for a
  snapshot and the append-only records stay as they are now. A restore never re-opens what was closed since: your
  connections to other turtles (blocked or removed turtles, leaving the mesh, Ask me first, sharing pauses), safe
  mode and owner-wall records stay as they are now, and a browser Stop, a site set to never, an ability switched off,
  a held helper, the sandbox and a pause are kept. An older snapshot, or one when a newer one is missing, needs your explicit yes. **Save a copy for another Mac**
  writes one file that is always encrypted: with your password if you set one, otherwise with a transfer code shown
  once; anyone with the file and its code or password can act as this turtle, so keep it like a key. **Move this
  turtle** does the same and switches its connections to other turtles off here for good, so two Macs never speak as
  the same turtle; safe mode and the sharing pauses you set go with it. On the other Mac, **Bring a turtle from another Mac** shows a warning and a fingerprint to compare,
  then opens it paused, with its connections paused and its shared folders, abilities, loops and the settings of its
  AI tools (hooks, plugins, tool servers) held back until you choose **Put them back**; you connect your API keys
  again. **Password** (optional) covers snapshots and copies only: with it, opening one needs the password; taking one
  does not. If you lose it, nobody can open them: there is no reset and no back door (you type a sentence saying so
  before it is set and before every copy). Limits: a program of your user outside the sandbox can delete the snapshot
  files; the safety checks do not watch CANON.md or the router's provider list, so a change there is snapshotted
  without an alert (the daily and weekly snapshots keep an older version); a turtle moved away keeps its link codes
  (the other turtles are not told to change them yet), and one copy opened on two Macs gives two paused turtles with
  the same identity: turn the connections on in only one; without the app (Linux, a terminal setup) the keys sit next
  to the snapshots in a file only your user can read.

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
| Mac with Apple chip, 16 GB | a 9B model, 4-bit (the GPU shares the Mac's memory) | 32k |

These are starting points; each turn records the memory it really used, so you can see what your machine achieved.

## A model without a model server app

The turtle can run models itself, so nothing like Ollama, LM Studio or Unsloth has to be installed or kept running:

```
organism model recommend            # the model that suits this machine (a Mac: by its whole memory)
organism model use qwen3.5-9b       # download it (sha256 checked; resumes), install the engine, make it the default
organism model import ~/models/my-model.gguf   # or use a model you already have (linked, not copied)
organism model status               # what runs, memory used;   organism model stop | start | bench | forget <id>
```

Engines: llama.cpp `llama-server` for GGUF files (Metal on Apple silicon) and, on Apple silicon, mlx-lm for
safetensors folders. Both are pinned (`lib/install/engines.lock`, `lib/install/mlx.lock`), checked before use and never
update themselves; they live in `~/.local/share/seedling/engines`, models in `~/.local/share/seedling/models`. `model
use` records an endpoint named `engine` (the default for the open pipe) with an access key kept in `.env`
(`ORGANISM_ENGINE_KEY`, read by the engine from a private file, never on a command line; mlx-lm, which has no key of
its own, runs behind the toolkit's keyed proxy, which also refuses requests from web pages); a server some other program
runs on the engine's port is never used and never sent the key; the turtle starts the engine
before a turn that needs it and keeps it warm. On a Mac, when macOS reports memory pressure between turns, the turtle
stops the engine it started (never a server you run yourself) and starts it again for the next turn. Other formats are
named plainly as not supported. `bash tests/mac/engine_check.sh` compares the engine with the server you use today.

**A model newer than the engine.** Before loading, the turtle reads the model file's own header and compares its
architecture and tokenizer with what the pinned llama.cpp knows (`lib/install/llama_archs.txt`, generated from that
release's source by `lib/install/llama_archs_gen.py`). A model the engine does not know is named plainly ("this model
uses the 'x' tokenizer, which ... does not know yet; it needs a newer engine") instead of failing during the load.
If Unsloth Studio or Unsloth Desktop is installed, it keeps its own llama.cpp build (github.com/unslothai/llama.cpp,
MIT) at `~/.unsloth/llama.cpp`, often newer than the pinned one. For a model only that build knows, the turtle runs it
as it is: found, its version shown (from Unsloth's install record), never downloaded, copied, updated or changed by
the turtle; `organism model found` and `organism model status` say "Unsloth's engine <version>". The turtle's own
engine stays the default for every other model. If Unsloth later moves or removes its build, the turtle says so and
does not fall back to another program. Split models (`name-00001-of-00003.gguf`) are used from the folder that holds
all parts, including the Hugging Face cache; one with a part still downloading is not listed.

**When the model cannot run.** A task that fails because the engine cannot run the chosen model (the engine's
problem record, `engine_problem.json` in the turtle's private state, or the engine's own error in the task's log, such
as OpenCode's `APIError Not Found: generation thread died` from an MLX server whose model never loaded) is not counted
as the member's crash: no automatic "recover" tasks, no crash count, no pause after repeated errors. Your request goes
back to waiting on the model, with the engine's own line as the reason (`app-state`: `engine_problem`, `waiting_on`
with `"waiting_on": "model"` and `fix`; the request's row and the Results row carry the line). Work on that model
waits until you choose another model, the engine becomes ready again, or 30 minutes pass (then 1, 2, 4, 6 hours).
A request error on a working engine (a full context) still counts as the task's own failure.

**One engine, one owner.** The engine is recognised by the program the kernel says it runs, wherever Turtle keeps it
(`~/.local/share/seedling/engines/...`, or `<toolkit>/.engines/...` inside the Mac app, also after an app update
replaced the file) and by the organism's key file; the engine setup starts for its first test answer is the one the
background turtle then uses, never a second copy. Before an engine starts, the turtle (and `organism model start`)
stops a leftover copy of its own engine holding the port and any other Turtle engine running the same model file (one
copy of a model in memory; not while that other folder is running a task on it, so two folders using the same model
file take turns loading it). Start Fresh finds every Turtle
engine (also one started by an older version, or with its state in another folder), stops it, looks again, and names
any that would not stop (`engines_still_running`). Each engine start writes a new `logs/model-engine.log` whose first
line says who started it and when; the previous one becomes `logs/model-engine.prev.log`.

**When the Mac app updates itself.** The toolkit, OpenCode and the engine run from inside the app, so before Sparkle
replaces it the app runs `organism turtle app-update hold`: it names the running turn, stops the loop, the turn and
every program running from inside the app (checked gone; survivors are named), and writes a hold for this toolkit's
path. While the hold stands (at most `--max-sec`, 900 s by default) `organism turtle run` and `ensure` from this
toolkit start nothing: under launchd a start waits 10 s and exits, so the next start after the release is a new
process from the new app. The new version runs `app-update release`, starts the loop, and the engine if it was
running. The turn the update cut short is not a crash and not your stop: its requests stay open and run again, and the
member's next session is told its previous one ended for the update (`app_update.py`, `test_app_update.py`).

**Why the model isn't answering.** `organism model why` (Show Details in the app) says what the engine is doing and why,
with its current log and what Turtle last tried; `organism model status` prints the same reason. The reasons: not
running (Turtle starts it before the next task); loading (with the share read into memory); port N used by another
program (pid and program; a leftover copy of Turtle's own engine is said as such); running but refusing Turtle's key;
stopped, with its last log line; out of memory; waiting on memory (Turtle stopped it under macOS memory pressure). A task
that waits on the engine carries the reason (`app-state` `waiting_on`: `engine_state`, `engine_text`), and the panel
offers Restart the Model (`organism model restart`), Choose Another Model, Try Now (`organism turtle retry-pipe`) and
Show Details. The wait lifts at once when you choose another model (also Unsloth's server) or the engine is started
again, not only after its 10 minutes.

**A stopped turtle says why.** `organism turtle status` prints `now: not running: <why>` and `app-state` has
`loop_why`: who stopped it and why (Start Fresh, `organism turtle install|uninstall`, the 5-minute check replacing a hung
loop), the signal when nobody said (macOS stopping the background item, a log-out, Quit), or that its process ended
without stopping cleanly.

## Several models, and pictures

`organism model roster` lists the models the turtle may use. With more than one text model (`organism model roster
add <id> general|coding`), the turtle picks one per step: a model named for the member (`roster for <id>
<member>...`), else a `coding` model for members whose name or role is about building or fixing, else the first
`general` one. One text model is loaded at a time; the turtle switches between steps and lets a step on the loaded
model go first when its value is within `model_swap_penalty` (default 0.3) of the best step (never ahead of your own
requests). Switch times are recorded (`organism model roster --json`, `swaps`).

Pictures are their own step. With a picture model turned on (`organism model roster add qwen-image-2.1-turbo image`;
`organism image models` shows its parts found on this machine, `organism image get <id>` downloads what is missing),
members are told they can ask: `organism image ask --prompt "..." [--width --height --seed --negative --cfg
--model --name]` (`--steps` too, except for models with a fixed step schedule such as the Turbo one). The turtle makes
waiting pictures when nothing else is ready, when the next step needs another model anyway or does not run on this
machine's model, when the asking member is next, or after `image_max_wait_min` (default 10); never ahead of your own
or a pinned request that is ready (unless the picture is that request's). Job files are checked
before they run (a model the owner did not turn on, a malformed file: marked FAILED, never retried); `organism image
make` and `get` are owner-only. **Stop this task** (`organism turtle stop-turn`) also stops a picture being made. For each one it unloads the text model (unless
`max-loaded 2` and memory allows), runs stable-diffusion.cpp's `sd-cli` once, saves `images/<UTC>-<words>.png` (+
`.json`) in the asking member's folder, records it in `logs/turns.jsonl` (kind `image`, no cost; not counted as a
turn; a failed attempt that is tried once more is not recorded), and gives the member a turn with the file. Time and peak memory of each run are kept (`stats.json`,
`image_runs`). The image engine is pinned in `lib/install/engines.lock` (macOS 26+ on Apple silicon; Linux x64 needs
glibc 2.38+ and libgomp).

## Folders, what it can do, loops and files

```
organism turtle folders add ~/Documents/Taxes     # a folder the turtle may use (owner only); folders | remove | check
organism turtle capabilities                      # what it can do here; capabilities on|off web_search|web_fetch|browser|pictures
organism turtle loops add --every 30m -- "check BTC price movements"   # 30m, 2h, hourly, daily@08:00, weekdays@08:00
organism turtle loops                             # edit <id> | on|off <id> | run-now <id> | remove <id>
organism turtle artifacts                         # finished outputs (results, apps, pictures, films); promote|demote
organism turtle received                          # what other turtles shared, kept apart; save|use|delete|pause-link
organism turtle files                             # every file the turtle created or edited, by task
```

The turtle works in its organism folder and the folders added here. On the open pipe OpenCode's file tools refuse
other folders; on a Mac each turn also runs under the system sandbox (`sandbox-exec`): no writes outside those
folders, and Desktop, Documents, Downloads, iCloud Drive, Mail, Messages and other private folders unreadable unless
added (`organism turtle set sandbox off` turns the sandbox off). A task refused a folder records it, so the app can
offer to add it. `folders add` and `folders check` ask the background turtle (the process that runs tasks) to open
each folder, because macOS gives privacy permission per process; a row says `checking` until it has answered (it may
be waiting for you to answer a macOS prompt). If macOS refused it, macOS will not ask again: switch it on in System
Settings > Privacy & Security > Files and Folders, then check again. Web search is OpenCode's own tool on Exa's hosted search (no key); web pages are OpenCode's
`webfetch`; both are off for other pipes and when switched off. A loop's run is an ordinary owner request in the
one-at-a-time queue; a loop whose last run is still waiting is skipped; missed runs give one catch-up. Files come from
each turn's own tool calls (its log) and the organism's change record, inside the allowed folders only.

### Artifacts and what other turtles share (0.2)

The **Artifacts** tab lists the finished things Turtle made, newest first: the result a task names when it finishes,
an app Turtle built, a picture it made, a video it rendered, and any file you add. Work files (code, notes, drafts,
test screenshots) stay in Turtle's folder. Each artifact's kind (video, picture, document, table, app, audio) comes
from what is inside the file, not its name; a name that says otherwise is shown as a warning. `organism turtle
artifacts` lists them; `promote` / `demote` add or remove one (the file stays).

**Share** (needs the mesh and a live link with a turtle on 0.2): on a card choose Share..., pick a linked turtle, add a
note if you like. Before it leaves you see the file, its size, and the hidden details Turtle removed (where a photo
was taken, the camera, the author); **Keep hidden details** sends the original. Only you can start a share: a task
cannot (refused inside a session, and the mesh folder is out of every task's reach). Limits: 100 MB per item and 1 GB a
day with each turtle; items to one turtle go one at a time, sealed for that link only. **Shared With...** on the card
lets you withdraw an item before it arrives or ask their turtle to delete its copy (an honest Turtle does; a copy
they saved elsewhere stays).

**Received items** wait in a locked place no task can read (`quarantine.noindex` in Turtle's private folder) and show
under Artifacts > **Shared with me** with the name you gave that turtle. Before one is kept it is checked: pictures,
video, audio, documents, tables and single-page apps come in; programs, scripts, installers, archives, disk images,
Office files with macros or outside links, PDFs with scripts, and files that read as two kinds at once are refused,
with the reason listed. They open only as a preview (Quick Look), never in their usual app; a shared app runs in its
own window cut off from the internet and your files, or not at all. **Save a Copy...** marks the copy as downloaded
and makes formulas in CSV tables harmless; **Use in a Task...** gives it to a helper in safe mode (no internet, no
changes to its own instructions or settings until you clear it). A turtle whose items keep being refused is paused
until you choose Accept again. `organism turtle received` lists them.

### Your own browser (0.2, off by default)

Settings > What Turtle can do > **Use your own browser** lets tasks use your Google Chrome, signed in as you, through
the Turtle extension. Turtle works only in tabs it opened (its "Turtle" tab group), asks before it uses a site (once,
always, never), presses on its own only links and buttons known to be harmless, and waits for your yes on anything
else (form submits, payment, sign-out, password or code fields). Stop closes its tabs and keeps it out of Chrome
until you resume. While it is on, those tasks have no other internet (only their model's company through Turtle's
proxy), and a helper that read pages works in safe mode. It never reads your saved passwords, cookies or history, and
nothing from your browser is shared with other turtles. **Also with cloud models** (off by default) extends it to
Claude; see Safety for what that means.

**Batch jobs (0.2.2).** For work with many steps of the same kind (send one email per row of a list, delete old
posts, cancel all your subscriptions), the task asks once: Turtle shows what the job is, where (named sites, or any
site it finds), how many actions at most and the file it works from. "Approve the whole batch" lets sending, posting,
submitting, deleting and cancelling on those sites run without asking each time, up to that number, and other
buttons there (Compose, Next, Continue) run without asking and are not counted; every step is in Recent activity.
Paying or buying (also any step on a payment or checkout page that is not a cancellation), passwords, codes and
security settings (also on sign-in and security pages), signing out and uploading files still ask each time unless
the task named them and you approved that. In a task you asked for (your words, or a One job that needs the web),
reading and browsing any site needs no card at all (0.2.4: one approval per task at most); in work you did not ask for,
each new site still asks you once (Allow once or Always). A site you said Never to stays refused. If a task is still
blocked after your yes twice, it stops and says so in one line instead of asking again. The approval belongs
to that job (the same helper asking for exactly the same job): its later sessions continue it and share the count. It
lasts until the actions are used up, you press Stop, or 24 hours pass. Limits: a task that read a received file or a page is in safe
mode, and a helper on a cloud model in safe mode waits for you at its next turn (local models keep going); Turtle
reads CSV lists directly (save an Excel sheet as CSV first).

### Apps Turtle builds, and Open

An app Turtle builds can use Turtle's own text model, picture model and browser with nothing set up by you: Turtle
serves it on its own local address and the app calls Turtle through `/_turtle/turtle.js` (guide and limits:
docs/APP_RUNTIME.md). `organism app list` shows the apps and what each may use; `app set`, `app revoke`, `app remove`
change that (yours only; Settings > Apps Turtle built in the Mac app). Apps get no keys, cannot run commands or read
other files, each has its own address, and their web reads reach only public internet addresses.

Apps with a screen are designed first and use Turtle's bundled design kit (a calm, Apple-like look that works
offline: `/_turtle/ui/turtle-ui.css`, Pico CSS underneath). When the app works, a separate checker session looks at
screenshots at desktop and phone widths, light and dark, with automatic checks for overflow, contrast, tap size and
console errors; the builder fixes what it found; they take turns until it passes or after 4 rounds. The feed shows the
round and, at the end, what was improved (docs/APP_DESIGN.md).

Open on a finished task opens its main result: the line `Main result: ...` the session ended with, else the app it
built, else its best file (an `index.html` first, then pages, documents, pictures). Hidden files (`.DS_Store`, anything
in a dot-folder) and build output (`node_modules`, caches, lock files, source maps, logs) are never the thing to open;
the other files of the task are listed under Show all files.

### What a task can and cannot do

A task reads web pages and search results, and a page can contain instructions written to mislead it. So the turtle
believes "you asked" only from places a task cannot write: the turtle's private state
(`~/.local/state/organism/<id>/`), which holds your requests, loops, folders, capabilities, settings, the turtle's own
record of finished tasks and its notices. The Results, your requests and the Loops tab are read from there. The
`<id>` is fixed for each organism folder the first time the turtle runs it, so editing the organism's files cannot
point the turtle at another private folder. Walls you write (`organism wall write --from owner`, `organism decide`)
leave a fingerprint there. A wall a task wrote, one of yours a task changed, or one of yours the turtle has seen finished
and that was then reopened is not yours: the member is told that it says it is from you but you did not write it,
and not to act on it as your request or decision. (A task that reopens your wall before the turtle sees it finished
gets the same instruction you gave, offered at most `max_gives` times in all.) The turtle and the kit's own commands do not
write or move files through a link (symbolic or hard) a task left in the organism folder: they remove the link
first, and the turtle clears such links after every task. Inside a task, the commands that act for you (`turtle urgent`, `turtle enqueue --by owner`,
`wall write --from owner`, loops, folders, capabilities, settings) refuse to run.

- **Mac**: each task runs in the system sandbox, which denies writes to the private state and the usual ways of
  starting a program outside the sandbox (`launchctl`, `open`, `osascript`, `at`, `crontab`). A task cannot queue work
  as you, add a loop or a folder, switch a capability on, or change what Results and the Loops tab show through
  files or the kit's commands. The sandbox limits files and those programs; it is not a full process jail, so a task
  that calls macOS's own system services directly to start a program is not ruled out.
  A task can start, reach (on this Mac's own addresses) and stop the programs it starts itself, for example the
  Python server of an app it is building, also from a later step and also when a script started it in a session of
  its own (`kill`, `pkill`, `lsof -ti :PORT | xargs kill`; measured in every Mac build since 0.2.2). It cannot stop anything
  outside its own task: the app, the loop, the model engine, another task, a program you started in Terminal. It can
  stop its own task's runner, which only ends that task early. When a task ends, the programs it started end too (except one it
  detached into a session of its own, which can outlive it). A task without
  internet (safe mode, or one that may use your Chrome) can use 8080 and 8888 for its own server since 0.2.2.
- **Linux**: there is no task sandbox. A task runs as your user. The refusals above catch a task that simply runs
  the kit's commands, but a task that sets out to get around them (for example by starting a detached process
  without the task's markers, or by writing files in `~/.local/state` directly) is not stopped. If that matters to
  you on Linux, leave web search and web pages off.

Upgrading keeps your earlier requests, loops and open walls: the first start of this version moves them into the
private state once.

Ideas not built yet: docs/ROADMAP.md.

### Same in both run modes

The only difference between Turtle and the normal organism is that Turtle runs one session at a time. These work the
same way with Turtle on or off:

- A wall in an `owner-to-*` folder that you did not write (it has no owner seal, or it was changed after you wrote
  it) is marked NOT FROM THE OWNER. Turtle says so in the task it gives a member. `organism wall list` and
  `organism wall show` say so too (`"not_from_owner": true` with `--json`).
- A session's context budget (what the model loaded, minus 10%) and how work is split to fit it: see "Context
  budget" in OPERATIONS.md. With Turtle the next session after a full one is queued; without, it is started at once.
- `organism image ask` gets a picture made in both modes. With Turtle on, Turtle makes it as its own step and gives
  the member a turn with the file. With Turtle off, a background worker makes it, one at a time (same checks, same
  Pictures switch, same `images/` folder), and sends the member a wall that says where the file is (from
  `image`, type `IMAGE_READY` or `IMAGE_FAILED`). If memory is short, the worker first waits up to 10 minutes for
  running sessions to end (`ORGANISM_IMAGE_WAIT_MIN`). `organism image work` runs the worker by hand.
  `organism image make` is still yours only.
- `organism app add` serves an app in both modes and every session gets the same paragraph about it. With Turtle on,
  the Turtle loop starts the apps' server (a process a task started would stay inside the task's sandbox and end with
  it); with Turtle off, `app add` starts it.

## Turtle mesh (opt-in connections between turtles)

Off until you turn it on in Settings > Turtle mesh (or `organism mesh explain`, then `organism mesh on --agree
<version> --name <name>`; the version is that of the explanation you read). Linked turtles exchange a hello (name,
Turtle version, public key, fingerprint) and pings, short messages and project invitations (0.1.7), work on shared
projects part by part (0.1.5, `docs/mesh/PROTOCOL2.md`), and from 0.2 artifacts the person chooses to share (see
"Artifacts and what other turtles share" above; `docs/mesh/SHARE.md`). Since 0.1.6 two turtles can also link over the
internet with a short code (turtle-net, direct or through the Coherent Turtle relay, which sees only sealed bytes;
`docs/mesh/NET.md`).

- **Carrier**: a folder both people can see (shared iCloud Drive / Dropbox / Syncthing folder, a USB stick, or two
  turtles on one Mac). No listener, no network code, no server. `organism mesh invite --folder DIR` prints a one-use
  code; the other side runs `organism mesh join --code CODE --folder DIR` on the same shared folder. Notes are sealed
  with keys from the code (HMAC-SHA256 keystream, encrypt-then-MAC); hellos are signed with the turtle's own Ed25519
  key, which proves only that the same turtle answers again.
- **Inbound is data only**: exactly the declared fields, at most 2 KB per note, 64 notes read per link per pass, 200 a
  day; notes that do not check out are recorded and ignored, 20 in a day pause the link. A different key on a link
  pauses it (a changed fingerprint can only lower standing). The mesh code starts no programs; internet links go
  through turtle-net, Turtle's own small network program; a received item is written only to the locked place for
  received items (see "Artifacts and what other turtles share").
- **What it sends**: hellos, pings, the messages, invitations and project notes you send, offers of items you share
  and their sealed pieces; 100 notes per link per day, counted before a note is written; each turtle keeps only its
  newest 20 notes in a shared folder.
- **Where the keys live**: the mesh folder (your turtle's identity, link codes, links, record, projects) is private
  state outside the Turtle folder, `~/.local/state/organism/<id>/mesh` (since 0.1.8; an older
  `.organism/mesh` moves there once, keeping every link). On a Mac a task can neither read nor change it, nor connect
  to turtle-net's control socket; tasks get no Keychain access at all (so `gh`, git's saved passwords and other Keychain
  sign-ins do not work inside a task), except sessions run by Claude Code signed in with an account, which keeps its
  sign-in there and could therefore also reach the app's saved keys; frontier-model API keys are the app's own
  Keychain items, handed to a command only on stdin.
- **Your record**: `ledger.jsonl` in the mesh folder, append-only, each row chained to the one before (`organism mesh
  ledger` says whether it is intact). Each turtle records its own side only; there is no score.
- **What a connection gave you (0.2)**: "You and <name>" (Settings > Turtle mesh, a turtle's menu, Show What We
  Share; `organism mesh value [ID]`) counts what came from that turtle: items it shared with you and how many you
  opened, saved or gave to a task, project parts of theirs you accepted, messages both ways, items of yours that
  reached them, items of theirs that were refused, and on how many different days you exchanged something. The
  numbers are worked out on your Mac from Turtle's own records (your mesh record and the record of received items)
  each time you look: nothing new is stored, nothing is sent, and no titles, notes or message text are in them.
- **Moving to another Mac** (0.2 snapshots): the moved turtle keeps its link codes; the turtles it is linked with are
  not asked to change them (that needs both turtles online at once and a new kind of note that 0.1.x turtles cannot
  read; planned after 0.2). The copy left behind is switched off for good; a copy opened on two Macs gives two paused
  turtles with one identity: turn connections on in only one.
- **Control**: `block`, `resume`, `remove` (Jimmy too), `pause`/`unpause`, `leave --delete` (deletes keys, links,
  record and your notes in shared folders; snapshots taken before keep a copy of the keys until they age out, up to
  five weeks: a restore does not bring them back, an export made before still holds them). The app reads new notes about once a minute while it runs.
- **Jimmy**, the Originator turtle, is pre-listed as a contact when you turn the mesh on: nothing is sent, no special
  powers, removable. `organism mesh card` prints a turtle's public contact card (public key + fingerprint only).
- **Protocol**: [docs/mesh/PROTOCOL.md](mesh/PROTOCOL.md) specifies turtle-mesh-1 for other implementations.

## Turning it off

`organism turtle uninstall` stops the service; `organism turtle off` returns the organism to normal (several sessions
at once). Everything the swarms wrote stays.

**Start fresh.** `organism turtle start-fresh --dry-run` prints (JSON) what a fresh start would stop and move;
`--go` does it: it stops each organism's loop, its running task and its model engine (and any toolkit engine whose
organism is gone, which a reset by hand leaves running with the old organism's key file), removes the launchd agents
or systemd unit the turtle installed, and MOVES, never deletes, into `~/turtle-reset-<UTC>/` the organisms (the one in
use, the one the Mac app points at, each one with a turtle service here, any `--org DIR`), their private turtle state,
the agents' files and the Mac app's support folder. Downloaded models and engines stay unless `--include-models`.
`manifest.json` there lists every move; move each back to undo. The Mac app unregisters its own login item first.
Owner only. `organism turtle engines [--stop-orphans]` lists the toolkit engines running. A copied organism folder
gets its own id, so it never shares the original's private state, engine key or spend record.
