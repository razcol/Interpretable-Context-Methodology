'use strict';
// next-dev-loop-fast: fresh-only GraphQL plan prefetch for `next dev`.
// Load with NODE_OPTIONS="--require <this file>". Contract: ../references/freshness-contract.md.
//
// Per page request (GET/HEAD, not /_next, /__nextjs, /api or a file), the first GraphQL call
// starts, in parallel, the other GraphQL calls this path made on its previous render. Each
// prefetched response is used at most once and only by the page request that started it; it is
// dropped when that page's response closes. Nothing is cached across page requests. Only plan
// entries recorded with the trigger's origin and header hash are prefetched (see fire()), so the
// trigger's headers never go to another origin or stand in for other headers.
//
// Env: NDLF_PREFETCH (off|0|false = install nothing), NDLF_PREFETCH_LOG (absolute path, JSON Lines).
// Header on the page request: `x-devloop-mode: off` = observe only for that request.
// Request headers (auth, cookies) stay in memory for one page request and are only hashed for
// matching; no header, cookie, query string, request body, response body or URL is ever logged.

const MODE_ENV = String(process.env.NDLF_PREFETCH || 'on').trim().toLowerCase();
const LOG_ENV = process.env.NDLF_PREFETCH_LOG || '';
const MARK = Symbol.for('ndlf.gql-prefetch.v1');
const MAX_PLAN_ENTRIES = 64;
const MAX_PLANS = 256;
const REJECT_REASONS = ['status', 'errors', 'header', 'fetch'];
const DROP_RESPONSE_HEADERS = new Set(['content-encoding', 'content-length', 'transfer-encoding']);

