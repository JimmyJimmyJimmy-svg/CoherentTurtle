# Video: beautiful 3D and motion films, made step by step

`organism video` makes short films (product films, explainers, title sequences, motion graphics) as true 3D scenes
rendered on your own machine. A film is never made in one long session. It is made in small steps, and each step's
result is looked at before the next one starts: script, storyboard, check by a different session, fixes, render, and a
final frame study. This is slower than going straight to the render. The result is much better, and on a small model
it is the only way to get a good one.

The method is adapted from Cinetic Studio by Leonxlnx (github.com/Leonxlnx/cinetic, MIT; see THIRD_PARTY.md): write
the words first and rehearse them, storyboard before animating, judge contact sheets and every frame of a join, and
fix only faults you can point to on a frame. Rendering uses three.js (MIT) in the browser module's headless Chromium.
No Remotion and no sound files are used or shipped. The tool adds no sound.

## Setup

`organism browser setup` once (the browser module: Node.js, playwright-core, Chrome Headless Shell; on a Mac it
downloads them itself). No GPU is needed. On Linux the renderer always draws in software (SwiftShader), so the
pictures are the same on any Linux box. On a Mac Chromium draws with the GPU.

## The folder

```
films/launch/
  video.json      size, fps, seconds and the script: beats [{id, start, end, words, picture, key, layout}]
  GUIDE.md        the steps in about 600 tokens: what a session reads first (this page is the full reference)
  BRIEF.md        the brief and four questions the film must answer
  SCRIPT.md       the rehearsal (organism video script)
  scene/          look.js (the one file a session edits), engine.js (machinery), index.html
  storyboard/     one still per beat + checks.json (machine checks)
  sheets/         contact sheets (rows = beats) and one join sheet per join
  assess/         check rounds: requirements, evidence, verdicts (organism assess)
  out/            video.mp4 (or .webm) + render.json
```

Every command writes only inside this folder, and the folder must be inside your project.

## The steps (one session each)

1. **Brief.** `organism video new films/launch --brief "..." [--seconds 16] [--fps 60] [--size 1920x1080]`.
   Answer the four questions in BRIEF.md (story in one sentence, poster frame, the one material, the contrast of
   scale).
2. **Script.** Fill `beats` in video.json. A beat is one thing to read and one thing to see:
   - `words`: a short line, at most about 8 words. `*word*` marks the one accent word. Leave it empty for a beat with
     no words.
   - `picture`: what the viewer sees and what moves, in plain words. The checker compares the still with this line.
   - `start`/`end`: beats touch end to start and cover the whole film. 1.4 to 3.5 s a beat reads best.
   - `key` (optional): the moment of the beat's storyboard still. The default is the moment its words have landed.
   - `layout` (optional): one of the compositions in look.js.

   Then run `organism video script films/launch`. It rehearses the words at a reading pace of about 3 words a
   second, and refuses beats that cannot be read in their time, beats with no picture, gaps and overlaps. Fix the
   words until it reports no problems. Cut words, not time.
