"""Region A site cell (PLAN.md D3, D5, D8, D9, D11, D12, D16, D17).

One DUT and everything that selects it, as a tile: sites abut vertically into a column
(spine lines run the full height) and horizontally into rows (the ROW band runs the full width).

    rows, bottom to top: ROW band | select logic | DUT | park pair | T(DS) | T(DF) | T(G)
    left:  the column spine -- M5: DF, S, VDD, VSS;  M4: G, DS, GG, GD, B, COL
    right: the local channel -- M4: EN, ENB, DG (DUT gate), DD (DUT drain), ROW

Every row cell exposes its nets as METAL3 tracks; a track runs left to its spine line or right
to its local line. Site pins: G DF DS S B GG GD VDD VSS COL ROW.
"""
import os
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from charzlib.cells.logic import AndSelect          # noqa: E402
from charzlib.cells.mosfet import Mosfet            # noqa: E402
from charzlib.cells.row import RoutedRow, unique_subckts  # noqa: E402
from charzlib.cells.switch import TG, TSwitch       # noqa: E402
from charzlib.geom import Cell, Drawable, dn, up             # noqa: E402
from charzlib.route import via_stack, wire          # noqa: E402

# D8 / D12 sizes
T_SMALL = dict(wn=2, wp=4, wf=1)
T_FORCE = dict(wn=25, wp=50, wf=5)
PARK = dict(wn=0.36, wp=0.36, wf=0.36, ln=1, lp=1)

# spine lines, left to right: (net, layer, width)
SPINE = [("DF", "METAL5", 2.0), ("S", "METAL5", 2.0), ("VDD", "METAL5", 1.0),
         ("VSS", "METAL5", 1.0), ("G", "METAL4", 0.6), ("DS", "METAL4", 0.6),
         ("GG", "METAL4", 0.6), ("GD", "METAL4", 0.6), ("B", "METAL4", 0.6),
         ("COL", "METAL4", 0.6)]
SPINE_GAP = 1.2
LOCAL = ["EN", "ENB", "DG", "DD", "ROW"]
LOCAL_PITCH = 1.0
ROW_GAP = 2.0
ROW_BAND_Y = 1.0
TSW_PINS = ["BUS", "MID", "DUT", "GUARD", "EN", "ENB", "VSS", "VDD"]
LOGIC_PINS = ["A", "B", "ENB", "EN", "X", "VSS", "VDD"]
SITE_PINS = ["G", "DF", "DS", "S", "B", "GG", "GD", "VDD", "VSS", "COL", "ROW"]


def _park_row():
    park = TG(**PARK)
    return RoutedRow(
        name="site_parks", children={"pg": park, "pd": park},
        pinorder={"pg": ["A", "B", "EN", "ENB", "VSS", "WELL"],
                  "pd": ["A", "B", "EN", "ENB", "VSS", "WELL"]},
        nets={"DG": [("pg", "A")], "DD": [("pd", "A")], "S": [("pg", "B"), ("pd", "B")],
              "PEN": [("pg", "EN"), ("pd", "EN")], "PENB": [("pg", "ENB"), ("pd", "ENB")],
              "VSS": [("pg", "VSS"), ("pd", "VSS")], "VDD": [("pg", "WELL"), ("pd", "WELL")]})


def _dut_row(dut: Mosfet):
    return RoutedRow(
        name=f"site_dut_{dut.name}", children={"dut": dut},
        pinorder={"dut": ["S", "D", "G", "B"]},
        nets={"G": [("dut", "G")], "D": [("dut", "D")], "S": [("dut", "S")], "B": [("dut", "B")]},
        down=("D", "S", "B"))


