"""6 V transmission gate for analog switch matrices (nfet_06v0 + pfet_06v0, 5 V gate drive).

Layout: nfet on the left, pfet on the right, both from charzlib.cells.mosfet with the SAME
width per finger, so their strap bars line up:
  A    = both sources: the M1 source bars, bridged in M1
  B    = both drains:  the M2 drain bars, bridged in M2
  EN   = nfet gate bar (M1), ENB = pfet gate bar (M1)  -- on when EN = 5 V, ENB = 0
  VSS  = nfet substrate tap (M1)
  WELL = pfet nwell tap (M1) -- a separate pin, so a switch can sit in a guard well

Pins are labelled in this cell on copies of the child shapes, so the extracted subcircuit has
exactly these six pins.
"""
from dataclasses import dataclass, field

from .. import tech as T
from ..geom import Cell, Drawable, dn, up
from .mosfet import Mosfet

LN, LP = 0.70, 0.55        # nfet_06v0 / pfet_06v0 minimum L
NWELL_GAP = 2.0            # nfet COMP to pfet nwell (DF.16_MV needs 0.60); the rest of the gap
                           # holds the A and B via stacks clear of the drain straps and the tap


@dataclass
class TG(Drawable):
    wn: float              # total nfet width, um
    wp: float              # total pfet width, um
    wf: float = 1.0        # width per finger (both devices)
    ln: float = LN
    lp: float = LP
    name: str = ""
    pins: dict = field(default_factory=dict)
    access: dict = field(default_factory=dict)  # pin -> (x, y, layer): where a via stack may land

    def __post_init__(self):
        nn, np_ = self.wn / self.wf, self.wp / self.wf
        if abs(nn - round(nn)) > 1e-9 or abs(np_ - round(np_)) > 1e-9:
            raise ValueError(f"TG widths {self.wn}/{self.wp} are not multiples of wf={self.wf}")
        self.n = Mosfet("nfet_06v0", self.wf, self.ln, nf=int(round(nn)), strap=True)
        self.p = Mosfet("pfet_06v0", self.wf, self.lp, nf=int(round(np_)), strap=True)
        if not self.name:
            self.name = (f"tg06_n{self.wn:g}_p{self.wp:g}_f{self.wf:g}"
                         + ("" if (self.ln, self.lp) == (LN, LP) else f"_l{self.ln:g}_{self.lp:g}")
                         ).replace(".", "p")

    def netlist(self) -> str:
        return (self.n.subckt() + self.p.subckt()
                + f".subckt {self.name} A B EN ENB VSS WELL\n"
                f"Xn A B EN VSS {self.n.name}\n"
                f"Xp A B ENB WELL {self.p.name}\n.ends\n")

    def _draw(self, ly) -> Cell:
        c = Cell(ly, self.name)
        nc = self.n.draw(ly)
        pc = self.p.draw(ly)
        n_comp = nc.layer_bbox("COMP")
        p_nw = pc.layer_bbox("NWELL")
        dx = up(n_comp.right + NWELL_GAP - p_nw.left)
        c.place(nc, 0, 0)
        c.place(pc, dx, 0)

        def moved(pin, mosfet, ox):
            lay, b = mosfet.pins[pin]
            return lay, b.moved(ox, 0)

        _, ns = moved("S", self.n, 0)
        _, ps = moved("S", self.p, dx)
        _, nd = moved("D", self.n, 0)
        _, pd = moved("D", self.p, dx)
        assert abs(ns.bottom - ps.bottom) < 1e-6 and abs(nd.bottom - pd.bottom) < 1e-6, \
            "n and p strap bars do not line up"
        # A: source bridge in M1. It passes under the pfet's tap, which on short devices is
        # taller than the device (DF.9 minimum area) and hangs below the source bar: drop the
        # bridge below it when that happens, with each source bar extended down to it.
        _, ptap = moved("B", self.p, dx)
        y1 = min(ns.top, dn(ptap.bottom - T.METAL_S["METAL1"]))
        y0 = min(ns.bottom, y1 - 0.40)
        a = c.box("METAL1", ns.left, y0, ps.right, y1)
        for bar in (ns, ps):
            c.box("METAL1", bar.left, y0, bar.right, bar.top)
        b = c.box("METAL2", nd.left, nd.bottom, pd.right, nd.top)        # B: drain bridge
        # one DUALGATE over both devices: two separate markers closer than DV.2's 0.44 fail
        dg = nc.layer_bbox("DUALGATE") + pc.layer_bbox("DUALGATE").moved(dx, 0)
        c.box("DUALGATE", dg.left, dg.bottom, dg.right, dg.top)
        pins = {"A": ("METAL1", a), "B": ("METAL2", b)}
        for pin, mos, ox, src in (("EN", self.n, 0, "G"), ("ENB", self.p, dx, "G"),
                                  ("VSS", self.n, 0, "B"), ("WELL", self.p, dx, "B")):
            lay, bx = moved(src, mos, ox)
            pins[pin] = (lay, c.box(lay, bx.left, bx.bottom, bx.right, bx.top))
        # access points for via stacks up to M3/M4 (spacing checked by the router):
        # A, B in the n-p gap, well clear of the last drain strap and the pfet tap;
        # EN/ENB at each gate bar extended left over source column 0 (no M2 near it);
        # VSS/WELL at the tap centres
        gap_x0 = n_comp.right
        acc = {"A": (up(gap_x0 + 1.0), a.center().y, "METAL1"),
               "B": (up(gap_x0 + 1.8), b.center().y, "METAL2")}
        for pin, mos, ox in (("EN", self.n, 0), ("ENB", self.p, dx)):
            _, g = moved("G", mos, ox)
            _, s0 = moved("S", mos, ox)               # strapped: the S bar; column 0 is its left end
            x = dn(s0.left + 0.19)                     # centre of source column 0
            c.box("METAL1", x - 0.20, g.bottom, g.left, g.top)
            acc[pin] = (x, g.center().y, "METAL1")
        for pin in ("VSS", "WELL"):
            bx = pins[pin][1]
            acc[pin] = (dn(bx.center().x), dn(bx.center().y), "METAL1")
        for pin, (lay, bx) in pins.items():
            c.label(lay + "_LABEL", pin, bx.center().x, bx.center().y)
        self.pins, self.access = pins, acc
        return c


