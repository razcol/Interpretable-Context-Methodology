'use strict';
// Fixture "page app" for the gql-prefetch tests, run as
//   node --require ../scripts/gql-prefetch.cjs fixtures/app-server.cjs
// Env: GQL_URL (fixture CMS), GQL_URL_2 (a second fixture GraphQL origin),
// APP_GQL_TOKEN, APP_GQL_TOKEN_ALT (bearer tokens sent to the CMS).
// Binds 127.0.0.1 port 0 and prints {"port": N}. Answers only fixed fields it computed itself
// (op name it called, n, SHA-256 of the body it got, status, booleans); never upstream text or headers.

const http = require('node:http');
const crypto = require('node:crypto');

const GQL_URL = process.env.GQL_URL;
const GQL_URL_2 = process.env.GQL_URL_2 || '';
const TOKEN = process.env.APP_GQL_TOKEN || '';
const TOKEN_ALT = process.env.APP_GQL_TOKEN_ALT || '';
const MARK = Symbol.for('ndlf.gql-prefetch.v1');
const JSON_TYPE = 'application/json; charset=utf-8';

// other: ops sent to GQL_URL_2; otherAuth: 'none' (no authorization header) or 'same' (the CMS headers).
const cfg = { drop: [], altAuth: [], chainVar: 'a1', other: [], otherAuth: 'none' };

// Jobs run from a timer created at load time, so they run outside any page request context.
const outsideQueue = [];
setInterval(() => {
  while (outsideQueue.length) outsideQueue.shift()();
}, 5).unref();

async function gql(op, query, variables, opts = {}) {
  const token = cfg.altAuth.includes(op) ? TOKEN_ALT : TOKEN;
  const other = cfg.other.includes(op);
  const headers = { 'content-type': 'application/json' };
  if (!other || cfg.otherAuth === 'same') headers.authorization = `Bearer ${token}`;
  const init = { method: opts.method || 'POST', headers, cache: 'no-store' };
  const base = other ? GQL_URL_2 : GQL_URL;
  let url = base;
  if (init.method === 'POST') init.body = JSON.stringify({ query, variables });
  else url = `${base}?query=${encodeURIComponent(query)}`;
  const r = await globalThis.fetch(url, init);
  const text = await r.text();
  let n = null;
  let errors = false;
  let dataNull = false;
  try {
    const j = JSON.parse(text);
    errors = Object.prototype.hasOwnProperty.call(j, 'errors');
    dataNull = !j.data;
    n = j.data && Number.isInteger(j.data.n) ? j.data.n : null;
  } catch {
    errors = true;
  }
  return {
    op,
    n,
    status: r.status,
    errors,
    dataNull,
    sha: crypto.createHash('sha256').update(text).digest('hex'),
    ctJson: r.headers.get('content-type') === JSON_TYPE,
  };
}

const Q = {
  Trigger: 'query Trigger { site { n } }',
  ChainA: 'query ChainA { node { id n } }',
  ChainB: 'query ChainB($id: ID!) { node(id: $id) { n } }',
  ParA: 'query ParA { a { n } }',
  ParB: 'query ParB { b { n } }',
  Dup: 'query Dup { dup { n } }',
  DoIt: 'mutation DoIt { doIt { n } }',
  Get: 'query Get { g { n } }',
  Prev: 'query Prev($preview: Boolean) { p(preview: $preview) { n } }',
  AsPrev: 'query AsPrev { post(asPreview: true) { n } }',
  Outside: 'query Outside { o { n } }',
};

const keep = (op) => !cfg.drop.includes(op);

const routes = {
  async '/page'() {
    const out = [await gql('Trigger', Q.Trigger)];
    if (keep('ChainA')) {
      const a = await gql('ChainA', Q.ChainA);
      out.push(a);
      if (keep('ChainB')) out.push(await gql('ChainB', Q.ChainB, { id: cfg.chainVar }));
    }
    const par = [];
    if (keep('ParA')) par.push(gql('ParA', Q.ParA));
    if (keep('ParB')) par.push(gql('ParB', Q.ParB));
    out.push(...(await Promise.all(par)));
    return out;
  },
  async '/twice'() {
    return [await gql('Trigger', Q.Trigger), await gql('Dup', Q.Dup), await gql('Dup', Q.Dup)];
  },
  async '/mutation'() {
    return [await gql('Trigger', Q.Trigger), await gql('DoIt', Q.DoIt), await gql('ParA', Q.ParA)];
  },
  async '/get'() {
    return [await gql('Trigger', Q.Trigger), await gql('Get', Q.Get, undefined, { method: 'GET' })];
  },
  async '/preview-var'() {
    return [
      await gql('Trigger', Q.Trigger),
      await gql('Prev', Q.Prev, { preview: true }),
      await gql('AsPrev', Q.AsPrev),
    ];
  },
  async '/outside'() {
    const first = await gql('Trigger', Q.Trigger);
    const second = await new Promise((resolve, reject) => {
      outsideQueue.push(() => gql('Outside', Q.Outside).then(resolve, reject));
    });
    return [first, second];
  },
  async '/fetch-wrapped'() {
    return { wrapped: Boolean(globalThis.fetch[MARK]) };
  },
};

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    req.on('error', reject);
  });
}

function send(res, status, obj) {
  const text = JSON.stringify(obj);
  res.writeHead(status, { 'content-type': 'application/json' });
  res.end(text);
}

const server = http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://127.0.0.1');
    if (u.pathname === '/api/config' && req.method === 'POST') {
      const c = JSON.parse((await readBody(req)) || '{}');
      if (Array.isArray(c.drop)) cfg.drop = c.drop.map(String);
      if (Array.isArray(c.altAuth)) cfg.altAuth = c.altAuth.map(String);
      if (typeof c.chainVar === 'string') cfg.chainVar = c.chainVar;
      if (Array.isArray(c.other)) cfg.other = c.other.map(String);
      if (c.otherAuth === 'none' || c.otherAuth === 'same') cfg.otherAuth = c.otherAuth;
      return send(res, 200, { ok: true });
    }
    if (u.pathname.startsWith('/_next/')) {
      await gql('Trigger', Q.Trigger);
      res.writeHead(200, { 'content-type': 'application/javascript' });
      return res.end('// asset');
    }
    const handler = routes[u.pathname];
    if (!handler) return send(res, 404, { error: 'not found' });
    return send(res, 200, { calls: await handler() });
  } catch {
    if (!res.headersSent) send(res, 500, { error: 'app error' });
    return undefined;
  }
});

server.listen(0, '127.0.0.1', () => {
  process.stdout.write(JSON.stringify({ port: server.address().port }) + '\n');
});
