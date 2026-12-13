#!/usr/bin/env python3
"""Pick one gutter lane per number so the L-shaped arrows do not cross.

Usage: lanes.py ROUTES.json
  ROUTES.json = {"lanes": [x_first, x_last, step],
                 "arrows": {"1": {"start": [x, y], "tip": [x, y]}, ...}}
  start = where the arrow leaves the WP box (x, y), tip = where it ends at the design box (x, y).
Each arrow is start -> (lane, start.y) -> (lane, tip.y) -> tip, the shape `route()` draws in the template.
Prints {"lanes": {"1": x, ...}} and exits 0, or exits 1 when no assignment of the lanes avoids every crossing
(widen the lane range or move a start or tip y). Pure geometry: it does not look at the screenshots, so the
placement of every box is still checked by viewing the PNG.
"""
import json, sys


def segs(a, lane):
    (sx, sy), (tx, ty) = a["start"], a["tip"]
    return [((sx, sy), (lane, sy)), ((lane, sy), (lane, ty)), ((lane, ty), (tx, ty))]


def hit(p, q):
    (x1, y1), (x2, y2) = p
    (x3, y3), (x4, y4) = q
    return (min(x1, x2) <= max(x3, x4) and min(x3, x4) <= max(x1, x2)
            and min(y1, y2) <= max(y3, y4) and min(y3, y4) <= max(y1, y2))


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    spec = json.load(open(sys.argv[1]))
    a0, a1, step = spec["lanes"]
    lanes = list(range(a0, a1 + 1, step))
    keys = sorted(spec["arrows"], key=lambda k: int(k))
    if len(lanes) < len(keys):
        print(json.dumps({"error": "fewer lanes than arrows"}))
        sys.exit(1)
    chosen = {}

    def ok(k, lane):
        mine = segs(spec["arrows"][k], lane)
        return all(not hit(p, q) for j, l in chosen.items() for p in mine for q in segs(spec["arrows"][j], l))

    def dfs(i):
        if i == len(keys):
            return True
        for lane in lanes:
            if lane in chosen.values():
                continue
            if ok(keys[i], lane):
                chosen[keys[i]] = lane
                if dfs(i + 1):
                    return True
                del chosen[keys[i]]
        return False

    if dfs(0):
        print(json.dumps({"lanes": chosen}, ensure_ascii=False))
        sys.exit(0)
    print(json.dumps({"error": "no crossing-free lane assignment"}))
    sys.exit(1)


if __name__ == "__main__":
    main()
