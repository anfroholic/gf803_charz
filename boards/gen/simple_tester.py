"""The simple tester board: breakouts/mezz70-ice40-tester (2 layers).  Run with KiCad's python:

    "C:/Program Files/KiCad/10.0/bin/python.exe" tools/lga/simple_tester.py [--no-route] [--no-render]

Routing (default; --no-route stops at placement) runs the boards repo's pipeline, ../boards/tools/route_board.py
(BOARDS_TOOLS overrides the path), on the generated board: ground vias on the thermal spokes of every GND pad,
Freerouting (2.x, needs Java 21+) in four variants at once with the best kept, ground stitching, pour repair, DRC,
then that repo's style_check.py.  Freerouting is not deterministic: every run gives a different (equally checked)
routing.  Takes hours (see ROUTE_VARIANTS).

Part 1 of docs/test_harness.html, drawn (2026-11-15).  The original wafer.space mezzanine COB plugs onto a 70-pin
0.4 mm receptacle (J1); each of its 56 signal contacts goes through one 100 ohm resistor (14 arrays of 4 x 0402) to an
iCE40HX4K-TQ144 pin; two 3.3 V rails (core = VDD_CORE + PWR_AUX, I/O = VDD_IO), each a TPS22918 load switch and an
INA226 on a 0.5 ohm shunt; an FT2232HL on USB-C (channel A programs the SPI flash, channel B is a FIFO / UART to the
FPGA); AMS1117 3.3 V and 1.2 V; a Pmod, 4 LEDs, a button.

Board only, no schematic: every part is placed with every pad on its net (the netlist is the model in build()), then
routed by Freerouting (route() below).  GND pours on both layers, block boxes and labels on the silk,
reference designators hidden (as on the full harness).  The receptacle footprint is drawn here (KiCad has no DF40-class
70-pin receptacle) with its pads where the COB's plug contacts land, read from reference/mezzanine/1x1-cob; its land
dimensions are placeholders to check against the HCTL drawing.  The COB itself is shown in 3D on top of J1: KiCad's
STEP export of the reference COB board, 1.5 mm above the host (the -1.5 stack height).

Writes breakouts/mezz70-ice40-tester/: the .kicad_pcb / .kicad_pro, lib/Tester.pretty (J1), lib/Tester.3dshapes
(receptacle body, COB), renders/ (top, bottom, two oblique views), facts.json (read by test_harness.py), README.md.
"""
import json
import math
import os
import subprocess
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbnew  # noqa: E402
from pcbnew import FromMM, ToMM, VECTOR2I  # noqa: E402
from common import GITHUB, KICAD_CLI, REPO  # noqa: E402

PROJ = 'mezz70-ice40-tester'
OUT = os.path.join(REPO, 'breakouts', PROJ)
LIB = 'Tester'
LIB_DIR = os.path.join(OUT, 'lib')
FP_DIR = os.path.join(LIB_DIR, LIB + '.pretty')
MODEL_DIR = os.path.join(LIB_DIR, LIB + '.3dshapes')
KI_FP = r'C:\Program Files\KiCad\10.0\share\kicad\footprints'
REF_COB = os.path.join(REPO, 'reference', 'mezzanine', '1x1-cob', '1x1-mezzanine.kicad_pcb')
W, H = 96.0, 62.0
X0, Y0 = 100.0, 100.0                    # board top-left corner on the sheet
STACK_H = 1.5                            # mated height, host top to COB underside (HC-PBB40C-70DS-0.4V-1.5-02)
# routing: the boards repo's Freerouting pipeline (sibling checkout, ../boards/tools), hand + top style variants
BOARDS_TOOLS = os.environ.get('BOARDS_TOOLS', os.path.join(GITHUB, 'boards', 'tools'))   # the sibling boards repo
# Freerouting is slow on this board (5-8 min a pass, 336 connections; 2026-11-15), hence 30 passes and a 200 min limit.
# The top-B* variants kept 69 violations from pass 1 (their 0.55 mm B.Cu spacing against the decoupling under the
# QFPs), so only the hand style runs.
ROUTE_VARIANTS = 'hand-B4,hand-B2,hand-B3,hand-B4+fewer-vias'
SILK_W = 0.15

# ---------------------------------------------------------------- the mezzanine contacts (as test_harness.py)
MEZZ_GND = (10, 18, 25, 45, 53, 61)
MEZZ_IO = (9, 24, 44, 62)
MEZZ_CORE = (11, 46)
MEZZ_AUX = (19, 54)
MEZZ_SIG = tuple(k for k in range(1, 71) if k not in MEZZ_GND + MEZZ_IO + MEZZ_CORE + MEZZ_AUX)
assert len(MEZZ_SIG) == 56


def contact_xy(k):
    """Contact k of the COB's plug in the COB's top view, mm from the COB centre (read from the reference board:
    1-35 down the right column at x +1.365, 36-70 up the left column at x -1.345, 0.4 mm pitch)."""
    if k <= 35:
        return 1.36, -6.8 + 0.4 * (k - 1)
    return -1.36, 6.8 - 0.4 * (k - 36)


def ref_nets():
    """Contact -> net on the reference COB's plug, and the COB outline centre (sheet mm)."""
    b = pcbnew.LoadBoard(REF_COB)
    bb = b.GetBoardEdgesBoundingBox()
    cx, cy = ToMM(bb.GetCenter().x), ToMM(bb.GetCenter().y)
    fp = next(f for f in b.GetFootprints() if 'PBB40C-70DP' in f.GetFPIDAsString())
    nets = {}
    for p in fp.Pads():
        if p.GetNumber().isdigit():
            k = int(p.GetNumber())
            nets[k] = p.GetNetname()
            x, y = ToMM(p.GetPosition().x) - cx, ToMM(p.GetPosition().y) - cy
            ex, ey = contact_xy(k)
            assert abs(x - ex) < 0.02 and abs(y - ey) < 0.02, (k, x, y, ex, ey)
    assert {k for k, n in nets.items() if n == 'GND'} == set(MEZZ_GND)
    return nets, (cx, cy), (ToMM(bb.GetWidth()), ToMM(bb.GetHeight()))


# ---------------------------------------------------------------- the iCE40 pin plan
# KiCad's FPGA_Lattice:ICE40HX4K-TQ144: bank 0 = top (109-144, right to left), bank 1 = right (73-108, bottom to top),
# bank 2 = bottom (37-72, left to right), bank 3 = left (1-36, top to bottom); SPI 67 / 68 / 70 / 71
FPGA_PWR = {'+1V2': (27, 40, 92, 111), '+3V3': (6, 30, 46, 57, 89, 100, 123, 131, 72, 108),
            'GND': (5, 13, 14, 59, 69, 86, 103, 132, 140, 53, 127)}
FPGA_IO = {0: (110, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 124, 125, 128, 129, 130, 134, 135, 136, 137,
               138, 139, 141, 142, 143, 144),
           1: (73, 74, 75, 76, 78, 79, 80, 81, 82, 83, 84, 85, 87, 88, 90, 91, 93, 94, 95, 96, 97, 98, 99, 101, 102,
               104, 105, 106, 107),
           2: (37, 38, 39, 41, 42, 43, 44, 45, 47, 48, 49, 52, 55, 56, 60, 61, 62, 63, 64),
           3: (1, 2, 3, 4, 7, 8, 9, 10, 11, 12, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 28, 29, 31, 32, 33, 34)}
FPGA_SPI = {67: 'SPI_MOSI', 68: 'SPI_MISO', 70: 'SPI_SCK', 71: 'SPI_SS'}
N_IO = sum(len(v) for v in FPGA_IO.values()) + len(FPGA_SPI)
assert N_IO == 107
# the DUT path round the top-left corner: bank 0 towards the corner, bank 3 down, bank 2 away from the corner
DUT_PINS = (125, 128, 129, 130, 134, 135, 136, 137, 138, 139, 141, 142, 143, 144) + FPGA_IO[3] + \
    (37, 38, 39, 41, 42, 43, 44, 45, 47, 48, 49, 52, 55, 56)
