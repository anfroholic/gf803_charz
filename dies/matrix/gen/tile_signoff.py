"""Tiling check for region A: site cells abutted into a 3-row x 2-column patch with one fixed
tile height. Catches DRC at the seams and checks that spine lines join vertically and ROW
bands join horizontally (LVS against a reference with one net per column line / per row).

    python3 dies/matrix/gen/tile_signoff.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from charzlib.cells.mosfet import Mosfet               # noqa: E402
from charzlib.cells.row import unique_subckts          # noqa: E402
from charzlib.geom import Cell, Drawable               # noqa: E402
from charzlib.verify import signoff                    # noqa: E402
from site_cell import SITE_PINS, SPINE, Site           # noqa: E402

H = 90.0
COLS = [  # each column: its sites bottom to top
    [Site(Mosfet("nfet_03v3", 0.22, 0.28), height=H), Site(None, height=H),
     Site(Mosfet("nfet_06v0", 1, 0.7), height=H)],
    [Site(Mosfet("pfet_03v3", 10, 0.28), height=H), Site(Mosfet("pfet_03v3", 0.5, 2), height=H),
     Site(None, height=H)],
]


class Patch(Drawable):
    name = "tile_patch"

    def netlist(self):
        insts = []
        for ci, col in enumerate(COLS):
            for ri, st in enumerate(col):
                # VSS is one net: the substrate joins every column's VSS taps
                nodes = [("VSS" if p == "VSS" else f"ROW{ri}" if p == "ROW" else f"{p}_{ci}")
                         for p in SITE_PINS]
                insts.append(f"X{ci}_{ri} {' '.join(nodes)} {st.name}")
        pins = sorted({n for line in insts for n in line.split()[1:-1]})
        top = f".subckt {self.name} {' '.join(pins)}\n" + "\n".join(insts) + "\n.ends\n"
        return unique_subckts(*[st.netlist() for col in COLS for st in col], top)

    def _draw(self, ly):
        c = Cell(ly, self.name)
        x = 0.0
        for ci, col in enumerate(COLS):
            for ri, st in enumerate(col):
                st.draw(ly)
                c.place(st.draw(ly), x, ri * H)
            w = col[0].size[0]
            # top-level labels: column lines at the top, rows at the left
            xs, xx = {}, 1.0
            for net, layer, wd in SPINE:
                c.label(layer + "_LABEL", "VSS" if net == "VSS" else f"{net}_{ci}",
                        x + round(xx + wd / 2, 3), len(col) * H - 0.5)
                xx += wd + 1.2
            x += w
        for ri in range(len(COLS[0])):
            c.label("METAL3_LABEL", f"ROW{ri}", 0.5, ri * H + 1.0)
        return c


if __name__ == "__main__":
    ok = signoff.run([Patch()], "build/matrix/tile_signoff", "tile_signoff")
    sys.exit(0 if ok else 1)
