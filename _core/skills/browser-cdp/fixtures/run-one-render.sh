#!/usr/bin/env bash
# Checks the one-render features of screenshot.js and measure.js: the sequential default, opt-in concurrent viewport loads (width at mount, cache off, cap),
# several rows from one load (--shots), --ready, and the blank-capture guard (retake, exit 12, allowBlank, interact.js). Uses fixtures/render-serve.js, never a real site.
# Prereq: a throwaway browser: BCDP_HOME=<tmp dir> node scripts/browser.js start --port <free port>  (BCDP_HOME must be set).
# Usage: BCDP_HOME=... PORT=<free port> OLD=<copy of scripts from before this change> bash fixtures/run-one-render.sh [OUT_DIR]
# OLD (optional) is a copy of the browser-cdp folder at the base commit; it enables the pixel-equality check S2.
# Prints one line per check and exits 1 when any check fails.
set -u
cd "$(dirname "$0")/.."
: "${BCDP_HOME:?set BCDP_HOME to the throwaway browser home, never the shared default}"
: "${PORT:?set PORT to a free port for the fixture server}"
OLD="${OLD:-}"
OUT="${1:-$(mktemp -d)}"
mkdir -p "$OUT"
U="http://127.0.0.1:$PORT"
fail=0
node fixtures/render-serve.js "$PORT" > "$OUT/render-serve.log" 2>&1 &
SERVER_PID=$!
cleanup() { kill "$SERVER_PID" 2>/dev/null; rm -f "$BCDP_HOME/headedfake.json"; }
trap cleanup EXIT
for _ in $(seq 1 25); do curl -fs -o /dev/null "$U/log" && break; sleep 0.2; done
curl -fs -o /dev/null "$U/log" || { echo "FAIL fixture server did not start"; exit 1; }

pass() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fail=1; }
jget() { node -e 'const j=JSON.parse(require("fs").readFileSync(process.argv[1],"utf8"));const v=eval(process.argv[2]);process.stdout.write(String(v))' "$1" "$2" 2>/dev/null; }
expect() { # expect NAME WANT_EXIT cmd...
  local name="$1" want="$2"; shift 2
  "$@" > "$OUT/$name.json" 2>&1
  local got=$?
  if [ "$got" = "$want" ]; then pass "$name (exit $got)"; else bad "$name (exit $got, want $want)"; fi
}
check() { if [ "$(jget "$2" "$3")" = "true" ]; then pass "$1"; else bad "$1 ($3)"; fi; }
reset() { curl -fs -X POST "$U/reset"; }
getlog() { sleep 0.5; curl -fs "$U/log" > "$OUT/$1.log.json"; } # the page beacon arrives up to ~200 ms after load
same() { # same NAME RESULT_A DIR_A RESULT_B DIR_B: the two stdout JSONs are equal once the out dirs are made equal
  if diff -q <(sed "s#$OUT/$3#$OUT/X#g" "$OUT/$2.json") <(sed "s#$OUT/$5#$OUT/X#g" "$OUT/$4.json") > /dev/null; then pass "$1"; else bad "$1"; fi
}
now_ms() { echo $(( $(date +%s%N) / 1000000 )); }
VP3=375x812,768x1024,1440x900
NOCACHE='j.requests.filter((r)=>r.path==="/render"||r.path==="/asset.css").every((r)=>r.cacheControl==="no-cache"&&r.pragma==="no-cache")'