assert len(DUT_PINS) == 56 and len(set(DUT_PINS)) == 56
FIFO = dict(zip((107, 106, 105, 104, 102, 101, 99, 98, 97, 96, 95, 94),
                ['FIFO_D%d' % i for i in range(8)] + ['FIFO_RXF', 'FIFO_TXE', 'FIFO_RD', 'FIFO_WR']))
OTHER = {93: 'CLK12', 88: 'LED1', 87: 'LED2', 85: 'LED3', 84: 'LED4', 83: 'BTN', 82: 'ALERT_IO',
         60: 'CORE_EN', 61: 'IO_EN', 62: 'SCL', 63: 'SDA', 64: 'ALERT_CORE',
         122: 'PMOD1', 121: 'PMOD2', 120: 'PMOD3', 119: 'PMOD4', 118: 'PMOD7', 117: 'PMOD8', 116: 'PMOD9',
         115: 'PMOD10', 65: 'CDONE', 66: 'CRESET', 54: 'VCCPLL0', 126: 'VCCPLL1'}
BUDGET = [('DUT signals', len(DUT_PINS)), ('FT2232H channel B', len(FIFO)), ('Configuration SPI', len(FPGA_SPI)),
          ('Clock', 1), ('Rail control', 6), ('LEDs and button', 5), ('Pmod', 8)]


# ---------------------------------------------------------------- board helpers

class Board:
    def __init__(self):
        self.b = pcbnew.BOARD()
        self.b.SetCopperLayerCount(2)
        self.nets = {}
        self.fps = {}
        self.blocks = []                 # (label, x1, y1, x2, y2)
        self.n = defaultdict(int)
        self.reserved = {'U1', 'U2', 'J1', 'J2', 'J3'}      # given by name in build()

    def net(self, name):
        if name not in self.nets:
            ni = pcbnew.NETINFO_ITEM(self.b, name)
            self.b.Add(ni)
            self.nets[name] = ni
        return self.nets[name]

    def P(self, x, y):
        return VECTOR2I(FromMM(X0 + x), FromMM(Y0 + y))

    def ref(self, prefix):
        while True:
            self.n[prefix] += 1
            r = f'{prefix}{self.n[prefix]}'
            if r not in self.reserved and r not in self.fps:
                return r

    def add(self, lib, name, x, y, rot=0, side='F', pins=None, value='', ref=None, prefix='U'):
        """Places lib:name with its centre at (x, y) (board mm), pad number -> net from `pins` (every pad of a number
        gets it; numbers not in `pins` stay unconnected, a number in `pins` the footprint lacks is an error)."""
        path = FP_DIR if lib == LIB else os.path.join(KI_FP, lib + '.pretty')
        fp = pcbnew.FootprintLoad(path, name)
        assert fp is not None, (lib, name)
        ref = ref or self.ref(prefix)
        fp.SetReference(ref)
        fp.SetValue(value or name)
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        self.b.Add(fp)
        fp.SetPosition(self.P(x, y))
        fp.SetOrientationDegrees(rot)
        if side == 'B':
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        pins = {str(k): v for k, v in (pins or {}).items()}
        have = {p.GetNumber() for p in fp.Pads()}
        missing = set(pins) - have
        assert not missing, (ref, name, missing)
        for p in fp.Pads():
            if pins.get(p.GetNumber()):
                p.SetNet(self.net(pins[p.GetNumber()]))
        self.fps[ref] = fp
        return fp

    def clash(self, fp, gap=0.05):
        a = self.crt(fp)
        for r, o in self.fps.items():
            if o is fp or o.GetLayer() != fp.GetLayer() or r.startswith('H'):
                continue
            b = self.crt(o)
            if a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap:
                return r
        return None

    def settle(self, fp, axis, step=0.4, n=16):
        """Slides a part along `axis` ('x' or 'y') in growing steps either way until its courtyard is clear of every
        other part on its side; leaves it where it was when nothing within reach is clear."""
        v0 = fp.GetPosition()
        for ax in (axis, 'y' if axis == 'x' else 'x'):       # along the edge first, then across it
            for k in range(n + 1):
                for sg in ((1,) if k == 0 else (1, -1)):
                    d = FromMM(sg * k * step)
                    fp.SetPosition(VECTOR2I(v0.x + d * (ax == 'x'), v0.y + d * (ax == 'y')))
                    if not self.clash(fp):
                        return True
        fp.SetPosition(v0)
        print('could not settle', fp.GetReference())
        return False

    def two(self, kind, x, y, a, b_, value, rot=0, side='F', size='0402', settle=None):
        """A two-pad part (R, C, L, LED, fuse) between nets a (pad 1) and b_ (pad 2)."""
        metric = {'0402': '1005', '0603': '1608', '0805': '2012', '1206': '3216'}[size]
        lib, name, prefix = {
            'R': ('Resistor_SMD', f'R_{size}_{metric}Metric', 'R'),
            'C': ('Capacitor_SMD', f'C_{size}_{metric}Metric', 'C'),
            'FB': ('Inductor_SMD', f'L_{size}_{metric}Metric', 'FB'),
            'LED': ('LED_SMD', 'LED_0603_1608Metric', 'D'),
            'F': ('Fuse', 'Fuse_1206_3216Metric', 'F'),
        }[kind]
        fp = self.add(lib, name, x, y, rot, side, {'1': a, '2': b_}, value, prefix=prefix)
        if settle:
            self.settle(fp, settle)
        return fp

    def pad_xy(self, ref, num):
        p = next(p for p in self.fps[ref].Pads() if p.GetNumber() == str(num))
        return ToMM(p.GetPosition().x) - X0, ToMM(p.GetPosition().y) - Y0

    def near(self, ref, num, inward, kind, a, b_, value, side='B', size='0402', along=0.0):
        """A two-pad part `inward` mm from pad `num` of `ref` towards the chip centre (on `side`), turned to lie along
        the chip's edge; `along` slides it along that edge."""
        px, py = self.pad_xy(ref, num)
        c = self.fps[ref].GetPosition()
        cx, cy = ToMM(c.x) - X0, ToMM(c.y) - Y0
        dx, dy = px - cx, py - cy
        if abs(dx) > abs(dy):
            x, y, rot, axis = px - math.copysign(inward, dx), py + along, 90, 'y'
        else:
            x, y, rot, axis = px + along, py - math.copysign(inward, dy), 0, 'x'
        return self.two(kind, x, y, a, b_, value, rot, side, size, settle=axis)

    def crt(self, fp):
        for layer in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
            s = fp.GetCourtyard(layer)
            if s.OutlineCount():
                bb = s.BBox()
                return (ToMM(bb.GetLeft()) - X0, ToMM(bb.GetTop()) - Y0, ToMM(bb.GetRight()) - X0,
                        ToMM(bb.GetBottom()) - Y0)
        bb = fp.GetBoundingBox(False)
        return ToMM(bb.GetLeft()) - X0, ToMM(bb.GetTop()) - Y0, ToMM(bb.GetRight()) - X0, ToMM(bb.GetBottom()) - Y0

    def orient_to(self, ref, direction):
        """Turns a placed footprint so its courtyard sticks out furthest in `direction` ('+x', '-y', ...) from its pads."""
        fp = self.fps[ref]
        best = None
        for rot in (0, 90, 180, 270):
            fp.SetOrientationDegrees(rot)
            x1, y1, x2, y2 = self.crt(fp)
            pads = [p.GetPosition() for p in fp.Pads()]
            px = sum(ToMM(p.x) for p in pads) / len(pads) - X0
            py = sum(ToMM(p.y) for p in pads) / len(pads) - Y0
            score = {'+x': x2 - px, '-x': px - x1, '+y': y2 - py, '-y': py - y1}[direction]
            if best is None or score > best[0]:
                best = (score, rot)
        fp.SetOrientationDegrees(best[1])

    def shift_to(self, ref, edge, value):
        """Moves a footprint so its courtyard's `edge` ('x1', 'y1', 'x2', 'y2') sits at `value` (board mm)."""
        fp = self.fps[ref]
        bb = dict(zip(('x1', 'y1', 'x2', 'y2'), self.crt(fp)))
        d = value - bb[edge]
        v = fp.GetPosition()
        fp.SetPosition(VECTOR2I(v.x + FromMM(d) * (edge[0] == 'x'), v.y + FromMM(d) * (edge[0] == 'y')))

    def outline(self):
        pts = [(0, 0), (W, 0), (W, H), (0, H)]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
            s = pcbnew.PCB_SHAPE(self.b)
            s.SetShape(pcbnew.SHAPE_T_SEGMENT)
            s.SetStart(self.P(x1, y1))
            s.SetEnd(self.P(x2, y2))
            s.SetLayer(pcbnew.Edge_Cuts)
            s.SetWidth(FromMM(0.1))
            self.b.Add(s)

    def text(self, s, x, y, h=1.0, layer=pcbnew.F_SilkS):
        t = pcbnew.PCB_TEXT(self.b)
        t.SetText(s)
        t.SetPosition(self.P(x, y))
        t.SetLayer(layer)
        t.SetTextSize(VECTOR2I(FromMM(h), FromMM(h)))
        t.SetTextThickness(FromMM(h * 0.15))
        if layer == pcbnew.B_SilkS:
            t.SetMirrored(True)
        self.b.Add(t)

    def box(self, x1, y1, x2, y2, layer=pcbnew.F_SilkS):
        s = pcbnew.PCB_SHAPE(self.b)
        s.SetShape(pcbnew.SHAPE_T_RECT)
        s.SetStart(self.P(x1, y1))
        s.SetEnd(self.P(x2, y2))
        s.SetLayer(layer)
        s.SetWidth(FromMM(SILK_W))
        self.b.Add(s)

    def zone(self, layer, net, margin=0.3):
        z = pcbnew.ZONE(self.b)
        z.SetLayer(layer)
        z.SetNet(self.net(net))
        ol = z.Outline()
        ol.NewOutline()
        for x, y in ((margin, margin), (W - margin, margin), (W - margin, H - margin), (margin, H - margin)):
            ol.Append(FromMM(X0 + x), FromMM(Y0 + y))
        z.SetLocalClearance(FromMM(0.3))
        z.SetMinThickness(FromMM(0.2))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetThermalReliefGap(FromMM(0.3))
        z.SetThermalReliefSpokeWidth(FromMM(0.3))
        self.b.Add(z)
        return z

    def rules(self):
        ds = self.b.GetDesignSettings()
        ds.m_TrackMinWidth = FromMM(0.127)
        ds.m_MinClearance = FromMM(0.127)
        ds.m_ViasMinSize = FromMM(0.6)
        ds.m_MinThroughDrill = FromMM(0.3)
        ds.m_HoleClearance = FromMM(0.25)
        ds.SetBoardThickness(FromMM(1.6))
        try:
            nc = ds.m_NetSettings.GetDefaultNetclass()
            nc.SetClearance(FromMM(0.15))
            nc.SetTrackWidth(FromMM(0.2))
            nc.SetViaDiameter(FromMM(0.6))
            nc.SetViaDrill(FromMM(0.3))
        except Exception as e:                    # the net class API moves between KiCad versions
            print('default net class not set:', e)

    def overlaps(self):
        """Pairs of parts whose courtyards overlap on the same side (by bounding box), for the README and the run log."""
        out = []
        items = [(r, self.crt(f), f.GetLayer()) for r, f in self.fps.items() if not r.startswith('H')]
        for i, (ra, a, la) in enumerate(items):
            for rb, b, lb in items[i + 1:]:
                if la != lb:
                    continue
                if a[0] < b[2] - 0.02 and b[0] < a[2] - 0.02 and a[1] < b[3] - 0.02 and b[1] < a[3] - 0.02:
                    out.append((ra, rb))
        return out


