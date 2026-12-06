'use strict';
// Tests for gql-prefetch.cjs against the local fixture CMS (never the real CMS).
// Run: node --test _core/skills/next-dev-loop-fast/scripts/gql-prefetch.test.cjs

const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { startGraphqlServer } = require('../fixtures/graphql-server.cjs');

const PRELOAD = path.join(__dirname, 'gql-prefetch.cjs');
const APP = path.join(__dirname, '..', 'fixtures', 'app-server.cjs');
const token = () => crypto.randomBytes(24).toString('hex');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const KEYS = {
  start: ['node', 'als'],
  gql: ['rid', 'path', 'mode', 'op', 'qk', 'src', 'trigger', 'rej', 'status', 'bytes', 'sha', 'ms'],
  page: ['rid', 'path', 'mode', 'q', 'status', 'ms', 'calls', 'planned', 'fired', 'guarded', 'hits',
    'misses', 'rejected', 'rejBy', 'unused', 'firstPrefetchMs'],
};
const COMMON = ['v', 'ev', 'ts', 'pid'];

function request(port, method, urlPath, { headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, method, path: urlPath, headers, agent: false }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8');
        let json = null;
        try { json = JSON.parse(text); } catch { /* not json */ }
        resolve({ status: res.statusCode, json, text });
      });
    });
    req.on('error', reject);
    if (body !== undefined) req.end(JSON.stringify(body));
    else req.end();
  });
}

