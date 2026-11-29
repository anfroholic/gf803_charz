"""Manhattan wiring and via stacks, in microns, on the 5 nm grid, with rule-legal pads.

Every pad is at least the via plus VIA_ENC on all sides and meets the layer's minimum area,
so a stack placed anywhere in free space is DRC-clean by construction. Spacing to other
shapes is the caller's job.
"""
import math

from . import tech as T
from .geom import Cell, dn, up

METAL_INDEX = {m: i for i, m in enumerate(T.METALS)}


def pad_size(metal: str) -> float:
    s = T.VIA + 2 * T.VIA_ENC                         # 0.38
    s = max(s, T.METAL_W[metal], math.sqrt(T.METAL_AREA[metal]) + 0.02)
    return up(s)


def via_stack(c: Cell, x: float, y: float, lo: str, hi: str, n: int = 1):
    """Vias from metal `lo` up to metal `hi` centred at (x, y); n x n cuts per level.
    Returns {metal: pad box}."""
    i0, i1 = METAL_INDEX[lo], METAL_INDEX[hi]
    assert i0 < i1
    pitch = T.VIA + (T.VIA_S_ARRAY if n >= 2 else T.VIA_S)
    span = n * T.VIA + (n - 1) * (pitch - T.VIA)
    pads = {}
    for i in range(i0, i1 + 1):
        m = T.METALS[i]
        s = max(pad_size(m), up(span + 2 * T.VIA_ENC))
        pads[m] = c.box(m, dn(x - s / 2), dn(y - s / 2), dn(x - s / 2) + s, dn(y - s / 2) + s)
    x0, y0 = dn(x - span / 2), dn(y - span / 2)
    for i in range(i0, i1):
        for a in range(n):
            for b in range(n):
                vx, vy = x0 + a * pitch, y0 + b * pitch
                c.box(T.VIAS[i], vx, vy, vx + T.VIA, vy + T.VIA)
    return pads


def via_array(c: Cell, via: str, x0: float, y0: float, x1: float, y1: float) -> int:
    """Fill the rectangle (x0, y0)-(x1, y1) with `via` cuts (one of T.VIAS), centred, at the
    array pitch (V*.2b), VIA_ENC clear of every edge. Both metals must already cover the
    rectangle. Returns the number of cuts."""
    pitch = T.VIA + T.VIA_S_ARRAY
    nx = int((x1 - x0 - 2 * T.VIA_ENC - T.VIA) // pitch) + 1
    ny = int((y1 - y0 - 2 * T.VIA_ENC - T.VIA) // pitch) + 1
    assert nx >= 1 and ny >= 1, f"no room for a {via} cut in {x1 - x0:.3f} x {y1 - y0:.3f}"
    sx, sy = nx * T.VIA + (nx - 1) * T.VIA_S_ARRAY, ny * T.VIA + (ny - 1) * T.VIA_S_ARRAY
    vx0, vy0 = dn((x0 + x1 - sx) / 2), dn((y0 + y1 - sy) / 2)
    for a in range(nx):
        for b in range(ny):
            vx, vy = vx0 + a * pitch, vy0 + b * pitch
            c.box(via, vx, vy, vx + T.VIA, vy + T.VIA)
    return nx * ny


def wire(c: Cell, metal: str, x0, y0, x1, y1, w=None):
    """A straight horizontal or vertical wire of width w (default: layer minimum, rounded up
    to cover min area for short stubs) between two centre points."""
    w = up(w or T.METAL_W[metal])
    assert x0 == x1 or y0 == y1, "wires are Manhattan segments"
    h = w / 2
    return c.box(metal, dn(min(x0, x1) - h), dn(min(y0, y1) - h),
                 dn(min(x0, x1) - h) + up(abs(x1 - x0) + w), dn(min(y0, y1) - h) + up(abs(y1 - y0) + w))


STACK_PITCH = 0.70   # min x distance between access points of different nets: 0.40 pads + 0.28


def track_route(c: Cell, nets: dict, y0: float, pitch: float = 0.80, label: bool = True,
                down: tuple = (), y0_down: float = None):
    """Route each net to its own horizontal METAL3 track.

    nets: {net: [(x, y, layer), ...]} access points (layer METAL1 or METAL2).
    Nets in `down` go to tracks below y0_down (stacked downwards), the rest to tracks above y0
    (stacked upwards), in dict order. Each access point gets a via stack up to METAL4, a METAL4
    vertical to the net's track and a METAL3/METAL4 via there; the track spans the net's points.
    Cells underneath must use only METAL1/METAL2.

    Two access points of different nets closer than STACK_PITCH in x are allowed only if their
    vertical runs (pads included) do not overlap in y; anything else raises.
    Returns {net: track box}.
    """
    order_up = [n for n in nets if n not in down]
    order_dn = [n for n in nets if n in down]
    ty_of = {}
    for k, n in enumerate(order_up):
        ty_of[n] = up(y0 + k * pitch)
    for k, n in enumerate(order_dn):
        assert y0_down is not None, "down-routed nets need y0_down"
        ty_of[n] = dn(y0_down - k * pitch)
    runs = []
    for n, ps in nets.items():
        for x, y, lay in ps:
            if n in down:
                assert y > y0_down, f"{n}: access point below the lower track field"
            else:
                assert y < y0, f"{n}: access point above the upper track field"
            lo, hi = sorted((y, ty_of[n]))
            runs.append((x, lo - 0.20, hi + 0.20, n))      # pads reach 0.20 past the ends
    sp = max(T.METAL_S[m] for m in ("METAL2", "METAL3", "METAL4"))
    for i, (xa, la, ha, na) in enumerate(runs):
        for xb, lb, hb, nb in runs[i + 1:]:
            if (na != nb and abs(xa - xb) < STACK_PITCH - 1e-9
                    and la < hb + sp - 1e-9 and lb < ha + sp - 1e-9):
                raise ValueError(f"{na} at x={xa:.3f} and {nb} at x={xb:.3f} collide on METAL4")
    tracks = {}
    for n, ps in nets.items():
        ty = ty_of[n]
        for x, y, lay in ps:
            via_stack(c, x, y, lay, "METAL4")
            wire(c, "METAL4", x, y, x, ty)
            via_stack(c, x, ty, "METAL3", "METAL4")
        xs = [p[0] for p in ps]
        tracks[n] = wire(c, "METAL3", min(xs), ty, max(xs) + (0 if len(xs) > 1 else 0.4), ty)
        if label:
            c.label("METAL3_LABEL", n, min(xs), ty)
    return tracks