# ---------------------------------------------------------------- the receptacle footprint and 3D models

RECEPT_FP = 'Mezz70_Receptacle_HC-PBB40C-70DS_P0.4mm'
RECEPT_ROW = 1.6          # pad row x, placeholder: VERIFY against the HCTL / Hirose DF40C-70DS land pattern
RECEPT_PAD = (0.75, 0.23)      # x (across the row) by y (along it, 0.4 mm pitch)
RECEPT_MP = (7.7, 0.75, 0.4)
RECEPT_BODY = (3.6, 15.4, 1.0)    # x, y, z (mm): the receptacle's moulding, approximate


def receptacle_footprint(cob_size):
    """lib/Tester.pretty/<RECEPT_FP>.kicad_mod: 70 pads where the COB's plug contacts land (contact k of the plug on
    pad k), 4 fitting pads, the COB's outline on F.Fab and F.SilkS, two 3D models (the moulding, the COB above it)."""
    cw, ch = cob_size
    L = []
    L.append(f'(footprint "{RECEPT_FP}"\n  (version 20241229)\n  (generator "simple_tester.py")\n  (layer "F.Cu")\n'
             '  (descr "70-pin 0.4 mm board-to-board receptacle for the wafer.space mezzanine COB (HCTL '
             'HC-PBB40C-70DS-0.4V-x.x-02, a Hirose DF40C-70DS copy). Pad k mates the COB plug\'s contact k. LAND '
             'DIMENSIONS ARE PLACEHOLDERS: check against the maker\'s drawing before an order.")\n'
             '  (tags "board-to-board mezzanine 0.4mm 70 receptacle")\n  (attr smd)\n')
    L.append('  (property "Reference" "J1" (at 0 -9.6 0) (layer "F.SilkS") (hide yes) (effects (font (size 1 1) '
             '(thickness 0.15))))\n')
    L.append(f'  (property "Value" "{RECEPT_FP}" (at 0 9.6 0) (layer "F.Fab") (hide yes) (effects (font (size 0.8 0.8) '
             '(thickness 0.12))))\n')
    for k in range(1, 71):
        x, y = contact_xy(k)
        x = math.copysign(RECEPT_ROW, x)
        L.append(f'  (pad "{k}" smd rect (at {x:.3f} {y:.3f}) (size {RECEPT_PAD[0]} {RECEPT_PAD[1]}) '
                 '(layers "F.Cu" "F.Paste" "F.Mask"))\n')
    my, mw, mh = RECEPT_MP
    for sx in (-1, 1):
        for sy in (-1, 1):
            L.append(f'  (pad "MP" smd rect (at {sx * RECEPT_ROW:.3f} {sy * my:.3f}) (size {mw} {mh}) '
                     '(layers "F.Cu" "F.Paste" "F.Mask"))\n')
    bx, by = RECEPT_BODY[0] / 2, RECEPT_BODY[1] / 2
    L.append(f'  (fp_rect (start {-bx} {-by}) (end {bx} {by}) (stroke (width 0.1) (type solid)) (fill no) '
             '(layer "F.Fab"))\n')
    L.append(f'  (fp_rect (start {-cw / 2:.3f} {-ch / 2:.3f}) (end {cw / 2:.3f} {ch / 2:.3f}) (stroke (width 0.12) '
             '(type solid)) (fill no) (layer "F.SilkS"))\n')
    L.append(f'  (fp_rect (start {-cw / 2:.3f} {-ch / 2:.3f}) (end {cw / 2:.3f} {ch / 2:.3f}) (stroke (width 0.1) '
             '(type solid)) (fill no) (layer "F.Fab"))\n')
    cx, cy = contact_xy(1)
    L.append(f'  (fp_circle (center {RECEPT_ROW + 0.75:.3f} {cy:.3f}) (end {RECEPT_ROW + 0.95:.3f} {cy:.3f}) '
             '(stroke (width 0.12) (type solid)) (fill yes) (layer "F.SilkS"))\n')
    L.append(f'  (fp_rect (start {-cw / 2 - 0.25:.3f} {-ch / 2 - 0.25:.3f}) (end {cw / 2 + 0.25:.3f} '
             f'{ch / 2 + 0.25:.3f}) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))\n')
    L.append('  (fp_text user "COB" (at 0 0 90) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))\n')
    L.append('  (model "${KIPRJMOD}/lib/Tester.3dshapes/mezz70_receptacle.wrl" (offset (xyz 0 0 0)) '
             '(scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))\n')
    L.append(f'  (model "${{KIPRJMOD}}/lib/Tester.3dshapes/mezz_1x1_cob.step" (offset (xyz 0 0 {STACK_H})) '
             '(scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))\n')
    L.append(')\n')
    os.makedirs(FP_DIR, exist_ok=True)
    with open(os.path.join(FP_DIR, RECEPT_FP + '.kicad_mod'), 'w', encoding='utf-8') as fh:
        fh.write(''.join(L))


