"""On-grid single-finger MOSFET generator for gf180mcuD.

Why not the PDK's generators:
  * magic PCells (nfet/pfet_03v3) fail the foundry deck's M1.2a below L = 0.40 um
    (bldc_driver hw/analog README, "3.3 V PCells fail their own deck").
  * the PDK's KLayout API cells pass spacing at L = 0.28 but put CONTACT (and, at minimum W,
    COMP/implant/M1) off the 5 nm grid in every device (probe run 2026-11-21).
A characterization chip has to know exactly what was drawn, so every placement below is
solved from the rules in `charzlib.tech`, and every coordinate is snapped.

Geometry (one finger, gate along y):

        +--------+      gate M1 pad (G)
        |  [gc]  |      poly head with one gate contact
        +--+  +--+
           |  |         poly stripe, width L
   [S]  ###|  |###  [D] COMP; channel is L (x) by W (y); S left, D right
   [S]  ###|  |###  [D] one column of contacts per S/D, M1 strip over each
           |__|         bottom end cap
   [B] optional tap column left of S (substrate tap for n, nwell tap for p)

Narrow devices (W < contact + 2 * COMP enclosure = 0.36) get a dogbone: the S/D COMP widens
to 0.36 at a distance PL.5b from the gate, so the channel stays exactly W.
"""
from dataclasses import dataclass, field

from .. import tech as T
from ..geom import Cell, contact_row, dn, up

FLAVORS = ("nfet_03v3", "pfet_03v3", "nfet_06v0", "pfet_06v0")
_DRAWN = {}   # (id(layout), cell name) -> (layout, Cell, pins, meta)


