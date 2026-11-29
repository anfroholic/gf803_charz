"""The test harness board: breakouts/lga100-test-harness (6 layers, 200 x 180 mm).  Run with KiCad's python:

    "C:/Program Files/KiCad/10.0/bin/python.exe" tools/lga/harness_board.py [--no-out]

Writes the libraries (harness_lib), the schematic (harness_sch, with its netlist and ERC checks), then the board from
the same expansion: every part at the position its template gives it (harness_design.lay_*: parts grouped round the
chip they serve, blocks at the floor plan of harness_design.build), every pad on its net, footprint paths set to the
schematic's sheet / symbol UUIDs (so kicad-cli's parity check passes), outline, stack-up, GND planes on L2 / L5,
power islands on L4, silkscreen boxes and labels for the functional blocks (no reference designators: they are
hidden).  No copper is routed unless --route is given (harness_route: the socket escape, the escape to the cells,
the cell templates, the BGA fan-outs; written for the 2026-10-22 floor plan, not re-checked against this one).
Renders and the README come last; DRC only with --drc.
"""
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbnew  # noqa: E402
from pcbnew import FromMM, ToMM, VECTOR2I  # noqa: E402
import harness_data as hd  # noqa: E402
import harness_design as hdn  # noqa: E402
import harness_lib as hl  # noqa: E402
import harness_sch as hs  # noqa: E402
from common import KICAD_CLI, REPO  # noqa: E402

PROJ = hl.PROJ
OUT = hl.OUT
X0, Y0 = 20.0, 20.0                       # board top-left corner on the sheet
W, H = hdn.BOARD_W, hdn.BOARD_H
LAYERS = [(pcbnew.F_Cu, 'F.Cu'), (pcbnew.In1_Cu, 'GND1'), (pcbnew.In2_Cu, 'SIG3'), (pcbnew.In3_Cu, 'PWR4'),
          (pcbnew.In4_Cu, 'GND5'), (pcbnew.B_Cu, 'B.Cu')]
STACK = (('F.Mask', 'Top Solder Mask', 0.01), ('F.Cu', 'copper', 0.035), ('dielectric 1', 'prepreg', 0.1),
         ('In1.Cu', 'copper', 0.035), ('dielectric 2', 'core', 0.5), ('In2.Cu', 'copper', 0.035),
         ('dielectric 3', 'prepreg', 0.1), ('In3.Cu', 'copper', 0.035), ('dielectric 4', 'core', 0.5),
         ('In4.Cu', 'copper', 0.035), ('dielectric 5', 'prepreg', 0.1), ('B.Cu', 'copper', 0.035),
         ('B.Mask', 'Bottom Solder Mask', 0.01))
PWR_ISLANDS = [('+1V2', (150 - 17, 59 - 17, 34, 34), 2), ('+1V5', (165, 56, 26, 36), 2),
               ('+12V_A', (0.5, 121.5, W - 1, 39), 1)]
HOLES = [(4.0, 4.0), (W - 4.0, 4.0), (4.0, H - 4.0), (W - 4.0, H - 4.0)]
SILK_W = 0.15                              # block boxes and labels


def fp_lib_path(lib):
    if lib == hl.FP_LIB:
        return os.path.join(hl.LIB_DIR, lib + '.pretty')
    if lib == 'WaferSpace_LGA':
        return os.path.join(REPO, 'lib', 'WaferSpace_LGA.pretty')
    return os.path.join(hl.KI_FP, lib + '.pretty')