def receptacle_wrl():
    """A plain moulding with two rows of gold contacts, VRML in KiCad's 0.1 inch units."""
    u = 1 / 2.54

    def box(cx, cy, cz, sx, sy, sz, col):
        return (f'Transform {{ translation {cx * u:.4f} {cy * u:.4f} {cz * u:.4f} children [ Shape {{ appearance '
                f'Appearance {{ material Material {{ diffuseColor {col} specularColor 0.2 0.2 0.2 shininess 0.3 }} }} '
                f'geometry Box {{ size {sx * u:.4f} {sy * u:.4f} {sz * u:.4f} }} }} ] }}\n')
    bx, by, bz = RECEPT_BODY
    out = ['#VRML V2.0 utf8\n', box(0, 0, bz / 2, bx, by, bz, '0.92 0.90 0.84')]
    for k in range(1, 71):
        x, y = contact_xy(k)
        out.append(box(math.copysign(RECEPT_ROW, x), -y, 0.06, 0.2, 0.22, 0.12, '0.85 0.65 0.2'))
    os.makedirs(MODEL_DIR, exist_ok=True)
    with open(os.path.join(MODEL_DIR, 'mezz70_receptacle.wrl'), 'w', encoding='utf-8') as fh:
        fh.write(''.join(out))


def cob_step(centre):
    """KiCad's STEP export of the reference COB, origin at its centre, z = 0 its underside."""
    path = os.path.join(MODEL_DIR, 'mezz_1x1_cob.step')
    os.makedirs(MODEL_DIR, exist_ok=True)
    r = subprocess.run([KICAD_CLI, 'pcb', 'export', 'step', '--force', '--subst-models', '--include-pads',
                        '--include-tracks', '--include-silkscreen', '--include-soldermask', '--user-origin',
                        f'{centre[0]:.3f}x{centre[1]:.3f}mm', '-o', path, REF_COB], capture_output=True, text=True)
    if not os.path.exists(path):
        raise RuntimeError(r.stderr[-800:] + r.stdout[-800:])


# ---------------------------------------------------------------- the design

