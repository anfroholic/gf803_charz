"""The test harness design as data: sheet templates (parts, pins, nets, ports), their instances, the board floor
plan.  harness_sch.py draws it as a hierarchical schematic, harness_board.py places it on the PCB; both read the
same expansion, so the board matches the schematic by construction (and kicad-cli checks the parity).

    python tools/lga/harness_design.py      # builds and prints the statistics; no files

Conventions
  * A template is a sheet: parts with pins mapped to net specs.  A spec '=NAME' is a global net (global label),
    '^NAME' a port of the template (hierarchical label, mapped per instance), 'name' a sheet-local net (local label,
    net '/<instance>/name' on the board), None a no-connect.  Pins are addressed by their symbol pin NAME, so a
    name shared by several pins (GND, AVDD) maps them all; every pin of a part must be covered (strict).
  * Repeated templates (cell, fastcell, supcell, rail, pmu) have ports; single templates use global labels only.
  * Instances carry a board frame (ox, oy, orot: the template's local x right / y down turned clockwise by orot on
    the screen).  Every part has local coordinates (the lay_* functions: parts grouped round the chip they serve);
    the board script only packs a part that has none, and build() asserts there is none.
  * References are global: <prefix><number>, numbered per instance from a base (cells 1000 + 10 k, rails 3000 +
    10 i, PMUs 4000 + 40 j, single sheets from 100).

The architecture is docs/test_harness.html with the changes decided while drawing (README of the board):
  * variant B1: one AD5522 channel per land, 21 chips, no muxed PMU;
  * the level shifter is always in the pin cell (the FPGA banks run at 3.3 V): the direct build would need one FPGA
    bank per quadrant, and the caBGA554 has no banks left for DDR3, the FT601 and the control lines once four banks
    track the quadrant rails; a 0 ohm link footprint still bypasses the shifter for a 3.3 V die;
  * FT2232H = JTAG + UART only, the FT601 carries the data; SEL and DIR lines from 3.3 V expanders (the LVC1T45's DIR
    is referenced to VCCA, which is the FPGA side here);
  * ADGM1004 MEMS SP4T on the eight fast pins (throws: pin cell, SERDES lane, SMA, 50 ohm);
  * thermistor under the socket, heater FET and header; reference clock in, clock out, trigger in / out SMAs.
"""
import math
import os
import sys
from collections import Counter, OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness_data as hd  # noqa: E402
import harness_lib as hl  # noqa: E402
import pinout100 as P  # noqa: E402
from harness_lib import SYM_LIB, FP_LIB  # noqa: E402

PROJ = hl.PROJ
BOARD_W, BOARD_H = 200.0, 180.0
SC = (66.0, 69.5)                # socket (COB) centre
CELL_PITCH = 3.6                 # pin cells side by side along each side of the socket, 9 on the front + 8 on the back
CELL_R0 = 17.8                   # inner end of a pin cell (the socket body is 32 mm: +-16, keep-out 1 mm)
CELL_LEN = 12.3
FAST_R0 = 32.0                   # fast cells beyond the block corners
SUP_R0 = 32.0                    # supply cells in the middle of each side, beyond the strips
# The cell ring, radially from the socket centre: strips 17.8 .. 29.8 (|along| <= 16.2), supply cells 30.5 .. 44.9
# (|along| <= 18.8), fast cells at the corners 35.7 .. 48.1 (|along| 34.8 .. 49.7).  The expanders sit in the eight gaps
# between a side's supply cells and its corner fast cells (|along| 18.8 .. 34.8): two per gap, stacked radially.
SLOT_U = 26.8                    # gap centre line along the side (chip 21.4 .. 32.2, its cap at 33.0)
SLOT_V = (37.5, 47.5)            # the two expanders of a gap, radial centres (SSOP-28 is 9.45 mm radially): the
RING_R = 52.4                    # inner one starts beyond 32.2 so the two gaps of a corner do not meet; ring edge
FAST_U = 42.0                    # centre of a fast cell along the side (the cell spans 35 .. 49, radially 35.7 .. 48.1)
# the two bands left over at the middle of each side (|along| <= 18.8, radially 44.9 .. 52.4) hold the small control
# groups: DACs + monitor ADC at the top, the PMU reference at the bottom, pull-ups on the right
RAILS = [f'{k}_{qd}' for k in ('CORE', 'IO') for qd in ('TL', 'TR', 'BL', 'BR')]
RAIL_NET = {r: 'VDD_' + r for r in RAILS}
assert set(RAIL_NET.values()) == set(P.SUP_NET.values())
SERDES = {5: ('HDRXP0_D0CH0', 'AF6'), 6: ('HDRXN0_D0CH0', 'AF7'), 13: ('HDTXP0_D0CH0', 'AD7'), 14: ('HDTXN0_D0CH0', 'AD8'),
          55: ('HDRXP0_D0CH1', 'AF9'), 56: ('HDRXN0_D0CH1', 'AF10'), 63: ('HDTXP0_D0CH1', 'AD10'), 64: ('HDTXN0_D0CH1', 'AD11')}
FAST = sorted(SERDES)
LIB = dict(R='Device:R_Small', C='Device:C_Small', L='Device:L_Small', D='Device:D_Schottky', TVS='Device:D_TVS',
           LED='Device:LED_Small', FB='Device:FerriteBead_Small', F='Device:Fuse_Small', NTC='Device:Thermistor_NTC',
           SW='Switch:SW_Push', TP='Connector:TestPoint', J2='Connector_Generic:Conn_01x02', J4='Connector_Generic:Conn_01x04',
           SMA='Connector:Conn_Coaxial', JP3='Jumper:SolderJumper_3_Open', CPOL='Device:C_Polarized_Small')
FP = dict(R='Resistor_SMD:R_0402_1005Metric', R0603='Resistor_SMD:R_0603_1608Metric', R1206='Resistor_SMD:R_1206_3216Metric',
          C='Capacitor_SMD:C_0402_1005Metric', C0603='Capacitor_SMD:C_0603_1608Metric', C0805='Capacitor_SMD:C_0805_2012Metric',
          C1206='Capacitor_SMD:C_1206_3216Metric', CPOL='Capacitor_SMD:CP_Elec_6.3x7.7', D0402='Diode_SMD:D_0402_1005Metric',
          SMA_D='Diode_SMD:D_SMA', SOD123='Diode_SMD:D_SOD-123', LED='LED_SMD:LED_0603_1608Metric', L='Inductor_SMD:L_1210_3225Metric',
          LBIG='Inductor_SMD:L_Bourns_SRN6045TA', FB='Inductor_SMD:L_0603_1608Metric', FUSE='Fuse:Fuse_1206_3216Metric',
          SW='Button_Switch_SMD:SW_SPST_PTS645Sx43SMTR92', TP='TestPoint:TestPoint_Pad_1.5x1.5mm',
          J2='Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical', J4='Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical',
          SMA_V='Connector_Coaxial:SMA_Amphenol_132134_Vertical', SMA_E='Connector_Coaxial:SMA_Amphenol_132289_EdgeMount',
          JP3='Jumper:SolderJumper-3_P1.3mm_Open_RoundedPad1.0x1.5mm', SC70='Package_TO_SOT_SMD:SOT-363_SC-70-6',
          SOT23='Package_TO_SOT_SMD:SOT-23', XTAL='Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm',
          HOLE='MountingHole:MountingHole_3.2mm_M3')


# ---------------------------------------------------------------- model

class Part:
    """One part of a template.  pins: pin name -> spec (see the module docstring); nc: names left open.
    (x, y, rot) local placement, None = packed by the board script; side 'F' / 'B'."""
    __slots__ = ('ref', 'value', 'sym', 'fp', 'pins', 'nc', 'x', 'y', 'rot', 'side', 'dnp', 'nets')

    def __init__(self, ref, value, sym, fp, pins, nc=(), x=None, y=None, rot=0, side='F', dnp=False):
        self.ref, self.value, self.sym, self.fp = ref, value, sym, fp
        self.pins, self.nc = pins, tuple(nc)
        self.x, self.y, self.rot, self.side, self.dnp = x, y, rot, side, dnp
        self.nets = None               # pin number -> spec, resolved by Template.check()


class Template:
    def __init__(self, name, title, repeated=False, ports=(), pack=None):
        self.name, self.title, self.repeated = name, title, repeated
        self.ports = list(ports)            # (name, direction)
        self.parts = []
        self.pack = pack                    # (x, y, w, h) local rectangle for the packed parts
        self.notes = []

    def add(self, *a, **k):
        p = Part(*a, **k)
        self.parts.append(p)
        return p

    def part(self, ref):
        return next(p for p in self.parts if p.ref == ref)

    def at(self, ref, x, y, rot=0):
        """Place one part (local frame, mm; the part keeps its side)."""
        p = self.part(ref)
        p.x, p.y, p.rot = x, y, rot
        return p

    def col(self, refs, x, y0, pitch=1.2, rot=0):
        """Parts stacked down a column (0402s at 1.2 mm: 0.97 mm courtyard plus a gap)."""
        for i, r in enumerate(refs):
            self.at(r, x, y0 + i * pitch, rot)

    def row(self, refs, x0, y, pitch=2.2, rot=0):
        """Parts side by side along a row (0402s at 2.2 mm: 1.87 mm courtyard plus a gap)."""
        for i, r in enumerate(refs):
            self.at(r, x0 + i * pitch, y, rot)

    def unplaced(self):
        return [p.ref for p in self.parts if p.x is None and not p.ref.startswith('#')]

    def check(self):
        """Resolve pin names to numbers against the symbols; every pin must be covered."""
        refs = Counter(p.ref for p in self.parts)
        dup = [r for r, n in refs.items() if n > 1]
        assert not dup, (self.name, dup)
        ports = {n for n, _ in self.ports}
        for p in self.parts:
            pins = hl.symbol_pins(p.sym)
            by_name = {}
            for pin in pins:
                by_name.setdefault(pin['name'], []).append(pin['num'])
            if p.pins == {'__fixed__': None}:              # nets given by pin number
                missing = [pin['num'] for pin in pins if pin['num'] not in p.nets]
                assert not missing, (self.name, p.ref, p.sym, missing)
                for spec in p.nets.values():
                    if isinstance(spec, str) and spec.startswith('^'):
                        assert spec[1:] in ports, (self.name, p.ref, spec)
                continue
            nets = {}
            for name, spec in p.pins.items():
                nums = by_name.get(name) or [pin['num'] for pin in pins if pin['num'] == name]
                assert nums, (self.name, p.ref, p.sym, name, sorted(by_name))
                for n in nums:
                    nets[n] = spec
                if isinstance(spec, str) and spec.startswith('^'):
                    assert spec[1:] in ports, (self.name, p.ref, spec)
            for name in p.nc:
                for n in by_name.get(name) or [pin['num'] for pin in pins if pin['num'] == name]:
                    nets[n] = None
            missing = [pin['name'] for pin in pins if pin['num'] not in nets]
            assert not missing, (self.name, p.ref, p.sym, missing)
            p.nets = nets


class Instance:
    def __init__(self, tpl, name, ports=None, frame=(0.0, 0.0, 0), block=None, base=None, label='', side='F'):
        self.tpl, self.name, self.ports = tpl, name, dict(ports or {})
        self.frame, self.block, self.base, self.label, self.side = frame, block, base, label, side
        assert set(self.ports) == {n for n, _ in tpl.ports}, (name, set(self.ports) ^ {n for n, _ in tpl.ports})


class Design:
    def __init__(self):
        self.templates = OrderedDict()
        self.instances = []
        self.globals = set()

    def tpl(self, name, *a, **k):
        t = Template(name, *a, **k)
        self.templates[name] = t
        return t

    def inst(self, *a, **k):
        i = Instance(*a, **k)
        self.instances.append(i)
        return i

    # ---- expansion
    def resolve(self, inst, spec):
        if spec is None:
            return None
        if spec.startswith('='):
            self.globals.add(spec[1:])
            return spec[1:]
        if spec.startswith('^'):
            net = inst.ports[spec[1:]]
            self.globals.add(net)
            return net
        return f'/{inst.name}/{spec}'

    def expand(self):
        """Every placed part: dict(ref, value, sym, fp, nets {pin number: net name}, x, y, rot, side, inst, tpl,
        local_ref, dnp).  Board coordinates from the instance frame; packed parts keep x = None."""
        for t in self.templates.values():
            t.check()
        out = []
        counters = Counter()
        for inst in self.instances:
            t = inst.tpl
            ox, oy, orot = inst.frame
            for p in t.parts:
                prefix = ('#' if p.ref.startswith('#') else '') + ''.join(ch for ch in p.ref if ch.isalpha())
                local_n = int(''.join(ch for ch in p.ref if ch.isdigit()) or 0)
                if inst.base is not None:
                    num = inst.base + local_n
                else:
                    counters[prefix] += 1
                    num = 100 + counters[prefix]
                nets = {n: self.resolve(inst, s) for n, s in p.nets.items()}
                side = p.side if inst.side == 'F' else ('B' if p.side == 'F' else 'F')
                if p.x is None:
                    x = y = None
                    rot = p.rot
                else:
                    lx = -p.x if inst.side == 'B' else p.x       # a bottom instance is the template's mirror image
                    x, y = turn(lx, p.y, orot)
                    x, y, rot = ox + x, oy + y, (p.rot - orot) % 360
                out.append(dict(ref=f'{prefix}{num}', value=p.value, sym=p.sym, fp=p.fp, nets=nets, x=x, y=y, rot=rot,
                                side=side, inst=inst.name, tpl=t.name, local_ref=p.ref, dnp=p.dnp))
        refs = Counter(p['ref'] for p in out)
        dup = [r for r, n in refs.items() if n > 1]
        assert not dup, dup[:10]
        return out


