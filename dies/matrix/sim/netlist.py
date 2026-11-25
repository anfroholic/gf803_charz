"""SPICE building blocks for the matrix die's region A (decisions D3, D5, D8, D9 in PLAN.md).

One place for the switch and site circuits, so every study simulates the same thing the
layout will draw. All FETs carry drawn junction geometry (the PDK wrappers default
as/ad/ps/pd to 0, which deletes the junctions) and decks set gmin to 1e-18 (the 1e-12
default is 5 pA at 5 V). See sim/tswitch/README.md.
"""
import math
import os

MODELS = os.path.join(os.environ.get("PDK_ROOT", "/pdk"), "gf180mcuD", "libs.tech", "ngspice")
SD = 0.44e-6          # drawn S/D extension, charzlib.cells.mosfet
FINGER_MAX = 50.0     # um; no model bin above it
VDD = 5.0
LMIN = {"nfet_03v3": 0.28, "pfet_03v3": 0.28, "nfet_06v0": 0.7, "pfet_06v0": 0.55}

# D8 switch sizes, (nfet W, pfet W) in um, minimum L
SITE_DF = (25, 50)
COL_DF = (50, 100)
SMALL = (2, 4)        # gate, sense, midpoint pull
# park TGs (D5) only hold a node, and the selected site's drain park switch carries the full
# Vds while off: it is the in-site floor term, so it is near minimum width and 1 um L (D12:
# 0.36 so the layout needs no dogbone; the first runs used 0.3).
PARK = (0.36, 0.36)
PARK_L = 1.0


def header(corner="typical", temp=27):
    return [f".include {MODELS}/design.ngspice",
            f".lib {MODELS}/sm141064.ngspice {corner}",
            f".temp {temp}", ".option gmin=1e-18"]


def fet(name, model, d, g, s, b, w_um, l_um=None, mult=1):
    l_um = l_um or LMIN[model]
    m = int(math.ceil(w_um / FINGER_MAX - 1e-9))
    wf = w_um / m
    w = wf * 1e-6
    a, p = w * SD, 2 * (w + SD)
    return (f"X{name} {d} {g} {s} {b} {model} w={wf:g}u l={l_um:g}u m={m * mult} "
            f"as={a:.4e} ad={a:.4e} ps={p:.4e} pd={p:.4e}")


def tg(name, a, b, en, enb, size, pwell="vdd", mult=1, l_um=None):
    """Transmission gate, on when en = VDD (nfet gate = en, pfet gate = enb)."""
    wn, wp = size
    return [fet(name + "n", "nfet_06v0", a, en, b, "0", wn, l_um, mult=mult),
            fet(name + "p", "pfet_06v0", a, enb, b, pwell, wp, l_um, mult=mult)]


BOOTSTRAP = True      # bus-side pfet nwell on the guard (D3); False = VDD well, for comparison


def tswitch(name, bus, dut, guard, en, enb, size, mult=1):
    """D3/D11: bus -|TG|- mid -|TG (well = VDD)|- dut. When off, a small TG pulls the
    midpoint to the guard. `guard` is one net, or a (mid, well) pair: the midpoint net
    follows the bus (nulls the off switch's Vds), the bus-side pfet well net sits at or above
    every diffusion on the force path (no junction can forward-bias at high current)."""
    g_mid, g_well = guard if isinstance(guard, tuple) else (guard, guard)
    mid = f"{name}_mid"
    return (tg(name + "a", bus, mid, en, enb, size, pwell=g_well if BOOTSTRAP else "vdd", mult=mult)
            + tg(name + "b", mid, dut, en, enb, size, mult=mult)
            + tg(name + "p", mid, g_mid, enb, en, SMALL, mult=mult))


def site(name, col, s_rail, guard_g, guard_d, en, enb, dut=None, body="0"):
    """One region A site (D5, D9): T on G, force T and sense T on D, park TGs from the DUT's
    gate and drain to its own source rail. col = dict(g=, df=, ds=) column bus nets.
    dut = (model, w, l) or None for an empty site."""
    g, d = f"{name}_g", f"{name}_d"
    L = (tswitch(name + "G", col["g"], g, guard_g, en, enb, SMALL)
         + tswitch(name + "F", col["df"], d, guard_d, en, enb, SITE_DF)
         + tswitch(name + "S", col["ds"], d, guard_d, en, enb, SMALL)
         + tg(name + "kg", g, s_rail, enb, en, PARK, l_um=PARK_L)
         + tg(name + "kd", d, s_rail, enb, en, PARK, l_um=PARK_L))
    if dut:
        model, w, l = dut
        L.append(fet(name + "dut", model, d, g, s_rail, body, w, l))
    return L
