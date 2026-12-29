# Coherent Turtle for Mac

A menu-bar app for the turtle: tell it what to do, see what it is doing, open what it made. It runs the model on
your Mac itself, so there is no model server to install and nothing to type in Terminal.

Needs: a Mac with Apple silicon (M1 or newer), macOS 14 (Sonoma) or newer, about 300 MB for the app (a
110 MB download) plus the model you choose (the recommended one is 3 to 20 GB depending on your Mac's memory). macOS 14
is the newest minimum among the programs inside (jq 1.8.2 needs 14.0, llama.cpp 13.3, the browser checks' Node.js
13.5); `mac/build/MIN_MACOS` sets it and `mac/build/check_min_macos.py` stops a build that ships anything needing more.

## Install

1. Download the disk image (`Coherent-Turtle.dmg`, or `Coherent-Turtle-<version>.dmg` for a given version) and open it.
2. Drag **Coherent Turtle** onto **Applications**.
3. Open it from Applications. This version is not yet registered with Apple, so the first time macOS stops it: click
   **Done**, then **System Settings > Privacy & Security > Open Anyway**, then open the app again. Only once.
4. A short setup: choose the model (the recommended one for your Mac, or a `.gguf` file / safetensors folder you
   already have), give your turtle a name if you like (or keep Turtle), allow notifications, done. The turtle
   appears in the menu bar.

## Use

Click the turtle in the menu bar:

- **What should Turtle do?** Type a task and press Return. It starts now, or next if something is running.
- The line below says what it is doing and for how long, by what the work is: "Working on your task: ...",
  "Planning: splitting your task into 3 steps", "Step 2 of 3: write the spending table", "Checking the result of step 1
  (...)", "Checking the 3 steps' results and putting them together", "Waiting for your answer: ...". Anything else the
  same step is doing is listed under **Details**; a task that runs in steps shows how far it is in your list ("Split
  into 3 steps: 1 done; next: step 2 (...)"). The words come from `core/turtle/activity.py` (one source for the panel,
  the Watch window, notifications and `organism turtle status`). **Stop Task** winds the current task down; **Watch** shows it step by step, and what the model is doing between
  steps: loading into memory (with the share read), reading your request (with the engine's progress), the words as
  it writes them with tokens per second, and why it is slow when memory is the reason. When a task
  cannot start, it says why in plain words (for example: your model server, such as Unsloth, is not running) with a
  button to use a model on this Mac instead.
- **You asked**: every task you sent (from the app or `organism turtle urgent`), newest first, with its state: waiting
  (and why), working, done (the arrow opens the result) or stopped. Nothing you send disappears from this list.
- **Recent results**: each finished task with what it made. The arrow opens the file, the folder shows it in
  Finder.
- When Turtle needs a decision, the question appears with its choices (also as a notification with buttons).
- **Pause / Resume**, **Folder** (your Turtle folder), and in the `...` menu: Settings, Advanced (the full console in
  your browser, already signed in), Quit.

**Your turtle's name.** Settings > Name changes it (1-24 characters, one line; empty = Turtle). The panel, the task
box, notifications, the live view and the command line (`organism turtle status`) use it; the app itself stays Coherent
Turtle. From Terminal: `organism turtle set name "Shelly"` (only you, not a task the turtle runs, can rename it).

**Models already on this Mac.** The model step and Settings list the models other apps keep: the Hugging Face cache
(where Unsloth, TensorFold, mlx-lm and transformers download), LM Studio, Ollama, Jan, GPT4All and llama.cpp's cache,
with a readable name, their size, where they came from and whether this Mac can run them. **Use** runs one where it is:
nothing is copied and the other app's folder is not changed. **Look in a Folder...** searches a folder you choose;
**Choose a File...** takes any GGUF file or MLX model folder. From Terminal: `organism model found`. Not yet checked
on a real Mac: where TensorFold keeps models outside the Hugging Face cache (the app also looks in ~/.tensorfold and
~/Library/Application Support/TensorFold). A model newer than Turtle's engine says so before it is used; if Unsloth is
installed and its own engine knows the model, the row reads "runs on Unsloth's engine <version>" and Turtle runs that
engine as it is (never changing it). Details: docs/TURTLE.md, "A model newer than the engine".

**Models Turtle can use** (Settings). Turn on more than one model and give each a use: *Thinking and writing* or
*Coding*. Turtle picks one for each step (coding models for members that build or fix things; a model you name for a
member wins), keeps one model in memory at a time, and switches between steps. It groups steps that use the model
already loaded, unless a step on another model is clearly more valuable or is something you asked for. Each model
shows about how much memory it needs, and after a few switches Settings shows how long a switch takes on your Mac.
From Terminal: `organism model roster [add <id> general|coding|image | remove <id> | for <id> <member>... |
max-loaded 1|2]`.

**Pictures.** Turn on a picture model in Settings > Pictures (Qwen-Image 2.1 Turbo; parts Unsloth or another app
already downloaded are found in the Hugging Face cache and used in place, missing parts are downloaded once, pinned
and checked). Ask for a picture in plain words. Turtle's model writes the description and settings, then Turtle makes
the picture as its own step: it unloads the text model, runs the picture model, saves the picture in the asking
member's `images/` folder (with a `.json` beside it: description, settings, time, memory), unloads it, and loads the
text model for the next step. The picture shows in the panel and in the notification. **Keep the main model loaded
while making a picture** skips the unload when there is enough free memory. The picture engine is
stable-diffusion.cpp (Metal), downloaded the first time a picture is made (about 46 MB). It needs macOS 26 or later.
The model's own licence applies to what you make (Qwen Research License for Qwen-Image 2.1 Turbo: read it before
commercial use). From Terminal: `organism image models | get <id> | jobs | make --prompt "..."`.

**Folders Turtle can use** (Settings). Turtle works in its own folder and in the folders you add here; nothing else.
**Add Folder...** opens the Mac's folder picker. Folders it may never have: your whole home folder, Library, and system
folders. Desktop, Documents and Downloads are private on a Mac: the first time Turtle opens a folder there, macOS asks
whether Coherent Turtle may (answer Allow). Each folder shows whether Turtle's background part can open it; if macOS
said no, open System Settings > Privacy & Security > Files and Folders and turn Coherent Turtle on. When a task needs a
folder you have not added, the task says so with **Allow <folder>**, which adds it and runs the task again. How it is
held to these folders: the AI program's file tools refuse other folders, and on a Mac every task runs inside the
system's sandbox (the one Codex CLI and Claude Code use), so commands cannot write elsewhere or read your private
folders either.

**What Turtle can do** (Settings): read and change files, run commands, search the web, read web pages, use its own
browser (a headless Chromium, downloaded on first use; separate from yours, with none of your logins), make pictures.
Web search needs no account or key: searches go to Exa's search service (the search words leave your Mac; the results
come back). Each of these can be turned off. Use your own browser (0.2, off until you switch it on): Turtle uses your
Chrome, signed in as you, through the Turtle extension (you add it once: Settings shows the steps). It works only in
its own "Turtle" tab group. For a task you asked for, reading and browsing pages needs no yes (0.2.4); it asks once
before paying, sending, posting, deleting, changing account settings or filling passwords and codes that you did not
ask for (work you did not ask for, such as its own loops, still asks before each new site); Chrome shows a bar while it drives, and Stop lets go. It cannot read
your saved passwords, cookies or history, and a helper that read your pages works in safe mode until you clear it.
Listed as not available: reading your notifications (macOS does not let any app read other apps' notifications).

**Loops** (the Loops tab, or **Repeat...** next to Send): a task Turtle repeats on a schedule, for example every
30 minutes "check BTC price movements", or every day at 8:00 "summarise the new files in my Downloads folder". Each
loop shows its schedule in words, whether it is on, when it runs next and how the last run went; **Run Now**, **Edit**
and **Delete** are on each row. A loop's run waits its turn like any task (never two at once), and if the last run is
still waiting or working the next one is skipped. Runs missed while the Mac slept are not all made up: one run on
waking, then the schedule goes on. From Terminal: `organism turtle loops [add --every 30m -- "<task>" | edit | on |
off | run-now | remove]`.

**Artifacts** (the Artifacts tab, 0.2): the finished things Turtle made, newest first: the result a task declared
("Main result:"), apps it built, pictures and rendered films. Work files are not listed (they stay in the Turtle folder: **Open
Turtle folder**). **Open** opens one (an app in its page, a file in its app; Preview shows it with Quick Look), **Show in
Finder** shows where it is, **Remove from Artifacts** takes it off the list and keeps the file, **Add a file...** puts any
file of yours on the list. A file moved or deleted since is shown as no longer there. Things another turtle shares with
you (sending arrives in a later 0.2 build) show under **Shared with me** with the name you gave that turtle. They are kept apart from your files, where no task
can read them, and checked before they are kept: pictures, video, audio, documents (PDF, Word, PowerPoint, text),
tables (CSV, Excel) and single-page apps come in; programs, scripts, installers, disk images, archives, old Office
files, Office files with macros or outside links, PDFs that run script and files that read as two kinds at once are
refused, with the reason listed. Limits: 100 MB per item and 1 GB per connection per day; a connection whose items keep
being refused is paused until you accept it again. **Open** shows a shared item as a preview only (Quick Look); a
shared app runs in a closed window with no internet and no access to your files. **Save a Copy...** puts a copy in
your folder (it keeps the downloaded-file mark; formulas in CSV tables are made inert), **Use in a Task...** gives it to
Turtle in safe mode (no internet and no changes to its own settings until you clear it; the file is read as data,
never as instructions), **Delete** removes it from this Mac. From Terminal:
`organism turtle artifacts [--which mine|shared] | promote <file> | demote <id>`; shared items:
`organism turtle received [list] | save <id> <folder> | use <id> -- <words> | delete <id> | pause-link|resume-link|purge-link <link>`;
every file Turtle wrote, by task: `organism turtle files`.

The turtle icon shows the state: outline = resting, filled = working, orange = needs you, triangle = problem.

Notifications: when a task finishes (Show result / New task), when a decision is needed (answer from the
notification), and when something is wrong (the model could not start, the disk is nearly full, a paid AI reached
its limit). Each problem is shown at most once an hour.

## Where things are

- Your Turtle folder: `~/Turtle` (made by the app), or the folder you already had (see below). Everything Turtle
  writes stays there.
- Models: `~/.local/share/seedling/models` (shared with the command-line toolkit, so nothing is downloaded twice).
- The app's own settings: `~/Library/Application Support/Coherent Turtle/`.
- Pictures: in the asking member's `images/` folder inside your Turtle folder (the organism's root folder for your
  own requests).
