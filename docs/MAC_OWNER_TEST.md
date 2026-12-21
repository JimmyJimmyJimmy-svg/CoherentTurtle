# Coherent Turtle for Mac: owner test list

Twenty-three numbered tests, about 3 to 4 hours in all, most of it waiting while Turtle works. Your Mac is the acceptance
test: GitHub's Mac runners cannot click notifications, open Login Items or run a model on a GPU.

For each test: do what it says under **Do**, compare with **Expect**, and if it is different send what **If it fails**
asks for (a screenshot is always welcome). Then go on to the next test; none depends on an earlier one passing,
except where it says so.

Before you start, write down your macOS version and memory (Apple menu > About This Mac).

Terminal commands below use `T` for Turtle's command. Paste this line once into each new Terminal window first:

```
T() { (cd ~/Turtle && "/Applications/Coherent Turtle.app/Contents/Resources/toolkit/bin/organism" "$@"); }
```

(If your Turtle folder is not `~/Turtle`, use the folder shown in Settings > Where things are.)

---

**1. Install over the earlier version** (5 min)
- Do: quit the old Turtle (`...` > Quit). Open the new disk image, drag **Coherent Turtle** onto **Applications**,
  choose **Replace**, open it from Applications (if macOS stops it: Privacy & Security > **Open Anyway**).
- Expect: no setup again; your tasks, results and settings are still there; the turtle is in the menu bar.
- If it fails: a screenshot of what you see, and the output of `T doctor`.

**2. Start Fresh** (5 min; nothing is deleted)
- Do: Settings > **Start Fresh...**, read the sheet, click **Start Fresh**.
- Expect: the sheet lists what moves and the backup folder `~/turtle-reset-<date>`; downloaded models stay unless you
  tick the box. After up to a minute, setup shows "Welcome"; Continue makes a new, empty `~/Turtle`. Activity
  Monitor shows no `llama-server` left from before; Login Items has no old Turtle agent.
- If it fails: screenshot of the sheet and of setup; `ls ~/turtle-reset-*`.

**3. Setup with progress** (10-20 min, mostly the model loading)
- Do: go through setup to the last step.
- Expect: a ticked list, never a bare spinner: Turtle folder ready; Loading the model into memory (with %); First test
  answer from the model; Starting Turtle in the background; Checking Turtle is running.
- If it fails: screenshot of the step it stopped on and `T turtle loading --json`.

**4. Model choice: Qwen4 IQ2_M from the Unsloth cache** (15 min)
- Do: Settings > Model > **Change...** (the model finder) > **Found on this Mac** at the bottom. Pick Unsloth's
  Qwen4-35B-A3B (IQ2_M GGUF) > **Use**. Send: *"Say hello and tell me which model you are."*
