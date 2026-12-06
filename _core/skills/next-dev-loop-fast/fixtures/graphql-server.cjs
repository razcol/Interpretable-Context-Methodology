'use strict';
// Local fixture CMS for the gql-prefetch tests. Binds 127.0.0.1 only; test use only.
//   POST|GET /graphql  canned JSON {data: {op, n, id, secret}}; n is a per-call counter
//   POST /__control    {reset, secret, faults: {<op>: {status|errors|dataNull|destroy, times}}, delays: {<op>: ms}}
//   GET  /__calls      [{op, n, method, at, done, last, hh, sha}] (hh = hash of the authorization header;
//                      last = the counter n when this call finished, so n <= last means arrived before)
// Usage: node fixtures/graphql-server.cjs   (prints {"port": N} on stdout)

const http = require('node:http');
const crypto = require('node:crypto');

const sha256 = (s) => crypto.createHash('sha256').update(s).digest('hex');
const JSON_TYPE = 'application/json; charset=utf-8';
const MAX_BODY = 1 << 20;

function startGraphqlServer() {
  const state = { n: 0, calls: [], faults: {}, delays: {}, secret: '' };

  const opOf = (query) => {
    const m = String(query || '').match(/\b(?:query|mutation)\s+([_A-Za-z][_0-9A-Za-z]*)/);
    return m ? m[1] : '';
  };

  const readBody = (req) =>
    new Promise((resolve, reject) => {
      const chunks = [];
      let size = 0;
      req.on('data', (c) => {
        size += c.length;
        if (size > MAX_BODY) {
          reject(new Error('too large'));
          req.destroy();
          return;
        }
        chunks.push(c);
      });
      req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
      req.on('error', reject);
    });

  const send = (res, status, obj) => {
    const text = JSON.stringify(obj);
    res.writeHead(status, { 'content-type': JSON_TYPE, 'content-length': Buffer.byteLength(text) });
    res.end(text);
    return text;
  };

  const server = http.createServer(async (req, res) => {
    let u;
    try {
      u = new URL(req.url, 'http://127.0.0.1');
    } catch {
      return send(res, 400, { error: 'bad url' });
    }
    try {
      if (u.pathname === '/__control' && req.method === 'POST') {
        const c = JSON.parse((await readBody(req)) || '{}');
        if (c.reset) Object.assign(state, { n: 0, calls: [], faults: {}, delays: {}, secret: '' });
        if (typeof c.secret === 'string') state.secret = c.secret;
        if (c.faults && typeof c.faults === 'object') {
          for (const [op, f] of Object.entries(c.faults)) state.faults[op] = { times: 1, ...f };
        }
        if (c.delays && typeof c.delays === 'object') Object.assign(state.delays, c.delays);
        return send(res, 200, { ok: true });
      }
      if (u.pathname === '/__calls' && req.method === 'GET') return send(res, 200, state.calls);
      if (u.pathname !== '/graphql') return send(res, 404, { error: 'not found' });

      let query;
      if (req.method === 'POST') {
        const body = JSON.parse(await readBody(req));
        query = body && body.query;
      } else if (req.method === 'GET') {
        query = u.searchParams.get('query');
      } else {
        return send(res, 405, { error: 'method' });
      }
      const op = opOf(query);
      const n = ++state.n;
      const call = {
        op,
        n,
        method: req.method,
        at: Date.now(),
        done: null,
        last: null,
        hh: sha256(String(req.headers.authorization || '')).slice(0, 16),
        sha: null,
      };
      state.calls.push(call);
      const delay = Number(state.delays[op] || 0);
      if (delay > 0) await new Promise((r) => setTimeout(r, delay));
      const f = state.faults[op];
      let status = 200;
      let payload = { data: { op, n, id: 'a1', secret: state.secret } };
      if (f && f.times > 0) {
        f.times -= 1;
        if (f.destroy) {
          call.done = Date.now();
          call.last = state.n;
          req.socket.destroy();
          return undefined;
        }
        if (f.status) {
          status = f.status;
          payload = { message: 'fixture fault', n };
        } else if (f.errors) {
          payload = { data: { op, n }, errors: [{ message: 'fixture error' }] };
        } else if (f.dataNull) {
          payload = { data: null };
        }
      }
      const text = send(res, status, payload);
      call.sha = sha256(text);
      call.done = Date.now();
      call.last = state.n;
      return undefined;
    } catch {
      if (!res.headersSent) send(res, 400, { error: 'bad request' });
      return undefined;
    }
  });

  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      resolve({
        port,
        url: `http://127.0.0.1:${port}/graphql`,
        close: () =>
          new Promise((r) => {
            server.closeAllConnections();
            server.close(() => r());
          }),
      });
    });
  });
}

module.exports = { startGraphqlServer };

if (require.main === module) {
  startGraphqlServer().then((s) => process.stdout.write(JSON.stringify({ port: s.port }) + '\n'));
}