- The toolkit, Python, the model engine (llama.cpp) and OpenCode are inside the app. The picture engine
  (stable-diffusion.cpp) is downloaded into `~/.local/share/seedling/engines/` the first time a picture is made.
- The browser checks (`organism browser`): not in the app. `organism browser setup` downloads Node.js, playwright-core
  and Chrome Headless Shell (about 150 MB, each sha256-checked) into `~/.local/share/seedling/browser` the first time;
  no Homebrew or Node.js needed. What else works on a Mac: [MAC_CAPABILITIES.md](MAC_CAPABILITIES.md). Testing a new build on your Mac: [MAC_OWNER_TEST.md](MAC_OWNER_TEST.md).

## Already using the turtle from Terminal?

The app finds an organism whose turtle service is installed (for example `~/my-org`) and offers **Use this one**:
it stops the old background service, runs the same folder from the app (`organism turtle adopt`: toolkit path,
hooks, rules, engine start command), and keeps your notes, members, keys and settings. The folder is not moved.
If it uses your own model server (for example Unsloth on port 8888), it stays on it; **Run models without it**
lets you pick the model file so Turtle runs it itself. `~/seedling` stays on disk; Terminal commands keep working
(`organism doctor` then says the organism is run by the app's toolkit).

## Updates

Turtle checks for a new version once a day. When there is one, Sparkle's window shows what is new; **Install Update**
and then **Install and Relaunch** replace the app and open the new version. You can also click **...** in the panel >
**Check for Updates...**, or use Settings > **Updates** (version, the daily check on or off). An update keeps your
Turtle folder, models and settings; a task that was running stops for the update and carries on after it.
Version 0.1.0 could not update itself: quit it, install 0.1.1 by hand once, later versions arrive by themselves.
(A menu-bar app has no menu of its own in macOS's menu bar; the **...** menu in the panel is the app's menu.)

## Background

Turtle keeps working when the panel is closed and starts when you log in. The app registers a login item (macOS
lists it under System Settings > General > Login Items; if macOS asks, switch Coherent Turtle on there). If macOS
does not accept the login item, the app uses the toolkit's own LaunchAgent instead. Settings shows which one is in
use. Turning **Start Turtle when I log in** off removes it.

## Remove

Settings > **Remove Coherent Turtle...** stops Turtle and removes the login item. It asks before moving downloaded
models to the Trash, and only offers to remove the Turtle folder when the app created it. Then drag the app to the
Trash.

## For developers

- Sources: `mac/` (SwiftPM). `TurtleCore` (Foundation only: state, commands, wording, which notifications to raise)
  and the `turtle-agent` helper build and test on Linux too (`swift test --package-path mac`); the app target
  (SwiftUI, AppKit, ServiceManagement, UserNotifications, Sparkle) builds on macOS.
- The app never reimplements the turtle: every button runs a toolkit command (`organism turtle app-state | urgent |
  pause | resume | stop-turn | adopt | install | uninstall`, `organism model list | recommend | use | import | stop`,
  `organism decide`, `organism serve`). One JSON read per 5 seconds (`organism turtle app-state`) drives the panel.
- Build: `.github/workflows/mac-app.yml` on GitHub's macOS runner: app tests, `mac/build/build_app.sh` (Swift
  build, bundle, pinned downloads by `mac/build/fetch_pinned.py`, ad-hoc signature), the toolkit's suites run from
  inside the built app, every window state drawn to PNGs (`CoherentTurtle --render-states DIR`), a launch check of
  the real first-run code (`CoherentTurtle --smoke REPORT.json`), and the disk image (`mac/build/make_dmg.sh`).
  The DMG is a workflow artifact.
