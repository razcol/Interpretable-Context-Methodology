// Automated check of context framing and off-target annotations (W8): the annotated reviewer image and an unannotated capture of the SAME clip
// must be pixel-identical inside the target rect rounded outward by 1 px (and inside the 2 px adjacent digits), while the overlay is not empty.
// Prereq: a running browser (node scripts/browser.js start; BCDP_HOME set for a throwaway one). Uses fixtures/framing.html.
// Usage: node fixtures/test-framing.mjs [BASE_URL [OUT_DIR]]   (without BASE_URL it starts fixtures/serve.js on $PORT or 8766)
// Prints one line per check and exits 1 when any check fails.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { PNG } from 'pngjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
let server = null;
let U = process.argv[2];
if (!U) {
  const port = process.env.PORT || '8766';
  server = spawn('node', [path.join(root, 'fixtures/serve.js'), port], { stdio: 'ignore' });
  U = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 40; i++) {
    try {
      if ((await fetch(`${U}/framing`)).ok) break;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 200));
  }
}
const OUT = process.argv[3] || fs.mkdtempSync(path.join(os.tmpdir(), 'bcdp-framing-'));
const SHOTS = path.join(OUT, 'shots');
const RAW = path.join(OUT, 'raw');
fs.mkdirSync(SHOTS, { recursive: true });

