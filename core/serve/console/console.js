/* console.js: the seedling console. The Component class below is the design reference's logic class
 * (Seedling Console.dc.html), ported 1:1: renderVals() is unchanged except where a mock became a real call.
 * Its UPPERCASE seams read from the Store, which adapts the gateway's /api/v1 to the reference's shapes
 * (WIRING_GUIDE §2). Every change goes through one registry verb as the owner (WIRING_GUIDE §3); the organism's
 * files stay the only state. */
'use strict';
const { DCLogic } = window.dcLite;
/** member-written text: one plain line for lists and toasts (markers removed); full text renders as rich text */
const plainMd = (t, max) => window.seedMd.plain(String(t || ''), max);

// ------------------------------------------------------------------ store: gateway -> reference shapes
const minsSince = (iso) => { const t = Date.parse(iso || ''); return isNaN(t) ? 0 : Math.max(0, Math.round((Date.now() - t) / 60000)); };
const agoWords = (m) => m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.round(m / 60) + ' h ago' : Math.round(m / 1440) + ' d ago';
const agoShort = (m) => m < 60 ? m + 'm' : m < 1440 ? Math.round(m / 60) + 'h' : Math.round(m / 1440) + 'd';
/** the AI providers by pipe id (round 2: the owner reads 'AI provider', the CLI says 'pipe') */
const PROV_LABEL = { claude: 'Claude', codex: 'Codex', gemini: 'Gemini', antigravity: 'Antigravity', open: 'Open models' };
const PROV_IDS = ['claude', 'codex', 'gemini', 'antigravity', 'open'];
const readyInk = (r) => r === true ? 'var(--blue)' : r === false ? 'var(--red)' : 'var(--mute)';
const readyWord = (r) => r === true ? 'ready' : r === false ? 'not ready' : 'not checked';
const lc = (s) => String(s || '').toLowerCase().replace(/_/g, ' ');
/** seconds as people say them: '1 s', '45 s', '3 min', '2 h' (a 0.3 s session is not '1 min') */
const durWords = (sec) => { const x = Number(sec); if (!isFinite(x) || x < 0) return ''; return x < 1 ? 'under a second' : x < 60 ? Math.round(x) + ' s' : x < 3600 ? Math.round(x / 60) + ' min' : (x / 3600).toFixed(x < 36000 ? 1 : 0).replace(/\.0$/, '') + ' h'; };
/** the console's words: each member is 'a swarm', the whole organism is 'your swarms' (owner test round 1) */
const uiWords = (t) => String(t || '').replace(/\bmembers\b/g, 'swarms').replace(/\bmember\b/g, 'swarm').replace(/\bthe organism\b/g, 'your swarms').replace(/\borganism’s\b/g, 'swarms’');
const KIND_WORD = { TASK: 'task', REPORT: 'report', QUESTION: 'question', ESCALATION: 'problem', OWNER_ADJUDICATION: 'needs your decision',
  OWNER_ADJUDICATION_RESPONSE: 'your answer', HANDSHAKE: 'hello', SEED: 'setup', ACK: 'got it', INFO: 'note', RESULT: 'result', URGENT: 'urgent', FYI: 'for your information' };
const TEXT_KEYS = ['message', 'question', 'summary', 'result', 'text', 'note', 'answer', 'decision', 'task', 'first_task', 'description', 'title', 'direction', 'reason', 'status'];
/** a readable value: strings as they are, lists joined, objects as 'key: value; ...'; never raw JSON */
function human(v, depth) {
  depth = depth || 0;
  if (v == null) return '';
  if (typeof v === 'string') return v;
  if (typeof v === 'number' || typeof v === 'boolean') return String(v);
  if (Array.isArray(v)) return v.map(x => human(x, depth + 1)).filter(Boolean).join(', ');
  if (typeof v === 'object') {
    if (depth > 2) return '…';
    for (const k of ['label', 'title', 'name', 'text', 'message']) if (typeof v[k] === 'string' && Object.keys(v).length <= 3) return v[k];
    return Object.entries(v).filter(([k]) => !/^(id|uuid|sha|.*_sha|.*_id)$/i.test(k)).map(([k, x]) => lc(k) + ': ' + human(x, depth + 1)).join('; ');
  }
  return String(v);
}
/** the first plain sentence a message carries: its summary, else a text field of the payload (one level deep) */
function firstText(summary, p) {
  if (summary && String(summary).trim()) return String(summary).trim();
  p = p && typeof p === 'object' ? p : {};
  for (const k of TEXT_KEYS) if (typeof p[k] === 'string' && p[k].trim()) return p[k].trim();
  for (const v of Object.values(p)) if (v && typeof v === 'object' && !Array.isArray(v)) for (const k of TEXT_KEYS) if (typeof v[k] === 'string' && v[k].trim()) return (k === 'decision' ? 'decided: ' : '') + v[k].trim();
  for (const v of Object.values(p)) if (typeof v === 'string' && v.trim() && v.length < 400) return v.trim();
  return '';
}
const TYPE_WORD = { OWNER_ADJUDICATION: 'question', OWNER_ADJUDICATION_RESPONSE: 'answer', SEED: 'setup', HANDSHAKE: 'hello' };
const STATUS_WORD = { PENDING: 'pending', ACCEPTED: 'acknowledged', IN_PROGRESS: 'in progress', COMPLETED: 'done', FAILED: 'failed',
  ESCALATED: 'escalated', RETRY: 'retrying', DECIDED: 'decided', DEFERRED: 'later' };
const INPUT = { 'single-select': 'single', 'multi-select': 'multi', 'yes-no': 'yesno', 'approve-with-notes': 'approve', 'rank-order': 'rank', 'free-text': 'text' };
const PRESSURE = {
  failed_or_escalated_walls: (p) => p.count > 1 ? p.count + ' messages failed or escalated' : 'a message failed or was escalated',
  urgent_undelivered: () => 'an urgent message is waiting to be delivered',
  open_surprises: (p) => p.count > 1 ? p.count + ' open surprises' : 'an open surprise',
  stale_session: () => 'session has gone quiet',
};
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];

/** 'yes' / 'no' for a yes-no option, from its id and its label's first word; null when neither says or they disagree
 *  (e.g. id 'yes' with label "No problem, ship it": the console will not guess, the owner answers with the CLI) */
function yesNo(o) {
  if (!o) return null;
  const t = (v) => /^(y|yes|true)$/i.test(v) ? 'yes' : /^(n|no|false)$/i.test(v) ? 'no' : null;
  const byId = t(String(o.id || '').trim()), byLabel = t(String(o.label || '').trim().split(/[\s,.;:!]/)[0]);
  if (byId && byLabel && byId !== byLabel) return null;
  return byId || byLabel;
}
/** a yes-no question the console can answer: exactly one option means yes and exactly one means no */
function yesNoMappable(d) {
  const v = (d.options || []).map(yesNo);
  return v.filter(x => x === 'yes').length === 1 && v.filter(x => x === 'no').length === 1 && v.every(Boolean);
}

function actionLabel(verb, a) {
  const q = (t) => '“' + String(t || '').trim().slice(0, 800) + '”', m = a.member || '';
  return { water: 'water ' + m + ' — ' + q(a.task), urgent_send: 'urgent to ' + m + ' — ' + q(a.message), wind_down: 'wind down ' + m,
    stop: 'stop ' + m, write_wall: 'message to ' + a.to + ' — ' + q(a.message), speciate: 'create ' + a.name + ' — ' + q(a.binder),
    ack_wall: 'mark ' + a.path + ' ' + String(a.status || '').toLowerCase(), file_surprise: 'file a surprise — ' + q(a.direction) }[verb] || String(verb).replace(/_/g, ' ');
}

