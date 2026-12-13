// Fixture server for the one-render tests. Usage: node fixtures/render-serve.js PORT
// GET /render?delay=MS (up to 40000)&late=MS&poll=MS[&hidden=1][&img=MS]  page whose body reads window.innerWidth at parse time, cached for an hour if a client lets it
//   late inserts #late after MS (display:none with hidden=1; holding an image that takes img ms with img=MS); poll keeps one request open
// GET /render?blankfirst=N              adds #target (60px, #171717 background); its text is the same colour (invisible) for the first N /render requests since /reset, then white
// GET /render?solid=1                   adds #solid (text in its own background colour: a blank element) and #decorative (a blue block with no content)
// GET /asset.css                        stylesheet, cached for an hour if a client lets it
// GET /slow.png?ms=MS                  a 1x1 PNG after MS
// GET /poll?ms=MS                       holds a request open (keeps the network busy)
// GET /beacon?w=&h=&vis=&raf=           reports what the page saw once loaded
// GET /log                              {requests, beacons, counts, maxInFlight}      POST /reset   clears the log
import http from 'node:http';

const port = Number(process.argv[2]);
if (!Number.isInteger(port) || port < 1024) {
  console.error('usage: node fixtures/render-serve.js PORT');
  process.exit(1);
}
const state = { requests: [], beacons: [], counts: { render: 0, asset: 0 }, maxInFlight: { render: 0 }, blankCount: 0 };
let renderInFlight = 0;
const clamp = (v, max) => Math.min(Math.max(Number(v) || 0, 0), max);
const reset = () => Object.assign(state, { requests: [], beacons: [], counts: { render: 0, asset: 0 }, maxInFlight: { render: 0 }, blankCount: 0 });

const page = (late, poll, hidden, img, { blankFirst = 0, isBlank = false, solid = false } = {}) => `<!doctype html>
<html><head><meta charset="utf-8"><title>render fixture</title>
<link rel="stylesheet" href="/asset.css?v=1">
<style>
  body { margin: 0; font: 16px/1.4 sans-serif; }
  #a { position: sticky; top: 0; height: 80px; background: #2563eb; color: #fff; }
  #a.scrolled { background: #dc2626; }
  #b { height: 200px; background: linear-gradient(90deg, #fde68a, #86efac); }
  #tall { height: 1600px; background: repeating-linear-gradient(0deg, #e0e7ff 0 40px, #c7d2fe 40px 80px); }
  #c { height: 150px; background: #fecaca; }
  @media (max-width: 500px) { #b { background: #bfdbfe; } #c { background: #fed7aa; } }
</style></head>
<body>
<div id="a"><span id="w"></span></div>
<script>document.getElementById('w').textContent = String(window.innerWidth);</script>
<div id="b">b</div>
<div id="tall">tall</div>
<div id="c">c</div>${blankFirst > 0 ? `
<div id="target" style="height:60px;background:#171717;color:${isBlank ? '#171717' : '#ffffff'}">target text</div>` : ''}${solid ? `
<div id="solid" style="height:60px;background:#171717;color:#171717">solid</div>
<div id="decorative" style="height:40px;background:#2563eb"></div>` : ''}
<script>
  addEventListener('scroll', () => document.getElementById('a').classList.toggle('scrolled', scrollY > 0));
  addEventListener('load', () => {
    let raf = 0;
    const t0 = performance.now();
    const tick = () => { raf++; if (performance.now() - t0 < 200) requestAnimationFrame(tick); else
      fetch('/beacon?w=' + document.getElementById('w').textContent + '&h=' + innerHeight + '&vis=' + document.visibilityState + '&raf=' + raf); };
    requestAnimationFrame(tick);
  });
  ${late ? `setTimeout(() => { const d = document.createElement('div'); d.id = 'late'; d.style.cssText = 'height:60px;background:#bbf7d0'; d.textContent = 'late'; ${hidden ? "d.style.display = 'none';" : ''} ${img ? `d.innerHTML = '<img src="/slow.png?ms=${img}" width="20" height="20">';` : ''} document.body.appendChild(d); }, ${late});` : ''}
  ${poll ? `fetch('/poll?ms=${poll}');` : ''}
</script>
</body></html>`;

http
  .createServer((req, res) => {
    const u = new URL(req.url, `http://127.0.0.1:${port}`);
    const rec = { path: u.pathname, t0: Date.now(), t1: null, cacheControl: req.headers['cache-control'] || null, pragma: req.headers.pragma || null };
    const done = () => { rec.t1 = Date.now(); };
    res.on('close', done);
    if (u.pathname === '/log') {
      res.writeHead(200, { 'content-type': 'application/json' });
      return res.end(JSON.stringify(state));
    }
    if (req.method === 'POST' && u.pathname === '/reset') {
      reset();
      res.writeHead(204);
      return res.end();
    }
    state.requests.push(rec);
    if (u.pathname === '/render') {
      state.counts.render++;
      const blankFirst = clamp(u.searchParams.get('blankfirst'), 10);
      const solid = u.searchParams.get('solid') === '1';
      const isBlank = blankFirst > 0 && ++state.blankCount <= blankFirst;
      state.maxInFlight.render = Math.max(state.maxInFlight.render, ++renderInFlight);
      res.on('close', () => { renderInFlight--; });
      return setTimeout(() => {
        res.writeHead(200, { 'content-type': 'text/html', 'cache-control': 'max-age=3600' });
        res.end(page(clamp(u.searchParams.get('late'), 10000), clamp(u.searchParams.get('poll'), 20000), u.searchParams.get('hidden') === '1', clamp(u.searchParams.get('img'), 10000), { blankFirst, isBlank, solid }));
      }, clamp(u.searchParams.get('delay'), 40000));
    }
    if (u.pathname === '/asset.css') {
      state.counts.asset++;
      res.writeHead(200, { 'content-type': 'text/css', 'cache-control': 'max-age=3600' });
      return res.end('/* fixture asset */');
    }
    if (u.pathname === '/slow.png') {
      return setTimeout(() => {
        res.writeHead(200, { 'content-type': 'image/png' });
        res.end(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64'));
      }, clamp(u.searchParams.get('ms'), 10000));
    }
    if (u.pathname === '/poll') return setTimeout(() => { res.writeHead(204); res.end(); }, clamp(u.searchParams.get('ms'), 20000));
    if (u.pathname === '/beacon') {
      state.beacons.push({ w: Number(u.searchParams.get('w')), h: Number(u.searchParams.get('h')), vis: u.searchParams.get('vis'), raf: Number(u.searchParams.get('raf')) });
      res.writeHead(204);
      return res.end();
    }
    res.writeHead(404, { 'content-type': 'text/plain' });
    res.end('not found');
  })
  .listen(port, '127.0.0.1', () => console.log(`render fixture server on http://127.0.0.1:${port}`));
