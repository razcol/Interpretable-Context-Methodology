#!/usr/bin/env bash
# Old CLI calls of screenshot.js and measure.js must give the same output after the one-render change.
# Runs every case once with the scripts of a base copy (OLD_DIR) and once with this folder's scripts, on the same browser and
# fixtures, then compares the exit code and the stdout JSON (keys, key order, values, file names, PNG sha256 and byte counts).
# Prereq: a throwaway browser: BCDP_HOME=<tmp dir> node scripts/browser.js start --port <free port>  (BCDP_HOME must be set).
# Usage: BCDP_HOME=... PORT=<free port for fixtures/serve.js> bash fixtures/run-compat.sh OLD_DIR [OUT_DIR]
# OLD_DIR is a copy of the browser-cdp folder before the change, e.g. git archive <base> _core/skills/browser-cdp | tar -x -C TMP,
# with node_modules linked in. Prints one line per case and exits 1 when any case differs.
set -u
cd "$(dirname "$0")/.."
: "${BCDP_HOME:?set BCDP_HOME to the throwaway browser home, never the shared default}"
: "${PORT:?set PORT to a free port for the fixture server}"
OLD_DIR="${1:?usage: run-compat.sh OLD_DIR [OUT_DIR]}"
OUT="${2:-$(mktemp -d)}"
NEW_DIR="$(pwd)"
mkdir -p "$OUT/old" "$OUT/new"
F="file://$NEW_DIR/fixtures"
H="http://127.0.0.1:$PORT"
fail=0
node fixtures/serve.js "$PORT" > "$OUT/serve.log" 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null' EXIT
for _ in $(seq 1 25); do curl -fs -o /dev/null "$H/" && break; sleep 0.2; done
curl -fs -o /dev/null "$H/" || { echo "FAIL fixture server did not start"; exit 1; }

ANN='[{"type":"box","selector":"#form","badge":1,"label":"sign-in form"},{"type":"arrow","to":"#submit","label":"submit here"},{"type":"badge","selector":"h1","text":"H","position":"top-right"},{"type":"box","rect":{"x":420,"y":40,"width":120,"height":60},"color":"#2563eb"}]'
echo "$ANN" > "$OUT/ann.json"

# The one expected difference: the list of allowed options in an "Unknown option" error grows with the new options.
# Cases that print it (UNKNOWN=1) are compared without that list.
UNKNOWN=0
norm() {
  if [ "$UNKNOWN" = 1 ]; then node -e 'const j=JSON.parse(require("fs").readFileSync(process.argv[1],"utf8"));delete j.error.details.allowed;console.log(JSON.stringify(j,null,1))' "$OUT/$1/$2.json"
  else sed "s#$OUT/$1#$OUT/X#g" "$OUT/$1/$2.json"; fi
}
run_side() { # run_side SIDE DIR NAME SCRIPT ARGS...   (__OUT__ in ARGS becomes this side's out dir)
  local side="$1" dir="$2" name="$3" script="$4"; shift 4
  local args=("${@//__OUT__/$OUT/$side}")
  node "$dir/scripts/$script" "${args[@]}" > "$OUT/$side/$name.json" 2> "$OUT/$side/$name.err"
  echo $? > "$OUT/$side/$name.exit"
}
both() { # both NAME WANT_EXIT SCRIPT ARGS...
  local name="$1" want="$2" script="$3"; shift 3
  run_side old "$OLD_DIR" "$name" "$script" "$@"
  run_side new "$NEW_DIR" "$name" "$script" "$@"
  local eo en
  eo=$(cat "$OUT/old/$name.exit"); en=$(cat "$OUT/new/$name.exit")
  if [ "$eo" != "$want" ] || [ "$en" != "$want" ]; then echo "FAIL $name (exit old $eo, new $en, want $want)"; fail=1; return; fi
  if diff -q <(norm old "$name") <(norm new "$name") > /dev/null; then echo "ok   $name (exit $want, output identical)"; return; fi
  # A page can differ between two runs of the same script. Check old against old before blaming the change.
  run_side old2 "$OLD_DIR" "$name" "$script" "$@"
  mkdir -p "$OUT/old2"
  if diff -q <(norm old "$name") <(sed "s#$OUT/old2#$OUT/X#g" "$OUT/old2/$name.json") > /dev/null; then
    echo "FAIL $name (output differs from the base scripts)"; diff <(norm old "$name") <(norm new "$name") | head -6; fail=1
  elif diff -q <(norm old "$name" | grep -v '"sha256"\|"bytes"') <(norm new "$name" | grep -v '"sha256"\|"bytes"') > /dev/null; then
    echo "ok   $name (exit $want, nondeterministic PNG bytes in the base too; everything else identical)"
  else
    echo "FAIL $name (differs, and the base differs from itself)"; fail=1
  fi
}
mkdir -p "$OUT/old2"