3. **Look.** Edit `scene/look.js` so every beat shows its `picture`, then run
   `organism video storyboard films/launch`. Open every still in `storyboard/` and look at it yourself. The machine
   checks report:
   - an empty or black frame;
   - text with contrast under 4.5:1 against what is behind it;
   - something crossing the words;
   - text smaller than 2.6 % of the frame height (28 px at 1080p);
   - text touching the frame edge;
   - words of the script missing at the key frame;
   - blown highlights: more than 0.3 % of the frame pure white, measured at 192x108 (a flat white patch on the
     subject, or a white card or logo: make it off-white). Not counted when the ground is white by design: half the
     frame border pure white, or a starter scene whose `COLORS.ground` in look.js is near white (luma 245 or more;
     its backdrop is white in the middle and darker at the edges). The old starter (pure white clay) measured
     0.4-0.6 %, the new one 0.03-0.07 %.

   Fix until every still passes and is one you would show. `organism video sheet films/launch` makes the contact
   sheet and the join sheets, and reports a pop (the picture jumping between two frames inside a beat) and text
   problems in the middle of each beat and while the new words rise at each join (from 0.15 s into the beat).
   Words inside a mask (the starter's `.line`) are judged by the part the mask shows, and not at all while less
   than half of them is visible.
4. **Check.** `organism video check films/launch` renders the stills and sheets again. It writes one requirement per
   beat (key frame, words, the join into it) plus one for the whole sheet, attaches the evidence with the machine
   checks, and queues a **separate checker session**. The checker's task comes in parts of 3 beats
   (`assess/board_<n>/CHECKER_1.md`, `CHECKER_2.md`, ...), one session each, so a small model holds one part at a
   time. Each part ends with `organism video verdict films/launch --file ... --part K`, which queues the next part.
   The session that gathered the evidence cannot give a verdict, and a failed machine check cannot be passed by a
   look.
5. **Fix.** On a fail, the open items are in `assess/board_<n>/FIX.md` and the next fix session is queued. Fix them,
   look again, then run `organism video check` for the next round. After 4 rounds the check stops and the owner is
   told (the same feed event the app design check uses). Only the owner can allow more rounds (`--max N`, refused
   inside a session).
6. **Render.** `organism video render films/launch`. Every frame is rendered at its exact time and encoded, then the
   file is read back (size, frame rate, frame count). This step is refused until the storyboard check has passed for
   the current scene. `--draft` makes a half-size rough cut at up to 30 fps to judge the pace first.
   `out/render.json` lists pops, stutters, dead holds (nothing moving for 0.6 s) and empty frames. A stutter is one
   frame that changes at least 3 times more than the two frames before and after it: the camera or the subject skips
   (a big change at a beat's first frame counts as a cut, not a stutter).
   `organism video probe films/launch` checks the file's size, frame rate, duration and frame count, and decodes
   frames to check that they are not empty.
7. **Final frame study.** `organism video check films/launch --stage final` repeats the check on frames decoded from
   the encoded file (what the viewer will see) and adds the storyboard still next to each one. Each decoded key frame
   is compared with the same frame as rendered: under 34 dB PSNR the encoder lost visible detail and the check fails
   (measured: 44-47 dB at 1080p; 28-31 dB with the encoder starved to 0.02 bits a pixel).
   Stutters in render.json fail the file requirement. Other sessions judge it again.

`organism video status films/launch` shows where the film stands and the next step.

A pass holds only for what was judged. Each round records a hash of `scene/` and `video.json`, and for the final
stage a hash of the film as well. Editing the scene or the script opens a passed storyboard check again. Rendering
again opens a passed final check. A verdict on evidence the scene no longer matches is refused.

## The scene contract

The scene is a web page that the renderer opens at `http://localhost/scene/index.html`, served from the video folder.

- `window.render(t)` draws the picture at time `t` (seconds). Only `render(t)` changes the picture, and frames are
  taken at exact times, never in real time. These all follow the film's clock:
  - `performance.now()`, `Date.now()` and `new Date()`;
  - `requestAnimationFrame`, CSS animations and Web animations;
  - `Math.random()` and `crypto.getRandomValues()` (seeded);
  - timers started once frames are being taken (`setTimeout` and `setInterval` called from inside `render`).

  So frame N is the same picture on every run on the same machine and software (tested). A timer started while the
  page loads runs in real time: use it for loading, never to drive the picture.
- A frame that takes longer than 120 s (`VIDEO_FRAME_TIMEOUT_S`) stops the job, for example a scene caught in an
  endless loop.
- `window.sceneReady` (optional) is a promise that resolves when models, textures and fonts have loaded.
- Put every word in the HTML layer (`#words` in the starter), not inside WebGL. That is how the text checks measure
  contrast, size and position.
- **No network.** The page may load files from the video folder and the vendored libraries at `/_vendor/`
  (`three.module.min.js`, imported as `three` through the import map; `RoomEnvironment.js` as
  `three/addons/RoomEnvironment.js`). Any other request (another site, a CDN, a font service) makes the job fail
  with "the scene tried to reach the network". Put fonts, models and pictures in the folder. The page cannot reach
  the renderer's own helper page (it runs on another origin).

## Worked example: adapting the starter scene

The starter (`core/video/templates/scene/`) has:
- a ground that is lit in the centre and darkens softly toward the edges, a warm key light from the upper left, a
  weak cool fill, a rim light and soft contact shadows;
- one accent colour;
- a large off-white clay pebble with a blue ring, and dark satellites that arrive beat by beat;
- a camera that travels to a new composition on every beat with eased moves (0.8 s, starting 0.4 s before the beat,
  so the subject crosses while no words are up; the new words rise from 0.2 s) that blend into each other (no jump at
  a join), a slow push-in and a small orbit through the whole film (parallax), and an `end` composition for the last
  beat (subject centred, words on top);
- a calm end: the subject's motion slows to a fifth of its speed through the last beat;
- big words that rise out of a mask and are pushed out at the end of the beat.

**The finish** (engine.js, what makes frames look made rather than rendered). The scene is drawn in linear light
into a half-float buffer at `ss` times the video size with 4x MSAA, `blur` times per frame across half a frame
interval (motion blur by sub-frame accumulation), averaged, tone mapped (Khronos PBR Neutral: colours stay true,
highlights roll off), laid over the backdrop and dithered before 8 bits (no banding). Defaults: `ss` 2, `blur` 3 at
50 fps or more and 5 below, `shutter` 0.5, `grain` 1. `render --draft` uses `ss` 1 and `blur` 1. Change them with
`export const FINISH = {...}` in look.js, `"finish": {...}` in video.json, or `VIDEO_FINISH='{"ss":1,"blur":3}'`
for one command (for example a quicker look on a slow machine). `ss` is a whole number (1, 2 or 3; each video pixel
is the average of ss x ss drawn ones). The render buffers take about 64 bytes a drawn pixel (1080p at `ss` 2: about
530 MB of GPU memory), so `ss` is lowered to fit about 256 MB on a machine with 8 GB or less (a local model already
holds most of it) and 1.2 GB above (`VIDEO_GPU_MB` to change; not yet measured on a Mac). A scene that is not
built on the starter gets none of this and must do its own antialiasing and tone mapping.

Everything a session changes is in `scene/look.js` (about 60 lines). `engine.js` is the machinery and never needs to
be read. Change one thing at a time and run `storyboard` after each change:

1. **Colours and type** (`COLORS`, `TYPE`). `COLORS.ground` is the lit centre of the backdrop (`COLORS.edge`
   optional). Keep the accent for one meaning; the accent word must stay at 4.5:1 or more against the ground (the
   check will tell you). Keep the subject's colour off pure white (about `#d9dee6`), or its shading is lost.
2. **The subject** (`build` makes it, `move` places it at time `t`). For example, a card instead of the pebble:
   ```js
   const card = new THREE.Mesh(new THREE.BoxGeometry(2.4, 1.5, 0.12),
     new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: 0.35, clearcoat: 1 }));
   card.castShadow = true;
   g.add(card);
   ```
3. **Compositions** (`LAYOUTS`, `ORDER`): each beat gets a layout (`left`, `right`, `low`, `close`; the last beat of
   3 or more gets `end`), or set `"layout"` on a beat in video.json. Words go `left`, `right`, `bottom` or `top`. Two beats in a row never share a composition. Move `cam` and `look` until the subject sits
   on one side and the words have clean ground on the other.
4. **Motion** (`move(S, t, beat, k)`): everything is a function of `t`. `k(i)` runs from 0 to 1 as beat `i` arrives
   (eased), so things can arrive beat by beat. Keep a slow drift so that nothing stops dead.

## Render and encode

- **Frame rate: 60 fps by default.** Camera travel and type motion look smoother at 60, and it is Cinetic's default
  for an open brief. 60 fps takes twice as long to render as 30. `--fps 30` in `new` halves the time for slow machines
  or long films. Use `render --draft` for pace checks.
- **Encoding:** WebCodecs inside the same Chromium, written to **MP4 (H.264)** by mp4-muxer (MIT, vendored), at
  0.2 bits per pixel per frame (about 25 Mbit/s at 1080p60, about 30 MB for 10 s; `VIDEO_BPP` changes it). That keeps
  the dither and fine edges: measured 43-47 dB PSNR against the rendered frames. If that
  Chromium has no H.264 encoder, the film is written as **WebM (VP9)** by webm-muxer (MIT, vendored). If Chromium has
  no video encoder at all, an `ffmpeg` already on the machine is used (`VIDEO_FFMPEG=/path`, or
  `render --encoder ffmpeg`). The toolkit never bundles ffmpeg. `render --container webm` chooses WebM.
- **Time:** the finish multiplies the drawing work (`ss`² x `blur`, 12x at the defaults for 60 fps). Measured on a
  busy 6-core Linux box drawing in software (SwiftShader, no GPU): 1080p60 without the finish 2.6 s a frame (26 min
  for 10 s); with `ss` 1.5 (before whole numbers) and `blur` 3 at 1080p30 see the 0.1.8 quality report. On a Mac the GPU draws, so the
  screenshot and the encoder dominate; expected well under a second a frame (several minutes for 10 s at 60 fps), not
  yet measured. A 16 s film at 60 fps is 960 frames. The renderer prints its progress and an estimate of the time left. It
  waits for a free browser slot (`BROWSER_SLOTS`).

## For agents

Every step is a plain command with an exit code: 0 done, 1 problems found (they are printed), 2 bad use, 3 refused
(e.g. network), 5 browser not set up. `status --json` and `probe --json` are machine-readable. The checker's task file
says exactly which file to write and which command to run.
