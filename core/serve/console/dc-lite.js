/* dc-lite.js: a small runtime for the console's template (template.html), written for this kit.
 *
 * The console's design reference is an HTML template with {{ }} holes, <sc-for list as> loops and <sc-if value>
 * conditionals, driven by one logic class whose renderVals() returns every value the template shows. This file
 * compiles that template once into Preact elements and re-renders it on every setState, with the same rules the
 * reference's own runtime uses, so the port stays 1:1 with the reference:
 *   - a hole that is the whole attribute passes the raw value (function, object, number); mixed text joins strings;
 *   - an interpolated text value renders inside <span class="sc-interp">;
 *   - whitespace-only text without a space is dropped, other text is kept as written;
 *   - style strings become style objects; style-hover="css" becomes a generated :hover class;
 *   - onChange on inputs fires on every keystroke (as in React);
 *   - sc-for children are keyed by index.
 * Expressions are paths (a.b.c), literals, !x and ==/=== comparisons. Nothing here evaluates code from data.
 */
(function () {
  'use strict';
  var P = window.preact, h = P.h, Fragment = P.Fragment;
  var IDENT = /^[A-Za-z_$][A-Za-z0-9_$]*/, NUM = /^-?\d+(\.\d+)?$/;

  function resolve(vals, src) {
    var e = String(src).trim();
    if (!e) return undefined;
    var eq = e.match(/^(.+?)\s*(===|!==|==|!=)\s*(.+)$/);
    if (eq) {
      var l = resolve(vals, eq[1]), r = resolve(vals, eq[3]);
      return eq[2] === '===' ? l === r : eq[2] === '!==' ? l !== r : eq[2] === '==' ? l == r : l != r; // eslint-disable-line eqeqeq
    }
    if (e[0] === '!') return !resolve(vals, e.slice(1));
    if (e === 'true') return true;
    if (e === 'false') return false;
    if (e === 'null') return null;
    if (e === 'undefined') return undefined;
    if (NUM.test(e)) return Number(e);
    if (e.length >= 2 && (e[0] === '"' || e[0] === "'") && e[e.length - 1] === e[0]) return e.slice(1, -1);
    var m = e.match(IDENT);
    if (!m) return undefined;
    var cur = vals == null ? undefined : vals[m[0]], i = m[0].length;
    while (i < e.length) {
      if (e[i] !== '.') return undefined;
      var k = e.slice(i + 1).match(IDENT) || e.slice(i + 1).match(/^\d+/);
      if (!k) return undefined;
      cur = cur == null ? undefined : cur[k[0]];
      i += 1 + k[0].length;
    }
    return cur;
  }

  function compileAttr(raw) {
    var whole = raw.match(/^\s*\{\{([\s\S]+?)\}\}\s*$/);
    if (whole) return function (v) { return resolve(v, whole[1]); };
    if (raw.indexOf('{{') >= 0) {
      var parts = raw.split(/\{\{([\s\S]+?)\}\}/g);
      return function (v) {
        return parts.map(function (s, i) { if (!(i & 1)) return s; var r = resolve(v, s); return r == null ? '' : r; }).join('');
      };
    }
    return function () { return raw; };
  }

  function camel(s) { return s.replace(/-([a-z])/g, function (_, c) { return c.toUpperCase(); }); }
  function cssToObj(css) {
    var o = {};
    css.split(';').forEach(function (d) {
      var i = d.indexOf(':');
      if (i < 0) return;
      var p = d.slice(0, i).trim();
      o[p.indexOf('--') === 0 ? p : camel(p)] = d.slice(i + 1).trim();
    });
    return o;
  }

  var pseudoSheet = null, pseudoCache = {}, pseudoN = 0;
  function pseudoClass(pseudo, css) {
    var k = pseudo + '|' + css;
    if (pseudoCache[k]) return pseudoCache[k];
    if (!pseudoSheet) { var el = document.createElement('style'); document.head.appendChild(el); pseudoSheet = el.sheet; }
    var cls = 'scp' + (pseudoN++).toString(36);
    pseudoSheet.insertRule('.' + cls + ':' + pseudo + '{' + css + '}', pseudoSheet.cssRules.length);
    pseudoCache[k] = cls;
    return cls;
  }

  // HTML parsing lowercases attribute names; keep the camelCase ones (viewBox, onClick, ...) as the reference does.
  var CAMEL = 'sc-camel-';
  function encode(html) {
    // SVG attributes holding a hole would be parsed (and logged as invalid) before render: park them under a neutral name
    html = html.replace(/(\s)(d|x1|y1|x2|y2|cx|cy|r|points|opacity|stroke-width)="(\{\{[^"]*)"/g, '$1sc-svg-$2="$3"');
    return html.replace(/(\s)([a-z]+[A-Z][A-Za-z0-9]*)(\s*=)/g, function (_, sp, name, eq) {
      return sp + CAMEL + name.replace(/[A-Z]/g, function (c) { return '-' + c.toLowerCase(); }) + eq;
    });
  }

  function walkChildren(node) {
    var out = [];
    node.childNodes.forEach(function (c) { var b = walk(c); if (b) out.push(b); });
    return out;
  }
  function walk(node) {
    if (node.nodeType === 3) return walkText(node);
    if (node.nodeType !== 1) return null;
    var tag = node.localName;
    if (tag === 'sc-for') return walkFor(node);
    if (tag === 'sc-if') return walkIf(node);
    if (tag === 'sc-md') return walkMd(node);
    if (tag === 'sc-def') { defs[node.getAttribute('name')] = walkChildren(node); return null; }
    if (tag === 'sc-use') return walkUse(node);
    return walkElement(node);
  }
  function walkText(node) {
    var txt = node.nodeValue || '';
    if (txt.indexOf('{{') < 0) {
      if (!txt.trim() && txt.indexOf(' ') < 0) return null;
      return function () { return txt; };
    }
    var parts = txt.split(/\{\{([\s\S]+?)\}\}/g);
    return function (vals, key) {
      return h(Fragment, { key: key }, parts.map(function (p, i) {
        if (!(i & 1)) return p;
        var v = resolve(vals, p);
        if (v == null || typeof v === 'boolean') return null;
        return h('span', { key: i, className: 'sc-interp' }, String(v));
      }));
    };
  }
  function walkFor(el) {
    var listGet = compileAttr(el.getAttribute('list') || ''), as = el.getAttribute('as') || 'item', kids = walkChildren(el);
    return function (vals, key) {
      var list = listGet(vals);
      if (!Array.isArray(list)) list = [];
      return h(Fragment, { key: key }, list.map(function (item, i) {
        var sub = Object.assign({}, vals); sub[as] = item; sub.$index = i;
        return h(Fragment, { key: i }, kids.map(function (b, j) { return b(sub, j); }));
      }));
    };
  }
  function walkIf(el) {
    var get = compileAttr(el.getAttribute('value') || ''), kids = walkChildren(el);
    return function (vals, key) {
      return get(vals) ? h(Fragment, { key: key }, kids.map(function (b, j) { return b(vals, j); })) : null;
    };
  }
  /** <sc-md value="{{ text }}" class="..." style="..."> renders member-written markdown through md.js (a parsed tree
   *  rendered with h(): text nodes only, safe links only; never innerHTML). Parsing is cached per string. */
  var mdCache = new Map();
  /** <sc-def name="x">...</sc-def> declares a piece of template once (renders nothing where it stands);
   *  <sc-use name="x"></sc-use> renders it with the current values (e.g. inside an sc-for). */
  var defs = {};
  function walkUse(el) {
    var name = el.getAttribute('name');
    return function (vals, key) {
      var kids = defs[name] || [];
      return h(Fragment, { key: key }, kids.map(function (b, j) { return b(vals, j); }));
    };
  }
  function walkMd(el) {
    var get = compileAttr(el.getAttribute('value') || ''), cls = el.getAttribute('class') || '', st = el.getAttribute('style') || '';
    return function (vals, key) {
      var v = get(vals), txt = v == null ? '' : String(v), tree = mdCache.get(txt);
      if (!tree) { tree = window.seedMd.toTree(txt); if (mdCache.size > 400) mdCache.clear(); mdCache.set(txt, tree); }
      return h('div', { key: key, className: ('sd-md ' + cls).trim(), style: st ? cssToObj(st) : undefined }, window.seedMd.render(h, tree, 'k'));
    };
  }
  var INLINE = 'a abbr b bdi bdo br cite code del dfn em i ins kbd mark q s samp small span strike strong sub sup u var wbr'.split(' ');
  var NOT_INLINE = ':not(' + INLINE.join(',') + ')';
  var NEVER_CONTENT_KEYED = 'script style textarea option title select canvas iframe video audio'.split(' ');
  function contentKey(el) {
    var c = el.cloneNode(true);
    c.querySelectorAll('*').forEach(function (d) { while (d.attributes.length) d.removeAttribute(d.attributes[0].name); });
    var s = c.innerHTML, x = 5381;
    for (var i = 0; i < s.length; i++) x = (x << 5) + x + s.charCodeAt(i) | 0;
    return s.length + '.' + (x >>> 0).toString(36);
  }
  function walkElement(el) {
    var tag = el.localName, getters = [], pseudo = [];
    var isField = tag === 'input' || tag === 'textarea';
    var inlineOnly = el.childNodes.length > 0 && NEVER_CONTENT_KEYED.indexOf(tag) < 0 && el.querySelector(NOT_INLINE) === null;
    var suffix = inlineOnly ? '|' + contentKey(el) : '';
    Array.prototype.slice.call(el.attributes).forEach(function (a) {
      var key = a.name;
      if (key.indexOf(CAMEL) === 0) key = camel(key.slice(CAMEL.length));
      if (key.indexOf('sc-svg-') === 0) key = key.slice(7);
      if (key.indexOf('hint-') === 0) return;
      if (key.indexOf('style-') === 0) { pseudo.push(pseudoClass(key.slice(6), a.value)); return; }
      if (key === 'class') key = 'className';
      else if (key === 'for') key = 'htmlFor';
      else if (/^on[A-Za-z]/.test(key)) {
        key = 'on' + key[2].toUpperCase() + key.slice(3);
        if (key === 'onChange' && isField) key = 'onInput';
      }
      getters.push([key, compileAttr(a.value)]);
    });
    var kids = walkChildren(el);
    return function (vals, key) {
      var props = { key: key + suffix };
      getters.forEach(function (g) {
        var v = g[1](vals);
        if (g[0] === 'style' && typeof v === 'string') v = cssToObj(v);
        if ((g[0] === 'value' || g[0] === 'checked') && v === undefined) v = g[0] === 'checked' ? false : '';
        props[g[0]] = v;
      });
      if (pseudo.length) props.className = [props.className].concat(pseudo).filter(Boolean).join(' ');
      return h(tag, props, kids.map(function (b, j) { return b(vals, j); }));
    };
  }

  function compileTemplate(html) {
    var t = document.createElement('template');
    t.innerHTML = encode(html); // the kit's own template file, served from this origin; never data
    var builders = walkChildren(t.content);
    return function (vals) { return builders.map(function (b, i) { return b(vals || {}, i); }); };
  }

  /** The logic base class: a Preact component whose render() is the compiled template over renderVals(). */
  class DCLogic extends P.Component {
    render() {
      var vals = Object.assign({}, this.props, this.renderVals() || {});
      return h('div', { className: 'sc-host' }, DCLogic.tpl(vals));
    }
  }
  DCLogic.tpl = null;

  window.dcLite = {
    DCLogic: DCLogic,
    compileTemplate: compileTemplate,
    mount: function (Cls, el, props, templateHtml) {
      DCLogic.tpl = compileTemplate(templateHtml);
      P.render(h(Cls, props || {}), el);
    },
    resolve: resolve,
  };
})();