echo "== (1) viewports of one URL load one after the other by default; --concurrency 2 to 6 loads them at the same time, each at its own width, cache off"
reset
expect r1-screenshot 0 node scripts/screenshot.js --url "$U/render?delay=1500" --viewports $VP3 --name conc --concurrency 3 --out-dir "$OUT/r1"
getlog r1
check r1-one-load-per-width-all-at-once "$OUT/r1.log.json" 'j.counts.render===3 && j.maxInFlight.render===3'
check r1-cache-disabled-on-every-request "$OUT/r1.log.json" "$NOCACHE"
check r1-width-read-at-mount "$OUT/r1.log.json" 'JSON.stringify(j.beacons.map((b)=>b.w).sort((a,b)=>a-b))==="[375,768,1440]"'
check r1-tabs-visible-and-rendering "$OUT/r1.log.json" 'j.beacons.length===3 && j.beacons.every((b)=>b.vis==="visible"&&b.raf>2)'
check r1-results-in-viewport-order "$OUT/r1-screenshot.json" 'j.screenshots.map((s)=>s.image.width+"x"+s.image.height).join()==="375x812,768x1024,1440x900"'
expect r2-screenshot 0 node scripts/screenshot.js --url "$U/render?delay=1500" --viewports $VP3 --name conc --concurrency 3 --out-dir "$OUT/r2"
getlog r2
check r2-no-asset-served-from-cache "$OUT/r2.log.json" 'j.counts.asset===6 && j.counts.render===6'
reset
expect r3-screenshot 0 node scripts/screenshot.js --url "$U/render?delay=1500" --viewports $VP3 --name conc --concurrency 1 --out-dir "$OUT/r3"
getlog r3
check r3-concurrency-1-is-sequential "$OUT/r3.log.json" 'j.maxInFlight.render===1 && j.counts.render===3'
same r3-output-does-not-depend-on-concurrency r1-screenshot r1 r3-screenshot r3
reset
expect r3b-default-screenshot 0 node scripts/screenshot.js --url "$U/render?delay=1500" --viewports $VP3 --name conc --out-dir "$OUT/r3b"
getlog r3b
check r3b-default-is-sequential "$OUT/r3b.log.json" 'j.maxInFlight.render===1 && j.counts.render===3'
same r3b-default-matches-r1 r1-screenshot r1 r3b-default-screenshot r3b
VP5=320x600,375x812,768x1024,1100x800,1440x900
reset
expect r4-default-cap-is-1 0 node scripts/screenshot.js --url "$U/render?delay=300" --viewports $VP5 --out-dir "$OUT/r4"
getlog r4
check r4-default-cap-is-1-check "$OUT/r4.log.json" 'j.counts.render===5 && j.maxInFlight.render===1'
reset
expect r4-cap-3 0 node scripts/screenshot.js --url "$U/render?delay=1200" --viewports $VP5 --concurrency 3 --out-dir "$OUT/r4"
getlog r4a
check r4-concurrency-3-runs-3-at-once "$OUT/r4a.log.json" 'j.counts.render===5 && j.maxInFlight.render===3'
reset
expect r4-cap-5 0 node scripts/screenshot.js --url "$U/render?delay=1200" --viewports $VP5 --concurrency 5 --out-dir "$OUT/r4"
getlog r4b
check r4-concurrency-5-runs-5-at-once "$OUT/r4b.log.json" 'j.maxInFlight.render===5'
for bad_n in 0 7 x 2.5; do expect "r4-concurrency-$bad_n-is-usage" 1 node scripts/screenshot.js --url "$U/render" --concurrency "$bad_n" --out-dir "$OUT/r4"; done
# a headed browser is one-at-a-time: a state file that says headed, pointing at the same browser
PORT_CDP=$(node -e 'console.log(JSON.parse(require("fs").readFileSync(process.argv[1]+"/default.json","utf8")).port)' "$BCDP_HOME")
echo "{\"pid\":$$,\"port\":$PORT_CDP,\"profile\":\"headedfake\",\"headed\":true}" > "$BCDP_HOME/headedfake.json"
reset
expect r5-headed-profile 0 node scripts/screenshot.js --profile headedfake --url "$U/render?delay=300" --viewports $VP3 --concurrency 3 --out-dir "$OUT/r5"
getlog r5
check r5-headed-gets-one-at-a-time "$OUT/r5.log.json" 'j.maxInFlight.render===1 && j.counts.render===3'
rm -f "$BCDP_HOME/headedfake.json"
reset
expect r6-measure 0 node scripts/measure.js --url "$U/render?delay=1500" --viewports 1920x1080,1440x900,1100x800 --selector '#b' --name m --concurrency 3 --out-dir "$OUT/r6"
getlog r6
check r6-measure-all-at-once "$OUT/r6.log.json" 'j.counts.render===3 && j.maxInFlight.render===3'
check r6-measure-cache-disabled "$OUT/r6.log.json" "$NOCACHE"
check r6-measure-widths "$OUT/r6.log.json" 'JSON.stringify(j.beacons.map((b)=>b.w).sort((a,b)=>a-b))==="[1100,1440,1920]"'
reset
expect r6b-measure-concurrency-1 0 node scripts/measure.js --url "$U/render?delay=300" --viewports 1920x1080,1440x900,1100x800 --selector '#b' --name m --concurrency 1 --out-dir "$OUT/r6b"
getlog r6b
check r6b-measure-sequential "$OUT/r6b.log.json" 'j.maxInFlight.render===1'
reset
expect r6c-measure-default 0 node scripts/measure.js --url "$U/render?delay=300" --viewports 1920x1080,1440x900,1100x800 --selector '#b' --name m --out-dir "$OUT/r6c"
getlog r6c
check r6c-measure-default-is-sequential "$OUT/r6c.log.json" 'j.maxInFlight.render===1 && j.counts.render===3'
same r6-measure-output-does-not-depend-on-concurrency r6b-measure-concurrency-1 r6b r6c-measure-default r6c

