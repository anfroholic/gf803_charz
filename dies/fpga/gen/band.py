"""dut_band: the FPGA die's analog hard macro (dies/fpga/PLAN.md §11, F3/F4).

N lanes side by side. A lane, left to right:

    | VDD VSS | channel: 8 control lines, then ROW lines | column 0 | column 1 |
      stripes   (M4 verticals; ROW r ends at its row)    32 charzlib DUT sites each

and above the columns, bottom to top:

    join bars (M3)  -- column spines joined per net: DF, DS, VG(G+GG), VD(GD), SRC(S+B), AVDD, VSS
    lane head       -- CMP (AndSelect on DF), PRE (TG VD|VSS <-> DF), T(SENSE<->DS), T(FORCE<->DF)
                       each head row's M3 tracks run left to a channel line (the site cell's scheme)
and over every lane, the global bars (M3): FORCE SENSE VG VD VS AVDD, pinned at the top edge.

Lane nets: n lanes source/bulk = VSS, precharge from VD (DUT discharges DF);
           p lanes source/bulk = VS, precharge from VSS (DUT charges DF); guards GD = VD.
Digital pins are M4 stubs on the bottom edge: ROW[l*R+r], COL[l*2+c], FSEL[l] ... CMP[l].
VDD (core, comparators only) and VSS are full-height M4 stripes per lane: the chip PDN lays
its own macro-grid stripes on them (bldc_driver's analog-island method).
"""
import csv
import os
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from charzlib.cells.dutsite import SPINE, SPINE_GAP, Site   # noqa: E402
from charzlib.cells.logic import AndSelect                  # noqa: E402
from charzlib.cells.mosfet import Mosfet                    # noqa: E402
from charzlib.cells.row import RoutedRow, unique_subckts    # noqa: E402
from charzlib.cells.switch import TG, TSwitch               # noqa: E402
from charzlib import tech as T                              # noqa: E402
from charzlib.geom import Cell, Drawable, dn, up            # noqa: E402
from charzlib.route import via_stack, wire                  # noqa: E402

H_SITE = 90.0
CTRL = ["FSEL", "FSELB", "SSEL", "SSELB", "PRE", "PREB", "CEN", "CMP"]
HEADNETS = ["FORCE", "SENSE", "VG", "VD", "VS", "AVDD", "DF", "DS"]
GLOBAL = ["FORCE", "SENSE", "VG", "VD", "VS", "AVDD"]
STRIPE = {"VDD": (1.0, 4.0), "VSS": (5.0, 8.0)}     # lane-relative x of the M4 power stripes
CH_X0 = 10.0            # first channel line
CH_PITCH = 1.12         # 2 x the router's M4 track pitch (0.56)
LINE_W = 0.30
COL_X0 = 57.0           # column 0 origin (lane-relative)
LANE_PITCH = 243.0
BOTTOM = 3.0            # pin strip below the sites
BAR_PITCH = 1.6
HEAD_GAP = 2.5
GBAR_W = 2.0
EDGE_Y = up(LINE_W / 2)  # bottom-pin lines start here so no metal crosses the footprint edge
GBAR_PITCH = 4.0

T_LANE_F = dict(wn=50, wp=100, wf=10)
T_LANE_S = dict(wn=2, wp=4, wf=1)
PRE_TG = dict(wn=2, wp=4, wf=1)


# Antenna tie (DRC ANT.16_ii_ANT.5): a 2.9 mm M4 line ending on two 6 V gates is at ~870 against
# the 400 limit. The deck counts any contacted N+ COMP outside an nwell as diode area (x15), so a
# 0.6 x 1.4 um N+ diffusion on the line brings it to ~220. No diode_mk marker: LVS extracts no
# device from it, so the reference netlist is unchanged.
DIODE_Y = 2.2
DIODE_W, DIODE_H = 0.60, 1.40
TAP_Y = 5.0         # substrate tap strip for the ties (DF.14_LV: within 20 um)