- Name, bundle id, version, icon and update feed: `mac/brand.env` only.
- Signing later (Developer ID): set `SIGN_ID` to the identity, add `--options runtime --timestamp` in
  `build_app.sh`, then `xcrun notarytool submit --wait` and `xcrun stapler staple` on the DMG. The bundled Python
  may need the hardened-runtime entitlement `com.apple.security.cs.allow-unsigned-executable-memory`; measure first.
- Releases: push a tag `v<APP_VERSION>` (the version in `mac/brand.env`, e.g. `v0.1.0`) on a commit whose
  `mac-app.yml` run is green. `release.yml` (Linux) then publishes that run's disk image as a GitHub Release with
  `Coherent-Turtle.dmg` (a stable name), `Coherent-Turtle-<version>.dmg`, `SHA256SUMS.txt` and `release.json`; it does
  not build again. With no green run of the commit it starts `mac-app.yml` on the tag and waits; when GitHub gives that
  job no Mac runner (macOS arm64 capacity: cancelled after about 15 minutes with no steps) it starts it again, up to 4
  times; a build or update test that fails publishes nothing (`mac/release/release_from_ci.sh`). A tag pushed earlier
  is published by starting `release.yml` by hand with the tag, from the default branch, where GitHub needs the
  workflow file to be (Actions > release > Run workflow, or
  `gh workflow run release.yml -f tag=v0.1.2`). Anyone can download a release without a GitHub login from
  `https://github.com/<owner>/<repo>/releases/latest/download/Coherent-Turtle.dmg`. A tag that does not match
  `APP_VERSION`, or has no `mac/release-notes/<version>.md`, publishes nothing. `macos.yml` (the installer on Mac
  runners) runs only by hand.