function section(md, title) {
  const lines = String(md || '').split('\n'), out = [];
  let on = false;
  for (const l of lines) {
    if (/^##\s/.test(l)) { if (on) break; on = l.replace(/^##\s+/, '').toLowerCase().startsWith(title); continue; }
    if (on) out.push(l);
  }
  return out.map(l => l.trim()).filter(l => l && !/^\(.*\)$/.test(l));
}

class Store {
  static empty() {
    return { loaded: false, members: [], decisions: [], walls: {}, traffic: [], fyi: [], artifacts: [], actions: [],
      settings: { autopilot_act: false }, lastDecisionLine: '',
      me: { orgName: '', identity: '', spendMonth: '—', since: '—', accessKey: '', connWord: '' } };
  }
  constructor(onData, onLive) {
    this.onData = onData; this.onLive = onLive;
    this.raw = null; this.detail = {}; this.full = {}; this.kept = {}; this.keepIds = new Set(); this.me = null;
  }
  start() {
    this.refresh(0);
    this.es = seedApi.stream((kind) => { if (kind === 'reset') this.refresh(0); else this.refresh(); }, (live) => this.onLive(live));
    this.clock = setInterval(() => this.emit(), 30000);           // ages move on
    this.poll = setInterval(() => this.refresh(), 120000);        // a safety net under the event stream
  }
  stop() { if (this.es) this.es.close(); clearInterval(this.clock); clearInterval(this.poll); clearInterval(this.tpoll); this.tpoll = null; clearTimeout(this.t); }
  async pollTurtle() {
    if (document.hidden || !this.raw) return;
    const [t, tt] = await Promise.all([seedApi.get('/turtle').catch(() => null), seedApi.get('/turtle/turns', { limit: 6 }).catch(() => null)]);
    if (t && t.mode === 'turtle') this.raw.turtle = t;
    if (tt && Array.isArray(tt.turns)) this.raw.tturns = tt.turns;
    this.emit();
  }
  refresh(delay) {
    clearTimeout(this.t);
    this.t = setTimeout(() => this.load().then(() => { this.fails = 0; }).catch((e) => {
      this.fails = (this.fails || 0) + 1;
      if (this.onError) this.onError(e && e.message ? e.message : 'your swarms did not answer', this.fails);
      this.refresh(Math.min(30000, 1000 * Math.pow(2, this.fails)));
    }), delay == null ? 250 : delay);
  }
  keepDecided(id) { this.keepIds.add(id); }
  async load() {
    const month = new Date(); month.setUTCDate(1); month.setUTCHours(0, 0, 0, 0);
    const since = month.toISOString().replace(/\.\d+Z$/, 'Z');
    const [snap, pend, walls, arts, settings, usageMonth, usageAll, me, acts, conn, turtle, tturns] = await Promise.all([
      seedApi.get('/snapshot'), seedApi.get('/decisions'), seedApi.get('/walls', { limit: 400 }),
      seedApi.get('/artifacts', { limit: 150 }), seedApi.get('/settings'), seedApi.get('/usage', { since }),
      seedApi.get('/usage'), this.me ? Promise.resolve(this.me) : seedApi.session(), seedApi.get('/actions').catch(() => null),
      seedApi.get('/connection', this.connFresh ? { refresh: true } : undefined).catch(() => null),
      seedApi.get('/turtle').catch(() => null), seedApi.get('/turtle/turns', { limit: 6 }).catch(() => null)]);
    // Coherent Turtle: the loop's resting/waiting states change without an event; poll only the turtle's own two reads
    // while it is on and the tab is visible (review S17)
    const tOn = !!(turtle && turtle.mode === 'turtle');
    if (tOn && !this.tpoll) this.tpoll = setInterval(() => this.pollTurtle(), 15000);
    if (!tOn && this.tpoll) { clearInterval(this.tpoll); this.tpoll = null; }
    this.connFresh = false;
    this.me = me;
    // full text for every open decision (question, options, recommendation); cached by path + status
    await Promise.all(pend.decisions.map(async (d) => {
      const k = d.path + '|' + d.status;
      if (this.full[d.path] && this.full[d.path].k === k) return;
      const r = await seedApi.get('/wall', { path: d.path }).catch(() => null);
      if (r && r.wall) this.full[d.path] = { k, wall: r.wall };
    }));
    // a failed /actions read keeps the last good list (never 'no proposals'), so open cards are not closed by mistake
    this.raw = { snap, pend, walls, arts, settings, usageMonth, usageAll, acts: acts || (this.raw && this.raw.acts) || { actions: [] }, actsOk: !!acts,
      conn: conn || (this.raw && this.raw.conn) || null,
      // a failed /turtle read keeps the last good copy, so pause/stop never vanish on one bad answer (review S17)
      turtle: turtle ? (turtle.mode === 'turtle' ? turtle : null) : (this.raw && this.raw.turtle) || null,
      tturns: tturns && Array.isArray(tturns.turns) ? tturns.turns : (this.raw && this.raw.tturns) || [] };
    this.emit();
    const open = Object.keys(this.detail);
    for (const id of open) this.loadMember(id, true);
  }
  async loadMember(id, quiet) {
    if (!/^[a-z][a-z0-9-]{0,23}$/.test(id)) return;
    const [d, h, l, ss] = await Promise.all([seedApi.get('/members/' + id).catch(() => null), seedApi.get('/members/' + id + '/handoff').catch(() => null),
      seedApi.get('/members/' + id + '/log').catch(() => null), seedApi.get('/members/' + id + '/sessions').catch(() => null)]);
    this.detail[id] = { d, handoff: h && h.text, log: l, sessions: ss && Array.isArray(ss.sessions) ? ss.sessions : null };
    if (!quiet || this.raw) this.emit();
  }
  async loadWall(path) {
    const r = await seedApi.get('/wall', { path }).catch(() => null);
    if (r && r.wall) { this.full[path] = { k: path + '|' + r.wall.status, wall: r.wall }; this.emit(); }
  }
  emit() { if (this.raw) this.onData(this.adapt()); }

  adapt() {
    const { snap, pend, walls, arts, settings, usageMonth, usageAll, acts, actsOk, conn, turtle, tturns } = this.raw;
    const byMember = {};
    for (const a of arts.artifacts) (byMember[a.by] = byMember[a.by] || []).push(a.path);
    const members = snap.members.map((m) => {
      const det = this.detail[m.id] || {}, live = m.session && m.session.live, ls = m.last_session;
      const u = (usageAll.members || {})[m.id];
      const status = live ? 'working' : m.signals && m.signals.dormant ? 'dormant' : 'idle';
      let session = 'not watered yet', activity = 'not watered yet', last = null;
      if (live) { const n = minsSince(m.session.started_at); session = 'working · started ' + agoWords(n); activity = 'watered ' + agoWords(n); }
      const liveTask = live && m.session.task ? String(m.session.task) : '';
      const shapeS = (x) => {
        const n = minsSince(x.ended_at || x.started_at), o = x.outcome && x.outcome.kind ? x.outcome : null;
        const okRun = o ? o.kind === 'ok' : x.rc === 0, dur = x.seconds != null ? durWords(x.seconds).replace(/ /g, '\u00a0') : '';
        return { ok: okRun, failed: !okRun && (o ? o.kind !== 'unknown' : x.rc != null), kind: o ? o.kind : x.rc === 0 ? 'ok' : 'unknown',
          head: (okRun ? 'finished ' : x.rc == null && !o ? 'ended ' : 'failed ') + agoWords(n) + (dur ? ' · lasted\u00a0' + dur : ''),
          text: o ? o.text : okRun ? 'the session finished' : 'the session ended with an error', detail: o ? o.detail : '', agent: o && o.agent ? o.agent : '',
          // outcomes recorded before round 2 point at the old banner; say where connecting happens now
          next: o ? String(o.next || '').replace(' (see the banner at the top)', ' in settings > AI providers') : '',
          startedAt: x.started_at, endedAt: x.ended_at, mins: n, task: x.task ? String(x.task) : '', result: x.result ? String(x.result) : '' };
      };
      if (ls && (ls.ended_at || ls.started_at)) {
        last = shapeS(ls); const n = last.mins, okRun = last.ok;
        if (!live) { session = last.head; activity = (okRun ? 'last worked ' : 'failed ') + agoWords(n); }
      }
      if (status === 'dormant') { session = lc(m.status); activity = lc(m.status); }
      const focus = plainMd(section(det.handoff, 'focus').join('\n'), 600);
      const next = section(det.handoff, 'next').map(l => plainMd(l.replace(/^(\d+[.)]|[-*])\s*/, ''), 400)).filter(Boolean).slice(0, 3);
      const lr = det.log && det.log.result;
      const logText = lr && lr.result ? lr.result : det.log && det.log.items && det.log.items.length ? String(det.log.items[det.log.items.length - 1].text || '') : '';
      // every recent session (newest first); until that list loads, the last one from the snapshot
      const sessions = det.sessions ? det.sessions.map(shapeS) : last ? [last] : [];
      return { name: m.id, parent: m.parent || null, sessions, binder: String(m.binder || '').replace(/\.$/, '') || '—', status, session, last, liveTask, pipe: String(m.pipe || 'claude').split(':')[0], pipeFull: String(m.pipe || 'claude'), pipeChoice: String(m.pipe_choice || 'default'), pipeLocked: !!m.pipe_locked,
        sessionStartedAt: live ? m.session.started_at : null,
        usualSessionMin: u && u.sessions ? Math.max(5, Math.round(u.seconds / u.sessions / 60)) : 40,
        pressure: (m.pressure || []).map(p => (PRESSURE[p.kind] || (() => lc(p.kind)))(p)),
        focus: focus || '—', next, activity,
        outputs: (byMember[m.id] || []).slice(0, 4), log: logText ? logText.slice(0, 320) : (det.log ? 'no session log yet.' : '…'), logFull: logText || '' };
    });
    const W = {};
    for (const w of walls.walls) {
      const f = this.full[w.path] && this.full[w.path].wall;
      W[w.path] = this.wallShape(w, f);
    }
    for (const p of Object.keys(this.full)) if (!W[p]) { const f = this.full[p].wall; W[p] = this.wallShape({ path: p, source: f.source, target: f.target, type: f.type, status: f.status, created_at: f.created_at, summary: (f.payload || {}).question || (f.payload || {}).message }, f); }
    const decisions = [];
    for (const d of pend.decisions) {
      const f = this.full[d.path];
      if (f) decisions.push(this.decisionShape(d, f.wall));
    }
    for (const id of this.keepIds) {               // answered here: keep the card as "recorded" until reload
      if (!decisions.find(x => x.id === id) && this.kept[id]) decisions.push(this.kept[id]);
    }
    for (const d of decisions) this.kept[d.id] = d;
    const lastAns = walls.walls.filter(w => w.source === 'owner' && w.type === 'OWNER_ADJUDICATION_RESPONSE').sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))[0];
    const tm = usageMonth.total || {}, cost = Number(tm.cost_usd_reported || 0);
    const created = new Date(Date.parse(snap.organism && snap.organism.created_at || ''));
    const host = location.hostname;
    return {
      loaded: true, members, walls: W, decisions, conn, turtle, tturns, defaultPipe: (snap.organism && snap.organism.default_pipe) || 'claude',
      traffic: this.traffic(walls.walls),
      fyi: pend.fyi.map(f => ({ id: f.path, from: f.source, text: plainMd(f.summary, 140) || lc(f.type), age: agoShort(minsSince(f.created_at)) })),
      artifacts: arts.artifacts.map(a => ({ id: a.id, by: a.by, title: a.title, path: a.path, kind: a.kind, mins: minsSince(a.created_at), isNew: a.is_new, summary: a.summary || a.path })),
      settings: { autopilot_act: !!settings.autopilot_act },
      actions: (acts.actions || []).filter(a => a.status === 'PROPOSED' && a.command && a.command_sha), actionsFresh: actsOk,
      lastDecisionLine: lastAns ? 'last decision ' + agoShort(minsSince(lastAns.created_at)) + ' ago · answered ' + lastAns.target : 'no decisions answered yet',
      me: { orgName: (snap.organism && snap.organism.name) || 'your swarms', identity: (this.me && this.me.name) || 'owner',
        spendMonth: !tm.sessions || tm.unreported_sessions >= tm.sessions ? '—' : (tm.unreported_sessions ? '≥ ' : '') + '$' + (cost < 10 ? cost.toFixed(2) : Math.round(cost)),
        since: isNaN(created) ? '—' : MONTHS[created.getUTCMonth()] + ' ' + created.getUTCFullYear(),
        accessKey: 'sdl_' + ((this.me && this.me.scope) || 'o')[0] + '_•••••• · ' + ((this.me && this.me.name) || ''),
        connWord: host === 'localhost' || /^127\./.test(host) || host === '[::1]' ? 'local' : 'live' },
    };
  }
  /** messages between two members in the last hour, both directions on one curve (WIRING_GUIDE traffic?window=1h) */
  traffic(rows) {
    const pairs = {};
    for (const w of rows) {
      if (minsSince(w.updated_at || w.created_at) > 60 || w.source === 'owner' || w.target === 'owner' || w.source === w.target) continue;
      const k = [w.source, w.target].sort().join('|');
      if (!pairs[k]) pairs[k] = [w.source, w.target, 0];
      pairs[k][2] += 1;
    }
    return Object.values(pairs);
  }
  static reason(out) {
    const line = uiWords(String(out || '').split('\n').map(l => l.replace(/^\[organism\]\s*(error:)?\s*/, '').trim()).filter(Boolean).pop() || 'failed');
    return line.length > 140 ? line.slice(0, 140).replace(/\s+\S*$/, '') + '…' : line;
  }
  wallShape(w, f) {
    const p = (f && f.payload && typeof f.payload === 'object') ? f.payload : {};
    const payload = [], files = [];
    for (const [k, v] of Object.entries(p)) {
      if (['message', 'question', 'options', 'context', 'input_type'].includes(k)) continue;
      if (/file|path|evidence/i.test(k)) { [].concat(v).forEach(x => { if (typeof x === 'string') files.push(x); }); continue; }
      if (/^(id|uuid|.*_sha|.*_id|schema)$/i.test(k)) continue;
      const val = human(v);
      if (val && payload.length < 8) payload.push([lc(k), val.slice(0, 4000)]);
    }
    const ctx = p.context && typeof p.context === 'object' ? p.context : {};
    (ctx.wall_references || []).forEach(r => { if (r && typeof r.path === 'string') files.push(r.path); });
    const toOwner = w.target === 'owner';
    const status = toOwner && w.status === 'PENDING' ? 'waiting on you' : STATUS_WORD[w.status] || lc(w.status);
    const history = f && Array.isArray(f.history) ? f.history.map(h => {
      const who = h.by && h.by !== w.source ? ' by ' + (h.by === 'owner' || /^owner/.test(h.by) ? 'you' : h.by) : '';
      const what = h.status === 'PENDING' && h.by === w.source ? 'written' : (STATUS_WORD[h.status] || lc(h.status)) + who;
      return [toOwner && h.status === 'PENDING' ? 'in your decisions' : what, agoWords(minsSince(h.at))];
    }) : [['written', agoWords(minsSince(w.created_at))]];
    // the owner's own answer reads as an answer, not as the instructions the member gets with it
    const resp = w.type === 'OWNER_ADJUDICATION_RESPONSE' && p.response && typeof p.response === 'object' ? p.response : null;
    const answer = resp ? human(resp.decision) + (resp.notes ? ' · notes: ' + human(resp.notes) : '') : '';
    const line = resp ? 'you answered: **' + answer + '**\n\n> ' + String(p.question || '') : firstText(f ? '' : w.summary, p) || firstText(w.summary, {});
    const inReply = (f && (f.in_reply_to || p.in_reply_to)) || '';
    return { id: (f && f.id) || '', inReply: typeof inReply === 'string' ? inReply : '', full: String(line || ''), loaded: !!f, answer,
      question: String(p.question || (['OWNER_ADJUDICATION', 'OWNER_ADJUDICATION_RESPONSE'].includes(w.type) ? w.summary || '' : '')),
      from: w.source, to: w.target, type: TYPE_WORD[w.type] || lc(w.type), kindWord: KIND_WORD[w.type] || lc(w.type), rawType: w.type, rawStatus: w.status, status, mins: minsSince(w.created_at), at: Date.parse(w.created_at || '') || 0,
      text: plainMd(line, 600) || KIND_WORD[w.type] || lc(w.type), payload, files: files.slice(0, 8), history };
  }
  decisionShape(row, wall) {
    const p = wall.payload || {}, input = INPUT[p.input_type] || 'text';
    let options = (Array.isArray(p.options) ? p.options : []).filter(o => o && o.id).map(o => ({ id: String(o.id), label: String(o.label || o.id), detail: String(o.description || '') }));
    if (input === 'yesno' && options.length < 2) options = [{ id: 'yes', label: 'yes' }, { id: 'no', label: 'no' }];
    if (input === 'approve') options = [{ id: 'approve', label: 'approve' }, { id: 'changes', label: 'ask for changes' }];
    const recs = (Array.isArray(p.options) ? p.options : []).filter(o => o && o.recommended).map(o => String(o.id));
    const ctx = typeof p.context === 'string' ? { background: p.context } : (p.context || {});
    let deferred = false;
    if (row.status === 'DEFERRED') {
      const h = (wall.history || []).filter(x => x.status === 'DEFERRED').pop();
      deferred = !h || minsSince(h.at) < 20 * 60;
    }
    return { id: row.path, from: row.source, urgency: ['critical', 'elevated', 'routine'].includes(p.urgency) ? p.urgency : 'routine',
      mins: minsSince(row.created_at), question: String(p.question || row.summary || ''),
      context: String(ctx.background || ''), refs: (ctx.wall_references || []).map(r => r && r.path).filter(Boolean),
      rec: { option: input === 'multi' ? (recs.length ? recs : null) : input === 'approve' ? null : recs[0] || null, why: String(p.recommendation || '') },
      blocked: (p.blocked_dispatches || []).map(String), input, options, deferred };
  }
}

class Component extends DCLogic {
  // ---- seams (WIRING_GUIDE §2): the reference's UPPERCASE mock fields, now read from the gateway through the
  // store (adapter below). Same shapes, so renderVals() stays the reference's view-model.
  get MEMBERS() { return this.state.D.members; }
  get DECISIONS() { return this.state.D.decisions; }
  get WALLS() { return this.state.D.walls; }
  get TRAFFIC() { return this.state.D.traffic; }
  get FYI() { return this.state.D.fyi; }
  get ARTIFACTS() { return this.state.D.artifacts; }
  PROMPTS = ['what changed since yesterday?', 'what\u2019s stuck?', 'what\u2019s waiting on me?'];

  state = { theme: null, view: null, panel: null, members: null, decided: {}, deferred: {}, expanded: {}, ans: {}, fyiAcked: false,
    chat: [], chatInput: '', chatBusy: false, conOpen: false, hover: null, toast: null, autopilot: false, settingsOpen: false, liveOpen: false, artSeen: {}, artOpen: null, artNewOnly: false,
    payloadOpen: false, compose: null, composeText: '', W: 1200, H: 800,
    starting: {}, connOpen: false, renaming: false, renameText: '', feedAll: false, thread: null, setupOpen: false, partOpen: {},
    sheet: null, prov: null, provLoading: false, provEdit: null, provVal: '', provBusy: {}, signin: null, provFor: null,
    keys: null, keysLoading: false, keyName: '', keyScope: 'owner', keyMade: null, keyCopied: '', keyConfirm: null, keyBusy: false,
    D: Store.empty(), live: false };

  componentDidMount() {
    this._esc = (e) => { if (e.key !== 'Escape') return; const S = this.state; if (S.sheet) this.closeSheet(); else if (S.liveOpen) this.setState({ liveOpen: false }); else if (S.settingsOpen) this.setState({ settingsOpen: false, renaming: false }); else if (S.thread) this.threadBack(); else if (S.panel) this.setState({ panel: null, compose: null }); };
    document.addEventListener('keydown', this._esc);
    this._pop = () => { if (this.state.thread) this.onPop(); };
    window.addEventListener('popstate', this._pop);
    const p = this.props;
    const panel = p.dock === 'member' && p.dockId ? { kind: 'member', id: p.dockId } : null;
    let theme = null;
    try { theme = localStorage.getItem('seedling.theme'); } catch (e) { theme = null; }
    this.setState({ panel, settingsOpen: p.dock === 'settings', theme: theme === 'light' || theme === 'dark' ? theme : null });
    this.store = new Store((D) => { this.setState(s => ({ D, members: D.members.map(m => ({ ...m })), autopilot: D.settings.autopilot_act, loadErr: null, toast: s.D.loaded ? s.toast : null })); this.mergeProposals(D.actions, D.actionsFresh); this.watchSessions(D); },
      (live) => this.setState({ live }));
    this.store.onError = (msg, n) => {
      this.setState({ loadErr: msg });
      clearTimeout(this._tt);
      this.setState({ toast: { text: 'can’t load your swarms: ' + msg + ' · retrying', dot: 'var(--red)' } });
      if (this.state.D.loaded) this._tt = setTimeout(() => this.setState({ toast: null }), 2600);   // stays up until the first load works
    };
    this._tt = setTimeout(() => { if (!this.state.D.loaded && !this.state.toast) this.setState({ toast: { text: 'loading your swarms…', dot: 'var(--ink2)' } }); }, 1200);
    this.store.start();
    if (p.dock === 'wall' && p.dockId) this.openThread({ kind: 'wall', id: p.dockId });   // a deep link to one message
  }
  componentWillUnmount() { document.removeEventListener('keydown', this._esc); window.removeEventListener('popstate', this._pop); if (this._ro) this._ro.disconnect(); clearTimeout(this._tt); clearTimeout(this._ct); if (this.store) this.store.stop(); }
  componentDidUpdate(pp, ps) {
    if (this._chatEl && this._chatLen !== this.state.chat.length) { this._chatLen = this.state.chat.length; this._chatEl.scrollTop = this._chatEl.scrollHeight; }
    const p = this.state.panel;
    if (p && p !== (ps && ps.panel) && this.store) { if (p.kind === 'member') this.store.loadMember(p.id); else this.store.loadWall(p.id); }
    if (this.theme() !== (ps && ps.theme ? ps.theme : null)) { try { if (this.state.theme) localStorage.setItem('seedling.theme', this.state.theme); } catch (e) { /* private mode */ } }
  }
  /** run a registry verb as the owner; toast the failure; returns the result or null */
  async act(verb, args, okText, dot) {
    try {
      const r = await seedApi.call(verb, args);
      if (r && r.ok === false) { this.toast(verb.replace(/_/g, ' ') + ' failed: ' + Store.reason(r.output), 'var(--red)'); this.store.refresh(0); return null; }
      if (okText) this.toast(okText, dot);
      this.store.refresh();
      return r || {};
    } catch (e) { this.toast(e.message || 'failed', 'var(--red)'); this.store.refresh(0); return null; }
  }
  isDeferred(d) { return !!(this.state.deferred[d.id] || d.deferred); }
  drawnAncestor(n, pos) { let m = this.member(n); while (m && m.parent && !pos[m.parent]) m = this.member(m.parent); return m && m.parent; }
  rootName() { const r = this.MEMBERS.find(m => !m.parent); return r ? r.name : 'root'; }

