"""Small layout helpers on top of klayout.db: microns in, 5 nm-grid shapes out.

Generators work in microns and call `snap`/`up`/`dn` at every derived coordinate, so no
shape can land off the manufacturing grid (the PDK's own KLayout cells fail *_OFFGRID).
"""
import math

import klayout.db as kdb

from .tech import GRID, L

DBU = 0.001


def snap(x: float) -> float:
    """Nearest grid point."""
    return round(x / GRID) * GRID


def up(x: float) -> float:
    """Round up to the grid (use for minimum extents, so rounding never shrinks below a rule)."""
    return math.ceil(round(x / GRID, 6)) * GRID


def dn(x: float) -> float:
    return math.floor(round(x / GRID, 6)) * GRID


def new_layout() -> kdb.Layout:
    ly = kdb.Layout()
    ly.dbu = DBU
    return ly


class Cell:
    """A thin wrapper: `c.box("COMP", x0, y0, x1, y1)` in microns."""

    def __init__(self, ly: kdb.Layout, name: str):
        self.ly = ly
        self.cell = ly.create_cell(name)
        self.name = name

    def li(self, layer: str) -> int:
        l, d = L[layer]
        return self.ly.layer(l, d)

    def box(self, layer: str, x0, y0, x1, y1):
        for v in (x0, y0, x1, y1):
            assert abs(v / GRID - round(v / GRID)) < 1e-6, f"{self.name}: {layer} off grid at {v}"
        b = kdb.DBox(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        self.cell.shapes(self.li(layer)).insert(b)
        return b

    def label(self, layer: str, text: str, x, y):
        self.cell.shapes(self.li(layer)).insert(kdb.DText(text, kdb.DTrans(kdb.DVector(x, y))))

    def place(self, child: "Cell", x=0.0, y=0.0, rot90=0, mirror=False):
        t = kdb.DCplxTrans(1.0, 90.0 * rot90, mirror, kdb.DVector(x, y))
        self.cell.insert(kdb.DCellInstArray(child.cell.cell_index(), t))

    def bbox(self) -> kdb.DBox:
        return self.cell.dbbox()

    def layer_bbox(self, layer: str) -> kdb.DBox:
        return self.cell.dbbox_per_layer(self.li(layer))


def contact_row(n_space: float, size: float, space: float, enc: float):
    """How many cuts of `size` at `space` fit in a span `n_space` with `enc` on both ends,
    and the offset of the first cut so the row is centred on the grid."""
    usable = n_space - 2 * enc
    n = max(1, int(math.floor((usable + space) / (size + space) + 1e-9)))
    row = n * size + (n - 1) * space
    first = dn((n_space - row) / 2)
    return n, first


_DRAWN = {}   # (id(layout), cell name) -> (layout, Cell, saved attributes)


class Drawable:
    """Draw-once base for generated cells: a second draw() of the same name into the same
    layout returns the existing cell and restores the attributes the first draw computed.
    Without it a reused sub-cell is drawn twice, KLayout renames the copy (`name$1`), and LVS
    can no longer pair it with the schematic (seen on the first site cell run).
    Subclasses implement _draw(ly) and list what draw() computes in _STATE."""
    _STATE = ("pins", "access", "meta", "size")

    def draw(self, ly):
        key = (id(ly), self.name)
        hit = _DRAWN.get(key)
        if hit and hit[0] is ly:
            for k, v in hit[2].items():
                setattr(self, k, v)
            return hit[1]
        if ly.has_cell(self.name):
            raise ValueError(f"cell {self.name} already exists in this layout but was not "
                             "drawn by an equivalent generator object")
        c = self._draw(ly)
        _DRAWN[key] = (ly, c, {k: getattr(self, k) for k in self._STATE if hasattr(self, k)})
        return c