def antenna_tie(c, x, y=DIODE_Y):
    c.box("COMP", dn(x - DIODE_W / 2), dn(y - DIODE_H / 2), dn(x - DIODE_W / 2) + DIODE_W,
          dn(y - DIODE_H / 2) + DIODE_H)
    for dy in (-0.35, 0.35):
        c.box("CONTACT", dn(x - T.CONT / 2), dn(y + dy - T.CONT / 2),
              dn(x - T.CONT / 2) + T.CONT, dn(y + dy - T.CONT / 2) + T.CONT)
    c.box("METAL1", dn(x - 0.17), dn(y - 0.52), dn(x - 0.17) + 0.34, dn(y - 0.52) + 1.04)
    via_stack(c, x, y, "METAL1", "METAL4")


def spine_x():
    sx, x = {}, 1.0
    for net, layer, w in SPINE:
        sx[net] = (up(x + w / 2), layer, w)
        x += w + SPINE_GAP
    return sx


@dataclass
class Lane(Drawable):
    idx: int
    kind: str                  # "n" | "p"
    cols: list                 # [[Mosfet|None] * R] * 2; row 0 of each column is None (empty)
    name: str = ""
    pins: dict = field(default_factory=dict)

    def __post_init__(self):
        assert self.kind in ("n", "p") and len(self.cols) == 2
        self.R = len(self.cols[0])
        self.sites = [[Site(d, height=H_SITE) for d in col] for col in self.cols]
        self.t_f = TSwitch(**T_LANE_F)
        self.t_s = TSwitch(**T_LANE_S)
        tg = TG(**PRE_TG)
        self.pre = RoutedRow(
            name="lane_pre", children={"tg": tg},
            pinorder={"tg": ["A", "B", "EN", "ENB", "VSS", "WELL"]},
            nets={"PSRC": [("tg", "A")], "DF": [("tg", "B")], "PRE": [("tg", "EN")],
                  "PREB": [("tg", "ENB")], "VSS": [("tg", "VSS")], "AVDD": [("tg", "WELL")]})
        self.cmp = AndSelect()
        if not self.name:
            self.name = f"lane{self.idx}_{self.kind}"
        self.src = "VSS" if self.kind == "n" else "VS"
        psrc = "VD" if self.kind == "n" else "VSS"
        # head rows bottom to top: (key, obj, {cell net: lane net})
        self.head = [
            ("cmp", self.cmp, {"A": "DF", "B": "CEN", "EN": "CMP", "VSS": "VSS", "VDD": "VDD"}),
            ("pre", self.pre, {"PSRC": psrc, "DF": "DF", "PRE": "PRE", "PREB": "PREB",
                               "VSS": "VSS", "AVDD": "AVDD"}),
            ("ts", self.t_s, {"BUS": "SENSE", "DUT": "DS", "GUARD": "VD", "EN": "SSEL",
                              "ENB": "SSELB", "VSS": "VSS", "VDD": "AVDD"}),
            ("tf", self.t_f, {"BUS": "FORCE", "DUT": "DF", "GUARD": "VD", "EN": "FSEL",
                              "ENB": "FSELB", "VSS": "VSS", "VDD": "AVDD"}),
        ]

    # -------------------------------------------------------------- nets / netlist
    def site_conn(self, c, r):
        s = self.src
        return {"G": "VG", "DF": "DF", "DS": "DS", "S": s, "B": s, "GG": "VG", "GD": "VD",
                "VDD": "AVDD", "VSS": "VSS", "COL": f"COL{c}", "ROW": f"ROW{r}"}

    def pin_list(self):
        p = [f"ROW{r}" for r in range(self.R)] + ["COL0", "COL1"] + CTRL
        p += ["FORCE", "SENSE", "VG", "VD"] + (["VS"] if self.kind == "p" else []) + ["AVDD", "VDD", "VSS"]
        return p

    def netlist(self) -> str:
        from charzlib.cells.dutsite import SITE_PINS
        insts = []
        for c, col in enumerate(self.sites):
            for r, st in enumerate(col):
                conn = self.site_conn(c, r)
                insts.append(f"Xs{c}_{r} {' '.join(conn[p] for p in SITE_PINS)} {st.name}")
        for key, obj, conn in self.head:
            order = {"cmp": ["A", "B", "ENB", "EN", "X", "VSS", "VDD"],
                     "pre": list(self.pre.nets)}.get(key, ["BUS", "MID", "DUT", "GUARD", "EN", "ENB",
                                                            "VSS", "VDD"])
            insts.append(f"X{key} {' '.join(conn.get(p, f'_{key}_{p}') for p in order)} {obj.name}")
        top = f".subckt {self.name} {' '.join(self.pin_list())}\n" + "\n".join(insts) + "\n.ends\n"
        subs = [st.netlist() for col in self.sites for st in col]
        subs += [obj.netlist() for _, obj, _ in self.head]
        return unique_subckts(*subs, top)

    # -------------------------------------------------------------- layout
    def _draw(self, ly) -> Cell:
        c = Cell(ly, self.name)
        R = self.R
        sx = spine_x()
        ws = None
        for ci, col in enumerate(self.sites):
            for r, st in enumerate(col):
                cc = st.draw(ly)
                ws = st.size[0]
                c.place(cc, COL_X0 + ci * ws, BOTTOM + r * H_SITE)
        ws = up(ws)
        self.cols_right = COL_X0 + 2 * ws
        y_top = BOTTOM + R * H_SITE

        xc = {n: up(CH_X0 + i * CH_PITCH) for i, n in enumerate(CTRL)}
        slot = lambda j: up(CH_X0 + (len(CTRL) + j) * CH_PITCH)   # noqa: E731
        xr = {r: slot(R - 1 - r) for r in range(R)}                # row 0 rightmost
        xh = {n: slot(i) for i, n in enumerate(HEADNETS)}
        assert slot(R - 1) + 1.0 < COL_X0, "channel overruns column 0"
        xs = {n: (up((a + b) / 2)) for n, (a, b) in STRIPE.items()}
        self.x = {"ctrl": xc, "row": xr, "head": xh, "stripe": xs}

        # ROW lines: bottom edge -> M3 stub into the row band of column 0 (band at site y=1.0)
        for r in range(R):
            yr = BOTTOM + r * H_SITE + 1.0
            wire(c, "METAL4", xr[r], EDGE_Y, xr[r], yr, LINE_W)
            via_stack(c, xr[r], yr, "METAL3", "METAL4")
            wire(c, "METAL3", xr[r], yr, COL_X0 + 0.5, yr, 0.5)
        # COL lines: each column's COL spine down to the bottom edge
        self.col_x = {}
        for ci in range(2):
            x = COL_X0 + ci * ws + sx["COL"][0]
            wire(c, "METAL4", x, up(sx["COL"][2] / 2), x, BOTTOM + 1.0, sx["COL"][2])
            self.col_x[ci] = x

        # join bars above the columns
        joins = [("DF", ["DF"]), ("DS", ["DS"]), ("VG", ["G", "GG"]), ("VD", ["GD"]),
                 ("AVDD", ["VDD"])]
        if self.kind == "n":
            joins.append(("VSS", ["VSS", "S", "B"]))
        else:
            joins += [("VS", ["S", "B"]), ("VSS", ["VSS"])]
        line_pts = {n: [] for n in HEADNETS + CTRL}
        y = up(y_top + 2.0)
        for net, spines in joins:
            pts = []
            for ci in range(2):
                for sp in spines:
                    x, layer, w = sx[sp]
                    x = COL_X0 + ci * ws + x
                    c.box(layer, dn(x - w / 2), y_top - 0.5, dn(x - w / 2) + w, up(y + 0.4))
                    via_stack(c, x, y, "METAL3", layer)
                    pts.append(x)
            if net in ("VSS",):
                xl = xs["VSS"]
                via_stack(c, xl, y, "METAL3", "METAL4")
            else:
                xl = xh[net]
                line_pts[net].append(y)
                via_stack(c, xl, y, "METAL3", "METAL4")
            wire(c, "METAL3", min(pts + [xl]), y, max(pts + [xl]), y, 0.5)
            y = up(y + BAR_PITCH)

        # lane head rows
        y = up(y + HEAD_GAP)
        for key, obj, conn in self.head:
            cc = obj.draw(ly)
            bb = cc.bbox()
            ox, oy = up(COL_X0 + 2.0 - bb.left), up(y - bb.bottom)
            c.place(cc, ox, oy)
            for tnet, (_, tb) in obj.pins.items():
                if tnet not in conn:
                    continue
                net = conn[tnet]
                tb = tb.moved(ox, oy)
                ty = tb.center().y
                if net in ("VDD", "VSS"):
                    xl = xs[net]
                else:
                    xl = xc[net] if net in xc else xh[net]
                    line_pts[net].append(ty)
                wire(c, "METAL3", xl, ty, tb.left + 0.14, ty)
                via_stack(c, xl, ty, "METAL3", "METAL4")
            y = up(oy + bb.top + HEAD_GAP)
        self.height = up(y + 1.0)
        top = self.height

        # channel lines
        for n in CTRL:
            wire(c, "METAL4", xc[n], EDGE_Y, xc[n], max(line_pts[n]), LINE_W)
        for n in HEADNETS:
            if not line_pts[n]:
                continue
            hi = top if n in GLOBAL else max(line_pts[n])
            wire(c, "METAL4", xh[n], min(line_pts[n]), xh[n], hi, LINE_W)
        # antenna ties at the foot of every gate-only line, one N+ strip under all of them
        tied = [xr[r] for r in range(R)] + [xc[n] for n in CTRL if n != "CMP"]
        for x in tied:
            antenna_tie(c, x)
        c.box("NPLUS", dn(min(tied) - DIODE_W / 2 - T.IMP_ENC_COMP), dn(DIODE_Y - DIODE_H / 2 - 0.2),
              up(max(tied) + DIODE_W / 2 + T.IMP_ENC_COMP), up(DIODE_Y + DIODE_H / 2 + 0.2))
        # DF.14: a P+ substrate tap within 20 um of every tie -- a strip just above them (the
        # channel has no front-end layers), tied in M1 to the lane's VSS stripe
        ty0, ty1 = TAP_Y - 0.2, TAP_Y + 0.2
        tx0, tx1 = up(xs["VSS"]), up(max(tied) + 1.0)
        c.box("COMP", tx0, ty0, tx1, ty1)
        c.box("PPLUS", tx0 - T.IMP_ENC_COMP, ty0 - T.IMP_ENC_COMP, tx1 + T.IMP_ENC_COMP,
              ty1 + T.IMP_ENC_COMP)
        k = 0
        while tx0 + 0.3 + k * 1.0 + T.CONT < tx1 - 0.07:
            cx = tx0 + 0.3 + k * 1.0
            c.box("CONTACT", cx, TAP_Y - T.CONT / 2, cx + T.CONT, TAP_Y + T.CONT / 2)
            k += 1
        c.box("METAL1", tx0, ty0 - 0.03, tx1, ty1 + 0.03)
        via_stack(c, xs["VSS"], TAP_Y, "METAL1", "METAL4")
        # power stripes, full lane height
        for n, (a, b) in STRIPE.items():
            c.box("METAL4", a, 0, b, top)
        self.width = LANE_PITCH
        return c


