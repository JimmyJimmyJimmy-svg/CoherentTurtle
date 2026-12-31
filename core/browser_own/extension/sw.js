// Coherent Turtle browser extension (0.2 milestone B). Talks only to Turtle's native host (Native Messaging, stdio, no
// network port) and works only in tabs it opened itself, kept in its own "Turtle" tab group. Every action on a page
// goes through chrome.debugger, so Chrome shows its own "started debugging this browser" bar while Turtle drives.
// It has no permission for cookies, history, saved passwords or other tabs' pages.
//
// Two phases for every step (review 020 B1-B4): "inspect" finds the element and describes it (what it really is:
// tag, type, text, form, link) without touching it; Turtle's broker decides on THAT description; "act" finds the
// element again, checks it is the same one and that the tab is still on the site the broker approved, then acts.
// Page scripts cannot interfere: finding and acting run in an isolated JavaScript world (the page's own overrides of
// querySelector, click, etc. are not visible there).
const HOST = "to.organism.turtle.browser";
const GROUP_TITLE = "Turtle";
let port = null;
const owned = new Set();      // tab ids Turtle opened (only these are ever driven)
const attached = new Set();
const worlds = new Map();     // tabId -> {frameId, contextId}
let groupId = null;
let queue = Promise.resolve();   // commands run strictly one after another (no step can use another's element)

function reply(id, obj) { try { port && port.postMessage({ ...obj, id }); } catch (e) { /* host gone */ } }

async function ensureGroup(tabId) {
  try {
    if (groupId !== null) { await chrome.tabs.group({ groupId, tabIds: [tabId] }); return; }
  } catch (e) { groupId = null; }
  groupId = await chrome.tabs.group({ tabIds: [tabId] });
  await chrome.tabGroups.update(groupId, { title: GROUP_TITLE, color: "green" });
}

async function ownTab(tabArg) {
  const id = tabArg === undefined || tabArg === null || tabArg === "" ? null : Number(tabArg);
  if (id !== null) {
    if (!owned.has(id)) throw new Error("that tab is not one Turtle opened");
    return id;
  }
  for (const t of [...owned].reverse()) {
    try { await chrome.tabs.get(t); return t; } catch (e) { owned.delete(t); }
  }
  const tab = await chrome.tabs.create({ url: "about:blank", active: false });
  owned.add(tab.id);
  await ensureGroup(tab.id);
  return tab.id;
}

async function attach(tabId) {
  if (attached.has(tabId)) return;
  await chrome.debugger.attach({ tabId }, "1.3");
  attached.add(tabId);
}

async function cdp(tabId, method, params) {
  await attach(tabId);
  return chrome.debugger.sendCommand({ tabId }, method, params || {});
}

// an isolated world in the tab's main frame (a new one after each navigation)
async function world(tabId) {
  const tree = await cdp(tabId, "Page.getFrameTree");
  const frameId = tree.frameTree.frame.id;
  const w = worlds.get(tabId);
  if (w && w.frameId === frameId && w.loaderId === tree.frameTree.frame.loaderId) return w.contextId;
  const r = await cdp(tabId, "Page.createIsolatedWorld", { frameId, worldName: "turtle", grantUniveralAccess: false });
  worlds.set(tabId, { frameId, loaderId: tree.frameTree.frame.loaderId, contextId: r.executionContextId });
  return r.executionContextId;
}

