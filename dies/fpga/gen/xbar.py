"""dut_band v2 lane: a gate-row x drain-column crossbar of DUTs (dies/fpga/PLAN.md §11, F14).

v1 (band.py) gives every DUT its own five switches: a 92.6 x 90 um site around a 6 um^2
transistor, 64 per lane. Here the switches move to the edges of the array:

  * every DUT sits at a (row, column): G on the row's gate line, D on the column's drain line,
    S (and its bulk tap) on the row's source line (VSS in n lanes, VS in p lanes);
  * one row driver per row: AND(RA[i], RB[j]) closes a TG from VG onto the gate line, else a
    park TG holds it at the off level (VSS / VS);
  * one column set per column: AND(CA[i], CB[j]) closes a force TG (column <-> DF) and a sense TG
    (column <-> DS), else a park TG holds the column at the source level.

Only the selected row's gates are on, and only the selected column has drain bias, so exactly
one DUT conducts. The other DUTs on the selected column add their off current (simulated
<= 0.18 nA each for nfet_03v3 10/0.28 at ff, far less for the rest); it is measured with every
row off and subtracted. Sense is taken at the top of the column (a crossbar cannot sense at the
DUT): the column line drop is a known, computed correction.

Lane, left to right (lane-relative x):

    | VDD VSS | CTRL | CA CB (to the zone) | zone lines | DUT array          | row bank | right ch |
    stripes   M4 channel lines                           columns of tiles     drivers    RA RB VG..

and bottom to top: pin strip (+ antenna ties), DUT rows, the CA/CB bus, the column-set zone
(two positions per zone row; each column's M5 drain line rises to the bottom track of its own
set), then the v1 lane top unchanged: join bars, lane head (CMP, PRE, T(SENSE), T(FORCE)),
global bars. The lane top sits at exactly v1's y, so the chip's analog routes and PDN carry over.

Layers in the array: M1 devices and tabs; M2 gate lines (horizontal); M3 source lines
(horizontal); M5 drain columns (vertical); M4 only in via pads.
"""
import os
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from charzlib import tech as T                          # noqa: E402
from charzlib.cells.logic import AndSelect               # noqa: E402
from charzlib.cells.mosfet import Mosfet                 # noqa: E402
from charzlib.cells.row import RoutedRow, unique_subckts  # noqa: E402
from charzlib.cells.switch import TG, TSwitch            # noqa: E402
from charzlib.geom import Cell, Drawable, dn, up         # noqa: E402
from charzlib.route import via_stack, wire               # noqa: E402

from band import (CTRL, HEADNETS, CH_X0, CH_PITCH, LINE_W, EDGE_Y, STRIPE, BAR_PITCH,  # noqa: E402
                  HEAD_GAP, T_LANE_F, T_LANE_S, PRE_TG, DIODE_W, LANE_PITCH)

# Antenna ties (ANT.16_i_ANT.5, M4 perimeter / gate area <= 400). v1's 0.6 x 1.4 tie (F10) is
# enough for lines on 6 V gates, but a 2.6 mm predecode line here feeds as little as 0.84 um^2
# of 3.3 V gate: the first full v2 band had 1723 such lines at ratio up to 962. The deck credits
# gate + 2 x contacted-N+ area, so a 0.6 x 7.0 tie (4.2 um^2) holds a 3.4 mm line on one input.
TIE_Y0, TIE_Y1 = 1.30, 8.30
TIE_TAP_Y = 9.30      # substrate tap strip (DF.14: within 20 um of every tie), P+ 0.44 off the N+


# ---------------------------------------------------------------- support cells (3.3 V devices)
# Everything on this die is <= 3.3 V (F2), so the row drivers and column sets use nfet/pfet_03v3:
# smaller than the 6 V cells and no DUALGATE next to the 3.3 V DUT array.
L_LOGIC = 0.28
L_SW = 0.50          # column / row pass TGs: 0.5 um cuts off-leakage ~10x vs 0.28
L_PARK = 1.0
MP = ["S", "D", "G", "B"]


def _sname(fl, w, l, nf):
    # Mosfet's default name has no strap flag: a strapped support device and an unstrapped DUT
    # of the same W/L would share one cached cell (the first xband run drew W=1 L=0.28 DUTs as
    # the strapped AND device). Support devices get their own names.
    return f"xs_{fl}_w{w:g}_l{l:g}".replace(".", "p") + (f"_nf{nf}" if nf > 1 else "")


def _n(w, l, nf=1):
    return Mosfet("nfet_03v3", w, l, nf=nf, strap=True, name=_sname("nfet_03v3", w, l, nf))


def _p(w, l, nf=1):
    return Mosfet("pfet_03v3", w, l, nf=nf, strap=True, name=_sname("pfet_03v3", w, l, nf))