echo "== (2) several rows from one load per width (--shots)"
SHOTS='[{"name":"row1","selector":"#a"},{"name":"row2","selector":"#b","annotations":[{"type":"box","selector":"#b","badge":2}]},{"name":"row3","selector":"#tall"},{"name":"row4"},{"name":"row5","fullPage":true},{"name":"row6","selector":"#c","viewports":["1440x900"]}]'
reset
expect s1-shots 0 node scripts/screenshot.js --url "$U/render" --viewports 375x812,1440x900 --out-dir "$OUT/s1" --shots "$SHOTS"
getlog s1
check s1-one-load-per-width "$OUT/s1.log.json" 'j.counts.render===2'
check s1-eleven-captures-in-shot-then-viewport-order "$OUT/s1-shots.json" 'j.screenshots.map((s)=>s.name+"@"+s.viewport).join()==="row1@375x812,row1@1440x900,row2@375x812,row2@1440x900,row3@375x812,row3@1440x900,row4@375x812,row4@1440x900,row5@375x812,row5@1440x900,row6@1440x900"'
check s1-file-names-match-one-call-per-row "$OUT/s1-shots.json" 'j.screenshots.map((s)=>require("path").basename(s.path)).join()==="row1__375x812__sel-a.png,row1__1440x900__sel-a.png,row2__375x812__sel-b.png,row2__1440x900__sel-b.png,row3__375x812__sel-tall.png,row3__1440x900__sel-tall.png,row4__375x812.png,row4__1440x900.png,row5__375x812__full.png,row5__1440x900__full.png,row6__1440x900__sel-c.png"'
check s1-annotations-only-on-row2 "$OUT/s1-shots.json" 'j.screenshots.every((s)=>s.name==="row2"?(s.annotations.length===1&&s.annotations[0].applied===true):!("annotations" in s))'
check s1-pages "$OUT/s1-shots.json" 'j.pages.length===2 && j.pages.every((p)=>p.status===200&&p.networkSettled===true)'
check s1-images-have-size "$OUT/s1-shots.json" 'j.screenshots.every((s)=>s.image.width>0&&s.bytes>0&&/^[0-9a-f]{64}$/.test(s.sha256))'
echo "$SHOTS" > "$OUT/shots.json"
expect s1b-shots-file 0 node scripts/screenshot.js --url "$U/render" --viewports 375x812,1440x900 --out-dir "$OUT/s1b" --shots-file "$OUT/shots.json"
check s1b-shots-file-same-hashes "$OUT/s1b-shots-file.json" "JSON.stringify(j.screenshots.map((s)=>s.sha256))===JSON.stringify($(jget "$OUT/s1-shots.json" 'JSON.stringify(j.screenshots.map((s)=>s.sha256))'))"
if [ -n "$OLD" ]; then
  # the same rows, one old-style call (one page load) per row: the pixels must be the same
  O="node $OLD/scripts/screenshot.js --url $U/render --out-dir $OUT/s2"
  $O --viewports 375x812,1440x900 --selector '#a' --name row1 > "$OUT/s2-row1.json"
  $O --viewports 375x812,1440x900 --selector '#b' --name row2 --annotations '[{"type":"box","selector":"#b","badge":2}]' > "$OUT/s2-row2.json"
  $O --viewports 375x812,1440x900 --selector '#tall' --name row3 > "$OUT/s2-row3.json"
  $O --viewports 375x812,1440x900 --name row4 > "$OUT/s2-row4.json"
  $O --viewports 375x812,1440x900 --full-page --name row5 > "$OUT/s2-row5.json"
  $O --viewports 1440x900 --selector '#c' --name row6 > "$OUT/s2-row6.json"
  eq=0
  for f in $(jget "$OUT/s1-shots.json" 'j.screenshots.map((s)=>s.path).join(" ")'); do
    [ "$(sha256sum < "$f")" = "$(sha256sum < "$OUT/s2/$(basename "$f")")" ] && eq=$((eq+1)) || echo "     differs: $(basename "$f")"
  done
  if [ "$eq" = 11 ]; then pass "s2-one-load-pixels-equal-one-load-per-row (11 of 11)"; else bad "s2-one-load-pixels-equal-one-load-per-row ($eq of 11)"; fi
