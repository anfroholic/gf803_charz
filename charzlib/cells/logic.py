"""Small static logic drawn from charzlib.cells.mosfet, for 5 V control inside analog arrays.

AndSelect: ENB = NAND(A, B), EN = NOT ENB = A AND B. Six 6 V devices (nfet_06v0 / pfet_06v0),
each a strapped single finger with its own tap, routed by charzlib.route.track_route.
Bigger than a standard cell (the matrix die's PLAN.md D16 has the trade), but it is built and
signed off by the same generator and flow as the switches it drives.

    series node X:  n_a (G = A, D = ENB, S = X)  over  n_b (G = B, D = X, S = VSS)
    pull-ups:       p_a (G = A), p_b (G = B): S = VDD, D = ENB
    inverter:       n_i, p_i: G = ENB, D = EN
Pins (METAL3 tracks): A B ENB EN above the row; X VSS VDD below.
"""
from dataclasses import dataclass, field

from ..geom import Cell, Drawable, up, dn
from ..route import track_route
from .mosfet import Mosfet

GAP = 1.5          # between device cells; pfets share VDD wells, so any gap is legal there


@dataclass
class AndSelect(Drawable):
    wn: float = 1.0
    wp: float = 2.0
    ln: float = 0.70
    lp: float = 0.55
    name: str = "and_select06"
    pins: dict = field(default_factory=dict)

    def __post_init__(self):
        n = lambda: Mosfet("nfet_06v0", self.wn, self.ln, strap=True)   # noqa: E731
        p = lambda: Mosfet("pfet_06v0", self.wp, self.lp, strap=True)   # noqa: E731
        self.dev = {"n_a": n(), "n_b": n(), "n_i": n(), "p_a": p(), "p_b": p(), "p_i": p()}

    def netlist(self) -> str:
        n, p = self.dev["n_a"].name, self.dev["p_a"].name
        lines = [f".subckt {self.name} A B ENB EN X VSS VDD",
                 # device subckt pin order: S D G B
                 f"Xna X ENB A VSS {n}", f"Xnb VSS X B VSS {n}", f"Xni VSS EN ENB VSS {n}",
                 f"Xpa VDD ENB A VDD {p}", f"Xpb VDD ENB B VDD {p}", f"Xpi VDD EN ENB VDD {p}",
                 ".ends"]
        return self.dev["n_a"].subckt() + self.dev["p_a"].subckt() + "\n".join(lines) + "\n"

    def _draw(self, ly) -> Cell:
        c = Cell(ly, self.name)
        x = 0.0
        at = {}
        for key in ("n_a", "n_b", "n_i", "p_a", "p_b", "p_i"):
            m = self.dev[key]
            mc = m.draw(ly)
            bb = mc.bbox()
            ox = up(x - bb.left)
            c.place(mc, ox, 0)
            at[key] = {pin: (px + ox, py, lay) for pin, (px, py, lay) in m.access.items()}
            x = ox + bb.right + GAP
        nets = {
            "A": [at["n_a"]["G"], at["p_a"]["G"]],
            "B": [at["n_b"]["G"], at["p_b"]["G"]],
            "ENB": [at["n_a"]["D"], at["p_a"]["D"], at["p_b"]["D"], at["n_i"]["G"], at["p_i"]["G"]],
            "EN": [at["n_i"]["D"], at["p_i"]["D"]],
            "X": [at["n_a"]["S"], at["n_b"]["D"]],
            "VSS": [at["n_b"]["S"], at["n_i"]["S"]] + [at[k]["B"] for k in ("n_a", "n_b", "n_i")],
            "VDD": [at[k]["S"] for k in ("p_a", "p_b", "p_i")] + [at[k]["B"] for k in ("p_a", "p_b", "p_i")],
        }
        bb = c.bbox()
        tr = track_route(c, nets, up(bb.top + 1.0), down=("X", "VSS", "VDD"),
                         y0_down=dn(bb.bottom - 1.0))
        self.pins = {k: ("METAL3", b) for k, b in tr.items()}
        return c