function install() {
  if (MODE_ENV === 'off' || MODE_ENV === '0' || MODE_ENV === 'false') return;
  if (typeof globalThis.fetch !== 'function' || typeof globalThis.Response !== 'function') return;
  if (globalThis.fetch[MARK]) return;

  let AsyncLocalStorage;
  try {
    ({ AsyncLocalStorage } = require('node:async_hooks'));
  } catch {
    return;
  }
  if (typeof AsyncLocalStorage !== 'function') return;

  const fs = require('node:fs');
  const path = require('node:path');
  const http = require('node:http');
  const crypto = require('node:crypto');

  if (http.Server.prototype.emit && http.Server.prototype.emit[MARK]) return;

  const origFetch = globalThis.fetch;
  const origEmit = http.Server.prototype.emit;
  const ResponseCtor = globalThis.Response;
  const als = new AsyncLocalStorage();
  const logPath = LOG_ENV && path.isAbsolute(LOG_ENV) ? LOG_ENV : '';

  const plans = new Map(); // planKey -> [{key, url, body, origin, hh}]  (memory only; hh is a hash, never headers)
  const guards = new Map(); // planKey -> rid holding the "one prefetch set at a time" guard
  let ridSeq = 0;
  let logFd = null;
  let started = false;

  const sha256 = (data) => crypto.createHash('sha256').update(data).digest('hex');

  function writeLine(obj) {
    if (!logPath) return;
    try {
      if (logFd === null) {
        logFd = fs.openSync(logPath, 'a', 0o600);
        try { fs.fchmodSync(logFd, 0o600); } catch { /* not ours to change */ }
      }
      const line = JSON.stringify({ v: 1, ev: obj.ev, ts: new Date().toISOString(), pid: process.pid, ...obj });
      fs.writeSync(logFd, line + '\n');
    } catch {
      /* logging never throws */
    }
  }

  // Long token-like runs in a pathname (for example /reset/<token>) never reach the log.
  const safePath = (p) => String(p).replace(/[A-Za-z0-9+/_=-]{32,}/g, '<redacted>').replace(/[\r\n]/g, '_');

  function normHeaders(h) {
    const pairs = [];
    if (!h) return pairs;
    if (Array.isArray(h)) {
      for (const kv of h) if (kv && kv.length >= 2) pairs.push([String(kv[0]).toLowerCase(), String(kv[1])]);
    } else if (typeof h.forEach === 'function' && typeof h.get === 'function') {
      h.forEach((v, k) => pairs.push([String(k).toLowerCase(), String(v)]));
    } else if (typeof h === 'object') {
      for (const [k, v] of Object.entries(h)) if (v !== undefined) pairs.push([k.toLowerCase(), String(v)]);
    }
    pairs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    return pairs;
  }

  function hasPreviewVar(v, depth) {
    if (!v || typeof v !== 'object' || depth > 4) return false;
    if (Array.isArray(v)) return v.some((x) => hasPreviewVar(x, depth + 1));
    for (const [k, val] of Object.entries(v)) {
      if (/preview|draft/i.test(k) && val) return true;
      if (hasPreviewVar(val, depth + 1)) return true;
    }
    return false;
  }

  // Returns the recordable GraphQL call, or null to pass the call straight through.
  function classify(input, init) {
    let url;
    if (typeof input === 'string') url = input;
    else if (input instanceof URL) url = input.href;
    else return null; // Request objects and anything else pass through
    if (!init || typeof init !== 'object') return null;
    if (String(init.method || 'GET').toUpperCase() !== 'POST') return null;
    if (typeof init.body !== 'string') return null;
    let u;
    try { u = new URL(url); } catch { return null; }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
    if (!u.pathname.endsWith('/graphql')) return null;
    let parsed;
    try { parsed = JSON.parse(init.body); } catch { return null; }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
    const q = parsed.query;
    if (typeof q !== 'string') return null;
    if (/\bmutation\b/.test(q) || /\bsubscription\b/.test(q) || q.includes('asPreview')) return null;
    if (hasPreviewVar(parsed.variables, 0)) return null;
    const m = q.match(/\bquery\s+([_A-Za-z][_0-9A-Za-z]*)/);
    const body = init.body;
    const key = url + '\n' + body;
    const headers = normHeaders(init.headers);
    return {
      url,
      body,
      key,
      origin: u.origin, // scheme + host + port
      op: m ? m[1] : '',
      qk: sha256(key).slice(0, 16),
      hh: sha256(JSON.stringify(headers)),
      headers,
    };
  }

  function pageMode(req, u) {
    const cookie = String(req.headers.cookie || '');
    const names = cookie.split(';').map((c) => c.split('=')[0].trim());
    if (names.includes('__prerender_bypass') || names.includes('__next_preview_data')) return 'preview';
    for (const name of u.searchParams.keys()) if (/preview|draft/i.test(name)) return 'preview';
    if (req.headers.rsc !== undefined || req.headers['next-router-prefetch'] !== undefined) return 'rsc';
    if (u.searchParams.has('_rsc')) return 'rsc';
    if (String(req.headers['x-devloop-mode'] || '').trim().toLowerCase() === 'off') return 'off';
    return 'on';
  }

  function makeContext(req, res) {
    const method = String(req.method || '').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD') return null;
    if (typeof req.url !== 'string') return null;
    const u = new URL(req.url, 'http://localhost');
    const p = u.pathname;
    if (p === '/_next' || p.startsWith('/_next/') || p.startsWith('/__nextjs') || p === '/api' || p.startsWith('/api/')) return null;
    const last = p.slice(p.lastIndexOf('/') + 1);
    if (/\.[a-z0-9]{1,8}$/i.test(last)) return null;
    const hadQuery = u.search !== '';
    const mode = pageMode(req, u);
    u.searchParams.delete('_rsc');
    const qs = u.searchParams.toString();
    const planKey = p + (qs ? '?' + qs : '');
    const plan = mode === 'on' ? plans.get(planKey) || null : null;
    return {
      rid: ++ridSeq,
      path: safePath(p),
      planKey,
      mode,
      q: hadQuery,
      t0: Date.now(),
      res,
      closed: false,
      calls: [], // recorded calls of this page: {key, url, body, origin, hh}
      planned: plan ? plan.length : 0,
      plan,
      fired: 0,
      guarded: false,
      holdsGuard: false,
      pre: new Map(), // key -> {hh, promise}; this page only, single use
      triggerSeen: false,
      triggerInit: null, // trigger's init minus body/signal/headers; dropped on close
      triggerHeaders: null, // trigger's header pairs; dropped on close
      ac: null,
      hits: 0,
      misses: 0,
      rejBy: { status: 0, errors: 0, header: 0, fetch: 0 },
      firstPrefetchMs: null,
    };
  }

  function closeContext(ctx) {
    if (ctx.closed) return;
    ctx.closed = true;
    const unused = ctx.pre.size;
    try { if (ctx.ac) ctx.ac.abort(); } catch { /* ignore */ }
    ctx.pre.clear();
    if (ctx.holdsGuard && guards.get(ctx.planKey) === ctx.rid) guards.delete(ctx.planKey);
    ctx.holdsGuard = false;
    ctx.triggerInit = null;
    ctx.triggerHeaders = null;
    const status = ctx.res.statusCode;
    if (ctx.mode === 'on' && status < 400 && ctx.calls.length > 0) {
      const seen = new Set();
      const entries = [];
      for (const c of ctx.calls) {
        if (seen.has(c.key)) continue;
        seen.add(c.key);
        entries.push({ key: c.key, url: c.url, body: c.body, origin: c.origin, hh: c.hh });
        if (entries.length >= MAX_PLAN_ENTRIES) break;
      }
      plans.delete(ctx.planKey);
      plans.set(ctx.planKey, entries);
      while (plans.size > MAX_PLANS) plans.delete(plans.keys().next().value);
    }
    let rejected = 0;
    for (const r of REJECT_REASONS) rejected += ctx.rejBy[r];
    writeLine({
      ev: 'page',
      rid: ctx.rid,
      path: ctx.path,
      mode: ctx.mode,
      q: ctx.q,
      status,
      ms: Date.now() - ctx.t0,
      calls: ctx.calls.length,
      planned: ctx.planned,
      fired: ctx.fired,
      guarded: ctx.guarded,
      hits: ctx.hits,
      misses: ctx.misses,
      rejected,
      rejBy: { ...ctx.rejBy },
      unused,
      firstPrefetchMs: ctx.firstPrefetchMs,
    });
    ctx.calls = [];
    ctx.plan = null;
    ctx.res = { statusCode: status };
  }

  // Starts one prefetch; the promise never rejects.
  function startPrefetch(ctx, entry) {
    const { url, body } = entry;
    const headers = ctx.triggerHeaders.filter(([k]) => k !== 'content-length');
    const opts = { ...ctx.triggerInit, method: 'POST', headers, body, signal: ctx.ac.signal };
    return (async () => {
      try {
        const r = await origFetch(url, opts);
        const bytes = Buffer.from(await r.arrayBuffer());
        return { threw: false, status: r.status, statusText: r.statusText, headers: [...r.headers], bytes };
      } catch {
        return { threw: true };
      }
    })();
  }

  function fire(ctx, call) {
    const held = guards.get(ctx.planKey);
    if (held !== undefined && held !== ctx.rid) {
      ctx.guarded = true;
      return;
    }
    guards.set(ctx.planKey, ctx.rid);
    ctx.holdsGuard = true;
    const { body: _b, signal: _s, headers: _h, ...rest } = call.init || {};
    ctx.triggerInit = rest;
    ctx.triggerHeaders = call.headers;
    ctx.ac = new AbortController();
    for (const entry of ctx.plan) {
      if (entry.key === call.key || ctx.pre.has(entry.key)) continue;
      // The trigger's headers go only to entries recorded with the same origin and the same header
      // hash. Any other entry is not prefetched; the app's own call goes to the network as usual.
      if (entry.origin !== call.origin || entry.hh !== call.hh) continue;
      if (ctx.firstPrefetchMs === null) ctx.firstPrefetchMs = Date.now() - ctx.t0;
      const promise = startPrefetch(ctx, entry);
      ctx.pre.set(entry.key, { hh: call.hh, promise });
      ctx.fired += 1;
    }
  }

  function gqlLine(ctx, call, fields) {
    writeLine({
      ev: 'gql',
      rid: ctx.rid,
      path: ctx.path,
      mode: ctx.mode,
      op: call.op,
      qk: call.qk,
      trigger: call.trigger,
      ...fields,
    });
  }

  // Network path: the app gets the original Response; a clone is hashed for the log only.
  function network(ctx, call, self, args, rej) {
    const t = Date.now();
    const p = origFetch.apply(self, args);
    if (!logPath) return p;
    try {
      p.then(
        (r) => {
          let c;
          try { c = r.clone(); } catch {
            gqlLine(ctx, call, { src: 'network', rej, status: r.status, bytes: 0, sha: null, ms: Date.now() - t });
            return;
          }
          c.arrayBuffer().then(
            (ab) => {
              const b = Buffer.from(ab);
              gqlLine(ctx, call, { src: 'network', rej, status: r.status, bytes: b.length, sha: sha256(b), ms: Date.now() - t });
            },
            () => gqlLine(ctx, call, { src: 'network', rej, status: r.status, bytes: 0, sha: null, ms: Date.now() - t }),
          );
        },
        () => gqlLine(ctx, call, { src: 'network', rej, status: 0, bytes: 0, sha: null, ms: Date.now() - t }),
      );
    } catch { /* logging never breaks the call */ }
    return p;
  }

  function judge(r) {
    if (!r || r.threw) return 'fetch';
    if (r.status !== 200) return 'status';
    let j;
    try { j = JSON.parse(r.bytes.toString('utf8')); } catch { return 'fetch'; }
    if (!j || typeof j !== 'object' || Array.isArray(j)) return 'fetch';
    if (Object.prototype.hasOwnProperty.call(j, 'errors')) return 'errors';
    if (j.data === undefined || j.data === null) return 'errors';
    return null;
  }

  async function serve(ctx, call, stored, self, args) {
    const t = Date.now();
    let reason = 'fetch';
    try {
      const r = await stored.promise;
      reason = judge(r);
      if (!reason) {
        const headers = r.headers.filter(([k]) => !DROP_RESPONSE_HEADERS.has(String(k).toLowerCase()));
        const out = new ResponseCtor(r.bytes, { status: r.status, statusText: r.statusText, headers });
        ctx.hits += 1;
        if (logPath) {
          gqlLine(ctx, call, { src: 'prefetch', rej: null, status: r.status, bytes: r.bytes.length, sha: sha256(r.bytes), ms: Date.now() - t });
        }
        return out;
      }
    } catch {
      reason = 'fetch';
    }
    ctx.misses += 1;
    ctx.rejBy[reason] += 1;
    return network(ctx, call, self, args, reason);
  }

  // Synchronous decision: record, fire on the trigger, claim a stored prefetch (single use).
  function route(input, init) {
    const ctx = als.getStore();
    if (!ctx || ctx.closed) return null;
    const call = classify(input, init);
    if (!call) return null;
    if (ctx.mode === 'preview' || ctx.mode === 'rsc') {
      ctx.calls.push({ key: call.key, url: call.url, body: call.body, origin: call.origin, hh: call.hh });
      return null;
    }
    call.init = init;
    call.trigger = !ctx.triggerSeen;
    ctx.triggerSeen = true;
    ctx.calls.push({ key: call.key, url: call.url, body: call.body, origin: call.origin, hh: call.hh });
    if (ctx.mode === 'on' && call.trigger && ctx.plan && ctx.plan.length) fire(ctx, call);
    let stored = null;
    if (ctx.mode === 'on' && !ctx.guarded && ctx.pre.has(call.key)) {
      stored = ctx.pre.get(call.key);
      ctx.pre.delete(call.key);
    }
    const hh = call.hh;
    call.init = null;
    call.headers = null;
    if (stored && stored.hh !== hh) {
      ctx.rejBy.header += 1;
      ctx.misses += 1;
      return { ctx, call, kind: 'network', rej: 'header' };
    }
    if (stored) return { ctx, call, kind: 'serve', stored };
    ctx.misses += 1;
    return { ctx, call, kind: 'network', rej: null };
  }

  const wrappedFetch = function fetch(input, init) {
    let d = null;
    try { d = route(input, init); } catch { d = null; }
    if (!d) return origFetch.apply(this, arguments);
    if (d.kind === 'serve') return serve(d.ctx, d.call, d.stored, this, arguments);
    return network(d.ctx, d.call, this, arguments, d.rej);
  };
  wrappedFetch[MARK] = true;

  const wrappedEmit = function emit(ev, req, res) {
    if (ev !== 'request') return origEmit.apply(this, arguments);
    let ctx = null;
    try {
      ctx = makeContext(req, res);
      if (ctx) {
        if (!started) {
          started = true;
          writeLine({ ev: 'start', node: process.version, als: true });
        }
        res.once('close', () => { try { closeContext(ctx); } catch { /* ignore */ } });
      }
    } catch {
      ctx = null;
    }
    const self = this;
    const args = arguments;
    if (ctx) return als.run(ctx, () => origEmit.apply(self, args));
    return als.exit(() => origEmit.apply(self, args));
  };
  wrappedEmit[MARK] = true;

  globalThis.fetch = wrappedFetch;
  http.Server.prototype.emit = wrappedEmit;
}

try {
  install();
} catch {
  /* fail open: leave fetch and http untouched */
}