  theme() { return this.state.theme || this.props.theme || 'dark'; }
  view() { return this.state.view || this.props.view || 'lattice'; }
  narrow() { const m = this.props.mobile || 'auto'; return m === 'on' || (m === 'auto' && this.state.W < 760); }
  member(n) { return this.dress((this.state.members || this.MEMBERS).find(m => m.name === n)); }
  /** a swarm just watered from here shows as working ('starting…') until its session shows up or ends */
  dress(m) { return m && this.state.starting[m.name] && m.status !== 'working' ? { ...m, status: 'working', starting: true, session: 'starting a session…' } : m; }
  /** the agent this swarm runs on is known to be not signed in (the console then explains instead of watering) */
  connBlocked(m) { const c = this.state.D.conn, a = c && c.agents && m && c.agents[m.pipe || 'claude']; return !!(a && a.connected === false); }
  agentWord(m) { return PROV_LABEL[(m && m.pipe) || 'claude'] || 'the AI provider'; }
  /** settings sheet: AI providers and access keys (round 2). Values typed here go to the server once and are wiped
   * from the page's state right after; nothing the server stores is ever read back. */
  openSheet(tab, focus) {
    this.setState({ sheet: tab, settingsOpen: false, liveOpen: false, connOpen: false }); if (tab === 'keys') this.loadKeys();
    else this.loadProv(true).then(() => { if (!focus) return; const el = document.getElementById('prov-' + focus); if (el) el.scrollIntoView({ block: 'start', behavior: 'smooth' }); });
  }
  closeSheet() { this.setState({ sheet: null, provEdit: null, provVal: '', keyMade: null, keyCopied: '', keyConfirm: null, signin: this.state.signin && this.state.signin.url ? this.state.signin : null }); }
  loadProv(refresh) {
    if (!this.state.prov) this.setState({ provLoading: true });
    return seedApi.get('/providers', refresh ? { refresh: true } : undefined).then(p => this.setState({ prov: p, provLoading: false }))
      .catch(e => { this.setState({ provLoading: false }); this.toast('could not read the AI providers: ' + e.message, 'var(--red)', 8000); });
  }
  provChanged() { this.store.connFresh = true; this.store.refresh(0); return this.loadProv(true); }
  busy(k, v) { this.setState(s => ({ provBusy: { ...s.provBusy, [k]: v } })); }
  saveCred(p, f) {
    const v = (this.state.provVal || '').trim();
    if (!v) return this.toast('paste the ' + f.label + ' first');
    this.busy('save:' + f.name, true);
    seedApi.post('/providers/credential', { provider: p.id, name: f.name, value: v }).then(() => {
      this.setState({ provEdit: null, provVal: '' });
      const all = p.fields.every(x => x.name === f.name || x.set);
      this.toast(p.label + ': ' + f.label + ' saved' + (all ? '; testing it now…' : ''), 'var(--blue)', 5000);
      return this.provChanged().then(() => { if (all) this.testProv(p); });
    }).catch(e => this.toast('not saved: ' + e.message, 'var(--red)', 9000)).finally(() => this.busy('save:' + f.name, false));
  }
  removeCred(p, f) {
    seedApi.post('/providers/credential/remove', { provider: p.id, name: f.name }).then(() => {
      this.setState({ provEdit: null, provVal: '' }); this.toast(p.label + ': ' + f.label + ' removed', 'var(--ink2)', 5000); return this.provChanged();
    }).catch(e => this.toast('not removed: ' + e.message, 'var(--red)', 9000));
  }
  testProv(p) {
    this.busy('test:' + p.id, true);
    seedApi.post('/providers/test', { provider: p.id }).then(r => {
      if (r.passed) this.toast(p.label + ' works: the test call went through', 'var(--blue)', 6000);
      else this.toast(p.label + ' test failed: ' + r.reason, 'var(--red)', 10000);
      return this.provChanged();
    }).catch(e => this.toast('could not test: ' + e.message, 'var(--red)', 9000)).finally(() => this.busy('test:' + p.id, false));
  }
  signStart() {
    this.busy('sign', true);
    seedApi.post('/providers/claude/signin', {}).then(r => this.setState({ signin: { url: r.url, code: '', err: '' } }))
      .catch(e => this.setState({ signin: { url: null, code: '', err: 'could not start the sign-in: ' + e.message } })).finally(() => this.busy('sign', false));
  }
  signFinish() {
    const si = this.state.signin || {}, code = (si.code || '').trim();
    if (!code) return this.setState({ signin: { ...si, err: 'paste the code from the sign-in page first' } });
    this.busy('sign', true);
    seedApi.post('/providers/claude/signin/finish', { code }).then(r => {
      if (r.signed_in) { this.setState({ signin: null }); this.toast('Claude is connected; your swarms can work now', 'var(--blue)', 7000); }
      else this.setState({ signin: { url: null, code: '', err: r.reason || 'the sign-in did not finish: start again' } });
      return this.provChanged();
    }).catch(e => this.setState({ signin: { ...si, code: '', err: e.message } })).finally(() => this.busy('sign', false));
  }
  signCancel() { this.setState({ signin: null }); seedApi.post('/providers/claude/signin/cancel', {}).catch(() => null); }
  claudeSignOut() {
    seedApi.post('/providers/claude/signout', {}).then(() => { this.toast('the server is signed out of its Claude account', 'var(--ink2)', 6000); return this.provChanged(); })
      .catch(e => this.toast('could not sign out: ' + e.message, 'var(--red)', 9000));
  }
  setDefaultPipe(pipe) {
    const P = this.state.prov, pr = P && P.providers.find(x => x.id === pipe), nf = P ? P.follow_default.length : 0;
    seedApi.post('/providers/default', { pipe }).then(() => {
      const L = PROV_LABEL[pipe] || pipe;
      let msg = 'the default is now ' + L + (nf ? ': ' + nf + (nf === 1 ? ' swarm uses' : ' swarms use') + ' it' : ': no swarm uses it yet, because each swarm has its own choice (use "make them all use the default")');
      if (pr && pr.ready === false) msg += '. careful: ' + L + ' isn\'t ready (' + (pr.reason || 'not set up') + ')';
      this.toast(msg, pr && pr.ready === false ? 'var(--red)' : 'var(--gold)', 12000); return this.provChanged(); })
      .catch(e => this.toast('not changed: ' + e.message, 'var(--red)', 9000));
  }
  setMemberPipe(name, pipe) {
    seedApi.post('/members/' + encodeURIComponent(name) + '/pipe', { pipe }).then(r => {
      const eff = r && r.effective ? String(Object.values(r.effective)[0] || '').split(':')[0] : '';
      this.toast(name === 'all' ? 'every swarm now uses the default' : name + ' now uses ' + (PROV_LABEL[eff] || eff) + (pipe === 'default' ? ' (the default)' : ''), 'var(--gold)', 6000);
      this.setState({ provFor: null }); return this.provChanged();
    }).catch(e => this.toast('not changed: ' + e.message, 'var(--red)', 9000));
  }
  loadKeys() {
    if (!this.state.keys) this.setState({ keysLoading: true });
    return seedApi.get('/tokens').then(k => this.setState({ keys: k, keysLoading: false }))
      .catch(e => { this.setState({ keysLoading: false }); this.toast('could not read the keys: ' + e.message, 'var(--red)', 8000); });
  }
  keyCreate() {
    const name = (this.state.keyName || '').trim();
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/.test(name)) return this.toast('a key name is letters, digits, dots, dashes or underscores (no spaces)', 'var(--red)', 7000);
    this.setState({ keyBusy: true });
    seedApi.post('/tokens', { name, scope: this.state.keyScope }).then(r => {
      this.setState({ keyMade: { name: r.name, token: r.token }, keyName: '', keyCopied: '' }); return this.loadKeys();
    }).catch(e => this.toast('no key made: ' + e.message, 'var(--red)', 8000)).finally(() => this.setState({ keyBusy: false }));
  }
  keyCopy() {
    const t = this.state.keyMade && this.state.keyMade.token;
    if (!t) return;
    const ok = () => this.setState({ keyCopied: 'copied' }), no = () => this.setState({ keyCopied: 'select the key above and copy it' });
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t).then(ok, no); else no();
  }
  keyRevoke(name) {
    seedApi.post('/tokens/revoke', { name }).then(r => {
      this.setState({ keyConfirm: null });
      if (r.signed_out_this_browser) { this.toast('revoked; this browser was signed in with it, so it is signed out now', 'var(--ink2)', 4000); setTimeout(() => location.reload(), 2500); return; }
      this.toast('revoked ' + name + '; anything using it is signed out', 'var(--ink2)', 6000); return this.loadKeys();
    }).catch(e => this.toast('not revoked: ' + e.message, 'var(--red)', 8000));
  }
  /** follow sessions: clear 'starting' when the session appears or ends, and say how each session ended */
  watchSessions(D) {
    const seen = this._ends || (this._ends = {}), first = !this._endsInit; this._endsInit = true;
    const st = { ...this.state.starting }; let changed = false;
    for (const m of D.members) {
      const key = m.last && m.last.endedAt ? m.last.endedAt + '|' + m.last.startedAt : '';
      const was = seen[m.name]; seen[m.name] = key;
      const fired = st[m.name];
      if (fired) {
        if (m.status === 'working' || (m.last && Date.parse(m.last.startedAt || '') >= fired - 15000)) { delete st[m.name]; changed = true; }
        else if (Date.now() - fired > 90000) { delete st[m.name]; changed = true; this.toast(m.name + ': no session started. open it to see why', 'var(--red)', 9000); }
      }
      if (!first && key && key !== was) this.announce(m);
    }
    const ags = (D.conn && D.conn.agents) || {}, was = this._connWas || (this._connWas = {});
    for (const k of Object.keys(ags)) { if (was[k] === false && ags[k].connected === true && ags[k].members && ags[k].members.length) this.toast((PROV_LABEL[k] || k) + ' is ready; swarms using it can work now', 'var(--blue)', 6000); was[k] = ags[k].connected; }
    if (changed) this.setState({ starting: st });
  }
  announce(m) {
    const l = m.last;
    if (l.ok) this.toast(m.name + ' finished' + (l.detail ? ': ' + plainMd(l.detail, 120) : ''), 'var(--blue)', 7000);
    else this.toast(m.name + ': session failed. ' + l.text + (l.next ? ' — ' + l.next : ''), 'var(--red)', 12000);
  }
  waterMember(name, task) {
    const m = this.member(name);
    if (this.connBlocked(m)) { this.openSheet('providers', m.pipe); return this.toast(this.agentWord(m) + ' isn\'t ready, so ' + name + ' can\'t start: ' + this.pipeReason(m.pipe) + '. set it up here, or pick another AI provider for ' + name, 'var(--red)', 10000); }
    this.setState(s => ({ starting: { ...s.starting, [name]: Date.now() } }));
    this.act('water', { member: name, task }, 'watering ' + name + '…', 'var(--blue)').then(r => {
      if (!r) this.setState(s => { const x = { ...s.starting }; delete x[name]; return { starting: x }; });
    });
  }
  renameSave() {
    const name = (this.state.renameText || '').trim();
    if (!name) return this.toast('write a name first');
    seedApi.post('/organism/rename', { name }).then(r => {
      if (r && r.ok === false) throw new seedApi.ApiError(422, Store.reason(r.output || r.error));
      this.setState({ renaming: false, orgName: name }); this.toast('renamed to ' + name, 'var(--gold)'); this.store.refresh(0);
    }).catch(e => this.toast('not renamed: ' + e.message, 'var(--red)'));
  }
  /** the AI-provider row of a swarm's panel: its provider, readiness, and the choices (default + each provider) */
  memProv(m) {
    const D = this.state.D, ags = (D.conn && D.conn.agents) || {}, def = D.defaultPipe || 'claude', a = ags[m.pipe] || {};
    const follows = m.pipeChoice === 'default', open = this.state.provFor === m.name;
    const ep = m.pipeFull.indexOf(':') > 0 ? ' (' + m.pipeFull.split(':')[1] + ')' : '';
    const choices = [{ id: 'default', label: 'default · ' + (PROV_LABEL[def.split(':')[0]] || def), r: (ags[def.split(':')[0]] || {}).connected, reason: (ags[def.split(':')[0]] || {}).reason }]
      .concat(PROV_IDS.map(id => ({ id, label: PROV_LABEL[id], r: (ags[id] || {}).connected, reason: (ags[id] || {}).reason })));
    return {
      provWord: (PROV_LABEL[m.pipe] || m.pipe) + ep + (follows ? ' · the default' : ''), provState: readyWord(a.connected), provInk: readyInk(a.connected),
      provCanChange: !m.pipeLocked, provLocked: m.pipeLocked, provOpen: open && !m.pipeLocked, provToggleWord: open ? 'close' : 'change',
      provToggle: () => this.setState(s => ({ provFor: s.provFor === m.name ? null : m.name })),
      provHint: a.connected === false ? (PROV_LABEL[m.pipe] || m.pipe) + ' isn\'t ready: ' + (a.reason || 'not set up') : 'the default is set in settings > AI providers',
      provChoices: choices.map((c, i) => { const on = follows ? c.id === 'default' : c.id === m.pipe; return { key: 'pc' + i, label: c.label, dot: readyInk(c.r),
        cls: 'sd-choice' + (on ? ' on' : ''), tip: readyWord(c.r) + (c.reason ? ': ' + c.reason : ''), go: () => { if (!on) this.setMemberPipe(m.name, c.id); } }; }),
    };
  }
  pipeReason(id) { const a = this.state.D.conn && this.state.D.conn.agents && this.state.D.conn.agents[id]; return (a && a.reason) || 'it is not set up'; }
  /** the pill: which providers in use are not ready, in plain words */
  bannerVals(D, members, narrow) {
    const ags = (D.conn && D.conn.agents) || {}, active = members.filter(m => m.status !== 'dormant');
    const blocked = PROV_IDS.filter(k => ags[k] && ags[k].connected === false && active.some(m => m.pipe === k));
    const conciergeOnly = !blocked.length && ags.claude && ags.claude.connected === false;
    let word = '', short = '';
    if (blocked.length === 1) {
      const k = blocked[0], n = active.filter(m => m.pipe === k).length, L = PROV_LABEL[k];
      word = n >= active.length ? L + ' isn\'t connected, so your swarms can\'t work yet' : L + ' isn\'t connected, so ' + n + (n === 1 ? ' swarm can\'t' : ' swarms can\'t') + ' work';
      short = L + ' not connected';
    } else if (blocked.length > 1) { word = blocked.length + ' AI providers aren\'t ready, so some swarms can\'t work'; short = 'providers not ready'; }
    else if (conciergeOnly) { word = 'Claude isn\'t connected, so the assistant can\'t answer'; short = 'Claude not connected'; }
    return { connShow: !!(D.loaded && (blocked.length || conciergeOnly)), connPillWord: narrow ? short : word, connPillGo: 'set up', connPillTip: 'open settings > AI providers',
      connPillTop: narrow ? 62 : 66, connPillLeft: narrow ? '18px' : '50%', connPillX: narrow ? '0' : '-50%' };
  }
  /** Coherent Turtle strip (turtle mode only): who works now and why, what comes next, holds, controls, history.
   *  Every line the loop writes is already plain words; nothing here invents a reason. */
  turtleVals(D) {
    const T = D.turtle, S = this.state;
    if (!T) return { tOn: false };
    const money = (x) => '$' + (Number(x) || 0).toFixed(2);
    const now = T.loop_running ? T.now : null, cap = T.spend_cap_usd;     // review S16: no loop, nothing is "working"
    const lim = now && now.limits ? now.limits : {};
    const el = now ? minsSince(now.started_at) : 0;
    const per = T.spend_period === 'total' ? 'in total' : 'this ' + (T.spend_period || 'month');
    let rest = 'nothing to do right now';
    const ls = (T.loop && T.loop.status) || '';
    if (!T.loop_running) rest = 'the turtle is not running (start it with: organism turtle run, or install it as a service)'
      + (T.now ? '; ' + T.now.member + '’s turn was interrupted and is closed when it starts again' : '');
    else if (T.paused) rest = 'paused by you';
    else if (T.parked_reason) rest = 'stopped: ' + T.parked_reason;
    else if (ls && ls !== 'working' && T.loop.why) rest = T.loop.why;
    const conf = S.tConfirm === 'stop';
    const verb = (action, extra, ok) => this.act('turtle_control', { action, ...(extra || {}) }, ok);
    const next = (T.next || []).filter(c => !now || c.member !== now.member).map((c, i) => ({ key: 'tn' + i, name: c.member, why: plainMd(String(c.why || '').replace(/^[^—]*—\s*/, ''), 200),
      doNext: () => verb('pin', { member: c.member }, c.member + ' runs next'), hold: () => verb('hold', { member: c.member }, c.member + ' is held') }));
    const heldMine = new Set(T.held || []);
    const waits = (T.blocked || []).filter(b => b.why !== 'reports are read in batches').slice(0, 8).map((b, i) => ({ key: 'tb' + i, name: b.member, why: plainMd(String(b.why || ''), 200),
      canRelease: heldMine.has(b.member) || !!(T.auto_held || {})[b.member], release: () => verb('release', { member: b.member }, b.member + ' released') }));
    for (const m of heldMine) if (!waits.some(w => w.name === m)) waits.push({ key: 'th' + m, name: m, why: 'held by you', canRelease: true, release: () => verb('release', { member: m }, m + ' released') });
    const holds = Object.entries(T.holds || {}).filter(([, h]) => !h.until || h.until * 1000 > Date.now()).map(([k, h], i) => ({ key: 'tp' + i,
      why: plainMd(String(h.why || 'provider not available'), 200), retry: () => verb('retry_pipe', { credential: k }, 'trying ' + k + ' again') }));
    const OUT = { ok: 'done', stopped: 'stopped', crash: 'crashed', rate_limit: 'hit a usage limit', overloaded: 'provider busy', refused: 'could not start',
      credit: 'out of credit', no_credential: 'not connected', not_installed: 'not installed', not_started: 'did not start', unknown: 'ended' };
    const hist = (D.tturns || []).slice(-6).reverse().map((t, i) => ({ key: 'tt' + i, name: t.member,
      line: (OUT[t.outcome] || lc(t.outcome)) + ' · ' + durWords(t.seconds) + (t.progress && t.progress.progress ? ' · made progress' : ' · nothing changed')
        + (t.billing === 'api' && t.cost_usd ? ' · ' + money(t.cost_usd) : '') + ' · ' + agoWords(minsSince(t.ended_at)),
      why: plainMd(String(t.stop_reason || t.why || '').replace(/^[^—]*—\s*/, ''), 200) }));
    return {
      tOn: true, tRunning: !!now, tResting: !now, tName: now ? now.member : '',
      tNowWhy: now ? plainMd(String(now.why || '').replace(/^[^—]*—\s*/, ''), 220) : '',
      tNowLine: now ? el + ' of ' + Math.round(lim.minutes || 0) + ' min' + (now.stop_reason ? ' · ending: ' + now.stop_reason : '') + (now.billing === 'local' ? ' · on this machine' : '') : '',
      tRest: rest, tLoopDot: T.loop_running ? 'var(--blue)' : 'var(--red)',
      tSpend: (cap ? money(T.spent_usd) + ' of ' + money(cap) + ' ' + per : money(T.spent_usd) + ' ' + per + ' · no spending limit') + (['CONSERVE', 'WIND_DOWN'].includes(T.phase) && T.phase_why ? ' · ' + T.phase_why : ''),
      tPaused: !!T.paused, tPause: () => verb('pause', null, 'paused: no new turns start'), tResume: () => verb('resume', null, 'resumed'),
      tStopAsk: () => this.setState({ tConfirm: 'stop' }), tStopConfirm: conf, tStopNo: () => this.setState({ tConfirm: null }),
      tStopYes: () => { this.setState({ tConfirm: null }); verb('stop_turn', null, 'asked ' + (now ? now.member : 'the session') + ' to wrap up and stop'); },
      tNext: next, tHasNext: next.length > 0, tWaits: waits, tHasWaits: waits.length > 0, tHolds: holds, tHasHolds: holds.length > 0,
      tHist: hist, tHasHist: hist.length > 0,
      tSetCap: () => this.turtleSet('spend_cap_usd', 'spending limit in dollars ' + per + ' (0 = none)', cap || 0),
      tSetMin: () => this.turtleSet('turn_minutes', 'longest turn in minutes', (T.settings || {}).turn_minutes || ''),
    };
  }
  turtleSet(key, label, cur) {
    const v = window.prompt(label, String(cur));
    if (v == null || String(v).trim() === '') return;
    const n = Number(v);
    if (!isFinite(n) || n < 0) { this.toast('not a number: ' + v, 'var(--red)'); return; }
    seedApi.call('turtle_settings', { key, value: String(n) }).then(() => { this.toast('saved'); this.store.refresh(0); })
      .catch(e => this.toast('not saved: ' + e.message, 'var(--red)'));
  }
  provSummaryVals(D) {
    const ags = (D.conn && D.conn.agents) || {}, def = (D.defaultPipe || 'claude').split(':')[0], a = ags[def] || {};
    const ready = PROV_IDS.filter(k => ags[k] && ags[k].connected === true).map(k => PROV_LABEL[k]);
    return { provSummary: 'default ' + PROV_LABEL[def] + ' · ' + readyWord(a.connected) + (ready.length ? ' · ready: ' + ready.join(', ') : ''), provSumInk: a.connected === false ? 'var(--red)' : 'var(--mute)' };
  }
  sheetVals(narrow) {
    const S = this.state, P = S.prov, tab = S.sheet;
    const ago = (iso) => agoWords(minsSince(iso));
    const out = { sheetOpen: !!tab, sheetCls: 'sd-sheet' + (narrow ? ' narrow' : ''), sheetClose: () => this.closeSheet(),
      tabProv: () => this.openSheet('providers'), tabKeys: () => this.openSheet('keys'), provTab: tab === 'providers', keysTab: tab === 'keys',
      tabProvCls: 'sd-tab' + (tab === 'providers' ? ' on' : ''), tabKeysCls: 'sd-tab' + (tab === 'keys' ? ' on' : ''),
      provLoading: !P && S.provLoading, provLoaded: !!P, provDefaults: [], provCards: [], provFollowLine: '', provOwnShow: false, provOwnLine: '',
      provFollowAll: () => this.setMemberPipe('all', 'default') };
    if (P) {
      const byId = Object.fromEntries(P.providers.map(p => [p.id, p]));
      out.provDefaults = PROV_IDS.map(id => { const p = byId[id] || {}, on = P.default.split(':')[0] === id;
        return { key: 'd' + id, label: PROV_LABEL[id] + (p.installed === false ? ' (not installed)' : ''), dot: readyInk(p.ready), cls: 'sd-choice' + (on ? ' on' : ''), tip: readyWord(p.ready) + (p.reason ? ': ' + p.reason : ''), go: () => { if (!on) this.setDefaultPipe(id); } }; });
      const nf = P.follow_default.length, no = P.own_choice.length;
      out.provFollowLine = nf ? nf + (nf === 1 ? ' swarm uses' : ' swarms use') + ' the default (' + PROV_LABEL[P.default.split(':')[0]] + ').' : 'no swarm uses the default yet.';
      out.provOwnShow = no > 0;
      out.provOwnLine = no + (no === 1 ? ' swarm has its own choice' : ' swarms have their own choice') + ' and ignore the default: ' + P.own_choice.join(', ') + '. change one in its panel, or:';
      out.provCards = P.providers.map(p => {
        const busyT = !!S.provBusy['test:' + p.id], si = p.id === 'claude' ? S.signin : null, acct = p.account || {};
        const ck = p.last_check;
        const state = !p.installed ? 'not installed' : p.ready === true ? 'ready' : p.ready === false ? 'not ready' : 'not checked';
        const line = p.ready === true ? 'connected' + (p.uses ? ' · uses ' + p.uses : '') : (p.reason || 'not set up yet');
        const fields = p.fields.map(f => {
          const ed = S.provEdit && S.provEdit.pid === p.id && S.provEdit.name === f.name ? S.provEdit.mode : null, busy = !!S.provBusy['save:' + f.name];
          return { key: f.name, label: f.label + (f.name === 'GEMINI_API_KEY' ? (p.id === 'gemini' ? ' (also used by Antigravity)' : ' (shared with Gemini)') : ''), hint: f.hint || '', state: f.where === 'environment' ? 'set on the server' : f.set ? 'set' : 'not set', ink: f.set ? 'var(--blue)' : 'var(--mute)',
            isSet: f.set, envNote: f.where === 'environment', canEdit: f.where !== 'environment', editing: ed === 'edit', confirming: ed === 'remove', idle: !ed,
            editWord: f.set ? 'replace' : 'add', val: ed === 'edit' ? S.provVal : '', busy, saveWord: busy ? 'saving…' : 'save',
            edit: () => this.setState({ provEdit: { pid: p.id, name: f.name, mode: 'edit' }, provVal: '' }),
            remove: () => this.setState({ provEdit: { pid: p.id, name: f.name, mode: 'remove' }, provVal: '' }),
            cancel: () => this.setState({ provEdit: null, provVal: '' }), removeYes: () => this.removeCred(p, f),
            input: (e) => this.setState({ provVal: e.target.value }), save: () => this.saveCred(p, f),
            key: (e) => { if (e.key === 'Enter') this.saveCred(p, f); if (e.key === 'Escape') { e.stopPropagation(); this.setState({ provEdit: null, provVal: '' }); } } };
        });
        return { key: p.id, label: p.label, maker: p.maker, state, ink: readyInk(p.installed ? p.ready : false), line, lineInk: p.ready === false ? 'var(--red)' : 'var(--ink2)',
          usedBy: p.swarms.length ? 'used by: ' + p.swarms.join(', ') : 'no swarm uses it now', notInstalled: !p.installed, install: p.install,
          isClaude: p.id === 'claude', acctSignedIn: acct.signed_in === true, acctWord: acct.signed_in === true ? 'signed in' : acct.signed_in === false ? 'not signed in' : 'unknown',
          acctCanStart: p.installed && acct.signed_in !== true && !(si && si.url), signing: !!(si && si.url), signUrl: si && si.url ? si.url : '',
          signCode: si ? si.code : '', signBusy: !!S.provBusy.sign, signStartWord: S.provBusy.sign ? 'starting…' : 'sign in with Claude', signFinishWord: S.provBusy.sign ? 'checking…' : 'finish',
          signInput: (e) => this.setState({ signin: { ...(this.state.signin || {}), code: e.target.value, err: '' } }),
          signKey: (e) => { if (e.key === 'Enter') this.signFinish(); }, signStart: () => this.signStart(), signFinish: () => this.signFinish(), signCancel: () => this.signCancel(),
          signOut: () => this.claudeSignOut(), signErrShow: !!(si && si.err), signErr: si && si.err ? si.err : '',
          fields, test: () => this.testProv(p), testBusy: busyT || !p.installed, testWord: busyT ? 'testing…' : 'test',
          testLine: ck ? (ck.ok ? 'last test passed ' + ago(ck.at) : 'last test failed ' + ago(ck.at) + ': ' + ck.reason) : 'not tested yet',
          testInk: ck ? (ck.ok ? 'var(--blue)' : 'var(--red)') : 'var(--mute)' };
      });
    }
    const K = S.keys;
    const SCOPE_WORD = { owner: 'full access', read: 'view only', agent: 'for an AI tool' };
    out.keysLoading = !K && S.keysLoading;
    out.keyRows = K ? K.tokens.map(k => {
      const conf = S.keyConfirm === k.name;
      return { key: k.name + (k.created_at || ''), name: k.name, mine: k.this_browser && k.active, canRevoke: k.active && !conf, confirming: conf, op: k.active ? 1 : 0.5,
        line: SCOPE_WORD[k.scope] + ' · made ' + ago(k.created_at) + (k.active ? (k.browsers ? ' · signed in on ' + k.browsers + (k.browsers === 1 ? ' browser' : ' browsers') : '') : ' · revoked ' + ago(k.revoked_at)),
        confirmLine: k.this_browser ? 'revoke it? this browser is signed in with it and will be signed out.' : 'revoke it? anything signed in with it is signed out at once.',
        revoke: () => this.setState({ keyConfirm: k.name }), cancel: () => this.setState({ keyConfirm: null }), revokeYes: () => this.keyRevoke(k.name) };
    }) : [];
    out.keyScopes = ['owner', 'read', 'agent'].map(sc => ({ key: sc, label: SCOPE_WORD[sc], cls: 'sd-choice' + (S.keyScope === sc ? ' on' : ''),
      tip: K && K.scopes ? K.scopes[sc] : '', go: () => this.setState({ keyScope: sc }) }));
    out.keyScopeLine = (K && K.scopes && K.scopes[S.keyScope]) || '';
    Object.assign(out, { keyName: S.keyName, keyNameInput: (e) => this.setState({ keyName: e.target.value }), keyNameKey: (e) => { if (e.key === 'Enter') this.keyCreate(); },
      keyCreate: () => this.keyCreate(), keyBusy: S.keyBusy, keyMadeShow: !!S.keyMade, keyMadeName: S.keyMade ? S.keyMade.name : '', keyMadeToken: S.keyMade ? S.keyMade.token : '',
      keyCopy: () => this.keyCopy(), keyCopied: S.keyCopied, keyMadeDone: () => this.setState({ keyMade: null, keyCopied: '' }) });
    return out;
  }
  boardState() { return this.props.boardState || (this.state.D.loaded ? 'normal' : 'loading'); }
  pendingFor(n) { return this.boardState() !== 'normal' ? 0 : this.DECISIONS.filter(d => d.from === n && !this.state.decided[d.id] && !this.isDeferred(d)).length; }
  ago(m) { return m < 60 ? m + 'm' : m < 1440 ? Math.round(m / 60) + 'h' : Math.round(m / 1440) + 'd'; }
  toast(text, dot, ms) { clearTimeout(this._tt); this.setState({ toast: { text, dot: dot || 'var(--ink2)' } }); this._tt = setTimeout(() => this.setState({ toast: null }), ms || 2600); }
  setStatus(n, status, extra) { this.setState(s => ({ members: s.members.map(m => m.name === n ? { ...m, status, ...(extra || {}) } : m) })); }
  openPanel(d) {
    if (d && d.kind === 'wall') return this.openThread({ kind: 'wall', id: d.id });
    this.setState(s => ({ panel: { ...d, back: s.panel || null }, thread: null, compose: null, settingsOpen: false, liveOpen: false }));
  }
  /** open a message, a session or a decision in the center pane (a message board's post view); back returns to where
   *  it was opened from (an earlier thread, the decisions board or the map with the swarm's panel still open) */
  openThread(t) {
    if (t.kind === 'wall' && !(this.store && this.store.full[t.id])) this.store && this.store.loadWall(t.id);
    try { history.pushState({ sdThread: true }, ''); } catch (e) { /* no history api */ }
    this.setState(s => ({ thread: { ...t, prev: s.thread || null, fromView: s.thread ? s.thread.fromView : this.view() }, payloadOpen: false, settingsOpen: false, liveOpen: false, conOpen: false }));
  }
  /** full text of a message shown inside a thread (the list carries only its summary); each path loads once */
  needWall(k) {
    const seen = this._needWalls || (this._needWalls = new Set());
    if (seen.has(k) || !this.store || this.store.full[k]) return;
    seen.add(k); setTimeout(() => this.store.loadWall(k), 0);
  }
  /** in-app back = browser back: each opened item pushed one history entry, so popstate pops it (onPop) */
  threadBack() { if (history.state && history.state.sdThread) history.back(); else this.onPop(); }
  onPop() { this.setState(s => ({ thread: s.thread ? s.thread.prev : null, payloadOpen: false })); }

  ans(id) { const d = this.DECISIONS.find(x => x.id === id); return this.state.ans[id] || { sel: [], text: '', order: d.options.map(o => o.id) }; }
  setAns(id, patch) { this.setState(s => ({ ans: { ...s.ans, [id]: { ...this.ans(id), ...patch } } })); }
  valid(d) {
    const a = this.ans(d.id);
    if (d.input === 'text') return a.text.trim().length > 0;
    if (d.input === 'rank') return true;
    if (d.input === 'approve') return a.sel.length === 1 && (a.sel[0] === 'approve' || a.text.trim().length > 0);
    if (d.input === 'yesno') return a.sel.length === 1;   // an unmappable question still reaches decide(), which explains
    return a.sel.length >= 1;
  }
  decide(d) {
    if (this.state.decided[d.id]) return;
    if (!this.valid(d)) return this.toast(d.input === 'text' ? 'write your answer first' : d.input === 'approve' ? 'pick approve, or ask for changes and say what' : 'pick an option first');
    const a = this.ans(d.id);
    let line;
    if (d.input === 'text') line = '\u201c' + a.text.trim().slice(0, 64) + '\u201d';
    else if (d.input === 'rank') line = a.order.map(id => d.options.find(o => o.id === id).label).join(' \u2192 ');
    else line = a.sel.map(id => d.options.find(o => o.id === id).label).join(', ') + (a.text.trim() ? ' \u00b7 with a note' : '');
    // the answer goes to the kit's own `organism decide` (owner-only verb): one response wall to the member
    const body = { path: d.id }, note = a.text.trim();
    if (d.input === 'single' || d.input === 'multi') { body.option = a.sel; if (note) body.notes = note; }
    else if (d.input === 'rank') body.rank = a.order;
    else if (d.input === 'yesno') {
      body.answer = yesNoMappable(d) ? yesNo(d.options.find(x => x.id === a.sel[0])) : null;
      if (!body.answer) { this.toast('these options don’t clearly say yes or no; answer from the shell: organism decide ' + d.id + ' --yes | --no', 'var(--red)', 20000); return; }
      if (note) body.notes = note;
    }
    else if (d.input === 'approve') { body.answer = a.sel[0] === 'approve' ? 'approve' : 'reject'; if (note) body.notes = note; }
    else body.text = note;
    this.setState(s => ({ decided: { ...s.decided, [d.id]: line } }));
    seedApi.post('/decisions/decide', body).then(r => {
      if (r && r.ok === false) throw new seedApi.ApiError(422, String(r.output || 'refused').split('\n').pop());
      this.toast('decision recorded', 'var(--gold)'); this.store.keepDecided(d.id); this.store.refresh();
    }).catch(e => { this.setState(s => { const x = { ...s.decided }; delete x[d.id]; return { decided: x }; }); this.toast('not recorded: ' + e.message, 'var(--red)'); });
  }
  later(d) {
    this.setState(s => ({ deferred: { ...s.deferred, [d.id]: true } }));
    seedApi.post('/decisions/decide', { path: d.id, defer: true }).then(r => {
      if (r && r.ok === false) throw new seedApi.ApiError(422, 'refused');
      this.toast('moved to tomorrow'); this.store.refresh();
    }).catch(e => { this.setState(s => { const x = { ...s.deferred }; delete x[d.id]; return { deferred: x }; }); this.toast('not moved: ' + e.message, 'var(--red)'); });
  }
  sorted() {
    const rank = { critical: 0, elevated: 1, routine: 2 };
    return this.DECISIONS.filter(d => !this.isDeferred(d)).slice().sort((a, b) => rank[a.urgency] - rank[b.urgency] || b.mins - a.mins);
  }

  // ---- concierge (WIRING_GUIDE §4): POST /concierge; proposed actions come back as cards the owner confirms
  chipsFor(text) {
    const t = ' ' + (text || '').toLowerCase() + ' ';
    return this.MEMBERS.filter(m => new RegExp('[^a-z0-9-]' + m.name.replace(/[-]/g, '\\-') + '[^a-z0-9-]').test(t)).slice(0, 4).map(m => ['member', m.name, m.name]);
  }
  send(text) {
    const q = (text || '').trim(); if (!q || this.state.chatBusy) return;
    const history = this.state.chat.slice(-6).map(m => ({ you: !!m.you, text: m.text }));
    const panel = this.state.panel ? { kind: this.state.panel.kind, id: this.state.panel.id } : null;
    this.setState(s => ({ chat: [...s.chat, { you: true, text: q }], chatInput: '', chatBusy: true, conOpen: true }));
    seedApi.post('/concierge', { message: q, context: { view: this.view(), panel, history } }).then(r => {
      const cards = (r && r.cards) || [];
      const msgs = [{ bot: true, text: (r && r.text) || '\u2014', chips: this.chipsFor(r && r.text) }];
      cards.forEach((c, i) => {
        const m = i === 0 ? msgs[0] : { bot: true, text: '', chips: [] };
        m.card = { tier: c.tier, action: c.label || String(c.command || '').replace(/^organism /, ''), command: c.command, preview: c.preview && c.preview.length ? c.preview : null, id: c.id, sha: c.command_sha, member: c.member, verb: c.verb };
        m.state = c.done ? 'done' : 'open';
        if (i > 0) msgs.push(m);
      });
      this.setState(s => {
        const have = new Set(s.chat.filter(m => m.card && m.card.id).map(m => m.card.id));
        const keep = msgs.filter((m, i) => i === 0 || !(m.card && m.card.id && have.has(m.card.id)));
        if (keep[0].card && keep[0].card.id && have.has(keep[0].card.id)) { delete keep[0].card; delete keep[0].state; }
        return { chat: [...s.chat, ...keep], chatBusy: false };
      });
      this.store.refresh();
    }).catch(e => this.setState(s => ({ chat: [...s.chat, { bot: true, text: 'the concierge isn\u2019t connected: ' + e.message, chips: [] }], chatBusy: false })));
  }
  setCard(i, st) {
    const m = this.state.chat[i];
    if (!m || !m.card || m.state !== 'open') return;
    this.setState(s => ({ chat: s.chat.map((x, j) => j === i ? { ...x, state: st === 'done' ? 'running' : st } : x) }));
    const done = (ok, text) => this.setState(s => ({ chat: s.chat.map((x, j) => j === i ? { ...x, state: ok ? st : 'failed', result: text } : x) }));
    if (st === 'done') {
      seedApi.post('/actions/' + encodeURIComponent(m.card.id) + '/confirm', { command_sha: m.card.sha }).then(r => {
        const ok = !(r && r.ok === false);
        done(ok, ok ? null : String(r.output || 'failed').split('\n').pop());
        if (ok) this.toast((m.card.member || 'action') + (m.card.verb === 'stop' ? ' stopped' : ' \u00b7 done'), m.card.tier === 'heavy' ? 'var(--red)' : 'var(--blue)');
        this.store.refresh();
      }).catch(e => done(false, e.message));
    } else {
      seedApi.post('/actions/' + encodeURIComponent(m.card.id) + '/reject', {}).then(() => done(true)).catch(e => done(false, e.message));
    }
  }

  /** open proposals from /api/v1/actions that are not in the thread yet become cards; opens the thread once */
  mergeProposals(actions, fresh) {
    const open = new Set((actions || []).map(a => a.id));
    if (fresh !== false && this.state.chat.some(m => m.card && m.card.id && m.state === 'open' && !open.has(m.card.id)))
      this.setState(s => ({ chat: s.chat.map(m => m.card && m.card.id && m.state === 'open' && !open.has(m.card.id) ? { ...m, state: 'elsewhere' } : m) }));
    const have = new Set(this.state.chat.filter(m => m.card && m.card.id).map(m => m.card.id));
    const add = (actions || []).filter(a => !have.has(a.id));
    if (!add.length) return;
    const msgs = add.map(a => {
      const args = a.args || {}, who = String(a.proposed_by || '').replace(/^agent:/, '');
      return { bot: true, text: (who === 'concierge' ? 'still waiting for your click:' : who + ' proposed this, and it waits for your click:'), chips: [],
        card: { tier: a.tier === 'HEAVY' ? 'heavy' : 'act', action: actionLabel(a.verb, args), command: a.command, preview: a.tier === 'HEAVY' && a.verb === 'stop' ? ['its session ends after a short grace period', 'work it has not saved is lost', 'you can water it again later'] : null,
          id: a.id, sha: a.command_sha, member: args.member || args.to || args.name, verb: a.verb }, state: 'open' };
    });
    this.setState(s => ({ chat: [...s.chat, ...msgs], conOpen: true }));
  }

  // ---- member actions (WIRING_GUIDE §3): each runs one registry verb as the owner; the files are the truth
  composeSend(m, c, text) {
    const t = (text || '').trim();
    if (c === 'water') {
      this.waterMember(m.name, t || 'Continue from your HANDOFF.md and your inbox.');
    } else if (c === 'urgent') {
      if (!t) return this.toast('write what needs attention first');
      this.act('urgent_send', { member: m.name, message: t }, 'urgent sent to ' + m.name);
    } else {
      if (!t) return this.toast('write the message first');
      this.act('write_wall', { to: m.name, type: 'TASK', message: t, payload: { message: t },
        anti_binder: 'leave ' + m.name + ' to its own plan', why_rejected: 'the owner asked for this',
        resurrection: 'the owner withdraws the message' }, 'sent to ' + m.name);
    }
    this.setState({ compose: null, composeText: '' });
  }
  windDown(m) {
    if (m.status !== 'working') return this.toast(m.name + ' is not working right now');
    this.act('wind_down', { member: m.name }, m.name + ' will wind down after this step');
  }
  stopMember(m) {
    this.setState({ compose: null });
    this.setStatus(m.name, 'idle', { session: 'stopping\u2026' });
    this.toast('stopping ' + m.name + '\u2026', 'var(--red)');
    this.act('stop', { member: m.name, grace: 30 }, m.name + ' stopped', 'var(--red)');
  }

  layout() {
    const C = { x: 500, y: 350 }, R1 = 178, R2 = 108;
    const R = this.rootName();
    if (!this.MEMBERS.length) return {};
    const pos = { [R]: { ...C, lvl: 0 } };
    const angs = [-90, -30, 30, 90, 150, 210];
    this.MEMBERS.filter(m => m.parent === R).slice(0, 6).forEach((m, i) => {
      const a = angs[i] * Math.PI / 180;
      pos[m.name] = { x: C.x + Math.cos(a) * R1, y: C.y + Math.sin(a) * R1, lvl: 1 };
      let kids = this.MEMBERS.filter(k => k.parent === m.name);
      const offs = kids.length === 1 ? [0] : kids.length === 2 ? [0, 60] : [0, -60, 60, -120, 120];
      let extra = 0;
      if (kids.length > 5) { extra = kids.length - 4; kids = kids.slice(0, 4); }
      kids.forEach((k, j) => {
        const b = (angs[i] + offs[j]) * Math.PI / 180; pos[k.name] = { x: pos[m.name].x + Math.cos(b) * R2, y: pos[m.name].y + Math.sin(b) * R2, lvl: 2 };
        // level 3 (the kit allows depth 3; the reference draws two levels): small nodes further out on the same bearing
        this.MEMBERS.filter(g => g.parent === k.name).slice(0, 5).forEach((g, gi) => {
          const c = (angs[i] + offs[j] + [0, -32, 32, -64, 64][gi]) * Math.PI / 180;
          pos[g.name] = { x: pos[k.name].x + Math.cos(c) * 62, y: pos[k.name].y + Math.sin(c) * 62, lvl: 3 };
        });
      });
      if (extra) { const b = (angs[i] + 120) * Math.PI / 180; pos['+' + m.name] = { x: pos[m.name].x + Math.cos(b) * R2, y: pos[m.name].y + Math.sin(b) * R2, lvl: 2, more: extra, parent: m.name }; }
    });
    return pos;
  }
  setRoot = (el) => {
    if (this._ro) { this._ro.disconnect(); this._ro = null; }
    if (!el) return;
    const f = () => this.setState({ W: el.clientWidth, H: el.clientHeight });
    this._ro = new ResizeObserver(f); this._ro.observe(el); f();
  };
  look(m) {
    const w = m.status === 'working', d = m.status === 'dormant';
    return { live: w, ring: w ? 'var(--blue)' : d ? 'var(--mute)' : 'var(--ink2)', fill: w ? 'var(--blue)' : 'var(--g0)', glow: w ? '0 0 14px 2px var(--blueGlow)' : 'none', bstyle: d ? 'dashed' : 'solid' };
  }

  renderVals() {
    const S = this.state, D = S.D, theme = this.theme(), view = this.view(), narrow = this.narrow(), bs = this.boardState();
    const members = (S.members || this.MEMBERS).map(m => this.dress(m));
    const isBoard = view === 'board' || view === 'cards';
    const isArt = view === 'artifacts';
    const artNew = (a) => a.isNew && !S.artSeen[a.id];
    const newArtCount = this.ARTIFACTS.filter(artNew).length;
    const iconFor = { doc: 'M2 .5h5.5L10 3v9.5H2zM7.5.5V3H10M4 6.5h4M4 9h3', code: 'M4 3.5.8 6.5 4 9.5M8 3.5l3.2 3L8 9.5', data: 'M1.5 3c0-1.1 2-2 4.5-2s4.5.9 4.5 2-2 2-4.5 2-4.5-.9-4.5-2zM1.5 3v7c0 1.1 2 2 4.5 2s4.5-.9 4.5-2V3M1.5 6.5c0 1.1 2 2 4.5 2s4.5-.9 4.5-2' };
    const artNode = (m, depth) => {
      const lk = this.look(m), all = this.ARTIFACTS.filter(a => a.by === m.name).sort((a, b) => a.mins - b.mins);
      const items = all.filter(a => !S.artNewOnly || artNew(a)).map(a => { const nw = artNew(a), open = S.artOpen === a.id; return { key: a.id, title: a.title, path: a.path, age: this.ago(a.mins), isNew: nw, open, icon: iconFor[a.kind], iconInk: nw ? 'var(--gold)' : 'var(--ink2)', summary: a.summary + ' \u00b7 made by ' + m.name, bg: open ? 'var(--card)' : 'transparent',
        toggle: () => { this.setState(s => ({ artOpen: s.artOpen === a.id ? null : a.id, artSeen: { ...s.artSeen, [a.id]: true } })); if (a.isNew) seedApi.post('/artifacts/seen', { paths: [a.id] }).catch(() => {}); },
        why: () => this.send('why did ' + m.name + ' make ' + a.title + '?') }; });
      const nn = all.filter(artNew).length, root = depth === 0;
      return { key: m.name, name: m.name, count: all.length ? String(all.length) : '', hasNew: nn > 0, newN: nn, items, none: all.length === 0, show: items.length > 0 || (!S.artNewOnly && depth < 2),
        indent: depth === 2 ? 4 : 0, padL: depth === 2 ? 14 : 0, rule: depth === 2 ? 'var(--hair)' : 'transparent', headPad: depth === 2 ? '6px 0 4px' : '2px 0 6px',
        dot: root ? 9 : depth === 1 ? 8 : 7, radius: root ? '2px' : '50%', rot: root ? 45 : 0, fs: depth === 2 ? 11 : 12.5, ring: lk.ring, fill: root ? 'transparent' : lk.fill, glow: lk.glow, bstyle: lk.bstyle,
        openMember: () => this.openPanel({ kind: 'member', id: m.name }) };
    };
    const R = this.rootName();
    const artTree = !members.length ? [] : [{ key: 'b-root', nodes: [artNode(this.member(R), 0)] }].concat(this.MEMBERS.filter(m => m.parent === R).map(p => ({ key: 'b-' + p.name, nodes: [artNode(p, 1)].concat(this.MEMBERS.filter(k => k.parent === p.name).map(k => artNode(k, 2))) })))
      .map(b => ({ ...b, nodes: b.nodes.filter(n => n.show) })).filter(b => b.nodes.length && (!S.artNewOnly || b.nodes.some(n => n.items.length)));
    const branchOf = (n) => { const m = this.member(n); return !m || !m.parent ? R : m.parent === R ? n : branchOf(m.parent); };
    const artGroups = [R].concat(this.MEMBERS.filter(m => m.parent === R).map(m => m.name)).map(b => {
      const rows = this.ARTIFACTS.filter(a => branchOf(a.by) === b && (!S.artNewOnly || artNew(a))).sort((x, y) => x.mins - y.mins).map(a => ({ key: a.id, title: a.title, by: a.by === b ? '' : a.by, age: this.ago(a.mins), newO: artNew(a) ? 1 : 0, icon: iconFor[a.kind], open: S.artOpen === a.id, summary: a.summary, path: a.path,
        toggle: () => { this.setState(s => ({ artOpen: s.artOpen === a.id ? null : a.id, artSeen: { ...s.artSeen, [a.id]: true } })); if (a.isNew) seedApi.post('/artifacts/seen', { paths: [a.id] }).catch(() => {}); },
        why: () => this.send('why did ' + a.by + ' make ' + a.title + '?'),
        openGo: (e) => { e.stopPropagation(); window.open(seedApi.rawArtifactUrl(a.by, a.path), '_blank', 'noopener'); } }));
      return { key: 'ag-' + b, label: b, rows };
    }).filter(g => g.rows.length);

    const mkCard = (d, collapsible, inThread) => {
      const a = this.ans(d.id), done = S.decided[d.id], fm = this.member(d.from) || {}, lk = this.look(fm);
      const pick = (oid) => () => { if (d.input === 'multi') this.setAns(d.id, { sel: a.sel.includes(oid) ? a.sel.filter(x => x !== oid) : [...a.sel, oid] }); else this.setAns(d.id, { sel: [oid] }); };
      const recs = Array.isArray(d.rec.option) ? d.rec.option : [d.rec.option];
      const options = d.options.map(o => {
        const on = a.sel.includes(o.id);
        return { key: o.id, label: o.label, detail: o.detail || '', go: pick(o.id), recommended: recs.includes(o.id),
          bg: on ? 'var(--sel)' : 'transparent', pairBorder: on ? 'var(--ink2)' : 'var(--hair)',
          markRot: d.input === 'multi' ? 0 : 45, markBorder: on ? 'var(--ink)' : 'var(--mute)', markFill: on ? 'var(--ink)' : 'transparent' };
      });
      const ranked = a.order.map((id, i, arr) => {
        const o = d.options.find(x => x.id === id);
        const mv = (dir) => () => { const n = arr.slice(), j = i + dir; if (j < 0 || j >= n.length) return; [n[i], n[j]] = [n[j], n[i]]; this.setAns(d.id, { order: n }); };
        return { key: id, n: i + 1, label: o.label, detail: o.detail, up: mv(-1), down: mv(1), upO: i === 0 ? 0.25 : 1, downO: i === arr.length - 1 ? 0.25 : 1 };
      });
      const recText = Array.isArray(d.rec.option) ? d.rec.option.map(id => d.options.find(o => o.id === id).label).join(' + ') : d.rec.option ? (d.options.find(o => o.id === d.rec.option) || {}).label : null;
      const ok = this.valid(d);
      return {
        key: d.id, from: d.from, urgency: d.urgency, critical: d.urgency === 'critical', notCritical: d.urgency !== 'critical', age: this.ago(d.mins) + ' ago',
        question: plainMd(d.question) || d.question, context: d.context, canThread: !inThread, thread: () => this.openThread({ kind: 'decision', id: d.id }), pad: inThread ? '4px 0 0' : '22px 24px', bg: inThread ? 'transparent' : 'var(--glass)', shadow: inThread ? 'none' : '0 18px 50px var(--shade)', glyphRing: lk.ring, glyphFill: lk.fill, glyphGlow: lk.glow, gStyle: lk.bstyle,
        openFrom: () => this.openPanel({ kind: 'member', id: d.from }),
        hasRefs: d.refs.filter(r => this.WALLS[r]).length > 0, refs: d.refs.filter(r => this.WALLS[r]).map(r => ({ key: r, label: this.WALLS[r].from + ' \u2192 ' + (this.WALLS[r].to === 'owner' ? 'you' : this.WALLS[r].to), go: () => this.openThread({ kind: 'wall', id: r }) })),
        recLine: (recText || d.rec.why ? 'suggested: ' + (recText ? recText + (d.rec.why ? ' \u2014 ' : '') : '') + (d.rec.why || '').replace(/\.$/, '') + '.' : '') + (d.blocked.length ? (recText || d.rec.why ? ' ' : '') + 'holding up ' + d.blocked.join(', ') + '.' : ''),
        open: !done, done: !!done, doneLine: 'recorded \u2014 ' + (done || ''), canWake: !!done && fm.status === 'idle',
        wake: () => this.waterMember(d.from, 'Read the owner’s answer in your inbox and continue.'),
        isList: d.input === 'single' || d.input === 'multi', isPair: d.input === 'yesno' || d.input === 'approve', isRank: d.input === 'rank',
        hasText: d.input === 'text' || (d.input === 'approve' && a.sel[0] === 'changes'),
        text: a.text, onText: (e) => this.setAns(d.id, { text: e.target.value }),
        textPh: d.input === 'text' ? 'your answer' : 'what should change?',
        options, ranked, decideHint: !ok && !done ? (d.input === 'text' ? 'write your answer, then press decide' : 'pick an answer, then press decide') : '', decide: () => this.decide(d), decideO: ok ? 1 : 0.35, decideCursor: ok ? 'pointer' : 'default',
        defer: () => this.later(d),
        collapsible, collapse: () => this.setState(s => ({ expanded: { ...s.expanded, [d.id]: false } })),
      };
    };
    let cards = [], groups = [];
    const live = this.sorted();
    if (bs === 'normal') {
      if (view === 'cards') cards = this.DECISIONS.map(d => mkCard(d, false));
      else {
        const top = live.slice(0, 3), rest = live.slice(3);
        cards = top.map(d => mkCard(d, false)).concat(rest.filter(d => S.expanded[d.id]).map(d => mkCard(d, true)));
        const rows = rest.filter(d => !S.expanded[d.id]);
        groups = rows.length ? [{ key: 'g', rows: rows.sort((a, b) => a.from.localeCompare(b.from)).map(d => ({ key: d.id, from: d.from, question: d.question, age: this.ago(d.mins), go: () => this.openThread({ kind: 'decision', id: d.id }) })) }] : [];
      }
    }
    const pending = bs === 'normal' ? live.filter(d => !S.decided[d.id]).length : 0;

    // field
    const panelW = 384;
    const panelOpen = !!S.panel;
    const mapRight = !narrow && panelOpen ? panelW + 14 : 0;
    const availW = S.W - mapRight - 40, availH = S.H - 190;
    const sc = Math.max(0.3, Math.min(availW / 1000, availH / 700, 1.25));
    const pos = this.layout(), hl = S.hover;
    const kin = (a, b) => { const A = this.member(a), B = this.member(b); return (A && A.parent === b) || (B && B.parent === a); };
    const near = (n) => !hl || n === hl || kin(n, hl);
    const nodes = Object.keys(pos).map(n => {
      const p = pos[n];
      if (p.more) return { key: n, name: '+' + p.more, left: p.x / 10, top: p.y / 7, size: 8, hit: 28, radius: '50%', rot: 0, live: false, ring: 'var(--hair)', fill: 'transparent', glow: 'none', bstyle: 'dashed', inner: false, pressure: false, badge: false, labelY: 10, fs: 9.5, labelInk: 'var(--mute)', o: 1, go: (e) => { e.stopPropagation(); this.openPanel({ kind: 'member', id: p.parent }); }, enter: () => {} };
      const m = this.member(n), lk = this.look(m), pc = this.pendingFor(n) + this.MEMBERS.filter(x => !pos[x.name] && this.drawnAncestor(x.name, pos) === n).reduce((t, x) => t + this.pendingFor(x.name), 0);
      const root = p.lvl === 0, size = root ? 22 : p.lvl === 1 ? 12 : p.lvl === 2 ? 9 : 7;
      const sel = S.panel && S.panel.kind === 'member' && S.panel.id === n;
      return { key: n, name: n, left: p.x / 10, top: p.y / 7, size, hit: size + 22, radius: root ? '3px' : '50%', rot: root ? 45 : 0,
        live: lk.live, ring: sel ? 'var(--ink)' : lk.ring, fill: root ? 'transparent' : lk.fill, glow: lk.glow, bstyle: lk.bstyle, inner: root,
        pressure: m.pressure.length > 0, pOff: -size / 2 - 8, pOffN: -size / 2 - 8,
        badge: pc > 0, badgeN: pc, bOff: size / 2 + 3, bOffN: -size / 2 - 10,
        labelY: size / 2 + (root ? 14 : 8), fs: root ? 11 : p.lvl === 1 ? 10.5 : p.lvl === 2 ? 9.5 : 8.5,
        labelInk: sel ? 'var(--ink)' : m.status === 'dormant' ? 'var(--mute)' : p.lvl >= 2 ? 'var(--ink2)' : 'var(--ink)',
        o: near(n) ? 1 : 0.22,
        tip: n + (pc ? ' · ' + pc + ' waiting on you' : '') + (m.pressure.length ? ' · ' + m.pressure.join(', ') : '') + ' · click to open',
        go: (e) => { e.stopPropagation(); this.openPanel({ kind: 'member', id: n }); },
        enter: () => this.setState({ hover: n }) };
    });
    const busy = new Set(this.TRAFFIC.map(([a, b]) => [a, b].sort().join('|')));
    const tree = this.MEMBERS.filter(m => m.parent && pos[m.name] && !busy.has([m.name, m.parent].sort().join('|'))).map(m => {
      const hot = m.pressure.length > 0;
      return { key: m.name, x1: pos[m.parent].x, y1: pos[m.parent].y, x2: pos[m.name].x, y2: pos[m.name].y, col: hot ? 'var(--red)' : 'var(--hair)', w: hot ? 1.1 : 1, o: !hl || (near(m.name) && near(m.parent)) ? (hot ? 0.55 : 1) : 0.2 };
    });
    const traffic = this.TRAFFIC.filter(([a, b]) => pos[a] && pos[b]).map(([a, b, n]) => {
      const A = pos[a], B = pos[b], mx = (A.x + B.x) / 2, my = (A.y + B.y) / 2, dx = B.x - A.x, dy = B.y - A.y, L = Math.hypot(dx, dy) || 1;
      const cx = mx - dy / L * 24, cy = my + dx / L * 24;
      return { key: a + b, d: 'M' + A.x.toFixed(1) + ' ' + A.y.toFixed(1) + ' Q' + cx.toFixed(1) + ' ' + cy.toFixed(1) + ' ' + B.x.toFixed(1) + ' ' + B.y.toFixed(1), w: (1 + n * 0.35).toFixed(2), dur: (6 - Math.min(4, n * 0.6)).toFixed(1), o: !hl || a === hl || b === hl ? 0.7 : 0.12 };
    });
    const hexPts = [-90, -30, 30, 90, 150, 210].map(g => { const r = g * Math.PI / 180; return (500 + Math.cos(r) * 178).toFixed(1) + ',' + (350 + Math.sin(r) * 178).toFixed(1); }).join(' ');
    const hm = hl && this.member(hl);
    const hov = hm ? { left: pos[hl].x / 10, top: pos[hl].y / 7, binder: hm.binder, activity: hm.activity } : { left: 0, top: 0, binder: '', activity: '' };

    const listRow = (m, indent) => { const lk = this.look(m), pc = this.pendingFor(m.name); return { key: m.name, name: m.name, liveCls: m.status === 'working' ? 'sd-live-ring' : '', binder: m.binder, indent, ring: lk.ring, fill: lk.fill, glow: lk.glow, bstyle: lk.bstyle, pressure: m.pressure.length > 0, badge: pc > 0, badgeN: pc, go: () => this.openPanel({ kind: 'member', id: m.name }) }; };
    const memberGroups = !members.length ? [] : [{ key: 'g-root', label: R, rows: [listRow(this.member(R), 2)] }].concat(
      members.filter(m => m.parent === R).map(p => ({ key: 'g-' + p.name, label: p.name, rows: [listRow(p, 2)].concat(...members.filter(k => k.parent === p.name).map(k => [listRow(k, 22)].concat(members.filter(g => g.parent === k.name).map(g => listRow(g, 42))))) })));

    // panel: a swarm's list (decisions pinned, working state, now, messages); anything opened shows in the center
    const panel = S.panel;
    const who = (x) => x === 'owner' ? 'you' : x;
    /** the messages a swarm wrote during a session fold into that session's item: each fact shows once */
    const sessionParts = (m, L) => {
      if (!L || !L.startedAt) return [];
      const a = Date.parse(L.startedAt) - 2000, b = Date.parse(L.endedAt || L.startedAt) + 5000;
      return Object.keys(this.WALLS).filter(k => { const w = this.WALLS[k]; return w.from === m.name && w.at >= a && w.at <= b && w.rawType !== 'OWNER_ADJUDICATION'; });
    };
    /** a session's own summary: from its log; for the latest, the member log read if the list has none yet */
    const sessionText = (m, X) => X.result || (m.last && X.startedAt === m.last.startedAt && m.status !== 'working' && m.logFull) || X.detail || '';
    let mem = {};
    if (panel && panel.kind === 'member' && (this.member(panel.id) || this.MEMBERS[0])) {
      const m = this.member(panel.id) || this.MEMBERS[0], lk = this.look(m), c = S.compose, L = m.last, working = m.status === 'working';
      const folded = new Set();
      for (const X of m.sessions) sessionParts(m, X).forEach(k => folded.add(k));
      const pend = bs === 'normal' ? this.sorted().filter(d => d.from === m.name && !S.decided[d.id]) : [];
      const pinned = new Set(pend.map(d => d.id));
      const mine = Object.keys(this.WALLS).filter(k => (this.WALLS[k].from === m.name || this.WALLS[k].to === m.name) && !folded.has(k) && !pinned.has(k));
      const isSetup = (k) => this.WALLS[k].rawType === 'SEED';
      // the owner's answer folds into the question it answers (one item: the question, marked 'you answered: ...')
      const answerOf = {};
      for (const k of mine) {
        const r = this.WALLS[k];
        if (r.rawType !== 'OWNER_ADJUDICATION_RESPONSE') continue;
        if (!r.loaded) this.needWall(k);
        const q = r.inReply && this.WALLS[r.inReply] ? r.inReply : mine.find(x => this.WALLS[x].rawType === 'OWNER_ADJUDICATION' && this.WALLS[x].from === r.to && r.question && this.WALLS[x].question === r.question);
        if (q) answerOf[q] = r;
      }
      const answers = new Set(Object.values(answerOf));
      const shown = mine.filter(k => !answers.has(this.WALLS[k]));
      const setupN = shown.filter(isSetup).length;
      let feed = shown.filter(k => S.setupOpen || !isSetup(k)).map(k => {
        const w = this.WALLS[k], bad = w.rawStatus === 'FAILED' || w.rawStatus === 'ESCALATED';
        const toYou = w.to === 'owner' && w.rawStatus === 'PENDING', fyi = toYou && w.rawType !== 'OWNER_ADJUDICATION';
        return { key: k, at: w.at, mins: w.mins, who: who(w.from) + ' → ' + who(w.to), kind: w.kindWord, ago: agoWords(w.mins),
          line: isSetup(k) ? who(w.from) + ' set up ' + who(w.to) : w.text,
          flag: bad ? w.status : fyi ? 'for your information' : answerOf[k] ? 'you answered' + (answerOf[k].answer ? ': ' + plainMd(answerOf[k].answer, 80) : '') : w.rawType === 'OWNER_ADJUDICATION' && w.rawStatus === 'DEFERRED' ? 'later' : '',
          flagInk: bad ? 'var(--red)' : answerOf[k] ? 'var(--gold)' : 'var(--mute)', go: () => this.openThread({ kind: 'wall', id: k }) };
      });
      for (const X of m.sessions) {
        const n = sessionParts(m, X).length, txt = sessionText(m, X);
        feed.push({ key: 'session:' + X.startedAt, at: Date.parse(X.endedAt || X.startedAt || '') || 0, mins: X.mins, who: m.name, kind: 'session' + (X.task ? ' \u00b7 \u201c' + plainMd(X.task, 40) + '\u201d' : ''), ago: agoWords(X.mins),
          line: X.ok ? plainMd(txt, 240) || 'finished' : 'failed: ' + X.text,
          flag: !X.ok ? 'failed' : n ? 'with ' + n + (n === 1 ? ' message it sent' : ' messages it sent') : '', flagInk: X.ok ? 'var(--mute)' : 'var(--red)',
          go: () => this.openThread({ kind: 'session', id: m.name, at: X.startedAt }) });
      }
      feed.sort((a, b) => (b.at || 0) - (a.at || 0) || a.mins - b.mins);
      const feedTotal = feed.length;
      if (!S.feedAll) feed = feed.slice(0, 8);
      const thOpen = S.thread && (S.thread.kind === 'wall' ? S.thread.id : S.thread.kind === 'session' ? 'session:' + S.thread.at : '');
      feed = feed.map(f => ({ ...f, kindKey: f.key.indexOf('session:') === 0 ? 'session' : 'message', hasFlag: !!f.flag, bg: thOpen === f.key ? 'var(--sel)' : 'transparent' }));
      const blocked = this.connBlocked(m);
      const startedWords = m.starting ? '' : agoWords(minsSince(m.sessionStartedAt));
      const cfg = { water: ['start a work session — what should it work on?', 'a task in plain words', 'water'], message: ['a message to ' + m.name, 'write it here', 'send'], urgent: ['urgent — interrupts what it’s doing', 'what needs attention now?', 'send urgent'] }[c] || ['', '', ''];
      const tipFor = { water: 'start a work session: give it a task and it works on it now', message: 'leave a message it reads when it next works', urgent: working ? 'interrupt what it is doing right now' : 'leave an urgent note it reads first thing next time it works (does not start a session)', wind: working ? 'ask it to finish its current step and stop' : 'only while it is working' };
      mem = { name: m.name, status: m.starting ? 'starting' : m.status, statusInk: working ? 'var(--blue)' : 'var(--mute)', ring: lk.ring, fill: lk.fill, glow: lk.glow, bstyle: lk.bstyle,
        glyphCls: working ? 'sd-live-ring' : '', dotCls: working ? 'sd-live-dot' : '',
        pressure: m.pressure.length > 0, pressureText: m.pressure.join(' · '),
        parentLine: m.parent ? 'part of ' + m.parent : 'the top swarm of ' + D.me.orgName, binder: m.binder,
        hasDecisions: pend.length > 0, decisionsLabel: pend.length === 1 ? 'waiting on you' : pend.length + ' waiting on you',
        decisions: pend.map(d => ({ key: d.id, question: plainMd(d.question, 220) || 'a question', age: agoWords(d.mins), go: () => this.openThread({ kind: 'decision', id: d.id }) })),
        isWorking: working, workingLine: m.starting ? 'starting a session…' : 'working now · started ' + startedWords, hasLiveTask: working && !!m.liveTask, liveTask: plainMd(m.liveTask, 160),
        waterOffShow: working && c !== 'stop', notStopping: working && !m.starting && c !== 'stop', stopping: c === 'stop' && working,
        waterOffLine: m.starting ? 'water is off while the session starts.' : 'water is off while it works (started ' + startedWords + '). stop it to start over, or send an urgent note.',
        hasFocus: m.focus !== '—', focus: m.focus, hasNext: m.next.length > 0, next: m.next.map((t, i) => ({ key: 'n' + i, t })),
        hasLast: !!L && !working, lastHead: L ? L.head : '', lastInk: L ? (L.ok ? 'var(--ink2)' : 'var(--red)') : 'var(--mute)', lastFailed: !!(L && !L.ok),
        lastGo: () => this.openThread({ kind: 'session', id: m.name, at: L && L.startedAt }),
        againShow: !!(L && !L.ok && L.kind !== 'no_credential' && !working), againGo: () => this.setState({ compose: 'water', composeText: L && L.task ? L.task : '' }),
        lastCred: !!(L && L.kind === 'no_credential' && !working), connectGo: () => this.openSheet('providers', (L && L.agent && Object.keys(PROV_LABEL).find(k => PROV_LABEL[k] === L.agent)) || m.pipe), connectWord: 'set up ' + ((L && L.agent) || this.agentWord(m)),
        hasOutputs: m.outputs.length > 0, outputs: m.outputs.map((f, i) => ({ key: 'o' + i, f, go: () => window.open(seedApi.rawArtifactUrl(m.name, f), '_blank', 'noopener') })),
        feed, noWalls: feedTotal === 0 && setupN === 0, feedMore: !S.feedAll && feedTotal > 8, feedMoreWord: 'show ' + (feedTotal - 8) + ' more', feedMoreGo: () => this.setState({ feedAll: true }),
        setupShow: setupN > 0, setupWord: S.setupOpen ? 'hide setup history' : 'show setup history (' + setupN + ')', setupGo: () => this.setState(s => ({ setupOpen: !s.setupOpen })),
        ...this.memProv(m),
        waterBlocked: c === 'water' && blocked && !working, blockedLine: this.agentWord(m) + ' isn\'t ready (' + this.pipeReason(m.pipe) + '), so ' + m.name + ' can\'t start a session. set it up in AI providers, or pick another provider for this swarm above.',
        composing: !!c && c !== 'stop' && !(c === 'water' && (blocked || working)),
        tiles: [['water', 'water', 'M8 2.5c2.2 3 3.6 5 3.6 6.9a3.6 3.6 0 0 1-7.2 0C4.4 7.5 5.8 5.5 8 2.5z'], ['message', 'message', 'M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z'], ['urgent', 'urgent', 'M9 1.8 3.8 9h4.1l-.9 5.2L12.2 7H8.1z'], ['wind', 'wind down', 'M12.8 10.2A5.2 5.2 0 0 1 5.8 3.2a5.2 5.2 0 1 0 7 7z']].map(([k, label, d]) => {
          const off = (k === 'water' && working) || (k === 'wind' && !working), on = !off && c === k;
          return { key: k, label, d, testId: 'tile-' + k, off: off ? 'true' : 'false', tip: k === 'water' && working ? (m.starting ? 'starting a session' : 'working now, started ' + startedWords) + ' — water is available again when this session ends' : tipFor[k],
            bg: on ? 'var(--sel)' : 'var(--card)', border: on ? 'var(--hair)' : 'transparent', ink: on ? 'var(--ink)' : 'var(--ink2)', o: off ? 0.38 : 1, cursor: off ? 'not-allowed' : 'pointer',
            go: off ? () => {} : k === 'wind' ? () => this.windDown(m) : () => this.setState({ compose: c === k ? null : k, composeText: '' }) }; }),
        composeLabel: cfg[0], composePh: cfg[1], composeWord: cfg[2], composeText: S.composeText,
        composeInput: (e) => this.setState({ composeText: e.target.value }),
        composeCancel: () => this.setState({ compose: null, composeText: '' }),
        composeSend: () => this.composeSend(m, c, S.composeText),
        stopConfirm: () => this.stopMember(m), stopGo: () => this.setState({ compose: 'stop' }) };
      mem.nowShow = mem.hasFocus || mem.hasNext || mem.hasLast || mem.hasOutputs;
    }

    // thread: the center pane (message board post view)
    let th = {};
    const T = S.thread;
    const fileRows = (list) => list.map((f, i) => {
      const a = this.ARTIFACTS.find(x => x.path === f || f.endsWith('/' + x.path) || x.path.endsWith('/' + f));
      return { key: 'f' + i, f, can: !!a, cannot: !a, go: a ? () => window.open(seedApi.rawArtifactUrl(a.by, a.path), '_blank', 'noopener') : () => {} };
    });
    const histRows = (h) => h.map(([what, when], i, arr) => ({ key: 'h' + i, what, when, dot: what.includes('fail') ? 'var(--red)' : what.includes('you') ? 'var(--gold)' : 'var(--ink2)', lineO: i === arr.length - 1 ? 0 : 1 }));
    const partOf = (k) => { const w = this.WALLS[k], open = !!S.partOpen[k]; this.needWall(k); return { key: k, who: who(w.from) + ' \u2192 ' + who(w.to), kind: w.kindWord, ago: agoWords(w.mins), body: w.full || w.text,
      open, closed: !open, preview: plainMd(w.full || w.text, 200), toggleWord: open ? 'hide' : 'show', toggle: () => this.setState(s2 => ({ partOpen: { ...s2.partOpen, [k]: !s2.partOpen[k] } })) }; };
    const memberGo = (n) => () => { if (this.member(n)) this.setState(s => ({ thread: null, panel: { kind: 'member', id: n, back: null }, view: s.view === 'board' ? 'lattice' : s.view })); };
    if (T) {
      const base = { backWord: T.prev ? 'back' : panel && panel.kind === 'member' ? 'back to ' + panel.id : T.fromView === 'board' ? 'back to decisions' : 'back', back: () => this.threadBack(),
        hasTo: true, hasStatus: true, isDecision: false, cards: [], hasTitle: false, hasAsked: false, hasProblem: false, hasBody: false, parts: [], hasFiles: false, files: [], hasDetails: false, details: [], hasHistory: false, history: [] };
      const d = T.kind === 'decision' || T.kind === 'wall' ? this.DECISIONS.find(x => x.id === T.id && (!this.isDeferred(x) || T.kind === 'decision')) : null;
      const w = this.WALLS[T.id];
      if (d && (T.kind === 'decision' || (w && w.rawType === 'OWNER_ADJUDICATION'))) {
        const done = S.decided[d.id];
        th = { ...base, from: d.from, to: 'you', kind: 'needs your decision', ago: agoWords(d.mins), status: done ? 'recorded' : d.urgency === 'critical' ? 'urgent \u00b7 waiting on you' : 'waiting on you', statusInk: done ? 'var(--ink2)' : 'var(--gold)',
          isDecision: true, cards: [mkCard(d, false, true)], parts: d.refs.filter(r => this.WALLS[r]).map(partOf),
          hasHistory: !!(w && w.history.length > 1), history: w ? histRows(w.history) : [], fromGo: memberGo(d.from), toGo: () => {} };
      } else if (T.kind === 'session') {
        const m = this.member(T.id), L = m && ((m.sessions || []).find(x => x.startedAt === T.at) || m.last);
        if (m && L) {
          const working = m.status === 'working', body = sessionText(m, L);
          th = { ...base, from: m.name, hasTo: false, kind: 'session', hasStatus: !L.ok, status: L.ok ? 'finished' : 'failed', statusInk: L.ok ? 'var(--ink2)' : 'var(--red)',
            ago: L.head, hasAsked: !!L.task, asked: L.task,
            hasProblem: !L.ok, problem: L.text, hasProblemNext: !!L.next, problemNext: L.next,
            cred: L.kind === 'no_credential' && !working, credWord: 'set up ' + (L.agent || this.agentWord(m)), credGo: () => this.openSheet('providers', (L.agent && Object.keys(PROV_LABEL).find(k => PROV_LABEL[k] === L.agent)) || m.pipe),
            again: !L.ok && L.kind !== 'no_credential' && !working, againGo: () => this.setState({ thread: null, panel: { kind: 'member', id: m.name, back: null }, compose: 'water', composeText: L.task || '' }),
            hasBody: !!body, body: (L.ok ? '' : (m.pipe === 'claude' ? '**Claude said:** ' : '**the agent said:** ')) + body,
            parts: sessionParts(m, L).sort((a, b) => this.WALLS[a].at - this.WALLS[b].at).map(partOf),
            hasFiles: m.outputs.length > 0, files: fileRows(m.outputs), fromGo: memberGo(m.name), toGo: () => {} };
        } else th = { ...base, from: T.id, hasTo: false, kind: 'session', ago: '', hasStatus: false, hasBody: true, body: 'no session to show yet.', fromGo: memberGo(T.id), toGo: () => {} };
      } else {
        const x = w || { from: '—', to: '—', kindWord: 'message', rawStatus: '', status: 'not found', mins: 0, text: 'this message is no longer there.', full: '', payload: [], files: [], history: [], inReply: '' };
        const replies = Object.keys(this.WALLS).filter(k => { const r = this.WALLS[k]; return k !== T.id && ((r.inReply && (r.inReply === T.id || (x.id && r.inReply === x.id)))
          || (x.rawType === 'OWNER_ADJUDICATION' && r.rawType === 'OWNER_ADJUDICATION_RESPONSE' && !r.inReply && r.to === x.from && r.question && r.question === x.question)); });
        th = { ...base, from: x.from, to: who(x.to), kind: x.kindWord, ago: agoWords(x.mins), status: x.status, statusInk: x.rawStatus === 'FAILED' || x.rawStatus === 'ESCALATED' ? 'var(--red)' : x.status === 'waiting on you' ? 'var(--gold)' : 'var(--mute)',
          hasTitle: x.rawType === 'SEED', title: x.rawType === 'SEED' ? who(x.from) + ' set up ' + who(x.to) + ' and gave it its first job' : '',
          hasBody: true, body: x.full || x.text, parts: replies.map(partOf),
          hasFiles: x.files.length > 0, files: fileRows(x.files), hasDetails: x.payload.length > 0, details: x.payload.map(([k, v], i) => ({ key: 'k' + i, k, v })),
          hasHistory: x.history.length > 1, history: histRows(x.history), fromGo: memberGo(x.from), toGo: memberGo(x.to) };
      }
    }
    const panelStyle = narrow
      ? { position: 'absolute', left: 0, right: 0, bottom: 0, height: '82%', zIndex: 14, display: 'flex', flexDirection: 'column', background: 'var(--glassHi)', backdropFilter: 'blur(18px)', borderRadius: '20px 20px 0 0', boxShadow: '0 -14px 40px var(--shade)', animation: 'fadein 0.3s ease' }
      : { position: 'absolute', right: '14px', top: '66px', bottom: '96px', width: panelW + 'px', zIndex: 9, display: 'flex', flexDirection: 'column', background: 'var(--glass)', backdropFilter: 'blur(18px)', borderRadius: '18px', boxShadow: '0 20px 60px var(--shade)', animation: 'fadein 0.3s ease' };

    const chat = S.chat.map((m, i) => {
      if (m.you) return { key: 'c' + i, you: true, bot: false, text: m.text };
      const card = m.card, heavy = card && card.tier === 'heavy', st = m.state;
      return { key: 'c' + i, you: false, bot: true, text: m.text,
        hasChips: (m.chips || []).length > 0,
        chips: (m.chips || []).map(([k, id, label], j) => ({ key: 'ch' + j, label, shape: k === 'wall' ? '1px' : '50%', go: () => { if (k === 'member') this.setState({ view: 'lattice' }); if (k === 'member') this.openPanel({ kind: 'member', id }); else this.openThread({ kind: 'wall', id }); } })),
        hasCard: !!card, tierNote: heavy ? 'heavy \u00b7 can\u2019t be undone' : card && !card.id && st === 'done' ? 'small \u00b7 ran on autopilot' : 'small \u00b7 runs once you confirm',
        cardBorder: heavy ? 'var(--red)' : 'var(--hair)', cardBg: heavy ? 'var(--redFill)' : 'transparent', tierInk: heavy ? 'var(--red)' : 'var(--mute)',
        action: card ? card.action : '', hasPreview: !!(card && card.preview), preview: (card && card.preview || []).map((t, j) => ({ key: 'p' + j, t })),
        cardOpen: st === 'open', cardClosed: st === 'done' || st === 'cancelled' || st === 'running' || st === 'failed' || st === 'elsewhere', cardResult: st === 'done' ? 'done \u00b7 just now' : st === 'running' ? 'running\u2026' : st === 'failed' ? 'didn\u2019t run \u00b7 ' + (m.result || 'failed') : st === 'elsewhere' ? 'handled elsewhere (confirmed, rejected or expired)' : 'cancelled',
        confirm: () => this.setCard(i, 'done'), cancel: () => this.setCard(i, 'cancelled'),
        confirmWord: heavy ? 'yes, ' + (card.verb === 'stop' ? 'stop ' : card.verb + ' ') + (card.member || '') : 'confirm',
        confirmStyle: { padding: '8px 16px', border: heavy ? 'none' : '1px solid var(--hair)', borderRadius: '18px', background: heavy ? 'var(--red)' : 'var(--sel)', color: heavy ? 'var(--onInk)' : 'var(--ink)', fontFamily: "'IBM Plex Mono', monospace", fontSize: '10.5px', letterSpacing: '0.06em', cursor: 'pointer' },
        hasDraft: !!m.draft, draftFor: m.draft ? m.draft.label : '', draft: m.draft ? m.draft.text : '',
        toBoard: () => { if (!m.draft) return; const id = m.draft.for; this.setState(s => ({ view: 'board', panel: null, conOpen: false, expanded: { ...s.expanded, [id]: true }, ans: { ...s.ans, [id]: { ...this.ans(id), sel: ['yes'] } } })); },
      };
    });

    const glyphSamples = [
      { label: 'working', m: { status: 'working' } }, { label: 'idle', m: { status: 'idle' } }, { label: 'waiting on you', m: { status: 'idle' }, badge: true },
      { label: 'under pressure', m: { status: 'idle' }, pressure: true }, { label: 'dormant', m: { status: 'dormant' } },
    ].map((g, i) => { const lk = this.look(g.m); return { key: 'gs' + i, label: g.label, live: lk.live, ring: lk.ring, fill: lk.fill, glow: lk.glow, bstyle: lk.bstyle, pressure: !!g.pressure, badge: !!g.badge }; });

    const threadShow = S.conOpen && S.chat.length > 0;
    return {
      theme, setRoot: this.setRoot, stop: (e) => e.stopPropagation(), orgName: S.orgName && S.orgName !== D.me.orgName ? S.orgName : D.me.orgName, wide: !narrow, narrow,
      voidClick: () => { if (S.sheet) this.closeSheet(); else if (S.liveOpen) this.setState({ liveOpen: false }); else if (S.settingsOpen) this.setState({ settingsOpen: false }); else if (S.conOpen) this.setState({ conOpen: false }); else if (S.panel && !narrow) this.setState({ panel: null }); },
      goBoard: () => this.setState({ view: 'board', thread: null, settingsOpen: false, liveOpen: false, connOpen: false, panel: null, compose: null }),
      goArt: () => this.setState({ view: 'artifacts', thread: null, settingsOpen: false, liveOpen: false, connOpen: false, panel: null, compose: null }),
      artTabBg: isArt ? 'var(--sel)' : 'transparent', artTabInk: isArt ? 'var(--ink)' : 'var(--mute)',
      hasNewArt: newArtCount > 0, newArtCount, showArt: isArt && !T, artGroups, artEmpty: artGroups.length === 0,
      artSub: newArtCount ? newArtCount + ' new since you last looked' : 'everything the swarm has made',
      artAllGo: () => this.setState({ artNewOnly: false }), artNewGo: () => this.setState({ artNewOnly: true }),
      artAllBg: !S.artNewOnly ? 'var(--sel)' : 'transparent', artNewBg: S.artNewOnly ? 'var(--sel)' : 'transparent',
      artSeenAll: () => { this.setState({ artSeen: Object.fromEntries(this.ARTIFACTS.map(a => [a.id, true])) }); seedApi.post('/artifacts/seen', { all: true }).then(() => { this.toast('all marked seen'); this.store.refresh(); }).catch(e => this.toast('not saved: ' + e.message, 'var(--red)')); },
      ownerInitial: (S.orgName || D.me.orgName || '?').charAt(0).toUpperCase(), ownerEmail: D.me.identity === 'owner' ? 'signed in as the owner' : D.me.identity + ' · owner', setRot: S.settingsOpen ? 90 : 0,
      acctStats: [{ key: 's1', k: 'swarms', v: String(members.filter(m => m.status !== 'dormant').length) }, { key: 's2', k: 'spent this month', v: D.me.spendMonth }, { key: 's3', k: 'since', v: D.me.since }], accessKey: D.me.accessKey,
      renameGo: () => this.setState({ renaming: true, renameText: D.me.orgName }), renaming: S.renaming, notRenaming: !S.renaming, renameText: S.renameText,
      renameInput: (e) => this.setState({ renameText: e.target.value }), renameCancel: () => this.setState({ renaming: false }),
      renameKey: (e) => { if (e.key === 'Enter') this.renameSave(); if (e.key === 'Escape') this.setState({ renaming: false }); }, renameSave: () => this.renameSave(),
      signOut: () => seedApi.logout().then(() => location.reload()), connWord: D.me.connWord + (S.live ? '' : ' \u00b7 offline'), connDot: S.live ? 'var(--ink2)' : 'var(--red)', goLattice: () => this.setState({ view: 'lattice', hover: null, settingsOpen: false, thread: null }),
      mapWord: 'swarms',
      // an AI provider that swarms use is not ready: one persistent pill; it opens settings > AI providers
      ...this.bannerVals(D, members, narrow), connDropTop: narrow ? 108 : 112,
      connToggle: (e) => { if (e) e.stopPropagation(); this.openSheet('providers'); },
      openProviders: (e) => { if (e) e.stopPropagation(); this.openSheet('providers'); }, openKeys: (e) => { if (e) e.stopPropagation(); this.openSheet('keys'); },
      ...this.provSummaryVals(D),
      ...this.turtleVals(D),
      ...this.sheetVals(narrow),
      listTop: 100,   // mobile: below both top rows (tabs; then the connect pill and the working count)
      // narrow screens: the reference's top bar is wider than 390 px and the status pill covered 'decisions' (LB-M-12)
      tabPadX: narrow ? 7 : 12, tabLs: narrow ? 0.03 : 0.06, livePillTop: narrow ? 62 : 16, liveDropTop: narrow ? 108 : 62,
      mapTabBg: !isBoard && !isArt && view !== 'sheet' ? 'var(--sel)' : 'transparent', mapTabInk: !isBoard && !isArt && view !== 'sheet' ? 'var(--ink)' : 'var(--mute)',
      boardTabBg: isBoard ? 'var(--sel)' : 'transparent', boardTabInk: isBoard ? 'var(--ink)' : 'var(--mute)',
      hasPending: pending > 0, pendingCount: pending, liveCount: D.loaded ? members.filter(m => m.status === 'working').length : '\u2026', connTitle: S.live ? 'live: changes in your swarms show here as they happen' : 'the live connection dropped; reconnecting',
      toggleSettings: () => this.setState(s => ({ settingsOpen: !s.settingsOpen, liveOpen: false, connOpen: false, renaming: false, sheet: null })),
      toggleLive: () => this.setState(s => ({ liveOpen: !s.liveOpen, settingsOpen: false, connOpen: false })), liveOpen: S.liveOpen, liveBg: S.liveOpen ? 'var(--sel)' : 'transparent', liveRot: S.liveOpen ? 90 : 0,
      memberCount: members.filter(m => m.status !== 'dormant').length,
      liveRows: members.filter(m => m.status === 'working').map(m => { const usual = m.usualSessionMin || 40; const mins = Math.max(1, Math.round((Date.now() - Date.parse(m.sessionStartedAt || new Date().toISOString())) / 60000)); const over = mins > usual * 1.5; return { key: m.name, name: m.name, parent: m.parent ? 'in ' + m.parent : 'top swarm', focus: m.starting ? 'starting a session…' : m.liveTask ? 'working on: ' + m.liveTask.slice(0, 120) : m.focus !== '—' ? m.focus : 'working (no task recorded)', dur: mins < 60 ? mins + ' min' : Math.round(mins / 60) + ' h', durInk: over ? 'var(--red)' : 'var(--mute)', pct: Math.min(100, Math.round(mins / usual * 100)), barCol: over ? 'var(--red)' : 'var(--blue)', go: () => { this.setState({ liveOpen: false }); this.openPanel({ kind: 'member', id: m.name }); } }; }),
      liveNone: members.filter(m => m.status === 'working').length === 0,
      hasIdleLine: true, idleLine: members.filter(m => m.status === 'idle').length + ' resting \u00b7 ' + members.filter(m => m.status === 'dormant').length + ' dormant \u00b7 bar shows time against its usual session', settingsOpen: S.settingsOpen, setBg: S.settingsOpen ? 'var(--sel)' : 'transparent',

      showMap: !narrow, showList: narrow && view === 'lattice',
      veilO: isBoard || isArt || view === 'sheet' || !!T ? 1 : 0, showBoard: isBoard && !T, showSheet: view === 'sheet', boardPadTop: this.bannerVals(D, members, narrow).connShow ? (narrow ? 112 : 124) : (narrow ? 78 : 92),
      boardTitle: view === 'cards' ? 'every way a decision can ask' : 'waiting on you',
      boardSub: bs === 'loading' ? (S.loadErr ? 'can\u2019t reach your swarms \u00b7 retrying' : 'gathering\u2026') : view === 'cards' ? 'one choice \u00b7 yes or no \u00b7 approve \u00b7 several \u00b7 rank \u00b7 words' : pending ? pending + ' waiting, most pressing first' : '',
      boardLoading: bs === 'loading', skeletons: [{ key: 's1' }, { key: 's2' }, { key: 's3' }],
      boardEmpty: bs === 'empty' || (bs === 'normal' && view === 'board' && cards.length === 0), lastDecisionLine: D.lastDecisionLine,
      cards, groups, hasGroups: groups.length > 0,
      fyi: this.FYI.map((f, i) => ({ key: 'fy' + i, ...f })), hasFyi: !S.fyiAcked && this.FYI.length > 0 && bs === 'normal' && view === 'board',
      ackAll: () => { this.setState({ fyiAcked: true }); Promise.all(this.FYI.map(f => seedApi.call('ack_wall', { path: f.id, status: 'COMPLETED', result: 'read by the owner' }))).then((rs) => {
        if (rs.some(r => r && r.ok === false)) throw new seedApi.ApiError(422, Store.reason((rs.find(r => r && r.ok === false) || {}).output)); this.toast('acknowledged'); this.setState({ fyiAcked: false }); this.store.refresh(); }).catch(e => { this.setState({ fyiAcked: false }); this.toast('not acknowledged: ' + e.message, 'var(--red)'); }); },

      mapRight, latW: Math.round(1000 * sc), latH: Math.round(700 * sc), nodes, tree, traffic, hexPts,
      hoverShow: !!hm, hov, leaveNode: () => this.setState({ hover: null }), memberGroups, glyphSamples,

      panelOpen, panelShade: narrow && panelOpen, panelStyle, closePanel: () => this.setState({ panel: null, compose: null }),
      panelKind: panel ? 'swarm' : '', panelBack: !!(panel && panel.back), panelBackGo: () => this.setState(s => ({ panel: s.panel.back, compose: null })),
      isMember: !!panel && panel.kind === 'member', mem,
      showThread: !!T, th, threadWrapStyle: narrow ? { position: 'absolute', inset: 0, zIndex: 17, overflowY: 'auto', background: 'var(--glassHi)', backdropFilter: 'blur(18px)' } : { position: 'absolute', left: 0, top: this.bannerVals(D, members, narrow).connShow ? '110px' : '66px', bottom: '92px', right: mapRight + 'px', zIndex: 5, overflowY: 'auto', padding: '12px 20px 24px' },
      threadCls: narrow ? 'sd-thread narrow' : 'sd-thread',
      payloadOpen: S.payloadOpen, payloadRot: S.payloadOpen ? 90 : 0, togglePayload: () => this.setState(s => ({ payloadOpen: !s.payloadOpen })), stopLink: (e) => e.preventDefault(),

      conZ: threadShow ? 15 : 11, threadShow, threadMax: narrow ? '62vh' : 'min(56vh, 520px)', conCollapse: () => this.setState({ conOpen: false }),
      promptsShow: S.conOpen && S.chat.length === 0, conFocus: () => this.setState({ conOpen: true, settingsOpen: false }),
      chat, chatBusy: S.chatBusy, setChat: (el) => { this._chatEl = el; },
      prompts: this.PROMPTS.map((t, i) => ({ key: 'pr' + i, text: t, go: () => this.send(t) })),
      chatInput: S.chatInput, chatInputGo: (e) => this.setState({ chatInput: e.target.value }),
      chatKey: (e) => { if (e.key === 'Enter') this.send(S.chatInput); if (e.key === 'Escape') this.setState({ conOpen: false }); }, chatSendGo: () => this.send(S.chatInput),

      toggleAutopilot: () => { const v = !S.autopilot; this.setState({ autopilot: v }); seedApi.post('/settings/autopilot', { act: v }).then(() => { this.toast(v ? 'autopilot on for small actions' : 'autopilot off'); this.store.refresh(); }).catch(e => { this.setState({ autopilot: !v }); this.toast('not saved: ' + e.message, 'var(--red)'); }); },
      apTrack: S.autopilot ? 'var(--ink)' : 'transparent', apKnob: S.autopilot ? 18 : 2, apKnobFill: S.autopilot ? 'var(--onInk)' : 'var(--ink2)',
      setDark: () => this.setState({ theme: 'dark' }), setLight: () => this.setState({ theme: 'light' }),
      darkBg: theme === 'dark' ? 'var(--sel)' : 'transparent', lightBg: theme === 'light' ? 'var(--sel)' : 'transparent',
      toastTop: (narrow || this.bannerVals(D, members, narrow).connShow) ? 112 : 70,
      toastShow: !!S.toast, toastText: S.toast ? S.toast.text : '', toastDot: S.toast ? S.toast.dot : 'var(--ink2)',
    };
  }
}