class Board:
    def __init__(self):
        self.b = pcbnew.BOARD()
        self.b.SetCopperLayerCount(6)
        for lid, name in LAYERS:
            self.b.SetLayerName(lid, name)
        self.nets = {}
        self.netlist = None           # (ref, pin) -> net from kicad-cli's export, set by build()
        self.fps = {}                 # ref -> footprint
        self.parts = {}               # ref -> expanded part
        self.overflow = []

    # ---- helpers
    def net(self, name):
        if name not in self.nets:
            ni = pcbnew.NETINFO_ITEM(self.b, name)
            self.b.Add(ni)
            self.nets[name] = ni
        return self.nets[name]

    def P(self, x, y):
        return VECTOR2I(FromMM(X0 + x), FromMM(Y0 + y))

    def crt(self, fp):
        """Courtyard bbox (board frame, mm) as placed; the footprint bbox when there is no courtyard."""
        xs, ys = [], []
        for g in fp.GraphicalItems():
            if g.GetLayer() in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
                bb = g.GetBoundingBox()
                xs += [bb.GetLeft(), bb.GetRight()]
                ys += [bb.GetTop(), bb.GetBottom()]
        if not xs:
            bb = fp.GetBoundingBox(False, False)
            xs, ys = [bb.GetLeft(), bb.GetRight()], [bb.GetTop(), bb.GetBottom()]
        return ToMM(min(xs)) - X0, ToMM(min(ys)) - Y0, ToMM(max(xs)) - X0, ToMM(max(ys)) - Y0

    def load(self, p):
        lib, name = p['fp'].split(':', 1)
        fp = pcbnew.FootprintLoad(fp_lib_path(lib), name)
        if fp is None:
            raise RuntimeError(f'footprint {p["fp"]} not found for {p["ref"]}')
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(p['ref'])
        fp.SetValue(p['value'])
        return fp

    def place(self, fp, x, y, rot, side='F'):
        if fp.GetParent() is None:
            self.b.Add(fp)                       # Flip() needs a parent board
        fp.SetOrientationDegrees(rot)
        fp.SetPosition(self.P(x, y))
        if side == 'B' and fp.GetLayer() != pcbnew.B_Cu:
            fp.Flip(self.P(x, y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)   # the mirror image, as the model's x -> -x

    def add_part(self, p, design):
        fp = self.load(p)
        self.fps[p['ref']] = fp
        self.parts[p['ref']] = p
        for pad in fp.Pads():
            net = p['nets'].get(pad.GetNumber())
            if net is None and self.netlist:
                net = self.netlist.get((p['ref'], pad.GetNumber()))     # 'unconnected-(REF-Pad1)' for open pins
            if net:
                pad.SetNet(self.net(net))
        fp.SetAttributes(fp.GetAttributes() & ~pcbnew.FP_EXCLUDE_FROM_BOM)
        fp.SetLibDescription('')
        fp.Reference().SetVisible(False)         # no designators on the silk: the blocks are labelled instead
        inst = next(i for i in design.instances if i.name == p['inst'])
        sheet_uuid = hl.uid('sheet', inst.name)
        sym_uuid = hl.uid('sym', p['tpl'], p['local_ref'], 1)
        fp.SetPath(pcbnew.KIID_PATH(f'/{sheet_uuid}/{sym_uuid}'))
        if p['dnp']:
            fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_DNP)
        return fp

    # ---- placement
    def place_all(self, design, parts):
        packed = defaultdict(list)
        for p in parts:
            if p['ref'].startswith('#'):
                continue
            fp = self.add_part(p, design)
            if p['x'] is not None:
                self.place(fp, p['x'], p['y'], p['rot'], p['side'])
            else:
                packed[p['inst']].append((p, fp))
        for inst in design.instances:
            lst = packed.get(inst.name)
            if not lst:
                continue
            print(f'WARNING: {len(lst)} parts of {inst.name} have no position, packed into the block', flush=True)
            self.pack(inst, lst)

    def pack(self, inst, lst):
        """Fallback for parts without a position: shelf-pack them into the block's rectangle, round the parts
        already placed there.  Not used by the current model (every part is placed by harness_design.lay_*)."""
        ox, oy, orot = inst.frame
        if inst.tpl.pack:
            px, py, pw, ph = inst.tpl.pack
            rect = (ox + px, oy + py, pw, ph)
        else:
            bw, bh = inst.block or (40.0, 30.0)
            rect = (ox, oy, bw, bh)
        fixed_all = [(self.fps[p['ref']].GetLayer(), self.crt(self.fps[p['ref']])) for p in self.parts.values()
                     if p['inst'] == inst.name and p['x'] is not None]
        x, y = rect[0] + 0.5, rect[1] + 0.5
        row_h = 0.0
        gap = 0.4
        sized = []
        for p, fp in lst:
            self.place(fp, 0, 0, p['rot'], p['side'])
            l, t, r, bt = self.crt(fp)
            sized.append((p['side'], -(bt - t), -(r - l), p['ref'], p, fp))
        for _, _, _, _, p, fp in sorted(sized):
            fixed = [c for lay, c in fixed_all if not inst.tpl.pack or lay == fp.GetLayer()]
            l, t, r, bt = self.crt(fp)
            w, h = r - l + gap, bt - t + gap
            tries = 0
            while True:
                if x + w > rect[0] + rect[2] + 0.01 and x > rect[0] + 0.51:
                    x, y, row_h = rect[0] + 0.5, y + row_h, 0.0
                box = (x, y, x + w, y + h)
                hit = next((f for f in fixed if box[0] < f[2] + gap and box[2] > f[0] - gap and box[1] < f[3] + gap and box[3] > f[1] - gap), None)
                if hit is None:
                    break
                x = hit[2] + gap + 0.01
                tries += 1
                if tries > 50:
                    break
            dx, dy = x - l, y - t
            pos = fp.GetPosition()
            fp.SetPosition(VECTOR2I(pos.x + FromMM(dx), pos.y + FromMM(dy)))
            x += w
            row_h = max(row_h, h)
            if y + h > rect[1] + rect[3] + 0.01:
                self.overflow.append((inst.name, p['ref']))
        return

    def board_only(self, lib, name, ref, x, y, rot=0, value=''):
        fp = pcbnew.FootprintLoad(fp_lib_path(lib), name)
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(ref)
        fp.SetValue(value or name)
        fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_BOARD_ONLY | pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES)
        self.place(fp, x, y, rot)
        fp.Reference().SetVisible(False)
        self.fps[ref] = fp
        return fp

    # ---- board features
    def outline(self):
        for (x1, y1), (x2, y2) in (((0, 0), (W, 0)), ((W, 0), (W, H)), ((W, H), (0, H)), ((0, H), (0, 0))):
            s = pcbnew.PCB_SHAPE(self.b)
            s.SetShape(pcbnew.SHAPE_T_SEGMENT)
            s.SetLayer(pcbnew.Edge_Cuts)
            s.SetStart(self.P(x1, y1))
            s.SetEnd(self.P(x2, y2))
            s.SetWidth(FromMM(0.1))
            self.b.Add(s)

    def text(self, s, x, y, layer=pcbnew.F_SilkS, h=1.0, angle=0, align='c'):
        t = pcbnew.PCB_TEXT(self.b)
        t.SetText(s)
        t.SetLayer(layer)
        t.SetTextSize(VECTOR2I(FromMM(h), FromMM(h)))
        t.SetTextThickness(FromMM(h * 0.15))
        t.SetPosition(self.P(x, y))
        t.SetTextAngleDegrees(angle)
        back = layer in (pcbnew.B_SilkS, pcbnew.B_Fab)
        if align == 'l':                         # 'l' = the text runs toward board +x from its anchor, on either side
            t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_RIGHT if back else pcbnew.GR_TEXT_H_ALIGN_LEFT)
        if back:
            t.SetMirrored(True)
        self.b.Add(t)

    def silk_line(self, x1, y1, x2, y2, layer=pcbnew.F_SilkS):
        s = pcbnew.PCB_SHAPE(self.b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(layer)
        s.SetStart(self.P(x1, y1))
        s.SetEnd(self.P(x2, y2))
        s.SetWidth(FromMM(SILK_W))
        self.b.Add(s)

    def block_silk(self, design):
        """The functional blocks on the silkscreen: a thin box per block (an edge within 1.2 mm of the board edge is
        left out: the connectors hang over it) and a label per block, front and back."""
        for x, y, w, h in design.silk_boxes:
            edges = [((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)), ((x, y + h), (x, y))]
            for (x1, y1), (x2, y2) in edges:
                if (x1 == x2 and min(x1, W - x1) < 1.2) or (y1 == y2 and min(y1, H - y1) < 1.2):
                    continue
                self.silk_line(x1, y1, x2, y2)
        for s, x, y, h, rot, side, align in design.silk_labels:
            self.text(s, x, y, pcbnew.F_SilkS if side == 'F' else pcbnew.B_SilkS, h, rot, align)

    def zone(self, layer, net, rect, prio=0, clr=0.25):
        x, y, w, h = rect
        z = pcbnew.ZONE(self.b)
        z.SetLayer(layer)
        z.SetNetCode(self.net(net).GetNetCode())
        ol = z.Outline()
        ol.NewOutline()
        for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h)):
            ol.Append(self.P(px, py))
        z.SetAssignedPriority(prio)
        z.SetMinThickness(FromMM(0.2))
        z.SetLocalClearance(FromMM(clr))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetThermalReliefGap(FromMM(0.25))
        z.SetThermalReliefSpokeWidth(FromMM(0.3))
        z.SetZoneName(f'{net} {layer}')
        self.b.Add(z)
        return z

    def planes(self):
        inset = 0.5
        full = (inset, inset, W - 2 * inset, H - 2 * inset)
        self.zone(pcbnew.In1_Cu, 'GND', full)
        self.zone(pcbnew.In4_Cu, 'GND', full)
        self.zone(pcbnew.In3_Cu, '+3V3', full, 0)
        for net, rect, prio in PWR_ISLANDS:
            self.zone(pcbnew.In3_Cu, net, rect, prio)

    def rules(self):
        ds = self.b.GetDesignSettings()
        ds.m_TrackMinWidth = FromMM(0.1)
        ds.m_MinClearance = FromMM(0.1)
        ds.m_ViasMinSize = FromMM(0.4)
        ds.m_ViasMinAnnulus = FromMM(0.1)
        ds.m_MinThroughDrill = FromMM(0.2)
        ds.m_HoleClearance = FromMM(0.2)
        ds.m_CopperEdgeClearance = FromMM(0.3)
        ds.m_SolderMaskExpansion = 0
        ds.m_SolderMaskMinWidth = 0
        ds.m_SolderMaskToCopperClearance = 0
        ds.SetBoardThickness(FromMM(sum(t for _, _, t in STACK)))
        nc = ds.m_NetSettings.GetDefaultNetclass()
        nc.SetTrackWidth(FromMM(0.127))
        nc.SetClearance(FromMM(0.127))
        nc.SetViaDiameter(FromMM(0.5))
        nc.SetViaDrill(FromMM(0.3))

    def save(self):
        os.makedirs(os.path.join(OUT, 'renders'), exist_ok=True)
        pcb = os.path.join(OUT, PROJ + '.kicad_pcb')
        self.b.BuildConnectivity()
        pcbnew.SaveBoard(pcb, self.b)
        txt = open(pcb, encoding='utf-8').read()
        assert '(stackup' not in txt and '\t(setup\n' in txt
        open(pcb, 'w', encoding='utf-8', newline='\n').write(txt.replace('\t(setup\n', '\t(setup\n' + stackup_sexpr(), 1))
        return pcb


