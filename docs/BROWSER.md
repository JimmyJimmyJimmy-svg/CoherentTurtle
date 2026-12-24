# Browser checks: let agents see what people will see

Agents that build websites and apps usually check their work by reading the code, calling the API, or glancing at
one screenshot. All three pass pages that are broken for real people: a menu that never opens on a phone, a form that
sends its fields in a shape the server does not read, a headline that pushes the button off the first screen, a
blank page with an uncaught exception behind an HTTP 200. `organism browser` gives every member a real headless
Chromium and a set of checks that fail with an exit code, so a broken page stops the work instead of reaching a
person.

It is one module, `integrations/browser/`, with one command:

```bash
organism browser setup                     # once: Chromium for the checks (~160 MB; no Node.js needed on a Mac)
organism browser doctor
organism browser check   URL ...           # broken layout and legibility, 5 widths, screenshots
organism browser capture --routes FILE     # every screen x state x width x theme, for review
organism browser runtime URL ...           # script errors, failed requests, error screens
organism browser flow    FLOW.json         # a real user journey, including what the page sends
organism browser review  prepare|status    # independent design review, max 5 passes, then a person
organism browser assess  SPEC.json         # every requirement checked against evidence; a different session looks
organism browser slot    status|run        # share the box: browser and dev-server slots, memory guard
```

Every command takes `--help`. Exit codes: 0 pass, 1 fail, 2 usage or nothing could be loaded at all (unreachable or
hung site), 4 escalate (review), 5 Chromium or playwright-core not installed; `slot run` also returns 70 (its server
never answered, or the port was already in use) and 75 (no slot free in time), and otherwise the exit code of the
command it ran. `check`, `capture`, `runtime` and `flow` take `--timeout MS` for page loads (default 45000, or
`BROWSER_TIMEOUT_MS`); a site that never finishes loading costs that long per page and width. Reports are written as `REPORT.md` / `report.json` (or `INDEX.md`, `FLOW.md`,
`RUNTIME.md`) next to the screenshots, so a member can attach the folder to a wall and a reviewer can read it.

Try everything on the bundled fixture site first (a small fictional workshop site with a good page and pages that are
broken on purpose):

```bash
organism browser fixture 8123 &                               # http://127.0.0.1:8123
organism browser check   --base http://127.0.0.1:8123 / /broken.html /broken-mobile.html
organism browser runtime --base http://127.0.0.1:8123 / /broken.html /boom
organism browser flow    integrations/browser/templates/flow.example.json --base http://127.0.0.1:8123
organism browser capture --routes integrations/browser/templates/routes.example.json --base http://127.0.0.1:8123 \
                         --only home,signup,orders,missing
```

## Why each check exists (what a screenshot review misses)

Each line is a defect that shipped past a screenshot or code review at least once. FAIL findings make the command
exit 1; WARN findings are reported (and fail only with `--strict`).