else
  echo "skip s2 (set OLD to compare against one old-style load per row)"
fi
reset
expect s3-one-bad-row 4 node scripts/screenshot.js --url "$U/render" --viewports 375x812,1440x900 --timeout 2000 --out-dir "$OUT/s3" --shots "${SHOTS%]},{\"name\":\"row7\",\"selector\":\"#nope\"}]"
getlog s3
check s3-failed-lists-row7-at-both-widths "$OUT/s3-one-bad-row.json" 'j.error.code==="ELEMENT_NOT_FOUND"&&j.error.details.failed.map((f)=>f.name+"@"+f.viewport).join()==="row7@375x812,row7@1440x900"'
check s3-other-rows-still-captured "$OUT/s3-one-bad-row.json" 'j.error.details.screenshots.length===11 && j.error.details.screenshots.every((s)=>require("fs").existsSync(s.path))'
check s3-still-one-load-per-width "$OUT/s3.log.json" 'j.counts.render===2'
S=(node scripts/screenshot.js --url "$U/render" --out-dir "$OUT/s4")
expect s4-shots-with-selector 1 "${S[@]}" --shots '[{"name":"a"}]' --selector '#a'
expect s4-shots-with-name 1 "${S[@]}" --shots '[{"name":"a"}]' --name x
expect s4-shots-with-full-page 1 "${S[@]}" --shots '[{"name":"a"}]' --full-page
expect s4-shots-with-annotations 1 "${S[@]}" --shots '[{"name":"a"}]' --annotations '[]'
expect s4-shots-and-shots-file 1 "${S[@]}" --shots '[{"name":"a"}]' --shots-file "$OUT/shots.json"
expect s4-invalid-json 1 "${S[@]}" --shots '[{'
expect s4-empty-array 1 "${S[@]}" --shots '[]'
expect s4-not-an-array 1 "${S[@]}" --shots '{"name":"a"}'
expect s4-unknown-key 1 "${S[@]}" --shots '[{"name":"a","sel":"#a"}]'
expect s4-selector-and-full-page 1 "${S[@]}" --shots '[{"name":"a","selector":"#a","fullPage":true}]'
expect s4-duplicate-file 1 "${S[@]}" --shots '[{"name":"a"},{"name":"a"}]'
expect s4-name-escapes-out-dir 1 "${S[@]}" --shots '[{"name":"../x"}]'
expect s4-missing-name 1 "${S[@]}" --shots '[{"selector":"#a"}]'
expect s4-shot-viewport-not-listed 1 "${S[@]}" --viewports 375x812 --shots '[{"name":"a","viewports":["1440x900"]}]'
expect s4-duplicate-viewports 1 "${S[@]}" --viewports 375x812,375x812 --shots '[{"name":"a"}]'
expect s4-bad-annotation 1 "${S[@]}" --shots '[{"name":"a","annotations":[{"type":"nope"}]}]'
expect s4-measure-has-no-shots 1 node scripts/measure.js --url "$U/render" --out-dir "$OUT/s4" --shots '[{"name":"a"}]'
[ ! -e "$OUT/s4/../x__1280x800.png" ] && pass "s4-nothing-written-outside-out-dir" || bad "s4-nothing-written-outside-out-dir"