def build(bd, sig_net):
    B = bd
    # ---- the COB on its receptacle, the rails' decoupling under it ------------------------------------------------
    jx, jy = 17.0, 30.0
    j1 = {k: 'GND' for k in MEZZ_GND}
    j1.update({k: 'DUT_IO' for k in MEZZ_IO})
    j1.update({k: 'DUT_CORE' for k in MEZZ_CORE})
    j1.update({k: 'DUT_AUX' for k in MEZZ_AUX})
    j1.update({k: 'DUT_' + sig_net[k] for k in MEZZ_SIG})
    j1['MP'] = 'GND'
    B.add(LIB, RECEPT_FP, jx, jy, 0, 'F', j1, 'HC-PBB40C-70DS-0.4V-1.5-02', ref='J1')
    for i, (net, x, y) in enumerate((('DUT_CORE', jx + 2.6, jy - 2.8), ('DUT_CORE', jx - 2.6, jy + 2.8),
                                     ('DUT_IO', jx + 2.6, jy - 4.6), ('DUT_IO', jx + 2.6, jy + 2.4),
                                     ('DUT_IO', jx - 2.6, jy + 4.6), ('DUT_IO', jx - 2.6, jy - 3.6),
                                     ('DUT_AUX', jx + 2.6, jy + 0.4), ('DUT_AUX', jx - 2.6, jy - 0.4))):
        B.two('C', x, y, net, 'GND', '100n', 90, 'B', settle='y')
    B.two('C', jx + 4.6, jy - 1.0, 'DUT_CORE', 'GND', '10u', 90, 'B', '0603', settle='y')
    B.two('C', jx - 4.6, jy + 1.0, 'DUT_IO', 'GND', '10u', 90, 'B', '0603', settle='y')
    # on the back: on the front it sat in the path of the bundle wrapping round J1's bottom end
    B.add('Jumper', 'SolderJumper-3_P1.3mm_Bridged12_RoundedPad1.0x1.5mm', jx, 41.4, 0, 'B',
          {'1': 'DUT_CORE', '2': 'DUT_AUX', '3': 'DUT_IO'}, 'AUX: core / I/O', prefix='JP')

    # ---- the FPGA ------------------------------------------------------------------------------------------------
    ux, uy = 50.0, 30.0
    pins = {}
    for net, ps in FPGA_PWR.items():
        pins.update({p: net for p in ps})
    pins.update(FPGA_SPI)
    pins.update(FIFO)
    pins.update(OTHER)
    pins.update({p: 'FPGA_' + sig_net[k] for p, k in DUT_ORDER})
    assert len(pins) == len(set(pins))
    B.add('Package_QFP', 'TQFP-144_20x20mm_P0.5mm', ux, uy, 0, 'F', pins, 'iCE40HX4K-TQ144', ref='U1')
    # 100 n on every supply pin, on the back under the pin ring
    for p in FPGA_PWR['+1V2']:
        B.near('U1', p, 4.2, 'C', '+1V2', 'GND', '100n')
    for p in FPGA_PWR['+3V3']:
        B.near('U1', p, 4.2, 'C', '+3V3', 'GND', '100n')
    B.two('C', ux - 2.0, uy, '+1V2', 'GND', '10u', 90, 'B', '0805', settle='x')
    B.two('C', ux + 2.0, uy, '+3V3', 'GND', '10u', 90, 'B', '0805', settle='x')
    # PLL filters: 100 ohm from +1V2, 10 u + 100 n to GND (Lattice's iCE40 hardware checklist)
    for pll, pin in (('VCCPLL0', 54), ('VCCPLL1', 126)):
        B.near('U1', pin, 3.6, 'R', '+1V2', pll, '100', along=-1.4)
        B.near('U1', pin, 3.6, 'C', pll, 'GND', '100n', along=0.0)
        B.near('U1', pin, 3.6, 'C', pll, 'GND', '10u', size='0603', along=1.6)
    # configuration: CDONE / CRESET pull-ups, the SPI flash
    B.two('R', 52.5, 44.6, 'CDONE', '+3V3', '10k', 90)
    B.two('R', 51.0, 44.6, 'CRESET', '+3V3', '10k', 90)
    B.add('Package_SO', 'SOIC-8_5.3x5.3mm_P1.27mm', 59.0, 48.0, 0, 'F',
          {'1': 'SPI_SS', '2': 'SPI_MISO', '3': '+3V3', '4': 'GND', '5': 'SPI_MOSI', '6': 'SPI_SCK', '7': '+3V3',
           '8': '+3V3'}, 'W25Q32JVSS', prefix='U')
    B.two('C', 59.0, 53.2, '+3V3', 'GND', '100n')
    B.two('R', 53.4, 49.6, 'SPI_SS', '+3V3', '10k', 90, settle='y')
    # 12 MHz oscillator on GBIN3 (pin 93)
    B.add('Oscillator', 'Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm', 65.0, 27.6, 90, 'F',
          {'1': '+3V3', '2': 'GND', '3': 'CLK12', '4': '+3V3'}, '12 MHz', prefix='X')
    B.two('C', 65.0, 31.4, '+3V3', 'GND', '100n')

    # ---- the series resistors: 14 arrays in a column between the COB and the FPGA -------------------------------
    order = [k for _, k in DUT_ORDER]             # contacts in FPGA-path order, top to bottom
    for i in range(14):
        y = 11.4 + i * 2.7
        four = order[4 * i:4 * i + 4]
        p = {}
        for j, k in enumerate(four):              # pad 1 + j (left, COB side) -> pad 8 - j (right, FPGA side)
            p[str(1 + j)] = 'DUT_' + sig_net[k]
            p[str(8 - j)] = 'FPGA_' + sig_net[k]
        B.add('Resistor_SMD', 'R_Array_Convex_4x0402', 31.0, y, 0, 'F', p, '4 x 100', prefix='RN')

    # ---- the two rails, below the COB ----------------------------------------------------------------------------
    for i, (kind, x0) in enumerate((('CORE', 6.2), ('IO', 18.6))):
        y0 = 45.0
        k = kind
        B.add('Package_TO_SOT_SMD', 'SOT-23-6', x0 + 2.6, y0 + 2.8, 0, 'F',
              {'1': '+3V3', '2': 'GND', '3': f'{k}_EN', '4': f'{k}_CT', '5': f'{k}_SW', '6': f'{k}_SW'},
              'TPS22918DBV', prefix='U')
        B.two('R', x0 + 8.6, y0 + 2.8, f'{k}_SW', f'DUT_{k}', '0.5', 90, size='1206')
        B.add('Package_SO', 'TSSOP-10_3x3mm_P0.5mm', x0 + 8.0, y0 + 8.6, 0, 'F',
              {'1': 'GND', '2': 'GND' if kind == 'CORE' else '+3V3', '3': f'ALERT_{k}', '4': 'SDA', '5': 'SCL',
               '6': '+3V3', '7': 'GND', '8': f'DUT_{k}', '9': f'DUT_{k}', '10': f'{k}_SW'}, 'INA226', prefix='U')
        B.two('C', x0 + 1.4, y0 + 6.4, '+3V3', 'GND', '1u', 90)
        B.two('C', x0 + 2.8, y0 + 6.4, f'{k}_CT', 'GND', '1n', 90)
        B.two('R', x0 + 1.4, y0 + 9.4, f'{k}_EN', 'GND', '4.7k', 90)
        B.two('R', x0 + 2.8, y0 + 9.4, f'ALERT_{k}', '+3V3', '10k', 90)
        B.two('C', x0 + 8.0, y0 + 12.6, '+3V3', 'GND', '100n')
        B.blocks.append((f'{"Core" if kind == "CORE" else "I/O"} rail', x0 - 0.4, y0 - 0.4, x0 + 12.0, y0 + 14.0))
    B.two('R', 32.4, 51.0, 'SCL', '+3V3', '4.7k', 90)
    B.two('R', 33.8, 51.0, 'SDA', '+3V3', '4.7k', 90)
    for net, x in (('DUT_CORE', 33.5), ('DUT_IO', 36.5), ('GND', 39.5)):
        B.add('TestPoint', 'TestPoint_Pad_1.5x1.5mm', x, 56.5, 0, 'F', {'1': net}, net, prefix='TP')

    # ---- USB: FT2232HL, EEPROM, crystal, USB-C, ESD ----------------------------------------------------------------
    fx, fy = 77.0, 24.0
    ft = {1: 'GND', 5: 'GND', 11: 'GND', 15: 'GND', 25: 'GND', 35: 'GND', 47: 'GND', 51: 'GND', 10: 'GND', 13: 'GND',
          2: 'FT_OSCI', 3: 'FT_OSCO', 4: 'FT_VPHY', 9: 'FT_VPLL', 6: 'FT_REF', 7: 'USB_DM', 8: 'USB_DP',
          12: 'FT_VCORE', 37: 'FT_VCORE', 64: 'FT_VCORE', 49: 'FT_VCORE', 50: '+3V3', 14: 'FT_RESET',
          20: '+3V3', 31: '+3V3', 42: '+3V3', 56: '+3V3',
          16: 'SPI_SCK', 17: 'SPI_MOSI', 18: 'SPI_MISO', 21: 'SPI_SS', 23: 'CDONE', 24: 'CRESET',
          38: 'FIFO_D0', 39: 'FIFO_D1', 40: 'FIFO_D2', 41: 'FIFO_D3', 43: 'FIFO_D4', 44: 'FIFO_D5', 45: 'FIFO_D6',
          46: 'FIFO_D7', 48: 'FIFO_RXF', 52: 'FIFO_TXE', 53: 'FIFO_RD', 54: 'FIFO_WR',
          61: 'EE_DATA', 62: 'EE_CLK', 63: 'EE_CS'}
    B.add('Package_QFP', 'LQFP-64_10x10mm_P0.5mm', fx, fy, 180, 'F', ft, 'FT2232HL', ref='U2')
    for p, net in ((20, '+3V3'), (31, '+3V3'), (42, '+3V3'), (56, '+3V3'), (12, 'FT_VCORE'), (37, 'FT_VCORE'),
                   (64, 'FT_VCORE'), (50, '+3V3'), (4, 'FT_VPHY')):
        B.near('U2', p, 2.6, 'C', net, 'GND', '100n')
    # VPLL's cap placed by hand, GND pad up: one ground via between it and pin 11 serves both (boards repo rule,
    # tools/gnd_via_place.py); settle() had pushed it under the far pin row with no room for a via
    B.two('C', fx + 4.25, fy + 0.2, 'FT_VPLL', 'GND', '100n', 270, 'B')
    B.two('C', fx - 1.2, fy, 'FT_VCORE', 'GND', '4.7u', 90, 'B', '0603', settle='x')
    B.two('C', fx + 1.2, fy, '+3V3', 'GND', '4.7u', 90, 'B', '0603', settle='x')
    B.two('R', fx, fy - 2.2, 'FT_REF', 'GND', '12k', 0, 'B', settle='x')
    B.two('R', fx, fy + 2.2, 'FT_RESET', '+3V3', '10k', 0, 'B', settle='x')
    B.two('FB', fx + 4.25, fy - 3.4, '+3V3', 'FT_VPHY', '600R', 90, 'B', size='0402')   # clear of pin 11's via
    B.two('FB', fx + 1.4, fy + 2.2, '+3V3', 'FT_VPLL', '600R', 90, 'B', settle='x')
    B.add('Crystal', 'Crystal_SMD_3225-4Pin_3.2x2.5mm', 84.6, 34.0, 0, 'F',
          {'1': 'FT_OSCI', '2': 'GND', '3': 'FT_OSCO', '4': 'GND'}, '12 MHz', prefix='Y')
    B.two('C', 81.7, 34.0, 'FT_OSCI', 'GND', '18p', 90)
    B.two('C', 87.5, 34.0, 'FT_OSCO', 'GND', '18p', 90)
    B.add('Package_TO_SOT_SMD', 'SOT-23-6', 76.0, 35.4, 0, 'F',
          {'1': 'EE_DO', '2': 'GND', '3': 'EE_DATA', '4': 'EE_CLK', '5': 'EE_CS', '6': '+3V3'}, '93LC56B', prefix='U')
    B.two('R', 72.6, 34.2, 'EE_DO', 'EE_DATA', '2.2k', 90)
    for i, net in enumerate(('EE_CS', 'EE_CLK', 'EE_DATA')):
        B.two('R', 72.6 + 1.3 * i, 38.2, net, '+3V3', '10k', 90)
    B.two('C', 79.4, 35.4, '+3V3', 'GND', '100n', 90)
    usb = {'A1': 'GND', 'A12': 'GND', 'B1': 'GND', 'B12': 'GND', 'A4': 'VBUS', 'A9': 'VBUS', 'B4': 'VBUS',
           'B9': 'VBUS', 'A5': 'USB_CC1', 'B5': 'USB_CC2', 'A6': 'USB_DP', 'B6': 'USB_DP', 'A7': 'USB_DM',
           'B7': 'USB_DM', 'SH': 'GND'}
    B.add('Connector_USB', 'USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal', 90.0, 24.0, 0, 'F', usb,
          'USB-C', ref='J2')
    B.orient_to('J2', '+x')
    B.shift_to('J2', 'x2', W + 1.2)
    B.add('Package_TO_SOT_SMD', 'SOT-23-6', 86.0, 30.4, 0, 'F',
          {'1': 'USB_DP', '6': 'USB_DP', '3': 'USB_DM', '4': 'USB_DM', '5': '+5V', '2': 'GND'}, 'USBLC6-2SC6',
          prefix='U')
    B.two('R', 86.0, 16.4, 'USB_CC1', 'GND', '5.1k', 0)
    B.two('R', 86.0, 15.0, 'USB_CC2', 'GND', '5.1k', 0)
    B.two('F', 90.6, 38.6, 'VBUS', '+5V', '500mA', 90)

    # ---- power: AMS1117 3.3 V from USB, 1.2 V from 3.3 V --------------------------------------------------------
    B.add('Package_TO_SOT_SMD', 'SOT-223-3_TabPin2', 87.6, 47.6, 0, 'F', {'1': 'GND', '2': '+3V3', '3': '+5V'},
          'AMS1117-3.3', prefix='U')
    B.two('C', 81.4, 44.0, '+5V', 'GND', '10u', 90, size='0805')
    B.two('C', 81.4, 49.0, '+3V3', 'GND', '22u', 90, size='0805')
    B.add('Package_TO_SOT_SMD', 'SOT-223-3_TabPin2', 72.4, 47.6, 0, 'F', {'1': 'GND', '2': '+1V2', '3': '+3V3'},
          'AMS1117-1.2', prefix='U')
    B.two('C', 66.6, 44.0, '+3V3', 'GND', '10u', 90, size='0805')
    B.two('C', 66.6, 49.0, '+1V2', 'GND', '10u', 90, size='0805')
    B.two('LED', 90.0, 54.0, 'PWR_LED', 'GND', 'green', 0)
    B.two('R', 86.8, 54.0, '+3V3', 'PWR_LED', '1k', 0)

    # ---- extras: LEDs, button, Pmod ------------------------------------------------------------------------------
    for i in range(4):
        x = 64.0 + 2.4 * i
        B.two('LED', x, 55.0, f'LED{i + 1}_A', 'GND', 'LED', 90)
        B.two('R', x, 58.2, f'LED{i + 1}', f'LED{i + 1}_A', '1k', 90)
    B.add('Button_Switch_SMD', 'SW_SPST_TL3342', 78.6, 57.0, 0, 'F', {'1': 'BTN', '2': 'GND'}, 'button', prefix='SW')
    B.two('R', 73.6, 54.0, 'BTN', '+3V3', '10k', 90)
    pm = {}
    for k in range(1, 7):
        pm[str(2 * k - 1)] = {5: 'GND', 6: '+3V3'}.get(k, f'PMOD{k}')
        pm[str(2 * k)] = {11: 'GND', 12: '+3V3'}.get(k + 6, f'PMOD{k + 6}')
    B.add('Connector_PinHeader_2.54mm', 'PinHeader_2x06_P2.54mm_Horizontal', 55.0, 6.0, 0, 'F', pm, 'Pmod',
          ref='J3')
    B.orient_to('J3', '-y')
    fp = B.fps['J3']
    pads = [p.GetPosition() for p in fp.Pads()]
    cx = sum(ToMM(p.x) for p in pads) / len(pads) - X0
    v = fp.GetPosition()
    fp.SetPosition(VECTOR2I(v.x + FromMM(57.0 - cx), v.y))
    inner = max(ToMM(p.GetPosition().y) - Y0 for p in fp.Pads())
    v = fp.GetPosition()
    fp.SetPosition(VECTOR2I(v.x, v.y + FromMM(5.2 - inner)))
    for i, (x, y) in enumerate(((3.5, 3.5), (W - 3.5, 3.5), (3.5, H - 3.5), (W - 3.5, H - 3.5))):
        B.add('MountingHole', 'MountingHole_3.2mm_M3', x, y, 0, 'F', {}, 'M3', ref=f'H{i + 1}')

    # ---- silk: block boxes and labels -----------------------------------------------------------------------------
    B.blocks += [('100 Ω', 29.4, 9.6, 32.6, 48.4), ('iCE40HX4K', 38.0, 18.0, 62.0, 42.0),
                 ('FT2232H', 70.4, 17.4, 83.6, 30.6), ('Flash', 54.6, 43.0, 63.4, 54.4),
                 ('3.3 V', 79.8, 42.0, 93.0, 51.4), ('1.2 V', 64.8, 42.0, 78.4, 51.4),
                 ('LEDs, button', 62.6, 52.6, 81.6, 60.0)]
    for label, x1, y1, x2, y2 in B.blocks:
        B.box(x1, y1, x2, y2)
        B.text(label, (x1 + x2) / 2, y1 - 0.9, 0.9)
    B.text('mezzanine COB', jx, 20.4, 0.9)
    B.text('pin 1', jx + 4.2, jy - 6.8, 0.7)
    B.text('USB-C', 90.0, 18.0, 0.8)
    B.text('Pmod', 50.4, 8.4, 0.8)
    B.text('mezz70-ice40-tester', 47.0, 58.4, 1.1)
    B.text('wafer.space COB simple tester', 47.0, 60.2, 0.8)
    B.text('decoupling, PLL filters', ux, uy + 3.0, 0.8, pcbnew.B_SilkS)
    B.text('rail decoupling', jx, jy + 7.6, 0.8, pcbnew.B_SilkS)


