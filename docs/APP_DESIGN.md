# Designing apps Turtle builds

Every app with a screen gets two things besides working code: a **design step** before it is built, and a **design
check** after: a separate checker session looks at screenshots and the builder fixes what it found, taking turns until
the app looks finished and is easy to use (at most 4 rounds). The default look is calm and Apple-like.

## 1. The design step (before writing the app)

Write `DESIGN.md` in the app's folder, short, in plain words:

- **Who and what**: who uses it and the one thing they come to do (one sentence). The first screen is built around it.
- **Screens**: each screen, its one main action, what is on it (at most four groups of things per screen part).
- **States**: the screen in real use, full of realistic content (full); what the person sees when there is nothing yet (empty), while waiting (loading: say what is happening,
  e.g. "Drawing the picture, about a minute"), and when something fails (error: what happened and what to do).
- **Look**: the bundled kit's defaults unless the owner asked for something else; the accent colour (one); any icon or
  picture the app really needs.

The checker reads `DESIGN.md` next to the screenshots.

## 2. Build with the bundled kit

One line in the page's `<head>` (no internet needed, nothing to install, works in plain HTML and with any framework):

```html
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/_turtle/ui/turtle-ui.css">
```

`turtle-ui.css` is Turtle's Apple-like layer on top of [Pico CSS](https://picocss.com) 2.1.1 (MIT, bundled in the
toolkit at `core/runtime/ui/`). It gives: the system font (SF Pro on a Mac), a 17 px body, clear heading sizes, light
and dark that follow the computer, controls at least 44 px tall, readable contrast, soft motion (none when the person
asks the computer for less motion). Plain HTML elements are styled as they are: headings, paragraphs, buttons,
`input`/`select`/`textarea` inside `label`, tables, `details`, `dialog`, `article` (a card), `progress`.
A starter page with every piece: `/_turtle/ui/starter.html` on any app's address (source:
`core/runtime/ui/starter.html`).

The app pieces Pico has no name for:

| Class | What it is |
|---|---|
| `t-toolbar` + `t-title` | the bar at the top (sticky), title on the left, actions on the right |
| `t-app` | the page content, centred, comfortable width |
| `t-large-title`, `t-subtitle` | a large title for the first screen and one line under it |
| `t-group`, `t-group-title`, `t-item`, `t-grow` | a grouped list like the Settings app (rows of 48 px, hairlines) |
| `t-card` (or `article`) | a card |
| `t-segmented` | a segmented control (radio inputs inside labels) |
| `t-row-actions` (+ `t-stretch`) | a row of buttons (full width on a phone with `t-stretch`) |
| `t-grid`, `t-split`, `t-sidebar` | a grid of cards; a list beside a detail view (stacks on a phone) |
| `t-empty` (+ `t-symbol`, `t-empty-title`) | the empty state |
| `t-loading`, `t-skeleton`, `button[aria-busy=true]` | loading: a spinner line, a placeholder, a busy button |
| `t-error`, `t-notice` | an error in plain words; a note |
| `t-frame`, `t-media` | a picture slot with a fixed shape; a picture |
| `t-plain`, `secondary`, `t-danger`, `t-icon-button` | quiet, secondary, destructive and icon buttons |
| `t-badge`, `t-caption`, `t-secondary` | small label, caption, secondary text |

A page opened without Turtle's address (as a file, or an app with its own server) gets a copy of the kit:
`organism app kit <folder>` copies it to `<folder>/turtle-ui/`; then `href="turtle-ui/turtle-ui.css"`. A framework
app may import the same file. Do not load a UI kit, font or icon set from the internet: apps must work offline.

### Rules of the look