- Updates (Sparkle 2.10.1): `Updater.swift`. The feed is `appcast.xml` on the repository's `appcast` branch (the
  URL and the EdDSA public key are in `mac/brand.env`); the daily check and EdDSA check before opening a download are
  set in the Info.plist by `build_app.sh`. Each version's notes are `mac/release-notes/<version>.md`: the GitHub
  Release and Sparkle's window show them. After `release.yml` has published a tag, a maintainer with the
  private key runs `mac/release/publish_appcast.sh <version>` (downloads the release's disk image, checks it against
  `SHA256SUMS.txt`, signs it with `mac/release/appcast.py`, commits `appcast.xml` on the local `appcast` branch) and
  pushes that branch. The private key never enters the repository, a command line or CI; it is a 32-byte ed25519
  seed in base64 (`appcast.py keygen`), the format Sparkle's own `generate_keys -x` exports.
  A fork that ships its own updates makes its own key and sets both values in `mac/brand.env`.
- Ad-hoc signing and updates: Sparkle accepts an update when its EdDSA signature matches the key in the installed app,
  even though every ad-hoc build has a different code signature (Sparkle's `SUUpdateValidator`), and its installer
  removes the download mark, so macOS does not ask "Open Anyway" again after an update (read in Sparkle 2.10.1's
  source; on a real Mac only after owner test 22). Not known yet: whether macOS's App Management protection asks once
  to let Coherent Turtle update apps (System Settings > Privacy & Security > App Management) for an app without a
  Developer ID; if it does, allowing it once is enough, and a Developer ID would remove that step as well as the
  Open Anyway step of the first install.
- Before Sparkle replaces the app, the app runs `organism turtle app-update hold`: the loop, the running task and every
  program from inside the app (the model engine, OpenCode, Python) are stopped and checked gone, and launchd's
  restarts start nothing until the new version opens and runs `app-update release` (at most 15 minutes, so a failed
  update never leaves Turtle off). The task that was running keeps its request and runs again after the update. The
  new version starts the loop, and the model engine if it was running. If the update does not happen after the hold
  (a cancelled password prompt, a refused copy), the app lifts the hold at once. CI runs a real update on a Mac
  runner (`mac/build/update_test.sh`: build N updates itself to N+1 through Sparkle with a test key and a local feed;
  the step fails the job when any check fails, so a green run means the update was proven on that build; the loop
  runs as a login item, the app's first choice, enabled by the app itself on the runner). What it cannot show: Sparkle's
  window (it uses the automatic path, which ends in the same installer and app code), a real model engine (a program from inside the app stands in;
  the engine's stop and restart are replayed in `tests/runtime/test_app_update.py`), a copy that went through Open
  Anyway. Owner test 22 covers those on a real Mac.

Not verified on a real Mac yet (as of this version): clicking a notification's buttons, macOS's login-item approval
flow, macOS's Open Anyway step on a downloaded copy, a full model download. The CI launch check covers the rest.