@dataclass
class Site(Drawable):
    dut: Mosfet = None        # None = empty site (D7)
    height: float = None      # fixed tile height (all sites in an array share one); None = natural
    name: str = ""
    pins: dict = field(default_factory=dict)

    def __post_init__(self):
        self.t_small = TSwitch(**T_SMALL)
        self.t_force = TSwitch(**T_FORCE)
        self.logic = AndSelect()
        self.parks = _park_row()
        self.dutrow = _dut_row(self.dut) if self.dut else None
        if not self.name:
            self.name = ("site_" + (self.dut.name if self.dut else "empty")
                         + (f"_h{self.height:g}".replace(".", "p") if self.height else ""))
        # row stack bottom to top: (key, cell object, {cell net: site net}, {cell net: side})
        tsw = lambda bus, guard, dut: (   # noqa: E731
            {"BUS": bus, "DUT": dut, "GUARD": guard, "EN": "EN", "ENB": "ENB",
             "VSS": "VSS", "VDD": "VDD"})
        self.rows = [("logic", self.logic, {"A": "ROW", "B": "COL", "ENB": "ENB", "EN": "EN",
                                             "VSS": "VSS", "VDD": "VDD"})]
        if self.dutrow:
            # D19: an nFET's bulk is the substrate, already VSS through every switch nfet's tap;
            # only pFET DUTs (A2) put their nwell on the B line
            bulk = "B" if self.dut.is_p else "VSS"
            self.rows.append(("dut", self.dutrow, {"G": "DG", "D": "DD", "S": "S", "B": bulk}))
        self.rows += [("parks", self.parks, {"DG": "DG", "DD": "DD", "S": "S", "PEN": "ENB",
                                             "PENB": "EN", "VSS": "VSS", "VDD": "VDD"}),
                      ("tds", self.t_small, tsw("DS", "GD", "DD")),
                      ("tdf", self.t_force, tsw("DF", "GD", "DD")),
                      ("tg", self.t_small, tsw("G", "GG", "DG"))]

    # ------------------------------------------------------------ reference netlist
    def netlist(self) -> str:
        insts = []
        for key, obj, conn in self.rows:
            order = {"logic": LOGIC_PINS, "dut": list(self.dutrow.nets) if self.dutrow else [],
                     "parks": list(self.parks.nets)}.get(key, TSW_PINS)
            nodes = [conn.get(p, f"_{key}_{p}") for p in order]
            insts.append(f"X{key} {' '.join(nodes)} {obj.name}")
        top = (f".subckt {self.name} {' '.join(SITE_PINS)}\n" + "\n".join(insts) + "\n.ends\n")
        return unique_subckts(*[obj.netlist() for _, obj, _ in self.rows], top)

    # ------------------------------------------------------------ layout
    def _draw(self, ly) -> Cell:
        c = Cell(ly, self.name)
        # spine x positions
        sx, x = {}, 1.0
        for net, layer, w in SPINE:
            sx[net] = (up(x + w / 2), layer, w)
            x += w + SPINE_GAP
        x_rows = up(x + 1.0)

        # rows
        y = up(ROW_BAND_Y + 2.0)
        placed = []          # (key, conn, {track net: box in site coords})
        for key, obj, conn in self.rows:
            cc = obj.draw(ly)
            bb = cc.bbox()
            oy = up(y - bb.bottom)
            c.place(cc, x_rows - bb.left, oy)
            tracks = {n: b.moved(x_rows - bb.left, oy) for n, (_, b) in obj.pins.items()}
            placed.append((key, conn, tracks))
            y = oy + bb.top + ROW_GAP
        height = up(y + 1.0)
        if self.height:
            if height > self.height + 1e-9:
                raise ValueError(f"{self.name}: needs {height:.2f} um, tile height is {self.height}")
            height = self.height
        right = max(t.right for _, _, tr in placed for t in tr.values())
        right = max(right, c.bbox().right)
        lx = {n: up(right + 1.5 + i * LOCAL_PITCH) for i, n in enumerate(LOCAL)}
        width = up(lx[LOCAL[-1]] + 1.5)

        # ROW band across the full width
        wire(c, "METAL3", 0, ROW_BAND_Y, width, ROW_BAND_Y, 0.5)
        local_y = {n: [] for n in LOCAL}
        local_y["ROW"].append(ROW_BAND_Y)
        via_stack(c, lx["ROW"], ROW_BAND_Y, "METAL3", "METAL4")

        for key, conn, tracks in placed:
            for tnet, snet in conn.items():
                tb = tracks[tnet]
                ty = tb.center().y
                if snet in sx:                       # left, to the spine
                    xs, layer, _ = sx[snet]
                    wire(c, "METAL3", xs, ty, tb.left + 0.14, ty)
                    via_stack(c, xs, ty, "METAL3", layer)
                else:                                # right, to the local channel
                    xl = lx[snet]
                    wire(c, "METAL3", tb.right - 0.14, ty, xl, ty)
                    via_stack(c, xl, ty, "METAL3", "METAL4")
                    local_y[snet].append(ty)
        for n, ys in local_y.items():
            if len(ys) > 1:
                wire(c, "METAL4", lx[n], min(ys), lx[n], max(ys))

        # spine lines, full height, labelled at the top
        for net, (xs, layer, w) in sx.items():
            c.box(layer, dn(xs - w / 2), 0, dn(xs - w / 2) + w, height)
            c.label(layer + "_LABEL", net, xs, height - 0.5)
        c.label("METAL3_LABEL", "ROW", 0.5, ROW_BAND_Y)
        self.size = (width, height)
        return c
