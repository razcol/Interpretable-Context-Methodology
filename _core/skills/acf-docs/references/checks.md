# Check calibration and regression

Run this after changing `scripts/render_check.mjs` or the template. The accepted maps are read only: `--out-dir` sends the renders to a scratch folder, and `--final` is not passed.

```bash
AR=DR/archive/ond-acf-stage-to-prod; OUT=/tmp/acfdocs-regress
node SK/scripts/render_check.mjs --dir $AR/OND-7-cms-map  --out-dir $OUT/OND-7  --profile acfdocs-regress --port <free> --skip C7 --allow-latin "Image,Grid"
node SK/scripts/render_check.mjs --dir $AR/OND-20-cms-map --out-dir $OUT/OND-20 --profile acfdocs-regress --port <free> --skip C7 --allow-latin "Finishes,Pricing,px,VIBE,Add,Image,Row,Finish"
```

Expected: exit 0 on both, C12 and C13 included (no `--skip`: OND-7 marks desktop, detail and mobile panels; OND-20 marks 9 numbers on mobile and its longest blank stretch in a WP crop is 106 px). C7 is skipped only here, because the accepted maps predate `data-src` and `data-evidence`. The OND-7 render is byte-identical to the accepted `out/map__2800x1930.png` (sha256 `80af4e07…`).

Negative controls: copy a passing map and introduce one fault each. Every one must exit 12 and fail exactly the named check.

| Fault | Fails |
|---|---|
| body height 1900 while `svg#ov` stays 1930 | C1 |
| extra legend card with no marks | C2 |
| two arrow lanes swapped | C3 |
| box fill-opacity 0.9 | C4 |
| tip evidence string not in the file | C7 |
| four extra tips (list overflows its box) | C10 |
| a `JIRA_API_TOKEN=` line in `map.html` | C11 |
| every mark and badge of the mobile panel removed from a passing OND-20 map (`control/neg-mobile`) | C12 |
| an editor body drawn at full height in a WP crop (the first OND-20 rebuild, H 2594: 263 and 276 px blank) | C13, together with C12 on that map |

C12 and C13 calibration (OND-7 and OND-20 maps, accepted and rebuilt): C12 passes on all four. C13 longest blank stretch: OND-7 48 px, OND-20 accepted 106 px, OND-20 rebuild 100 px or less. The limit is 150 px.

Known limits:
- C12 cannot know which numbers the mobile design really shows. It checks that the agent either boxed each number on a `data-design` panel or wrote a reason. A panel without `data-design` is only checked for having at least one box. A wrong reason passes; the agent and the reviewer read the PNG.
- C13 measures rows that are uniform and light across the middle of a crop (80 px margin each side). It allows up to 150 px of blank, so a short blank editor (OND-20 accepted: 106 px) passes.
- No check confirms that a box sits on the field its number names. The agent confirms this by viewing the PNG.
- C4 limits (250 px per number on WP crops, 4000 on design crops) are calibrated on OND-7 and OND-20 only. MAIN-4413 fails C4 because it draws opaque white label pills inside `svg#ov` (fill 1). Its covered-pixel counts are within the limits.
- C7 proves that the evidence string exists, not that the Hebrew sentence states it correctly.