def turn(x, y, rot):
    """(x, y) turned clockwise on the screen (y down) by rot deg, a multiple of 90."""
    for _ in range((rot // 90) % 4):
        x, y = -y, x
    return x, y


# ---------------------------------------------------------------- helpers for the templates

def _two(t, ref, value, sym, fp, a, b, **k):
    pins = hl.symbol_pins(sym)
    names = [p['name'] for p in pins]
    assert len(names) == 2, (sym, names)
    return t.add(ref, value, sym, fp, {names[0]: a, names[1]: b} if names[0] != names[1] else None, **k) \
        if names[0] != names[1] else _two_same(t, ref, value, sym, fp, a, b, pins, **k)


def _two_same(t, ref, value, sym, fp, a, b, pins, **k):
    p = t.add(ref, value, sym, fp, {}, **k)
    p.nets = {pins[0]['num']: a, pins[1]['num']: b}
    p.pins = {'__fixed__': None}
    return p


def C(t, ref, value, a, b, fp=FP['C'], **k):
    return _two(t, ref, value, LIB['C'], fp, a, b, **k)


def LED(t, ref, value, k_, a, **kw):
    return t.add(ref, value, LIB['LED'], FP['LED'], {'K': k_, 'A': a}, **kw)


def TVS(t, ref, value, a, b, fp=FP['D0402'], **k):
    return t.add(ref, value, LIB['TVS'], fp, {'A1': a, 'A2': b}, **k)


def SCHOTTKY(t, ref, value, k_, a, fp=FP['SMA_D'], **kw):
    return t.add(ref, value, LIB['D'], fp, {'K': k_, 'A': a}, **kw)


def FB(t, ref, value, a, b, **k):
    return _two(t, ref, value, LIB['FB'], FP['FB'], a, b, **k)


def TP(t, ref, net, **k):
    return t.add(ref, 'TP', LIB['TP'], FP['TP'], {'1': net}, **k)


# ---------------------------------------------------------------- templates

def cell_parts(t, pin, mems=False):
    """The pin cell on net spec `pin` (the land, or the MEMS slow throw): TVS, TMUX1119, sense resistor, shifter,
    bypass link, caps.  Local frame: x across the 3.2 mm cell, y outward from the socket."""
    TVS(t, 'D1', 'PESD5V0X1BL 1pF', '=GND', pin, x=-1.3, y=0.7, rot=90)
    t.add('R1', '1k', LIB['R'], FP['R'], {}, x=1.3, y=0.7, rot=90)
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '^SENSE', '2': pin}
    t.add('U1', 'TMUX1119', f'{SYM_LIB}:TMUX1119', FP['SC70'],
          {'SEL': '^SEL', 'VDD': '=+5V5', 'GND': '=GND', 'S1': 'sw', 'D': pin, 'S2': '^FORCE'}, x=0, y=3.2, rot=90)
    C(t, 'C1', '100n', '=+5V5', '=GND', x=-1.3, y=5.8, rot=90)
    t.add('U2', '74LVC1T45', 'Logic_LevelTranslator:SN74LVC1T45DCK', FP['SC70'],
          {'VCCA': '=+3V3', 'GND': '=GND', 'A': '^FPGA', 'B': 'sw', 'DIR': '^DIR', 'VCCB': '^VIO'}, x=0, y=8.4, rot=90)
    t.add('R2', '0R DNP', LIB['R'], FP['R'], {}, x=1.3, y=5.8, rot=90, dnp=True)
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'sw', '2': '^FPGA'}
    C(t, 'C2', '100n', '=+3V3', '=GND', x=-1.3, y=11.0, rot=90)
    C(t, 'C3', '100n', '^VIO', '=GND', x=1.3, y=11.0, rot=90)


def t_cell(d):
    t = d.tpl('cell', 'Pin cell: TVS, TMUX1119 to the PMU, 74LVC1T45 to the FPGA', repeated=True,
              ports=[('PIN', 'bidirectional'), ('FPGA', 'bidirectional'), ('FORCE', 'bidirectional'), ('SENSE', 'output'),
                     ('SEL', 'input'), ('DIR', 'input'), ('VIO', 'input')])
    cell_parts(t, '^PIN')
    return t


def t_fastcell(d):
    t = d.tpl('fastcell', 'Fast pin cell: ADGM1004 SP4T MEMS (pin cell / SERDES lane / SMA / 50 ohm), then the pin cell',
              repeated=True,
              ports=[('PIN', 'bidirectional'), ('FPGA', 'bidirectional'), ('FORCE', 'bidirectional'), ('SENSE', 'output'),
                     ('SEL', 'input'), ('DIR', 'input'), ('VIO', 'input'), ('LANE', 'bidirectional'),
                     ('M1', 'input'), ('M2', 'input'), ('M3', 'input'), ('M4', 'input')])
    t.add('U3', 'ADGM1004', f'{SYM_LIB}:ADGM1004', f'{FP_LIB}:{hd.ADGM1004_PKG["fp"]}',
          {'RFC': '^PIN', 'RF1': 'slow', 'RF2': 'lane_rf', 'RF3': 'sma', 'RF4': 'term', 'IN1/SDI': '^M1', 'IN2/~{CS}': '^M2',
           'IN3/SCLK': '^M3', 'IN4/SDO': '^M4', 'EXTD_EN': '=GND', 'VDD': '=+3V3', 'VCP': 'vcp', 'GND': '=GND',
           'EP1': '=GND', 'EP2': '=GND'}, x=3.0, y=4.0, rot=0)
    C(t, 'C4', '100n', 'lane_rf', '^LANE', x=7.5, y=0.5, rot=0)
    C(t, 'C5', '10n 100V', 'vcp', '=GND', x=1.0, y=0.5, rot=0)
    C(t, 'C6', '100n', '=+3V3', '=GND', x=0.5, y=8.3, rot=0)
    t.add('R5', '49.9R', LIB['R'], FP['R'], {}, x=3.5, y=8.3, rot=0)
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'term', '2': '=GND'}
    t.add('J1', 'U.FL', LIB['SMA'], 'Connector_Coaxial:U.FL_Hirose_U.FL-R-SMT-1_Vertical', {'In': 'sma', 'Ext': '=GND'},
          x=7.0, y=9.6, rot=0)
    # the slow path is a pin cell on the first throw, laid out beside the MEMS
    saved = len(t.parts)
    cell_parts(t, 'slow')
    for p in t.parts[saved:]:
        p.x, p.y = p.x - 3.4, p.y + 0.0
    return t


def t_supcell(d):
    t = d.tpl('supcell', 'Supply land cell: relay from the rail, TMUX1119 to the PMU, discharge FET', repeated=True,
              ports=[('PIN', 'bidirectional'), ('SH', 'input'), ('FORCE', 'bidirectional'), ('SENSE', 'output'),
                     ('SEL', 'input'), ('RLYK', 'input'), ('DIS', 'input')])
    g = hd.G6K
    t.add('K1', 'G6K-2F-Y 5V', 'Relay:G6K-2', 'Relay_SMD:Relay_DPDT_Omron_G6K-2F-Y', {}, x=0, y=7.6, rot=0)
    k = t.parts[-1]
    k.pins = {'__fixed__': None}
    k.nets = {g['coil'][0]: '=+5V5', g['coil'][1]: '^RLYK', g['com'][0]: '^SH', g['com'][1]: '^SH',
              g['no'][0]: '^PIN', g['no'][1]: '^PIN', g['nc'][0]: None, g['nc'][1]: None}
    TVS(t, 'D1', 'SMAJ6.0A', '^PIN', '=GND', fp=FP['SMA_D'], x=0, y=0.3, rot=0)
    t.add('U1', 'TMUX1119', f'{SYM_LIB}:TMUX1119', FP['SC70'],
          {'SEL': '^SEL', 'VDD': '=+5V5', 'GND': '=GND', 'S1': None, 'D': '^PIN', 'S2': '^FORCE'}, x=-6.5, y=1.8, rot=90)
    t.add('R1', '1k', LIB['R'], FP['R'], {}, x=6.5, y=1.0, rot=90)
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '^PIN', '2': '^SENSE'}
    C(t, 'C1', '100n', '=+5V5', '=GND', x=-6.5, y=5.0, rot=90)
    t.add('Q1', 'AO3400A', 'Transistor_FET:AO3400A', FP['SOT23'], {'G': 'gate', 'S': '=GND', 'D': 'dis_r'}, x=7.0, y=4.5, rot=0)
    t.add('R3', '100R 1W', LIB['R'], FP['R1206'], {}, x=7.0, y=9.8, rot=0)
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '^PIN', '2': 'dis_r'}
    t.add('R4', '10k', LIB['R'], FP['R'], {}, x=7.0, y=7.0, rot=0)
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'gate', '2': '=GND'}
    t.add('R5', '100R', LIB['R'], FP['R'], {}, x=8.0, y=1.0, rot=90)
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '^DIS', '2': 'gate'}
    return t


def t_rail(d):
    t = d.tpl('rail', 'Supply rail: LT3080 set by a DAC, 0.2 ohm shunt, INA226 monitor, INA301 trip', repeated=True,
              ports=[('SH', 'output'), ('REG', 'output'), ('SET', 'input'), ('LIM', 'input'), ('RLYIN', 'output'),
                     ('ADDR0', 'input'), ('ADDR1', 'input')])
    t.add('U1', 'LT3080', 'Regulator_Linear:LT3080xMS8E', 'Package_SO:MSOP-8-1EP_3x3mm_P0.65mm_EP1.68x1.88mm',
          {'IN': '=+7V', 'V_{CONTROL}': '=+7V', 'SET': 'set_in', 'OUT': '^REG', 'NC': None})
    t.add('R1', '100R', LIB['R'], FP['R'], {}, side='B')
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '^SET', '2': 'set_in'}
    C(t, 'C1', '10n', 'set_in', '=GND', side='B')
    C(t, 'C2', '10u', '^REG', '=GND', fp=FP['C0805'], side='B')
    C(t, 'C3', '100n', '^REG', '=GND', side='B')
    C(t, 'C4', '10u', '=+7V', '=GND', fp=FP['C0805'], side='B')
    t.add('R2', '0R2 1%', LIB['R'], FP['R1206'], {}, side='B')
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '^REG', '2': '^SH'}
    t.add('U2', 'INA226', f'{SYM_LIB}:INA226', 'Package_SO:MSOP-10_3x3mm_P0.5mm',
          {'IN+': '^REG', 'IN-': '^SH', 'VBUS': '^SH', 'VS': '=+3V3', 'GND': '=GND', 'A0': '^ADDR0', 'A1': '^ADDR1',
           'SDA': '=I2C_SDA', 'SCL': '=I2C_SCL', '~{ALERT}': '=INA_ALERT'})
    C(t, 'C5', '100n', '=+3V3', '=GND', side='B')
    t.add('U3', 'INA301A1', f'{SYM_LIB}:INA301', 'Package_SO:VSSOP-8_3x3mm_P0.65mm',
          {'IN+': '^REG', 'IN-': '^SH', 'VS': '=+3V3', 'GND': '=GND', 'OUT': None, 'LIMIT': '^LIM', 'RESET': '=TRIP_MODE',
           '~{ALERT}': '^RLYIN'}, side='B')
    C(t, 'C6', '100n', '=+3V3', '=GND', side='B')
    C(t, 'C7', '10u', '^SH', '=GND', fp=FP['C0805'], side='B')
    # 12 x 14 mm block: regulator and monitor on the front, the passives and the trip comparator on the back under them
    t.at('U1', 6.0, 3.0)
    t.at('U2', 6.0, 7.5)
    t.at('C4', 2.5, 2.0)                     # input 10u
    t.at('C2', 6.5, 2.0)                     # output 10u
    t.at('C3', 9.8, 2.0)                     # output 100n
    t.row(['R1', 'C1', 'C5', 'C6'], 1.5, 4.6)
    t.at('R2', 3.0, 7.6)                     # the shunt
    t.at('C7', 7.8, 7.6)                     # 10u after the shunt
    t.at('U3', 6.0, 11.3)                    # INA301 trip
    return t