def stackup_sexpr():
    rows = ['\t\t(stackup', '\t\t\t(layer "F.SilkS" (type "Top Silk Screen"))', '\t\t\t(layer "F.Paste" (type "Top Solder Paste"))']
    for name, typ, t in STACK:
        extra = ' (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02)' if name.startswith('dielectric') else ''
        rows.append(f'\t\t\t(layer "{name}" (type "{typ}") (thickness {t}){extra})')
    rows += ['\t\t\t(layer "B.Paste" (type "Bottom Solder Paste"))', '\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen"))',
             '\t\t\t(copper_finish "ENIG")', '\t\t\t(dielectric_constraints no)', '\t\t)']
    return '\n'.join(rows) + '\n'


def outputs(pcb, parity=True, render=True, drc=False):
    """Renders (always); DRC with parity and the zone fill only with --drc: the board is a layout study, the renders
    are what gets looked at."""
    out = os.path.dirname(pcb)
    rep = os.path.join(out, 'renders', 'drc.json')
    d = None
    if drc:
        t0 = time.time()
        args = [KICAD_CLI, 'pcb', 'drc', '--severity-all', '--refill-zones', '--save-board', '--format', 'json', '-o', rep, pcb]
        if parity:
            args.insert(3, '--schematic-parity')
        r = subprocess.run(args, capture_output=True, text=True)
        if not os.path.exists(rep):
            raise RuntimeError(r.stderr[-800:] + r.stdout[-800:])
        d = json.load(open(rep, encoding='utf-8'))
        print(f'DRC in {time.time() - t0:.0f} s')
    elif os.path.exists(rep):
        os.remove(rep)                        # no stale report next to a new board
    if render:
        for side in ('top', 'bottom'):
            subprocess.run([KICAD_CLI, 'pcb', 'render', '--side', side, '--width', '2400', '--height', '2200', '--quality', 'basic',
                            '-o', os.path.join(out, 'renders', side + '.png'), pcb], capture_output=True)
        for side in ('top', 'bottom'):                # 45 degree oblique views, cropped to the board
            png = os.path.join(out, 'renders', side + '-oblique.png')
            subprocess.run([KICAD_CLI, 'pcb', 'render', '--side', side, '--rotate', '-45,0,45', '--perspective', '--zoom', '0.75',
                            '--width', '2400', '--height', '1800', '--quality', 'basic', '-o', png, pcb], capture_output=True)
            crop_black(png)
    return d