def _and_part():
    ch = {"na": _n(1, L_LOGIC), "nb": _n(1, L_LOGIC), "ni": _n(1, L_LOGIC),
          "pa": _p(2, L_LOGIC), "pb": _p(2, L_LOGIC), "pi": _p(2, L_LOGIC)}
    nets = {"A": [("na", "G"), ("pa", "G")], "B": [("nb", "G"), ("pb", "G")],
            "ENB": [("na", "D"), ("pa", "D"), ("pb", "D"), ("ni", "G"), ("pi", "G")],
            "EN": [("ni", "D"), ("pi", "D")], "X": [("na", "S"), ("nb", "D")],
            "VSS": [("nb", "S"), ("ni", "S"), ("na", "B"), ("nb", "B"), ("ni", "B")],
            "VDD": [("pa", "S"), ("pb", "S"), ("pi", "S"), ("pa", "B"), ("pb", "B"), ("pi", "B")]}
    return ch, nets


def _tg(ch, nets, kn, kp, wn, wp, l, a, b, en, enb, nf=1):
    """Add a TG (nfet kn + pfet kp) between nets a (sources) and b (drains)."""
    ch[kn] = _n(wn / nf, l, nf)
    ch[kp] = _p(wp / nf, l, nf)
    for net, conns in ((a, [(kn, "S"), (kp, "S")]), (b, [(kn, "D"), (kp, "D")]),
                       (en, [(kn, "G")]), (enb, [(kp, "G")]),
                       ("VSS", [(kn, "B")]), ("VDD", [(kp, "B")])):
        nets.setdefault(net, []).extend(conns)


def row_driver() -> RoutedRow:
    """Gate-line driver. Pins (M3 tracks): A B ENB EN OFF (up) / X VSS VDD VG GR (down, GR lowest).
    GR = VG when A & B, else OFF."""
    ch, nets = _and_part()
    _tg(ch, nets, "gn", "gp", 1, 2, L_SW, "VG", "GR", "EN", "ENB")
    _tg(ch, nets, "kn", "kp", 0.36, 0.36, L_PARK, "GR", "OFF", "ENB", "EN")
    order = ["A", "B", "ENB", "EN", "OFF", "X", "VSS", "VDD", "VG", "GR"]
    return RoutedRow(name="xb_rowdrv", children=ch, pinorder={k: MP for k in ch},
                     nets={k: nets[k] for k in order}, down=("X", "VSS", "VDD", "VG", "GR"))


def col_set() -> RoutedRow:
    """Column switch set. Pins: A B ENB EN SRC (up) / X VSS VDD DF DS DC (down, DC lowest).
    DC <-> DF (force) and DC <-> DS (sense) when A & B, else DC <-> SRC (park)."""
    ch, nets = _and_part()
    _tg(ch, nets, "fn", "fp", 8, 16, L_SW, "DF", "DC", "EN", "ENB", nf=4)
    _tg(ch, nets, "sn", "sp", 1, 2, L_SW, "DS", "DC", "EN", "ENB")
    _tg(ch, nets, "kn", "kp", 0.36, 0.36, L_PARK, "DC", "SRC", "ENB", "EN")
    order = ["A", "B", "ENB", "EN", "SRC", "X", "VSS", "VDD", "DF", "DS", "DC"]
    return RoutedRow(name="xb_colset", children=ch, pinorder={k: MP for k in ch},
                     nets={k: nets[k] for k in order}, down=("X", "VSS", "VDD", "DF", "DS", "DC"))


# ---------------------------------------------------------------- DUT tile
SRC_W = 0.60          # source line (M3) width
GATE_W = 0.28         # gate line (M2) width
COL_W = 1.00          # drain column (M5) width
DS_GAP = 0.80         # D-stack centre above the source line centre: 0.2 pad + 0.3 + 0.28
TILE_GAP = 0.45       # between tile bounding boxes (implant / COMP / well spacing)


@dataclass
class Frame:
    """Row geometry shared by every tile in a lane (y relative to the row base)."""
    y_src: float      # source line centre
    y_dev: float      # device origin (gate bottom-left at COMP y = 0)
    y_gate: float     # gate line centre
    ty: float         # row pitch


