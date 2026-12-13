#!/usr/bin/env node
// Usage: imgtool.mjs info IMG.png [IMG.png ...]        -> JSON: width, height, bytes, sha256 per file (provenance, crop bounds)
//        imgtool.mjs grid IMG.png OUT.png [--step 50] [--x0 N --y0 N --x1 N --y1 N] [--scale 2]
//                    -> copy of IMG (or the window x0,y0..x1,y1) with a coordinate grid: thin line every STEP source px,
//                       thick line with the number every 100 px. Numbers are source pixels, so they go straight into
//                       crop(src, x, y, sx, sy, sw, sh, s) as sx, sy, sw, sh. View OUT.png to read rectangle coordinates.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const BCDP = process.env.BCDP_SKILL || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../browser-cdp');
const { PNG } = createRequire(BCDP + '/package.json')('pngjs');

const FONT = { 0: '111101101101111', 1: '010110010010111', 2: '111001111100111', 3: '111001111001111', 4: '101101111001001', 5: '111100111001111', 6: '111100111101111', 7: '111001001001001', 8: '111101111101111', 9: '111101111001111' };
function put(png, x, y, r, g, b) {
  if (x < 0 || y < 0 || x >= png.width || y >= png.height) return;
  const i = (png.width * y + x) << 2;
  png.data[i] = r; png.data[i + 1] = g; png.data[i + 2] = b; png.data[i + 3] = 255;
}
function label(png, text, x, y, k = 3) {
  const w = String(text).length * 4 * k + 2 * k;
  for (let yy = -k; yy < 5 * k + k; yy++) for (let xx = -k; xx < w; xx++) put(png, x + xx, y + yy, 255, 255, 255);
  [...String(text)].forEach((ch, n) => {
    const g = FONT[ch];
    for (let r = 0; r < 5; r++) for (let c = 0; c < 3; c++) if (g[r * 3 + c] === '1') for (let a = 0; a < k; a++) for (let b = 0; b < k; b++) put(png, x + (n * 4 + c) * k + a, y + r * k + b, 200, 0, 0);
  });
}
const flag = (a, n, d) => { const i = a.indexOf(n); return i < 0 ? d : Number(a[i + 1]); };

const [cmd, ...rest] = process.argv.slice(2);
if (cmd === 'info') {
  const out = rest.map((f) => {
    const buf = fs.readFileSync(f);
    const p = PNG.sync.read(buf);
    return { file: path.resolve(f), width: p.width, height: p.height, bytes: buf.length, sha256: crypto.createHash('sha256').update(buf).digest('hex') };
  });
  console.log(JSON.stringify(out, null, 2));
} else if (cmd === 'grid') {
  const [src, dst] = rest;
  const step = flag(rest, '--step', 50), scale = flag(rest, '--scale', 2);
  const p = PNG.sync.read(fs.readFileSync(src));
  const x0 = flag(rest, '--x0', 0), y0 = flag(rest, '--y0', 0), x1 = flag(rest, '--x1', p.width), y1 = flag(rest, '--y1', p.height);
  const w = (x1 - x0) * scale, h = (y1 - y0) * scale;
  const o = new PNG({ width: w, height: h });
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const si = (p.width * (y0 + Math.floor(y / scale)) + x0 + Math.floor(x / scale)) << 2, di = (w * y + x) << 2;
    o.data[di] = p.data[si]; o.data[di + 1] = p.data[si + 1]; o.data[di + 2] = p.data[si + 2]; o.data[di + 3] = 255;
  }
  for (let sx = Math.ceil(x0 / step) * step; sx < x1; sx += step) {
    const major = sx % 100 === 0, X = (sx - x0) * scale;
    for (let y = 0; y < h; y++) { put(o, X, y, major ? 255 : 255, major ? 0 : 120, major ? 0 : 120); if (major) put(o, X + 1, y, 255, 0, 0); }
    if (major) label(o, sx, X + 3, 3);
  }
  for (let sy = Math.ceil(y0 / step) * step; sy < y1; sy += step) {
    const major = sy % 100 === 0, Y = (sy - y0) * scale;
    for (let x = 0; x < w; x++) { put(o, x, Y, 255, major ? 0 : 120, major ? 0 : 120); if (major) put(o, x, Y + 1, 255, 0, 0); }
    if (major) label(o, sy, 3, Y + 3);
  }
  fs.writeFileSync(dst, PNG.sync.write(o));
  console.log(JSON.stringify({ ok: true, out: path.resolve(dst), width: w, height: h, sourceWindow: [x0, y0, x1, y1], scale }));
} else {
  console.error('usage: imgtool.mjs info IMG... | grid IMG OUT [--step 50] [--x0 --y0 --x1 --y1] [--scale 2]');
  process.exit(1);
}