def crop_black(png, pad=40):
    """Trims the black margin kicad-cli leaves around a rotated render, keeping `pad` px."""
    from PIL import Image
    im = Image.open(png).convert('RGB')
    box = im.point(lambda v: 255 if v > 12 else 0).convert('L').getbbox()
    if box:
        l, t, r, b = box
        im.crop((max(l - pad, 0), max(t - pad, 0), min(r + pad, im.width), min(b + pad, im.height))).save(png)


def drc_summary(d):
    v = Counter((x['severity'], x['type']) for x in d.get('violations', []))
    unc = len(d.get('unconnected_items', []))
    sch = Counter(x['type'] for x in d.get('schematic_parity', []))
    return v, unc, sch




# ---------------------------------------------------------------- README

def write_readme(design, parts, bd, d):
    """breakouts/lga100-test-harness/README.md from the design, the board and the DRC report."""
    v, unc, sch = drc_summary(d) if d else (Counter(), None, Counter())
    n_err = sum(n for (sev, _), n in v.items() if sev == 'error')
    n_warn = sum(n for (sev, _), n in v.items() if sev == 'warning')
    drc_line = (f'kicad-cli DRC with every check on: {n_err} errors, {n_warn} warnings, {unc} unconnected items; schematic '
                f'parity: {dict(sch) if sch else "clean"}.') if d else ('DRC is not run by default (a layout study: the renders '
                                                                          'are the deliverable; `--drc` runs it with schematic parity and fills the zones).')
    rs = getattr(bd, 'route_stats', {})
    inst_of = defaultdict(list)
    for i in design.instances:
        inst_of[i.tpl.name].append(i)
    by_tpl = {k: len(v) for k, v in inst_of.items()}
    real = [p for p in parts if not p['ref'].startswith('#')]
    n_nets = len({n for p in real for n in p['nets'].values() if n})
    budget = design.templates['fpga'].budget
    routed = bool(rs)
    status = ('the pin cells, the socket escape and its routing to the cells, and the BGA fan-outs are routed; everything '
              'else is ratsnest.' if routed else
              'no copper is routed (placement study: every part sits in its functional block next to the parts it works '
              'with, the nets are the ratsnest).')
    lines = [f'# {PROJ}', '',
             'The LGA-100 COB test harness of [docs/test_harness.html](../../docs/test_harness.html), drawn: a 6-layer, '
             f'{W:.0f} x {H:.0f} mm board with the COB in a clamshell socket at the centre of a ring of {by_tpl["cell"] + by_tpl["fastcell"]} '
             f'pin cells and {by_tpl["supcell"]} supply-land cells, eight programmable rails, {by_tpl["pmu"]} AD5522 PMUs (one '
             'channel per land, variant B1), a Lattice ECP5-5G in caBGA554 with 512 MB of DDR3, an FT601 (USB 3.0 FIFO) '
             'and an FT2232H (JTAG + UART). Generated, schematic and board, by `tools/lga/harness_*.py`.', '',
             f'Status (2026-10-24): **placement**. {len(real)} footprints placed and netted from the schematic '
             f'({len(real)} parts on {len(design.instances)} sheets, {n_nets} nets); ' + status + ' '
             + drc_line + ' Nothing is ordered; the socket is a placeholder.', '',
             '## Floor plan (2026-10-24)', '',
             'Reference designators are hidden on the silkscreen; each functional block has a silkscreen box and label '
             'instead (front, and on the back where a block has parts there). Board coordinates in mm, origin top-left.', '',
             '| block | where | what is grouped there |', '|---|---|---|',
             f'| DUT | socket centre ({hdn.SC[0]:.0f}, {hdn.SC[1]:.1f}) | the COB lands, the 32 mm clamshell placeholder, the NTC on the back |',
             '| pin cells | ring round the socket, radially 17.8 to 29.8 mm, 9 on the front + 8 on the back per side | '
             'TVS, TMUX1119, 1 k sense, 74LVC1T45, bypass link, caps: one 3.2 x 12 mm strip per pin |',
             '| supply cells | middle of each side, radially 30.5 to 44.9 mm, two per side | SMA TVS, relay, TMUX1119, '
             'discharge FET with its resistors |',
             '| fast cells | the four corners of the ring, one on each face | ADGM1004 MEMS, its caps, 49.9 R, U.FL, '
             'then the pin cell beside it |',
             '| expanders | the eight gaps between a side\'s supply cells and its corner fast cells, two per gap stacked '
             'radially | the 15 MCP23S17 with a 100 n each: 1 to 10 follow the pin order round the ring (SEL / DIR), '
             '11 (supply cells), 12 / 13 (MEMS), 14 / 15 (PMU SYNC, resets, relay inputs) in the outer positions |',
             '| control bands | the free band above the top supply cells and below the bottom ones | top: the two DAC80508 '
             '(rail set points, trip limits) with their caps, the ADS1115 monitor with its dividers and the I2C pull-ups; '
             'bottom: the REF5050 for the PMUs; right band: the open-drain pull-ups |',
             '| drivers | left edge beside the left supply cells | ULN2803 relay driver with its 8 x 1 k, heater FET, '
             'gate resistors, catch diode and 12 V header |',
             '| rails | top edge, x 8 to 108, eight 12 x 14 mm blocks | per rail: LT3080 + INA226 on the front; set '
             'resistor and cap, input / output caps, the 0.2 R shunt, its 10 u and the INA301 on the back under them |',
             '| power | top-right corner, 78 x 26 mm, current flowing left to right | barrel jack on the top edge, fuse, '
             'TVS, bulk; the +7 V buck (controller, catch diode, inductor, 2 x 22 u, small parts in a column before '
             'it); the -10 V inverting buck the same way; the +12V_A ferrite + bulk at the end; the five TPS62130 '
             'bucks in a second row, each chip + inductor + caps + divider in a 13 mm group |',
             '| FPGA | BGA centre (150, 59), 20 mm channel to the ring for the cell lines | 38 x 100 n on the back on the '
             '1.6 mm lines between the via rows (core in the middle, I/O round it, SERDES rails at the bottom-left, '
             '1V5 at the right for bank 3), eight 10 u at the back\'s edges; SPI flash, straps, JTAG, PROGRAMN below '
             'the BGA (sysCONFIG side), the LVDS reference oscillator at the SERDES corner, the 100 MHz oscillator, '
             'two buttons and four LEDs above, Pmod A / B on the right edge |',
             '| DDR3 | right of the FPGA, chip centre (177, 71.5) | 8 x 100 n on the back under the chip, 10 u and VREF '
             'caps above, 23 fly-by terminations + CK termination in two columns beyond the chip, ZQ, ODT jumper, the '
             'TPS51200 VTT regulator with its divider and caps below |',
             '| USB | right edge below the DDR3, y 91 to 122 | FT2232H with crystal, 1.8 V caps, EEPROM at its left, PHY / '
             'PLL filters above, 3V3 caps and the USB-C (with CC resistors, VBUS cap) at its right; FT601 below with '
             'crystal and RREF at its left, regulator and 3V3 caps at its right, mode jumpers, the AC-coupled TX pair and '
             'VBUS cap at the USB 3.0 micro-B |',
             '| PMU strip | two rows along the bottom, 17.8 x 18.5 mm per chip | the AD5522 on the front; on the back '
             'under it the compensation caps beside their channel pins, supply caps at the AVDD / AVSS corners, the '
             'TMUX1108 at the MEASOUT end, the ADS8866 with its RC and reference cap |',
             '| clocks | bottom edge under the strip | four edge SMAs (barrel over the edge) with each one\'s termination, '
             'coupling and TVS in the row above; the Si5351 synth with its crystal in the free slot at the strip\'s end |',
             '',
             '## What changed against the plan page', '',
             '- **Variant B1** (one AD5522 channel per land, 21 chips in two rows along the bottom) and no muxed unit.',
             '- **The level shifter is always in the cell** and every FPGA cell bank runs at 3.3 V. The direct build '
             'needed one FPGA bank per quadrant, and once four banks track the quadrant rails the caBGA554 has no '
             'bank left for DDR3 (1.5 V), the FT601 and the control lines. A 0 ohm link footprint (R2, DNP) still '
             'bypasses the shifter for a 3.3 V die. The four tracking rails are gone; the shifter die side takes the '
             'quadrant VDD_IO rail before its shunt (V_IO_q_REG).',
             '- **FT2232H = JTAG (channel A) + UART (channel B) only**; the FT601 carries the capture data, so the '
             'FIFO / JTAG mode switch of the plan page disappears and 15 FPGA pins are freed.',
             '- **SEL and DIR from 3.3 V expanders** (15 MCP23S17 on two chip selects). The 74LVC1T45 has the FPGA on '
             'its A side, so DIR is referenced to 3.3 V whatever the die rail.',
             '- **ADGM1004 MEMS SP4T** on the eight fast pins (throws: pin cell, SERDES lane through 100 nF, a U.FL tap, '
             '49.9 ohm). Two fast cells per corner of the cell block: one on the front, its mirror image on the back.',
             '- **DDR3 4 Gbit** (MT41K256M16, 512 MB) entirely in bank 3; ODT is tied by a solder jumper and RESET# '
             'comes from an expander so the 47 signals plus VREF fit the bank.',
             '- Thermistor under the socket (ADS1115 reads it, with +12 V, +7 V and -10 V monitors), a 12 V heater FET '
             'and header; reference clock in, clock out, trigger in / out on edge SMAs; Si5351 clock synthesizer; '
             '100 MHz and 156.25 MHz LVDS oscillators.',
             '- 200 x 180 mm (the PMU strip wants the height), 6 layers: F.Cu, GND, SIG3, PWR4, GND, B.Cu.', '',
             '## FPGA I/O', '',
             '| pins | what |', '|---|---|']
    lines += [f'| {n} | {what} |' for what, n in budget]
    lines += ['', 'Ball assignment from `harness_design.ecp5_assign` (Lattice\'s pinout CSV in reference/lattice/): cells on banks '
              '7 and 6 (the left side, facing the socket), DDR3 on bank 3, FT601 on banks 1 and 0, control on 0 / 2 / 4 / 8, '
              'the SERDES lanes on dual 0 (channels 0 and 1), REFCLK_D0 from the LVDS oscillator, master SPI flash on bank 8.', '',
              '## Sheets', '', '| sheet | file | instances | parts each | what |', '|---|---|---|---|---|']
    for name, t in design.templates.items():
        n = len([p for p in t.parts if not p.ref.startswith('#')])
        lines.append(f'| {name} | `{name}.kicad_sch` | {len(inst_of[name])} | {n} | {t.title} |')
    lines += ['', 'References: cells U/C/R/D 1000 + 10 x die pin (U1051 = cell of pin 5, part 1), supply cells the same with their '
              'pin, rails 3000 + 10 i, PMUs 4000 + 40 j, single sheets from 100. Every port of a repeated sheet is wired to a '
              'global label of the net name on the root sheet; the board takes its nets from kicad-cli\'s netlist export of '
              'the schematic, so parity holds by construction.', '',
              '## Copper', '']
    if routed:
        for tpl in ('cell', 'supcell', 'fastcell'):
            if tpl in rs:
                lines.append(f'- `{tpl}` template: {rs[tpl][0]} copper items on a 0.25 mm grid, replicated into {len(inst_of[tpl])} '
                             f'instances; unrouted {rs[tpl][1] or "none"}.')
        if 'socket' in rs:
            lines.append(f'- socket escape (breakout_plan.escape_geometry) and the escape ends to the cell entry pads on F.Cu / SIG3 / '
                         f'B.Cu with castellated.py\'s router; unrouted {rs["socket"] or "none"}.')
        fan = [f'{k}: {n}' for k, n in rs.items() if k.startswith('U') and isinstance(n, int)]
        if fan:
            lines.append('- BGA dog-bone fan-outs (0.4 / 0.2 mm vias on the outward diagonal): ' + ', '.join(fan) + '.')
    else:
        lines.append('- No tracks or vias: the 2026-10-22 rough-in copper was dropped with the re-placement of 2026-10-24. '
                     '`--route` runs harness_route again (cell templates, socket escape, BGA fan-outs); it was written '
                     'for the old floor plan and is not re-checked against this one.')
    lines += ['- Planes: GND on L2 and L5, +3V3 on L4 with +1V2 (FPGA), +1V5 (DDR3) and +12V_A (PMU strip) islands.', '',
              'Routing order for the next pass: cells to the FPGA (76 lines plus 8 SERDES lanes) across the channel, '
              'force / sense to the PMU strip (168 lines), DDR3 (length-matched), FT601, USB, the rails to the supply '
              'cells, +5V5 / +3V3 / VIO to the cells, the control buses, and the pours on the outer layers.', '',
              '## Verify before an order', '',
              '- ADGM1004 pins ' + ', '.join(str(p) for p in hd.ADGM1004_VERIFY) + ' (GND by symmetry) and the LFCSP outline / '
              'exposed pads of `Harness.pretty`; the VCP capacitor value.',
              '- G6K-2F-Y contact numbering (which of pads 2 / 4 and 7 / 5 is NO).',
              '- FT601: whether VD10 is an internal regulator output, RREF value, GPIO0 / GPIO1 mode straps.',
              '- AD5522: CCOMP / CFF capacitor return (drawn to FOH / MEASVH), the MEASOUT gain and offset DAC setting that '
              'puts MEASOUT into the 0 to 5 V ADC window, the single REF5050 driving 21 VREF inputs and 21 ADC references '
              '(a buffer per strip segment may be needed).',
              '- ECP5-5G: CFG[2:0] strap for master SPI, VCCIO8 at 3.3 V with the W25Q128, the unused SERDES dual and REFCLK_D1 left open.',
              '- DDR3: VREF from the TPS51200 REFOUT, the 39 ohm terminations, CK termination, ODT jumper default.',
              '- INA226 addresses (A0 / A1 to GND / +3V3 / SDA / SCL per rail), the +7 V and -10 V TPS54560 values.',
              '- The socket: a real part number and its screw pattern (the footprint is a 32 mm placeholder).', '',
              '## Regenerate', '',
              '    "C:/Program Files/KiCad/10.0/bin/python.exe" tools/lga/harness_board.py   # libraries, schematic, board, renders (~3 min)',
              '    python tools/lga/harness_design.py                                          # the model and its statistics only', '',
              'Flags: `--route` (the generator\'s own copper, ~10 min), `--no-out` (no renders), `--no-render`, `--drc` '
              '(kicad-cli DRC with schematic parity, fills the zones), `--readme` (README only). Overwrites everything '
              'here, `lib/` included.', '',
              '## Files', '',
              f'- `{PROJ}.kicad_pro`, `{PROJ}.kicad_sch` (root) + one `.kicad_sch` per sheet, `{PROJ}.kicad_pcb`, `sym-lib-table`, `fp-lib-table`.',
              '- `lib/Harness.kicad_sym`, `lib/Harness.pretty/`: the ECP5 caBGA554 symbol (13 units) and footprint, AD5522, TMUX1119, '
              'DAC80508, INA226, INA301, ADS8866, ADGM1004 (+ LFCSP-24), an LVDS oscillator, the socket placeholder.',
              '- `renders/top.png`, `renders/bottom.png`, `renders/top-oblique.png`, `renders/bottom-oblique.png` '
              '(45 degree views), `renders/drc.json`, `renders/erc.json`, `renders/netlist.net`.']
    open(os.path.join(OUT, 'README.md'), 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')


def build(argv):
    hl.write_libs(check=False)
    design = hdn.build()
    parts = design.expand()
    root = hs.write_all(design, parts)
    nets, _ = hs.netlist(root)
    seen, bad = hs.compare(parts, nets)
    assert not bad, bad[:5]
    counts, _ = hs.erc(root)
    print(f'schematic: {seen} pins match the netlist; ERC {counts}')
    bd = Board()
    bd.netlist = nets
    bd.rules()
    bd.outline()
    bd.place_all(design, parts)
    print('placed', len(bd.fps), 'footprints', flush=True)
    bd.board_only(hl.FP_LIB, hd.SOCKET['fp'], 'X1', hdn.SC[0], hdn.SC[1], value='clamshell socket (no part yet)')
    for i, (x, y) in enumerate(HOLES):
        bd.board_only('MountingHole', 'MountingHole_3.2mm_M3', f'H{i + 1}', x, y, value='M3')
    bd.planes()
    bd.text(f'{PROJ}  LGA-100 COB test harness  rev A  {hs.DATE}', 66, H - 2.0, h=1.2)
    bd.text('wafer.space', 17, H - 2.0, h=1.2)
    bd.block_silk(design)
    if '--route' in argv:
        import harness_route as hr
        hr.route_all(bd, design, parts)
    pcb = bd.save()
    by_inst = Counter(i for i, _ in bd.overflow)
    print(f'{len(bd.fps)} footprints, {len(bd.nets)} nets, overflow {len(bd.overflow)} {dict(by_inst)}')
    if '--no-out' in argv:
        return bd, None
    d = outputs(pcb, render='--no-render' not in argv, drc='--drc' in argv)
    if d:
        v, unc, sch = drc_summary(d)
        print('DRC', dict(v), 'unconnected', unc, 'parity', dict(sch))
    write_readme(design, parts, bd, d)
    return bd, d


if __name__ == '__main__':
    if '--readme' in sys.argv:                 # README from the last DRC report, no board
        dsg = hdn.build()
        prt = dsg.expand()
        bdx = Board()
        rep = os.path.join(OUT, 'renders', 'drc.json')
        write_readme(dsg, prt, bdx, json.load(open(rep, encoding='utf-8')) if os.path.exists(rep) else None)
    else:
        build(sys.argv[1:])
