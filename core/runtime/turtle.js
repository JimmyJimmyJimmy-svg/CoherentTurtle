/* turtle.js — use Turtle's own parts from an app Turtle serves (no keys, no servers, no setup).
 *
 *   <script src="/_turtle/turtle.js"></script>
 *   const text  = await turtle.chat("Describe a sunny beach in one sentence");          // Turtle's text model
 *   const text2 = await turtle.chat([{role: "system", content: "..."}, {role: "user", content: "..."}],
 *                                   {maxTokens: 400, json: false, onStatus: s => ...});
 *   await turtle.chatStream("Tell a story", {onToken: t => out.textContent += t});     // word by word
 *   const pic   = await turtle.image("a storyboard frame: ...", {width: 768, height: 512, onStatus: s => ...});
 *   img.src = pic.url;                                                                   // Turtle's picture model
 *   const page  = await turtle.web.read("https://example.com");  // {url, title, text}    Turtle's browser
 *   const st    = await turtle.status();   // {uses: {text: {works, why}, images: {...}, web: {...}}}
 *
 * Every call rejects with an Error whose message is plain words (show it to the person). Calls wait while Turtle
 * starts its model or finishes a task (onStatus tells why). Works only when the app is opened from its Turtle
 * address (http://127.0.0.1:PORT/), never from a file.
 */
(function () {
  "use strict";
  var BASE = "/_turtle/v1";
  var MAX_WAIT_MS = 10 * 60 * 1000;

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function fileProblem() {
    if (location.protocol === "file:")
      return new Error("Open this app from Turtle (Results > Open, or its address http://127.0.0.1:...), not as a file.");
    return null;
  }

  async function call(method, path, body, opts) {
    var fp = fileProblem(); if (fp) throw fp;
    opts = opts || {};
    var t0 = Date.now();
    for (;;) {
      var r;
      try {
        r = await fetch(BASE + path, {
          method: method, credentials: "same-origin",
          headers: method === "POST" ? {"Content-Type": "application/json", "X-Turtle": "1"} : {},
          body: method === "POST" ? JSON.stringify(body || {}) : undefined
        });
      } catch (e) {
        throw new Error("Turtle is not answering. Is Coherent Turtle running?");
      }
      if ((r.status === 503 || r.status === 429) && Date.now() - t0 < MAX_WAIT_MS) {
        var why = "";
        try { why = ((await r.json()).error || {}).message || ""; } catch (e) { /* not JSON */ }
        if (opts.onStatus) opts.onStatus(why || "waiting for Turtle");
        var ra = parseInt(r.headers.get("Retry-After") || "5", 10);
        await sleep(Math.min(30, Math.max(2, isNaN(ra) ? 5 : ra)) * 1000);
        continue;
      }
      if (opts.raw) return r;
      var j = null;
      try { j = await r.json(); } catch (e) { /* not JSON */ }
      if (!r.ok) throw new Error((j && j.error && j.error.message) || ("Turtle answered " + r.status));
      return j;
    }
  }

  function messagesOf(input, opts) {
    if (typeof input === "string") {
      var m = [];
      if (opts && opts.system) m.push({role: "system", content: String(opts.system)});
      m.push({role: "user", content: input});
      return m;
    }
    return input;
  }

  function chatBody(input, opts, stream) {
    opts = opts || {};
    var b = {messages: messagesOf(input, opts), max_tokens: opts.maxTokens || 1024, stream: !!stream};
    if (opts.temperature != null) b.temperature = opts.temperature;
    if (opts.json) b.json = true;
    if (opts.think === false || opts.think == null) b.think = false;    // quick answers by default
    if (opts.stop) b.stop = opts.stop;
    return b;
  }

  function textOf(j) {
    var c = j && j.choices && j.choices[0];
    var t = c && c.message && c.message.content;
    if (typeof t !== "string") throw new Error("Turtle's model gave no answer");
    return t.replace(/<think>[\s\S]*?<\/think>\s*/g, "").trim();
  }

  var turtle = {
    status: function () { return call("GET", "/status"); },

    chat: async function (input, opts) {
      var j = await call("POST", "/chat", chatBody(input, opts, false), opts);
      return textOf(j);
    },

    chatStream: async function (input, opts) {
      opts = opts || {};
      var r = await call("POST", "/chat", chatBody(input, opts, true), Object.assign({}, opts, {raw: true}));
      if (!r.ok) {
        var j = null; try { j = await r.json(); } catch (e) { /* */ }
        throw new Error((j && j.error && j.error.message) || ("Turtle answered " + r.status));
      }
      var ct = r.headers.get("Content-Type") || "";
      if (ct.indexOf("text/event-stream") < 0) { var t = textOf(await r.json()); if (opts.onToken) opts.onToken(t); return t; }
      var reader = r.body.getReader(), dec = new TextDecoder(), buf = "", all = "";
      for (;;) {
        var x = await reader.read();
        if (x.done) break;
        buf += dec.decode(x.value, {stream: true});
        var lines = buf.split("\n"); buf = lines.pop();
        for (var i = 0; i < lines.length; i++) {
          var ln = lines[i].trim();
          if (ln.indexOf("data:") !== 0) continue;
          var d = ln.slice(5).trim();
          if (d === "[DONE]") continue;
          try {
            var delta = JSON.parse(d).choices[0].delta || {};
            if (delta.content) { all += delta.content; if (opts.onToken) opts.onToken(delta.content); }
          } catch (e) { /* partial line */ }
        }
      }
      return all.replace(/<think>[\s\S]*?<\/think>\s*/g, "").trim();
    },

    image: async function (prompt, opts) {
      opts = opts || {};
      var b = {prompt: prompt};
      ["width", "height", "steps", "seed", "negative"].forEach(function (k) { if (opts[k] != null) b[k] = opts[k]; });
      var job = await call("POST", "/images", b, opts);
      var t0 = Date.now();
      for (;;) {
        var j = await call("GET", "/images/" + job.id, null, opts);
        if (j.status === "done") return {id: j.id, url: j.url, seconds: j.seconds};
        if (j.status === "failed") throw new Error(j.why || "the picture could not be made");
        if (opts.onStatus) opts.onStatus(j.status === "making"
          ? "making the picture" + (j.progress ? " (step " + j.progress.step + " of " + j.progress.steps + ")" : "")
          : (j.why || "waiting"));
        if (Date.now() - t0 > (opts.timeoutMs || 45 * 60 * 1000)) throw new Error("the picture is taking too long");
        await sleep(2000);
      }
    },

    web: {
      read: function (url, opts) {
        opts = opts || {};
        return call("POST", "/web/read", {url: url, screenshot: !!opts.screenshot}, opts);
      }
    }
  };
  window.turtle = turtle;
})();