@dataclass
class DutTile(Drawable):
    """One DUT with its tabs and stacks, drawn in row-frame coordinates (x = gate left edge).
    Pins: G (M2 pad on the gate line), S (M3 pad on the source line), D (M5 pad on the column)."""
    dut: Mosfet
    frame: Frame
    name: str = ""
    pins: dict = field(default_factory=dict)
    _STATE = ("pins", "x_d", "x_s", "x_g")

    def __post_init__(self):
        if not self.name:
            self.name = f"xt_{self.dut.name}_y{self.frame.y_gate:g}".replace(".", "p")

    def netlist(self) -> str:
        b = "S"   # the bulk tap is tied to S in M1 (n: substrate tap, p: nwell tap)
        return (self.dut.subckt()
                + f".subckt {self.name} G D S\nX0 S D G {b} {self.dut.name}\n.ends\n")

    def _draw(self, ly) -> Cell:
        f = self.frame
        m = self.dut
        c = Cell(ly, self.name)
        dc = m.draw(ly)
        c.place(dc, 0, f.y_dev)
        S = m.pins["S"][1].moved(0, f.y_dev)
        D = m.pins["D"][1].moved(0, f.y_dev)
        B = m.pins["B"][1].moved(0, f.y_dev)
        gx, gy, _ = m.access["G"]
        gy += f.y_dev
        xs, xd = dn(S.center().x), dn(D.center().x)
        # source: tab from the S strip down to the source line, tap tied to it by an M1 bar
        c.box("METAL1", S.left, dn(f.y_src - 0.20), S.right, S.bottom + 0.01)
        c.box("METAL1", B.left, dn(f.y_src - 0.20), B.right, B.bottom + 0.01)
        c.box("METAL1", B.left, dn(f.y_src - 0.20), S.right, up(f.y_src + 0.20))
        via_stack(c, xs, f.y_src, "METAL1", "METAL3")
        # drain: stack to M5 at the bottom of the D strip
        yd = up(max(D.bottom + 0.20, f.y_src + DS_GAP))
        # the stack pad may hang past a short (dogbone) strip: extend the strip to cover it
        c.box("METAL1", D.left, min(D.bottom, dn(yd - 0.20)), D.right, max(D.top, up(yd + 0.20)))
        via_stack(c, xd, yd, "METAL1", "METAL5")
        # gate: tab from the access point up to the gate line, via1 onto it
        assert f.y_gate - 0.20 >= gy - 1e-9, f"{self.name}: gate line below the gate access"
        c.box("METAL1", dn(gx - 0.20), gy, dn(gx - 0.20) + 0.40, up(f.y_gate + 0.20))
        via_stack(c, gx, f.y_gate, "METAL1", "METAL2")
        self.x_s, self.x_d, self.x_g = xs, xd, gx
        bb = c.bbox()
        self.pins = {"G": ("METAL2", (gx, f.y_gate)), "S": ("METAL3", (xs, f.y_src)),
                     "D": ("METAL5", (xd, yd)), "bbox": bb}
        for lay, t, (x, y) in (("METAL2", "G", (gx, f.y_gate)), ("METAL3", "S", (xs, f.y_src)),
                               ("METAL5", "D", (xd, yd))):
            c.label(lay + "_LABEL", t, x, y)
        return c


def make_frame(devs, ly, ty_min):
    """Row frame that fits every device in `devs` (Mosfets), and a pitch >= ty_min."""
    lo_d, hi_g, bots, tops = [], [], [], []
    for m in devs:
        dc = m.draw(ly)
        D = m.pins["D"][1]
        lo_d.append(D.bottom + 0.20)          # lowest legal D-stack centre (pad inside the strip)
        hi_g.append(m.access["G"][1] + 0.20)  # top of the gate access tab
        bb = dc.bbox()
        bots.append(bb.bottom)
        tops.append(bb.top)
    y_src = 0.60
    # device origin: every D stack at least DS_GAP above the source line (M3 line vs M3 pad)
    y_dev = up(y_src + DS_GAP - min(lo_d))
    # gate line: above every gate tab, its via pads (0.4) clear of the tab's own top
    y_gate = up(y_dev + max(hi_g) + 0.20)
    # pitch: (1) the next row's source stack pads (M1/M2 0.4 at its y_src) clear this row's gate
    # via pads (0.4) by the 0.28 M2 rule; (2) front-end shapes of stacked rows 0.45 apart
    ty = up(max(ty_min, y_gate - y_src + 0.20 + 0.20 + 0.30,
                max(tops) - min(bots) + 0.45))
    return Frame(y_src=y_src, y_dev=y_dev, y_gate=y_gate, ty=ty)


# ---------------------------------------------------------------- lane
# Top of the row array. v1 put it at BOTTOM + 32 * H_SITE = 2883; v2 adds 20 rows (20 x 13.23 =
# 264.6 um) into the digital strip, which the first chip run left ~60 % filler (PLAN.md F15).
# Join bars, head and bars sit above it, as in v1; the band grows downward on the chip.
Y_TOP = 3147.6
Y_ARR0 = 10.6         # first row base (pin strip, antenna ties and tap strip below)
COL_X0_HEAD = 57.0    # v1 COL_X0: the lane head is placed exactly where v1 put it
GAP_ARR_BANK = 3.0    # array to row bank (well / DUALGATE / implant clearances)
LINE_GAP = 1.5        # cell edge to the first channel line
CS_GAP = 0.60         # between stacked support cells
BUS_PITCH = 0.80
X_RIGHT = 241.5       # rightmost right-channel line (lane edge 243; the next lane's stripes at +1)