def t_pmu(d):
    t = d.tpl('pmu', 'PMU: AD5522 (4 channels), 8:1 mux, ADS8866 ADC in the chain', repeated=True,
              ports=[('F0', 'output'), ('F1', 'output'), ('F2', 'output'), ('F3', 'output'), ('S0', 'input'), ('S1', 'input'),
                     ('S2', 'input'), ('S3', 'input'), ('SYNC', 'input'), ('DIN', 'input'), ('DOUT', 'output')])
    pins = {'AVDD': '=+12V_A', 'AVSS': '=-10V', 'EP': '=-10V', 'AGND': '=GND', 'DGND': '=GND', 'REFGND': '=GND',
            'DUTGND': '=GND', 'DVCC': '=+3V3', 'VREF': '=VREF5', 'SCLK': '=PMU_SCLK', 'SDI': '=PMU_SDI', 'SDO': '=PMU_SDO',
            'SYNC': '^SYNC', 'LOAD': '=PMU_LOAD', 'BUSY': '=PMU_BUSY', '~{RESET}': '=PMU_RESET', 'SPI/~{LVDS}': '=GND',
            '~{CGALM}': '=PMU_ALARM', '~{TMPALM}': '=PMU_ALARM', 'SYS_FORCE': None, 'SYS_SENSE': None}
    nc = ['CPOL0/SCLK', 'CPOH0/SDI', 'CPOL1/SYNC', 'CPOH1/SDO', 'CPOL2/CPO0', 'CPOH2/CPO1', 'CPOL3/CPO2', 'CPOH3/CPO3']
    for c in range(4):
        pins.update({f'FOH{c}': f'^F{c}', f'MEASVH{c}': f'^S{c}', f'GUARDIN{c}/DUTGND{c}': '=GND', f'CCOMP{c}': f'cc{c}',
                     f'CFF{c}': f'cf{c}', f'MEASOUT{c}': f'mo{c}'})
        nc += [f'GUARD{c}', f'EXTFOH{c}', f'EXTMEASIH{c}', f'EXTMEASIL{c}']
    t.add('U1', 'AD5522', f'{SYM_LIB}:AD5522', f'{FP_LIB}:LQFP-80-1EP_14x14mm_P0.65mm_EP6x6mm', pins, nc=nc, x=0, y=0, rot=0)
    for c in range(4):
        C(t, f'C{10 + c}', hd.AD5522_CAPS['ccomp'], f'cc{c}', f'^F{c}', side='B')
        C(t, f'C{20 + c}', hd.AD5522_CAPS['cff'], f'cf{c}', f'^S{c}', side='B')
    C(t, 'C1', '100n', '=+12V_A', '=GND', side='B')
    C(t, 'C2', '100n', '=+12V_A', '=GND', side='B')
    C(t, 'C3', '100n', '=-10V', '=GND', side='B')
    C(t, 'C4', '100n', '=-10V', '=GND', side='B')
    C(t, 'C5', '100n', '=+3V3', '=GND', side='B')
    C(t, 'C6', '100n', '=VREF5', '=GND', side='B')
    t.add('U2', 'TMUX1108', 'Analog_Switch:TMUX1108PW', 'Package_SO:TSSOP-16_4.4x5mm_P0.65mm',
          {'S1': 'mo0', 'S2': 'mo1', 'S3': 'mo2', 'S4': 'mo3', 'S5': '=GND', 'S6': '=GND', 'S7': '=GND', 'S8': '=GND',
           'D': 'adc', 'A0': '=PMU_MUXA0', 'A1': '=PMU_MUXA1', 'A2': '=PMU_MUXA2', 'EN': '=+3V3', 'VDD': '=+5V5',
           'VSS': '=GND', 'GND': '=GND'}, side='B')
    C(t, 'C7', '100n', '=+5V5', '=GND', side='B')
    t.add('R1', '10R', LIB['R'], FP['R'], {}, side='B')
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'adc', '2': 'ainp'}
    C(t, 'C8', '1n', 'ainp', '=GND', side='B')
    t.add('U3', 'ADS8866', f'{SYM_LIB}:ADS8866', 'Package_SO:MSOP-10_3x3mm_P0.5mm',
          {'AINP': 'ainp', 'AINN': '=GND', 'REF': '=VREF5', 'AVDD': '=+3V3', 'DVDD': '=+3V3', 'GND': '=GND',
           'CONVST': '=PMU_CONVST', 'SCLK': '=PMU_ADC_SCLK', 'DIN': '^DIN', 'DOUT': '^DOUT'}, side='B')
    C(t, 'C9', '10u', '=VREF5', '=GND', fp=FP['C0805'], side='B')
    C(t, 'C30', '100n', '=+3V3', '=GND', side='B')
    # everything else on the back under the chip: compensation caps beside their channel's pins (channel 0 and 2 on
    # the left side of the LQFP, 1 and 3 on the right), supply caps at the AVDD / AVSS corners, the MEASOUT mux at the
    # top (MEASOUT pins 63-66), the ADC and its reference cap below it
    t.col(['C10', 'C20'], -6.5, -4.5)
    t.col(['C12', 'C22'], -6.5, 3.3)
    t.col(['C11', 'C21'], 6.5, -4.5)
    t.col(['C13', 'C23'], 6.5, 3.3)
    t.at('C1', -6.5, -6.0)
    t.at('C4', 6.5, -6.0)
    t.at('C3', -6.5, 6.0)
    t.at('C2', 6.5, 6.0)
    t.at('C6', 2.5, -7.0)                    # VREF5 at pin 72 (top)
    t.at('C5', -4.0, 7.0)                    # DVCC at pin 34 (bottom)
    t.at('C30', 4.0, 7.0)
    t.at('C9', 0.0, 6.5)
    t.at('U2', 0.0, -3.0)
    t.row(['R1', 'C8'], -4.0, 0.6, pitch=2.5)
    t.at('C7', 4.0, 0.6)
    t.at('U3', 0.0, 3.2)
    return t


def ecp5_assign(balls):
    """Net for every ball of the ECP5 (dict ball -> spec).  Returns (nets, notes) and the I/O budget table."""
    io = hd.ecp5_io(balls)
    free = {}
    for b, v in io.items():
        free.setdefault(v['bank'], []).append(b)

    def key(b):
        f = balls[b]['func']
        return (f[1], int(f[2:-1]), f[-1])

    for bank in free:
        free[bank].sort(key=key)
    nets = {}
    budget = []

    def take(bank, net, want=None):
        """One free pin of a bank (a specific ball, or the first), netted."""
        lst = free[bank]
        b = want if want else lst[0]
        assert b in lst, (bank, want, net)
        lst.remove(b)
        nets[b] = net
        return b

    def dual(bank, fn):
        return next(b for b in free[bank] if balls[b]['dual'] == fn)

    def pairs(bank, avoid=()):
        """Free differential pairs (true, comp) of a bank."""
        out = []
        for b in free[bank]:
            d = balls[b]['diff']
            if d.startswith('True_OF_'):
                comp = next((c for c in free[bank] if balls[c]['func'] == d[8:]), None)
                if comp and b not in avoid and comp not in avoid:
                    out.append((b, comp))
        return out

    # 1. die pins: banks 7 then 6 (left side, facing the socket), cells ordered by quadrant TL, TR, BL, BR
    cells = [k for q in ('TL', 'TR', 'BL', 'BR') for k in range(1, 101) if k not in P.GND_PINS and k not in P.SUP_NET
             and P.quadrant(P.LAND[k]) == q]
    assert len(cells) == 76
    n7 = len(free['7'])
    for k in cells[:n7]:
        take('7', f'=FPGA_P{k}')
    for k in cells[n7:]:
        take('6', f'=FPGA_P{k}')
    budget.append(('Die pins, banks 7 + 6 at 3.3 V', 76))
    # 2. DDR3 in bank 3 at 1.5 V: two DQS groups for the byte lanes, VREF1_3, the rest for address / command / clock;
    #    ODT is tied on the board and RESET# comes from an expander, so 47 pins
    vref = dual('3', 'VREF1_3')
    take('3', '=VREF_DDR', vref)
    groups = sorted({balls[b]['dqs'] for b in free['3'] if balls[b]['dqs'].startswith('RDQ') and 'S' not in balls[b]['dqs'][3:]})
    used = 0
    for lane, g in enumerate(groups[:2]):
        num = g[3:]
        dqs = next(b for b in free['3'] if balls[b]['dqs'] == f'RDQS{num}')
        dqsn = next(b for b in free['3'] if balls[b]['dqs'] == f'RDQSN{num}')
        take('3', f'=DDR_DQS{lane}_P', dqs)
        take('3', f'=DDR_DQS{lane}_N', dqsn)
        members = [b for b in free['3'] if balls[b]['dqs'] == g]
        for i in range(8):
            take('3', f'=DDR_DQ{lane * 8 + i}', members[i])
        take('3', f'=DDR_DM{lane}', members[8])
        used += 11
    ck = pairs('3')[0]
    take('3', '=DDR_CK_P', ck[0])
    take('3', '=DDR_CK_N', ck[1])
    for net in [f'=DDR_A{i}' for i in range(15)] + ['=DDR_BA0', '=DDR_BA1', '=DDR_BA2', '=DDR_CKE', '=DDR_CS_N',
                                                       '=DDR_RAS_N', '=DDR_CAS_N', '=DDR_WE_N']:
        take('3', net)
    budget.append(('DDR3 x16, bank 3 at 1.5 V (ODT tied, RESET# on an expander)', 47 + 1))
    # 3. clocks on PCLK pins
    clocks = [('0', 'PCLKT0_0', '=OSC100'), ('0', 'PCLKT0_1', '=CLK_REF_IN'), ('2', 'PCLKT2_0', '=SYNTH_CLK0'),
              ('2', 'PCLKT2_1', '=SYNTH_CLK1'), ('1', 'PCLKT1_0', '=FT_CLK')]
    for bank, fn, net in clocks:
        take(bank, net, dual(bank, fn))
    # 4. FT601: bank 1 then bank 0
    ft = [f'=FT_D{i}' for i in range(32)] + [f'=FT_BE{i}' for i in range(4)] + ['=FT_TXE_N', '=FT_RXF_N', '=FT_SIWU_N',
                                                                                 '=FT_WR_N', '=FT_RD_N', '=FT_OE_N',
                                                                                 '=FT_RESET_N']
    for net in ft:
        take('1' if free['1'] else '0', net)
    budget.append(('FT601 FIFO, bank 1 + bank 0 (CLK on PCLKT1_0)', len(ft) + 1))
    # 5. control at 3.3 V: the rest of bank 0, then 2, 4, 8
    ctrl = ['=SPI_SCK', '=SPI_MOSI', '=SPI_MISO', '=CS_EXPA', '=CS_EXPB', '=CS_DAC1', '=CS_DAC2', '=EXP_RESET', '=EXP_INT',
            '=PMU_SCLK', '=PMU_SDI', '=PMU_SDO', '=PMU_LOAD', '=PMU_BUSY', '=PMU_RESET', '=PMU_ALARM', '=PMU_MUXA0',
            '=PMU_MUXA1', '=PMU_MUXA2', '=PMU_CONVST', '=PMU_ADC_SCLK', '=PMU_ADC_DOUT', '=I2C_SCL', '=I2C_SDA',
            '=INA_ALERT', '=TRIP_MODE', '=UART_TX', '=UART_RX', '=CLK_OUT', '=TRIG_IN', '=TRIG_OUT', '=HEATER_PWM',
            '=LED0', '=LED1', '=LED2', '=LED3', '=BTN0', '=BTN1']
    order = ['0', '2', '4', '8']
    for net in ctrl:
        bank = next(b for b in order if free[b])
        take(bank, net)
    budget.append(('Control, clocks, LEDs, buttons at 3.3 V', len(ctrl) + 4))
    # 6. spare I/O to two Pmod headers (bank 2 / 4 / 8 leftovers), the rest unconnected
    spare = [b for bank in ('2', '4', '8') for b in free[bank]]
    pmod = spare[:16]
    for i, b in enumerate(pmod):
        take(balls[b]['bank'], f'=PMOD{i // 8}_{i % 8}', b)
    budget.append(('Two Pmods from the spare pins', len(pmod)))
    left = sum(len(v) for v in free.values())
    for bank, lst in free.items():
        for b in lst:
            nets[b] = None
    budget.append(('Unused', left))
    # the fixed balls
    for b, v in balls.items():
        f = v['func']
        if b in nets:
            continue
        if f == 'GND':
            nets[b] = '=GND'
        elif f == 'VCC':
            nets[b] = '=+1V2'
        elif f == 'VCCAUX':
            nets[b] = '=+2V5'
        elif f.startswith('VCCIO'):
            nets[b] = '=+1V5' if f == 'VCCIO3' else '=+3V3'
        elif f.startswith('VCCAUXA'):
            nets[b] = '=+2V5_A'
        elif f.startswith(('VCCA', 'VCCH')):
            nets[b] = '=+1V2_A'
        elif f == 'NC' or f == 'RESERVED':
            nets[b] = None
        elif f in ('TCK', 'TMS', 'TDI', 'TDO'):
            nets[b] = '=JTAG_' + f
        elif f in ('PROGRAMN', 'INITN', 'DONE', 'CCLK'):
            nets[b] = {'PROGRAMN': '=PROGRAMN', 'INITN': '=INITN', 'DONE': '=DONE', 'CCLK': '=FLASH_CLK'}[f]
        elif f.startswith('CFG_'):
            nets[b] = '=' + f
        elif f.startswith('REFCLK'):
            nets[b] = '=REFCLK_P' if f == 'REFCLKP_D0' else '=REFCLK_N' if f == 'REFCLKN_D0' else None
        elif f.startswith(('HDRX', 'HDTX')):
            k = next((k for k, (fn, ball) in SERDES.items() if fn == f), None)
            assert k is None or SERDES[k][1] == b, (f, b)
            nets[b] = f'=SER_P{k}' if k else None
        else:
            raise AssertionError((b, f))
    # SPI flash on the sysCONFIG pins
    for fn, role in hd.ECP5_SPI_FLASH.items():
        if fn == 'CCLK':
            continue
        b = next(b for b, v in balls.items() if v['dual'] == fn)
        assert nets[b] is None or nets[b].startswith('=PMOD') or nets[b] is None, (b, nets[b])
        nets[b] = '=FLASH_' + role
    assert len(nets) == 554
    return nets, budget