def sig_names(nets):
    """Contact -> short net name for the 56 signal contacts: P<n> from the reference COB's /pad_<n>."""
    out = {}
    for k in MEZZ_SIG:
        n = nets[k]
        assert n.startswith('/pad_'), (k, n)
        out[k] = 'P' + n[len('/pad_'):]
    return out


J1_CYCLE = tuple(range(54, 71)) + tuple(range(1, 54))     # the plug's contacts in planar (crossing-free) order


def dut_order():
    """(FPGA pin, contact) for the 56 signals, chosen so the bundle from J1 to the FPGA never crosses itself (a
    crossing costs two vias at 0.4 mm pitch; Freerouting stalled on the first, sorted-by-height map, 2026-11-15).
    J1's right column (1-35) faces the FPGA; the left column (36-70) faces away, so its upper half (54-70) wraps round
    the top end of J1 and its lower half (36-53) round the bottom end.  Read in the plug's own cyclic order from 54,
    the contacts come out top to bottom in the order the tracks lie in the resistor column: 14 + 28 + 14 signals,
    which are exactly the FPGA's top-bank, left-bank and bottom-bank DUT pins (DUT_PINS, in path order)."""
    contacts = [k for k in J1_CYCLE if k in MEZZ_SIG]
    groups = [sum(1 for k in contacts if lo <= k <= hi) for lo, hi in ((54, 70), (1, 35), (36, 53))]
    assert groups == [14, 28, 14], groups
    return list(zip(DUT_PINS, contacts))


