"""RoutedRow: place device-level cells in a row and bring chosen nets out as METAL3 tracks.

Children are anything with .name, .draw(ly) -> Cell, .access {pin: (x, y, layer)} after drawing
and .netlist() -> str (reference subcircuits, defining the child). `nets` maps a net to the
(child key, pin) pairs on it; nets listed in `down` route below the row, the rest above.
The row's subcircuit pins are the nets, in dict order.
"""
from dataclasses import dataclass, field

from ..geom import Cell, Drawable, dn, up
from ..route import track_route


def unique_subckts(*texts) -> str:
    """Concatenate SPICE texts keeping the first definition of every .subckt name."""
    seen, out = set(), []
    for text in texts:
        block, name = [], None
        for line in text.splitlines():
            if line.lower().startswith(".subckt"):
                block, name = [line], line.split()[1]
            elif block:
                block.append(line)
                if line.lower().startswith(".ends"):
                    if name not in seen:
                        seen.add(name)
                        out.append("\n".join(block))
                    block, name = [], None
    return "\n".join(out) + "\n"


@dataclass
class RoutedRow(Drawable):
    name: str
    children: dict          # key -> child object (placed left to right in dict order)
    pinorder: dict          # key -> the child's subckt pin names, in order
    nets: dict              # net -> [(key, pin), ...]
    down: tuple = ()
    gap: float = 1.5
    pins: dict = field(default_factory=dict)
    netpts: dict = field(default_factory=dict)   # net -> access points (x, y, layer), after draw
    _STATE = ("pins", "netpts")

    def netlist(self) -> str:
        insts = []
        for key, ch in self.children.items():
            node = {pin: f"_nc_{key}_{pin}" for pin in self.pinorder[key]}
            for net, conns in self.nets.items():
                for k, pin in conns:
                    if k == key:
                        node[pin] = net
            insts.append(f"X{key} " + " ".join(node[p] for p in self.pinorder[key]) + f" {ch.name}")
        top = f".subckt {self.name} {' '.join(self.nets)}\n" + "\n".join(insts) + "\n.ends\n"
        return unique_subckts(*[ch.netlist() for ch in self.children.values()], top)

    def _draw(self, ly) -> Cell:
        c = Cell(ly, self.name)
        x, at = 0.0, {}
        for key, ch in self.children.items():
            cc = ch.draw(ly)
            bb = cc.bbox()
            ox = up(x - bb.left)
            c.place(cc, ox, 0)
            at[key] = {pin: (px + ox, py, lay) for pin, (px, py, lay) in ch.access.items()}
            x = ox + bb.right + self.gap
        nets = {n: [at[k][p] for k, p in conns] for n, conns in self.nets.items()}
        self.netpts = nets
        bb = c.bbox()
        tr = track_route(c, nets, up(bb.top + 1.0), down=self.down, y0_down=dn(bb.bottom - 1.0))
        self.pins = {n: ("METAL3", b) for n, b in tr.items()}
        return c
