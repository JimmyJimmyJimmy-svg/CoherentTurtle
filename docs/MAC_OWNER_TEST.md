# Coherent Turtle for Mac: owner test sheet

About 45 minutes, most of it waiting for a picture. Tick each line; where something is not as described, write down
what you saw (a screenshot is best) and go on. Your Mac is the test: GitHub's Mac runners cannot click notifications,
open Login Items or run a model on a GPU.

Before you start: note your macOS version (Apple menu > About This Mac) and your memory (same window).

## 1. Install over the earlier version

1. Open the new disk image. Expected: a Finder window with the turtle app, an arrow, the Applications folder and
   "Read Me First".
2. Drag **Coherent Turtle** onto **Applications** and choose **Replace**. (If the old one is still running, quit it
   first from its menu: `...` > Quit.)
3. Open it from Applications. If macOS stops it, follow "Read Me First" (Privacy & Security > **Open Anyway**).
   - [ ] The steps in "Read Me First" match what your Mac shows (button names, where Open Anyway is).
4. Expected: no setup again. Your tasks, results and settings are still there, and the turtle is in the menu bar.
   - [ ] Nothing you had before is gone.
5. Optional: open the app straight from the disk image instead. Expected: "Move Turtle to Applications" with a
   **Move to Applications** button; it copies itself, opens the copy and closes.

## 1b. Start Fresh (only if you want a clean start; nothing is deleted)

1. Settings > **Start Fresh...** (or, on a first-run screen that says "Turtle is already set up", **Start Fresh...**
   next to **Keep This Folder**).
   - [ ] The sheet lists what moves (your Turtle folder, Turtle's records, background start-up files, this app's
     settings) and the backup folder `~/turtle-reset-<date>`. Downloaded models stay unless you tick **Also move
     downloaded models and engines**; ticking it adds them to the list.
   - [ ] **Also reset macOS permissions** says what it does (macOS asks again for folders such as Documents).
2. Click **Start Fresh**. Expected: after up to a minute, first-run setup shows "Welcome" with a line saying where
   everything was moved. Continue makes a new, empty `~/Turtle` (not the old one), with no old requests.
   - [ ] In Finder, `~/turtle-reset-<date>` holds the old folder; System Settings > General > Login Items no longer
     lists an old Turtle agent; Activity Monitor shows no `llama-server` or `mlx` process left from before.

## 2. Models found on your Mac