- Expect: listed once, with the size of both parts; it loads ("parts of the model are read from the disk, so it is
  slow"), and answers. In Terminal, `T context` prints "context budget ... (N the model holds, engine, minus 10%
  buffer)": N is the context your Mac actually loaded for this model.
- If it fails: screenshot of the task row and the Watch window, `T model status`, `T context`, and
  `tail -50 ~/Turtle/logs/model-engine.log`.

**4b. The model setup tested is the one the background Turtle uses** (15 min; replays the "model isn't answering"
bug of 2026-12-14)
- Do: with a model running from earlier, Settings > **Start Fresh...** (models kept), then setup with Qwen4 to the last
  step. Send *"Say hello."* In Terminal: `T model status` and `ps -axo pid,etime,rss,command | grep [l]lama-server`.
- Expect: the first test answer ticks, and the task is answered too. `T model status` says "answering" with one pid;
  `ps` shows one `llama-server` only (none from before Start Fresh). `T turtle status` says "loop running".
- Then: in Activity Monitor quit `llama-server` and send *"Say hello again."* Expect the panel to say why, e.g. "Your
  task is waiting: Turtle's AI model isn't answering: The model engine is not running ..." (or its last line), with
  **Restart the Model**, **Choose Another Model...**, **Try Now** and **Show Details** (the engine's state, its log of
  this start, what Turtle tried). Restart the Model: the task runs without the 10-minute wait. If Unsloth Studio runs
  a model, Settings > Models > **Use** it while a task waits: the task runs there at once.
- If it fails: screenshot of the panel, `T model why`, `T turtle status`, the `ps` line above, and
  `cat "$(ls -d ~/turtle-reset-* | tail -1)/manifest.json"`.

**5. Use My Unsloth Server** (5 min; needs Unsloth Studio running a model)
- Do: start a model in Unsloth Studio. Settings > Models: the running model is listed first ("running now in Unsloth
  Studio") > **Use**. Send: *"Say hello."*
- Expect: Turtle uses Unsloth's server (it does not start its own engine); the answer arrives. `T context` shows the
  context Unsloth's server loaded.
- If it fails: screenshot of the Models list and `T model status`.

**6. Watch: loading %, live words, tokens a second** (10 min)
- Do: right after switching models, send *"Write a 200-word story about a turtle."* and click **Watch** at once.
- Expect, in order: "Loading <model> into memory · n% · time" with "x of y GB read"; "Reading your request and its
  files · n%"; "Writing · n tokens a second", with the words appearing in a grey box. No orange "may be stuck"
  while words or reading progress keep coming.
- If it fails: screenshot of the Watch window at the moment it looked wrong, and `T turtle live --json`.

**7. A small task** (5 min)
- Do: send *"Make a text file called groceries.txt with five things for a pancake breakfast."*
- Expect: done in a few minutes; **Files** tab shows groceries.txt under the task; **Open** works.
- If it fails: screenshot of the task row (click it for the reason) and `T turtle turns`.

**8. Snake web game, end to end, tested in Chromium** (30-90 min)
- Do: send *"Build a modern Snake web game (plain HTML/CSS/JS, no build step) in a folder called snake, and test it
  in a real browser with organism browser: no script errors, arrow keys move the snake, eating food makes it longer
  and raises the score, hitting a wall ends the game, restart works, and it works at phone width with on-screen
  controls. Report to me with the browser report and screenshots."*
- Expect: the first thing Turtle says (in Watch) is a "Plan:" line with its reason: "Plan: one session - small
  enough to fit the budget" or "Plan: 3 parts -> members ..." (never "there are no members"). With members, you see
  them in the feed one after another. The first browser use downloads the browser once (~150 MB). The result lists the
  browser report and screenshots; `~/Turtle/snake/index.html` opens in Safari and plays. No answer is lost when it is
  long: a cut answer shows "Continuing: the answer reached the model's length limit" and goes on.
- If it fails: screenshot of the feed and the result; `T turtle turns`; zip `~/Turtle/snake` and
  `~/Turtle/logs` (no keys are in them).

**9. A task big enough to be split by context** (60-120 min)
- Do: send *"Build a small bakery website in a folder called bakery: home page, menu page from a menu.json file with
  20 items, an order form that checks its fields, an about page, a shared header and footer, and browser tests for
  every page at phone and desktop width. Report with screenshots."*
- Expect: root's first line is "Plan: N parts -> members ..." with the reason, parts sized to fit one session (it is
  told its context budget); members appear for the
  parts (`T status` lists them); each finishes and reports; root checks the whole. If a session fills its budget, the
  next session continues
  from its handoff (the request row shows "Continuing: the session used its context budget"); the request never ends as
  "Did not finish" for that reason. While a task runs, Watch shows "Context: x of y tokens (n%)".
- To force splitting on a big model (optional, then remove the line afterwards): `echo
  ORGANISM_CONTEXT_WINDOW=32768 >> ~/Turtle/.env`, send the task again with another folder name, then delete that line.
- If it fails: `T turtle turns`, `T status`, `T events --limit 300 > ~/turtle-events.txt` and send the file.

**10. Planning and new members visible** (during test 8 or 9)
- Do: while 8 or 9 runs, open the feed and `T status`.
- Expect: root's plan as a step in the feed; new members named after their part (at most 5 under one member);
  walls between them shown as steps ("Wrote a report to root ...").
- If it fails: screenshot of the feed and `T status`.

**11. Folder access and Allow** (10 min)
- Do: make a test folder in Documents with one text file. Settings > **Folders Turtle can use** > **Add Folder...**.
  Send: *"Read the text file in <test folder> and write a one-line summary next to it as summary.txt."*
- Expect: macOS asks once to allow Documents (Allow); the row says "Checking whether Turtle can open it..." then no
  warning; summary.txt appears.
- Then send *"List the files on my Desktop."* (Desktop not added). Expect: it says it needed Desktop, with
  **Allow Desktop** (do not click unless you want to).
- If it fails: screenshot of the folder row and of System Settings > Privacy & Security > Files and Folders.

**12. Web search** (5 min)
- Do: send *"Search the web for today's bitcoin price and tell me where you found it."* Then Settings > **What
  Turtle can do** > turn web search off, and send it again.
- Expect: first an answer with a source and no key asked; with search off it says it cannot search.
- If it fails: screenshot of the result and of What Turtle can do.

**13. A Loop** (40 min, mostly waiting)
- Do: **Loops** tab > **New Loop**: every 30 minutes, *"Write the current time and BTC price to btc.txt"*.
- Expect: the row shows "Every 30 minutes", next run, after a run "Last: done"; **Run Now** runs once more; switching
  it off stops it; **Delete** asks first.
- If it fails: screenshot of the Loops row (Show Details).

**14. Files tab** (5 min)
- Do: open **Files**.
- Expect: files from tests 7, 8 and 11 under their tasks; **Open** and **Show in Finder** work; Preview (Quick Look)
  in the separate "Turtle" window.
- If it fails: screenshot of the Files tab.

**15. A picture with Qwen-Image** (20-60 min)
- Do: Settings > **Pictures** > **Qwen-Image 2.1 Turbo** ("Found on this Mac", or **Get Model**) > switch on.
  Send: *"Make a poster picture for a bake sale: a red boat at dawn, film photo."*
- Expect: "Making the picture" with a bar; when done a thumbnail in the row and a notification; then
  `T turtle measured > ~/turtle-measured.txt`.
- If it fails: screenshot; `T image jobs`; send `~/turtle-measured.txt`.

**16. Notifications** (during the tests above)
- Expect: a finished task's notification has **Show result** and **New task**; ask *"Ask me which months the spending
  table should cover before you start."*: the notification has the choices as buttons; clicking one answers it.
- If it fails: screenshot of the notification and of the panel.

**17. Failure reason: Unsloth off** (5 min; after test 5)
- Do: with Turtle on your Unsloth server, quit Unsloth Studio, send *"Say hello."*
- Expect: within seconds "Your task is waiting for ..." with an orange **Waiting** pill and the reason in plain words,
  plus **Choose Another Model...** and **Start Unsloth Studio First** (Unsloth is installed but not serving; clicking
  it opens Unsloth Studio when it is in Applications and switches to it once it serves a model); no new "recover"
  tasks. Start Unsloth again: the task starts on its own.
- If it fails: screenshot of the panel and `T turtle turns`.

**18. Failure reason: unsupported model** (5 min)
- Do: pick a copy Turtle's engine cannot run (e.g. the MLX copy of Qwen4, if listed), send a task.
- Expect: "waiting because the AI model could not run" followed by the engine's own words; **Choose Another
  Model...**; choosing a working model starts the task.
- If it fails: screenshot and `tail -50 ~/Turtle/logs/model-engine.log`.

**19. Stopping a task** (5 min)
- Do: send a long task, then in Watch click **Stop Task**.
- Expect: it stops within a minute with "You stopped it."; the request can be sent again.
- If it fails: screenshot and `T turtle turns`.

**20. Install 0.1.1 over 0.1.0** (5 min; the one time an update is by hand: 0.1.0 has no updater)
- Do: leave a task running in 0.1.0 if you like, then quit 0.1.0 (**...** > **Quit**; the background Turtle keeps
  running), download Coherent Turtle 0.1.1, drag it to Applications, **Replace**, open it.
- Expect: no setup (your Turtle folder is kept); within a minute the panel shows Turtle as before; Settings >
  **Updates** shows "Version 0.1.1 (<build>)", **Check for updates every day** on, **Check for Updates...**. A task
  that was running carries on.
- If it fails: screenshot and `T turtle status`.

**21. Check for Updates** (2 min)
- Do: click **...** in the panel > **Check for Updates...**.
- Expect: Sparkle's window comes to the front and says Coherent Turtle 0.1.1 is the newest version (until a newer
  one is published).
- If it fails: screenshot; `log show --last 5m --predicate 'process == "CoherentTurtle"' | grep -i sparkle | tail -20`.

**22. A real update** (10 min; when a newer version is published)
- Do: with a task running, click **...** > **Check for Updates...** (or wait for the daily check), read the notes,
  click **Install Update**, then **Install and Relaunch**.
- Expect: the window shows the version and its notes; the app quits and opens again as the new version within about
  a minute, without "Open Anyway"; the panel shows Turtle working again; the task that was running carries on ("Your
  previous session ended before it finished" in Watch is expected); Settings > Updates shows the new version; your
  folder, models and settings are as before; `T turtle engines` lists one engine, not two.
- If it fails: screenshots of each window, and `T turtle app-update status`, `T turtle status`, `T turtle engines`.

**23. Send back**
- This list with each test marked pass / fail / skipped, your macOS version and memory, `~/turtle-measured.txt`,
  and the files the failed tests asked for.
