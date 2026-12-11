/* api.js: the console's only way to the organism: the gateway's /api/v1 (same origin), signed in with an
 * HttpOnly session cookie. The token is sent once, at sign-in, and never stored by the page. Every POST carries
 * the session's CSRF value. */
(function () {
  'use strict';
  var csrf = null;

  function ApiError(status, msg) { this.status = status; this.message = msg; }

  async function req(method, path, body) {
    var opt = { method: method, credentials: 'same-origin', headers: {} };
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    if (method !== 'GET' && csrf) opt.headers['X-CSRF-Token'] = csrf;
    var r;
    try { r = await fetch(path, opt); } catch (e) { throw new ApiError(0, 'the gateway is not reachable'); }
    var data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (r.status === 401) { if (window.seedApi.onSignedOut) window.seedApi.onSignedOut(); }
    if (!r.ok && !(r.status === 422 && data)) throw new ApiError(r.status, (data && data.error) || ('HTTP ' + r.status));
    return data;
  }
  function qs(o) {
    var p = Object.keys(o || {}).filter(function (k) { return o[k] !== undefined && o[k] !== null; })
      .map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(o[k]); });
    return p.length ? '?' + p.join('&') : '';
  }

  window.seedApi = {
    ApiError: ApiError,
    onSignedOut: null,
    session: async function () {
      var s = await req('GET', '/api/v1/session');
      csrf = s.csrf;
      return s;
    },
    login: async function (token) {
      var s = await req('POST', '/api/v1/session', { token: token });
      csrf = s.csrf;
      return s;
    },
    logout: async function () { try { await req('POST', '/api/v1/session/logout', {}); } finally { csrf = null; } },
    get: function (path, q) { return req('GET', '/api/v1' + path + qs(q)); },
    post: function (path, body) { return req('POST', '/api/v1' + path, body || {}); },
    /** run a registry verb through the generic route (POST /api/v1/commands/<verb>) */
    call: function (verb, args) { return req('POST', '/api/v1/commands/' + verb, args || {}); },
    rawArtifactUrl: function (member, path) {
      return '/api/v1/members/' + encodeURIComponent(member) + '/artifact/raw' + qs({ path: path });
    },
    /** live events (Server-Sent Events, cookie-authenticated); onEvent(kind, data) */
    stream: function (onEvent, onState) {
      var es = new EventSource('/api/v1/events/stream');
      var kinds = ['wall_written', 'wall_status', 'decision', 'urgent_sent', 'watered', 'water_refused',
        'session_exited', 'stop_requested', 'stopped', 'speciated', 'surprise_filed', 'surprise_triaged',
        'patch_applied', 'patch_rejected', 'member_changed', 'file_changed', 'action_proposed', 'action_confirmed',
        'action_rejected', 'snapshot_changed', 'reset', 'turn_started', 'turn_ended', 'turtle_control'];
      kinds.forEach(function (k) {
        es.addEventListener(k, function (e) { var d = null; try { d = JSON.parse(e.data); } catch (x) { d = null; } onEvent(k, d); });
      });
      es.onmessage = function (e) { onEvent('event', null); };
      es.onopen = function () { if (onState) onState(true); };
      es.onerror = function () { if (onState) onState(false); };
      return es;
    },
  };
})();