def xb_tie(c, x):
    """Tall N+ antenna tie under a line at x (no diode_mk: LVS sees no device, as F10)."""
    x0 = dn(x - DIODE_W / 2)
    c.box("COMP", x0, TIE_Y0, x0 + DIODE_W, TIE_Y1)
    cy = TIE_Y0 + 0.19
    while cy + T.CONT <= TIE_Y1 - 0.19 + 1e-9:
        c.box("CONTACT", dn(x - T.CONT / 2), up(cy), dn(x - T.CONT / 2) + T.CONT, up(cy) + T.CONT)
        cy += 1.0
    c.box("METAL1", dn(x - 0.17), TIE_Y0 + 0.12, dn(x - 0.17) + 0.34, TIE_Y1 - 0.12)
    via_stack(c, x, 2.2, "METAL1", "METAL4")


def slot(j):
    """Left-channel M4 line j (v1 numbering: slot 0 is the first line after the 8 CTRL lines)."""
    return up(CH_X0 + (len(CTRL) + j) * CH_PITCH)


def _head_cells(kind):
    t_f = TSwitch(**T_LANE_F)
    t_s = TSwitch(**T_LANE_S)
    pre = RoutedRow(
        name="lane_pre", children={"tg": TG(**PRE_TG)},
        pinorder={"tg": ["A", "B", "EN", "ENB", "VSS", "WELL"]},
        nets={"PSRC": [("tg", "A")], "DF": [("tg", "B")], "PRE": [("tg", "EN")],
              "PREB": [("tg", "ENB")], "VSS": [("tg", "VSS")], "AVDD": [("tg", "WELL")]})
    cmp = AndSelect()
    psrc = "VD" if kind == "n" else "VSS"
    return pre, [
        ("cmp", cmp, {"A": "DF", "B": "CEN", "EN": "CMP", "VSS": "VSS", "VDD": "VDD"}),
        ("pre", pre, {"PSRC": psrc, "DF": "DF", "PRE": "PRE", "PREB": "PREB",
                      "VSS": "VSS", "AVDD": "AVDD"}),
        ("ts", t_s, {"BUS": "SENSE", "DUT": "DS", "GUARD": "VD", "EN": "SSEL",
                     "ENB": "SSELB", "VSS": "VSS", "VDD": "AVDD"}),
        ("tf", t_f, {"BUS": "FORCE", "DUT": "DF", "GUARD": "VD", "EN": "FSEL",
                     "ENB": "FSELB", "VSS": "VSS", "VDD": "AVDD"}),
    ]