TSW_GAP = 1.5     # between TG cells in the T-switch row (DV.2 0.44, NW.2b 1.7 is met by the
                  # nfet that always sits between a guard well and the VDD well)


@dataclass
class TSwitch(Drawable):
    """Guarded T-switch (matrix die PLAN.md D3/D11):

        BUS -|TG a, pfet well = GUARD|- MID -|TG b, pfet well = VDD|- DUT
        MID -|pull TG, on when the switch is off, pfet well = GUARD|- GUARD

    Pins (METAL3 tracks above the row): BUS MID DUT GUARD EN ENB VSS VDD.
    MID is brought out so a test structure can probe it; a site cell leaves it internal.
    """
    wn: float
    wp: float
    wf: float = 1.0
    pull: tuple = (2, 4, 1.0)      # pull TG (wn, wp, wf)
    name: str = ""
    pins: dict = field(default_factory=dict)

    def __post_init__(self):
        self.tg = TG(self.wn, self.wp, self.wf)
        self.pl = TG(*self.pull)
        if not self.name:
            self.name = f"tsw06_n{self.wn:g}_p{self.wp:g}_f{self.wf:g}".replace(".", "p")

    def netlist(self) -> str:
        seen, out = set(), []
        for t in (self.tg, self.pl):
            for chunk in (t.n.subckt(), t.p.subckt()):
                if chunk not in seen:
                    seen.add(chunk)
                    out.append(chunk)
        for t in {self.tg.name: self.tg, self.pl.name: self.pl}.values():
            out.append(f".subckt {t.name} A B EN ENB VSS WELL\n"
                       f"Xn A B EN VSS {t.n.name}\nXp A B ENB WELL {t.p.name}\n.ends\n")
        out.append(f".subckt {self.name} BUS MID DUT GUARD EN ENB VSS VDD\n"
                   f"Xa BUS MID EN ENB VSS GUARD {self.tg.name}\n"
                   f"Xb MID DUT EN ENB VSS VDD {self.tg.name}\n"
                   f"Xp MID GUARD ENB EN VSS GUARD {self.pl.name}\n.ends\n")
        return "".join(out)

    def _draw(self, ly) -> Cell:
        from ..route import track_route
        c = Cell(ly, self.name)
        ca = self.tg.draw(ly)
        acc_tg = dict(self.tg.access)
        cp = self.pl.draw(ly)
        acc_pl = dict(self.pl.access)
        # row: TG a | pull | TG b, bottoms aligned at y = 0 (each TG's channel bottom)
        xa = 0.0
        xp = up(xa + ca.bbox().right + TSW_GAP - cp.bbox().left)
        xb = up(xp + cp.bbox().right + TSW_GAP - ca.bbox().left)
        c.place(ca, xa, 0)
        c.place(cp, xp, 0)
        c.place(ca, xb, 0)

        def at(acc, pin, ox):
            x, y, lay = acc[pin]
            return (x + ox, y, lay)

        nets = {
            "BUS": [at(acc_tg, "A", xa)],
            "MID": [at(acc_tg, "B", xa), at(acc_tg, "A", xb), at(acc_pl, "A", xp)],
            "DUT": [at(acc_tg, "B", xb)],
            "GUARD": [at(acc_tg, "WELL", xa), at(acc_pl, "B", xp), at(acc_pl, "WELL", xp)],
            "EN": [at(acc_tg, "EN", xa), at(acc_tg, "EN", xb), at(acc_pl, "ENB", xp)],
            "ENB": [at(acc_tg, "ENB", xa), at(acc_tg, "ENB", xb), at(acc_pl, "EN", xp)],
            "VSS": [at(acc_tg, "VSS", xa), at(acc_tg, "VSS", xb), at(acc_pl, "VSS", xp)],
            "VDD": [at(acc_tg, "WELL", xb)],
        }
        y0 = up(c.bbox().top + 1.0)
        self.pins = {n: ("METAL3", b) for n, b in track_route(c, nets, y0).items()}
        return c