1. The purpose and the first action are clear at a glance; one main action per screen.
2. At most four groups of things compete in any part of the screen; show more only when asked (details, a sheet).
3. Every action answers at once: a busy button or a loading line within a second, the result or a plain error after.
4. Words the person uses, never internal names, codes or "undefined". Errors say what to do next.
5. Generous space and one rhythm: the kit's spacing, the same gaps for the same things; nothing touches an edge.
6. Type with a clear order: one large title, section headings, 17 px body, secondary text in grey; never under 12 px.
7. Colour means something: the accent for actions, red for errors and deleting, green for done. Nothing decorative.
8. Readable in light and dark (contrast 4.5:1 or more); test both.
9. On a phone (390 px): nothing scrolls sideways, every control is 44 px or more, the main action is within reach.
10. Consistent: the same thing looks and behaves the same everywhere; use the kit's controls, not browser defaults.

## 3. Show the states on request

The check takes screenshots of `/`, `/?state=full`, `/?state=empty`, `/?state=loading` and `/?state=error`. Make the
app show that screen when the address asks for it (a few lines at start-up), so the checker can see each one. `full` is
the app in real use: realistic sample content, enough to fill the screen, with one long name or text (long words and
long lists are where layouts break on a phone). Sample content shows only on `?state=full`, never as real data:

```js
const demo = new URLSearchParams(location.search).get("state");   // empty | loading | error | null
if (demo === "full") showSample();          // e.g. 8 items, one called "Drink eight glasses of water before lunch"
else if (demo === "empty") showEmpty();
else if (demo === "loading") showLoading("Writing the story…");
else if (demo === "error") showError("Turtle's model is not answering right now. Try again in a minute.");
```

Other screens can be added: `organism app review start <id> --pages "/,/?state=empty,/settings.html"`.

## 4. The design check (after it works)

When the app works (its calls to Turtle proven, see `APP_RUNTIME.md`), the builder runs:

```bash
organism app review start <app id>
```

and ends its session. Then, one session after the other:

1. **Screenshots and automatic checks**: desktop 1440 and phone 390 wide, light and dark, first screen, scrolled and
   full page; overflow, cut-off controls, contrast, tap size, text size, font loading and console errors. A failing
   automatic check blocks a pass.
2. **The checker** (a separate session; it did not build the app and changes no file) reads the round's brief
   (`integrations/browser/templates/APP_REVIEWER_BRIEF.md`), looks at the screenshots, writes `verdict.json` (eight hard
   rules: layout and alignment, spacing, typography, contrast in both themes, states, overflow, touch, native-feeling
   controls; plus every defect with a concrete fix) and runs `organism app review verdict <app id>`.
3. **The builder** gets the list as its next task, fixes it, looks at the result itself and runs
   `organism app review start <app id>` again.

It ends when the checker passes the app (every hard rule passes, no blocker or major defect left, the automatic check
passes), or after round 4: then the owner is told what is still open. The owner's feed shows the rounds ("Design
check, round 2 of 4: fixing 5 things the check found") and at the end what was improved.

**Seeing the screenshots.** A checker that can see pictures opens them. Otherwise `organism app look <file.png>
--ask "..."` asks a model that can: Turtle's own model when it has vision (a vision projector, an `mmproj` `.gguf`
file, next to its model file; Turtle loads it with the model), else the organism's default model endpoint. When no
model here can see pictures, the checker judges from the automatic checks and the checklist and says so in its notes.

**Why separate sessions.** A builder judging its own screen sees what it meant to build. The checker gets only the
screenshots, the automatic report and the design notes; the round's record is sealed when it is prepared
(`organism browser review`, see `BROWSER.md`), and `organism app review verdict` refuses a verdict from the session
that prepared the round. With the
turtle, who runs a command is the turn the turtle itself records as running, not what the session says. This stops a
builder from approving its own work by mistake or as a shortcut; a session that sets out to fake a checker can still
write the files a check reads (they live in the organism, which tasks may write), so it is not a security boundary.

**If a round stalls.** When the next session does not run (the queue was stopped, the session ended without a
verdict), the feed shows the check as paused after three hours, and the next `organism app review start` asks the
checker again (unless that checker is still waiting or running). Screenshots go only to the model that looks at them:
Turtle's own model, or the model endpoint the organism already uses for its work (which may be a paid one).

`organism app review status <app id>` lists the rounds; the files are in
`<organism>/.organism/app_reviews/<app id>/`.
