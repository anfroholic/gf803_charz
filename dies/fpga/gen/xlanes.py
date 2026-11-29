"""What sits in each crossbar lane of dut_band v2 (dies/fpga/PLAN.md F14).

A lane is a list of columns. Each column is one (flavor, L, sd_extra) and a W pattern that
repeats down the rows, so a column holds ~16 copies of every W in its pattern. A column that
does not fit in the lane is dropped (the list is ordered: essentials first, filler last).
Every row pitch is the same whatever the W, so wide devices cost no more rows than narrow ones;
long L costs width. Each lane keeps one empty column (switches and line, no DUT) as the
leakage standard, at its centre.

Lanes 0-6 are n, 7-11 p (as v1, so the lane head wiring and RTL lane kinds are unchanged).

dut_band v3 (F16): lanes 6 and 11 (the third n and the second p copy of the 03v3 grid) are v1
switched-site lanes instead (slane.SiteLane): 2 x 33 DUTs each with Kelvin force/sense at the
DUT and the ~0.1 pA guarded-switch floor, for leakage / subthreshold and as the reference that
checks the crossbar lanes' background subtraction and column-drop correction on the same die.
SITE_LANES must match rtl/fpga_defines.vh `XB_SITE_LANES (build_xband.py checks it).
"""

W33 = [0.22, 0.3, 0.4, 0.5, 0.7, 1, 1.5, 2, 3, 5, 7, 10]
W60 = [0.3, 0.4, 0.5, 0.7, 1, 1.5, 2, 3, 5, 7, 10]
L33 = [0.28, 0.3, 0.35, 0.4, 0.5, 0.6, 0.8, 1, 1.5, 2, 3, 5, 10, 20]
LN60 = [0.7, 0.8, 1, 1.2, 1.5, 2, 3, 5, 10, 20]
LP60 = [0.55, 0.6, 0.7, 0.8, 1, 1.5, 2, 3, 5, 10, 20]
EMPTY = [None]

# predecode sizes, shared by every lane: rows <= NA * NB, columns <= NCA * NCB. NB and NCB are
# powers of two so the RTL decode is a bit slice: RA = row[7:4], RB = row[3:0], CA = col[5:3],
# CB = col[2:0] (rtl/fc_lane_xsel.sv)
# NA = 15 (was 13) since F15 made the array 20 rows taller: lanes draw up to ~224 rows.
NA, NB, NCA, NCB = 15, 16, 6, 8


def grid(fl, ls, ws):
    return [(fl, l, 0.0, list(ws)) for l in ls]


def mism(fl, l, w, n):
    """n identical columns of one geometry (Pelgrom: ~190 copies per column, side by side)."""
    return [(fl, l, 0.0, [w])] * n


def lod(fl, l, ws, extras=(0.0, 0.5, 1.0, 2.0, 4.0)):
    return [(fl, l, e, list(ws)) for e in extras]