@dataclass
class Band(Drawable):
    lanes: list
    name: str = "dut_band"
    pins: dict = field(default_factory=dict)
    _STATE = ("pins", "size", "pin_rects")

    def pin_names(self):
        R = self.lanes[0].R
        N = len(self.lanes)
        names = [f"ROW[{i}]" for i in range(N * R)] + [f"COL[{i}]" for i in range(N * 2)]
        for n in CTRL:
            names += [f"{n}[{i}]" for i in range(N)]
        return names + GLOBAL + ["VDD", "VSS"]

    def netlist(self) -> str:
        R = self.lanes[0].R
        insts = []
        for ln in self.lanes:
            l = ln.idx
            m = {f"ROW{r}": f"ROW[{l * R + r}]" for r in range(R)}
            m.update({f"COL{c}": f"COL[{l * 2 + c}]" for c in range(2)})
            m.update({n: f"{n}[{l}]" for n in CTRL})
            insts.append(f"XL{l} {' '.join(m.get(p, p) for p in ln.pin_list())} {ln.name}")
        top = f".subckt {self.name} {' '.join(self.pin_names())}\n" + "\n".join(insts) + "\n.ends\n"
        return unique_subckts(*[ln.netlist() for ln in self.lanes], top)

    def _draw(self, ly) -> Cell:
        c = Cell(ly, self.name)
        R = self.lanes[0].R
        rects = {}
        lane_top = 0.0
        for k, ln in enumerate(self.lanes):
            ln.draw(ly)
            lane_top = max(lane_top, ln.height)
        # all lanes share one height so the global bars clear every head
        for k, ln in enumerate(self.lanes):
            c.place(ln.draw(ly), k * LANE_PITCH, 0)
        y = up(lane_top + 2.0)
        gy = {}
        width = len(self.lanes) * LANE_PITCH
        for n in GLOBAL:
            gy[n] = y
            wire(c, "METAL3", 1.0, y, width - 1.0, y, GBAR_W)
            y = up(y + GBAR_PITCH)
        # VDD and VSS bars tie every lane's stripes together inside the band, so the macro is
        # one VDD net and one VSS net on its own (LVS), not only once the chip PDN joins them
        for n in STRIPE:
            gy[n] = y
            wire(c, "METAL3", GBAR_W / 2, y, width - GBAR_W / 2, y, GBAR_W)
            for k in range(len(self.lanes)):
                a, b = STRIPE[n]
                via_stack(c, k * LANE_PITCH + (a + b) / 2, y, "METAL3", "METAL4", n=2)
            y = up(y + GBAR_PITCH)
        height = up(y + 2.0)
        for k, ln in enumerate(self.lanes):
            ox = k * LANE_PITCH
            for n in GLOBAL:
                if n == "VS" and ln.kind == "n":
                    continue
                x = ox + ln.x["head"][n]
                wire(c, "METAL4", x, ln.height - 0.5, x, gy[n], LINE_W)
                via_stack(c, x, gy[n], "METAL3", "METAL4")
            for n, (a, b) in STRIPE.items():
                c.box("METAL4", ox + a, ln.height - 0.5, ox + b, height)
                rects.setdefault(n, []).append(("METAL4", (ox + a, 0, ox + b, height)))
                c.label("METAL4_LABEL", n, ox + (a + b) / 2, height / 2)
            # bottom pins
            l = ln.idx
            stubs = [(f"ROW[{l * R + r}]", ln.x["row"][r]) for r in range(R)]
            stubs += [(f"COL[{l * 2 + ci}]", ln.col_x[ci]) for ci in range(2)]
            stubs += [(f"{n}[{l}]", ln.x["ctrl"][n]) for n in CTRL]
            for name, x in stubs:
                x0 = dn(ox + x - LINE_W / 2)
                rects[name] = [("METAL4", (x0, 0, x0 + LINE_W, 1.2))]
                c.label("METAL4_LABEL", name, ox + x, 0.5)
        # top pins: one M4 stub per global bar, spread along the left part of the top edge
        for i, n in enumerate(GLOBAL):
            x = up(COL_X0 + 40.0 + i * 6.0)      # above lane 0's columns: no channel lines there
            wire(c, "METAL4", x, gy[n], x, height - 0.5, 1.0)
            via_stack(c, x, gy[n], "METAL3", "METAL4", n=2)
            rects[n] = [("METAL4", (x - 0.5, height - 1.0, x + 0.5, height))]
            c.label("METAL4_LABEL", n, x, height - 0.5)
        # PR boundary (PR_bndry 0/0): LibreLane's Magic.StreamOut reads a macro's footprint from
        # it and fails without it
        c.box("PR_BNDRY", 0, 0, width, height)
        self.size = (width, height)
        self.pin_rects = rects
        return c

    # -------------------------------------------------------------- views for LibreLane
    def lef(self) -> str:
        w, h = self.size
        L = ["VERSION 5.7 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;',
             f"MACRO {self.name}", "  CLASS BLOCK ;", f"  FOREIGN {self.name} ;", "  ORIGIN 0 0 ;",
             f"  SIZE {w:.3f} BY {h:.3f} ;", "  SYMMETRY X Y ;"]
        out_pins = {f"CMP[{i}]" for i in range(len(self.lanes))}
        for name in self.pin_names():
            use = "POWER" if name == "VDD" else "GROUND" if name == "VSS" else "SIGNAL"
            d = "INOUT" if name in GLOBAL or use != "SIGNAL" else (
                "OUTPUT" if name in out_pins else "INPUT")
            L += [f"  PIN {name}", f"    DIRECTION {d} ;", f"    USE {use} ;", "    PORT"]
            for layer, (x0, y0, x1, y1) in self.pin_rects[name]:
                L += [f"      LAYER {layer.capitalize()} ;",
                      f"        RECT {x0:.3f} {y0:.3f} {x1:.3f} {y1:.3f} ;"]
            L += ["    END", f"  END {name}"]
        L += ["  OBS"]
        for m in ("Metal1", "Metal2", "Metal3"):
            L += [f"    LAYER {m} ;", f"      RECT 0.000 0.000 {w:.3f} {h:.3f} ;"]
        # Metal4 and Metal5: everything except the power stripes (the chip PDN lays its macro
        # grid on them and must be free to via up) and, on Metal4, the 1.2 um pin strips at
        # the top and bottom edges. The band draws no Metal5 over its stripes.
        # one hole per lane over its VDD+VSS pair, 1 um clear of both (the drawn metal is
        # >= 1.8 um away), so the PDN's 3 um straps meet no blockage at their spacing
        holes = []
        for k in range(len(self.lanes)):
            holes.append((k * LANE_PITCH + STRIPE["VDD"][0] - 1.0, k * LANE_PITCH + STRIPE["VSS"][1] + 1.0))
        for m, edge in (("Metal4", 1.2), ("Metal5", 0.0)):
            L += [f"    LAYER {m} ;"]
            x = 0.0
            for (a, b) in holes:
                if a > x:
                    L.append(f"      RECT {x:.3f} {edge:.3f} {a:.3f} {h - edge:.3f} ;")
                x = b
            L.append(f"      RECT {x:.3f} {edge:.3f} {w:.3f} {h - edge:.3f} ;")
        L += ["  END", f"END {self.name}", "END LIBRARY", ""]
        return "\n".join(L)

    def verilog(self) -> str:
        N, R = len(self.lanes), self.lanes[0].R
        return (f"// generated by dies/fpga/gen/band.py -- {N} lanes x 2 columns x {R} rows\n"
                "(* blackbox *)\nmodule dut_band (\n`ifdef USE_POWER_PINS\n"
                "    inout VDD,\n    inout VSS,\n`endif\n"
                "    inout AVDD,\n    inout FORCE,\n    inout SENSE,\n    inout VG,\n"
                "    inout VD,\n    inout VS,\n"
                f"    input  [{N * R - 1}:0] ROW,\n    input  [{N * 2 - 1}:0] COL,\n"
                + "".join(f"    input  [{N - 1}:0] {n},\n" for n in CTRL if n != "CMP")
                + f"    output [{N - 1}:0] CMP\n);\nendmodule\n")

    def manifest(self, path):
        R = self.lanes[0].R
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["lane", "kind", "col", "row", "row_bit", "col_bit", "device", "w_um",
                        "l_um", "nf", "sd_extra_um", "site_cell"])
            for ln in self.lanes:
                for ci, col in enumerate(ln.cols):
                    for r, d in enumerate(col):
                        w.writerow([ln.idx, ln.kind, ci, r, ln.idx * R + r, ln.idx * 2 + ci,
                                    d.flavor if d else "empty", d.w if d else "", d.l if d else "",
                                    d.nf if d else "", d.sd_extra if d else "",
                                    ln.sites[ci][r].name])