let failed = 0;
const report = (ok, label, detail = '') => {
  if (!ok) failed++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}${!ok && detail ? ` (${detail})` : ''}`);
};

function cli(script, args) {
  const r = spawnSync('node', [path.join(root, 'scripts', script), ...args], { encoding: 'utf8', cwd: root, maxBuffer: 64 * 1024 * 1024 });
  let json = null;
  try {
    json = JSON.parse(r.stdout);
  } catch { /* not JSON */ }
  return { code: r.status, json };
}
const shot = (args) => cli('screenshot.js', ['--url', `${U}/framing`, '--out-dir', SHOTS, ...args]);
const box = (selector, extra = {}) => JSON.stringify([{ type: 'box', selector, badge: 1, label: 'note', ...extra }]);

const read = (file) => PNG.sync.read(fs.readFileSync(file));
/** Number of differing pixels in rect (document px) between two clip images with the same clip origin. Exact RGBA comparison. */
function diffIn(a, b, clip, rect) {
  const x0 = Math.max(0, Math.floor(rect.x) - clip.x);
  const y0 = Math.max(0, Math.floor(rect.y) - clip.y);
  const x1 = Math.min(a.width, Math.ceil(rect.x + rect.width) - clip.x);
  const y1 = Math.min(a.height, Math.ceil(rect.y + rect.height) - clip.y);
  let n = 0;
  for (let y = y0; y < y1; y++) {
    for (let x = x0; x < x1; x++) {
      const i = (y * a.width + x) * 4;
      if (a.data[i] !== b.data[i] || a.data[i + 1] !== b.data[i + 1] || a.data[i + 2] !== b.data[i + 2] || a.data[i + 3] !== b.data[i + 3]) n++;
    }
  }
  return n;
}
/** The target rect rounded outward by 1 px. */
const outward = (t) => ({ x: Math.floor(t.x) - 1, y: Math.floor(t.y) - 1, width: Math.ceil(t.x + t.width) + 1 - (Math.floor(t.x) - 1), height: Math.ceil(t.y + t.height) + 1 - (Math.floor(t.y) - 1) });
const rectArg = (c) => `${c.x},${c.y},${c.width},${c.height}`;
const first = (r) => (r.json && r.json.screenshots ? r.json.screenshots[0] : null);

async function rectOf(selector) {
  const expr = `(r => ({ x: r.left + window.scrollX, y: r.top + window.scrollY, width: r.width, height: r.height }))(document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect())`;
  const r = cli('interact.js', ['--fresh-context', '--url', `${U}/framing`, '--steps', JSON.stringify([{ action: 'eval', expression: expr }])]);
  return r.json.results[1].value;
}

try {
  // ---- 1. #star: 9.2 x 23.4 px at a fractional y, digits 2 px to its left
  const tinyA = shot(['--selector', '#star', '--context', 'auto', '--twin-out', RAW, '--name', 'tiny', '--annotations', box('#star', { label: 'asterisk' })]);
  const a = first(tinyA);
  report(tinyA.code === 0 && a && a.annotations[0].applied === true && a.annotations[0].form === 'callout', 'tiny: applied as callout', JSON.stringify(a && a.annotations));
  const star = a.capture.target;
  report(Number.isInteger(star.y) === false && star.width === 9.2 && star.height === 23.4, 'tiny: fractional 9.2 x 23.4 target', JSON.stringify(star));
  report(a.twin.path === path.join(RAW, 'tiny__1280x800__tight.png') && fs.existsSync(a.twin.path), 'tiny: tight twin at raw/<name>__<W>x<H>__tight.png');
  const tinyRef = shot(['--selector', '#star', '--context-rect', rectArg(a.capture.clip), '--name', 'tinyref']);
  const ref = first(tinyRef);
  report(tinyRef.code === 0 && ref.image.width === a.image.width && ref.image.height === a.image.height, 'tiny: unannotated replay has the same clip size');
  const ia = read(a.path);
  const ir = read(ref.path);
  const digits = await rectOf('#digits');
  const gap = star.x - (digits.x + digits.width);
  report(Math.abs(gap - 2) < 0.01, 'tiny: digits end 2 px before the asterisk', `gap ${gap}`);
  const dTarget = diffIn(ia, ir, a.capture.clip, outward(star));
  const dDigits = diffIn(ia, ir, a.capture.clip, digits);
  const dAll = diffIn(ia, ir, a.capture.clip, { x: a.capture.clip.x, y: a.capture.clip.y, width: a.image.width, height: a.image.height });
  report(dTarget === 0, 'tiny: diffPixels === 0 inside target rounded outward by 1 px', `diffPixels ${dTarget}`);
  report(dDigits === 0, 'tiny: diffPixels === 0 inside the adjacent digits', `diffPixels ${dDigits}`);
  report(dAll > 0, 'tiny: overlay is not empty outside the keep-out', `diffPixels ${dAll}`);
  // Detector sanity: the old tight annotated call does draw on the target.
  const old = shot(['--selector', '#star', '--name', 'tinyold', '--annotations', box('#star', { label: 'asterisk' })]);
  const iold = read(first(old).path);
  const itwin = read(a.twin.path);
  report(iold.width === itwin.width && iold.height === itwin.height && diffIn(iold, itwin, { x: 0, y: 0 }, { x: 0, y: 0, width: itwin.width, height: itwin.height }) > 0, 'tiny: the pre-W8 tight annotated shot does draw on the target (detector sanity)');
  // Unlabeled narrow callout (pointer + shaft) and tight 30px top margin with badge (header-phone regression).
  const tinyNoLabel = shot(['--selector', '#star', '--context-rect', rectArg(a.capture.clip), '--name', 'tinynolabel', '--annotations', JSON.stringify([{ type: 'box', selector: '#star' }])]);
  const nl = first(tinyNoLabel);
  const inl = read(nl.path);
  report(tinyNoLabel.code === 0 && nl && nl.annotations[0].applied === true && nl.annotations[0].form === 'callout', 'tiny-unlabeled: applied as callout', JSON.stringify(nl && nl.annotations));
  report(diffIn(inl, ir, a.capture.clip, outward(star)) === 0 && diffIn(inl, ir, a.capture.clip, digits) === 0 && diffIn(inl, ir, a.capture.clip, { x: a.capture.clip.x, y: a.capture.clip.y, width: nl.image.width, height: nl.image.height }) > 0, 'tiny-unlabeled: off-target pointer leaves target and digits untouched');
  const tightClip = { x: Math.floor(star.x) - 40, y: Math.floor(star.y) - 31, width: 120, height: 84 };
  const tinyTight = shot(['--selector', '#star', '--context-rect', rectArg(tightClip), '--name', 'tinytight', '--annotations', JSON.stringify([{ type: 'box', selector: '#star', badge: 4 }])]);
  const tt = first(tinyTight);
  report(tinyTight.code === 0 && tt && tt.annotations[0].applied === true && tt.annotations[0].form === 'callout', 'tiny-tight-margin: 30px top margin fits badge + pointer', JSON.stringify(tt && tt.annotations));

  // ---- 2. #normal-card with padding 0
  const cardA = shot(['--selector', '#normal-card', '--context', 'auto', '--twin-out', RAW, '--name', 'card', '--annotations', box('#normal-card', { badge: 2, label: 'card', padding: 0 })]);
  const c = first(cardA);
  const m = c.capture.margins;
  report(cardA.code === 0 && c.annotations[0].applied === true && c.annotations[0].form === 'box', 'card: applied as box', JSON.stringify(c && c.annotations));
  report(c.capture.source === 'auto' && Object.entries(m).every(([side, v]) => v >= 28 || c.capture.clamped[side]), 'card: margins >= 28 px (or clamped)', JSON.stringify(m));
  const cardRef = shot(['--selector', '#normal-card', '--context-rect', rectArg(c.capture.clip), '--name', 'cardref']);
  const cr = first(cardRef);
  const dCard = diffIn(read(c.path), read(cr.path), c.capture.clip, outward(c.capture.target));
  report(dCard === 0, 'card: diffPixels === 0 inside card rounded outward by 1 px (padding 0 clamped)', `diffPixels ${dCard}`);

  // ---- 3. --context-rect replays the stage 03b rect: same size, same pixels when unannotated
  const base = shot(['--selector', '#normal-card', '--context', 'auto', '--twin-out', RAW, '--name', 'cardbase']);
  const b = first(base);
  report(base.code === 0 && !('annotations' in b) && b.capture.clip && b.twin, 'baseline: --context auto without annotations gives capture + twin');
  const replay = shot(['--selector', '#normal-card', '--context-rect', rectArg(b.capture.clip), '--twin-out', RAW, '--name', 'cardreplay', '--annotations', box('#normal-card', { badge: 2, label: 'card' })]);
  const r1 = first(replay);
  report(replay.code === 0 && r1.capture.source === 'rect' && r1.image.width === b.image.width && r1.image.height === b.image.height, 'replay: --context-rect gives the baseline PNG size', `${r1 && r1.image.width}x${r1 && r1.image.height} vs ${b.image.width}x${b.image.height}`);
  const replayClean = shot(['--selector', '#normal-card', '--context-rect', rectArg(b.capture.clip), '--name', 'cardreplayclean']);
  const rc = first(replayClean);
  report(diffIn(read(rc.path), read(b.path), b.capture.clip, { x: b.capture.clip.x, y: b.capture.clip.y, width: b.image.width, height: b.image.height }) === 0, 'replay: unannotated replay is pixel-identical to the baseline');
  const fixed = shot(['--selector', '#normal-card', '--context', '40', '--name', 'cardfixed']);
  report(fixed.code === 0 && first(fixed).capture.source === 'fixed' && first(fixed).image.width >= 180 + 80 - 2, 'fixed: --context 40 clips 40 px around the target');

  // ---- 4. document edge
  const edgeA = shot(['--selector', '#edge-target', '--context', 'auto', '--twin-out', RAW, '--name', 'edge', '--annotations', JSON.stringify([{ type: 'box', selector: '#edge-target', badge: 1, label: 'edge' }])]);
  const e = first(edgeA);
  report(edgeA.code === 0 && e.capture.clamped.top === true && e.capture.clamped.left === true && e.annotations[0].applied === true, 'edge: clamped top/left and still applied (label on a side with room)', JSON.stringify(e && e.capture.clamped));
  const edgeRef = shot(['--selector', '#edge-target', '--context-rect', rectArg(e.capture.clip), '--name', 'edgeref']);
  const dEdge = diffIn(read(e.path), read(first(edgeRef).path), e.capture.clip, outward(e.capture.target));
  report(dEdge === 0, 'edge: diffPixels === 0 inside #edge-target rounded outward by 1 px', `diffPixels ${dEdge}`);
  const zero = shot(['--selector', '#edge-target', '--context-rect', '0,0,40,24', '--name', 'edgezero', '--annotations', JSON.stringify([{ type: 'box', selector: '#edge-target', badge: 1, label: 'edge' }])]);
  const z = first(zero);
  report(zero.code === 0 && z.annotations[0].applied === false && /margin/i.test(z.annotations[0].reason), 'edge: zero margin gives applied:false with a margin reason', JSON.stringify(z && z.annotations));
  const zeroRef = shot(['--selector', '#edge-target', '--context-rect', '0,0,40,24', '--name', 'edgezeroref']);
  const dZero = diffIn(read(z.path), read(first(zeroRef).path), { x: 0, y: 0 }, { x: 0, y: 0, width: 40, height: 24 });
  report(dZero === 0, 'edge: nothing drawn when the margin cannot hold the label', `diffPixels ${dZero}`);

  // ---- 5. --shots: top-level --context and --twin-out are defaults
  const multi = shot(['--shots', JSON.stringify([{ name: 'ms1', selector: '#star', annotations: [{ type: 'box', selector: '#star', badge: 1 }] }, { name: 'ms2', selector: '#normal-card' }, { name: 'ms3' }]), '--context', 'auto', '--twin-out', RAW]);
  const sh = multi.json && multi.json.screenshots;
  report(multi.code === 0 && sh.length === 3 && sh[0].capture && sh[1].capture && !sh[2].capture && sh[0].twin && sh[1].twin && sh[2].twin && fs.existsSync(path.join(RAW, 'ms1__1280x800__tight.png')), '--shots: context default applies to selector shots, twin to every shot', JSON.stringify(sh && sh.map((x) => Object.keys(x))));
  const dup = shot(['--shots', JSON.stringify([{ name: 'same', selector: '#star' }, { name: 'same', selector: '#normal-card' }]), '--twin-out', RAW]);
  report(dup.code === 1 && dup.json.error.code === 'USAGE', '--shots: two shots writing one twin path are USAGE', `exit ${dup.code}`);

  // ---- 6. interact.js
  const iA = cli('interact.js', ['--fresh-context', '--url', `${U}/framing`, '--out-dir', SHOTS, '--twin-out', RAW, '--steps', JSON.stringify([{ action: 'screenshot', name: 'row1__1280x800', selector: '#star', context: 'auto', annotations: [{ type: 'box', selector: '#star', badge: 1 }] }])]);
  const ir1 = iA.json && iA.json.results[1];
  report(iA.code === 0 && ir1.capture && ir1.capture.clip && ir1.annotations[0].applied === true && fs.existsSync(path.join(RAW, 'row1__1280x800__tight.png')), 'interact: capture + twin raw/row1__1280x800__tight.png', JSON.stringify(iA.json && iA.json.error));
  const iRef = cli('interact.js', ['--fresh-context', '--url', `${U}/framing`, '--out-dir', SHOTS, '--steps', JSON.stringify([{ action: 'screenshot', name: 'row1ref', selector: '#star', contextRect: ir1.capture.clip }])]);
  const dI = diffIn(read(ir1.file.path), read(iRef.json.results[1].file.path), ir1.capture.clip, outward(ir1.capture.target));
  report(dI === 0, 'interact: diffPixels === 0 inside #star rounded outward by 1 px', `diffPixels ${dI}`);
  const iBad = cli('interact.js', ['--steps', JSON.stringify([{ action: 'click', selector: '#star', context: 'auto' }])]);
  report(iBad.code === 1 && iBad.json.error.code === 'USAGE', 'interact: framing key on a non-screenshot step is USAGE');

  // ---- 7. CLI validation: USAGE, exit 1
  const usage = (name, args) => report(shot(args).code === 1, `usage: ${name}`);
  usage('--context-min 20', ['--context-min', '20', '--context', 'auto', '--selector', '#star']);
  usage('--context without --selector', ['--context', 'auto']);
  usage('--context with --context-rect', ['--context', 'auto', '--context-rect', '0,0,100,100', '--selector', '#star']);
  usage('--context-min 200 --context-max 100', ['--context-min', '200', '--context-max', '100', '--context', 'auto', '--selector', '#star']);
  usage('--context with --full-page', ['--context', 'auto', '--full-page']);
  usage('--context 601', ['--context', '601', '--selector', '#star']);
  usage('--context-min without --context', ['--context-min', '40', '--selector', '#star']);
  usage('--context-rect with bad numbers', ['--context-rect', '0,0,0,10', '--selector', '#star']);
  usage('--context-rect with --shots', ['--context-rect', '0,0,10,10', '--shots', '[{"name":"x","selector":"#star"}]']);
} finally {
  if (server) server.kill();
}
console.log(failed ? `${failed} check(s) failed` : 'all framing checks passed');
process.exit(failed ? 1 : 0);