async function setup(t, { env = {} } = {}) {
  const cms = await startGraphqlServer();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ndlf-test-'));
  const log = path.join(dir, 'gql-prefetch.jsonl');
  const tokens = { main: token(), alt: token() };
  const child = spawn(process.execPath, ['--require', PRELOAD, APP], {
    env: {
      PATH: process.env.PATH || '',
      GQL_URL: cms.url,
      APP_GQL_TOKEN: tokens.main,
      APP_GQL_TOKEN_ALT: tokens.alt,
      NDLF_PREFETCH: 'on',
      NDLF_PREFETCH_LOG: log,
      ...env,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  const port = await new Promise((resolve, reject) => {
    let buf = '';
    const timer = setTimeout(() => reject(new Error('app did not start')), 10000);
    child.stdout.on('data', (c) => {
      buf += c;
      const m = buf.match(/\{"port":(\d+)\}/);
      if (m) { clearTimeout(timer); resolve(Number(m[1])); }
    });
    child.on('exit', (code) => { clearTimeout(timer); reject(new Error(`app exited ${code}`)); });
  });
  t.after(async () => {
    child.kill('SIGKILL');
    await cms.close();
    fs.rmSync(dir, { recursive: true, force: true });
  });

  const lines = () => {
    if (!fs.existsSync(log)) return [];
    return fs.readFileSync(log, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
  };
  // Waits until `n` page lines exist and every on/off page has one gql line per recorded call.
  const settle = async (n) => {
    for (let i = 0; i < 400; i += 1) {
      const all = lines();
      const pages = all.filter((l) => l.ev === 'page');
      const ok = pages.length >= n && pages.every((p) =>
        (p.mode !== 'on' && p.mode !== 'off') ||
        all.filter((l) => l.ev === 'gql' && l.rid === p.rid && l.pid === p.pid).length === p.calls);
      if (ok) return all;
      await sleep(10);
    }
    throw new Error(`log did not settle at ${n} pages`);
  };
  const cmsPort = cms.port;
  return {
    port,
    cmsPort,
    log,
    tokens,
    lines,
    settle,
    page: (p, headers) => request(port, 'GET', p, { headers }),
    config: (c) => request(port, 'POST', '/api/config', { body: c, headers: { 'content-type': 'application/json' } }),
    control: (c) => request(cmsPort, 'POST', '/__control', { body: c, headers: { 'content-type': 'application/json' } }),
    calls: async () => (await request(cmsPort, 'GET', '/__calls')).json,
  };
}

const pagesOf = (all, p) => all.filter((l) => l.ev === 'page' && (!p || l.path === p));
const gqlOf = (all, page) => all.filter((l) => l.ev === 'gql' && l.rid === page.rid && l.pid === page.pid);
const byOp = (res, op) => res.json.calls.filter((c) => c.op === op);
const authHash = (tok) => crypto.createHash('sha256').update(`Bearer ${tok}`).digest('hex').slice(0, 16);

// Calls that reached the CMS while the trigger of the same render was still in flight.
function earlyCalls(calls, sinceMs) {
  const mine = calls.filter((c) => c.at >= sinceMs);
  const trig = mine.find((c) => c.op === 'Trigger');
  return mine.filter((c) => c !== trig && c.at < trig.done).length;
}

test('match key: identical calls served; different variable or auth header not', async (t) => {
  const s = await setup(t);
  const r1 = await s.page('/page');
  assert.equal(r1.status, 200);
  await s.settle(1);
  await s.config({ chainVar: 'b2', altAuth: ['ParA'] });
  const r2 = await s.page('/page');
  const all = await s.settle(2);
  const [p1, p2] = pagesOf(all, '/page');
  assert.equal(p1.planned, 0);
  assert.equal(p1.fired, 0);
  assert.equal(p2.planned, 5);
  assert.equal(p2.fired, 4);
  assert.equal(p2.hits, 2);
  assert.equal(p2.misses, 3);
  assert.equal(p2.rejBy.header, 1);
  assert.equal(p2.rejected, 1);
  assert.equal(p2.unused, 1);
  const g = Object.fromEntries(gqlOf(all, p2).map((l) => [l.op, l]));
  assert.equal(g.Trigger.src, 'network');
  assert.equal(g.Trigger.trigger, true);
  assert.equal(g.ChainA.src, 'prefetch');
  assert.equal(g.ParB.src, 'prefetch');
  assert.equal(g.ChainB.src, 'network');
  assert.equal(g.ChainB.rej, null);
  assert.equal(g.ParA.src, 'network');
  assert.equal(g.ParA.rej, 'header');

  const calls = await s.calls();
  const parA = calls.filter((c) => c.op === 'ParA').slice(1);
  assert.equal(parA.length, 2);
  const alt = parA.find((c) => c.hh === authHash(s.tokens.alt));
  assert.ok(alt, 'fresh ParA call carries the app call auth');
  assert.ok(parA.find((c) => c.hh === authHash(s.tokens.main)), 'prefetch used the trigger auth');
  assert.equal(byOp(r2, 'ParA')[0].n, alt.n);
});

test('single use, only within the page request that started it', async (t) => {
  const s = await setup(t);
  await s.page('/twice');
  await s.page('/twice');
  let all = await s.settle(2);
  const p2 = pagesOf(all, '/twice')[1];
  const dup = gqlOf(all, p2).filter((l) => l.op === 'Dup').map((l) => l.src).sort();
  assert.deepEqual(dup, ['network', 'prefetch']);
  assert.equal(p2.hits, 1);

  const r1 = await s.page('/page');
  const t2 = Date.now();
  const r2 = await s.page('/page');
  const r3 = await s.page('/page');
  all = await s.settle(5);
  const ns = (r) => r.json.calls.map((c) => c.n);
  assert.ok(Math.min(...ns(r2)) > Math.max(...ns(r1)), 'render 2 got only newer responses');
  assert.ok(Math.min(...ns(r3)) > Math.max(...ns(r2)), 'render 3 got only newer responses');
  const r2Calls = (await s.calls()).filter((c) => c.n > Math.max(...ns(r1)) && c.n <= Math.max(...ns(r2)));
  assert.ok(r2Calls.length >= 5);
  for (const c of r2Calls) assert.ok(c.at >= t2, 'every call of render 2 arrived after its request start');
  const pg = pagesOf(all, '/page');
  assert.equal(pg[1].hits, 4);
  assert.equal(pg[2].hits, 4);
});

test('rejects non-200, errors, data null and fetch failures; falls back to a normal fetch', async (t) => {
  const s = await setup(t);
  const r1 = await s.page('/page');
  await s.settle(1);
  await s.control({ faults: { ParA: { status: 500 }, ChainB: { errors: true }, ParB: { dataNull: true }, ChainA: { destroy: true } } });
  const r2 = await s.page('/page');
  assert.equal(r2.status, 200);
  const all = await s.settle(2);
  const p2 = pagesOf(all, '/page')[1];
  assert.equal(p2.fired, 4);
  assert.equal(p2.hits, 0);
  assert.equal(p2.misses, 5);
  assert.equal(p2.rejected, 4);
  assert.deepEqual(p2.rejBy, { status: 1, errors: 2, header: 0, fetch: 1 });
  const g = Object.fromEntries(gqlOf(all, p2).map((l) => [l.op, l]));
  assert.equal(g.ParA.rej, 'status');
  assert.equal(g.ChainB.rej, 'errors');
  assert.equal(g.ParB.rej, 'errors');
  assert.equal(g.ChainA.rej, 'fetch');
  const maxR1 = Math.max(...r1.json.calls.map((c) => c.n));
  for (const c of r2.json.calls) {
    assert.equal(c.status, 200, c.op);
    assert.equal(c.errors, false, c.op);
    assert.equal(c.dataNull, false, c.op);
    assert.ok(c.n > maxR1, c.op);
  }
  for (const op of ['ParA', 'ChainB', 'ParB', 'ChainA']) {
    assert.equal(g[op].src, 'network');
    assert.equal(g[op].status, 200);
  }
});

test('pass-throughs: mutation, GET, outside the request context, preview, rsc, assets', async (t) => {
  const s = await setup(t);
  for (const p of ['/mutation', '/get', '/outside', '/preview-var']) {
    await s.page(p);
    await s.page(p);
  }
  await s.page('/page');
  await s.page('/page', { cookie: '__prerender_bypass=x1' });
  await s.page('/page?preview=true');
  await s.page('/page', { rsc: '1' });
  const asset = await s.page('/_next/x.js');
  assert.equal(asset.status, 200);
  const all = await s.settle(12);

  const calls = await s.calls();
  const count = (op) => calls.filter((c) => c.op === op).length;
  for (const op of ['DoIt', 'Get', 'Outside', 'Prev', 'AsPrev']) {
    assert.equal(count(op), 2, `${op} reached the CMS once per render`);
    assert.equal(all.filter((l) => l.ev === 'gql' && l.op === op).length, 0, `${op} not recorded`);
  }
  const second = (p) => pagesOf(all, p)[1];
  assert.equal(second('/mutation').planned, 2);
  assert.equal(second('/mutation').fired, 1);
  assert.equal(second('/get').planned, 1);
  assert.equal(second('/get').fired, 0);
  assert.equal(second('/outside').planned, 1);
  assert.equal(second('/preview-var').planned, 1);

  const pg = pagesOf(all, '/page');
  assert.deepEqual(pg.map((p) => p.mode), ['on', 'preview', 'preview', 'rsc']);
  for (const p of pg.slice(1)) {
    assert.equal(p.fired, 0);
    assert.equal(p.hits, 0);
    assert.equal(gqlOf(all, p).length, 0);
  }
  assert.equal(pg[2].q, true);
  assert.equal(all.filter((l) => l.ev === 'page' && l.path.startsWith('/_next')).length, 0);
});

test('concurrency guard: one prefetch set per path at a time', async (t) => {
  const s = await setup(t);
  await s.page('/page');
  await s.settle(1);
  const before = (await s.calls()).length;
  await s.control({ delays: { ParB: 300 } });
  const [a, b] = await Promise.all([s.page('/page'), s.page('/page')]);
  assert.equal(a.status, 200);
  assert.equal(b.status, 200);
  let all = await s.settle(3);
  const [, x, y] = pagesOf(all, '/page');
  const guarded = [x, y].filter((p) => p.guarded);
  const free = [x, y].filter((p) => !p.guarded);
  assert.equal(guarded.length, 1);
  assert.equal(guarded[0].fired, 0);
  assert.equal(guarded[0].hits, 0);
  assert.equal(guarded[0].misses, 5);
  assert.equal(free[0].fired, 4);
  assert.equal(free[0].hits, 4);
  assert.equal((await s.calls()).length - before, 10, 'one set of prefetches, no duplicate set');
  await s.page('/page');
  all = await s.settle(4);
  const last = pagesOf(all, '/page')[3];
  assert.equal(last.guarded, false, 'guard released on response close');
  assert.equal(last.fired, 4);
});

test('kill switch: NDLF_PREFETCH off values install nothing and write no log', async (t) => {
  for (const value of ['off', '0', 'FALSE']) {
    await t.test(`NDLF_PREFETCH=${value}`, async (tt) => {
      const s = await setup(tt, { env: { NDLF_PREFETCH: value } });
      await s.control({ delays: { Trigger: 100 } });
      const w = await s.page('/fetch-wrapped');
      assert.equal(w.json.calls.wrapped, false);
      const starts = [];
      for (let i = 0; i < 3; i += 1) {
        starts.push(Date.now());
        assert.equal((await s.page('/page')).status, 200);
      }
      await sleep(100);
      assert.equal(fs.existsSync(s.log), false, 'no log file');
      const calls = await s.calls();
      for (const t0 of starts) assert.equal(earlyCalls(calls, t0), 0);
    });
  }
  await t.test('NDLF_PREFETCH=on control: prefetches arrive during the trigger', async (tt) => {
    const s = await setup(tt);
    await s.control({ delays: { Trigger: 100 } });
    assert.equal((await s.page('/fetch-wrapped')).json.calls.wrapped, true);
    await s.page('/page');
    const t2 = Date.now();
    await s.page('/page');
    assert.equal(earlyCalls(await s.calls(), t2), 4);
  });
});

test('kill switch: x-devloop-mode off observes only and leaves the plan unchanged', async (t) => {
  const s = await setup(t);
  await s.control({ delays: { Trigger: 100 } });
  await s.page('/page');
  await s.settle(1);
  await s.config({ drop: ['ParB'] });
  const tOff = Date.now();
  await s.page('/page', { 'x-devloop-mode': 'OFF' });
  let all = await s.settle(2);
  const off = pagesOf(all, '/page')[1];
  assert.equal(off.mode, 'off');
  assert.equal(off.fired, 0);
  assert.equal(off.hits, 0);
  assert.equal(off.misses, 4);
  const g = gqlOf(all, off);
  assert.equal(g.length, 4);
  for (const l of g) {
    assert.equal(l.mode, 'off');
    assert.equal(l.src, 'network');
    assert.match(l.sha, /^[0-9a-f]{64}$/);
  }
  assert.equal(earlyCalls(await s.calls(), tOff), 0);
  await s.config({ drop: [] });
  await s.page('/page');
  all = await s.settle(3);
  const on = pagesOf(all, '/page')[2];
  assert.equal(on.planned, 5, 'plan from the last on render, not the off render');
  assert.equal(on.fired, 4);
  assert.equal(on.hits, 4);
});

test('log redaction: no header, cookie, token, query string, variable, body or CMS host', async (t) => {
  const tok = { query: token(), cookie: token(), variable: token(), body: token(), inbound: token() };
  const s = await setup(t);
  await s.config({ chainVar: tok.variable });
  assert.equal(fs.existsSync(s.log), false, 'nothing written before the first page request');
  await s.control({ secret: tok.body });
  const headers = { cookie: `sess=${tok.cookie}`, authorization: `Bearer ${tok.inbound}` };
  await s.page(`/page?t=${tok.query}`, headers);
  await s.page(`/page?t=${tok.query}`, headers);
  await s.page(`/page?t=${tok.query}`, { ...headers, 'x-devloop-mode': 'off' });
  const all = await s.settle(3);
  const p = pagesOf(all, '/page');
  assert.equal(p.length, 3);
  assert.equal(p[1].hits, 4, 'the prefetch ran with these secrets in play');

  const text = fs.readFileSync(s.log, 'utf8');
  for (const secret of [...Object.values(tok), s.tokens.main, s.tokens.alt]) {
    assert.equal(text.includes(secret), false, 'a secret value reached the log');
  }
  for (const word of [/authorization/i, /bearer/i, /cookie/i, /127\.0\.0\.1/, new RegExp(`:${s.cmsPort}\\b`), /graphql/i]) {
    assert.doesNotMatch(text, word);
  }
  for (const l of all) {
    const allowed = new Set([...COMMON, ...(KEYS[l.ev] || [])]);
    for (const k of Object.keys(l)) assert.ok(allowed.has(k), `unexpected key ${k} in ${l.ev}`);
    if (l.rejBy) assert.deepEqual(Object.keys(l.rejBy).sort(), ['errors', 'fetch', 'header', 'status']);
  }
  assert.equal(all.filter((l) => l.ev === 'start').length, 1);
  assert.equal(all[0].ev, 'start');
  assert.equal(all[0].als, true);
  for (const l of p) {
    assert.equal(l.path, '/page');
    assert.equal(l.q, true);
  }
  assert.equal(fs.statSync(s.log).mode & 0o777, 0o600);
});

test('unused prefetches are counted and never served later; served bytes are exact', async (t) => {
  const s = await setup(t);
  await s.page('/page');
  await s.settle(1);
  await s.config({ drop: ['ParB'] });
  const r2 = await s.page('/page');
  let all = await s.settle(2);
  const p2 = pagesOf(all, '/page')[1];
  assert.equal(p2.unused, 1);
  assert.equal(p2.hits, 3);
  assert.equal(typeof p2.firstPrefetchMs, 'number');

  const calls = await s.calls();
  const served = gqlOf(all, p2).filter((l) => l.src === 'prefetch');
  assert.equal(served.length, 3);
  for (const l of served) {
    const got = byOp(r2, l.op)[0];
    const sent = calls.find((c) => c.n === got.n);
    assert.equal(got.sha, sent.sha, `${l.op} body identical to what the CMS sent`);
    assert.equal(l.sha, sent.sha);
    assert.equal(got.status, 200);
    assert.equal(got.ctJson, true, `${l.op} content-type preserved`);
  }

  await s.config({ drop: [] });
  await s.page('/page');
  all = await s.settle(3);
  const p3 = pagesOf(all, '/page')[2];
  assert.equal(p3.planned, 4);
  const parB = gqlOf(all, p3).find((l) => l.op === 'ParB');
  assert.equal(parB.src, 'network');
  assert.equal(p3.unused, 0);
});