// ------------------------------------------------------------------ sign-in (token -> HttpOnly session cookie)
const { h, Component: PC, render } = window.preact;
class SignIn extends PC {
  state = { token: '', err: '', busy: false };
  go = async (e) => {
    if (e) e.preventDefault();
    const t = this.state.token.trim();
    if (!t || this.state.busy) return;
    this.setState({ busy: true, err: '' });
    try { await seedApi.login(t); this.setState({ token: '' }); this.props.done(); }
    catch (x) { this.setState({ busy: false, err: x.message || 'sign-in failed' }); }
  };
  render() {
    const S = this.state, mono = "'IBM Plex Mono', monospace";
    return h('div', { 'data-sd-theme': this.props.theme, style: { position: 'absolute', inset: 0, overflow: 'hidden', background: 'var(--field)', color: 'var(--ink)', fontFamily: "'Space Grotesk', system-ui, sans-serif", display: 'flex', alignItems: 'center', justifyContent: 'center' } },
      h('div', { style: { position: 'absolute', inset: 0, pointerEvents: 'none', backgroundImage: 'linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px)', backgroundSize: '56px 56px', maskImage: 'radial-gradient(ellipse 62% 62% at 50% 50%, #000 30%, transparent 80%)' } }),
      h('form', { onSubmit: this.go, style: { position: 'relative', width: 'min(380px, calc(100% - 28px))', padding: '22px 24px', borderRadius: '18px', background: 'var(--glass)', backdropFilter: 'blur(18px)', boxShadow: '0 18px 50px var(--shade)', display: 'flex', flexDirection: 'column', gap: '14px', animation: 'fadein 0.3s ease' } },
        h('div', { style: { display: 'flex', alignItems: 'center', gap: '10px', fontFamily: mono, fontSize: '11px', letterSpacing: '0.06em', color: 'var(--ink2)' } },
          h('span', { style: { width: '10px', height: '10px', transform: 'rotate(45deg)', border: '1px solid var(--ink)', borderRadius: '2px' } }), 'seedling console'),
        h('div', { style: { fontSize: '22px', fontWeight: 300, letterSpacing: '-0.005em' } }, 'sign in'),
        h('div', { style: { fontSize: '14px', lineHeight: 1.6, color: 'var(--ink2)' } }, 'paste your access key. it is sent once and kept only as a sign-in cookie on this browser.'),
        h('input', { type: 'password', autocomplete: 'current-password', 'aria-label': 'access key', placeholder: 'sdl_o_…', value: S.token, onInput: (e) => this.setState({ token: e.target.value }),
          style: { padding: '12px 14px', border: '1px solid var(--hair)', borderRadius: '12px', background: 'transparent', color: 'var(--ink)', fontFamily: mono, fontSize: '12px', outline: 'none' } }),
        S.err ? h('div', { role: 'alert', style: { fontSize: '12.5px', color: 'var(--red)' } }, S.err) : null,
        h('div', { style: { display: 'flex', alignItems: 'center', gap: '12px' } },
          h('button', { type: 'submit', disabled: S.busy, style: { padding: '9px 20px', border: '1px solid var(--goldLine)', borderRadius: '20px', background: 'var(--goldFill)', color: 'var(--gold)', fontFamily: mono, fontSize: '10.5px', letterSpacing: '0.06em', whiteSpace: 'nowrap', flexShrink: 0, cursor: 'pointer', opacity: S.busy || !S.token.trim() ? 0.35 : 1 } }, S.busy ? 'signing in…' : 'sign in'),
          h('span', { style: { fontFamily: mono, fontSize: '9.5px', lineHeight: 1.5, color: 'var(--mute)' } }, 'lost it? on a browser that is still signed in: settings > access keys > make a key'))));
  }
}

