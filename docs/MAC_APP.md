# Coherent Turtle for Mac

A menu-bar app for the turtle: tell it what to do, see what it is doing, open what it made. It runs the model on
your Mac itself, so there is no model server to install and nothing to type in Terminal.

Needs: a Mac with Apple silicon (M1 or newer), macOS 13 or newer, about 1 GB for the app plus the model you choose
(the recommended one is 3 to 20 GB depending on your Mac's memory).

## Install

1. Download the disk image (`CoherentTurtle-<version>.dmg`) and open it.
2. Drag **Coherent Turtle** onto **Applications**.
3. Open it from Applications. This version is not yet registered with Apple, so the first time macOS stops it: click
   **Done**, then **System Settings > Privacy & Security > Open Anyway**, then open the app again. Only once.
4. A short setup: choose the model (the recommended one for your Mac, or a `.gguf` file / safetensors folder you
   already have), allow notifications, done. The turtle appears in the menu bar.

## Use

Click the turtle in the menu bar:

- **What should Turtle do?** Type a task and press Return. It starts now, or next if something is running.
- The line below says what it is doing and for how long. **Stop this task** winds the current task down. When a task
  cannot start, it says why in plain words (for example: your model server, such as Unsloth, is not running) with a
  button to use a model on this Mac instead.
- **You asked**: every task you sent (from the app or `organism turtle urgent`), newest first, with its state: waiting
  (and why), working, done (the arrow opens the result) or stopped. Nothing you send disappears from this list.
- **Recent results**: each finished task with what it made. The arrow opens the file, the folder shows it in
  Finder.
- When Turtle needs a decision, the question appears with its choices (also as a notification with buttons).
- **Pause / Resume**, **Folder** (your Turtle folder), and in the `...` menu: Settings, Advanced (the full console in
  your browser, already signed in), Quit.

**Models already on this Mac.** The model step and Settings list the models other apps keep: the Hugging Face cache
(where Unsloth, TensorFold, mlx-lm and transformers download), LM Studio, Ollama, Jan, GPT4All and llama.cpp's cache,
grouped by where they came from, with their size and whether this Mac can run them. **Use** runs one where it is:
nothing is copied and the other app's folder is not changed. **Look in a Folder...** searches a folder you choose;
**Choose a File...** takes any GGUF file or MLX model folder. From Terminal: `organism model found`. Not yet checked
on a real Mac: where TensorFold keeps models outside the Hugging Face cache (the app also looks in ~/.tensorfold and
~/Library/Application Support/TensorFold).

The turtle icon shows the state: outline = resting, filled = working, orange = needs you, triangle = problem.

Notifications: when a task finishes (Show result / New task), when a decision is needed (answer from the
notification), and when something is wrong (the model could not start, the disk is nearly full, a paid AI reached
its limit). Each problem is shown at most once an hour.

## Where things are

- Your Turtle folder: `~/Turtle` (made by the app), or the folder you already had (see below). Everything Turtle
  writes stays there.
- Models: `~/.local/share/seedling/models` (shared with the command-line toolkit, so nothing is downloaded twice).
- The app's own settings: `~/Library/Application Support/Coherent Turtle/`.
- The toolkit, Python, the model engine (llama.cpp) and OpenCode are inside the app. Nothing is installed elsewhere.

## Already using the turtle from Terminal?

The app finds an organism whose turtle service is installed (for example `~/my-org`) and offers **Use this one**:
it stops the old background service, runs the same folder from the app (`organism turtle adopt`: toolkit path,
hooks, rules, engine start command), and keeps your notes, members, keys and settings. The folder is not moved.
If it uses your own model server (for example Unsloth on port 8888), it stays on it; **Run models without it**
lets you pick the model file so Turtle runs it itself. `~/seedling` stays on disk; Terminal commands keep working
(`organism doctor` then says the organism is run by the app's toolkit).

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
- Updates: Sparkle 2 is built in and off. To turn it on (public repository): generate an EdDSA key pair with
  Sparkle's `generate_keys`, keep the private key as a repository secret, put the public key and the appcast URL
  in `mac/brand.env`, and publish `appcast.xml` with each release.

Not verified on a real Mac yet (as of this version): clicking a notification's buttons, macOS's login-item approval
flow, macOS's Open Anyway step on a downloaded copy, a full model download. The CI launch check covers the rest.