async function evaluate(tabId, expression) {
  const contextId = await world(tabId);
  const r = await cdp(tabId, "Runtime.evaluate", { expression, contextId, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error("a step could not run on this page");   // never page-controlled text
  return r.result ? r.result.value : undefined;
}

async function waitLoad(tabId, ms) {
  const end = Date.now() + (ms || 30000);
  while (Date.now() < end) {
    try { if ((await evaluate(tabId, "document.readyState")) === "complete") return; } catch (e) { /* navigating */ }
    await new Promise(r => setTimeout(r, 300));
  }
}

// after tabs.update: wait until the navigation has started (or the tab is already elsewhere). Until then the old page
// (a new tab's blank page) still reads "complete", and a read returned it as "moved" (Windows CI run 52126915833: the
// first read of a turn failed, its retry worked)
async function navigated(tabId, before, target) {
  const strip = u => String(u || "").split("#")[0];
  // the same page: Chrome reloads it (a fragment-only change does not): wait briefly for the reload to begin
  const same = target !== undefined && strip(target) === strip(before);
  const end = Date.now() + (same ? 1000 : 5000);
  while (Date.now() < end) {
    try {
      const x = await chrome.tabs.get(tabId);
      if (x.status === "loading" || (!same && x.url !== before && !x.pendingUrl)) return;
    } catch (e) { return; }
    await new Promise(r => setTimeout(r, 100));
  }
}

async function where(tabId) {
  const t = await chrome.tabs.get(tabId);
  return { url: t.url, title: t.title, tab: tabId };
}

function siteOf(u) {
  try { const x = new URL(u); return (x.protocol === "http:" || x.protocol === "https:") ? x.hostname.toLowerCase().replace(/\.$/, "") : null; }
  catch (e) { return null; }
}

// find an element (exact names only: review 020 B3) and describe what it really is. Runs in the isolated world.
const FIND = `(spec) => {
  const path = e => { const p = []; for (let x = e; x && x.parentElement; x = x.parentElement) {
      p.unshift(x.tagName.toLowerCase() + ":" + [...x.parentElement.children].indexOf(x)); } return p.join("/"); };
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const label = e => (e.getAttribute("aria-label") || e.innerText || e.value || e.title || e.alt || "").trim().replace(/\\s+/g, " ").toLowerCase();
  let e = null;
  if (typeof spec === "string") e = spec.startsWith("css=") ? document.querySelector(spec.slice(4)) : null;
  else if (spec.selector) e = document.querySelector(spec.selector);
  else if (spec.label) {
    const want = spec.label.trim().toLowerCase();
    for (const l of document.querySelectorAll("label")) {
      if (l.innerText.trim().toLowerCase() === want) { e = l.control || l.querySelector("input,textarea,select"); break; }
    }
    if (!e) e = [...document.querySelectorAll("input,textarea,select")].find(x => (x.getAttribute("aria-label") || "").trim().toLowerCase() === want) || null;
  } else if (spec.placeholder) e = [...document.querySelectorAll("[placeholder]")].find(x => x.getAttribute("placeholder") === spec.placeholder) || null;
  else if (spec.name) {
    const roles = { button: "button,[role=button],input[type=submit],input[type=button]", link: "a,[role=link]",
                    checkbox: "input[type=checkbox],[role=checkbox]", radio: "input[type=radio],[role=radio]",
                    textbox: "input,textarea,[role=textbox]" };
    const want = spec.name.trim().toLowerCase();
    const hits = [...document.querySelectorAll(roles[spec.role] || "*")].filter(x => vis(x) && label(x) === want);
    e = hits.length === 1 ? hits[0] : null;          // two elements with the same name: refuse, never guess
    if (hits.length > 1) return { found: false, why: "more than one element has that name" };
  }
  if (!e) return { found: false };
  window.__turtleEl = e;
  const f = e.form || e.closest("form");
  const tag = e.tagName.toLowerCase();
  const type = (e.getAttribute("type") || "").toLowerCase();
  const submits = (tag === "button" && (type === "" || type === "submit") && !!f) || (tag === "input" && (type === "submit" || type === "image"));
  const a = e.closest("a");
  return { found: true, tag, type, role: e.getAttribute("role") || "", text: label(e).slice(0, 200),
           name: (e.getAttribute("name") || "").toLowerCase(), id: (e.id || "").toLowerCase(),
           autocomplete: (e.getAttribute("autocomplete") || "").toLowerCase(), submits,
           form_action: f ? (e.getAttribute("formaction") || f.getAttribute("action") || "") : "",
           form_method: f ? (e.getAttribute("formmethod") || f.getAttribute("method") || "get").toLowerCase() : "",
           form_search: !!f && (f.getAttribute("role") === "search" || !!f.closest("[role=search]") ||
             !!f.querySelector("input[type=search], input[name=q], input[name=query], input[name=search], input[name=s], input[name=keywords]")),
           href: a ? (a.getAttribute("href") || "") : "", editable: !!e.isContentEditable,
           visible_text: (e.innerText || e.value || "").trim().replace(/\\s+/g, " ").slice(0, 200).toLowerCase(),
           aria: (e.getAttribute("aria-label") || "").trim().toLowerCase().slice(0, 200),
           fingerprint: [path(e), tag, type, e.id, e.getAttribute("name") || "", label(e),
                         (e.innerText || e.value || "").trim().replace(/\\s+/g, " ").slice(0, 120), submits ? "submit" : "",
                         a ? (a.getAttribute("href") || "") : "", f ? (f.getAttribute("action") || "") : ""].join("|") };
}`;

async function inspect(tabId, s) {
  const kind = Object.keys(s).find(k => k !== "note" && k !== "optional");
  const v = s[kind];
  if (["goto", "wait", "scroll", "press"].includes(kind)) return { found: true, tag: "", kind };
  const spec = kind === "fill" || kind === "select" || kind === "check" ? { ...v, value: undefined } : v;
  const d = await evaluate(tabId, `(${FIND})(${JSON.stringify(spec)})`);
  return { ...(d || { found: false }), kind };
}

async function act(tabId, s, expect) {
  const kind = Object.keys(s).find(k => k !== "note" && k !== "optional");
  const v = s[kind];
  if (kind === "goto") {
    const before = (await chrome.tabs.get(tabId)).url;
    await chrome.tabs.update(tabId, { url: v }); await navigated(tabId, before, v); await waitLoad(tabId); return "opened";
  }
  if (kind === "wait") { await new Promise(r => setTimeout(r, Math.min(10000, Number(v) || 500))); return "waited"; }
  if (kind === "scroll") { await evaluate(tabId, v === "top" ? "scrollTo(0,0)" : "scrollTo(0,document.body.scrollHeight)"); return "scrolled"; }
  if (kind === "press") {
    for (const type of ["keyDown", "keyUp"]) await cdp(tabId, "Input.dispatchKeyEvent", { type, key: v, code: v });
    return "pressed " + v;
  }
  const d = await inspect(tabId, s);                  // the same element the broker approved, or nothing
  if (!d.found || d.fingerprint !== expect) throw new Error("the page changed since Turtle looked: nothing was done");
  if (kind === "fill" && !(d.tag === "input" || d.tag === "textarea" || d.editable)) throw new Error("that is not a text field");
  if (kind === "select" && d.tag !== "select") throw new Error("that is not a list to choose from");
  if (kind === "check" && !(d.type === "checkbox" || d.type === "radio")) throw new Error("that is not a tick box");
  const value = JSON.stringify(String((v && v.value) ?? ""));
  if (kind === "click" || kind === "hover") {
    // find, compare and click in ONE evaluation: the page cannot change the element in between (review 020 r3 N4)
    if (kind === "click") {
      const spec = JSON.stringify(v);
      const okc = await evaluate(tabId, `(() => { const d = (${FIND})(${spec}); if (!d.found || d.fingerprint !== ${JSON.stringify(expect)}) return false; window.__turtleEl.click(); return true; })()`);
      if (!okc) throw new Error("the page changed since Turtle looked: nothing was done");
    }
    await waitLoad(tabId, 15000);
    return kind === "click" ? "clicked" : "hovered";
  }
  if (kind === "fill") {
    await evaluate(tabId, `(() => { const e = window.__turtleEl; e.focus(); e.value = ${value};
      e.dispatchEvent(new Event("input", {bubbles: true})); e.dispatchEvent(new Event("change", {bubbles: true})); })()`);
    return "filled";
  }
  if (kind === "select") {
    await evaluate(tabId, `(() => { const e = window.__turtleEl; e.value = ${value}; e.dispatchEvent(new Event("change", {bubbles: true})); })()`);
    return "selected";
  }
  if (kind === "check") { await evaluate(tabId, "(() => { const e = window.__turtleEl; if (!e.checked) e.click(); })()"); return "checked"; }
  throw new Error("unknown step");
}

async function release(close) {
  for (const t of [...attached]) { try { await chrome.debugger.detach({ tabId: t }); } catch (e) { /* gone */ } }
  attached.clear();
  worlds.clear();
  if (!close) return;
  for (const t of [...owned]) { try { await chrome.tabs.remove(t); } catch (e) { /* gone */ } }
  owned.clear();
  groupId = null;
}

async function handle(m) {
  try {
    if (m.cmd === "stop") { await release(true); return reply(m.id, { ok: true, stopped: true }); }
    if (m.cmd === "release") { await release(false); return reply(m.id, { ok: true }); }
    if (m.cmd === "tabs") {
      const out = [];
      for (const t of owned) { try { out.push(await where(t)); } catch (e) { owned.delete(t); } }
      return reply(m.id, { ok: true, tabs: out, attached: attached.size });
    }
    if (m.cmd === "close") {
      const t = await ownTab(m.tab);
      try { await chrome.debugger.detach({ tabId: t }); } catch (e) { /* not attached */ }
      attached.delete(t); owned.delete(t); worlds.delete(t);
      await chrome.tabs.remove(t);
      return reply(m.id, { ok: true, closed: t });
    }
    const t = await ownTab(m.tab);
    if (m.cmd === "where") return reply(m.id, { ok: true, ...(await where(t)) });
    // every command below names the site the broker approved: the tab must still be there (or, for read/goto, end
    // there); otherwise nothing is returned and the broker asks again
    if (m.cmd === "read") {
      const before = (await chrome.tabs.get(t)).url;
      await chrome.tabs.update(t, { url: m.url });
      await navigated(t, before, m.url);
      await waitLoad(t);
      const w = await where(t);
      if (siteOf(w.url) !== m.site) return reply(m.id, { ok: false, moved_to: w.url });
      const max = Math.max(100, Math.min(200000, Number(m.max_chars) || 40000));
      const text = await evaluate(t, `document.body ? document.body.innerText.slice(0, ${max}) : ""`);
      return reply(m.id, { ok: true, ...w, text });
    }
    const here = await where(t);
    if (m.cmd === "inspect") {
      if (siteOf(here.url) !== m.site && !(m.step && "goto" in m.step)) return reply(m.id, { ok: false, moved_to: here.url });
      return reply(m.id, { ok: true, ...here, element: await inspect(t, m.step || {}) });
    }
    if (m.cmd === "act") {
      const isGoto = m.step && "goto" in m.step;
      if (!isGoto && siteOf(here.url) !== m.site) return reply(m.id, { ok: false, moved_to: here.url });
      const did = await act(t, m.step || {}, m.fingerprint);
      const w = await where(t);
      return reply(m.id, { ok: true, did, ...w, landed: siteOf(w.url) });
    }
    reply(m.id, { ok: false, error: "unknown command" });
  } catch (e) {
    reply(m.id, { ok: false, error: String(e && e.message || e).slice(0, 200) });
  }
}

// the person closed a Turtle tab, or pressed Cancel on Chrome's debugging bar: let go of it
chrome.tabs.onRemoved.addListener(t => { owned.delete(t); attached.delete(t); worlds.delete(t); });
chrome.debugger.onDetach.addListener(src => { if (src.tabId !== undefined) { attached.delete(src.tabId); worlds.delete(src.tabId); } });

function connect() {
  if (port) return;
  try {
    port = chrome.runtime.connectNative(HOST);
    port.onMessage.addListener(m => { if (m && m.cmd) queue = queue.then(() => handle(m)); });   // one at a time
    port.onDisconnect.addListener(() => { port = null; release(true); setTimeout(connect, 5000); });
    port.postMessage({ hello: chrome.runtime.id, version: chrome.runtime.getManifest().version });
  } catch (e) { setTimeout(connect, 5000); }
}
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();          // each start of this service worker (Chrome starts it for the events above)