S=screenshot.js
both shot-default            0 $S --url "$H/" --out-dir __OUT__
both shot-3-viewports        0 $S --url "$H/" --viewports 375x812,768x1024,1280x800 --name vp3 --out-dir __OUT__
both shot-full-page          0 $S --url "$H/" --full-page --name full --out-dir __OUT__
both shot-selector-2-widths  0 $S --url "$H/" --selector '#form' --viewports 375x812,1440x900 --name sel --out-dir __OUT__
both shot-selector-missing   4 $S --url "$H/" --selector '#nope' --timeout 2000 --out-dir __OUT__
both shot-annotations        0 $S --url "$H/" --annotations "$ANN" --name ann --out-dir __OUT__
both shot-annotations-file   0 $S --url "$H/" --selector '#form' --annotations-file "$OUT/ann.json" --name annf --out-dir __OUT__
both shot-wait-for           0 $S --url "$H/" --wait-for '#form' --viewports 1280x800,375x812 --name wf --out-dir __OUT__
both shot-no-name-variant    0 $S --url "$H/variant" --out-dir __OUT__
both shot-404                0 $S --url "$H/nope" --out-dir __OUT__
both shot-refused            3 $S --url "http://127.0.0.1:1/" --out-dir __OUT__
both shot-same-viewport-twice 0 $S --url "$H/" --viewports 1280x800,1280x800 --name twice --out-dir __OUT__
both shot-file-url           0 $S --url "$F/index.html" --viewports 375x812,1280x800 --name fileurl --out-dir __OUT__
UNKNOWN=1
both shot-unknown-option     1 $S --url "$H/" --nope x
UNKNOWN=0
both shot-missing-url        1 $S --out-dir __OUT__
both shot-selector-and-full  1 $S --url "$H/" --selector '#form' --full-page --out-dir __OUT__
both shot-bad-viewport       1 $S --url "$H/" --viewports 12x --out-dir __OUT__
both shot-bad-annotations    1 $S --url "$H/" --annotations '[{"type":"nope"}]' --out-dir __OUT__
M=measure.js
both measure-overflow        11 $M --url "$F/overflow.html" --viewports 1100x800 --selector '#section' --out-dir __OUT__
both measure-no-overflow     0 $M --url "$F/no-overflow.html" --viewports 1920x1080,1440x900,1100x800 --selector '#section' --out-dir __OUT__
both measure-figma-5-widths  0 $M --url "$F/no-overflow.html" --viewports 320x700,375x812,1440x900,768x1024,1279x800 --selector '#section' --name fig --out-dir __OUT__
both measure-http-fixture    0 $M --url "$H/" --viewports 1440x900,375x812 --selector '#form' --out-dir __OUT__
both measure-no-selector     0 $M --url "$F/no-overflow.html" --viewports 1440x900 --out-dir __OUT__
both measure-selector-missing 4 $M --url "$F/no-overflow.html" --viewports 1440x900 --selector '#nope' --timeout 2000 --out-dir __OUT__
both measure-remote-url      1 $M --url https://example.com/ --out-dir __OUT__
both measure-lan-url         1 $M --url http://192.168.1.10:3000/ --out-dir __OUT__
UNKNOWN=1
both measure-unknown-option  1 $M --url "$F/no-overflow.html" --nope x
UNKNOWN=0
exit $fail