@dataclass
class Mosfet:
    flavor: str
    w: float
    l: float
    tap: bool = True          # draw a bulk tap column (makes the cell a DRC-clean 4-terminal device)
    sd_extra: float = 0.0     # extra S/D COMP length beyond the contacts (LOD studies)
    nf: int = 1               # fingers; `w` is PER FINGER, total width = w * nf
    strap: bool = None        # join S (M1 bar below), D (M2 bar above), G (M1 bar); default nf > 1
    name: str = ""
    pins: dict = field(default_factory=dict)   # name -> (layer, DBox), filled by draw()
    meta: dict = field(default_factory=dict)   # drawn-geometry facts for the manifest
    access: dict = field(default_factory=dict)  # strapped only: pin -> (x, y, layer) for a via stack

    def __post_init__(self):
        if self.flavor not in FLAVORS:
            raise NotImplementedError(f"{self.flavor}: generator supports {FLAVORS}")
        self.is_p = self.flavor.startswith("p")
        self.is_mv = self.flavor.endswith("06v0")
        self.r = T.MV if self.is_mv else T.LV
        if self.l < T.LMIN[self.flavor] - 1e-9:
            raise ValueError(f"{self.flavor} L={self.l} < Lmin {T.LMIN[self.flavor]}")
        if self.w < self.r.chan_w - 1e-9:
            raise ValueError(f"{self.flavor} W={self.w} < Wmin {self.r.chan_w}")
        for v in (self.w, self.l, self.sd_extra):
            if abs(v / T.GRID - round(v / T.GRID)) > 1e-6:
                raise ValueError(f"{v} is not on the {T.GRID} um grid")
        if self.strap is None:
            self.strap = self.nf > 1
        if self.nf > 1 and self.w < T.CONT + 2 * T.CONT_ENC_COMP - 1e-9:
            raise ValueError("multi-finger devices need W >= 0.36 per finger (no dogbone)")
        if self.nf > 1 and not self.strap:
            raise ValueError("an unstrapped multi-finger device has no single S/D/G pins")
        if not self.name:
            # every drawn-geometry parameter belongs in the name: Drawable caches cells by name,
            # so two devices that differ only in sd_extra would share the first one's cell (it
            # did: every LOD device in dut_band v1 and v2 was drawn with no extension, PLAN F16)
            self.name = (f"{self.flavor}_w{self.w:g}_l{self.l:g}".replace(".", "p")
                         + (f"_nf{self.nf}" if self.nf > 1 else "")
                         + (f"_sd{self.sd_extra:g}".replace(".", "p") if self.sd_extra else "")
                         + ("" if self.tap else "_notap"))

    def spice(self, inst="M0", d="D", g="G", s="S", b="B") -> str:
        """Reference netlist: one line per finger (the extractor sees nf parallel devices)."""
        return "\n".join(f"{inst}_{i} {d} {g} {s} {b} {self.flavor} W={self.w:g}u L={self.l:g}u"
                         if self.nf > 1 else
                         f"{inst} {d} {g} {s} {b} {self.flavor} W={self.w:g}u L={self.l:g}u"
                         for i in range(self.nf))

    def netlist(self) -> str:
        return self.subckt()

    def subckt(self) -> str:
        """The cell as a reference subcircuit, pins named like its labels."""
        pins = "S D G B" if self.tap else "S D G"
        return f".subckt {self.name} {pins}\n{self.spice(b='B' if self.tap else 'VSUB')}\n.ends\n"

    # ------------------------------------------------------------------ draw
    def draw(self, ly) -> Cell:
        """Draw into `ly`, or reuse the cell if this exact device is already there."""
        key = (id(ly), self.name)
        if key in _DRAWN and _DRAWN[key][0] is ly:
            _, c, self.pins, self.meta, self.access = _DRAWN[key]
            return c
        c = self._draw(ly)
        _DRAWN[key] = (ly, c, self.pins, self.meta, self.access)
        return c

    def _draw(self, ly) -> Cell:
        r, W, Lg = self.r, self.w, self.l
        c = Cell(ly, self.name)
        hc = T.CONT + 2 * T.CONT_ENC_COMP             # COMP height a contact needs (0.36)
        dogbone = W < hc - 1e-9
        d_bone = r.poly_comp_s                          # gate edge to widened COMP (PL.5b)

        # x: contact column offset from the gate edge, then S/D COMP extension
        cg = max(T.CONT_GATE_S, d_bone + T.CONT_ENC_COMP) if dogbone else T.CONT_GATE_S
        ext = up(max(cg + T.CONT + T.CONT_ENC_COMP + self.sd_extra, r.sd_ext))

        # y: the contact region of the S/D COMP
        if dogbone:
            py0 = dn(W / 2 - hc / 2)
            py1 = py0 + hc
        else:
            py0, py1 = 0.0, W
        comp_y0, comp_y1 = min(0.0, py0), max(W, py1)

        # fingers: gate i spans [gx[i], gx[i] + L]; S/D column j sits between gates j-1 and j
        nf = self.nf
        pitch = Lg + 2 * cg + T.CONT                   # gate to gate (PL.3a 0.24 holds: 0.52)
        gx = [i * pitch for i in range(nf)]
        last = gx[-1] + Lg                             # right edge of the last gate

        # ---- COMP
        if dogbone:
            c.box("COMP", -d_bone, 0, Lg + d_bone, W)            # narrow channel section
            c.box("COMP", -ext, py0, -d_bone, py1)               # source pad
            c.box("COMP", Lg + d_bone, py0, Lg + ext, py1)       # drain pad
        else:
            c.box("COMP", -ext, 0, last + ext, W)

        # ---- S/D contacts and M1 strips; columns alternate S, D, S, ...
        n, first = contact_row(py1 - py0, T.CONT, T.CONT_S, T.CONT_ENC_COMP)
        cys = [py0 + first + i * (T.CONT + T.CONT_S) for i in range(n)]
        m1w = T.VIA + 2 * T.VIA_ENC                    # 0.38: wide enough to land a via1
        cols = []                                      # (terminal, M1 box)
        for j in range(nf + 1):
            term = "S" if j % 2 == 0 else "D"
            cx0 = j * pitch - cg - T.CONT
            for cy in cys:
                c.box("CONTACT", cx0, cy, cx0 + T.CONT, cy + T.CONT)
            xc = cx0 + T.CONT / 2
            y0 = cys[0] - T.M1_ENC_CONT
            y1 = max(cys[-1] + T.CONT + T.M1_ENC_CONT, y0 + 0.40)   # 0.40 keeps M1 area legal
            cols.append((term, c.box("METAL1", dn(xc - m1w / 2), y0, up(xc + m1w / 2), y1)))
        sd_m1 = {"S": cols[0][1], "D": cols[1][1]}
        sd_m1_top = max(b.top for _, b in cols)

        # ---- gates: stripe, top head with one contact, M1 pad
        head = T.CONT + 2 * T.CONT_ENC_POLY            # 0.36
        gpad = 0.40                                    # gate M1 pad, area 0.16 > 0.1444
        gxc = dn(Lg / 2)
        gc_y0 = up(max(
            W + T.PCONT_COMP_S,                        # CO.8 poly contact to COMP
            comp_y1 + T.PCONT_COMP_S,
            comp_y1 + r.poly_comp_s + T.CONT_ENC_POLY,  # PL.5b head (field poly) to COMP
            W + T.POLY_ENDCAP,
            sd_m1_top + T.METAL_S["METAL1"] + (gpad - T.CONT) / 2,  # M1.2a pad to S/D strips
        ))
        head_y0, head_y1 = gc_y0 - T.CONT_ENC_POLY, gc_y0 + T.CONT + T.CONT_ENC_POLY
        gpad_y0, gpad_y1 = gc_y0 - (gpad - T.CONT) / 2, gc_y0 + T.CONT + (gpad - T.CONT) / 2
        g_pads = []
        for x in gx:
            c.box("POLY2", x, -T.POLY_ENDCAP, x + Lg, head_y1)
            if Lg < head - 1e-9:
                c.box("POLY2", x + gxc - head / 2, head_y0, x + gxc + head / 2, head_y1)
            c.box("CONTACT", x + gxc - T.CONT / 2, gc_y0, x + gxc + T.CONT / 2, gc_y0 + T.CONT)
            g_pads.append(c.box("METAL1", x + gxc - gpad / 2, gpad_y0, x + gxc + gpad / 2, gpad_y1))
        g_m1 = g_pads[0]
        top_y = head_y1

        # ---- straps: G = M1 bar over the gate pads; S = M1 bar below the COMP;
        #      D = via1 column on every D strip, M2 strip up to an M2 bar above the gate bar
        if self.strap:
            g_m1 = c.box("METAL1", g_pads[0].left, gpad_y0, g_pads[-1].right, gpad_y1)
            sbar_y1 = dn(cys[0] - T.M1_ENC_CONT - T.METAL_S["METAL1"])
            sbar_y0 = sbar_y1 - 0.40
            s_cols = [b for t, b in cols if t == "S"]
            for b in s_cols:
                c.box("METAL1", b.left, sbar_y0, b.right, b.bottom)
            sd_m1["S"] = c.box("METAL1", s_cols[0].left, sbar_y0, s_cols[-1].right, sbar_y1)
            dbar_y0 = up(gpad_y1 + T.METAL_S["METAL2"])
            dbar_y1 = dbar_y0 + 0.40
            d_cols = [b for t, b in cols if t == "D"]
            nv, fv = contact_row(d_cols[0].height(), T.VIA, T.VIA_S, T.VIA_ENC)
            for b in d_cols:
                vx0 = dn(b.center().x - T.VIA / 2)
                for k in range(nv):
                    vy = b.bottom + fv + k * (T.VIA + T.VIA_S)
                    c.box("VIA1", vx0, vy, vx0 + T.VIA, vy + T.VIA)
                c.box("METAL2", b.left, b.bottom, b.right, dbar_y1)
            sd_m1["D"] = c.box("METAL2", d_cols[0].left, dbar_y0, d_cols[-1].right, dbar_y1)
            top_y = max(top_y, dbar_y1)

        # ---- implant over the device (COMP + poly), sized for NP/PP.5a gate overlap
        dev_x0, dev_x1 = -ext, last + ext
        imp = "PPLUS" if self.is_p else "NPLUS"
        e = T.IMP_ENC_GATE
        c.box(imp, dev_x0 - e, comp_y0 - T.POLY_ENDCAP - e,
              max(dev_x1, gxc + head / 2) + e, head_y1 + e)
        all_x0 = dev_x0

        # ---- bulk tap, left of the source, implant abutting the device implant
        tap_m1 = None
        if self.tap:
            tap_imp = "NPLUS" if self.is_p else "PPLUS"
            tx1 = dev_x0 - e - T.IMP_ENC_COMP          # tap COMP right edge
            tx0 = tx1 - hc
            # at least the device's COMP height, and tall enough for DF.9 min COMP area
            th = max(comp_y1 - comp_y0, up(T.COMP_AREA / hc))
            ty0 = dn((comp_y0 + comp_y1) / 2 - th / 2)
            ty1 = ty0 + th
            c.box("COMP", tx0, ty0, tx1, ty1)
            c.box(tap_imp, tx0 - T.IMP_ENC_COMP, min(ty0 - T.IMP_ENC_COMP, comp_y0 - T.POLY_ENDCAP - e),
                  dev_x0 - e, max(ty1 + T.IMP_ENC_COMP, head_y1 + e))
            comp_y0, comp_y1 = min(comp_y0, ty0), max(comp_y1, ty1)   # wells must cover the tap too
            n_t, f_t = contact_row(ty1 - ty0, T.CONT, T.CONT_S, T.CONT_ENC_COMP)
            tcx0 = tx0 + T.CONT_ENC_COMP
            for i in range(n_t):
                cy = ty0 + f_t + i * (T.CONT + T.CONT_S)
                c.box("CONTACT", tcx0, cy, tcx0 + T.CONT, cy + T.CONT)
            txc = tcx0 + T.CONT / 2
            ty_m0 = ty0 + f_t - T.M1_ENC_CONT
            ty_m1 = max(ty0 + f_t + n_t * T.CONT + (n_t - 1) * T.CONT_S + T.M1_ENC_CONT, ty_m0 + 0.40)
            tap_m1 = c.box("METAL1", dn(txc - m1w / 2), ty_m0, up(txc + m1w / 2), ty_m1)
            all_x0 = tx0

        # ---- wells and the thick-oxide marker
        bb = c.bbox()
        if self.is_p:
            ne = r.nw_encl_pcomp
            c.box("NWELL", dn(all_x0 - ne), dn(comp_y0 - ne), up(dev_x1 + ne), up(comp_y1 + ne))
        if self.is_mv:   # DV.6/DV.8 around the front end only (metal straps don't need it)
            bb = c.layer_bbox("COMP") + c.layer_bbox("POLY2")
            if self.is_p:
                bb = bb + c.layer_bbox("NWELL")
            m = T.DG_ENC_POLY
            c.box("DUALGATE", dn(bb.left - m), dn(bb.bottom - m), up(bb.right + m), up(bb.top + m))

        # ---- access points (strapped devices): G at the gate bar extended left over source
        # column 0 (no M2 near it), S on the source bar under column 0, D on the drain bar over
        # the first drain column, B at the tap centre. G/S share an x: route them in opposite
        # directions (charzlib.route.track_route's `down`).
        if self.strap:
            col0 = cols[0][1]
            x0 = dn(col0.center().x)
            c.box("METAL1", x0 - 0.20, g_m1.bottom, g_m1.left, g_m1.top)
            d0 = [b for t, b in cols if t == "D"][0]
            self.access = {"G": (x0, g_m1.center().y, "METAL1"),
                           "S": (x0, sd_m1["S"].center().y, "METAL1"),
                           "D": (dn(d0.center().x), sd_m1["D"].center().y, "METAL2")}
            if tap_m1 is not None:
                self.access["B"] = (dn(tap_m1.center().x), dn(tap_m1.center().y), "METAL1")
        elif nf == 1:
            # unstrapped single finger (DUTs, any W incl. dogbone): S, D strip centres and the
            # gate pad. G sits between S and D (< STACK_PITCH from both): route G up, S/D/B down.
            # the G access sits on an M1 tab above the gate pad, so its via pads clear the S/D
            # pads below by the 0.28 um M2-M4 spacing even on the shortest (dogbone) device
            gy = up(g_m1.top + 0.35)
            c.box("METAL1", g_m1.left, g_m1.top - 0.01, g_m1.right, gy + 0.20)
            self.access = {"G": (dn(g_m1.center().x), gy, "METAL1"),
                           "S": (dn(sd_m1["S"].center().x), dn(sd_m1["S"].center().y), "METAL1"),
                           "D": (dn(sd_m1["D"].center().x), dn(sd_m1["D"].center().y), "METAL1")}
            if tap_m1 is not None:
                self.access["B"] = (dn(tap_m1.center().x), dn(tap_m1.center().y), "METAL1")

        # ---- pins (a strapped drain is on metal2)
        d_layer = "METAL2" if self.strap else "METAL1"
        for term, b, lay in (("S", sd_m1["S"], "METAL1"), ("D", sd_m1["D"], d_layer),
                             ("G", g_m1, "METAL1")):
            c.label(lay + "_LABEL", term, b.center().x, b.center().y)
            self.pins[term] = (lay, b)
        if tap_m1 is not None:
            c.label("METAL1_LABEL", "B", tap_m1.center().x, tap_m1.center().y)
            self.pins["B"] = ("METAL1", tap_m1)

        self.meta = {
            "flavor": self.flavor, "w": W, "l": Lg, "nf": nf, "w_total": W * nf, "dogbone": dogbone,
            "sa": ext, "sb": ext,   # gate edge to COMP edge (LOD), source and drain side
            "n_sd_contacts": n, "contact_to_gate": cg, "tap": self.tap,
            "bbox_um": [round(v, 3) for v in (c.bbox().left, c.bbox().bottom,
                                              c.bbox().right, c.bbox().top)],
        }
        return c