@dataclass
class XLane(Drawable):
    idx: int
    kind: str              # "n" | "p"
    columns: list          # [(flavor, l, sd_extra, [w | None, ...])]: W cycles down the rows
    na: int                # row predecode sizes: row r = RA[r // nb] & RB[r % nb]
    nb: int
    nca: int               # column predecode sizes: column c = CA[c // ncb] & CB[c % ncb]
    ncb: int
    rows: int = None       # None: as many as fit
    name: str = ""
    pins: dict = field(default_factory=dict)
    _STATE = ("pins", "height", "width", "x", "R", "C", "cells", "bottom", "geo", "frame",
              "tiles", "colx", "rowy", "colspec")

    def __post_init__(self):
        assert self.kind in ("n", "p")
        if not self.name:
            self.name = f"xlane{self.idx}_{self.kind}"
        self.src = "VSS" if self.kind == "n" else "VS"
        self.pre, self.head = _head_cells(self.kind)
        self.rd = row_driver()
        self.cs = col_set()

    # -------------------------------------------------------------- nets / netlist
    def pin_list(self):
        p = ([f"RA{i}" for i in range(self.na)] + [f"RB{i}" for i in range(self.nb)]
             + [f"CA{i}" for i in range(self.nca)] + [f"CB{i}" for i in range(self.ncb)] + CTRL)
        p += (["FORCE", "SENSE", "VG", "VD"] + (["VS"] if self.kind == "p" else [])
              + ["AVDD", "VDD", "VSS"])
        return p

    def netlist(self) -> str:
        assert hasattr(self, "cells"), "draw() the lane before netlist()"
        s = self.src
        insts = []
        for (r, ci), tname in sorted(self.cells.items()):
            insts.append(f"Xt{r}_{ci} GR{r} DC{ci} {s} {tname}")
        for r in range(self.R):
            ia, ib = divmod(r, self.nb)
            insts.append(f"Xr{r} RA{ia} RB{ib} _r{r}_ENB _r{r}_EN {s} _r{r}_X VSS AVDD VG GR{r} "
                         f"{self.rd.name}")
        for ci in range(self.C):
            ia, ib = divmod(ci, self.ncb)
            insts.append(f"Xc{ci} CA{ia} CB{ib} _c{ci}_ENB _c{ci}_EN {s} _c{ci}_X VSS AVDD DF DS "
                         f"DC{ci} {self.cs.name}")
        for key, obj, conn in self.head:
            order = {"cmp": ["A", "B", "ENB", "EN", "X", "VSS", "VDD"],
                     "pre": list(self.pre.nets)}.get(key, ["BUS", "MID", "DUT", "GUARD", "EN",
                                                            "ENB", "VSS", "VDD"])
            insts.append(f"X{key} " + " ".join(conn.get(p, f"_{key}_{p}") for p in order)
                         + f" {obj.name}")
        top = f".subckt {self.name} {' '.join(self.pin_list())}\n" + "\n".join(insts) + "\n.ends\n"
        subs = [t.netlist() for t in self.tiles.values()]
        subs += [self.rd.netlist(), self.cs.netlist()]
        subs += [obj.netlist() for _, obj, _ in self.head]
        return unique_subckts(*subs, top)

    # -------------------------------------------------------------- layout
    def _draw(self, ly) -> Cell:
        from band import GLOBAL
        c = Cell(ly, self.name)
        p_lane = self.kind == "p"
        rdc, csc = self.rd.draw(ly), self.cs.draw(ly)
        rdb, csb = rdc.bbox(), csc.bbox()
        rdp = {n: b for n, (_, b) in self.rd.pins.items()}
        csp = {n: b for n, (_, b) in self.cs.pins.items()}

        # ---- DUT templates and the row frame
        devs = {}
        for fl, l, sd, ws in self.columns:
            for w in ws:
                if w is not None and (fl, w, l, sd) not in devs:
                    devs[(fl, w, l, sd)] = Mosfet(fl, w, l, sd_extra=sd)
        mvs = {k[0].endswith("06v0") for k in devs}
        assert len(mvs) == 1, f"{self.name}: one voltage class per lane"
        is_mv = mvs.pop()
        assert all(k[0][0] == self.kind for k in devs), f"{self.name}: DUT polarity != lane kind"
        fr = make_frame(list(devs.values()), ly, 0)
        ty = up(max(fr.ty, rdb.height() + CS_GAP))
        fr = Frame(fr.y_src, fr.y_dev, fr.y_gate, ty)
        self.frame = fr
        tiles = {}
        for k, m in devs.items():
            t = DutTile(m, fr, name=f"xt_{m.name}_f{fr.y_dev:g}_{fr.y_gate:g}".replace(".", "p"))
            t.draw(ly)
            tiles[k] = t
        self.tiles = tiles

        # ---- x plan: left channel | array | bank | right channel
        nca, ncb = self.nca, self.ncb
        xst = {n: up((a + b) / 2) for n, (a, b) in STRIPE.items()}
        L = {f"CA{i}": slot(i) for i in range(nca)}
        L.update({f"CB{i}": slot(nca + i) for i in range(ncb)})
        zl = ["AVDD", "DF", "DS"] + (["SRC"] if p_lane else [])
        for i, n in enumerate(zl):
            L[n] = slot(nca + ncb + i)
        x_arr0 = up(max(L.values()) + 2.0)
        L["VSS"] = xst["VSS"]
        if not p_lane:
            L["SRC"] = xst["VSS"]
        rnames = ["VSS", "AVDD", "VG"] + (["SRC"] if p_lane else [])
        rnames += [f"RA{i}" for i in range(self.na)] + [f"RB{i}" for i in range(self.nb)]
        R_ = {n: dn(X_RIGHT - k * CH_PITCH) for k, n in enumerate(rnames)}
        if not p_lane:
            R_["SRC"] = R_["VSS"]
        R_["OFF"] = R_["SRC"]
        # zone copies sit on the RA/RB slots (those lines end at the bank top)
        ra_slots = [R_[f"RA{i}"] for i in range(self.na)] + [R_[f"RB{i}"] for i in range(self.nb)]
        zr = [f"CA{i}" for i in range(nca)] + [f"CB{i}" for i in range(ncb)] + ["DF", "DS"]
        assert len(zr) <= len(ra_slots), "not enough right-channel slots for the zone lines"
        Z = dict(zip(zr, ra_slots))
        Z.update({n: R_[n] for n in ("VSS", "AVDD", "SRC")})
        x_line_min = min(R_.values())
        x_bank0 = dn(x_line_min - LINE_GAP - rdb.right)
        x_arr1_max = x_bank0 - GAP_ARR_BANK
        x_j = dn(x_bank0 - 1.5)          # gate-line jumper (M2 <-> M3) between array and bank

        # ---- zone positions: P1 at the array's left edge, P2 right after it; columns left of
        # `mid` hook to P1 cells, the rest to P2 (DC tracks extend into the gap from both sides)
        p1x = up(x_arr0 - csb.left)
        p2x = up(p1x + csb.right + 2.0 - csb.left)
        mid = p1x + csb.right + 1.0
        assert p2x + csb.right <= x_line_min - LINE_GAP, "P2 overruns the right channel"

        # ---- columns, left to right
        cols, cursor = [], x_arr0
        for spec in self.columns:
            fl, l, sd, ws = spec
            ts = [tiles[(fl, w, l, sd)] for w in ws if w is not None]
            if ts:
                lo = min(t.pins["bbox"].left for t in ts)
                hi = max(t.pins["bbox"].right for t in ts)
                xds = [t.x_d for t in ts]
            else:                              # empty standard column: line and switches only
                lo, hi, xds = -1.5, 1.5, [0.0]
            xo = up(cursor - lo)
            xmid = (min(xds) + max(xds)) / 2
            if abs(xo + xmid - mid) < 1.0:          # keep drains off the P1/P2 split
                xo = up(mid + 1.0 - xmid)
            if xo + hi > x_arr1_max:
                break
            assert max(xds) - min(xds) <= COL_W - 0.46, "drain x spread exceeds the column line"
            xcol = up(xo + xmid)
            cols.append({"spec": spec, "xo": xo, "xc": xcol, "right": xo + hi})
            cursor = xo + hi + TILE_GAP
        self.C = len(cols)
        assert self.C <= nca * ncb, f"{self.name}: {self.C} columns > CA x CB"
        arr_right = cols[-1]["right"]
        self.colspec = [col["spec"][:3] for col in cols]

        assign = {0: [], 1: []}
        for ci, col in enumerate(cols):
            if abs(col["xc"] - mid) < 0.9:
                raise ValueError(f"{self.name}: column {ci} drain at the P1/P2 split")
            assign[0 if col["xc"] < mid else 1].append(ci)
        m = max(len(v) for v in assign.values())
        zpitch = up(csb.height() + CS_GAP)

        # ---- y plan
        gr_rel = rdp["GR"].center().y
        bank_top_over = fr.y_gate - gr_rel + rdb.top        # bank cell top above its row base
        nbus = nca + ncb

        def zone_top(R):
            top_rows = Y_ARR0 + max(R * ty, (R - 1) * ty + bank_top_over)
            y_bus0 = up(top_rows + 1.0)
            y_zone0 = up(y_bus0 + (nbus - 1) * BUS_PITCH + 1.2)
            return y_bus0, y_zone0, y_zone0 + m * zpitch
        R = self.rows
        if R is None:
            R = 1
            while zone_top(R + 1)[2] <= Y_TOP - 1.0 and R + 1 <= self.na * self.nb:
                R += 1
        y_bus0, y_zone0, ztop = zone_top(R)
        assert ztop <= Y_TOP - 1.0, f"{self.name}: {R} rows do not fit"
        assert R <= self.na * self.nb, f"{self.name}: {R} rows > RA x RB"
        self.R = R

        lpts, rpts, zpts = {}, {}, {}     # channel line -> connection y's

        def add(d, k, y):
            d.setdefault(k, []).append(y)

        # ---- rows: tiles, gate lines, source lines, row drivers
        self.cells = {}
        self.rowy = []
        col_y = {ci: [] for ci in range(self.C)}
        for r in range(R):
            yb = up(Y_ARR0 + r * ty)
            yg = yb + fr.y_gate
            ys = yb + fr.y_src
            self.rowy.append(yb)
            for ci, col in enumerate(cols):
                fl, l, sd, ws = col["spec"]
                w = ws[r % len(ws)]
                if w is None:
                    continue
                t = tiles[(fl, w, l, sd)]
                c.place(t.draw(ly), col["xo"], yb)
                self.cells[(r, ci)] = t.name
                col_y[ci].append(yb + t.pins["D"][1][1])
                assert abs(col["xo"] + t.x_d - col["xc"]) <= (COL_W - 0.44) / 2 + 1e-6
            wire(c, "METAL2", x_arr0 - 0.5, yg, x_j, yg, GATE_W)
            via_stack(c, x_j, yg, "METAL2", "METAL3")
            wire(c, "METAL3", L["SRC"], ys, arr_right, ys, SRC_W)
            via_stack(c, L["SRC"], ys, "METAL3", "METAL4")
            add(lpts, "SRC", ys)
            oy = up(yg - gr_rel)
            c.place(rdc, x_bank0, oy)
            ia, ib = divmod(r, self.nb)
            tb = rdp["GR"].moved(x_bank0, oy)
            wire(c, "METAL3", x_j, yg, tb.left + 0.14, yg)
            for net, line in (("A", f"RA{ia}"), ("B", f"RB{ib}"), ("VG", "VG"), ("OFF", "OFF"),
                              ("VSS", "VSS"), ("VDD", "AVDD")):
                tb = rdp[net].moved(x_bank0, oy)
                yy = tb.center().y
                xl = R_[line]
                wire(c, "METAL3", tb.right - 0.14, yy, xl, yy)
                via_stack(c, xl, yy, "METAL3", "METAL4")
                add(rpts, "SRC" if line == "OFF" else line, yy)

        # ---- CA/CB bus: left lines -> right zone copies
        for k in range(nbus):
            n = f"CA{k}" if k < nca else f"CB{k - nca}"
            yy = up(y_bus0 + k * BUS_PITCH)
            wire(c, "METAL3", L[n], yy, Z[n], yy)
            via_stack(c, L[n], yy, "METAL3", "METAL4")
            via_stack(c, Z[n], yy, "METAL3", "METAL4")
            add(lpts, n, yy)
            add(zpts, n, yy)

        # ---- zone: column sets
        for side in (0, 1):
            ox = p1x if side == 0 else p2x
            for k, ci in enumerate(assign[side]):
                oy = up(y_zone0 + k * zpitch - csb.bottom)
                c.place(csc, ox, oy)
                ia, ib = divmod(ci, ncb)
                for net, line in (("A", f"CA{ia}"), ("B", f"CB{ib}"), ("VSS", "VSS"),
                                  ("VDD", "AVDD"), ("DF", "DF"), ("DS", "DS"), ("SRC", "SRC")):
                    tb = csp[net].moved(ox, oy)
                    yy = tb.center().y
                    if side == 0:
                        xl = L[line]
                        wire(c, "METAL3", xl, yy, tb.left + 0.14, yy)
                        if line != "VSS" and (p_lane or line != "SRC"):
                            add(lpts, line, yy)
                    else:
                        xl = Z[line]
                        wire(c, "METAL3", tb.right - 0.14, yy, xl, yy)
                        add(zpts, line, yy)
                    via_stack(c, xl, yy, "METAL3", "METAL4")
                # DC: the cell's lowest track, extended to its column, up to M5
                tb = csp["DC"].moved(ox, oy)
                yy = tb.center().y
                xcol = cols[ci]["xc"]
                # land on the cell's own DC via when the column is within a stack pitch of one
                # (two stacks closer than that leave M3/M4 notches and V3 spacing errors)
                xv = xcol
                for ax, _, _ in self.cs.netpts["DC"]:
                    if abs(ox + ax - xcol) < 0.75:
                        xv = ox + ax
                wire(c, "METAL3", min(xv, tb.left + 0.14), yy, max(xv, tb.right - 0.14), yy)
                via_stack(c, xv, yy, "METAL3", "METAL5")
                if xv != xcol:
                    wire(c, "METAL5", xv, yy, xcol, yy, 0.44)
                ylo = min(col_y[ci]) if col_y[ci] else yy - 1.0
                wire(c, "METAL5", xcol, ylo, xcol, yy, COL_W)
        self.colx = [col["xc"] for col in cols]

        # ---- lane top, v1 geometry: join bars, then the head rows
        xh = {n: slot(i) for i, n in enumerate(HEADNETS)}
        xc = {n: up(CH_X0 + i * CH_PITCH) for i, n in enumerate(CTRL)}
        line_pts = {n: [] for n in HEADNETS + CTRL}
        joins = {"DF": ([L["DF"], Z["DF"]], "DF"), "DS": ([L["DS"], Z["DS"]], "DS"),
                 "VG": ([R_["VG"]], "VG"), "VD": ([], "VD"),
                 "AVDD": ([L["AVDD"], R_["AVDD"]], "AVDD")}
        jorder = ["DF", "DS", "VG", "VD", "AVDD"]
        if p_lane:
            joins["VS"] = ([L["SRC"], R_["SRC"]], "VS")
            jorder.append("VS")
        joins["VSS"] = ([R_["VSS"]], None)
        jorder.append("VSS")
        jy = {}
        y = up(Y_TOP + 2.0)
        for net in jorder:
            xs_, head = joins[net]
            if xs_:
                tx = xst["VSS"] if head is None else xh[head]
                for x in xs_ + [tx]:
                    via_stack(c, x, y, "METAL3", "METAL4")
                wire(c, "METAL3", min(xs_ + [tx]), y, max(xs_ + [tx]), y, 0.5)
                if head:
                    line_pts[head].append(y)
                jy[net] = y
            y = up(y + BAR_PITCH)
        for n in ("AVDD", "DF", "DS"):
            add(lpts, n, jy[n])
        add(zpts, "DF", jy["DF"])
        add(zpts, "DS", jy["DS"])
        for n in ("AVDD", "VG", "VSS"):
            add(rpts, n, jy[n])
        if p_lane:
            add(lpts, "SRC", jy["VS"])
            add(rpts, "SRC", jy["VS"])

        y = up(y + HEAD_GAP)
        for key, obj, conn in self.head:
            cc = obj.draw(ly)
            bb = cc.bbox()
            ox, oy = up(COL_X0_HEAD + 2.0 - bb.left), up(y - bb.bottom)
            c.place(cc, ox, oy)
            for tnet, (_, tb) in obj.pins.items():
                if tnet not in conn:
                    continue
                net = conn[tnet]
                tb = tb.moved(ox, oy)
                ty_ = tb.center().y
                if net in ("VDD", "VSS"):
                    xl = xst[net]
                else:
                    xl = xc[net] if net in xc else xh[net]
                    line_pts[net].append(ty_)
                wire(c, "METAL3", xl, ty_, tb.left + 0.14, ty_)
                via_stack(c, xl, ty_, "METAL3", "METAL4")
            y = up(oy + bb.top + HEAD_GAP)
        self.height = up(y + 1.0)
        top = self.height
        for n in CTRL:
            wire(c, "METAL4", xc[n], EDGE_Y, xc[n], max(line_pts[n]), LINE_W)
        for n in HEADNETS:
            if line_pts[n]:
                hi = top if n in GLOBAL else max(line_pts[n])
                wire(c, "METAL4", xh[n], min(line_pts[n]), xh[n], hi, LINE_W)

        # ---- channel lines
        pins_l = [f"CA{i}" for i in range(nca)] + [f"CB{i}" for i in range(ncb)]
        pins_r = [f"RA{i}" for i in range(self.na)] + [f"RB{i}" for i in range(self.nb)]
        for n, ys in lpts.items():
            if n == "VSS" or (n == "SRC" and not p_lane):
                continue                                   # on the VSS stripe
            lo = EDGE_Y if n in pins_l else min(ys)
            wire(c, "METAL4", L[n], lo, L[n], max(ys), LINE_W)
        full = {}
        for n, ys in rpts.items():
            if n in pins_r:
                wire(c, "METAL4", R_[n], EDGE_Y, R_[n], max(ys), LINE_W)
            else:
                full.setdefault(n, []).extend(ys)
        for n, ys in zpts.items():
            if n in ("VSS", "AVDD", "SRC"):
                full.setdefault(n, []).extend(ys)
            else:
                wire(c, "METAL4", Z[n], min(ys), Z[n], max(ys), LINE_W)
        for n, ys in full.items():
            wire(c, "METAL4", R_[n], min(ys), R_[n], max(ys), LINE_W)

        # ---- wells / thick-oxide marker over the array
        if p_lane or is_mv:
            x0a, x1a = x_arr0 - 0.6, arr_right + 0.6
            y0a, y1a = Y_ARR0 + 0.2, Y_ARR0 + R * ty - 0.2
            if p_lane:
                c.box("NWELL", dn(x0a), dn(y0a), up(x1a), up(y1a))
            if is_mv:
                c.box("DUALGATE", dn(x0a - 0.5), dn(y0a - 0.3), up(x1a + 0.5), up(y1a + 0.3))

        # ---- antenna ties at the foot of every gate-only line (F10), tap strip
        tied = ([xc[n] for n in CTRL if n != "CMP"] + [L[n] for n in pins_l]
                + [R_[n] for n in pins_r])
        for x in tied:
            xb_tie(c, x)
        c.box("NPLUS", dn(min(tied) - DIODE_W / 2 - T.IMP_ENC_COMP), dn(TIE_Y0 - 0.2),
              up(max(tied) + DIODE_W / 2 + T.IMP_ENC_COMP), up(TIE_Y1 + 0.2))
        TAP_Y = TIE_TAP_Y
        ty0, ty1 = TAP_Y - 0.2, TAP_Y + 0.2
        tx0, tx1 = up(xst["VSS"]), up(max(tied) + 1.0)
        c.box("COMP", tx0, ty0, tx1, ty1)
        c.box("PPLUS", tx0 - T.IMP_ENC_COMP, ty0 - T.IMP_ENC_COMP, tx1 + T.IMP_ENC_COMP,
              ty1 + T.IMP_ENC_COMP)
        k = 0
        while tx0 + 0.3 + k * 1.0 + T.CONT < tx1 - 0.07:
            cx = tx0 + 0.3 + k * 1.0
            c.box("CONTACT", cx, TAP_Y - T.CONT / 2, cx + T.CONT, TAP_Y + T.CONT / 2)
            k += 1
        c.box("METAL1", tx0, ty0 - 0.03, tx1, ty1 + 0.03)
        via_stack(c, xst["VSS"], TAP_Y, "METAL1", "METAL4")
        for n, (a, b) in STRIPE.items():
            c.box("METAL4", a, 0, b, top)

        self.x = {"ctrl": xc, "head": xh}
        self.bottom = ([(f"{n}", xc[n]) for n in CTRL] + [(n, L[n]) for n in pins_l]
                       + [(n, R_[n]) for n in pins_r])
        # lane-level names on every pin line: a predecode line no row/column of this lane uses
        # is a floating net, and floating nets are interchangeable to the matcher, which then
        # pairs them arbitrarily and the deck's port check (flag_missing_ports) fails
        for n, x in self.bottom:
            c.label("METAL4_LABEL", n, x, 0.6)
        self.geo = {"x_arr0": x_arr0, "arr_right": arr_right, "x_bank0": x_bank0, "ty": ty,
                    "y_bus0": y_bus0, "y_zone0": y_zone0, "zone_top": ztop, "zone_rows": m,
                    "p1": len(assign[0]), "p2": len(assign[1]), "rows": R, "cols": self.C,
                    "duts": len(self.cells)}
        self.width = LANE_PITCH
        return c
