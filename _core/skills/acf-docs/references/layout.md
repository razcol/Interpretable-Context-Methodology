# Layout and marking rules (canvas 2800 px wide)

The starter `template/map.html` follows the accepted OND-7 map. Adjust panel heights to the content and keep the grid. Numbers come from the accepted OND-7 (H 1930) and OND-20 (H 2120) maps. The grid and lane rules are taken from candidate C's layout recipe.

| Element | Position |
|---|---|
| Title, lead, count pill, rule | title top right (`h1`, top 40), lead (top 96), count pill top left, rule at y 146 |
| Left column | x 40, w 960: desktop design panel (y 180), then an enlarged detail of one item, then any field that is not in the design (placeholder plus gray note). Gap between panels 30 |
| Right column | x 1160, w 1600: WP editor panel (y 180, height = crops + 60). Below it the "טוב לדעת" box (x 1160, w ~1030) and the mobile panel (x 2230, w 530) |
| Legend | x 40 to 2760, top = last panel bottom + 30, height ~245. One card per number, gray cards for notes |
| Canvas | `--H` = legend bottom + 35. Never type the PNG height; the script reads `<body>` |
| Gutter | x 1000 to 1160 between the columns. Arrow lanes run here: 1030, 1050, 1070, ... |

Extra panels when the section needs them (OND-20, MAIN-4413): one WP panel per tab, a hover or open-state panel, a side panel. Add them as more `.panel` divs; the checks treat every `.panel` and `.crop` the same.

## Crops
- WP crops at scale ~1.08 inside the WP panel. Split a tall WP screenshot into several crops (one per field row or group) with 20 to 40 px gaps, so arrows leave from the gaps and do not run over the screenshot.
- Desktop design at scale ~1.2, mobile at scale 1, an enlarged detail crop at ~1.9 of one item.
- Crop windows must lie inside the source image (C6).

## Marks
- Boxes are outlines: fill-opacity <= 0.06, 3 px stroke, never over text. One box per WP field row or cell, one on the design element it controls (+4 to 6 px padding).
- Table repeaters: one box around the repeater and one per column header cell.
- Badge inside the left end of WP boxes; on the design side the badge sits at the arrow tip, 11 px outside the box.
- Hover or second states get their own panel. Tab-only or navigation-only fields are gray with a note that they do not change the result.
- Explain each field in general, not one example row. Do not write "only 1" when it is not needed.

## Arrows
- Start at the WP box edge, run in a vertical lane in the gutter (one lane x per number), end at the design box.
- Give lanes in ascending order of each arrow's design-tip y. For arrows that leave a WP box from its bottom edge, the box that starts furthest left gets the shortest drop and the smallest lane, so the horizontal runs nest and do not cross.
- C3 lists every crossing pair and every panel an arrow cuts through.

## Text
- All visible text Hebrew. English field or UI names only when the screenshot shows them, passed with `--allow-latin`.
- Keep the tips list inside its dashed box; C10 fails on overflow. Merge or shorten items rather than enlarging the box past the mobile panel.

## Arrangement
Follow the accepted map of the same shape. The table at the top is the OND-7 arrangement (one WP panel, desktop with a detail panel on the left, mobile under the WP panel). A section whose WP column is tall (two tabs, or more than about 700 px of WP crops) uses the OND-20 arrangement instead. Reason: with a tall WP column the OND-7 arrangement leaves the mobile panel under a column that is already too long, and the map grows to 2594 px (first OND-20 rebuild). The accepted OND-20 map puts all three views in one row and is 2120 px.