1. Click the turtle > `...` > **Settings**. Under **Models Turtle uses**:
   - [ ] **Found on this Mac** lists the models you already have (from Unsloth, LM Studio, Ollama, ...), with
     readable names ("Qwen3 8B", not a long file name), their size and where they came from. Hovering shows the full
     name. Models too big for this Mac say so.
   - [ ] More than three found: **Show All** shows the rest; no list scrolls inside the window.
   - [ ] Your Qwen4 (Unsloth's Qwen4-35B-A3B, two parts in the Hugging Face cache) is listed once with the size of
     both parts and can be used (Turtle's engine is now llama.cpp b13171, which knows it). If a model needs a newer
     engine than Turtle's and Unsloth's own engine knows it, its row says "runs on Unsloth's engine <version>".
   - [ ] **Show All** on the first-run model step: the step scrolls; the last model and the buttons under the list
     are reachable (nothing cut off).
   - [ ] Only chat models are listed (no MTP/draft or embedding files). A copy that cannot run here says why and, when
     another copy of the same model can, names it with **Use the GGUF copy instead**. A big MoE model that fits by
     reading parts from disk says "slower".
   - [ ] If Unsloth Studio is running a model, it is listed first ("running now in Unsloth Studio") with **Use**.
2. Click **Use as Main** on one. Expected: it becomes the first model in the list with a **Main** badge; nothing is
   copied (the other app's folder is unchanged).
3. If you download a model (the **Download ...** button): the bar shows "x of y GB · About n minutes left" and a
   **Cancel** button.
   - [ ] **Cancel** stops it at once with "Download stopped. What was downloaded is kept"; downloading again
     continues from there (it does not start from zero).

## 2b. A model the engine cannot run (owner 2026-12-14: MLX Qwen4)

1. Pick a model copy that Turtle's engine cannot run (for example the MLX copy of Qwen4, if the list still lets
   you), or one too big for memory, and send a task.
   - [ ] Within seconds the panel says your task is waiting because the AI model could not run, followed by the
     engine's own words (for example "Model type qwen4_moe not supported"), not "The session ended with an error".
   - [ ] No new "recover" tasks start by themselves; the request stays under "You asked" as waiting, with the same
     line and **Choose Another Model...** (opens Settings). With Unsloth Studio running a model, **Use My Unsloth
     Server** is there too and switches Turtle to it. For an out-of-memory line: a hint to quit large apps and
     **Try Again Now**.
2. Choose a model that runs. Expected: the waiting task starts on its own.

## 3. Several models (the roster)

1. **Add a Model** > pick a second model (for example a coding model). Set its use to **Coding**.
   - [ ] Both are listed; **Remove** appears once there are two; the note says Turtle picks one per step.
2. Send a task that needs both, for example: *"Write a short Python script that renames my photos by date, then
   write a plain-English note explaining how to use it."*
   - [ ] The task finishes. After it, Settings may show "Switching models takes about n s on this Mac" (only shown
     when over 10 s).

## 4. A picture with Qwen-Image from the Unsloth cache

1. Settings > **Pictures**. Expected: **Qwen-Image 2.1 Turbo** with "Found on this Mac" (its parts are in the Hugging
   Face cache Unsloth uses) and a switch. If it says parts are missing, **Get Model (size)** downloads only those.
   If it says it needs a newer macOS, write down your version: the picture engine needs macOS 26.
2. Turn the switch on. **Make pictures faster (uses more memory)** appears; leave it off for this test.
3. In the panel, send: *"Make a poster picture for a bake sale: a red boat at dawn, film photo."*
4. While it works (step 5 below covers watching):
   - [ ] "You asked" shows the request as working, then "Making the picture".
   - [ ] When done: a thumbnail in the row; clicking it opens the picture; a notification shows the picture.
   - [ ] The result is titled with your words, not the picture description (hover shows the description).
5. Write down how long the picture took (the live window shows "Working for ..."). Then, for the numbers the app
   measured, open Terminal and paste:

   ```
   cd ~/Turtle && "/Applications/Coherent Turtle.app/Contents/Resources/toolkit/bin/organism" turtle measured > ~/turtle-measured.txt
   ```

   Send `~/turtle-measured.txt` (picture time, peak memory, model switch times; no keys, no task text).
   (If your Turtle folder is not `~/Turtle`, use the folder shown in Settings > Where things are.)

## 5. Watching a task, and a stall

1. Send a task when the model is not loaded yet (e.g. right after Start Fresh, or after choosing another model), and
   click **Watch** at once (owner 2026-12-14: it was empty while the model loaded).
   - [ ] From the first second: "Loading <model> into memory · n% · 0:12" with a bar, and "x of y GB read into
     memory" under it; then "<model> is loaded; checking it answers...".
   - [ ] Then "Reading your request and its files · n% · 0:20" (the engine's own progress), or "Waiting for the model
     to read your request · 1:20" when the engine gives none.
   - [ ] Then "Writing · n tokens a second · 0:33" (or "Thinking ..."), and the words appear in a grey box as the
     model writes them; between answers the steps (Read CANON.md ...) appear as before.
   - [ ] With your Qwen4 IQ2_M: a line saying parts of the model are read from the disk, so it is slow.
   - [ ] No orange "may be stuck" warning while words or reading progress keep coming.
   - [ ] Setup's last step (or after Start Fresh): a list, ticked as it goes: Turtle folder ready, Loading the model
     into memory (with %), First test answer from the model, Starting Turtle in the background, Checking Turtle is
     running. Never a bare spinner.
   - [ ] Tasks behave as before (same steps, same results): the words box only watches.
   - [ ] A long task (e.g. "Build a modern Snake web game in one file and test it"): if an answer reaches the model's
     length limit, the request shows "Continuing: the answer reached the model's length limit" (not "Did not
     finish"), and Turtle goes on in the next turn from what was written.
2. While a task runs, click **Watch** (or the eye in "You asked").
   - [ ] The window title is your own sentence; below it "Working for n min · n steps so far · active n s ago".
   - [ ] A small turtle crawls slowly across (with Reduce Motion on in System Settings > Accessibility > Display, it
     stands still).
   - [ ] Steps read as plain words (Read ..., Wrote ..., what Turtle said). Commands it ran are only under **Show
     Technical Steps**.
   - [ ] For a picture: a progress bar "Making the picture..." instead of steps.
3. Stall view (only if it happens): when a task does nothing for about 6 minutes (half of Turtle's 12-minute stall
   limit), the window shows an orange warning "No activity for ... Turtle may be stuck"; **Stop Task** stops it, and
   Turtle stops a stuck task by itself at 12 minutes.
4. The menu-bar turtle: still turtle while resting, filled while working, a dot when it waits or needs you, "!" on a
   problem, bars when paused. It never turns into a different symbol.

## 6. Notification buttons

1. When a task finishes: the notification has **Show result** and **New task**.
   - [ ] **Show result** opens what the task made (or the panel when it made no file); **New task** opens the panel
     with the cursor in the task box.
2. A decision (ask: *"Ask me which months the spending table should cover before you start."*): the notification has
   the choices as buttons (the suggested one marked) and **Open**.
   - [ ] Clicking a choice answers it; the panel shows the task going on.
3. A problem (quit the model app, send a task): the panel shows "Your task is waiting for ..." with an orange
   **Waiting** pill (not red) and **Choose a Model...**.

## 7. The browser, first use

1. Send: *"Check that example.com loads and tell me its page title."*
   - [ ] The first time, Turtle downloads its browser once (about 152 MB; you may see it in the live view), then
     answers "Example Domain".
   - [ ] A second similar task does not download again.
2. If it fails: in Terminal, `cd ~/Turtle && "/Applications/Coherent Turtle.app/Contents/Resources/toolkit/bin/organism" browser doctor`
   and send the output.

## 8. Folders, loops, files, web search

1. Settings > **Folders Turtle can use** > **Add Folder...**: pick a folder inside Documents (make a test folder with
   one text file in it).
   - [ ] macOS asks whether Coherent Turtle may use files in Documents (Allow). Note whether it asked once or twice.
   - [ ] The row says "Checking whether Turtle can open it..." until the background turtle has opened it (macOS may
     ask while it shows), then shows no warning. If it says macOS did not let it: click **Open Privacy Settings**,
     screenshot System Settings > Privacy & Security > Files and Folders, switch Coherent Turtle on, then
     **Check Access**.
2. Send: *"Read the text file in <your test folder> and write a one-line summary next to it as summary.txt."*
   - [ ] It works; **Files** tab shows summary.txt under that task; **Open** and **Show in Finder** work. Preview (Quick
     Look) is offered only in the separate "Turtle" window, not the menu-bar window: check it opens there.
3. Send: *"List the files on my Desktop."* (Desktop not added)
   - [ ] The task says it needed Desktop, with **Allow Desktop**. Do not click it unless you want to; note what it said.
   - [ ] Make a loop fail on purpose (e.g. a loop that lists your Desktop): the Loops row says why, with Show Details
     and **Allow Desktop**.
4. Send: *"Search the web for today's bitcoin price and tell me where you found it."*
   - [ ] An answer with a source, no key asked for.
5. **Loops** tab > **New Loop**: every 30 minutes, *"Write the current time and BTC price to btc.txt"*.
   - [ ] The row shows "Every 30 minutes", next run, and after a run "Last: done". **Run Now** runs it once more;
     switching it off stops it; **Delete** asks first.
   - [ ] Put the Mac to sleep for 70 minutes: on waking, one run, not three.
6. Settings > **What Turtle can do**: each row's status reads sensibly; turn web search off and repeat step 4 (it should
   say it cannot search).

## 9. Send back

- This sheet with the ticks and notes, your macOS version and memory.
- `~/turtle-measured.txt` (section 4).
- Screenshots of anything that looked wrong, unclear or unfinished.
