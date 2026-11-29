"""dut_band v2: N crossbar lanes (xbar.XLane) side by side, with v1's top (global bars, M5 top
pins, power bars) and LEF unchanged. Only the bottom digital pins differ from v1:

    RA[l*NA + i], RB[l*NB + j]   row predecode, lane l: row r = RA[r // NB] & RB[r % NB]
    CA[l*NCA + i], CB[l*NCB + j] column predecode: column c = CA[c // NCB] & CB[c % NCB]
    FSEL[l] ... CMP[l]           as v1

dies/fpga/PLAN.md F14. v3 (F16): some lanes are switched-site lanes (slane.SiteLane) with the
same pins; their select lines carry one-hot ROW / COL (see slane.py).
"""
import csv
import os
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from band import (Band, CTRL, GLOBAL, STRIPE, LANE_PITCH, GBAR_W, GBAR_PITCH, LINE_W,  # noqa: E402
                  TOP_PIN_X, TOP_PIN_M4)
from charzlib.cells.row import unique_subckts   # noqa: E402
from slane import SiteLane                       # noqa: E402
from charzlib.geom import Cell, up              # noqa: E402
from charzlib.route import via_array, via_stack, wire   # noqa: E402

BUSES = ("RA", "RB", "CA", "CB")


@dataclass
class XBand(Band):
    name: str = "dut_band"

    def sizes(self):
        ln = self.lanes[0]
        s = {"RA": ln.na, "RB": ln.nb, "CA": ln.nca, "CB": ln.ncb}
        for o in self.lanes:
            assert (o.na, o.nb, o.nca, o.ncb) == (s["RA"], s["RB"], s["CA"], s["CB"]), \
                "every lane uses the same predecode sizes"
        return s

    def pin_names(self):
        s, N = self.sizes(), len(self.lanes)
        names = []
        for b in BUSES:
            names += [f"{b}[{i}]" for i in range(N * s[b])]
        for n in CTRL:
            names += [f"{n}[{i}]" for i in range(N)]
        return names + GLOBAL + ["VDD", "VSS"]

    def _band_pin(self, l, lane_pin):
        s = self.sizes()
        for b in BUSES:
            if lane_pin.startswith(b) and lane_pin[2:].isdigit():
                return f"{b}[{l * s[b] + int(lane_pin[2:])}]"
        if lane_pin in CTRL:
            return f"{lane_pin}[{l}]"
        return lane_pin

    def netlist(self) -> str:
        insts = []
        for ln in self.lanes:
            insts.append(f"XL{ln.idx} " + " ".join(self._band_pin(ln.idx, p) for p in ln.pin_list())
                         + f" {ln.name}")
        top = f".subckt {self.name} {' '.join(self.pin_names())}\n" + "\n".join(insts) + "\n.ends\n"
        return unique_subckts(*[ln.netlist() for ln in self.lanes], top)

    def _draw(self, ly) -> Cell:
        c = Cell(ly, self.name)
        rects = {}
        lane_top = 0.0
        for ln in self.lanes:
            ln.draw(ly)
            lane_top = max(lane_top, ln.height)
        for k, ln in enumerate(self.lanes):
            assert ln.idx == k
            c.place(ln.draw(ly), k * LANE_PITCH, 0)
        y = up(lane_top + 2.0)
        gy = {}
        width = len(self.lanes) * LANE_PITCH
        for n in GLOBAL:
            gy[n] = y
            wire(c, "METAL3", 1.0, y, width - 1.0, y, GBAR_W)
            y = up(y + GBAR_PITCH)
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
            for lane_pin, x in ln.bottom:
                name = self._band_pin(ln.idx, lane_pin)
                x0 = round(ox + x - LINE_W / 2, 3)
                rects[name] = [("METAL4", (x0, 0, x0 + LINE_W, 1.2))]
                c.label("METAL4_LABEL", name, ox + x, 0.5)
        for n in GLOBAL:
            x0, x1 = TOP_PIN_X[n]
            m0, m1 = TOP_PIN_M4.get(n, (x0, x1))
            y0, y1 = gy[n] - GBAR_W / 2, gy[n] + GBAR_W / 2
            c.box("METAL4", m0, y0, m1, y1)
            via_array(c, "VIA3", m0, y0, m1, y1)
            via_array(c, "VIA4", m0, y0, m1, y1)
            c.box("METAL5", x0, y0, x1, y1)
            rects[n] = [("METAL5", (x0, y0, x1, y1))]
            c.label("METAL5_LABEL", n, (m0 + m1) / 2, gy[n])
        c.box("PR_BNDRY", 0, 0, width, height)
        self.size = (width, height)
        self.pin_rects = rects
        self.m5_free = self._m5_corridors(c, width, height)   # LEF M5 OBS corridors (band.py)
        return c

    def verilog(self) -> str:
        s, N = self.sizes(), len(self.lanes)
        return (f"// generated by dies/fpga/gen/xband.py -- {N} crossbar lanes, predecode "
                f"RA{s['RA']} RB{s['RB']} CA{s['CA']} CB{s['CB']} per lane\n"
                "(* blackbox *)\nmodule dut_band (\n`ifdef USE_POWER_PINS\n"
                "    inout VDD,\n    inout VSS,\n`endif\n"
                "    inout AVDD,\n    inout FORCE,\n    inout SENSE,\n    inout VG,\n"
                "    inout VD,\n    inout VS,\n"
                + "".join(f"    input  [{N * s[b] - 1}:0] {b},\n" for b in BUSES)
                + "".join(f"    input  [{N - 1}:0] {n},\n" for n in CTRL if n != "CMP")
                + f"    output [{N - 1}:0] CMP\n);\nendmodule\n")

    def manifest(self, path):
        """One row per drawn position. Crossbar lanes: address (row, col) as fc_lane_xsel decodes
        it, and the predecode bits. Site lanes: address (row, col) as fc_lane_site decodes it
        (row 0 = empty reference site), and the band pins of its ROW and COL lines."""
        s = self.sizes()
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["lane", "kind", "row", "col", "ra_bit", "rb_bit", "ca_bit", "cb_bit",
                        "device", "w_um", "l_um", "sd_extra_um", "x_um", "y_um", "tile",
                        "lane_type", "nf", "row_pin", "col_pin"])
            for ln in self.lanes:
                l = ln.idx
                if isinstance(ln, SiteLane):
                    from band import COL_X0, BOTTOM, H_SITE
                    for ci, col in enumerate(ln.cols):
                        for r, d in enumerate(col):
                            st = ln.sites[ci][r]
                            w.writerow([l, ln.kind, r, ci, "", "", "", "",
                                        d.flavor if d else "empty", d.w if d else "",
                                        d.l if d else "", d.sd_extra if d else "",
                                        round(l * LANE_PITCH + COL_X0 + (ci + 0.5) * st.size[0], 3),
                                        round(BOTTOM + (r + 0.5) * H_SITE, 3), st.name,
                                        "site", d.nf if d else "",
                                        self._band_pin(l, ln.row_pin[r]),
                                        self._band_pin(l, ln.col_pin[ci])])
                    continue
                for r in range(ln.R):
                    ia, ib = divmod(r, ln.nb)
                    for ci in range(ln.C):
                        ja, jb = divmod(ci, ln.ncb)
                        fl, L, sd = ln.colspec[ci]
                        tname = ln.cells.get((r, ci))
                        wv = ln.columns[ci][3][r % len(ln.columns[ci][3])]
                        w.writerow([l, ln.kind, r, ci, l * s["RA"] + ia, l * s["RB"] + ib,
                                    l * s["CA"] + ja, l * s["CB"] + jb,
                                    fl if tname else "empty", wv if tname else "",
                                    L if tname else "", sd if tname else "",
                                    round(l * LANE_PITCH + ln.colx[ci], 3),
                                    round(ln.rowy[r], 3), tname or "",
                                    "xbar", 1 if tname else "", "", ""])