| Check | Level and trigger | Why a review misses it |
|---|---|---|
| `viewport-meta` | FAIL: no `<meta name=viewport>` | the desktop screenshot looks fine; phones show a zoomed-out desktop page |
| `horizontal-scroll` | FAIL: the page is wider than the screen; names the widest elements | a screenshot is cropped to the viewport, so the overflow is invisible |
| `control-out-of-bounds` | FAIL: an input or button sticks out of its container | only visible at one width, usually 320 or 1024 |
| `broken-image`, `stretched-image` | FAIL: an image did not load, or is squashed | lazy images look fine in the author's warm cache |
| `repeated-image` | FAIL: the same picture in two content slots | each slot looks plausible alone |
| `leftover-text` | FAIL: lorem ipsum, TODO, `undefined`, `NaN`, `[object Object]`, literal markdown, "your headline here" | easy to read past; agents leave them when data is missing |
| `font-not-loaded` | FAIL: a named font is not available and the browser fell back | the fallback looks "fine", so nobody notices the design changed |
| `font-system-only` | WARN: a common system font (Georgia, Arial...) is asked for but not loaded as a web font and not installed here | it renders only on devices that happen to have it |
| `default-typeface` | WARN (1280+): headings and body both use a default face (Inter, Roboto, Arial, system-ui...) | looks fine; looks like every other template |
| `tiny-text`, `small-mobile-text`, `thin-text` | WARN: text under 12px, under 14px on phones, light weights under 24px | screenshots are viewed zoomed in on a large monitor |
| `input-zoom` | FAIL: a phone input under 16px text | iPhones zoom the page on focus; no screenshot shows focus |
| `tap-target` | FAIL under 32px, WARN 32-43px: a control smaller than 44px on a phone (inline links in text exempt) | a desktop pointer is precise; a thumb is not |
| `h1-count` | WARN: not exactly one visible `h1` | a second headline or none at all reads fine in a screenshot |
| `headline-lines` | FAIL: the headline wraps past 2 lines on desktop / 3 on phones (counted from the rendered text lines) | the author reads the copy, not the wrap |
| `headline-words`, `subtitle-length`, `subtitle-lines` | WARN: headline over 12 words; line under it over 150 characters or too many lines | (warnings) these push the action below the first screen |
| `no-action-above-fold` | WARN: no button-like action on the first screen | reviewers scroll; visitors often do not |
| `no-mobile-nav` | FAIL: a navigation exists but none of its links is reachable on a phone and there is no visible menu control | the desktop screenshot shows the nav; the phone shot looks clean, just missing |
| `mobile-nav-target` | WARN: the phone menu control is under 44px | a small menu icon looks tidy and is hard to hit |
| `footer-clipped` | FAIL: something in the footer is cut off by an overflow box or pokes outside the footer or screen | clipping by a few pixels is invisible at review zoom |
| `table-last-column` | WARN: under 80% of a table's last column is visible at desktop widths | the last column is often the one people decide on |
| `contrast`, `contrast-sticky` | FAIL: text below WCAG AA contrast, including text on sticky bars over scrolled content | colour judgement on a bright monitor is not measurement |
| `sticky-backdrop-blur` | WARN: a sticky bar uses `backdrop-filter` | it traps fixed-position phone menus inside the bar |
| `page-error` | FAIL: an uncaught script error, HTTP >= 400, or the page could not load; WARN: a console error | invisible in a screenshot |

For an app's screens (not a landing page) add `--kind app`: the headline, supporting-line and action-above-the-fold
rules are skipped, the system font is not flagged, and a console error is a FAIL. `review prepare --kind app` gives
the checker the app brief (`templates/APP_REVIEWER_BRIEF.md`); `organism app review` runs the whole builder/checker
loop for apps Turtle builds (docs/APP_DESIGN.md).

`check` cannot judge whether a design is good, on-brand or distinct. That is what `review` is for. Neither replaces
the other: a page can pass every check and still look like every other template.

## capture

A route list says which screens to shoot (format: `templates/routes.example.json`):

| Field | Meaning |
|---|---|
| `id` | name used in file names (`<id>__<state>__<width>__<theme>.png`) |
| `path` | path under `--base`; `{param}` placeholders are filled from `from` |
| `states` | list of state names (default `["default"]`). `loading` holds data requests for 8 s so the loading view is visible; `error` uses `errorPath` (or the path with `{params}` replaced by `does-not-exist`); any other name uses `statePaths.<state>` and/or `stateSteps.<state>` |
| `open` | steps run after load for every state (open a dialog, a tab, a drawer) |
| `stateSteps`, `statePaths` | per-state steps and paths (e.g. an `invalid` state that submits a bad form) |
| `from` | `{"page": "/list", "linkPattern": "^/items/[0-9]+$"}`: open `page` and use the first link matching the pattern |
| `account` | `public` (default) or the name of a saved signed-in state in `--auth DIR/<name>.json` |
| `redirect_ok` | `true` when landing on a different path is expected; otherwise a redirect (for example to a sign-in page because the saved session expired) is a problem |
| `login_form_ok` | `true` when a signed-in route really shows a password field; otherwise a visible password field on a signed-in route counts as a sign-in page (expired or invalid saved session) and is a problem |
| `cta` | regex for the primary action's name; the shot records whether it is inside the first viewport |
| `scroller` | CSS selector of the element that scrolls (app shells that scroll inside `<main>`; found automatically when omitted) |