DUT_ORDER = dut_order()


def project_file():
    pro = os.path.join(OUT, PROJ + '.kicad_pro')
    if not os.path.exists(pro):                 # a plain project file, from a sibling breakout
        src = os.path.join(REPO, 'breakouts', 'lga100-socket-test', 'lga100-socket-test.kicad_pro')
        txt = open(src, encoding='utf-8').read().replace('lga100-socket-test', PROJ)
        open(pro, 'w', encoding='utf-8').write(txt)
    with open(os.path.join(OUT, 'fp-lib-table'), 'w', encoding='utf-8') as fh:
        fh.write(f'(fp_lib_table\n  (version 7)\n  (lib (name "{LIB}")(type "KiCad")(uri "${{KIPRJMOD}}/lib/{LIB}.pretty")'
                 '(options "")(descr "simple tester parts"))\n)\n')


def fill_and_check(pcb):
    """Fills the GND pours and saves the board (kicad-cli's DRC with --refill-zones: the python zone filler crashes
    on a board built in memory), and returns the DRC counts: errors by type, unconnected items."""
    from collections import Counter
    rep = os.path.join(OUT, 'renders', 'drc.json')
    os.makedirs(os.path.dirname(rep), exist_ok=True)
    subprocess.run([KICAD_CLI, 'pcb', 'drc', '--severity-all', '--refill-zones', '--save-board', '--format', 'json',
                    '-o', rep, pcb], capture_output=True, text=True)
    d = json.load(open(rep, encoding='utf-8'))
    v = Counter(f"{x['severity']}:{x['type']}" for x in d.get('violations', []))
    return dict(violations=dict(v), unconnected=len(d.get('unconnected_items', [])))


def find_java():
    """Freerouting needs Java 21+. A shell started before the JDK was installed has no java on PATH: put the newest
    installed JDK's bin first (route_board.py looks java up on PATH)."""
    import glob
    import shutil
    if shutil.which('java'):
        return shutil.which('java')
    for pat in (r'C:\Program Files\Eclipse Adoptium\jdk-*\bin', r'C:\Program Files\Java\jdk-*\bin',
                r'C:\Program Files\Microsoft\jdk-*\bin'):
        hits = sorted(glob.glob(pat))
        if hits:
            os.environ['PATH'] = hits[-1] + os.pathsep + os.environ['PATH']
            return os.path.join(hits[-1], 'java.exe')
    return None


def route(pcb, variants):
    """Routes the board in place with the boards repo's pipeline (../boards/tools/route_board.py, the scheme of that
    repo's CLAUDE.md): a locked ground via on a thermal spoke of every GND pad, Freerouting variants in parallel (the
    best kept), stitching vias for cut-off pour, dangling-stub cleanup, pour-dam repair, then DRC, the ground-via check
    and the pour check.  Then that repo's style_check.py (the user's hand-routed style).  Writes renders/route.log and
    returns the summary for facts.json."""
    java = find_java()
    if not os.path.isdir(BOARDS_TOOLS):
        raise SystemExit(f'routing needs the boards repo tools at {BOARDS_TOOLS} (set BOARDS_TOOLS)')
    if not java:
        raise SystemExit('routing needs Java 21+ for Freerouting (none on PATH or under Program Files)')
    cmd = [sys.executable, os.path.join(BOARDS_TOOLS, 'route_board.py'), pcb, '--from-scratch', '--no-catalog',
           '--variants', variants, '--jobs', str(len(variants.split(','))), '--passes', '30',
           '--fr-timeout', '200', '--batches', '1']
    print('routing:', ' '.join(cmd[1:]))
    r = subprocess.run(cmd, capture_output=True, text=True)
    s = subprocess.run([sys.executable, os.path.join(BOARDS_TOOLS, 'style_check.py'), pcb], capture_output=True,
                       text=True)
    log = os.path.join(OUT, 'renders', 'route.log')
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, 'w', encoding='utf-8') as fh:
        fh.write(r.stdout + r.stderr + '\n---- style_check.py\n' + s.stdout + s.stderr)
    out = r.stdout.splitlines()
    pick = ('kept variant', 'DRC violations', 'Unconnected', 'Ground vias', 'Pour', 'RESULT')
    summary = [ln.strip() for ln in out if ln.strip().startswith(pick)]
    style = [ln.rstrip() for ln in s.stdout.splitlines() if ln.strip()]
    print('\n'.join(summary + style))
    if 'no variant produced a routed board' in r.stdout:
        raise SystemExit(f'routing failed: no Freerouting variant finished (see {log})')
    return dict(exit=r.returncode, summary=summary, style=style, style_exit=s.returncode, variants=variants)


def board_stats(pcb):
    """Tracks, vias (ground / signal) and track length per layer of the routed board."""
    b = pcbnew.LoadBoard(pcb)
    st = dict(tracks=0, vias=0, gnd_vias=0, f_mm=0.0, b_mm=0.0)
    for t in b.GetTracks():
        if t.GetClass() == 'PCB_VIA':
            st['vias'] += 1
            st['gnd_vias'] += 'GND' in t.GetNetname()
        else:
            st['tracks'] += 1
            st['f_mm' if t.GetLayer() == pcbnew.F_Cu else 'b_mm'] += ToMM(t.GetLength())
    st['f_mm'], st['b_mm'] = round(st['f_mm']), round(st['b_mm'])
    return st


def renders(pcb):
    out = os.path.join(OUT, 'renders')
    os.makedirs(out, exist_ok=True)
    for side in ('top', 'bottom'):
        subprocess.run([KICAD_CLI, 'pcb', 'render', '--side', side, '--width', '2400', '--height', '1700',
                        '--quality', 'basic', '-o', os.path.join(out, side + '.png'), pcb], capture_output=True)
        crop_black(os.path.join(out, side + '.png'))
    for side in ('top', 'bottom'):
        png = os.path.join(out, side + '-oblique.png')
        subprocess.run([KICAD_CLI, 'pcb', 'render', '--side', side, '--rotate', '-45,0,45', '--perspective', '--zoom',
                        '0.8', '--width', '2400', '--height', '1800', '--quality', 'basic', '-o', png, pcb],
                       capture_output=True)
        crop_black(png)


def crop_black(png, pad=40):
    from PIL import Image
    im = Image.open(png).convert('RGB')
    box = im.point(lambda v: 255 if v > 12 else 0).convert('L').getbbox()
    if box:
        l, t, r, b = box
        im.crop((max(l - pad, 0), max(t - pad, 0), min(r + pad, im.width), min(b + pad, im.height))).save(png)


def route_status(facts):
    r = facts.get('routed')
    if not r:
        return ('Status: **placed, not routed** (2026-11-15). Every pad is on its net, so the ratsnest shows every '
                'connection.')
    head = ('**routed**' if r['exit'] == 0 else '**routed, checks not all clean**')
    lines = '\n'.join(f'    {s}' for s in r['summary'] + ['', 'style_check.py:'] + r['style'])
    return (f"Status: {head} (2026-11-15). {r['tracks']} track segments ({r['f_mm']} mm on F.Cu, {r['b_mm']} mm on "
            f"B.Cu), {r['vias']} vias ({r['gnd_vias']} ground).\n\n{lines}")