echo "== default timeout: 60000 ms when several viewport pages run at once (--concurrency 2 or more), else 30000 ms (so 30000 ms by default now) (a page that answers after 31.5 s; about 100 s)"
SLOW="$U/render?delay=31500"
# Chrome allows 6 connections per host for all tabs together, so a call that holds 3 requests open is run with at most one
# lone-viewport call beside it (3 + 1 + 1 connections), else the later requests would queue behind the 31.5 s ones.
BG_PIDS=()
bg() { local name="$1"; shift; ( "$@" > "$OUT/$name.json" 2>&1; echo $? > "$OUT/$name.exit" ) & BG_PIDS+=($!); }
bgwait() { wait "${BG_PIDS[@]}"; BG_PIDS=(); } # not a bare wait: that would also wait for the fixture server
bg t1-screenshot node scripts/screenshot.js --url "$SLOW" --viewports $VP3 --name t1 --concurrency 3 --out-dir "$OUT/t1"
bg t2-lone-viewport node scripts/screenshot.js --url "$SLOW" --viewports 375x812 --name t2 --out-dir "$OUT/t2"
bg t2-same-width-twice node scripts/screenshot.js --url "$SLOW" --viewports 375x812,375x812 --name t2b --out-dir "$OUT/t2"
bgwait
bg t1-measure node scripts/measure.js --url "$SLOW" --viewports 1920x1080,1440x900,1100x800 --name t1 --concurrency 3 --out-dir "$OUT/t1"
bg t2-concurrency-1 node scripts/screenshot.js --url "$SLOW" --viewports $VP3 --concurrency 1 --name t2c --out-dir "$OUT/t2"
bg t2-default-concurrency-1 node scripts/screenshot.js --url "$SLOW" --viewports $VP3 --name t2d --out-dir "$OUT/t2"
bgwait
bg t1-shots node scripts/screenshot.js --url "$SLOW" --viewports $VP3 --concurrency 3 --out-dir "$OUT/t1" --shots '[{"name":"t1s"}]'
bg t3-explicit-timeout node scripts/screenshot.js --url "$U/render?delay=5000" --viewports 375x812,768x1024 --timeout 3000 --name t3 --out-dir "$OUT/t3"
bgwait
want_exit() { if [ "$(cat "$OUT/$1.exit")" = "$2" ]; then pass "$1 (exit $2)"; else bad "$1 (exit $(cat "$OUT/$1.exit"), want $2)"; fi; }
for n in t1-screenshot t1-measure t1-shots; do want_exit $n 0; done
for n in t2-lone-viewport t2-concurrency-1 t2-default-concurrency-1 t2-same-width-twice; do
  want_exit $n 5
  check "$n-gives-up-at-30000" "$OUT/$n.json" 'j.error.code==="TIMEOUT"&&/exceeded 30000ms/.test(j.error.message)'
done
want_exit t3-explicit-timeout 5
check t3-explicit-timeout-wins "$OUT/t3-explicit-timeout.json" '/exceeded 3000ms/.test(j.error.message)'

echo "== --ready"
T0=$(now_ms); expect w1-idle-wait 0 node scripts/screenshot.js --url "$U/render?late=800&poll=6000" --selector '#late' --name w1 --out-dir "$OUT/w1"; T1=$(now_ms)
expect w1-ready 0 node scripts/screenshot.js --url "$U/render?late=800&poll=6000" --selector '#late' --ready '#late' --name w1r --out-dir "$OUT/w1"; T2=$(now_ms)
echo "     wall: idle wait $((T1-T0)) ms, --ready $((T2-T1)) ms"
[ $(( (T1-T0) - (T2-T1) )) -ge 3000 ] && pass "w1-ready-is-3s-or-more-faster" || bad "w1-ready-is-3s-or-more-faster"
check w1-ready-entry "$OUT/w1-ready.json" 'j.screenshots[0].networkSettled===null && j.screenshots[0].ready==="#late"'
check w1-without-ready-keys-unchanged "$OUT/w1-idle-wait.json" 'Object.keys(j.screenshots[0]).join()==="viewport,path,bytes,sha256,image,networkSettled"'
T0=$(now_ms); expect w2-ready-waits-for-image 0 node scripts/screenshot.js --url "$U/render?late=100&img=2500" --selector '#late' --ready '#late' --name w2 --out-dir "$OUT/w2"; T1=$(now_ms)
[ $((T1-T0)) -ge 2400 ] && pass "w2-ready-waited-for-the-image ($((T1-T0)) ms)" || bad "w2-ready-waited-for-the-image ($((T1-T0)) ms)"
expect w3-ready-never-appears 4 node scripts/screenshot.js --url "$U/render" --ready '#nope' --timeout 2000 --out-dir "$OUT/w3"
expect w3-ready-never-visible 5 node scripts/screenshot.js --url "$U/render?late=100&hidden=1" --ready '#late' --timeout 2000 --out-dir "$OUT/w3"
check w3-timeout-names-selector "$OUT/w3-ready-never-visible.json" 'j.error.code==="TIMEOUT"&&j.error.details.selector==="#late"'
expect w3-ready-and-wait-for 1 node scripts/screenshot.js --url "$U/render" --ready '#a' --wait-for '#b' --out-dir "$OUT/w3"
expect w4-measure-ready 0 node scripts/measure.js --url "$U/render?late=800&poll=6000" --ready '#late' --viewports 1440x900 --selector '#late' --out-dir "$OUT/w4"