Per shot, `capture.jsonl` records HTTP status, final path, sideways overflow (of the page and of the inner scroller,
with the elements that cause it), whether the primary action is on the first screen, and every data-changing request
the page sent. A capture is meant to be read-only: such requests are reported as problems, and `--block-mutations`
aborts them. A route that lands on a different path than it asked for, a skipped route (a `{param}` that could not be
resolved), an unknown id in `--only`, and a run that captured nothing are problems too: a green capture means every
screen you asked for was really shot. App shells that scroll inside an element would otherwise be cut off at the viewport: capture grows the
viewport by the hidden height (up to 8000px) for the shot.

Signed-in screens: run a login flow once with `--save-storage DIR/<account>.json`, then pass `--auth DIR`. A storage
state holds session cookies: it is a credential. Keep it out of git, out of walls and out of any release; it is written
with mode 600.

## flow

A flow is a list of steps run in one browser tab (format: `templates/flow.example.json`). Actions: `goto`, `click`,
`fill`, `select`, `check`, `press`, `hover`, `wait`, `scroll`, `expect_text`, `expect_no_text`, `expect_url`,
`expect_visible`, `screenshot`, `expect_request`, `await_requests`. Targets are found the way a person finds them:
`{"role": "button", "name": "Send"}`, `{"label": "Email"}`, `{"placeholder": ...}`, `{"text": ...}`, or a CSS
`{"selector": ...}`. Values may use `${env:NAME}` (passwords stay in the environment, never in the file) and
`${run:id}` (a unique id per run, e.g. for a test email address you can find later). A step with `"optional": true`
may fail without failing the flow. Every value read with `${env:NAME}`, and every `fill` marked `"secret": true`, is
replaced by `***` everywhere in `flow.json` and `FLOW.md`, request bodies included. Independently of the flow file,
stored request bodies and URLs lose the values of credential-like fields (password, token, secret, cookie, auth, api
key, session, card and similar names), and request headers are never stored. Screenshots show what the page
showed, so do not take them on pages that display a secret.

`expect_request` is the step that matters most. Put it before the step that triggers the request; it records the
request body the page actually sends and checks `body_has` (fields that must have a value; dotted paths allowed),
`body_equals` and the response `status`. Testing the API with a hand-written payload proves the server works with
that payload; it says nothing about the payload the real form sends. The fixture's `/signup.html?bug=nested`
reproduces the classic case: the form nests the campaign fields, the server reads them at the top level, every
submission is stored with empty attribution, and every API test still passes. The example flow fails on it.

`--after "COMMAND"` runs your own server-side check after a passing flow (look up the database row, confirm the email
was delivered, check the webhook), with `FLOW_RUN_ID` and `FLOW_REPORT` in its environment. Its exit code counts. A
journey is only verified when the browser half and the server half both pass. `--save-storage` writes the signed-in
state only when the whole flow, `--after` included, passed.

## Assess: done needs evidence

A session that built a page can say "done" without proof, and small local models often do. `assess` turns "done"
into a list of requirements, each checked against evidence gathered in a real browser, and leaves anything that
needs eyes to a different session. The design (planner, typed steps, executor, then an assessor that checks every
requirement against evidence before "done") comes from NVIDIA NOCA (github.com/NVIDIA/NOCA, Apache-2.0); no code was
copied. The rules live in one place, `core/runtime/assess.py` (`organism assess`), shared with other parts.

```bash
organism browser assess SPEC.json --base URL --out DIR [--width 1440,390] [--theme light,dark]
organism browser assess-brief DIR [--look]      # the checker's task
organism assess verdict DIR --file VERDICT.json  # the checker's answer (another session)
organism assess check DIR                        # exit 0 only when everything is proven
```

