/* md.js: a small, safe markdown renderer for text the swarms write (session summaries, messages, decisions,
 * concierge answers). Members' text is untrusted input, so:
 *   - it is parsed into a plain tree of known node types and rendered with Preact's h(): text is always a text
 *     node, never HTML; no innerHTML, no raw HTML pass-through (a <script> in the text shows as the characters);
 *   - links are kept only for http:, https: and mailto: targets and open in a new tab with rel="noopener noreferrer
 *     nofollow"; anything else (javascript:, data:, vbscript:, relative paths) renders as plain text;
 *   - no images, no attributes from the text, no style from the text.
 * Supported: # headings, paragraphs, line breaks, - / * / 1. lists (one nesting level by indent), > quotes,
 * ``` code blocks, `inline code`, **bold**, *italic*, [text](url), bare https:// links, --- rules.
 * toTree(md) -> nodes; render(h, nodes) -> vnodes; plain(md) -> one line of text without markers (for previews).
 * Works in the browser (window.seedMd) and in node (module.exports) so the tests can run it directly. */
(function (root) {
  'use strict';
  var MAX = 40000;                                   // longer text is cut: a render must stay cheap

  function safeHref(u) {
    u = String(u || '').trim();
    if (!/^(https?:\/\/|mailto:)/i.test(u)) return null;
    if (/[\s<>"'`\u0000-\u001f]/.test(u)) return null;
    return u;
  }

  // ---- inline: `code`, **bold**, *em*, [text](url), bare urls; everything else is text. Underscores are
  // always literal: swarms write snake_case names and __paths__ far more often than _italics_
  function inline(s, depth) {
    var out = [], i = 0, buf = '';
    depth = depth || 0;
    function flush() { if (buf) { out.push({ t: 'text', v: buf }); buf = ''; } }
    while (i < s.length) {
      var c = s[i], rest = s.slice(i), m;
      if (c === '\\' && i + 1 < s.length && /[\\`*_\[\]()#>\-!]/.test(s[i + 1])) { buf += s[i + 1]; i += 2; continue; }
      if (c === '`' && (m = rest.match(/^(`+)([\s\S]*?[^`])\1(?!`)/))) { flush(); out.push({ t: 'code', v: m[2].replace(/^ (.*) $/, '$1') }); i += m[0].length; continue; }
      if (depth < 4 && (m = rest.match(/^\*\*(?=\S)([\s\S]*?\S)\*\*/))) {
        flush(); out.push({ t: 'strong', c: inline(m[1], depth + 1) }); i += m[0].length; continue;
      }
      if (depth < 4 && (m = rest.match(/^\*(?=[^\s*])([\s\S]*?[^\s*])\*(?!\*)/))) { flush(); out.push({ t: 'em', c: inline(m[1], depth + 1) }); i += m[0].length; continue; }
      if (c === '[' && (m = rest.match(/^\[([^\]\n]{1,300})\]\(([^()\s]{1,2000})\)/))) {
        flush();
        var href = safeHref(m[2]);
        if (href && depth < 4) out.push({ t: 'a', href: href, c: inline(m[1], depth + 1) });
        else out.push({ t: 'text', v: m[1] + (href ? '' : ' (' + m[2] + ')') });
        i += m[0].length; continue;
      }
      if ((c === 'h' || c === 'H') && !/[A-Za-z0-9]/.test(s[i - 1] || '') && (m = rest.match(/^https?:\/\/[^\s<>"'`]+/i))) {
        var url = m[0].replace(/[.,;:!?)\]]+$/, '');
        flush(); out.push(safeHref(url) ? { t: 'a', href: url, c: [{ t: 'text', v: url }] } : { t: 'text', v: url }); i += url.length; continue;
      }
      buf += c; i += 1;
    }
    flush();
    return out;
  }

  // ---- blocks
  var LIST = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;
  function toTree(md) {
    var src = String(md == null ? '' : md);
    if (src.length > MAX) src = src.slice(0, MAX) + '…';
    var lines = src.replace(/\r\n?/g, '\n').split('\n'), out = [], i = 0, para = [];
    function endPara() {
      if (!para.length) return;
      var kids = [];
      para.forEach(function (l, j) { if (j) kids.push({ t: 'br' }); kids.push.apply(kids, inline(l.trim())); });
      out.push({ t: 'p', c: kids }); para = [];
    }
    while (i < lines.length) {
      var l = lines[i], m;
      if (/^\s*```/.test(l)) {
        endPara();
        var code = []; i += 1;
        while (i < lines.length && !/^\s*```/.test(lines[i])) { code.push(lines[i]); i += 1; }
        i += 1; out.push({ t: 'pre', v: code.join('\n') }); continue;
      }
      if (!l.trim()) { endPara(); i += 1; continue; }
      if ((m = l.match(/^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/))) { endPara(); out.push({ t: 'h', level: Math.min(m[1].length, 4), c: inline(m[2]) }); i += 1; continue; }
      if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(l)) { endPara(); out.push({ t: 'hr' }); i += 1; continue; }
      if (/^\s{0,3}>/.test(l)) {
        endPara();
        var q = [];
        while (i < lines.length && /^\s{0,3}>/.test(lines[i])) { q.push(lines[i].replace(/^\s{0,3}>\s?/, '')); i += 1; }
        out.push({ t: 'quote', c: toTree(q.join('\n')) }); continue;
      }
      if (LIST.test(l)) {
        endPara();
        var ordered = /\d/.test(l.match(LIST)[2]), base = l.match(LIST)[1].length, items = [], cur = null;
        while (i < lines.length) {
          var x = lines[i], lm = x.match(LIST);
          if (lm && lm[1].length <= base + 1 && /\d/.test(lm[2]) !== ordered) break;   // - then 1. is a new list
          if (lm && lm[1].length <= base + 1) { cur = { t: 'li', text: [lm[3]], sub: [] }; items.push(cur); i += 1; continue; }
          if (lm && cur) { cur.sub.push(x.replace(/^\s+/, '')); i += 1; continue; }
          if (x.trim() && cur && /^\s+\S/.test(x)) { if (cur.sub.length) cur.sub.push(x.trim()); else cur.text.push(x.trim()); i += 1; continue; }
          break;
        }
        out.push({ t: ordered ? 'ol' : 'ul', c: items.map(function (it) {
          var kids = [];
          it.text.forEach(function (tl, j) { if (j) kids.push({ t: 'br' }); kids.push.apply(kids, inline(tl)); });
          if (it.sub.length) kids.push.apply(kids, toTree(it.sub.join('\n')).filter(function (n) { return n.t === 'ul' || n.t === 'ol' || n.t === 'p'; }));
          return { t: 'li', c: kids };
        }) });
        continue;
      }
      para.push(l); i += 1;
    }
    endPara();
    return out;
  }

  var TAG = { p: 'p', ul: 'ul', ol: 'ol', li: 'li', strong: 'strong', em: 'em', code: 'code', quote: 'blockquote' };
  function render(h, nodes, keyBase) {
    return (nodes || []).map(function (n, i) {
      var k = (keyBase || 'm') + i;
      if (n.t === 'text') return n.v;
      if (n.t === 'br') return h('br', { key: k });
      if (n.t === 'hr') return h('hr', { key: k });
      if (n.t === 'code') return h('code', { key: k }, n.v);
      if (n.t === 'pre') return h('pre', { key: k }, h('code', null, n.v));
      if (n.t === 'h') return h('h' + (n.level + 2 > 6 ? 6 : n.level + 2), { key: k, className: 'md-h md-h' + n.level }, render(h, n.c, k + '-'));
      if (n.t === 'a') return h('a', { key: k, href: n.href, target: '_blank', rel: 'noopener noreferrer nofollow' }, render(h, n.c, k + '-'));
      if (TAG[n.t]) return h(TAG[n.t], { key: k }, render(h, n.c, k + '-'));
      return null;
    });
  }

  /** one line of plain text (markers removed, lists joined with ' · ') for previews and toasts */
  function plain(md, max) {
    var parts = [];
    function walk(nodes) {
      (nodes || []).forEach(function (n) {
        if (n.t === 'text' || n.t === 'code') parts.push(n.v);
        else if (n.t === 'pre') parts.push(' ' + n.v.split('\n')[0] + ' ');
        else if (n.t === 'br') parts.push(' ');
        else if (n.t === 'hr') parts.push(' ');
        else if (n.c) {
          if (n.t === 'ul' || n.t === 'ol') parts.push(' · ');
          walk(n.c);
          if (n.t === 'p' || n.t === 'h' || n.t === 'li' || n.t === 'quote') parts.push(n.t === 'h' ? ': ' : ' · ');
        }
      });
    }
    walk(toTree(md));
    var s = parts.join('').replace(/\s+/g, ' ').replace(/(\s*·\s*)+/g, ' · ').replace(/:\s*·/g, ':').replace(/^[\s·]+|[\s·:]+$/g, '').replace(/:\s*:/g, ':');
    if (max && s.length > max) s = s.slice(0, max).replace(/\s+\S*$/, '') + '…';
    return s;
  }

  var api = { toTree: toTree, render: render, plain: plain, safeHref: safeHref };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.seedMd = api;
})(typeof window !== 'undefined' ? window : this);