def write_readme(bd, facts, overlaps):
    pin_rows = '\n'.join(f'| {u} | {n} |' for u, n in BUDGET)
    dut_rows = '\n'.join(f'| {k} | {sig} | {p} |' for p, k, sig in facts['dut_map'])
    text = f"""# {PROJ}

The simple tester of [docs/test_harness.html](../../docs/test_harness.html) (part 1): the original wafer.space
mezzanine COB plugs onto a 70-pin 0.4 mm receptacle, each of its 56 signal contacts goes through one 100 Ω resistor to
an iCE40HX4K-TQ144 pin, and the die runs at 3.3 V on two switched, monitored rails. An FT2232HL on USB-C programs the
flash (channel A) and talks to the FPGA (channel B, FIFO or UART); USB also powers the board.

{route_status(facts)}

{facts['parts']} parts, {facts['nets']} nets, {W:.0f} x {H:.0f} mm, 2 layers, GND poured on both. There is no schematic
yet: the netlist is the model in `tools/lga/simple_tester.py`. Reference designators are hidden; the silkscreen has a
box and label per block, as on the full harness.

Regenerate (overwrites the board, the J1 footprint, the 3D models and the renders, and re-routes; Freerouting is not
deterministic, so each run routes differently; `--no-route` stops at placement):
`"C:/Program Files/KiCad/10.0/bin/python.exe" tools/lga/simple_tester.py`

## Routing

Routed with the pipeline of the sibling `boards` repo (`../boards/tools/route_board.py`, its CLAUDE.md "PCB Routing
Policy"), no hand-placed copper:

1. `gnd_via_place.py`: a locked 0.6 / 0.3 mm via on a thermal spoke of every SMD ground pad (the FT2232H's VPLL cap
   and FB1 were placed by hand so pin 11 has room for one).
2. Freerouting 2.5, variants {facts['routed']['variants'] if facts.get('routed') else ROUTE_VARIANTS} in parallel
   (hand = the user's hand-routed style: 0.2 mm signals, 0.5 mm power, B.Cu 2-4x dearer; top = B.Cu 10-15x dearer
   and spaced for the pour), the best kept by unrouted count, DRC, and pour reach.
3. Stitching vias where routing cut the pour off, dangling stubs removed, pour-dam repair re-routes.
4. DRC, `gnd_via_check.py`, `pour_check.py`, then `style_check.py` against the user's hand-routed boards.

Full log: `renders/route.log`.

## Floor plan (top view, mm from the top-left corner)

| Block | Where | Parts |
|---|---|---|
| COB on J1 | centre (17, 30), the COB outline on the silk | HC-PBB40C-70DS receptacle; rail decoupling (8 x 100 n, 2 x 10 u) on the back under it; JP1 on the back below it moves PWR_AUX between the rails (bridged to core) |
| Series resistors | a column at x 31, y 11.4 to 46.5 | 14 arrays of 4 x 0402, COB side on pads 1-4, FPGA side on 8-5 |
| FPGA | centre (50, 30) | iCE40HX4K-TQ144; 100 n on every supply pin and the PLL filters on the back; 10 k on CDONE and CRESET; 12 MHz oscillator on GBIN3 (pin 93) to its right |
| Flash | below the FPGA's SPI pins | W25Q32JVSS, 10 k on SS |
| USB | top right | FT2232HL turned 180° (channel B faces the FPGA), 93LC56B, 12 MHz crystal, USB-C on the right edge, USBLC6, CC resistors, fuse |
| Power | bottom right | AMS1117-3.3 from USB, AMS1117-1.2 from 3.3 V, power LED |
| Rails | below the COB, x 6 to 31 | per rail: TPS22918, 0.5 Ω shunt, INA226 (core 0x40, I/O 0x41), enable pull-down 4.7 k, ALERT pull-up; I²C pull-ups; test points DUT_CORE, DUT_IO, GND |
| Extras | bottom and top edge | 4 LEDs, a button; Pmod (2 x 6 right-angle header) on the top edge |

## FPGA pins ({facts['used']} of {N_IO})

| Use | Pins |
|---|---|
{pin_rows}

DUT contact → net → FPGA pin. The map is chosen so the bundle never crosses itself: J1's right column (1-35) runs
straight to the FPGA's left bank, the left column's upper half (54-70) wraps round J1's top end to the top bank and
its lower half (36-53) round the bottom end to the bottom bank (14 + 28 + 14 signals); the resistor column holds them
in that order, top to bottom:

| Contact | Net (COB) | FPGA pin |
|---|---|---|
{dut_rows}

## To check before an order

- **J1 land pattern.** Pad positions follow the COB's plug contacts (read from `reference/mezzanine/1x1-cob`), pad k
  under plug contact k. The row spacing ({2 * RECEPT_ROW:.1f} mm), pad size ({RECEPT_PAD[0]} x {RECEPT_PAD[1]} mm) and
  fitting pads are placeholders: take them from the HCTL HC-PBB40C-70DS (or Hirose DF40C-70DS) drawing, and confirm
  that receptacle pin k mates plug pin k.
- **Stack height.** The 3D view puts the COB {STACK_H} mm above the board (the -1.5 receptacle).
- **TPS22918 pinout** (1 VIN, 2 GND, 3 ON, 4 CT, 5 QOD, 6 VOUT) and the USBLC6 / 93LC56B pin tables were typed from
  memory onto KiCad's generic SOT-23-6.
- **AMS1117-1.2** from 3.3 V: 2.1 V headroom, fine for the iCE40 core.
- **Routing.** Auto-routed (see above): look over the DUT bundle from J1 through the arrays, the USB pair (not
  length-matched or impedance-controlled; fine at full speed, 12 Mbit/s) and the rail paths through the shunts
  before an order.

DRC (kicad-cli, all severities, `renders/drc.json`):
{', '.join(f'{k} {n}' for k, n in sorted(facts['drc']['violations'].items())) or 'no violations'};
{facts['drc']['unconnected']} unconnected.

Courtyard overlaps (bounding boxes, same side): {len(overlaps)}{(': ' + ', '.join(f'{a}/{b}' for a, b in overlaps)) if overlaps else ''}.

Renders (kicad-cli, the COB shown plugged in): `renders/top-oblique.png`, `bottom-oblique.png`, `top.png`,
`bottom.png`.
"""
    with open(os.path.join(OUT, 'README.md'), 'w', encoding='utf-8') as fh:
        fh.write(text)


def main(argv):
    if '--readme' in argv:                       # rewrite README.md from facts.json only (no board changes)
        facts = json.load(open(os.path.join(OUT, 'facts.json'), encoding='utf-8'))
        write_readme(None, facts, [tuple(p) for p in facts.get('overlap_pairs', [])])
        return
    os.makedirs(OUT, exist_ok=True)
    nets, centre, cob_size = ref_nets()
    sig = sig_names(nets)
    receptacle_footprint(cob_size)
    receptacle_wrl()
    cob_step(centre)
    project_file()
    bd = Board()
    bd.rules()
    bd.outline()
    build(bd, sig)
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        bd.zone(layer, 'GND')
    pcb = os.path.join(OUT, PROJ + '.kicad_pcb')
    bd.b.SetFileName(pcb)
    pcbnew.SaveBoard(pcb, bd.b)
    drc = fill_and_check(pcb)
    routed = None
    if '--no-route' not in argv:
        routed = route(pcb, ROUTE_VARIANTS)
        drc = fill_and_check(pcb)
        routed.update(board_stats(pcb))
    ov = bd.overlaps()
    parts = len(bd.fps) - 4
    facts = dict(parts=parts, nets=len(bd.nets), w=W, h=H, layers=2, used=sum(n for _, n in BUDGET), io=N_IO,
                 budget=BUDGET, overlaps=len(ov), overlap_pairs=ov, drc=drc, routed=routed,
                 dut_map=[(p, k, sig[k]) for p, k in sorted(DUT_ORDER, key=lambda t: t[1])])
    json.dump(facts, open(os.path.join(OUT, 'facts.json'), 'w'), indent=1)
    write_readme(bd, facts, ov)
    print(f'{pcb}: {parts} parts, {len(bd.nets)} nets; courtyard overlaps {len(ov)}: {ov}')
    if '--no-render' not in argv:
        renders(pcb)
        print('renders written')


if __name__ == '__main__':
    main(sys.argv[1:])