A spec is a task and a list of requirements. Each requirement has an `id`, `says` (what must be true, in plain
words), `how` and a `page`, optional `steps` (the same step language as [flow](#flow)) and `expect` (facts a machine
can check). `how` decides who decides:

- `dom`: the facts decide. It needs at least one `expect`.
- `visual`: someone has to look. The run takes a screenshot (`look_at` a target for an element crop, else the
  viewport; `"full_page": true` for the whole page).
- `both`: the facts must pass AND someone has to look.

Facts (targets are found as in flow: `"css"`, `{"role", "name"}`, `{"label"}`, `{"placeholder"}`, `{"text"}`,
`{"selector"}`): `{"visible": T}`, `{"hidden": T}`, `{"enabled": T}`, `{"disabled": T}`, `{"text": T, "equals" |
"contains" | "matches": "..."}`, `{"attribute": T, "name": "href", "equals" | "contains" | "matches": "..."}` (or no
comparison: the attribute is set), `{"count": T, "equals" | "min" | "max": N}`, `{"url": "regex on path+query"}`,
`{"title": "regex"}`, and `{"request": {"url", "method", "body_has", "body_equals", "status"}}` (a request the page
really sent; it is watched from before the page opens). Facts are retried for up to 5 seconds while the page settles (see below for `hidden` and `disabled`).

Every requirement runs in a fresh tab at every width and theme. Each fact becomes one piece of evidence with ok yes or
no and what was actually there ("text of h1 equals "Kitchens that fall apart": NO; observed "Kitchens built to
last""), and each screenshot becomes evidence with its sha256. Evidence goes in only through `organism assess add`,
which stamps the session that added it. Pass or fail is set only by the tool itself: `organism assess add --ok yes`
typed by hand is refused, and an item added by hand without a result waits for another session's look like a
screenshot does. Like the design review's session check, this mark stops mistakes and shortcuts; it is not a wall
against a session that sets out to fake the tool. Facts that something is `hidden` or `disabled` must hold for up to 2 seconds before they pass, so an
element that appears a moment later is not missed. A step that fails, or a page that tries to leave the site under test, fails
the requirement: an absolute `goto` to another origin is refused before the run, and a navigation away during the run
is blocked. Exit 0 means every machine check passed; it does not mean done.

Done needs `organism assess check` to say so: every requirement has evidence, no machine check failed, and every
`visual`/`both` requirement has a passing verdict from a session that gathered none of the evidence and that cites
that requirement's evidence. A screenshot changed after the verdict reopens it. So a builder cannot mark its own work
as passed, and a verdict that cites nothing is refused.

Worked example on the fixture site:

```bash
organism browser fixture 8123 &
organism browser assess integrations/browser/templates/assess.example.json --base http://127.0.0.1:8123 \
    --out qa/assess-1 --width 1440,390
#   ok   home-headline (dom): 6 evidence item(s)
#   ok   quote-form-sends (dom): 6 evidence item(s)
#   look hero-look (visual): 2 evidence item(s)
#   look send-button (both): 6 evidence item(s)
#   Machine checks pass. Not done yet: now a different session must look: organism browser assess-brief qa/assess-1
organism assess check qa/assess-1                 # not done: hero-look ... waiting for another session
# in a DIFFERENT session (the checker):
organism browser assess-brief qa/assess-1         # what to open, the evidence ids, the verdict shape
organism assess verdict qa/assess-1 --file verdict.json
organism assess check qa/assess-1                 # done
```

`assess-brief --look` asks `organism app look` (a model that can see pictures, when there is one) about each
screenshot with the requirement as the question. Its answers are shown to the checker and saved in
`look_notes.json` as context only: they are not evidence and not a verdict. Running `assess` again needs a new
`--out` folder, so old evidence and verdicts are never mixed with new ones.

## review

The builder never certifies their own design. `review` turns the review loop into files and a gate that any reviewer
can use: a vision model on any agent CLI, or a person.

```bash
organism browser check --out qa/check --widths 1440,768,390 URL ...
organism browser review prepare --check qa/check --dir qa/review --author <builder> \
    [--direction DESIGN.md] [--references "https://..., https://..."]
# give the reviewer qa/review/pass_1/ (REVIEWER_BRIEF.md + screenshots); it fills verdict.json
organism browser review status --dir qa/review          # 0 PASS, 1 not yet, 4 escalate to a person
```

`prepare` records the author, the pass limit, the check verdict and a hash of the check report in `pass.json` and in
a sealed, read-only copy outside the review folder (`BROWSER_REVIEW_LEDGER`, default
`~/.local/state/organism-browser/reviews/`); `status` trusts only the sealed copy, so editing or deleting files in the
review folder cannot turn a self-review or a PASS over a failing check into a PASS. It copies a
9-screenshot pack per page (1440, 768 and 390 wide; first screen, scrolled, full page), the check
report, the design direction, and a reviewer brief with eight hard rules (action on the first screen, headline lines,
supporting line, column weight, image weight and the swap test, type scale, phone menu, nothing cut off) and the
taste questions no script can answer. `status` refuses a verdict whose reviewer is the author recorded at prepare, a
PASS that does not record exactly the 8 hard rules as "pass"/"fail", a PASS with a failed hard rule or an open
blocker/major defect, a defect without a blocker/major/minor severity, a PASS over a mechanical check that still has
FAIL findings, and a pass whose record or check report is missing or was changed after prepare. After 5 passes
without a PASS it exits 4: the loop stops and a person decides. The limit is fixed by pass 1 (`--max` on the first
prepare); later `--max` values cannot move it.

These checks stop mistakes and an author grading their own work. They cannot stop someone who deliberately rewrites
every file in the folder; where that matters, let a different member own the review folder and run `status`.

To use a vision model as the reviewer, start a separate session (a different member, or a different agent CLI) in the
pass folder with a task like "Follow REVIEWER_BRIEF.md in this folder; look at every screenshot; write verdict.json".
Give it only that folder, not the source code or the builder's summary.

## slot

Each Chromium uses roughly 200-500 MB; dev servers use more. When several members check pages at once a small box runs
out of memory and everything fails at the same time. Every `organism browser` command (and `doctor` and the smoke test) takes a slot from a shared pool
first (`BROWSER_SLOTS`, default 2) and waits while available memory is under `BROWSER_MIN_FREE_MB` (default 700). A
slot is a file holding the owner's process id; slots of dead processes are reclaimed. The pool lives in
`<organism>/.organism/slots/browser` (or a per-user temp directory outside an organism), so every member shares it.

`organism browser slot run [--server "COMMAND" --port PORT] -- COMMAND` puts your own test commands (a Playwright
test suite, a script) in the same queue and, with `--server`, starts a dev server only for the length of the test,
waits until it answers, and stops its whole process group afterwards, also when `slot run` itself is interrupted
(Ctrl-C or SIGTERM stop the command's and the server's whole process groups and wait for them to exit, then free the
slot; exit 128 + signal number). The command runs in its own process group, so it cannot read from the terminal. It
refuses to start a second server on a port that already answers.

## What is not here

- No browser binaries in the repository or the Mac app. `organism browser setup` downloads them on first use. On a
  Mac (and on Linux without Node.js, or with `--pinned`) it fetches Node.js, `playwright-core` and Chrome Headless
  Shell itself, each refused unless its sha256 matches `lib/install/browser.lock`, into the data folder
  (`~/.local/share/seedling/browser`); no Node.js, npm or Homebrew needed. On Linux with Node.js it runs `npm ci`
  (`package-lock.json`, integrity-checked) and Playwright's own installer. `BROWSER_CHROMIUM_PATH` uses a system
  Chromium/Chrome instead. What works on a Mac: [MAC_CAPABILITIES.md](MAC_CAPABILITIES.md).
- No site URLs, accounts or saved sessions. Route lists, flows and storage states are yours and stay in your
  organism.
- Server-side checks (database rows, email delivery) are your `--after` command: they depend on your stack.