OND-20 arrangement (accepted map `OND-20-cms-map`, rebuild H 2147):
| Element | Position |
|---|---|
| Row | y 170, three panels side by side, WP on the right as the page is RTL: mobile x 40 w 350 h 950 (`data-design="mobile"`), desktop x 410 w 1220 h 950 (`data-design="desktop"`), WP x 1810 w 950 (one panel for both tabs, h = crops + note + 24) |
| Desktop crop | x 425, y 240, scale 0.62 of the 1920 px design, window from y 40 |
| Mobile crop | x 56, y 240, scale 1 |
| WP crops | x 1870, scale 0.62 (w 849). Tab 2 starts under a `.mid` label ("לשונית שנייה: ...") |
| Under desktop and mobile | the "טוב לדעת" box, x 40, y 1150, w 1590 |
| Under the WP panel | gray `i` notes (x 1810, w 950, h 125, 30 apart) |
| Legend | x 40 to 2760, top = lowest bottom above + 30 |
| Gutter | x 1630 to 1810 between desktop and WP. Lanes 1650 to 1776 step 14: `scripts/lanes.py` gives arrow 1 the rightmost lane and the last arrow the leftmost |

## Cropping WP screenshots
A WP screenshot is cropped to what identifies a field: label, toolbar, first lines. An empty editor body, an empty textarea and the blank stretch under the last field are not drawn.
- Cut a stretch out of the middle of a crop (WYSIWYG body): two crops of the same file and, between them, a 26 px `.cut` band with `חלק ריק מעורך הטקסט הוסתר`. One box for the field runs from the label to the bottom edge across the band.
- Cut a stretch off the end (last field's editor): end the crop after the toolbar and 1 or 2 blank lines, put a `.cut` band under it, and end the field's box at the crop edge.
- OND-20 tab 1 (`wp.png`, 802 px): crops 0 to 400 and 640 to 802. Tab 2 (`wp-tab2.png`, 1043 px): 0 to 230, schematic rows, 330 to 535, 598 to 735 (temporary field), `.cut` band. The two blank editors cost 300 px in the first rebuild and about 50 px now.
- C13 fails on a blank stretch above 150 px in a WP crop (OND-20 accepted map: longest 106 px).

## Marks on the mobile design
Every number whose element the mobile design shows is marked on the mobile panel, as on the desktop. The accepted OND-20 map marks 9 of 10 on mobile (it leaves out 3, which sits on the same subtitle as 2); the rebuild marks all 10 and the brief for the revision asks for that.
- One outline box per number (3 px, same colour, fill-opacity 0.06), a 2.5 px leader line from the box's right edge to a badge in the right margin of the panel (crop right + 26). No arrow: the arrows go to the desktop design.
- Two numbers on one element (OND-20: 2 text and 3 font on the subtitle): the second box is dashed with a larger padding, and the two badges sit 34 px apart.
- A number that has no element on the mobile design is not boxed; its legend card says `data-absent="mobile:<reason>"`. C12 reads this. Do not leave it out without a reason.
- The first OND-20 rebuild drew no marks on the mobile panel (0 of 10). C12 now fails on that.

## Schematic rows (hidden fields that the design shows)
A field that is in the export but hidden in the screenshot (the closed inner repeater row of OND-20: תמונות, בחירת גימור, פריטי מידע, כפתור) gets a stand-in, because the design shows what it controls.
- Cut the WP screenshot into two crops at the closed row (`crop(src, ..., sy, ...)` twice) and put the stand-in rows between them, where the row would open. The rows must sit in the same top-to-bottom order as the fields they come before and after, because the arrows leave the WP column in that order. `scripts/lanes.py` exits 1 when they cannot be routed (OND-20 first try: rows below all crops, no lane assignment).
- One row per field: a dashed WP box (`box(n, rect, true)`, h about 56, rows 70 apart, x as wide as the WP crops, so C2 counts it as a WP box) and a `.note` inside it with the export label and `סכמה`. No invented values.
- Number the rows in the order of their design elements from top to bottom when that differs from the export order (OND-20: תמונות is 5 and בחירת גימור is 6, as in the accepted map), so the arrows do not cross.
- A hidden field that the design does not show (for example the model picker) is only listed in `checklist.md` and the report.

## Gray notes (`i`)
- Something the design shows that no field controls (the price from the database), and a field the code does not read (a temporary duplicate): a dashed gray box around it, an `i` badge, and a gray dashed `.ph` with the text in the left column under the tips box (OND-7 arrangement) or under the WP panel (OND-20 arrangement). No arrow. Not a legend card, so C2 does not count it.
- A numbered field with no design box still needs an arrow, to its `.ph` placeholder.