echo "== (3) blank-capture guard: retake, exit 12, other viewports finish, allowBlank, interact.js"
has() { for f in "$@"; do [ -e "$f" ] || return 1; done; } # has FILE...
noleak() { ! grep -q "$1" "${@:2}"; } # noleak SECRET FILE...
tcheck() { if "${@:2}"; then pass "$1"; else bad "$1"; fi; } # tcheck NAME cmd...
B=scripts
expect b0-corpus 0 node fixtures/test-blank-corpus.mjs
reset
expect b1-blankfirst-1-recovers 0 node $B/screenshot.js --url "$U/render?blankfirst=1&secret=topsecret" --viewports 1440x900 --selector '#target' --name bf1 --out-dir "$OUT/b1"
check b1-retake-recorded "$OUT/b1-blankfirst-1-recovers.json" 'j.screenshots[0].retake.tries===2 && j.screenshots[0].retake.recovered===true'
tcheck b1-try1-png-and-json-in-blank-dir has "$OUT/b1/blank/bf1__1440x900__try1.png" "$OUT/b1/blank/bf1__1440x900__try1.json"
tcheck b1-query-redacted-in-trace noleak topsecret "$OUT/b1/blank/bf1__1440x900__try1.json"
check b1-trace-says-blank "$OUT/b1/blank/bf1__1440x900__try1.json" 'j.blank===true && j.try===1 && j.retakeMode==="fresh-tab" && /redacted/.test(j.url)'
tcheck b1-recovered-capture-is-in-out-dir has "$OUT/b1/bf1__1440x900__sel-target.png"
reset
expect b2-blankfirst-2-exits-12-other-vp-finishes 12 node $B/screenshot.js --url "$U/render?blankfirst=2&token=abc123" --viewports 375x812,1440x900 --selector '#target' --name bf2 --out-dir "$OUT/b2"
check b2-error-code "$OUT/b2-blankfirst-2-exits-12-other-vp-finishes.json" 'j.error.code==="BLANK_CAPTURE" && j.error.details.failed.length===1 && j.error.details.screenshots.length===1'
for t in 1 2; do
  tcheck "b2-try$t-png-and-json" has "$OUT/b2/blank/bf2__375x812__try$t.png" "$OUT/b2/blank/bf2__375x812__try$t.json"
  tcheck "b2-try$t-query-redacted" noleak abc123 "$OUT/b2/blank/bf2__375x812__try$t.json"
