/* console.js: the seedling console. The Component class below is the design reference's logic class
 * (Seedling Console.dc.html), ported 1:1: renderVals() is unchanged except where a mock became a real call.
 * Its UPPERCASE seams read from the Store, which adapts the gateway's /api/v1 to the reference's shapes
 * (WIRING_GUIDE §2). Every change goes through one registry verb as the owner (WIRING_GUIDE §3); the organism's
 * files stay the only state. */
'use strict';
const { DCLogic } = window.dcLite;

// ------------------------------------------------------------------ store: gateway -> reference shapes
const minsSince = (iso) => { const t = Date.parse(iso || ''); return isNaN(t) ? 0 : Math.max(0, Math.round((Date.now() - t) / 60000)); };
const agoWords = (m) => m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.round(m / 60) + ' h ago' : Math.round(m / 1440) + ' d ago';
const agoShort = (m) => m < 60 ? m + 'm' : m < 1440 ? Math.round(m / 60) + 'h' : Math.round(m / 1440) + 'd';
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
  stop() { if (this.es) this.es.close(); clearInterval(this.clock); clearInterval(this.poll); clearTimeout(this.t); }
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
    const [snap, pend, walls, arts, settings, usageMonth, usageAll, me, acts, conn] = await Promise.all([
      seedApi.get('/snapshot'), seedApi.get('/decisions'), seedApi.get('/walls', { limit: 400 }),
      seedApi.get('/artifacts', { limit: 150 }), seedApi.get('/settings'), seedApi.get('/usage', { since }),
      seedApi.get('/usage'), this.me ? Promise.resolve(this.me) : seedApi.session(), seedApi.get('/actions').catch(() => null),
      seedApi.get('/connection', this.connFresh ? { refresh: true } : undefined).catch(() => null)]);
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
      conn: conn || (this.raw && this.raw.conn) || null };
    this.emit();
    const open = Object.keys(this.detail);
    for (const id of open) this.loadMember(id, true);
  }
  async loadMember(id, quiet) {
    if (!/^[a-z][a-z0-9-]{0,23}$/.test(id)) return;
    const [d, h, l] = await Promise.all([seedApi.get('/members/' + id).catch(() => null), seedApi.get('/members/' + id + '/handoff').catch(() => null),
      seedApi.get('/members/' + id + '/log').catch(() => null)]);
    this.detail[id] = { d, handoff: h && h.text, log: l };
    if (!quiet || this.raw) this.emit();
  }
  async loadWall(path) {
    const r = await seedApi.get('/wall', { path }).catch(() => null);
    if (r && r.wall) { this.full[path] = { k: path + '|' + r.wall.status, wall: r.wall }; this.emit(); }
  }
  emit() { if (this.raw) this.onData(this.adapt()); }

  adapt() {
    const { snap, pend, walls, arts, settings, usageMonth, usageAll, acts, actsOk, conn } = this.raw;
    const byMember = {};
    for (const a of arts.artifacts) (byMember[a.by] = byMember[a.by] || []).push(a.path);
    const members = snap.members.map((m) => {
      const det = this.detail[m.id] || {}, live = m.session && m.session.live, ls = m.last_session;
      const u = (usageAll.members || {})[m.id];
      const status = live ? 'working' : m.signals && m.signals.dormant ? 'dormant' : 'idle';
      let session = 'not watered yet', activity = 'not watered yet', last = null;
      if (live) { const n = minsSince(m.session.started_at); session = 'working · started ' + agoWords(n); activity = 'watered ' + agoWords(n); }
      const liveTask = live && m.session.task ? String(m.session.task) : '';
      if (ls && (ls.ended_at || ls.started_at)) {
        const n = minsSince(ls.ended_at || ls.started_at), o = ls.outcome || null;
        const okRun = o ? o.kind === 'ok' : ls.rc === 0, dur = ls.seconds != null ? durWords(ls.seconds) : '';
        last = { ok: okRun, failed: !okRun && (o ? o.kind !== 'unknown' : ls.rc != null), kind: o ? o.kind : ls.rc === 0 ? 'ok' : 'unknown',
          head: (okRun ? 'finished ' : ls.rc == null && !o ? 'ended ' : 'failed ') + agoWords(n) + (dur ? ' · lasted ' + dur : ''),
          text: o ? o.text : okRun ? 'the session finished' : 'the session ended with an error', next: o ? o.next : '', detail: o ? o.detail : '',
          startedAt: ls.started_at, endedAt: ls.ended_at, mins: n, task: ls.task ? String(ls.task) : '' };
        if (!live) { session = last.head; activity = (okRun ? 'last worked ' : 'failed ') + agoWords(n); }
      }
      if (status === 'dormant') { session = lc(m.status); activity = lc(m.status); }
      const focus = section(det.handoff, 'focus')[0];
      const next = section(det.handoff, 'next').map(l => l.replace(/^(\d+[.)]|[-*])\s*/, '')).filter(Boolean).slice(0, 4);
      const lr = det.log && det.log.result;
      const logText = lr && lr.result ? lr.result : det.log && det.log.items && det.log.items.length ? String(det.log.items[det.log.items.length - 1].text || '') : '';
      return { name: m.id, parent: m.parent || null, binder: String(m.binder || '').replace(/\.$/, '') || '—', status, session, last, liveTask, pipe: String(m.pipe || 'claude').split(':')[0],
        sessionStartedAt: live ? m.session.started_at : null,
        usualSessionMin: u && u.sessions ? Math.max(5, Math.round(u.seconds / u.sessions / 60)) : 40,
        pressure: (m.pressure || []).map(p => (PRESSURE[p.kind] || (() => lc(p.kind)))(p)),
        focus: focus ? focus.slice(0, 160) : '—', next, activity,
        outputs: (byMember[m.id] || []).slice(0, 4), log: logText ? logText.slice(0, 320) : (det.log ? 'no session log yet.' : '…') };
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
      loaded: true, members, walls: W, decisions, conn,
      traffic: this.traffic(walls.walls),
      fyi: pend.fyi.map(f => ({ id: f.path, from: f.source, text: String(f.summary || lc(f.type)).slice(0, 140), age: agoShort(minsSince(f.created_at)) })),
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
      if (val && payload.length < 8) payload.push([lc(k), val.slice(0, 300)]);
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
    const line = firstText(w.summary, p);
    return { from: w.source, to: w.target, type: TYPE_WORD[w.type] || lc(w.type), kindWord: KIND_WORD[w.type] || lc(w.type), rawType: w.type, rawStatus: w.status, status, mins: minsSince(w.created_at), at: Date.parse(w.created_at || '') || 0,
      text: String(line || KIND_WORD[w.type] || lc(w.type)).replace(/\s+/g, ' ').slice(0, 600), payload, files: files.slice(0, 8), history };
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
    payloadOpen: true, compose: null, composeText: '', W: 1200, H: 800,
    starting: {}, connOpen: false, renaming: false, renameText: '', keyHelp: false, feedOpen: {}, feedAll: false,
    D: Store.empty(), live: false };

  componentDidMount() {
    this._esc = (e) => { if (e.key !== 'Escape') return; const S = this.state; if (S.connOpen) this.setState({ connOpen: false }); else if (S.liveOpen) this.setState({ liveOpen: false }); else if (S.settingsOpen) this.setState({ settingsOpen: false, renaming: false }); else if (S.panel) this.setState({ panel: null, compose: null }); };
    document.addEventListener('keydown', this._esc);
    const p = this.props;
    const panel = p.dock === 'member' && p.dockId ? { kind: 'member', id: p.dockId } : p.dock === 'wall' && p.dockId ? { kind: 'wall', id: p.dockId } : null;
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
  }
  componentWillUnmount() { document.removeEventListener('keydown', this._esc); if (this._ro) this._ro.disconnect(); clearTimeout(this._tt); clearTimeout(this._ct); if (this.store) this.store.stop(); }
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
  agentWord(m) { return { claude: 'Claude', codex: 'Codex', gemini: 'Gemini', antigravity: 'Antigravity', open: 'the open model' }[(m && m.pipe) || 'claude'] || 'the agent'; }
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
    const c = D.conn && D.conn.agents && D.conn.agents.claude, cw = this._connWas;
    if (c) { if (cw === false && c.connected === true) this.toast('Claude is connected; your swarms can work now', 'var(--blue)', 6000); this._connWas = c.connected; }
    if (changed) this.setState({ starting: st });
  }
  announce(m) {
    const l = m.last;
    if (l.ok) this.toast(m.name + ' finished' + (l.detail ? ': ' + l.detail.slice(0, 120) : ''), 'var(--blue)', 7000);
    else this.toast(m.name + ': session failed. ' + l.text + (l.next ? ' — ' + l.next : ''), 'var(--red)', 12000);
  }
  waterMember(name, task) {
    const m = this.member(name);
    if (this.connBlocked(m)) { this.setState({ connOpen: true }); return this.toast(this.agentWord(m) + ' isn’t connected yet, so ' + name + ' can’t start. connect it first', 'var(--red)', 8000); }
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
  checkConn() {
    this.toast('checking the connection…', 'var(--ink2)', 20000);
    seedApi.get('/connection', { refresh: true }).then(c => {
      const a = c && c.agents && c.agents.claude;
      if (a && a.connected === true) { this.setState({ connOpen: false }); this.toast('Claude is connected; your swarms can work now', 'var(--blue)', 6000); }
      else if (a && a.connected === false) this.toast('still not connected: ' + (a.reason || 'Claude is not signed in') + '. try one of the two ways, then check again', 'var(--red)', 10000);
      else this.toast('could not tell whether Claude is signed in; water a swarm to find out', 'var(--ink2)', 8000);
      this._connWas = a ? a.connected : this._connWas;
      this.store.refresh(0);
    }).catch(e => this.toast('could not check: ' + e.message, 'var(--red)'));
  }
  boardState() { return this.props.boardState || (this.state.D.loaded ? 'normal' : 'loading'); }
  pendingFor(n) { return this.boardState() !== 'normal' ? 0 : this.DECISIONS.filter(d => d.from === n && !this.state.decided[d.id] && !this.isDeferred(d)).length; }
  ago(m) { return m < 60 ? m + 'm' : m < 1440 ? Math.round(m / 60) + 'h' : Math.round(m / 1440) + 'd'; }
  toast(text, dot, ms) { clearTimeout(this._tt); this.setState({ toast: { text, dot: dot || 'var(--ink2)' } }); this._tt = setTimeout(() => this.setState({ toast: null }), ms || 2600); }
  setStatus(n, status, extra) { this.setState(s => ({ members: s.members.map(m => m.name === n ? { ...m, status, ...(extra || {}) } : m) })); }
  openPanel(d) { this.setState(s => ({ panel: { ...d, back: s.panel || null }, compose: null, payloadOpen: true, settingsOpen: false, liveOpen: false })); }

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

    const mkCard = (d, collapsible) => {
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
        question: d.question, context: d.context, glyphRing: lk.ring, glyphFill: lk.fill, glyphGlow: lk.glow, gStyle: lk.bstyle,
        openFrom: () => this.openPanel({ kind: 'member', id: d.from }),
        hasRefs: d.refs.filter(r => this.WALLS[r]).length > 0, refs: d.refs.filter(r => this.WALLS[r]).map(r => ({ key: r, label: this.WALLS[r].from + ' \u2192 ' + (this.WALLS[r].to === 'owner' ? 'you' : this.WALLS[r].to), go: () => this.openPanel({ kind: 'wall', id: r }) })),
        recLine: (recText || d.rec.why ? 'suggested: ' + (recText ? recText + (d.rec.why ? ' \u2014 ' : '') : '') + (d.rec.why || '').replace(/\.$/, '') + '.' : '') + (d.blocked.length ? (recText || d.rec.why ? ' ' : '') + 'holding up ' + d.blocked.join(', ') + '.' : ''),
        open: !done, done: !!done, doneLine: 'recorded \u2014 ' + (done || ''), canWake: !!done && fm.status === 'idle',
        wake: () => this.waterMember(d.from, 'Read the owner’s answer in your inbox and continue.'),
        isList: d.input === 'single' || d.input === 'multi', isPair: d.input === 'yesno' || d.input === 'approve', isRank: d.input === 'rank',
        hasText: d.input === 'text' || (d.input === 'approve' && a.sel[0] === 'changes'),
        text: a.text, onText: (e) => this.setAns(d.id, { text: e.target.value }),
        textPh: d.input === 'text' ? 'your answer' : 'what should change?',
        options, ranked, decide: () => this.decide(d), decideO: ok ? 1 : 0.35, decideCursor: ok ? 'pointer' : 'default',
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
        groups = rows.length ? [{ key: 'g', rows: rows.sort((a, b) => a.from.localeCompare(b.from)).map(d => ({ key: d.id, from: d.from, question: d.question, age: this.ago(d.mins), go: () => this.setState(s => ({ expanded: { ...s.expanded, [d.id]: true } })) })) }] : [];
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

    const listRow = (m, indent) => { const lk = this.look(m), pc = this.pendingFor(m.name); return { key: m.name, name: m.name, binder: m.binder, indent, ring: lk.ring, fill: lk.fill, glow: lk.glow, bstyle: lk.bstyle, pressure: m.pressure.length > 0, badge: pc > 0, badgeN: pc, go: () => this.openPanel({ kind: 'member', id: m.name }) }; };
    const memberGroups = !members.length ? [] : [{ key: 'g-root', label: R, rows: [listRow(this.member(R), 2)] }].concat(
      members.filter(m => m.parent === R).map(p => ({ key: 'g-' + p.name, label: p.name, rows: [listRow(p, 2)].concat(...members.filter(k => k.parent === p.name).map(k => [listRow(k, 22)].concat(members.filter(g => g.parent === k.name).map(g => listRow(g, 42))))) })));

    // panel
    const panel = S.panel;
    let mem = {}, wall = {};
    if (panel && panel.kind === 'member' && (this.member(panel.id) || this.MEMBERS[0])) {
      const m = this.member(panel.id) || this.MEMBERS[0], lk = this.look(m), c = S.compose;
      // messages as a feed: newest first, sender -> receiver, one plain line, time ago; tap to expand
      const who = (x) => x === 'owner' ? 'you' : x;
      let feed = Object.keys(this.WALLS).filter(k => this.WALLS[k].from === m.name || this.WALLS[k].to === m.name).map(k => {
        const w = this.WALLS[k], bad = w.rawStatus === 'FAILED' || w.rawStatus === 'ESCALATED';
        const toYou = w.to === 'owner' && w.rawStatus === 'PENDING', waiting = toYou && w.rawType === 'OWNER_ADJUDICATION', fyi = toYou && !waiting;
        const line = w.rawType === 'SEED' ? who(w.from) + ' set up ' + who(w.to) + ' and gave it its first job' : w.text;
        return { key: k, mins: w.mins, at: w.at, who: who(w.from) + ' → ' + who(w.to), kind: w.kindWord, line, ago: agoWords(w.mins),
          flag: bad ? w.status : waiting ? 'waiting on you' : fyi ? 'for your information' : '', flagInk: bad ? 'var(--red)' : waiting ? 'var(--gold)' : 'var(--mute)', hasFlag: bad || waiting || fyi,
          details: [['status', w.status]].concat(w.payload).filter(([a, b]) => b).map(([a, b], i) => ({ key: 'd' + i, k: a, v: b })), canOpenFull: true,
          openFull: () => this.openPanel({ kind: 'wall', id: k }) };
      });
      if (m.last) {
        const L = m.last;
        feed.push({ key: 'session-' + (L.endedAt || L.startedAt), mins: L.mins, at: Date.parse(L.endedAt || L.startedAt || '') || 0, who: m.name, kind: 'session', ago: agoWords(L.mins),
          line: (L.task ? 'asked: “' + L.task.slice(0, 140) + '” · ' : '') + (L.ok ? 'finished' + (L.detail ? ': ' + L.detail : '') : 'session failed: ' + L.text + (L.next ? ' — ' + L.next : '')),
          flag: L.ok ? '' : 'failed', flagInk: 'var(--red)', hasFlag: !L.ok,
          details: [['asked', L.task], ['when', L.head], ['what to do', L.next], [m.pipe === 'claude' ? 'Claude said' : 'the agent said', L.detail]].filter(([a, b]) => b).map(([a, b], i) => ({ key: 's' + i, k: a, v: b })),
          canOpenFull: false, openFull: () => {} });
      }
      if (m.status === 'working' && !m.starting && m.liveTask) {
        const n = minsSince(m.sessionStartedAt);
        feed.push({ key: 'live-' + m.sessionStartedAt, mins: n, at: Date.parse(m.sessionStartedAt || '') || Date.now(), who: m.name, kind: 'session', ago: agoWords(n),
          line: 'working on: “' + m.liveTask.slice(0, 160) + '”', flag: 'working now', flagInk: 'var(--blue)', hasFlag: true,
          details: [['asked', m.liveTask], ['started', agoWords(n)]].map(([a, b], i) => ({ key: 'l' + i, k: a, v: b })), canOpenFull: false, openFull: () => {} });
      }
      feed.sort((a, b) => (b.at || 0) - (a.at || 0) || a.mins - b.mins);
      const feedTotal = feed.length;
      if (!S.feedAll) feed = feed.slice(0, 8);
      feed = feed.map(f => { const open = !!S.feedOpen[f.key]; return { ...f, open, clamp: open ? 'unset' : 2, rot: open ? 90 : 0, bg: open ? 'var(--sel)' : 'transparent',
        toggle: () => this.setState(s => ({ feedOpen: { ...s.feedOpen, [f.key]: !s.feedOpen[f.key] } })) }; });
      const blocked = this.connBlocked(m), L = m.last;
      const cfg = { water: ['start a work session \u2014 what should it work on?', 'a task in plain words', 'water'], message: ['a message to ' + m.name, 'write it here', 'send'], urgent: ['urgent \u2014 interrupts what it\u2019s doing', 'what needs attention now?', 'send urgent'] }[c] || ['', '', ''];
      mem = { name: m.name, status: m.starting ? 'starting' : m.status, statusInk: m.status === 'working' ? 'var(--blue)' : 'var(--mute)', ring: lk.ring, fill: lk.fill, glow: lk.glow, bstyle: lk.bstyle,
        pressure: m.pressure.length > 0, pressureText: m.pressure.join(' \u00b7 '),
        parentLine: m.parent ? 'part of ' + m.parent : 'the top swarm of ' + D.me.orgName, sessionLine: m.session, binder: m.binder, focus: m.focus,
        // 'now' only when there is something: a live (or starting) session, or a focus / next steps from its handoff
        nowShow: m.status === 'working' || m.focus !== '—' || m.next.length > 0, nowWorking: m.status === 'working', hasFocus: m.focus !== '—',
        next: m.next.map((t, i) => ({ key: 'n' + i, t })), feed, noWalls: feedTotal === 0, feedMore: !S.feedAll && feedTotal > 8, feedMoreWord: 'show ' + (feedTotal - 8) + ' more',
        feedMoreGo: () => this.setState({ feedAll: true }),
        outputs: m.outputs.map((f, i) => ({ key: 'o' + i, f, go: () => window.open(seedApi.rawArtifactUrl(m.name, f), '_blank', 'noopener') })), log: m.log,
        lastShow: !!L || m.outputs.length > 0, lastTitle: L ? 'last session' : 'files', lastHeadShow: !!L,
        againShow: !!(L && !L.ok && L.kind !== 'no_credential' && m.status !== 'working'), againGo: () => this.setState({ compose: 'water', composeText: L && L.task ? L.task : '' }),
        hasLast: !!L, lastHead: L ? L.head : 'not watered yet', lastText: L ? (L.ok ? (L.detail || 'the session finished') : L.text) : '', lastNext: L && !L.ok ? L.next : '',
        hasLastNext: !!(L && !L.ok && L.next), lastInk: L ? (L.ok ? 'var(--ink2)' : 'var(--red)') : 'var(--mute)', lastFailed: !!(L && !L.ok),
        lastCred: !!(L && L.kind === 'no_credential'), connectGo: () => this.setState({ connOpen: true, settingsOpen: false, liveOpen: false }),
        showLog: !!m.log && m.log !== '…' && !(L && !L.ok && L.detail && m.log.indexOf(L.detail.replace(/\.\.\.$/, '').slice(0, 30)) >= 0) && !(L && L.ok && L.detail && m.log.indexOf(L.detail.replace(/\.\.\.$/, '').slice(0, 30)) >= 0),
        waterBlocked: c === 'water' && blocked, blockedLine: this.agentWord(m) + ' isn’t connected yet, so ' + m.name + ' can’t start a session. connect it first; it takes a minute.',
        composing: !!c && c !== 'stop' && !(c === 'water' && blocked), stopping: c === 'stop', notStopping: c !== 'stop' && m.status === 'working', hasNext: m.next.length > 0, hasOutputs: m.outputs.length > 0,
        tiles: [['water', 'water', 'M8 2.5c2.2 3 3.6 5 3.6 6.9a3.6 3.6 0 0 1-7.2 0C4.4 7.5 5.8 5.5 8 2.5z'], ['message', 'message', 'M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z'], ['urgent', 'urgent', 'M9 1.8 3.8 9h4.1l-.9 5.2L12.2 7H8.1z'], ['wind', 'wind down', 'M12.8 10.2A5.2 5.2 0 0 1 5.8 3.2a5.2 5.2 0 1 0 7 7z']].map(([k, label, d]) => { const on = c === k || (k === 'wind' && false); return { key: k, label, d, tip: { water: 'start a work session: give it a task and it works on it now', message: 'leave a message it reads when it next works', urgent: 'interrupt what it is doing right now', wind: 'ask it to finish its current step and stop' }[k], bg: on ? 'var(--sel)' : 'var(--card)', border: on ? 'var(--hair)' : 'transparent', ink: on ? 'var(--ink)' : 'var(--ink2)', go: k === 'wind' ? () => this.windDown(m) : () => this.setState({ compose: c === k ? null : k, composeText: '' }) }; }), composeLabel: cfg[0], composePh: cfg[1], composeWord: cfg[2], composeText: S.composeText,
        composeInput: (e) => this.setState({ composeText: e.target.value }),
        composeCancel: () => this.setState({ compose: null, composeText: '' }),
        composeSend: () => this.composeSend(m, c, S.composeText),
        stopConfirm: () => this.stopMember(m),
        waterGo: () => this.setState({ compose: 'water', composeText: '' }), messageGo: () => this.setState({ compose: 'message', composeText: '' }),
        urgentGo: () => this.setState({ compose: 'urgent', composeText: '' }),
        windGo: () => this.windDown(m),
        stopGo: () => this.setState({ compose: 'stop' }) };
    }
    if (panel && panel.kind === 'wall') {
      const w = this.WALLS[panel.id] || { from: '\u2014', to: '\u2014', type: '', status: 'not found', mins: 0, text: 'this message is no longer there.', payload: [], files: [], history: [] };
      wall = { from: w.from, to: w.to === 'owner' ? 'you' : w.to, type: w.type, status: w.status, statusInk: w.status === 'failed' ? 'var(--red)' : w.status === 'waiting on you' ? 'var(--gold)' : 'var(--mute)', time: this.ago(w.mins) + ' ago', text: w.text,
        payload: w.payload.map(([k, v], i) => ({ key: 'k' + i, k, v })), hasFiles: w.files.length > 0, files: w.files.map((f, i) => {
          const a = this.ARTIFACTS.find(x => x.path === f || f.endsWith('/' + x.path) || x.path.endsWith('/' + f));
          return { key: 'f' + i, f, can: !!a, cannot: !a, go: a ? () => window.open(seedApi.rawArtifactUrl(a.by, a.path), '_blank', 'noopener') : () => {} }; }),
        history: w.history.map(([what, when], i, arr) => ({ key: 'h' + i, what, when, dot: what.includes('fail') ? 'var(--red)' : what.includes('you') ? 'var(--gold)' : 'var(--ink2)', lineO: i === arr.length - 1 ? 0 : 1 })),
        fromGo: () => this.member(w.from) && this.openPanel({ kind: 'member', id: w.from }), toGo: () => this.member(w.to) && this.openPanel({ kind: 'member', id: w.to }) };
    }
    const panelStyle = narrow
      ? { position: 'absolute', left: 0, right: 0, bottom: 0, height: '82%', zIndex: 14, display: 'flex', flexDirection: 'column', background: 'var(--glassHi)', backdropFilter: 'blur(18px)', borderRadius: '20px 20px 0 0', boxShadow: '0 -14px 40px var(--shade)', animation: 'fadein 0.3s ease' }
      : { position: 'absolute', right: '14px', top: '66px', bottom: '96px', width: panelW + 'px', zIndex: 9, display: 'flex', flexDirection: 'column', background: 'var(--glass)', backdropFilter: 'blur(18px)', borderRadius: '18px', boxShadow: '0 20px 60px var(--shade)', animation: 'fadein 0.3s ease' };

    const chat = S.chat.map((m, i) => {
      if (m.you) return { key: 'c' + i, you: true, bot: false, text: m.text };
      const card = m.card, heavy = card && card.tier === 'heavy', st = m.state;
      return { key: 'c' + i, you: false, bot: true, text: m.text,
        hasChips: (m.chips || []).length > 0,
        chips: (m.chips || []).map(([k, id, label], j) => ({ key: 'ch' + j, label, shape: k === 'wall' ? '1px' : '50%', go: () => { if (k === 'member') this.setState({ view: 'lattice' }); this.openPanel({ kind: k === 'member' ? 'member' : 'wall', id }); } })),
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
      voidClick: () => { if (S.connOpen) this.setState({ connOpen: false }); else if (S.liveOpen) this.setState({ liveOpen: false }); else if (S.settingsOpen) this.setState({ settingsOpen: false }); else if (S.conOpen) this.setState({ conOpen: false }); else if (S.panel && !narrow) this.setState({ panel: null }); },
      goBoard: () => this.setState({ view: 'board', settingsOpen: false, liveOpen: false, connOpen: false, panel: null, compose: null }),
      goArt: () => this.setState({ view: 'artifacts', settingsOpen: false, liveOpen: false, connOpen: false, panel: null, compose: null }),
      artTabBg: isArt ? 'var(--sel)' : 'transparent', artTabInk: isArt ? 'var(--ink)' : 'var(--mute)',
      hasNewArt: newArtCount > 0, newArtCount, showArt: isArt, artGroups, artEmpty: artGroups.length === 0,
      artSub: newArtCount ? newArtCount + ' new since you last looked' : 'everything the swarm has made',
      artAllGo: () => this.setState({ artNewOnly: false }), artNewGo: () => this.setState({ artNewOnly: true }),
      artAllBg: !S.artNewOnly ? 'var(--sel)' : 'transparent', artNewBg: S.artNewOnly ? 'var(--sel)' : 'transparent',
      artSeenAll: () => { this.setState({ artSeen: Object.fromEntries(this.ARTIFACTS.map(a => [a.id, true])) }); seedApi.post('/artifacts/seen', { all: true }).then(() => { this.toast('all marked seen'); this.store.refresh(); }).catch(e => this.toast('not saved: ' + e.message, 'var(--red)')); },
      ownerInitial: (S.orgName || D.me.orgName || '?').charAt(0).toUpperCase(), ownerEmail: D.me.identity === 'owner' ? 'signed in as the owner' : D.me.identity + ' · owner', setRot: S.settingsOpen ? 90 : 0,
      acctStats: [{ key: 's1', k: 'swarms', v: String(members.filter(m => m.status !== 'dormant').length) }, { key: 's2', k: 'spent this month', v: D.me.spendMonth }, { key: 's3', k: 'since', v: D.me.since }], accessKey: D.me.accessKey,
      renameGo: () => this.setState({ renaming: true, renameText: D.me.orgName }), renaming: S.renaming, notRenaming: !S.renaming, renameText: S.renameText,
      renameInput: (e) => this.setState({ renameText: e.target.value }), renameCancel: () => this.setState({ renaming: false }),
      renameKey: (e) => { if (e.key === 'Enter') this.renameSave(); if (e.key === 'Escape') this.setState({ renaming: false }); }, renameSave: () => this.renameSave(),
      replaceKeyGo: () => this.setState(s => ({ keyHelp: !s.keyHelp })), keyHelp: S.keyHelp, keyHelpWord: S.keyHelp ? 'hide' : 'how to replace',
      signOut: () => seedApi.logout().then(() => location.reload()), connWord: D.me.connWord + (S.live ? '' : ' \u00b7 offline'), connDot: S.live ? 'var(--ink2)' : 'var(--red)', goLattice: () => this.setState({ view: 'lattice', hover: null, settingsOpen: false }),
      mapWord: 'swarms',
      // Claude not connected: a persistent pill in the top bar with the two ways to connect
      connShow: !!(D.loaded && D.conn && D.conn.agents && D.conn.agents.claude && D.conn.agents.claude.connected === false),
      connPillWord: narrow ? 'Claude not connected' : 'Claude isn’t connected, so your swarms can’t work yet', connPillTop: narrow ? 62 : 66,
      connPillLeft: narrow ? '18px' : '50%', connPillX: narrow ? '0' : '-50%', connDropTop: narrow ? 108 : 112,
      connToggle: (e) => { if (e) e.stopPropagation(); this.setState(s => ({ connOpen: !s.connOpen, settingsOpen: false, liveOpen: false })); }, connOpen: S.connOpen && !!(D.conn && D.conn.agents),
      connInstalled: !!(D.conn && D.conn.agents && D.conn.agents.claude && D.conn.agents.claude.installed !== false),
      connNotInstalled: !!(D.conn && D.conn.agents && D.conn.agents.claude && D.conn.agents.claude.installed === false),
      connUser: (D.conn && D.conn.user) || 'the user that runs the console', connEnv: (D.conn && D.conn.env_file) || '.env in your swarms’ folder',
      connLoginCmd: 'sudo -u ' + ((D.conn && D.conn.user) || 'USER') + ' -H claude auth login',
      connKeyLine: 'ANTHROPIC_API_KEY=sk-ant-…',
      connCheck: () => this.checkConn(), connClose: () => this.setState({ connOpen: false }),
      listTop: 100,   // mobile: below both top rows (tabs; then the connect pill and the working count)
      // narrow screens: the reference's top bar is wider than 390 px and the status pill covered 'decisions' (LB-M-12)
      tabPadX: narrow ? 7 : 12, tabLs: narrow ? 0.03 : 0.06, livePillTop: narrow ? 62 : 16, liveDropTop: narrow ? 108 : 62,
      mapTabBg: !isBoard && !isArt && view !== 'sheet' ? 'var(--sel)' : 'transparent', mapTabInk: !isBoard && !isArt && view !== 'sheet' ? 'var(--ink)' : 'var(--mute)',
      boardTabBg: isBoard ? 'var(--sel)' : 'transparent', boardTabInk: isBoard ? 'var(--ink)' : 'var(--mute)',
      hasPending: pending > 0, pendingCount: pending, liveCount: D.loaded ? members.filter(m => m.status === 'working').length : '\u2026', connTitle: S.live ? 'live: changes in your swarms show here as they happen' : 'the live connection dropped; reconnecting',
      toggleSettings: () => this.setState(s => ({ settingsOpen: !s.settingsOpen, liveOpen: false, connOpen: false, renaming: false })),
      toggleLive: () => this.setState(s => ({ liveOpen: !s.liveOpen, settingsOpen: false, connOpen: false })), liveOpen: S.liveOpen, liveBg: S.liveOpen ? 'var(--sel)' : 'transparent', liveRot: S.liveOpen ? 90 : 0,
      memberCount: members.filter(m => m.status !== 'dormant').length,
      liveRows: members.filter(m => m.status === 'working').map(m => { const usual = m.usualSessionMin || 40; const mins = Math.max(1, Math.round((Date.now() - Date.parse(m.sessionStartedAt || new Date().toISOString())) / 60000)); const over = mins > usual * 1.5; return { key: m.name, name: m.name, parent: m.parent ? 'in ' + m.parent : 'top swarm', focus: m.starting ? 'starting a session…' : m.liveTask ? 'working on: ' + m.liveTask.slice(0, 120) : m.focus !== '—' ? m.focus : 'working (no task recorded)', dur: mins < 60 ? mins + ' min' : Math.round(mins / 60) + ' h', durInk: over ? 'var(--red)' : 'var(--mute)', pct: Math.min(100, Math.round(mins / usual * 100)), barCol: over ? 'var(--red)' : 'var(--blue)', go: () => { this.setState({ liveOpen: false }); this.openPanel({ kind: 'member', id: m.name }); } }; }),
      liveNone: members.filter(m => m.status === 'working').length === 0,
      hasIdleLine: true, idleLine: members.filter(m => m.status === 'idle').length + ' resting \u00b7 ' + members.filter(m => m.status === 'dormant').length + ' dormant \u00b7 bar shows time against its usual session', settingsOpen: S.settingsOpen, setBg: S.settingsOpen ? 'var(--sel)' : 'transparent',

      showMap: !narrow, showList: narrow && view === 'lattice',
      veilO: isBoard || isArt || view === 'sheet' ? 1 : 0, showBoard: isBoard, showSheet: view === 'sheet', boardPadTop: (D.conn && D.conn.agents && D.conn.agents.claude && D.conn.agents.claude.connected === false) ? (narrow ? 112 : 124) : (narrow ? 78 : 92),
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
      panelKind: panel ? (panel.kind === 'member' ? 'swarm' : 'message') : '', panelBack: !!(panel && panel.back), panelBackGo: () => this.setState(s => ({ panel: s.panel.back, compose: null })),
      isMember: !!panel && panel.kind === 'member', isWall: !!panel && panel.kind === 'wall', mem, wall,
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
      toastTop: (narrow || (D.loaded && D.conn && D.conn.agents && D.conn.agents.claude && D.conn.agents.claude.connected === false)) ? 112 : 70,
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
        h('div', { style: { fontSize: '14px', lineHeight: 1.6, color: 'var(--ink2)' } }, 'paste the owner token you were given. it is sent once and kept only as a session cookie on this browser.'),
        h('input', { type: 'password', autocomplete: 'current-password', 'aria-label': 'owner token', placeholder: 'sdl_o_…', value: S.token, onInput: (e) => this.setState({ token: e.target.value }),
          style: { padding: '12px 14px', border: '1px solid var(--hair)', borderRadius: '12px', background: 'transparent', color: 'var(--ink)', fontFamily: mono, fontSize: '12px', outline: 'none' } }),
        S.err ? h('div', { role: 'alert', style: { fontSize: '12.5px', color: 'var(--red)' } }, S.err) : null,
        h('div', { style: { display: 'flex', alignItems: 'center', gap: '12px' } },
          h('button', { type: 'submit', disabled: S.busy, style: { padding: '9px 20px', border: '1px solid var(--goldLine)', borderRadius: '20px', background: 'var(--goldFill)', color: 'var(--gold)', fontFamily: mono, fontSize: '10.5px', letterSpacing: '0.06em', whiteSpace: 'nowrap', flexShrink: 0, cursor: 'pointer', opacity: S.busy || !S.token.trim() ? 0.35 : 1 } }, S.busy ? 'signing in…' : 'sign in'),
          h('span', { style: { fontFamily: mono, fontSize: '9.5px', lineHeight: 1.5, color: 'var(--mute)' } }, 'lost it? organism serve token create'))));
  }
}

// ------------------------------------------------------------------ boot
(async function boot() {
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
  if (s) start();
  else render(h(SignIn, { theme, done: start }), el);
})();