// ------------------------------------------------------------------ boot
(async function boot() {
  // the Mac app opens the console with a fresh key in the fragment (#key=...): fragments never reach the server or its
  // logs; take it off the address bar first, before anything waits, then sign in with it
  let given = '';
  if (location.hash.indexOf('#key=') === 0) {
    try { given = decodeURIComponent(location.hash.slice(5)); } catch (e) { given = ''; }
    history.replaceState(null, '', location.pathname + location.search);
  }
  const el = document.getElementById('dc-root');
  const q = new URLSearchParams(location.search), props = {};
  ['view', 'dock', 'dockId', 'theme'].forEach(k => { if (q.get(k)) props[k] = q.get(k); });   // deep links; QA-only props stay off
  if (props.view && !['lattice', 'board', 'artifacts'].includes(props.view)) delete props.view;
  let theme = props.theme || 'dark';
  try { theme = localStorage.getItem('seedling.theme') || theme; } catch (e) { /* private mode */ }
  const tpl = await (await fetch('console/template.html', { credentials: 'same-origin' })).text();
  const start = () => {
    render(null, el);
    seedApi.onSignedOut = () => location.reload();          // token revoked or session expired
    window.dcLite.mount(Component, el, props, tpl);
  };
  let s = null;
  try { s = await seedApi.session(); } catch (e) { s = null; }
  if (!s && given) {
    try { await seedApi.login(given); s = true; } catch (e) { s = null; }
  }
  given = '';
  if (s) start();
  else render(h(SignIn, { theme, done: start }), el);
})();
