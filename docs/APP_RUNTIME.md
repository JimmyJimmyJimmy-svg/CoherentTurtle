# Apps that use Turtle's own AI

Turtle can build apps that use what Turtle itself runs on this machine: its text model, its picture model and its
headless browser. The person who asked for the app sets nothing up: no keys, no model server, no accounts. Turtle
serves the app on its own local address and the app's page talks to Turtle through a small script.

## Build one

1. Make the app a web app in its own folder, with `index.html` as its first page (plain HTML/CSS/JS is best: no build
   step, nothing to install).
   Design it first and use Turtle's bundled design kit (`<link rel="stylesheet" href="/_turtle/ui/turtle-ui.css">`):
   see [APP_DESIGN.md](APP_DESIGN.md). When the app works, `organism app review start <id>` has a separate session
   check how it looks.
2. Load the client in the page:

   ```html
   <script src="/_turtle/turtle.js"></script>
   ```

3. Use the parts:

   ```js
   const text = await turtle.chat("Write a one-line caption for a beach scene");            // the text model
   const reply = await turtle.chat([{role: "system", content: "You write storyboards."},
                                    {role: "user", content: "Scene 1: ..."}], {maxTokens: 300});
   await turtle.chatStream("Tell a short story", {onToken: t => out.textContent += t});   // word by word
   const pic = await turtle.image("storyboard frame, pencil sketch, a girl opens a door",   // the picture model
                                  {width: 768, height: 512, onStatus: s => note.textContent = s});
   img.src = pic.url;
   const page = await turtle.web.read("https://example.com");   // {url, title, text}       the browser
   const st = await turtle.status();   // which parts work now, and why not
   ```

   Every call returns a promise; a failure is an `Error` whose message is plain words: show it to the person in the
   page (never only in the console). Calls wait by themselves while Turtle starts its model or finishes another task;
   `onStatus` tells you why. Pictures take from about half a minute (a recent Mac) to many minutes (a computer without
   a graphics chip): show progress and keep the page usable while one is made.

4. Serve it:

   ```bash
   organism app add /absolute/path/to/the/app --name "Storyboard" --uses text,images
   ```

   It prints the app's address, e.g. `http://127.0.0.1:47810/`. `--uses` names only what the app needs
   (`text`, `images`, `web`). Running it again for the same folder updates the name and uses; the address stays.

5. Prove that it really calls Turtle before you finish, in a real browser, at that address (a flow that clicks
   each button that uses Turtle and waits for the answer):

   ```bash
   organism browser runtime --base http://127.0.0.1:47810 /
   organism browser flow flow.json --base http://127.0.0.1:47810      # click the button, wait for the result
   organism app calls <app id>                                          # the calls Turtle received from the app
   ```

6. End your last message with `Main result: http://127.0.0.1:47810/` so the owner's Open button opens the app.

## Rules

- Open the app only from its address. As a file (`file://`) it cannot reach Turtle.
- Never ask the owner to install a model server, get an API key or configure anything for the app: the parts above
  are already there. If `turtle.status()` says a part does not work (for example no picture model is turned on), the
  page says so in plain words, with what the owner can do in Turtle's Settings.
- Keep the app's data in the browser (`localStorage`, `IndexedDB`) or in files in the app's folder that you write
  while building it. The page cannot write files through Turtle.
- Pictures an app makes are kept by Turtle (up to 500 per app) and served at the `url` it returns.

## What an app can and cannot do

An app is treated as untrusted code: it may show text from web pages, which can try to talk the model into things.
So an app reaches only these three parts, and only through its own address:

- It cannot run commands, read files outside its folder, use Turtle's other commands, or see any key.
- Each app has its own address (port), so apps cannot read each other's answers.
- Calls need the app's access code, which the browser gets as a cookie with the app's page; a page from anywhere else
  cannot make the calls (other origins, other host names and preflight requests are refused).
- Web reads open only public internet addresses (never this computer or the local network).
- Limits per app: 30 text calls a minute, 20 pictures an hour, 20 web pages a minute; one at a time per kind.
- Paid models: when Turtle thinks with a model that is not on this machine, an app may use it only after the owner
  allows it with a daily token allowance (`organism app allow <id> paid --daily-tokens N`).
- What the access code protects against is web pages and other apps. A program on this computer, including a task
  Turtle runs, can open an app's address like a browser does and use the parts that app may use, within the same
  limits (and, for a paid model, the owner's daily allowance). A task can also build a new app: it starts with the
  parts it asks for switched on and shows in Settings. An app the owner removed cannot be added back by a task.
- The owner sees every app in Settings > Apps, switches each part on or off per app, or revokes an app (everything off
  and its access code replaced). The owner's own switches (Make pictures, Use a browser) apply to apps too.

## For the owner (commands)

`organism app list` · `organism app open <id>` · `organism app calls <id>` · `organism app set <id> text|images|web on|off`
· `organism app revoke <id>` · `organism app remove <id>` · `organism app token <id>` (an app's code, for your own
programs that call its address with `Authorization: Bearer <code>`).

HTTP, for programs: `POST /_turtle/v1/chat` (`{messages | prompt, max_tokens, temperature, json, stream}` -> an
OpenAI-style chat completion), `POST /_turtle/v1/images` (`{prompt, width, height, steps, seed}` -> `{id}`),
`GET /_turtle/v1/images/<id>` (`{status: waiting|making|done|failed, url, why}`), `POST /_turtle/v1/web/read`
(`{url}` -> `{url, title, text}`), `GET /_turtle/v1/status`. POSTs need the header `X-Turtle: 1`.