def with_empty(cols):
    """Insert the empty standard column in the middle of what fits (the generator drops the
    tail, so put it near the front's centre: after the first ~1/3 of the list)."""
    k = max(1, len(cols) // 3)
    return cols[:k] + [("_empty", 0, 0, EMPTY)] + cols[k:]


def filler(fl, lmin, ws):
    return [(fl, lmin, 0.0, list(ws))] * 40


SITE_LANES = (6, 11)


def site_list(kind):
    """33 DUTs per column of a site lane: the geometries the crossbar lanes also carry (to
    check their corrections device for device), the multi-finger devices the crossbar cannot
    hold, and LOD extremes. (flavor, W per finger, L, {nf, sd_extra})."""
    f33, f60 = f"{kind}fet_03v3", f"{kind}fet_06v0"
    l60 = 0.7 if kind == "n" else 0.55
    d = [(f33, w, 0.28, {}) for w in (0.22, 0.5, 1, 2, 5, 10)]
    d += [(f33, 1, l, {}) for l in (0.35, 0.5, 1, 2, 5, 20)]
    d += [(f33, w, l, {}) for w, l in ((10, 1), (10, 10), (0.5, 0.5), (5, 0.5), (2, 2), (0.22, 1))]
    d += [(f33, 5, 0.28, {"nf": 2}), (f33, 2, 0.28, {"nf": 5})]
    d += [(f33, 2, 0.28, {"sd_extra": 4.0}), (f33, 2, 1, {"sd_extra": 4.0})]
    d += [(f60, w, l60, {}) for w in (0.3, 1, 2, 10)]
    d += [(f60, 1, l, {}) for l in (1, 2, 5, 20)]
    d += [(f60, w, l, {}) for w, l in ((4, 2), (5, 1), (10, 10))]
    assert len(d) == 33, len(d)
    return d


def lanes():
    n33, p33, n60, p60 = "nfet_03v3", "pfet_03v3", "nfet_06v0", "pfet_06v0"
    L = []
    # 0: nfet_03v3 W x L grid
    L.append(("n", with_empty(grid(n33, L33, W33) + filler(n33, 0.28, W33))))
    # 1: nfet_03v3 Pelgrom: four geometries, side by side
    L.append(("n", with_empty(mism(n33, 0.28, 0.22, 4) + mism(n33, 0.28, 1, 4) + mism(n33, 1, 1, 4)
                              + mism(n33, 0.5, 5, 4) + mism(n33, 2, 2, 4) + mism(n33, 0.28, 10, 4)
                              + filler(n33, 0.28, [1]))))
    # 2: nfet_03v3 LOD (S/D extension) at two L, then a second grid copy for gradients
    L.append(("n", with_empty(lod(n33, 0.28, W33) + lod(n33, 1, W33) + grid(n33, L33[::-1], W33)
                              + filler(n33, 0.3, W33))))
    # 3: nfet_06v0 grid
    L.append(("n", with_empty(grid(n60, LN60, W60) + filler(n60, 0.7, W60))))
    # 4: nfet_06v0 Pelgrom + LOD
    L.append(("n", with_empty(mism(n60, 0.7, 1, 4) + mism(n60, 2, 4, 4) + lod(n60, 0.7, W60)
                              + filler(n60, 0.7, [0.3, 1, 10]))))
    # 5: nfet_03v3 dense minimum geometry (yield / defect density) + Pelgrom at mid size
    L.append(("n", with_empty(mism(n33, 0.5, 0.5, 6) + mism(n33, 10, 10, 2)
                              + filler(n33, 0.28, [0.22]))))
    # 6: switched sites, n (F16; was a third nfet_03v3 grid copy, mirrored)
    L.append(("n", "site"))
    # 7: pfet_03v3 grid
    L.append(("p", with_empty(grid(p33, L33, W33) + filler(p33, 0.28, W33))))
    # 8: pfet_03v3 Pelgrom + LOD
    L.append(("p", with_empty(mism(p33, 0.28, 1, 4) + mism(p33, 1, 1, 4) + mism(p33, 0.5, 5, 3)
                              + lod(p33, 0.28, W33) + filler(p33, 0.28, [0.22, 1]))))
    # 9: pfet_06v0 grid
    L.append(("p", with_empty(grid(p60, LP60, W60) + filler(p60, 0.55, W60))))
    # 10: pfet_06v0 Pelgrom + LOD
    L.append(("p", with_empty(mism(p60, 0.55, 1, 4) + mism(p60, 2, 4, 4) + lod(p60, 0.55, W60)
                              + filler(p60, 0.55, [0.3, 1, 10]))))
    # 11: switched sites, p (F16; was a second pfet_03v3 grid copy, mirrored)
    L.append(("p", "site"))
    return L


def build(rows=None, n_lanes=None, max_cols=None):
    """XLane objects. n_lanes / max_cols / rows trim for quick checks (n_lanes picks lanes spread
    over the list, so 2 lanes = one n, one p)."""
    from xbar import XLane
    from slane import SITE_ROWS, SiteLane
    from charzlib.cells.mosfet import Mosfet
    spec = lanes()
    pick = range(len(spec)) if n_lanes is None else (
        [round(i * (len(spec) - 1) / max(1, n_lanes - 1)) for i in range(n_lanes)])
    out = []
    for pos, li in enumerate(pick):
        kind, cols = spec[li]
        sfx = "" if n_lanes is None else f"_s{li}"
        if cols == "site":
            # column 1 holds the same list reversed: two copies per die, at opposite ends
            R = min(SITE_ROWS, rows) if rows else SITE_ROWS
            dl = site_list(kind)
            mk = [[None] + [Mosfet(f, w, l, **kw) for f, w, l, kw in seq][:R - 1]
                  for seq in (dl, dl[::-1])]
            out.append(SiteLane(pos, kind, mk, name=f"slane{pos}_{kind}{sfx}",
                                na=NA, nb=NB, nca=NCA, ncb=NCB))
            continue
        fl0 = next(c[0] for c in cols if c[0] != "_empty")
        cols = [(fl0, 0.28 if "03v3" in fl0 else (0.7 if fl0.startswith("n") else 0.55), 0.0, EMPTY)
                if c[0] == "_empty" else c for c in cols]
        if max_cols:
            cols = cols[:max_cols]
        out.append(XLane(pos, kind, cols, NA, NB, NCA, NCB, rows=rows,
                         name=f"xlane{pos}_{kind}{sfx}"))
    return out