def t_fpga(d, balls):
    t = d.tpl('fpga', 'FPGA: ECP5-5G caBGA554, configuration, clocks, decoupling')
    nets, budget = ecp5_assign(balls)
    t.budget = budget
    u = t.add('U1', hd.ECP5_PART, f'{SYM_LIB}:ECP5_BG554', f'{FP_LIB}:{hd.ECP5["fp"]}', {}, x=0, y=0, rot=0)
    u.pins = {'__fixed__': None}
    u.nets = dict(nets)
    # supplies and decoupling (on the back, around the BGA)
    for i in range(12):
        C(t, f'C{1 + i}', '100n', '=+1V2', '=GND', side='B')
    for i in range(2):
        C(t, f'C{13 + i}', '10u', '=+1V2', '=GND', fp=FP['C0805'], side='B')
    for i in range(4):
        C(t, f'C{15 + i}', '100n', '=+2V5', '=GND', side='B')
    C(t, 'C19', '10u', '=+2V5', '=GND', fp=FP['C0805'], side='B')
    for i in range(14):
        C(t, f'C{20 + i}', '100n', '=+3V3', '=GND', side='B')
    for i in range(2):
        C(t, f'C{34 + i}', '10u', '=+3V3', '=GND', fp=FP['C0805'], side='B')
    for i in range(2):
        C(t, f'C{36 + i}', '100n', '=+1V5', '=GND', side='B')
    C(t, 'C38', '10u', '=+1V5', '=GND', fp=FP['C0805'], side='B')
    FB(t, 'FB1', '600R@100MHz', '=+1V2', '=+1V2_A')
    for i in range(4):
        C(t, f'C{40 + i}', '100n', '=+1V2_A', '=GND', side='B')
    C(t, 'C44', '10u', '=+1V2_A', '=GND', fp=FP['C0805'], side='B')
    FB(t, 'FB2', '600R@100MHz', '=+2V5', '=+2V5_A')
    for i in range(2):
        C(t, f'C{45 + i}', '100n', '=+2V5_A', '=GND', side='B')
    C(t, 'C47', '10u', '=+2V5_A', '=GND', fp=FP['C0805'], side='B')
    # configuration: master SPI flash, JTAG, PROGRAMN button, DONE / INITN
    t.add('U2', 'W25Q128JVS', 'Memory_Flash:W25Q128JVS', 'Package_SO:SOIC-8_5.3x5.3mm_P1.27mm',
          {'~{CS}': '=FLASH_CS', 'DO/IO_{1}': '=FLASH_MISO', '~{WP}/IO_{2}': 'wp', 'GND': '=GND', 'DI/IO_{0}': '=FLASH_MOSI',
           'CLK': '=FLASH_CLK', '~{HOLD}/~{RESET}/IO_{3}': 'hold', 'VCC': '=+3V3'})
    for ref, a, b in (('R1', 'wp', '=+3V3'), ('R2', 'hold', '=+3V3'), ('R3', '=FLASH_CS', '=+3V3'), ('R4', '=PROGRAMN', '=+3V3'),
                      ('R5', '=INITN', '=+3V3'), ('R6', '=DONE', '=+3V3'), ('R7', '=JTAG_TMS', '=+3V3'), ('R8', '=JTAG_TDI', '=+3V3'),
                      ('R9', '=JTAG_TCK', '=GND'), ('R10', '=CFG_0', '=GND'), ('R11', '=CFG_1', '=+3V3'), ('R12', '=CFG_2', '=GND')):
        t.add(ref, '4k7', LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': a, '2': b}
    C(t, 'C48', '100n', '=+3V3', '=GND')
    t.add('J1', 'JTAG', 'Connector_Generic:Conn_02x05_Odd_Even', 'Connector_PinHeader_1.27mm:PinHeader_2x05_P1.27mm_Vertical',
          {'Pin_1': '=JTAG_TCK', 'Pin_2': '=GND', 'Pin_3': '=JTAG_TMS', 'Pin_4': '=GND', 'Pin_5': '=JTAG_TDI', 'Pin_6': '=GND',
           'Pin_7': '=JTAG_TDO', 'Pin_8': '=GND', 'Pin_9': '=+3V3', 'Pin_10': '=GND'})
    t.add('SW1', 'PROGRAMN', LIB['SW'], FP['SW'], {'1': '=PROGRAMN', '2': '=GND'})
    C(t, 'C49', '100n', '=PROGRAMN', '=GND')
    LED(t, 'D1', 'DONE', '=DONE', 'led_done')
    t.add('R13', '1k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'led_done', '2': '=+3V3'}
    for i in range(4):
        LED(t, f'D{2 + i}', f'LED{i}', f'ledk{i}', f'=LED{i}')
        t.add(f'R{14 + i}', '1k', LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': f'ledk{i}', '2': '=GND'}
    for i in range(2):
        t.add(f'SW{2 + i}', f'BTN{i}', LIB['SW'], FP['SW'], {'1': f'=BTN{i}', '2': '=GND'})
        t.add(f'R{18 + i}', '10k', LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': f'=BTN{i}', '2': '=+3V3'}
    # clocks: 100 MHz LVCMOS, 156.25 MHz LVDS for the SERDES reference
    t.add('X1', '100MHz', 'Oscillator:ASE-xxxMHz', 'Oscillator:Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm',
          {'EN': '=+3V3', 'GND': '=GND', 'OUT': '=OSC100', 'Vdd': '=+3V3'})
    C(t, 'C50', '100n', '=+3V3', '=GND')
    t.add('X2', '156.25MHz LVDS', f'{SYM_LIB}:OSC_LVDS_2520', 'Oscillator:Oscillator_SMD_Kyocera_2520-6Pin_2.5x2.0mm',
          {'OE': '=+3V3', 'VDD': '=+3V3', 'GND': '=GND', 'NC': None, 'OUT+': 'rc_p', 'OUT-': 'rc_n'})
    C(t, 'C51', '100n', 'rc_p', '=REFCLK_P')
    C(t, 'C52', '100n', 'rc_n', '=REFCLK_N')
    C(t, 'C53', '100n', '=+3V3', '=GND')
    t.add('J2', 'Pmod A', 'Connector_Generic:Conn_02x06_Odd_Even', 'Connector_PinHeader_2.54mm:PinHeader_2x06_P2.54mm_Horizontal',
          {f'Pin_{i + 1}': f'=PMOD0_{i}' for i in range(8)} | {'Pin_9': '=GND', 'Pin_10': '=GND', 'Pin_11': '=+3V3', 'Pin_12': '=+3V3'})
    t.add('J3', 'Pmod B', 'Connector_Generic:Conn_02x06_Odd_Even', 'Connector_PinHeader_2.54mm:PinHeader_2x06_P2.54mm_Horizontal',
          {f'Pin_{i + 1}': f'=PMOD1_{i}' for i in range(8)} | {'Pin_9': '=GND', 'Pin_10': '=GND', 'Pin_11': '=+3V3', 'Pin_12': '=+3V3'})
    lay_fpga(t)
    return t


def lay_fpga(t):
    """Local frame = the BGA centre.  Decoupling on the back under the BGA on the 1.6 mm lines between the dog-bone
    via rows (core 1V2 in the middle, I/O 3V3 round it, SERDES 1V2_A / 2V5_A at the bottom-left where dual 0 is,
    1V5 at the right for bank 3), the bulk 10u at the back's edges.  Front: configuration (flash, JTAG, PROGRAMN,
    straps) below the BGA where bank 8 and sysCONFIG are, the LVDS reference oscillator at the bottom-left by the
    SERDES, the 100 MHz oscillator, buttons and LEDs above, the Pmods at the board's right edge."""
    cols = [-8.0 + 1.6 * k for k in range(11)]
    t.row([f'C{1 + i}' for i in range(7)], cols[2], -1.2, pitch=1.6, rot=90)               # 1V2 core
    t.row([f'C{8 + i}' for i in range(5)], cols[3], 1.2, pitch=1.6, rot=90)
    t.row(['C15', 'C16', 'C17', 'C18'], cols[4], -3.6, pitch=1.6, rot=90)                  # 2V5 VCCAUX
    t.row([f'C{20 + i}' for i in range(11)], cols[0], 3.6, pitch=1.6, rot=90)              # 3V3 VCCIO
    t.row(['C31', 'C32', 'C33'], cols[0], -3.6, pitch=1.6, rot=90)
    t.row(['C36', 'C37'], cols[8], 1.2, pitch=1.6, rot=90)                                 # 1V5 VCCIO3
    t.row(['C40', 'C41'], cols[0], -1.2, pitch=1.6, rot=90)                                # 1V2_A SERDES
    t.row(['C42', 'C43'], cols[0], 1.2, pitch=1.6, rot=90)
    t.row(['C45', 'C46'], cols[9], -1.2, pitch=1.6, rot=90)                                # 2V5_A
    t.row(['C19', 'C34', 'C35', 'C47'], -6.0, -7.0, pitch=4.0)                             # 10u: 2V5, 3V3, 3V3, 2V5_A
    t.row(['C13', 'C14', 'C38', 'C44'], -6.0, 7.0, pitch=4.0)                              # 10u: 1V2, 1V2, 1V5, 1V2_A
    t.at('FB1', -18.5, 10.0)
    t.at('FB2', -18.5, 12.0)
    t.at('X2', -15.0, 10.5)                                                                 # 156.25 MHz LVDS, SERDES refclk
    t.col(['C53', 'C51', 'C52'], -15.0, 13.2)
    t.at('U2', -6.5, 16.0)                                                                  # SPI flash
    t.col(['R1', 'R2', 'R3', 'C48'], -12.5, 14.0)
    t.col(['R10', 'R11', 'R12'], -12.5, 19.3)                                               # CFG straps
    t.at('D1', -6.5, 20.5)                                                                  # DONE
    t.at('R13', -6.5, 22.0)
    t.at('J1', 0.5, 13.5)                                                                   # JTAG 2x5 1.27 mm
    t.col(['R7', 'R8', 'R9', 'R4', 'C49', 'R5', 'R6'], 5.5, 13.5)
    t.at('SW1', 12.5, 16.5)                                                                 # PROGRAMN
    t.at('X1', -20.0, -16.0)                                                                # 100 MHz
    t.at('C50', -20.0, -19.2)
    t.at('SW2', -11.0, -16.5)
    t.at('R18', -11.0, -21.5)
    t.at('SW3', 0.0, -16.5)
    t.at('R19', 0.0, -21.5)
    t.row(['D2', 'D3', 'D4', 'D5'], 7.0, -14.5, pitch=3.3)
    t.row(['R14', 'R15', 'R16', 'R17'], 7.0, -16.5, pitch=3.3)
    # the Pmods at the board's right edge (frame (150, 59): board x 186.8 -> local 36.8), pins toward the edge
    t.at('J2', 36.8, -26.0)
    t.at('J3', 36.8, -8.5)


def t_ddr3(d):
    t = d.tpl('ddr3', 'DDR3: MT41K256M16 x16, VTT / VREF, terminations')
    pins = {'V_{DD}': '=+1V5', 'V_{DDQ}': '=+1V5', 'V_{SS}': '=GND', 'V_{SSQ}': '=GND', 'V_{REFDQ}': '=VREF_DDR',
            'V_{REFCA}': '=VREF_DDR', 'ZQ': 'zq', 'NC': None, 'CK': '=DDR_CK_P', '~{CK}': '=DDR_CK_N', 'CKE': '=DDR_CKE',
            '~{CS}': '=DDR_CS_N', '~{RAS}': '=DDR_RAS_N', '~{CAS}': '=DDR_CAS_N', '~{WE}': '=DDR_WE_N', 'ODT': 'odt',
            '~{RESET}': '=DDR_RESET', 'A10/AP': '=DDR_A10', 'A12/~{BC}': '=DDR_A12', 'LDQS': '=DDR_DQS0_P',
            '~{LDQS}': '=DDR_DQS0_N', 'UDQS': '=DDR_DQS1_P', '~{UDQS}': '=DDR_DQS1_N', 'LDM': '=DDR_DM0', 'UDM': '=DDR_DM1'}
    pins.update({f'DQ{i}': f'=DDR_DQ{i}' for i in range(16)})
    pins.update({f'A{i}': f'=DDR_A{i}' for i in range(15) if i not in (10, 12)})
    pins.update({f'BA{i}': f'=DDR_BA{i}' for i in range(3)})
    t.add('U1', 'MT41K256M16TW-107', 'Memory_RAM:MT41K256M16TW', 'Package_BGA:Micron_FBGA-96_8x14mm_Layout9x16_P0.8mm', pins,
          x=0, y=0, rot=0)
    t.add('R1', '240R 1%', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'zq', '2': '=GND'}
    t.add('JP1', 'ODT', LIB['JP3'], FP['JP3'], {'A': '=GND', 'C': 'odt', 'B': '=+1V5'})
    t.add('R2', '4k7', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '=DDR_RESET', '2': '=GND'}
    for i in range(8):
        C(t, f'C{1 + i}', '100n', '=+1V5', '=GND', side='B')
    C(t, 'C9', '10u', '=+1V5', '=GND', fp=FP['C0805'])
    C(t, 'C10', '100n', '=VREF_DDR', '=GND')
    C(t, 'C11', '100n', '=VREF_DDR', '=GND')
    # terminations to VTT on address / command, differential clock termination
    term = [f'=DDR_A{i}' for i in range(15)] + ['=DDR_BA0', '=DDR_BA1', '=DDR_BA2', '=DDR_CKE', '=DDR_CS_N', '=DDR_RAS_N',
                                                  '=DDR_CAS_N', '=DDR_WE_N']
    for i, net in enumerate(term):
        t.add(f'R{10 + i}', '39R', LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': net, '2': '=+0V75'}
    t.add('R40', '100R', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '=DDR_CK_P', '2': '=DDR_CK_N'}
    # VTT regulator
    t.add('U2', 'TPS51200', 'Regulator_Linear:TPS51200DRC', 'Package_SON:VSON-10-1EP_3x3mm_P0.5mm_EP1.65x2.4mm',
          {'REFIN': 'refin', 'VLDOIN': '=+1V5', 'VO': '=+0V75', 'GND': '=GND', 'VOSNS': '=+0V75', 'REFOUT': '=VREF_DDR',
           'EN': '=+3V3', 'PGOOD': None, 'VIN': '=+3V3'})
    t.add('R41', '1k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '=+1V5', '2': 'refin'}
    t.add('R42', '1k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'refin', '2': '=GND'}
    C(t, 'C12', '100n', 'refin', '=GND')
    C(t, 'C13', '10u', '=+0V75', '=GND', fp=FP['C0805'])
    C(t, 'C14', '10u', '=+0V75', '=GND', fp=FP['C0805'])
    C(t, 'C15', '10u', '=+1V5', '=GND', fp=FP['C0805'])
    C(t, 'C16', '100n', '=+3V3', '=GND')
    lay_ddr3(t)
    return t


def lay_ddr3(t):
    """Local frame = the DDR3 centre (FBGA-96, 8 x 14 mm, long axis vertical).  Decoupling on the back under the
    chip; the fly-by terminations in two columns at the far side of the chip (the address / command lines end
    there), VREF caps at the top, ZQ, the ODT jumper and the VTT regulator with its caps below."""
    for k, x in enumerate((-2.0, 2.0)):
        t.col([f'C{1 + 4 * k + i}' for i in range(4)], x, -5.4, pitch=3.6, rot=90)
    t.at('C9', 0.0, -10.5)
    t.at('C10', 4.5, -10.2)
    t.at('C11', 6.7, -10.2)
    t.col([f'R{10 + i}' for i in range(12)], 8.5, -5.2)
    t.col([f'R{22 + i}' for i in range(11)] + ['R40'], 10.9, -5.2)
    t.at('R1', -3.5, 9.5)                                                                   # ZQ
    t.at('R2', -1.3, 9.5)                                                                   # RESET# pull-down
    t.at('JP1', 2.8, 9.8)                                                                   # ODT
    t.at('U2', -2.5, 13.5)                                                                  # TPS51200 VTT
    t.col(['R41', 'R42', 'C12'], 2.5, 12.2)
    t.at('C13', 6.5, 12.5)
    t.at('C14', 6.5, 14.7)
    t.at('C15', -2.5, 17.5)
    t.at('C16', 2.0, 17.5)


def t_usb(d):
    t = d.tpl('usb', 'Host: FT2232H (JTAG + UART) on USB-C, FT601 (FIFO) on USB 3.0 micro-B')
    ft = {'GND': '=GND', 'OSCI': 'osci', 'OSCO': 'osco', 'VPHY': 'vphy', 'REF': 'ref', 'DM': '=USB1_DM', 'DP': '=USB1_DP',
          'VPLL': 'vpll', 'AGND': '=GND', 'VCORE': 'v18', 'TEST': '=GND', '~{RESET}': 'ft_rst', 'VCCIO': '=+3V3',
          'ADBUS0': '=JTAG_TCK', 'ADBUS1': '=JTAG_TDI', 'ADBUS2': '=JTAG_TDO', 'ADBUS3': '=JTAG_TMS',
          'BDBUS0': '=UART_RX', 'BDBUS1': '=UART_TX', '~{SUSPEND}': None, '~{PWREN}': None, 'VREGIN': '=+3V3',
          'VREGOUT': 'v18', 'EEDATA': 'eedata', 'EECLK': 'eeclk', 'EECS': 'eecs'}
    nc = [f'ADBUS{i}' for i in range(4, 8)] + [f'ACBUS{i}' for i in range(8)] + [f'BDBUS{i}' for i in range(2, 8)] + \
         [f'BCBUS{i}' for i in range(8)]
    t.add('U1', 'FT2232HL', 'Interface_USB:FT2232HL', 'Package_QFP:LQFP-64_10x10mm_P0.5mm', ft, nc=nc)
    t.add('Y1', '12MHz', 'Device:Crystal_GND24', FP['XTAL'], {'1': 'osci', '3': 'osco', 'G': '=GND'})
    C(t, 'C1', '27p', 'osci', '=GND')
    C(t, 'C2', '27p', 'osco', '=GND')
    t.add('R1', '12k 1%', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'ref', '2': '=GND'}
    FB(t, 'FB1', '600R@100MHz', '=+3V3', 'vphy')
    FB(t, 'FB2', '600R@100MHz', '=+3V3', 'vpll')
    C(t, 'C3', '100n', 'vphy', '=GND')
    C(t, 'C4', '100n', 'vpll', '=GND')
    C(t, 'C5', '3u3', 'v18', '=GND', fp=FP['C0603'])
    C(t, 'C6', '100n', 'v18', '=GND')
    C(t, 'C7', '100n', 'v18', '=GND')
    for i in range(4):
        C(t, f'C{8 + i}', '100n', '=+3V3', '=GND')
    t.add('R2', '10k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'ft_rst', '2': '=+3V3'}
    t.add('U2', '93LC56B', 'Memory_EEPROM:93LCxxB', 'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm',
          {'CS': 'eecs', 'SCLK': 'eeclk', 'DI': 'eedi', 'DO': 'eedata', 'GND': '=GND', 'NC': None, 'VCC': '=+3V3'})
    t.add('R3', '2k2', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'eedata', '2': 'eedi'}
    t.add('R4', '10k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'eedata', '2': '=+3V3'}
    t.add('J1', 'USB-C 2.0', 'Connector:USB_C_Receptacle_USB2.0_16P',
          'Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal',
          {'GND': '=GND', 'VBUS': 'vbus1', 'CC1': 'cc1', 'CC2': 'cc2', 'D+': '=USB1_DP', 'D-': '=USB1_DM', 'SBU1': None,
           'SBU2': None, 'SHIELD': '=GND'}, x=0, y=0, rot=0)
    t.add('R5', '5k1', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'cc1', '2': '=GND'}
    t.add('R6', '5k1', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'cc2', '2': '=GND'}
    C(t, 'C12', '10u', 'vbus1', '=GND', fp=FP['C0805'])
    # FT601: 32-bit FIFO at 100 MHz, USB 3.0 micro-B (both SuperSpeed pairs wired straight)
    ft6 = {'GND': '=GND', 'AVDD': 'avdd6', 'VDDA': 'avdd6', 'VD10': 'vd10', 'DV10': 'vd10', 'VCCIO': '=+3V3', 'VCC33': '=+3V3',
           '~{TXE}': '=FT_TXE_N', '~{RXF}': '=FT_RXF_N', '~{SIWU}': '=FT_SIWU_N', '~{WR}': '=FT_WR_N', '~{RD}': '=FT_RD_N',
           '~{OE}': '=FT_OE_N', '~{RESET}': '=FT_RESET_N', '~{WAKEUP}': 'wake', 'GPIO0': 'gpio0', 'GPIO1': 'gpio1',
           'Reserved': None, 'XI': 'xi', 'XO': 'xo', 'DP': '=USB2_DP', 'DM': '=USB2_DM', 'RREF': 'rref', 'TODN': 'todn',
           'TODP': 'todp', 'RIDN': '=USB2_RXN', 'RIDP': '=USB2_RXP', 'VBUS': 'vbus2', 'CLK': '=FT_CLK'}
    ft6.update({f'DATA_{i}': f'=FT_D{i}' for i in range(32)})
    ft6.update({f'BE_{i}': f'=FT_BE{i}' for i in range(4)})
    t.add('U3', 'FT601Q', 'Interface_USB:FT601Q', 'Package_DFN_QFN:QFN-76-1EP_9x9mm_P0.4mm_EP5.81x6.31mm', ft6)
    t.add('Y2', '30MHz', 'Device:Crystal_GND24', FP['XTAL'], {'1': 'xi', '3': 'xo', 'G': '=GND'})
    C(t, 'C13', '12p', 'xi', '=GND')
    C(t, 'C14', '12p', 'xo', '=GND')
    t.add('R7', '2k 1%', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'rref', '2': '=GND'}
    FB(t, 'FB3', '600R@100MHz', '=+3V3', 'avdd6')
    C(t, 'C15', '100n', 'avdd6', '=GND')
    C(t, 'C16', '1u', 'avdd6', '=GND', fp=FP['C0603'])
    for i in range(4):
        C(t, f'C{17 + i}', '100n', 'vd10', '=GND')
    C(t, 'C21', '4u7', 'vd10', '=GND', fp=FP['C0603'])
    for i in range(6):
        C(t, f'C{22 + i}', '100n', '=+3V3', '=GND')
    t.add('R8', '10k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '=FT_RESET_N', '2': '=+3V3'}
    t.add('R9', '10k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'wake', '2': '=+3V3'}
    t.add('JP1', 'GPIO0', LIB['JP3'], FP['JP3'], {'A': '=GND', 'C': 'gpio0', 'B': '=+3V3'})
    t.add('JP2', 'GPIO1', LIB['JP3'], FP['JP3'], {'A': '=GND', 'C': 'gpio1', 'B': '=+3V3'})
    C(t, 'C28', '100n', 'todp', '=USB2_TXP')
    C(t, 'C29', '100n', 'todn', '=USB2_TXN')
    t.add('J2', 'USB 3.0 micro-B', 'Connector:USB3_B_Micro', 'Connector_USB:USB3_Micro-B_Connfly_DS1104-01',
          {'VBUS': 'vbus2', 'D-': '=USB2_DM', 'D+': '=USB2_DP', 'ID': None, 'GND': '=GND', 'SSTX-': '=USB2_RXN',
           'SSTX+': '=USB2_RXP', 'DRAIN': '=GND', 'SSRX-': '=USB2_TXN', 'SSRX+': '=USB2_TXP', 'SHIELD': '=GND'}, x=0, y=0, rot=0)
    C(t, 'C30', '10u', 'vbus2', '=GND', fp=FP['C0805'])
    for i, net in enumerate(('vphy', 'vpll', 'avdd6')):
        t.add(f'#FLG{i + 1}', net, 'power:PWR_FLAG', '', {'1': net})
    lay_usb(t)
    return t


def lay_usb(t):
    """Local frame = the FT2232H centre, the board's right edge at local x 24.  Two sub-blocks, each chip next to
    its connector: FT2232H with crystal, 1.8 V caps and EEPROM on the left, PHY / PLL filters above, 3V3 caps on the
    connector side, USB-C at the edge; the FT601 below with its crystal and RREF on the left, the regulator and 3V3
    caps on the right, the AC-coupled TX pair and VBUS cap at the micro-B."""
    t.at('U1', 0.0, 0.0)                                                                    # FT2232H
    t.row(['FB1', 'C3', 'FB2', 'C4'], -4.0, -8.0, pitch=2.5)
    t.at('Y1', -10.5, -4.0)
    t.col(['C1', 'C2', 'R1'], -10.5, -1.5)
    t.at('C5', -10.5, 2.5)
    t.col(['C6', 'C7', 'R2'], -10.5, 3.9)
    t.col(['C8', 'C9', 'C10', 'C11'], 8.5, -4.0)
    t.at('U2', -20.0, 0.0)                                                                  # EEPROM
    t.col(['R3', 'R4'], -20.0, -4.5)
    t.at('J1', 19.5, -3.5, 90)                                                              # USB-C, opening at +x
    t.col(['R5', 'R6'], 11.5, -6.5)
    t.at('C12', 11.5, -3.0)
    t.at('U3', -11.0, 16.0)                                                                 # FT601
    t.at('Y2', -20.0, 9.0)
    t.col(['C13', 'C14', 'R7'], -22.5, 12.0)
    t.row(['FB3', 'C15', 'C16'], -3.0, 8.5, pitch=3.0)
    t.col(['C17', 'C18', 'C19', 'C20'], -3.0, 11.0)
    t.at('C21', -3.0, 16.1)
    t.col(['R8', 'R9'], -3.0, 18.0)
    t.col([f'C{22 + i}' for i in range(6)], 1.5, 11.0)
    t.at('JP1', 6.5, 11.5)
    t.at('JP2', 6.5, 14.5)
    t.col(['C28', 'C29'], 10.5, 17.5)
    t.at('C30', 10.5, 20.8)
    t.at('J2', 19.2, 13.5, 90)                                                              # USB 3.0 micro-B, opening at +x


def buck_62130(t, n, out, rtop, rbot, cout='22u'):
    """A TPS62130 3 A buck from +12V to `out` (FB divider rtop / rbot, Vfb 0.8 V)."""
    t.add(f'U{n}', 'TPS62130', 'Regulator_Switching:TPS62130', 'Package_DFN_QFN:VQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm_ThermalVias',
          {'SW': f'sw{n}', 'PG': None, 'FB': f'fb{n}', 'GND': '=GND', 'FSW': '=GND', 'DEF': '=GND', 'SS/TR': f'ss{n}',
           'VIN': '=+12V', 'EN': '=+12V', 'VOS': out})
    _two(t, f'L{n}', '2u2', LIB['L'], FP['L'], f'sw{n}', out)
    t.add(f'R{n}1', rtop, LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': out, '2': f'fb{n}'}
    t.add(f'R{n}2', rbot, LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': f'fb{n}', '2': '=GND'}
    C(t, f'C{n}1', '3n3', f'ss{n}', '=GND')
    C(t, f'C{n}2', '10u 25V', '=+12V', '=GND', fp=FP['C0805'])
    C(t, f'C{n}3', cout, out, '=GND', fp=FP['C0805'])
    C(t, f'C{n}4', cout, out, '=GND', fp=FP['C0805'])


def t_power(d):
    t = d.tpl('power', 'Power: 12 V in, +7 V 5 A for the rails, +5V5 / +3V3 / +2V5 / +1V5 / +1V2 bucks, -10 V, +12V_A')
    t.add('J1', '12V DC 5.5/2.1', 'Connector:Barrel_Jack', 'Connector_BarrelJack:BarrelJack_CUI_PJ-063AH_Horizontal',
          {'1': 'vin_raw', '2': '=GND'}, x=0, y=0, rot=0)
    _two(t, 'F1', '5A', LIB['F'], FP['FUSE'], 'vin_raw', '=+12V')
    TVS(t, 'D1', 'SMAJ15A', '=+12V', '=GND', fp=FP['SMA_D'])
    for i in range(2):
        C(t, f'C{1 + i}', '100u 25V', '=+12V', '=GND', fp=FP['CPOL'])
    C(t, 'C3', '10u 25V', '=+12V', '=GND', fp=FP['C0805'])
    LED(t, 'D2', 'PWR', 'led_pwr', '=+12V')
    t.add('R1', '4k7', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'led_pwr', '2': '=GND'}
    # +7 V, 5 A: TPS54560 buck (non-synchronous, SS34 catch diode)
    t.add('U1', 'TPS54560', 'Regulator_Switching:TPS54560BDDA', 'Package_SO:Texas_R-PDSO-G8_EP2.95x4.9mm_Mask2.4x3.1mm_ThermalVias',
          {'BOOT': 'boot_7v', 'VIN': '=+12V', 'EN': 'en_7v', 'RT/CLK': 'rt_7v', 'FB': 'fb_7v', 'COMP': 'comp_7v', 'GND': '=GND', 'SW': 'sw_7v'})
    C(t, 'C4', '100n', 'boot_7v', 'sw_7v')
    _two(t, 'L1', '10u 6A', LIB['L'], FP['LBIG'], 'sw_7v', '=+7V')
    SCHOTTKY(t, 'D3', 'SS34', 'sw_7v', '=GND')
    for ref, v, a, b in (('R2', '76k8', '=+7V', 'fb_7v'), ('R3', '10k', 'fb_7v', '=GND'), ('R4', '100k', '=+12V', 'en_7v'),
                         ('R5', '20k', 'en_7v', '=GND'), ('R6', '100k', 'rt_7v', '=GND'), ('R7', '10k', 'comp_7v', 'cz_7v')):
        t.add(ref, v, LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': a, '2': b}
    C(t, 'C5', '10n', 'cz_7v', '=GND')
    C(t, 'C6', '10u 25V', '=+12V', '=GND', fp=FP['C0805'])
    C(t, 'C7', '22u', '=+7V', '=GND', fp=FP['C1206'])
    C(t, 'C8', '22u', '=+7V', '=GND', fp=FP['C1206'])
    # -10 V: TPS54560 as an inverting buck-boost (its GND pin is the -10 V output)
    t.add('U2', 'TPS54560 inverting', 'Regulator_Switching:TPS54560BDDA', 'Package_SO:Texas_R-PDSO-G8_EP2.95x4.9mm_Mask2.4x3.1mm_ThermalVias',
          {'BOOT': 'bootn', 'VIN': '=+12V', 'EN': 'enn', 'RT/CLK': 'rtn', 'FB': 'fbn', 'COMP': 'compn', 'GND': '=-10V', 'SW': 'swn'})
    C(t, 'C9', '100n', 'bootn', 'swn')
    _two(t, 'L2', '10u 6A', LIB['L'], FP['LBIG'], 'swn', '=GND')
    SCHOTTKY(t, 'D4', 'SS34', 'swn', '=-10V')
    for ref, v, a, b in (('R8', '115k', '=GND', 'fbn'), ('R9', '10k', 'fbn', '=-10V'), ('R10', '100k', '=+12V', 'enn'),
                         ('R11', '10k', 'enn', '=-10V'), ('R12', '100k', 'rtn', '=-10V'), ('R13', '10k', 'compn', 'czn')):
        t.add(ref, v, LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': a, '2': b}
    C(t, 'C10', '10n', 'czn', '=-10V')
    C(t, 'C11', '10u 35V', '=+12V', '=-10V', fp=FP['C1206'])
    C(t, 'C12', '22u 25V', '=GND', '=-10V', fp=FP['C1206'])
    C(t, 'C13', '22u 25V', '=GND', '=-10V', fp=FP['C1206'])
    # the 3 A bucks
    buck_62130(t, 3, '=+3V3', '100k', '32k4')
    buck_62130(t, 4, '=+2V5', '100k', '47k')
    buck_62130(t, 5, '=+1V5', '100k', '115k')
    buck_62130(t, 6, '=+1V2', '100k', '200k')
    buck_62130(t, 7, '=+5V5', '100k', '17k')
    # +12V_A for the PMUs: a ferrite and bulk
    FB(t, 'FB1', '600R@100MHz 3A', '=+12V', '=+12V_A')
    C(t, 'C14', '100u 25V', '=+12V_A', '=GND', fp=FP['CPOL'])
    C(t, 'C15', '10u 25V', '=+12V_A', '=GND', fp=FP['C0805'])
    for i, net in enumerate(('vin_raw', '=+12V', '=-10V', '=+12V_A', '=+1V2_A', '=+2V5_A', '=+7V', '=+3V3', '=+2V5', '=+1V5',
                             '=+1V2', '=+5V5')):
        t.add(f'#FLG{i + 1}', net.lstrip('='), 'power:PWR_FLAG', '', {'1': net})
    lay_power(t)
    return t


def lay_power(t):
    """Local frame = the block's top-left corner on the board's top edge (78 x 26 mm).  Row 1, left to right in the
    order the current flows: barrel jack (plug from the top edge), fuse, TVS, bulk, the +7 V buck (controller, catch
    diode, inductor, output caps, its small parts in a column before it), the -10 V inverting buck the same way,
    the +12V_A filter at the end.  Row 2: the five TPS62130 bucks, each a 13 mm group (chip, inductor, input and
    output caps below, feedback divider and soft-start cap in a column after the inductor)."""
    t.at('J1', 6.0, -0.4)
    t.col(['F1', 'D1', 'C3'], 15.6, 2.0, pitch=3.5)
    t.at('C1', 24.0, 4.5)
    t.at('C2', 24.0, 12.0)
    t.at('D2', 15.0, 12.0)
    t.at('R1', 17.6, 12.0)
    for x0, refs, cz, cboot, cin, u, d, l_, cout in (
            (30.5, ['R2', 'R3', 'R4', 'R5', 'R6', 'R7'], 'C5', 'C4', 'C6', 'U1', 'D3', 'L1', ('C7', 'C8')),
            (50.5, ['R8', 'R9', 'R10', 'R11', 'R12', 'R13'], 'C10', 'C9', 'C11', 'U2', 'D4', 'L2', ('C12', 'C13'))):
        t.col(refs + [cz, cboot], x0, 1.0)
        t.at(cin, x0 + 0.4, 11.5)
        t.at(u, x0 + 6.0, 4.0)
        t.at(d, x0 + 6.5, 9.5)
        t.at(l_, x0 + 14.7, 4.5)
        t.at(cout[0], x0 + 14.7, 10.0)
        t.at(cout[1], x0 + 14.7, 12.8)
    t.at('C14', 73.8, 11.0)                                                                 # +12V_A bulk
    t.at('C15', 70.5, 18.5)
    t.at('FB1', 75.0, 18.5)
    for k, n in enumerate(range(3, 8)):
        gx = 13.0 * k
        t.at(f'U{n}', gx + 2.5, 18.5)
        t.at(f'L{n}', gx + 7.5, 18.5)
        t.row([f'C{n}2', f'C{n}3', f'C{n}4'], gx + 2.5, 22.5, pitch=4.0)
        t.col([f'R{n}1', f'R{n}2', f'C{n}1'], gx + 11.5, 16.8)


def t_control(d, n_exp, exp_lines):
    """Expanders (lines assigned by the caller), DACs, references, monitors, clock synth, relay driver, heater."""
    t = d.tpl('control', 'Control: SPI expanders (SEL / DIR / relays / MEMS / PMU SYNC), DACs, reference, ADC, synth, drivers')
    for i in range(n_exp):
        grp, addr = divmod(i, 8)
        pins = {'V_{DD}': '=+3V3', 'V_{SS}': '=GND', '~{CS}': '=CS_EXPA' if grp == 0 else '=CS_EXPB', 'SCK': '=SPI_SCK',
                'SI': '=SPI_MOSI', 'SO': '=SPI_MISO', 'A0': '=+3V3' if addr & 1 else '=GND', 'A1': '=+3V3' if addr & 2 else '=GND',
                'A2': '=+3V3' if addr & 4 else '=GND', '~{RESET}': '=EXP_RESET', 'INTB': None}
        lines = exp_lines[i * 16:(i + 1) * 16]
        pins['INTA'] = '=EXP_INT' if any(d_ == 'in' for _, d_ in lines) else None
        for j in range(16):
            name = f'GPA{j}' if j < 8 else f'GPB{j - 8}'
            pins[name] = lines[j][0] if j < len(lines) else None
        t.add(f'U{1 + i}', f'MCP23S17 #{i + 1}', 'Interface_Expansion:MCP23S17x-x-SS', 'Package_SO:SSOP-28_5.3x10.2mm_P0.65mm', pins)
        C(t, f'C{1 + i}', '100n', '=+3V3', '=GND')
    n = n_exp + 1
    t.add('R1', '10k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '=EXP_RESET', '2': '=+3V3'}
    # the two DACs: rail set points and trip limits
    for k, (ref, cs, pre) in enumerate((('U20', '=CS_DAC1', 'V_{}_SET'), ('U21', '=CS_DAC2', 'LIM_{}'))):
        pins = {'REF': f'dref{k}', 'VDD': '=+5V5', 'VIO': '=+3V3', 'GND': '=GND', 'EP': '=GND', '~{CS}': cs, 'SCLK': '=SPI_SCK',
                'SDI': '=SPI_MOSI', 'SDO/~{ALARM}': '=SPI_MISO'}
        for i, r in enumerate(RAILS):
            pins[f'OUT{i}'] = '=' + pre.format(r)
        t.add(ref, 'DAC80508', f'{SYM_LIB}:DAC80508', 'Package_DFN_QFN:WQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm', pins)
        C(t, f'C{30 + 2 * k}', '150n', f'dref{k}', '=GND')
        C(t, f'C{31 + 2 * k}', '100n', '=+5V5', '=GND')
    # 5 V reference for the PMUs and their ADCs
    t.add('U22', 'REF5050', 'Reference_Voltage:REF5050ADGK', 'Package_SO:MSOP-8_3x3mm_P0.65mm',
          {'Vin': '=+12V_A', 'GND': '=GND', 'Vout': '=VREF5', 'Trim/NR': 'nr', 'Temp': None, 'NC': None, 'DNC': None})
    C(t, 'C40', '1u', 'nr', '=GND', fp=FP['C0603'])
    C(t, 'C41', '10u', '=VREF5', '=GND', fp=FP['C0805'])
    C(t, 'C42', '100n', '=+12V_A', '=GND')
    # monitors: thermistor + supplies into an ADS1115
    t.add('U23', 'ADS1115', 'Analog_ADC:ADS1115IDGS', 'Package_SO:TSSOP-10_3x3mm_P0.5mm',
          {'ADDR': '=GND', 'ALERT/RDY': None, 'GND': '=GND', 'AIN0': '=NTC', 'AIN1': 'm12', 'AIN2': 'm7', 'AIN3': 'mn10',
           'VDD': '=+3V3', 'SDA': '=I2C_SDA', 'SCL': '=I2C_SCL'})
    for ref, v, a, b in (('R2', '10k', '=+3V3', '=NTC'), ('R3', '100k', '=+12V', 'm12'), ('R4', '10k', 'm12', '=GND'),
                         ('R5', '33k', '=+7V', 'm7'), ('R6', '10k', 'm7', '=GND'), ('R7', '100k', '=-10V', 'mn10'),
                         ('R8', '20k', 'mn10', '=+3V3'), ('R9', '4k7', '=I2C_SCL', '=+3V3'), ('R10', '4k7', '=I2C_SDA', '=+3V3'),
                         ('R11', '10k', '=INA_ALERT', '=+3V3'), ('R12', '10k', '=PMU_BUSY', '=+3V3'),
                         ('R13', '10k', '=PMU_ALARM', '=+3V3'), ('R14', '10k', '=EXP_INT', '=+3V3')):
        t.add(ref, v, LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': a, '2': b}
    C(t, 'C43', '100n', '=+3V3', '=GND')
    # clock synthesizer for test clocks
    t.add('U24', 'Si5351A', 'Oscillator:Si5351A-B-GT', 'Package_SO:MSOP-10_3x3mm_P0.5mm',
          {'VDD': '=+3V3', 'VDDO': '=+3V3', 'GND': '=GND', 'XA': 'xa', 'XB': 'xb', 'SCL': '=I2C_SCL', 'SDA': '=I2C_SDA',
           'CLK0': 'clk0', 'CLK1': 'clk1', 'CLK2': None})
    t.add('Y1', '25MHz', 'Device:Crystal_GND24', FP['XTAL'], {'1': 'xa', '3': 'xb', 'G': '=GND'})
    C(t, 'C44', '10p', 'xa', '=GND')
    C(t, 'C45', '10p', 'xb', '=GND')
    C(t, 'C46', '100n', '=+3V3', '=GND')
    for ref, a, b in (('R15', 'clk0', '=SYNTH_CLK0'), ('R16', 'clk1', '=SYNTH_CLK1')):
        t.add(ref, '33R', LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': a, '2': b}
    # relay driver: expander line through 1k, the rail's INA301 ALERT pulls the same node low
    uln = {'COM': '=+5V5', 'GND': '=GND'}
    for i, r in enumerate(RAILS):
        uln[f'I{i + 1}'] = f'=RLYIN_{r}'
        uln[f'O{i + 1}'] = f'=RLYK_{r}'
        t.add(f'R{20 + i}', '1k', LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': f'=RLY_{r}', '2': f'=RLYIN_{r}'}
    t.add('U25', 'ULN2803A', 'Transistor_Array:ULN2803A', 'Package_SO:SOIC-18W_7.5x11.6mm_P1.27mm', uln)
    # heater: low-side FET, 12 V pad on a 2-pin header
    t.add('Q1', 'AO3400A', 'Transistor_FET:AO3400A', FP['SOT23'], {'G': 'hg', 'S': '=GND', 'D': '=HEATER_SW'})
    t.add('R30', '100R', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': '=HEATER_PWM', '2': 'hg'}
    t.add('R31', '10k', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'hg', '2': '=GND'}
    SCHOTTKY(t, 'D1', 'SS34', '=+12V', '=HEATER_SW')
    t.add('J1', 'HEATER 12V', LIB['J2'], FP['J2'], {'Pin_1': '=+12V', 'Pin_2': '=HEATER_SW'})
    lay_control(t, n_exp)
    return t


def ring_xy(side, u, v):
    """Board point of a ring position: `u` along the side (positive clockwise... in the CCW slot order u < 0 comes
    first), `v` radially out from the socket centre."""
    cx, cy = SC
    if side == 'L':
        return cx - v, cy + u
    if side == 'B':
        return cx + u, cy + v
    if side == 'R':
        return cx + v, cy - u
    return cx - u, cy - v


SLOTS = [(s, sgn) for s in 'LBRT' for sgn in (-1, 1)]       # the eight expander gaps, CCW from the top-left corner
# expander number (1-based, in exp_lines order) -> (gap, inner / outer).  1-10 carry the cells' SEL / DIR in pin
# order (pin 1 top-left, CCW), so they follow the gaps round the ring; 11 (supply cells), 12 / 13 (MEMS, left / right
# corners), 14 / 15 (PMU SYNC, DDR reset, trip mode, relay inputs) take the outer positions nearest their partners.
EXP_SLOT = {1: (0, 0), 2: (0, 1), 3: (1, 0), 12: (1, 1), 4: (2, 0), 14: (2, 1), 5: (3, 0), 15: (3, 1), 6: (4, 0),
            13: (4, 1), 7: (5, 0), 8: (5, 1), 9: (6, 0), 11: (6, 1), 10: (7, 0)}


def exp_place(i):
    """Board (x, y, rot) of expander i and of its decoupling cap (in the gap, beside the chip)."""
    side, sgn = SLOTS[EXP_SLOT[i][0]]
    v = SLOT_V[EXP_SLOT[i][1]]
    rot = 0 if side in 'LR' else 90
    x, y = ring_xy(side, sgn * SLOT_U, v)
    cx_, cy_ = ring_xy(side, sgn * 33.0, v)
    return (x, y, rot), (cx_, cy_, rot)


def lay_control(t, n_exp):
    """Board coordinates (the instance frame is the origin): expanders in the ring gaps next to the cells they drive,
    DACs and the monitor ADC in the band above the top supply cells (next to the rails row), the PMU reference in
    the band below the bottom supply cells (above the PMU strip), pull-ups in the right band, the clock synthesizer
    with the bench clocks, the relay driver and the heater driver at the left edge by the left supply cells."""
    assert n_exp == len(EXP_SLOT), n_exp
    for i in range(1, n_exp + 1):
        (x, y, rot), (cx_, cy_, crot) = exp_place(i)
        t.at(f'U{i}', x, y, rot)
        t.at(f'C{i}', cx_, cy_, crot)
    cx, cy = SC
    top = cy - RING_R                       # 17.1: the band above the top supply cells spans 16.5 .. 24.6
    t.at('U20', cx - 16.0, top + 2.4)       # rail set-point DAC
    t.col(['C30', 'C31'], cx - 12.4, top + 1.5)
    t.at('U21', cx - 7.5, top + 2.4)        # trip-limit DAC
    t.col(['C32', 'C33'], cx - 3.9, top + 1.5)
    t.at('U23', cx + 2.0, top + 2.4)        # ADS1115 monitor
    t.at('C43', cx + 7.0, top + 1.5)
    t.row(['R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'R10'], cx - 18.0, top + 6.1)
    t.col(['R11', 'R12', 'R13', 'R14', 'R1'], cx + 46.0, cy - 9.5)          # pull-ups, right band
    bot = cy + RING_R - 7.5                 # the band below the bottom supply cells: 114.4 .. 122
    t.at('U22', cx, bot + 3.1)              # REF5050
    t.at('C40', cx + 6.0, bot + 2.1)
    t.at('C41', cx + 6.5, bot + 4.8)
    t.at('C42', cx - 5.5, bot + 3.1)
    t.at('U24', 186.0, 147.0)               # Si5351A with the bench clocks
    t.at('Y1', 186.0, 151.5)
    t.col(['C46', 'C44', 'C45'], 190.5, 148.5, pitch=1.4)
    t.col(['R15', 'R16'], 182.0, 150.5)
    t.at('U25', 14.0, 63.0)                 # ULN2803 relay driver
    t.col([f'R{20 + i}' for i in range(8)], 4.5, 57.0, pitch=1.3)
    t.at('Q1', 15.0, 74.0)                  # heater
    t.col(['R30', 'R31'], 15.0, 77.0)
    t.at('D1', 11.0, 81.5)
    t.at('J1', 18.5, 79.5)


def t_clocks(d):
    t = d.tpl('clocks', 'Bench: reference clock in, clock out, trigger in / out on edge SMAs')
    t.add('J1', 'REF IN', LIB['SMA'], FP['SMA_E'], {'In': 'sma_ref', 'Ext': '=GND'}, x=0, y=0, rot=0)
    t.add('J2', 'CLK OUT', LIB['SMA'], FP['SMA_E'], {'In': 'sma_clk', 'Ext': '=GND'}, x=0, y=14, rot=0)
    t.add('J3', 'TRIG IN', LIB['SMA'], FP['SMA_E'], {'In': 'sma_tin', 'Ext': '=GND'}, x=0, y=28, rot=0)
    t.add('J4', 'TRIG OUT', LIB['SMA'], FP['SMA_E'], {'In': 'sma_tout', 'Ext': '=GND'}, x=0, y=42, rot=0)
    for ref, v, a, b in (('R1', '49.9R', 'sma_ref', '=GND'), ('R2', '1k', 'ref_ac', 'ref_b'), ('R3', '10k', 'ref_b', '=+3V3'),
                         ('R4', '10k', 'ref_b', '=GND'), ('R5', '33R', '=CLK_OUT', 'sma_clk'), ('R6', '49.9R', 'sma_tin', '=GND'),
                         ('R7', '1k', 'sma_tin', '=TRIG_IN'), ('R8', '33R', '=TRIG_OUT', 'sma_tout')):
        t.add(ref, v, LIB['R'], FP['R'], {})
        t.parts[-1].pins = {'__fixed__': None}
        t.parts[-1].nets = {'1': a, '2': b}
    C(t, 'C1', '100n', 'sma_ref', 'ref_ac')
    t.add('R9', '0R', LIB['R'], FP['R'], {})
    t.parts[-1].pins = {'__fixed__': None}
    t.parts[-1].nets = {'1': 'ref_b', '2': '=CLK_REF_IN'}
    TVS(t, 'D1', 'PESD3V3', 'sma_tin', '=GND')
    TVS(t, 'D2', 'PESD3V3', 'sma_ref', '=GND')
    # board coordinates: four edge-mount SMAs on the bottom edge (the barrel hangs off the board), each one's parts
    # in the row above it
    for j, x in enumerate((142.0, 156.0, 170.0, 184.0), 1):
        t.at(f'J{j}', x, BOARD_H - 3.5, 270)
    t.row(['R1', 'C1', 'R2', 'R3', 'R4', 'R9', 'D2'], 136.0, 165.0)
    t.at('R5', 156.0, 165.0)
    t.row(['R6', 'R7', 'D1'], 167.8, 165.0)
    t.at('R8', 184.0, 165.0)
    return t


def t_socket(d):
    t = d.tpl('socket', 'Device under test: the LGA-100 COB in the clamshell socket, thermistor')
    pins = {}
    for land in P.ALL_LANDS:
        k = P.PIN_AT.get(land)
        if land in P.GND_LANDS:
            pins[f'GND'] = '=GND'
        elif k in P.SUP_NET:
            pins[P.SUP_NET[k]] = '=' + P.SUP_NET[k]
        else:
            pins[f'P{k}'] = f'=P{k}'
    t.add('U1', 'LGA-100 COB', 'WaferSpace_LGA:LGA100_COB', 'WaferSpace_LGA:LGA100_10x10_P0.922mm', pins, x=0, y=0, rot=0)
    _two(t, 'RT1', 'NTC 10k', LIB['NTC'], FP['R'], '=NTC', '=GND', x=0, y=0, rot=0, side='B')
    for i, r in enumerate(RAILS):
        t.add(f'#FLG{i + 1}', RAIL_NET[r], 'power:PWR_FLAG', '', {'1': '=' + RAIL_NET[r]})
    return t


# ---------------------------------------------------------------- the design

def cell_geometry():
    """Where each signal land's cell sits: pin -> (side, index along the side, frame).  Sides by the land's
    position round the socket; the eight fast pins go to the corners, the eight supply lands to the supply cells."""
    lands = []
    for land, k in P.PIN_AT.items():
        if k in P.SUP_NET or k in FAST:
            continue
        x, y = P.land_xy(land)
        lands.append(((math.degrees(math.atan2(y, x)) + 135.0) % 360.0, k, x, y))
    lands.sort()                             # clockwise from the top-left corner: T, R, B, L in equal quotas
    n = len(lands) // 4
    sides = {'T': lands[:n], 'R': lands[n:2 * n], 'B': lands[2 * n:3 * n], 'L': lands[3 * n:]}
    out = {}
    for s, lst in sides.items():
        lst = [(k, x, y) for _, k, x, y in lst]
        lst.sort(key=lambda t: t[1] if s in 'TB' else t[2])
        n = len(lst)
        n_rank = ((n + 1) // 2, n // 2)          # alternate front / back along the side: the strips stay inside the
        for i, (k, x, y) in enumerate(lst):      # ring's inner square (+-17.8 mm), so the sides' strips do not meet
            rank, slot = i % 2, i // 2
            along = (slot - (n_rank[rank] - 1) / 2) * CELL_PITCH
            cx, cy = SC
            if s == 'T':
                frame = (cx - along, cy - CELL_R0, 180)
            elif s == 'B':
                frame = (cx + along, cy + CELL_R0, 0)
            elif s == 'L':
                frame = (cx - CELL_R0, cy + along, 90)
            else:
                frame = (cx + CELL_R0, cy - along, 270)
            out[k] = (s, i, frame, 'B' if rank else 'F')
    assert len(out) == 76 - 8, len(out)
    return out, {s: len(l) for s, l in sides.items()}


def fast_frames():
    """The eight fast cells: two per corner, outside the cell block, long axis radial."""
    cx, cy = SC
    corner = {5: 'TL', 6: 'TL', 13: 'BL', 14: 'BL', 55: 'BR', 56: 'BR', 63: 'TR', 64: 'TR'}
    out = {}
    # the template spans local x -5.2 .. 8.8 (centre 1.8, courtyards) and y -0.3 .. 12.1; the second cell of a
    # corner is the first's mirror image on the back.  Each cell is centred at FAST_U along its side whichever way
    # the template's x ends up pointing on the board (rot 0 / 180, mirrored or not), so the four corners match.
    for k, c in corner.items():
        j = 0 if k in (5, 13, 55, 63) else 1
        sx, sy = (-1 if 'L' in c else 1), (-1 if 'T' in c else 1)
        rot = 180 if sy < 0 else 0
        s = 1 if (rot == 0) != (j == 1) else -1          # template +x -> board +x?
        out[k] = (cx + sx * FAST_U - s * 1.8, cy + sy * (FAST_R0 + 2), rot, 'B' if j else 'F')
    return out


def sup_frames():
    """The eight supply cells: two in the middle of each side beyond the strips (core and I/O of a quadrant go to
    the side nearest their lands)."""
    cx, cy = SC
    out = {}
    by_side = {'T': [], 'B': [], 'L': [], 'R': []}
    for k in sorted(P.SUP_NET):
        x, y = P.land_xy(P.LAND[k])
        s = ('R' if x > 0 else 'L') if abs(x) > abs(y) else ('B' if y > 0 else 'T')
        by_side[s].append((k, x, y))
    for s, lst in by_side.items():
        lst.sort(key=lambda t: t[1] if s in 'TB' else t[2])
        for i, (k, x, y) in enumerate(lst):
            along = (i - (len(lst) - 1) / 2) * 19.0
            if s == 'T':
                out[k] = (cx + along, cy - SUP_R0, 180)
            elif s == 'B':
                out[k] = (cx + along, cy + SUP_R0, 0)
            elif s == 'L':
                out[k] = (cx - SUP_R0, cy + along, 90)
            else:
                out[k] = (cx + SUP_R0, cy + along, 270)
    assert len(out) == 8
    return out


def build():
    d = Design()
    balls = hd.ecp5_balls()
    cell, fast, sup, rail, pmu = t_cell(d), t_fastcell(d), t_supcell(d), t_rail(d), t_pmu(d)
    geo, side_counts = cell_geometry()
    ff, sf = fast_frames(), sup_frames()
    # ---- cells: order TL, TR, BL, BR as the FPGA assignment, expander lines in the same order
    exp_lines = []                      # (net, 'out' | 'in')
    pmu_lands = []                      # (force net, sense net) in PMU channel order: by x position of the cell
    cells = []
    for k in sorted(P.PIN_AT.values()):
        if k in P.SUP_NET:
            continue
        q = P.quadrant(P.LAND[k])
        vio = f'=V_IO_{q}_REG'
        ports = dict(PIN=f'P{k}', FPGA=f'FPGA_P{k}', FORCE=f'PMU_F{k}', SENSE=f'PMU_S{k}', SEL=f'SEL{k}', DIR=f'DIR{k}',
                     VIO=f'V_IO_{q}_REG')
        if k in FAST:
            ports.update(LANE=f'SER_P{k}', M1=f'MEMS{k}_1', M2=f'MEMS{k}_2', M3=f'MEMS{k}_3', M4=f'MEMS{k}_4')
            frame = ff[k][:3]
            cells.append((k, d.inst(fast, f'cell{k:02d}', ports, frame=frame, base=1000 + 10 * k, label=f'fast pin {k}',
                                    side=ff[k][3])))
        else:
            s, i, frame, side = geo[k]
            cells.append((k, d.inst(cell, f'cell{k:02d}', ports, frame=frame, base=1000 + 10 * k, label=f'pin {k}',
                                    side=side)))
        exp_lines += [(f'=SEL{k}', 'out'), (f'=DIR{k}', 'out')]
        pmu_lands.append((frame[0], f'PMU_F{k}', f'PMU_S{k}', f'P{k}'))
    for k in sorted(P.SUP_NET):
        r = P.SUP_NET[k][4:]
        ports = dict(PIN=RAIL_NET[r], SH=f'V_{r}_SH', FORCE=f'PMU_F_{r}', SENSE=f'PMU_S_{r}', SEL=f'SEL_{r}', RLYK=f'RLYK_{r}',
                     DIS=f'DIS_{r}')
        d.inst(sup, f'sup{k:02d}', ports, frame=sf[k], base=1000 + 10 * k, label=f'supply land {k}: {RAIL_NET[r]}')
        exp_lines += [(f'=SEL_{r}', 'out'), (f'=RLY_{r}', 'out'), (f'=DIS_{r}', 'out')]
        pmu_lands.append((sf[k][0], f'PMU_F_{r}', f'PMU_S_{r}', RAIL_NET[r]))
    for k in FAST:
        exp_lines += [(f'=MEMS{k}_{i}', 'out') for i in range(1, 5)]
    # ---- rails
    addr = [('=GND', '=GND'), ('=+3V3', '=GND'), ('=I2C_SDA', '=GND'), ('=I2C_SCL', '=GND'), ('=GND', '=+3V3'),
            ('=+3V3', '=+3V3'), ('=I2C_SDA', '=+3V3'), ('=I2C_SCL', '=+3V3')]
    for i, r in enumerate(RAILS):
        d.inst(rail, f'rail_{r}', dict(SH=f'V_{r}_SH', REG=f'V_{r}_REG', SET=f'V_{r}_SET', LIM=f'LIM_{r}', RLYIN=f'RLYIN_{r}',
                                       ADDR0=addr[i][0].lstrip('='), ADDR1=addr[i][1].lstrip('=')),
               frame=(8.0 + i * 12.5, 2.5, 0), block=(12.0, 14.0), base=3000 + 10 * i, label=f'rail {RAIL_NET[r]}')
    # ---- PMUs: 21 chips, channels in cell x order so the force / sense lines run straight down to the strip
    pmu_lands.sort(key=lambda t: t[0])
    assert len(pmu_lands) == 84
    chain_prev = 'GND'
    for j in range(21):
        ch = pmu_lands[4 * j:4 * j + 4]
        ports = {f'F{c}': ch[c][1] for c in range(4)} | {f'S{c}': ch[c][2] for c in range(4)}
        dout = f'ADC_CH{j + 1}' if j < 20 else 'PMU_ADC_DOUT'
        ports.update(SYNC=f'PMU_SYNC{j + 1}', DIN=chain_prev, DOUT=dout)
        chain_prev = dout
        row, col = divmod(j, 11)
        d.inst(pmu, f'pmu{j + 1:02d}', ports, frame=(10.7 + col * 17.8, 131.5 + row * 18.5, 0), block=(17.8, 18.5),
               base=4000 + 40 * j, label=f'PMU {j + 1}: ' + ', '.join(c[3] for c in ch))
        exp_lines.append((f'=PMU_SYNC{j + 1}', 'out'))
    exp_lines += [('=DDR_RESET', 'out'), ('=TRIP_MODE', 'out')]
    exp_lines += [(f'=RLYIN_{r}', 'in') for r in RAILS]
    n_exp = math.ceil(len(exp_lines) / 16)
    assert n_exp <= 16, n_exp
    # ---- single sheets
    fpga = t_fpga(d, balls)
    ddr = t_ddr3(d)
    usb = t_usb(d)
    power = t_power(d)
    control = t_control(d, n_exp, exp_lines)
    clocks = t_clocks(d)
    socket = t_socket(d)
    # ---- the floor plan (board mm): the ring round the socket at the left, the PMU strip along the bottom, the
    # digital blocks at the right (FPGA facing the ring across a 20 mm channel for the cell lines, DDR3 at its bank 3
    # side, USB below with both connectors on the right edge), the rails and the power input along the top, the bench
    # clocks on the bottom edge under the strip
    d.inst(socket, 'socket', frame=(SC[0], SC[1], 0))
    d.inst(fpga, 'fpga', frame=(150.0, 59.0, 0))              # frame = BGA centre
    d.inst(ddr, 'ddr3', frame=(177.0, 71.5, 0))               # frame = DDR3 centre
    d.inst(usb, 'usb', frame=(176.0, 99.5, 0))                # frame = FT2232H centre
    d.inst(power, 'power', frame=(120.0, 2.0, 0))             # frame = block corner
    d.inst(control, 'control', frame=(0.0, 0.0, 0))           # board coordinates
    d.inst(clocks, 'clocks', frame=(0.0, 0.0, 0))             # board coordinates
    d.exp_lines, d.n_exp, d.pmu_lands, d.side_counts = exp_lines, n_exp, pmu_lands, side_counts
    d.balls = balls
    d.silk_boxes, d.silk_labels = silk()
    for t in d.templates.values():
        assert not t.unplaced(), (t.name, t.unplaced())
    return d


def silk():
    """Silkscreen for the functional blocks: thin boxes (x, y, w, h) and labels (text, x, y, size, rot, side, align)
    with align 'l' (left) or 'c'; side 'B' labels are mirrored for the back.  Everything in the free margins round the
    parts (no silk over pads)."""
    cx, cy = SC
    W, H = BOARD_W, BOARD_H
    boxes = [(7.5, 1.8, 100.5, 14.7),            # rails
             (119.5, 0.5, 79.5, 27.0),           # power
             (126.5, 29.0, 42.5, 55.5),          # FPGA
             (171.0, 57.0, 19.5, 33.3),          # DDR3
             (150.0, 90.6, 49.5, 31.2),          # USB
             (1.5, 122.0, 196.5, 18.5),          # PMU row 1
             (1.5, 140.8, 177.8, 18.7),          # PMU row 2
             (179.5, 141.0, 19.5, 18.3),         # synth
             (134.0, 162.5, 65.0, 17.0),         # bench clocks
             (2.0, 52.8, 19.0, 31.5),            # drivers
             (46.8, 17.0, 38.0, 7.6),            # control band
             (46.8, 114.2, 38.0, 7.7)]           # reference band
    labels = [('RAILS  8 x LT3080 set by DAC, 0.2 R shunt, INA226 monitor, INA301 trip', 8.5, 15.1, 1.0, 0, 'F', 'l'),
              ('RAILS  shunt, caps, INA301 trip (under the regulators)', 8.5, 17.3, 1.0, 0, 'B', 'l'),
              ('POWER  12 V in, +7 V 5 A rails, +5V5 / +3V3 / +2V5 / +1V5 / +1V2 bucks, -10 V, +12V_A', 121.0, 26.5, 0.8, 0, 'F', 'l'),
              ('FPGA  Lattice ECP5-5G LFE5UM5G-85F caBGA554', 127.5, 30.5, 1.0, 0, 'F', 'l'),
              ('config flash, JTAG, 100 MHz + 156.25 MHz LVDS, LEDs, buttons', 127.5, 32.3, 0.8, 0, 'F', 'l'),
              ('FPGA decoupling', 150.0, 30.5, 1.0, 0, 'B', 'c'),
              ('PMOD A', 186.0, 30.3, 0.8, 0, 'F', 'l'), ('PMOD B', 186.0, 48.1, 0.8, 0, 'F', 'l'),
              ('DDR3  MT41K256M16  512 MB', 170.2, 74.0, 1.0, 90, 'F', 'c'),
              ('USB  FT2232H + FT601', 150.5, 92.0, 0.8, 0, 'F', 'l'),
              ('PMU  21 x AD5522, one channel per land; TMUX1108 + ADS8866 ADC chain on the back', 2.5, 161.0, 1.0, 0, 'F', 'l'),
              ('PMU  mux + ADC under each AD5522', 2.5, 161.0, 1.0, 0, 'B', 'l'),
              ('CLOCKS  REF IN / CLK OUT / TRIG IN / TRIG OUT', 134.5, 168.5, 1.0, 0, 'F', 'l'),
              ('SYNTH  Si5351A', 180.0, 143.0, 0.8, 0, 'F', 'l'),
              ('DRIVERS', 2.5, 54.0, 1.0, 0, 'F', 'l'), ('ULN2803 + heater', 2.5, 55.3, 0.8, 0, 'F', 'l'),
              ('CONTROL: DACs, ADC', cx + 4.5, cy - RING_R + 6.1, 0.8, 0, 'F', 'l'),
              ('PMU REF  REF5050', cx - 18.5, cy + RING_R - 6.7, 0.8, 0, 'F', 'l'),
              ('SUPPLY CELLS  relay + TMUX1119 + discharge FET, 2 per side', cx - 18.5, cy + RING_R - 0.9, 0.8, 0, 'F', 'l'),
              ('DUT  LGA-100 COB in clamshell socket (placeholder footprint)', cx, cy - 17.0, 0.8, 0, 'F', 'c'),
              ('NTC under the socket', cx, cy - 17.0, 0.8, 0, 'B', 'c')]
    for side in 'FB':
        labels += [('PIN CELLS', cx - 18.8, cy - 24.0, 1.0, 90, side, 'c'), ('PIN CELLS', cx + 18.8, cy + 24.0, 1.0, 90, side, 'c'),
                   ('PIN CELLS', cx - 24.0, cy + 18.8, 1.0, 0, side, 'c'), ('PIN CELLS', cx + 24.0, cy - 18.8, 1.0, 0, side, 'c')]
        labels += [('FAST CELL / MEMS', cx + sx * 42.2, cy + sy * 50.2, 0.8, 0, side, 'c') for sx in (-1, 1) for sy in (-1, 1)]
    for s, sgn in SLOTS[::2]:
        x, y = ring_xy(s, sgn * 20.1, 40.0)
        labels.append(('MCP23S17 EXPANDERS', x, y, 0.8, 0 if s in 'LR' else 90, 'F', 'c'))
    return boxes, labels


def stats(d, parts):
    nets = Counter()
    for p in parts:
        for n in p['nets'].values():
            if n:
                nets[n] += 1
    single = [n for n, c in nets.items() if c == 1]
    return dict(parts=len(parts), nets=len(nets), single_pin_nets=single,
                by_prefix=Counter(''.join(ch for ch in p['ref'] if ch.isalpha()) for p in parts))


if __name__ == '__main__':
    hl.write_libs(check=False)
    d = build()
    parts = d.expand()
    s = stats(d, parts)
    print(f"{s['parts']} parts, {s['nets']} nets, {len(d.instances)} sheet instances, {d.n_exp} expanders "
          f"({len(d.exp_lines)} lines), cells per side {d.side_counts}")
    print('by prefix', dict(s['by_prefix']))
    print('single-pin nets', len(s['single_pin_nets']), sorted(s['single_pin_nets'])[:40])
    for what, n in d.templates['fpga'].budget:
        print(f'  FPGA: {n:3d}  {what}')