done
tcheck b2-blank-viewport-has-no-capture-file bash -c '[ ! -e "$1" ]' _ "$OUT/b2/bf2__375x812__sel-target.png"
tcheck b2-other-viewport-finished has "$OUT/b2/bf2__1440x900__sel-target.png"
tcheck b2-nothing-in-shots-or-top-level-for-traces bash -c '! ls "$1"/ | grep -q "__try"' _ "$OUT/b2"
reset
expect b2b-no-overwrite 12 node $B/screenshot.js --url "$U/render?blankfirst=2&token=abc123" --viewports 375x812,1440x900 --selector '#target' --name bf2 --out-dir "$OUT/b2"
tcheck b2b-second-run-gets-its-own-prefix has "$OUT/b2/blank/bf2__375x812-2__try1.png" "$OUT/b2/blank/bf2__375x812__try1.png"
expect b3-solid-fails-without-allow-blank 12 node $B/screenshot.js --url "$U/render?solid=1" --viewports 1440x900 --selector '#solid' --name solid --out-dir "$OUT/b3"
expect b3b-solid-passes-with-allow-blank 0 node $B/screenshot.js --url "$U/render?solid=1" --viewports 1440x900 --selector '#solid' --name solid --allow-blank --out-dir "$OUT/b3b"
expect b3c-decorative-passes-without-allow-blank 0 node $B/screenshot.js --url "$U/render?solid=1" --viewports 1440x900 --selector '#decorative' --name deco --out-dir "$OUT/b3c"
tcheck b3c-decorative-has-no-retake bash -c '! grep -q retake "$1"' _ "$OUT/b3c-decorative-passes-without-allow-blank.json"
reset
SH='[{"name":"s1","selector":"#target"},{"name":"s2","selector":"#solid","allowBlank":true}]'
expect b4-shots-blankfirst-1-recovers 0 node $B/screenshot.js --url "$U/render?blankfirst=1&solid=1" --viewports 1440x900 --out-dir "$OUT/b4" --shots "$SH"
check b4-s1-recovered-s2-allowed "$OUT/b4-shots-blankfirst-1-recovers.json" 'j.screenshots.length===2 && j.screenshots[0].name==="s1" && j.screenshots[0].retake.recovered===true && !("retake" in j.screenshots[1])'
reset
expect b4b-shots-blankfirst-2-exits-12 12 node $B/screenshot.js --url "$U/render?blankfirst=2&solid=1" --viewports 1440x900 --out-dir "$OUT/b4b" --shots "$SH"
check b4b-s1-failed-s2-finished "$OUT/b4b-shots-blankfirst-2-exits-12.json" 'j.error.code==="BLANK_CAPTURE" && j.error.details.failed[0].name==="s1" && j.error.details.screenshots.map((s)=>s.name).join()==="s2"'
tcheck b4b-both-pngs-and-traces has "$OUT/b4b/blank/s1__1440x900__try1.png" "$OUT/b4b/blank/s1__1440x900__try2.json"
expect b4c-shots-allow-blank-flag-is-usage 1 node $B/screenshot.js --url "$U/render" --allow-blank --shots '[{"name":"a"}]' --out-dir "$OUT/b4c"
expect b4d-shots-allowblank-must-be-boolean 1 node $B/screenshot.js --url "$U/render" --shots '[{"name":"a","allowBlank":"yes"}]' --out-dir "$OUT/b4d"
reset
expect b5-interact-blankfirst-1 0 node $B/interact.js --url "$U/render?blankfirst=1&tok=xyz" --viewport 1440x900 --out-dir "$OUT/b5" --steps '[{"action":"screenshot","name":"ib1__1440x900","selector":"#target"}]'
check b5-retake-recorded "$OUT/b5-interact-blankfirst-1.json" 'j.results.find((r)=>r.action==="screenshot").retake.recovered===true && j.results.find((r)=>r.action==="screenshot").retake.mode==="fresh-tab"'
tcheck b5-try1-png-and-json has "$OUT/b5/blank/ib1__1440x900__try1.png" "$OUT/b5/blank/ib1__1440x900__try1.json"
tcheck b5-try1-trace-redacted noleak xyz "$OUT/b5/blank/ib1__1440x900__try1.json"
reset
expect b5b-interact-blankfirst-2 12 node $B/interact.js --url "$U/render?blankfirst=2&tok=xyz" --viewport 1440x900 --out-dir "$OUT/b5b" --steps '[{"action":"screenshot","name":"ib2__1440x900","selector":"#target"}]'
check b5b-error-code "$OUT/b5b-interact-blankfirst-2.json" 'j.error.code==="BLANK_CAPTURE" && j.error.details.tries===2 && Array.isArray(j.error.details.steps)'
for t in 1 2; do tcheck "b5b-try$t-png-and-json" has "$OUT/b5b/blank/ib2__1440x900__try$t.png" "$OUT/b5b/blank/ib2__1440x900__try$t.json"; done
tcheck b5b-no-capture-file bash -c '[ ! -e "$1" ]' _ "$OUT/b5b/ib2__1440x900.png"
reset
expect b5c-interact-allowblank 0 node $B/interact.js --url "$U/render?solid=1" --viewport 1440x900 --out-dir "$OUT/b5c" --steps '[{"action":"screenshot","name":"isolid","selector":"#solid","allowBlank":true}]'
expect b5d-interact-solid-without-allowblank 12 node $B/interact.js --url "$U/render?solid=1" --viewport 1440x900 --out-dir "$OUT/b5d" --steps '[{"action":"screenshot","name":"isolid2","selector":"#solid"}]'
expect b5e-interact-allowblank-on-non-screenshot 1 node $B/interact.js --url "$U/render" --viewport 1440x900 --out-dir "$OUT/b5e" --steps '[{"action":"press","key":"Tab","allowBlank":true}]'
exit $fail
