"""What sits in each DUT lane of dut_band (dies/fpga/PLAN.md §11, F8).

Every column's row 0 is the empty reference site (switches, no DUT). The rest of each column is
filled from the lane's device list in order; a list shorter than the lane repeats from its
start, so every geometry gets at least two copies on the die.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from charzlib.cells.mosfet import Mosfet   # noqa: E402


def grid(flavor, ws, ls):
    return [(flavor, w, l, {}) for l in ls for w in ws]


W33 = [0.22, 0.5, 1, 2, 5, 10]
L33 = [0.28, 0.35, 0.5, 1, 2, 5, 10, 20]
W60 = [0.3, 0.5, 1, 2, 5, 10]
LN60 = [0.7, 1, 2, 5, 10, 20]
LP60 = [0.55, 0.7, 1, 2, 5, 10, 20]

# common geometries used to top up the grids (and as cross-lane checks)
TOP_N33 = [("nfet_03v3", 1, 0.28, {}), ("nfet_03v3", 10, 0.28, {}), ("nfet_03v3", 1, 1, {}),
           ("nfet_03v3", 5, 0.5, {}), ("nfet_03v3", 2, 2, {}), ("nfet_03v3", 0.22, 0.28, {}),
           ("nfet_03v3", 10, 10, {})]
TOP_P33 = [(f.replace("nfet", "pfet"), w, l, k) for f, w, l, k in TOP_N33]
TOP_N60 = [("nfet_06v0", 1, 0.7, {}), ("nfet_06v0", 10, 0.7, {}), ("nfet_06v0", 1, 2, {}),
           ("nfet_06v0", 5, 1, {})]
TOP_P60 = [("pfet_06v0", 1, 0.55, {}), ("pfet_06v0", 10, 0.55, {}), ("pfet_06v0", 1, 2, {}),
           ("pfet_06v0", 5, 1, {})]


def mism(a, b, n):
    """Pelgrom pairs: column 0 = n copies of a, column 1 = n copies of b."""
    return [a] * n + [b] * n


# LOD / multi-finger study: same total W, different S/D extension and finger count
LOD_N = ([("nfet_03v3", 2, 0.28, {"sd_extra": e}) for e in (0, 0.5, 1, 2, 4)]
         + [("nfet_03v3", 10 / nf, 0.28, {"nf": nf}) for nf in (1, 2, 5)]
         + [("nfet_03v3", 2, 1, {"sd_extra": e}) for e in (0, 1, 4)])

# lane index -> (kind, device list, split): split=True fills column 0 then column 1 from
# separate halves (mismatch pairs); False fills both columns from one running list
LANES = [
    ("n", grid("nfet_03v3", W33, L33) + TOP_N33, False),
    ("n", grid("nfet_03v3", W33, L33[::-1]) + TOP_N33[::-1], False),
    ("n", mism(("nfet_03v3", 1, 0.28, {}), ("nfet_03v3", 4, 1, {}), 31), True),
    ("n", grid("nfet_06v0", W60, LN60) + TOP_N60 * 7, False),
    ("n", mism(("nfet_06v0", 1, 0.7, {}), ("nfet_06v0", 4, 2, {}), 31), True),
    ("n", mism(("nfet_03v3", 0.5, 0.5, {}), ("nfet_03v3", 10, 10, {}), 31), True),
    ("n", LOD_N * 6, False),
    ("p", grid("pfet_03v3", W33, L33) + TOP_P33, False),
    ("p", grid("pfet_03v3", W33, L33[::-1]) + TOP_P33[::-1], False),
    ("p", mism(("pfet_03v3", 1, 0.28, {}), ("pfet_03v3", 4, 1, {}), 31), True),
    ("p", grid("pfet_06v0", W60, LP60) + TOP_P60 * 5, False),
    ("p", mism(("pfet_06v0", 1, 0.55, {}), ("pfet_06v0", 4, 2, {}), 31), True),
]


def mos(spec):
    flavor, w, l, kw = spec
    return Mosfet(flavor, round(w, 3), l, **kw)


def build(rows=32, n_lanes=None):
    """Lane objects for dut_band. rows includes the empty row 0. n_lanes < 12 (quick checks)
    takes n lanes spread over the list, so a 2-lane check has one n lane and one p lane."""
    from band import Lane
    out = []
    per_col = rows - 1
    pick = range(len(LANES)) if n_lanes is None else (
        [round(i * (len(LANES) - 1) / max(1, n_lanes - 1)) for i in range(n_lanes)])
    for pos, li in enumerate(pick):
        kind, devs, split = LANES[li]
        idx = pos
        if split:
            half = len(devs) // 2
            seq = [devs[:half], devs[half:]]
        else:
            seq = [devs, devs[per_col:] + devs]      # column 1 continues where column 0 stopped
        cols = []
        for ci in range(2):
            s = seq[ci]
            cols.append([None] + [mos(s[i % len(s)]) for i in range(per_col)])
        out.append(Lane(idx, kind, cols))
    return out
