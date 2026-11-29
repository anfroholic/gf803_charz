"""Switched-site lane inside dut_band v3 (dies/fpga/PLAN.md F16).

A v1 lane (band.Lane: two columns of guarded charzlib sites, Kelvin force/sense at the DUT,
~0.1 pA off-switch floor) that plugs into the crossbar band (xband.XBand) next to crossbar
lanes. It exposes exactly a crossbar lane's pins, so the band's ports, the chip wiring and the
RTL select bus do not change; only what the lane's 45 select lines mean does:

    select bit k (the lane's bus {CB, CA, RB, RA}, RA0 = bit 0):
        k <  R      ROW k   (one-hot; row 0 of each column is the empty reference site)
        k == R + c  COL c   (c = 0, 1)
        k >  R + 1  unused  (an M4 pin stub, no load)

rtl/fc_lane_site.sv drives it (fc_lane_engine with SITE = 1, mask `XB_SITE_LANES).
"""
import os
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from band import CTRL, COL_X0, EDGE_Y, LINE_W, Lane   # noqa: E402
from charzlib.geom import up                         # noqa: E402
from charzlib.route import wire                      # noqa: E402

SITE_ROWS = 34      # the most the v1 channel holds (slot(R-1) + 1 < COL_X0); 3 + 34 x 90 um
                    # plus the head stays under the crossbar lanes' top
STUB_X0 = 30.0      # unused select pins: M4 stubs under column 0, right of its COL line (~21)
STUB_TOP = 1.4      # (the sites start at y = 3; nothing else is on M4 below them)


def sel_names(na, nb, nca, ncb):
    return ([f"RA{i}" for i in range(na)] + [f"RB{i}" for i in range(nb)]
            + [f"CA{i}" for i in range(nca)] + [f"CB{i}" for i in range(ncb)])


@dataclass
class SiteLane(Lane):
    na: int = 15
    nb: int = 16
    nca: int = 6
    ncb: int = 8
    _STATE = ("pins", "x", "col_x", "height", "width", "cols_right", "bottom", "geo")

    def __post_init__(self):
        if not self.name:
            self.name = f"slane{self.idx}_{self.kind}"
        super().__post_init__()
        self.sel = sel_names(self.na, self.nb, self.nca, self.ncb)
        assert self.R + 2 <= len(self.sel), f"{self.name}: {self.R} rows + 2 columns > select bus"
        self.row_pin = {r: self.sel[r] for r in range(self.R)}
        self.col_pin = {c: self.sel[self.R + c] for c in range(2)}
        self.unused = self.sel[self.R + 2:]

    # -------------------------------------------------------------- nets / netlist
    def site_conn(self, c, r):
        conn = super().site_conn(c, r)
        conn["ROW"], conn["COL"] = self.row_pin[r], self.col_pin[c]
        return conn

    def pin_list(self):
        p = self.sel + CTRL
        p += ["FORCE", "SENSE", "VG", "VD"] + (["VS"] if self.kind == "p" else []) + ["AVDD", "VDD", "VSS"]
        return p

    # -------------------------------------------------------------- layout
    def _draw(self, ly):
        c = super()._draw(ly)
        xu = [up(COL_X0 + STUB_X0 + k * 1.12) for k in range(len(self.unused))]
        for k, x in enumerate(xu):
            assert min(abs(x - cx) for cx in self.col_x.values()) > 2.0, "stub on a COL line"
            wire(c, "METAL4", x, EDGE_Y, x, STUB_TOP, LINE_W)
        self.bottom = ([(n, self.x["ctrl"][n]) for n in CTRL]
                       + [(self.row_pin[r], self.x["row"][r]) for r in range(self.R)]
                       + [(self.col_pin[ci], self.col_x[ci]) for ci in range(2)]
                       + list(zip(self.unused, xu)))
        # lane-level names on every pin line, as the crossbar lanes do: the unused stubs are
        # floating nets, which the LVS matcher would otherwise pair arbitrarily
        for n, x in self.bottom:
            c.label("METAL4_LABEL", n, x, 0.6)
        self.geo = {"type": "site", "rows": self.R, "cols": 2,
                    "duts": sum(d is not None for col in self.cols for d in col)}
        return c
