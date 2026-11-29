"""The combined tester: boards/mezz70-ice40-charz-bringup (4 layers, 132 x 70 mm), schematic first.

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/charz_bringup_board.py [--route] [--no-render]

One board for both jobs that lga_tests split over two boards (design notes and decisions: boards/<proj>/PLAN.md):

- **Bring-up of any wafer.space die on the mezzanine COB** (lga_tests breakouts/mezz70-ice40-bringup, docs/bringup.html):
  all 56 signal contacts reach the iCE40HX4K through 100 ohm, two switched and monitored 3.3 V die rails, FT2232H on
  USB-C, Pmod, LEDs, button.  That board's sheets are kept whole and shifted 32 mm right (instance frame DX).
- **Characterization of the gf803 FPGA die** (dies/fpga/PLAN.md section 6 / section 11, lga_tests
  breakouts/mezz70-ice40-charz-tester): an analog island on the new left strip -- bias DAC and buffers (VG, VD, VS),
  a switched and monitored die AVDD, the VS current monitor, a mini-SMU on FORCE / SENSE (OPA392 TIA, guarded TMUX1112
  ranges, ADS1220 on a REF5040), a 16 MHz TCXO and a TMP117.  Every die-facing analog output stays at or below
  DUT_IO = 3.3 V (dies/fpga/PLAN.md F2), so the old 4.5 V AVDD and 0-4.5 V bias range are gone.
- **The six analog-capable contacts** (12-15: AVDD VG VD VS on the charz die, inputs[11..8] on the template, TT analog
  pins; 28-29: SENSE FORCE, analog[1..0] on the template, ui_7 / ui_6 on the TT layout) reach either side: 12-15 through
  SPDTs (74LVC1G3157; TS5A3159A for VS's current; power-on: island), 28-29 hard-wired to the SMU with a guarded series T-switch (TMUX1112) to the
  FPGA, so the pA path has no switch in it.  The FPGA side of all six keeps the bring-up board's net names and pins.

Built on lga_tests/tools/lga/bringup_board.py (commit a110e3b): the design is data (harness_design), harness_sch draws
it as a hierarchical schematic of KiCad library symbols, the board is placed from the same expansion, so kicad-cli's
schematic parity passes.  Routing is off by default (--route runs the boards repo pipeline, hours).  Writes the
.kicad_sch files, the .kicad_pcb / .kicad_pro / .kicad_dru, lib/, renders/ (ERC, DRC with parity, netlist, views),
gateware/pins.pcf, facts.json and README.md in boards/<proj>/.
"""
import csv
import glob
import json
import os
import shutil
import subprocess
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbnew  # noqa: E402
from pcbnew import FromMM, ToMM, VECTOR2I  # noqa: E402
from common import KI_3D, KICAD_CLI, REPO  # noqa: E402

PROJ = 'mezz70-ice40-charz-bringup'
OUT = os.path.join(REPO, PROJ)
LIB = 'Tester'
DATE = '2026-11-28'
GEN = 'boards/gen/charz_bringup_board.py'

import harness_lib as hl  # noqa: E402
hl.configure(PROJ, OUT, LIB)
import harness_sch as hs  # noqa: E402
hs.configure(PROJ, OUT, DATE, GEN)
import harness_data as hd  # noqa: E402
import harness_design as hdn  # noqa: E402
import harness_board as hb  # noqa: E402
import simple_tester as st  # noqa: E402

# QOD tied to VOUT is one of TI's three documented uses (quick output discharge); the library types QOD open collector
hl.PIN_TYPE_OVERRIDE['Power_Management:TPS22917DBV'] = {'QOD': 'passive'}

DX = 32.0                                # the analog island's strip: the bring-up board's sheets sit at x + DX
W, H = 100.0 + DX, 70.0
FX, FY = 56.0, 32.0                      # iCE40 centre       } bring-up frame (template coordinates of the sheets
TX, TY = 82.0, 22.0                      # FT2232H centre     }  instanced at (DX, 0)); board x = this + DX
JX, JY = 18.0, 32.0                      # J1, the COB receptacle
HOLES = [(3.5, 3.5), (W - 3.5, 3.5), (3.5, H - 3.5), (W - 3.5, H - 3.5)]      # board frame
ISLAND_X = 42.0                          # In2 is GND west of this line (under the island), +3V3 east of it
GUARD_BOX = (25.0, 36.6, 43.0, 47.0)     # the SMU front end, board frame: GUARD poured on F.Cu here after routing
PAD_CSV = os.path.join(REPO, 'reference', 'partition', 'die_pads.csv')        # /pad_N -> template pad name (1 x 1)

R0603, C0603 = 'Resistor_SMD:R_0603_1608Metric', 'Capacitor_SMD:C_0603_1608Metric'
C0805, R1206, C1206 = 'Capacitor_SMD:C_0805_2012Metric', 'Resistor_SMD:R_1206_3216Metric', 'Capacitor_SMD:C_1206_3216Metric'
R0805 = 'Resistor_SMD:R_0805_2012Metric'
FP_LED, FP_FB, FP_FUSE = 'LED_SMD:LED_0603_1608Metric', 'Inductor_SMD:L_0603_1608Metric', 'Fuse:Fuse_1206_3216Metric'
SOT236, SOT235, SOT23 = 'Package_TO_SOT_SMD:SOT-23-6', 'Package_TO_SOT_SMD:SOT-23-5', 'Package_TO_SOT_SMD:SOT-23'
TSSOP16, MSOP10 = 'Package_SO:TSSOP-16_4.4x5mm_P0.65mm', 'Package_SO:MSOP-10_3x3mm_P0.5mm'
SYM = dict(R='Device:R_Small', C='Device:C_Small', FB='Device:FerriteBead_Small', F='Device:Fuse_Small',
           LED='Device:LED_Small')
RECEPT = f'{LIB}:{st.RECEPT_FP}'

# ---------------------------------------------------------------- contacts
# The six analog-capable contacts, read from lga_tests' 1 x 1 pad map (die_pads.csv) and checked in check_pads():
# contact -> (net on J1, the charz die's pad, its template name)
ANALOG = {12: 'DIE_AVDD', 13: 'DIE_VG', 14: 'DIE_VD', 15: 'DIE_VS', 28: 'SENSE', 29: 'FORCE'}
ANALOG_PAD = {12: 'inputs[11]', 13: 'inputs[10]', 14: 'inputs[9]', 15: 'inputs[8]', 28: 'analog[1]', 29: 'analog[0]'}
# island-side nets of the SPDT contacts (switch B1); the FPGA side (B2) keeps the bring-up name DUT_P<pad>
SWITCH_OF = {12: '74LVC1G3157', 13: '74LVC1G3157', 14: '74LVC1G3157',
             15: 'TS5A3159A (force) + 74LVC1G3157 (Kelvin sense)', 28: 'TMUX1112 T-switch', 29: 'TMUX1112 T-switch'}
SPDT = {12: ('AVDD_MON', 'MODE_AVDD'), 13: ('VG_ISL', 'MODE_VG'), 14: ('VD_ISL', 'MODE_VD'), 15: ('VS_MON', 'MODE_VS')}

# ---------------------------------------------------------------- FPGA pins
# the bring-up board's plan (simple_tester.py) plus SI/WU, the TCXO in place of the 12 MHz oscillator, and the
# island's seven lines on spare bank-1 pins (bank 1 = the right side, 73 at its bottom end)
OTHER = dict(st.OTHER)
OTHER[93] = 'CLK_REF'
FPGA_EXTRA = {91: 'FIFO_SIWU'}
ISLAND_IO = {73: 'ADC_SCLK', 74: 'ADC_DIN', 75: 'ADC_DOUT', 76: 'ADC_CS', 78: 'AVDD_EN', 79: 'VS_CLAMP',
             80: 'ALERT_AN'}
BUDGET = [('DUT signals (100 Ω)', len(st.DUT_PINS)), ('FT2232H channel B (+ SI/WU)', len(st.FIFO) + 1),
          ('Configuration SPI', len(st.FPGA_SPI)), ('Clock (TCXO)', 1), ('Rail control (core, I/O)', 6),
          ('Analog island (ADC SPI, AVDD_EN, VS_CLAMP, ALERT_AN)', len(ISLAND_IO)), ('LEDs and button', 5),
          ('Pmod', 8)]

SETTLE = {}                              # ref -> axis: slide along it until the courtyard is clear (decoupling)
# ref -> (dx, dy) mm after settling (the bring-up board's moves for ground-via room, 2026-11-24; same refs here
# because the dut / fpga / usb sheets are unchanged and numbered first)
NUDGE = {'C34': (0.0, -0.4), 'C36': (-0.4, -0.4), 'C35': (0.0, 0.4), 'C12': (-0.8, 0.0)}


# ---------------------------------------------------------------- helpers (as bringup_board.py)

class Refs:
    """Designators, numbered per prefix across all sheets; U1 (FPGA), U2 (FT2232H), J1-J3, H1-H4 are given by name."""

    def __init__(self):
        self.n = Counter(U=2, J=3, H=4)

    def __call__(self, prefix):
        self.n[prefix] += 1
        return f'{prefix}{self.n[prefix]}'


REF = Refs()


def G(net):
    return '=' + net


def fixed(t, ref, value, sym, fp, nets, x, y, rot=0, side='F'):
    """A part whose nets are given by pin number (every pin of the symbol must be in `nets`; None = no connect)."""
    p = t.add(ref, value, sym, fp, {}, x=x, y=y, rot=rot, side=side)
    p.pins = {'__fixed__': None}
    p.nets = {str(k): v for k, v in nets.items()}
    return p


def two(t, kind, a, b, value, x, y, rot=0, side='F', fp=None, settle=None):
    """R / C / FB / fuse between a (pin 1) and b (pin 2); LED: a = anode, b = cathode."""
    prefix = {'R': 'R', 'C': 'C', 'FB': 'FB', 'F': 'F', 'LED': 'D'}[kind]
    fp = fp or {'R': R0603, 'C': C0603, 'FB': FP_FB, 'F': FP_FUSE, 'LED': FP_LED}[kind]
    ref = REF(prefix)
    nets = {1: b, 2: a} if kind == 'LED' else {1: a, 2: b}         # LED_Small: pin 1 K, pin 2 A
    fixed(t, ref, value, SYM[kind], fp, nets, x, y, rot, side)
    if settle:
        SETTLE[ref] = settle
    return ref


def flag(t, net):
    t.add(REF('#FLG'), net.lstrip('='), 'power:PWR_FLAG', '', {'1': net})


def qfp_pad(n, per_side, row, rot=0):
    """Pad n of a QFP (0.5 mm pitch), package frame, x right / y down: pin 1 at the top of the left side."""
    side, i = divmod(n - 1, per_side)
    off = -(per_side - 1) * 0.25 + 0.5 * i
    x, y = [(-row, off), (off, row), (row, -off), (-off, -row)][side]
    return (-x, -y) if rot == 180 else (x, y)


def near(t, chip, n, inward, kind, a, b, value, along=0.0, side='B', fp=None):
    """A two-pin part `inward` mm from pad n of `chip` towards its centre, lying along the chip's edge."""
    cx, cy, per, row, rot = chip
    px, py = qfp_pad(n, per, row, rot)
    if abs(px) > abs(py):
        x, y, r, ax = cx + px - (inward if px > 0 else -inward), cy + py + along, 90, 'y'
    else:
        x, y, r, ax = cx + px + along, cy + py - (inward if py > 0 else -inward), 0, 'x'
    return two(t, kind, a, b, value, x, y, r, side, fp, settle=ax)


ICE = (FX, FY, 36, 10.66, 0)
FTDI = (TX, TY, 16, 5.67, 180)


# ---------------------------------------------------------------- symbols of the project library

# pin tables of the parts KiCad's library lacks; checked against the data sheets before an order (PLAN.md)
OPA392 = [(1, 'OUT', 'output'), (2, 'V-', 'power_in'), (3, '+IN', 'input'), (4, '-IN', 'input'), (5, 'V+', 'power_in')]
TMUX1112 = [(1, 'SEL1', 'input'), (2, 'D1', 'passive'), (3, 'S1', 'passive'), (4, 'NC', 'no_connect'),
            (5, 'GND', 'power_in'), (6, 'S4', 'passive'), (7, 'D4', 'passive'), (8, 'SEL4', 'input'),
            (9, 'SEL3', 'input'), (10, 'D3', 'passive'), (11, 'S3', 'passive'), (12, 'NC', 'no_connect'),
            (13, 'VDD', 'power_in'), (14, 'S2', 'passive'), (15, 'D2', 'passive'), (16, 'SEL2', 'input')]
TMUX_CH = {1: (1, 2, 3), 2: (16, 15, 14), 3: (9, 10, 11), 4: (8, 7, 6)}   # channel -> (SEL, D, S) pin numbers (SCDS408C)


def tmux_nets(channels):
    """TMUX1112 nets by channel: {ch: (sel, d, s)} -> {pin: net}; NC pins open, supply on 13 / 5."""
    out = {4: None, 12: None, 5: G('GND'), 13: G('+5V0A')}
    for ch, nets in channels.items():
        for pin, net in zip(TMUX_CH[ch], nets):
            out[pin] = net
    assert len(out) == 16, out
    return out


TS5A3159A = [(1, 'NO', 'passive'), (2, 'GND', 'power_in'), (3, 'NC', 'passive'), (4, 'COM', 'passive'),
             (5, 'V+', 'power_in'), (6, 'IN', 'input')]           # SCDS200F; NC = normally closed (IN low)
TMP117 = [(1, 'SCL', 'input'), (2, 'GND', 'power_in'), (3, 'ALERT', 'open_collector'), (4, 'ADD0', 'input'),
          (5, 'V+', 'power_in'), (6, 'SDA', 'bidirectional'), (7, 'EP', 'passive')]


def tester_symbols(contact_names):
    p = hd.INA226
    ina = hl.box_symbol('INA226', [('', hl.by_num(p, (10, 9, 8, 6, 7)), hl.by_num(p, (2, 1, 4, 5, 3)))],
                        footprint=MSOP10,
                        desc='Current / voltage / power monitor, 16-bit, I2C, 36 V bus, 2.5 uV LSB, VSSOP-10',
                        keywords='current sense monitor i2c', datasheet='https://www.ti.com/lit/ds/symlink/ina226.pdf')
    left = [(str(k), contact_names[k], 'passive') for k in range(1, 36)]
    right = [(str(k), contact_names[k], 'passive') for k in range(36, 71)] + [('MP', 'MP', 'passive')]
    rec = hl.box_symbol('Mezz70_Receptacle', [('', left, right)], ref='J', value='HC-PBB40C-70DS-0.4V-1.5-02',
                        footprint=RECEPT,
                        desc='70-pin 0.4 mm board-to-board receptacle for the wafer.space mezzanine COB; pin k mates '
                             'the COB plug contact k (pad names as on the reference COB)',
                        keywords='mezzanine board-to-board receptacle')
    opa = hl.box_symbol('OPA392', [('', hl.by_num(OPA392, (3, 4)), hl.by_num(OPA392, (1, 5, 2)))], footprint=SOT235,
                        desc='e-trim CMOS op-amp, 10 fA bias, rail-to-rail I/O, 1.7-5.5 V, SOT-23-5 (DBV)',
                        keywords='opamp low bias electrometer', datasheet='https://www.ti.com/lit/ds/symlink/opa392.pdf')
    tmux = hl.box_symbol('TMUX1112', [('', hl.by_num(TMUX1112, (3, 14, 11, 6, 1, 16, 9, 8)),
                                       hl.by_num(TMUX1112, (2, 15, 10, 7, 13, 5, 4, 12)))], footprint=TSSOP16,
                         desc='Quad SPST precision switch, 5 V, low leakage, on when SELx is high, TSSOP-16 (PW)',
                         keywords='analog switch spst low leakage',
                         datasheet='https://www.ti.com/lit/ds/symlink/tmux1112.pdf')
    tmp = hl.box_symbol('TMP117', [('', hl.by_num(TMP117, (5, 2, 7)), hl.by_num(TMP117, (1, 6, 3, 4)))],
                        footprint='Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm',
                        desc='Digital temperature sensor, +/-0.1 C, I2C, WSON-6 (DRV)', keywords='temperature i2c',
                        datasheet='https://www.ti.com/lit/ds/symlink/tmp117.pdf')
    ts = hl.box_symbol('TS5A3159A', [('', hl.by_num(TS5A3159A, (4, 6, 5, 2)), hl.by_num(TS5A3159A, (3, 1)))],
                       footprint=SOT236, desc='SPDT analog switch, 0.9 ohm, 1.65-5.5 V, IN low: NC to COM, SOT-23-6 (DBV)',
                       keywords='analog switch spdt', datasheet='https://www.ti.com/lit/ds/symlink/ts5a3159a.pdf')
    return {'INA226': ina, 'Mezz70_Receptacle': rec, 'OPA392': opa, 'TMUX1112': tmux, 'TMP117': tmp, 'TS5A3159A': ts}


# ---------------------------------------------------------------- the bring-up board's sheets (frame: + DX)

def t_dut(d, sig):
    t = d.tpl('dut', 'DUT: COB receptacle, 56 x 100 ohm')
    nets = {k: G('GND') for k in st.MEZZ_GND}
    nets.update({k: G('DUT_IO') for k in st.MEZZ_IO})
    nets.update({k: G('DUT_CORE') for k in st.MEZZ_CORE})
    nets.update({k: G('DUT_AUX') for k in st.MEZZ_AUX})
    nets.update({k: G('DUT_' + sig[k]) for k in st.MEZZ_SIG})
    nets.update({k: G(n) for k, n in ANALOG.items()})           # the six reach the arrays through sheet amode
    nets['MP'] = G('GND')
    fixed(t, 'J1', 'HC-PBB40C-70DS-0.4V-1.5-02', f'{LIB}:Mezz70_Receptacle', RECEPT, nets, JX, JY)
    for k, net in sorted([(k, 'DUT_CORE') for k in st.MEZZ_CORE] + [(k, 'DUT_IO') for k in st.MEZZ_IO] +
                         [(k, 'DUT_AUX') for k in st.MEZZ_AUX]):
        cx, cy = st.contact_xy(k)
        two(t, 'C', G(net), G('GND'), '100n', JX + (3.2 if cx > 0 else -3.2), JY + cy, 90, 'B', settle='y')
    two(t, 'C', G('DUT_CORE'), G('GND'), '10u', JX + 6.0, JY, 90, 'B', C0805, settle='y')
    two(t, 'C', G('DUT_IO'), G('GND'), '10u', JX - 6.0, JY, 90, 'B', C0805, settle='y')
    fixed(t, REF('JP'), 'AUX: core / I/O', 'Jumper:SolderJumper_3_Bridged12',
          'Jumper:SolderJumper-3_P1.3mm_Bridged12_RoundedPad1.0x1.5mm',
          {1: G('DUT_CORE'), 2: G('DUT_AUX'), 3: G('DUT_IO')}, JX, JY + 11.0, 0, 'B')
    order = [k for _, k in st.DUT_ORDER]
    y0 = JY - 6.5 * 2.7
    for i in range(14):
        n = {}
        for j, k in enumerate(order[4 * i:4 * i + 4]):
            n[1 + j] = G('DUT_' + sig[k])
            n[8 - j] = G('FPGA_' + sig[k])
        fixed(t, REF('RN'), '4x100', 'Device:R_Pack04', 'Resistor_SMD:R_Array_Convex_4x0402', n, 33.0, y0 + 2.7 * i)
    for net in ('DUT_CORE', 'DUT_IO', 'DUT_AUX'):
        flag(t, G(net))
    return t


def fpga_nets(sig):
    n = {}
    for net, pins in st.FPGA_PWR.items():
        n.update({p: G(net) for p in pins})
    n.update({p: G(v) for p, v in st.FPGA_SPI.items()})
    n.update({p: G(v) for p, v in st.FIFO.items()})
    n.update({p: G(v) for p, v in OTHER.items()})
    n.update({p: G(v) for p, v in FPGA_EXTRA.items()})
    n.update({p: G(v) for p, v in ISLAND_IO.items()})
    n.update({p: G('FPGA_' + sig[k]) for p, k in st.DUT_ORDER})
    for pin in hl.symbol_pins('FPGA_Lattice:ICE40HX4K-TQ144'):
        n.setdefault(int(pin['num']), None)          # spare I/O, NC, VPP_FAST: open
    return n


def t_fpga(d, sig):
    t = d.tpl('fpga', 'FPGA: iCE40HX4K, flash, 16 MHz TCXO')
    fixed(t, 'U1', 'iCE40HX4K-TQ144', 'FPGA_Lattice:ICE40HX4K-TQ144', 'Package_QFP:TQFP-144_20x20mm_P0.5mm',
          fpga_nets(sig), FX, FY)
    for p in st.FPGA_PWR['+1V2']:
        near(t, ICE, p, 4.0, 'C', G('+1V2'), G('GND'), '100n')
    for p in st.FPGA_PWR['+3V3']:
        near(t, ICE, p, 4.0, 'C', G('+3V3'), G('GND'), '100n')
    two(t, 'C', G('+1V2'), G('GND'), '10u', FX - 2.2, FY, 90, 'B', C0805, settle='x')
    two(t, 'C', G('+3V3'), G('GND'), '10u', FX + 2.2, FY, 90, 'B', C0805, settle='x')
    for pll, pin in (('VCCPLL0', 54), ('VCCPLL1', 126)):
        near(t, ICE, pin, 6.5, 'R', G('+1V2'), G(pll), '100', along=-3.3)
        near(t, ICE, pin, 6.5, 'C', G(pll), G('GND'), '100n', along=0.0)
        near(t, ICE, pin, 6.5, 'C', G(pll), G('GND'), '10u', along=3.3)
        flag(t, G(pll))
    two(t, 'R', G('CDONE'), G('+3V3'), '10k', 60.5, 47.6, 90)
    two(t, 'R', G('CRESET'), G('+3V3'), '10k', 62.3, 47.6, 90)
    fixed(t, REF('U'), 'W25Q32JVSS', 'Memory_Flash:W25Q32JVSS', 'Package_SO:SOIC-8_5.3x5.3mm_P1.27mm',
          {1: G('SPI_SS'), 2: G('SPI_MISO'), 3: G('+3V3'), 4: G('GND'), 5: G('SPI_MOSI'), 6: G('SPI_SCK'),
           7: G('+3V3'), 8: G('+3V3')}, 68.0, 50.0)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 74.0, 47.5, 90)
    two(t, 'R', G('SPI_SS'), G('+3V3'), '10k', 66.0, 55.0, 0)
    # 16 MHz TCXO on GBIN3 (pin 93), the time base of every count (charz die); 16 x 25 / 4 = 100 MHz in the PLL.
    # Same footprint and pinout as the bring-up board's 12 MHz oscillator (1 enable, 2 GND, 3 out, 4 VDD)
    fixed(t, REF('X'), '16MHz TCXO', 'Oscillator:ASE-xxxMHz', 'Oscillator:Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm',
          {1: G('+3V3'), 2: G('GND'), 3: G('CLK_REF'), 4: G('+3V3')}, 71.5, 36.0)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 71.5, 39.5, 0)
    return t


def t_usb(d):
    t = d.tpl('usb', 'USB: FT2232HL on USB-C')
    ft = {'GND': G('GND'), 'AGND': G('GND'), 'TEST': G('GND'), 'OSCI': 'osci', 'OSCO': 'osco', 'VPHY': 'vphy',
          'VPLL': 'vpll', 'REF': 'ref', 'DM': G('USB_DM'), 'DP': G('USB_DP'), 'VCORE': 'vcore', 'VREGOUT': 'vcore',
          'VREGIN': G('+3V3'), 'VCCIO': G('+3V3'), '~{RESET}': 'ft_rst',
          'ADBUS0': G('SPI_SCK'), 'ADBUS1': G('SPI_MOSI'), 'ADBUS2': G('SPI_MISO'), 'ADBUS4': G('SPI_SS'),
          'ADBUS6': G('CDONE'), 'ADBUS7': G('CRESET'),
          'BCBUS0': G('FIFO_RXF'), 'BCBUS1': G('FIFO_TXE'), 'BCBUS2': G('FIFO_RD'), 'BCBUS3': G('FIFO_WR'),
          'BCBUS4': G('FIFO_SIWU'), 'EEDATA': 'eedata', 'EECLK': 'eeclk', 'EECS': 'eecs'}
    ft.update({f'BDBUS{i}': G(f'FIFO_D{i}') for i in range(8)})
    nc = ['ADBUS3', 'ADBUS5', '~{SUSPEND}', '~{PWREN}', 'BCBUS5', 'BCBUS6', 'BCBUS7'] + [f'ACBUS{i}' for i in range(8)]
    t.add('U2', 'FT2232HL', 'Interface_USB:FT2232HL', 'Package_QFP:LQFP-64_10x10mm_P0.5mm', ft, nc=nc,
          x=TX, y=TY, rot=180)
    for p in (20, 31, 42, 56, 50):
        near(t, FTDI, p, 2.6, 'C', G('+3V3'), G('GND'), '100n')
    for p in (12, 37, 64):
        near(t, FTDI, p, 2.6, 'C', 'vcore', G('GND'), '100n')
    near(t, FTDI, 4, 2.6, 'C', 'vphy', G('GND'), '100n')
    near(t, FTDI, 9, 2.6, 'C', 'vpll', G('GND'), '100n')
    near(t, FTDI, 4, 4.6, 'FB', G('+3V3'), 'vphy', '600R')
    near(t, FTDI, 9, 4.6, 'FB', G('+3V3'), 'vpll', '600R')
    two(t, 'C', 'vcore', G('GND'), '4u7', TX - 1.4, TY, 90, 'B', settle='x')
    two(t, 'C', G('+3V3'), G('GND'), '4u7', TX + 1.4, TY, 90, 'B', settle='x')
    two(t, 'R', 'ref', G('GND'), '12k 1%', TX, TY - 2.8, 0, 'B', settle='x')
    two(t, 'R', 'ft_rst', G('+3V3'), '10k', TX, TY + 2.8, 0, 'B', settle='x')
    fixed(t, REF('Y'), '12MHz', 'Device:Crystal_GND24', 'Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm',
          {1: 'osci', 2: G('GND'), 3: 'osco', 4: G('GND')}, 93.5, 27.5)
    two(t, 'C', 'osci', G('GND'), '18p', 92.0, 31.5, 90)
    two(t, 'C', 'osco', G('GND'), '18p', 95.0, 31.5, 90)
    t.add(REF('U'), '93LC56B', 'Memory_EEPROM:93LCxxB', 'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm',
          {'CS': 'eecs', 'SCLK': 'eeclk', 'DI': 'eedata', 'DO': 'eedo', 'GND': G('GND'), 'NC': None,
           'VCC': G('+3V3')}, x=86.0, y=33.0)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 86.0, 37.5, 0)
    two(t, 'R', 'eedo', 'eedata', '2k2', 82.5, 41.0, 90)
    for i, net in enumerate(('eecs', 'eeclk', 'eedata')):
        two(t, 'R', net, G('+3V3'), '10k', 84.5 + 2.0 * i, 41.0, 90)
    t.add('J2', 'USB-C', 'Connector:USB_C_Receptacle_USB2.0_16P', 'Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12',
          {'GND': G('GND'), 'VBUS': G('VBUS'), 'CC1': 'cc1', 'CC2': 'cc2', 'D+': G('USB_DP'), 'D-': G('USB_DM'),
           'SBU1': None, 'SBU2': None, 'SHIELD': G('GND')}, x=W - DX - 4.0, y=13.0, rot=90)
    two(t, 'R', 'cc1', G('GND'), '5k1', 88.5, 4.5, 0)
    two(t, 'R', 'cc2', G('GND'), '5k1', 88.5, 6.5, 0)
    two(t, 'C', G('VBUS'), G('GND'), '10u', 84.0, 6.0, 90, fp=C0805)
    # 750 mA hold (bring-up board: 500 mA): the island adds about 100 mA at full VS load
    two(t, 'F', G('VBUS'), G('+5V'), '750mA', 79.5, 10.5, 90)
    fixed(t, REF('U'), 'USBLC6-2SC6', 'Power_Protection:USBLC6-2SC6', SOT236,
          {1: G('USB_DP'), 6: G('USB_DP'), 3: G('USB_DM'), 4: G('USB_DM'), 5: G('+5V'), 2: G('GND')}, 94.5, 21.5)
    for net in ('vphy', 'vpll', G('VBUS')):
        flag(t, net)
    return t


def t_power(d):
    t = d.tpl('power', 'Power: 3.3 V and 1.2 V')
    t.add(REF('U'), 'AMS1117-3.3', 'Regulator_Linear:AMS1117-3.3', 'Package_TO_SOT_SMD:SOT-223-3_TabPin2',
          {'GND': G('GND'), 'VO': G('+3V3'), 'VI': G('+5V')}, x=90.5, y=58.0)
    two(t, 'C', G('+5V'), G('GND'), '10u', 84.0, 55.5, 90, fp=C0805)
    two(t, 'C', G('+3V3'), G('GND'), '22u', 84.0, 60.0, 90, fp=C0805)
    t.add(REF('U'), 'AP2112K-1.2', 'Regulator_Linear:AP2112K-1.2', SOT235,
          {'VIN': G('+3V3'), 'GND': G('GND'), 'EN': G('+3V3'), 'NC': None, 'VOUT': G('+1V2')}, x=78.0, y=50.0)
    two(t, 'C', G('+3V3'), G('GND'), '1u', 76.5, 54.0, 90)
    two(t, 'C', G('+1V2'), G('GND'), '1u', 79.5, 54.0, 90)
    two(t, 'R', G('+3V3'), 'pwr_led', '1k', 86.0, 67.2, 0)
    two(t, 'LED', 'pwr_led', G('GND'), 'green', 90.0, 67.2, 0)
    for net in (G('GND'), G('+5V')):
        flag(t, net)
    return t


def t_rails(d):
    t = d.tpl('rails', 'DUT rails: switch + INA226, x2; board temperature')
    for kind, x0, addr in (('CORE', 7.0, G('GND')), ('IO', 19.5, G('+3V3'))):
        y0, k = 47.0, kind.lower()
        fixed(t, REF('U'), 'TPS22918DBV', 'Power_Management:TPS22917DBV', SOT236,
              {1: G('+3V3'), 2: G('GND'), 3: G(f'{kind}_EN'), 4: f'ct_{k}', 5: f'sw_{k}', 6: f'sw_{k}'},
              x0 + 3.0, y0 + 3.0)
        two(t, 'R', f'sw_{k}', G(f'DUT_{kind}'), '0.5 1%', x0 + 9.5, y0 + 3.0, 90, fp=R1206)
        t.add(REF('U'), 'INA226', f'{LIB}:INA226', MSOP10,
              {'A1': G('GND'), 'A0': addr, '~{ALERT}': G(f'ALERT_{kind}'), 'SDA': G('SDA'), 'SCL': G('SCL'),
               'VS': G('+3V3'), 'GND': G('GND'), 'VBUS': G(f'DUT_{kind}'), 'IN-': G(f'DUT_{kind}'),
               'IN+': f'sw_{k}'}, x=x0 + 6.0, y=y0 + 10.5)
        two(t, 'C', G('+3V3'), G('GND'), '1u', x0 + 1.2, y0 + 6.6, 90)
        two(t, 'C', f'ct_{k}', G('GND'), '1n', x0 + 3.0, y0 + 6.6, 90)
        two(t, 'R', G(f'{kind}_EN'), G('GND'), '4k7', x0 + 1.2, y0 + 14.5, 90)
        two(t, 'R', G(f'ALERT_{kind}'), G('+3V3'), '10k', x0 + 3.0, y0 + 14.5, 90)
        two(t, 'C', G('+3V3'), G('GND'), '100n', x0 + 6.0, y0 + 14.0, 0)
    two(t, 'R', G('SCL'), G('+3V3'), '4k7', 30.0, 57.5, 90)
    two(t, 'R', G('SDA'), G('+3V3'), '4k7', 30.0, 61.0, 90)
    for net, x in (('DUT_CORE', 12.0), ('DUT_IO', 16.0), ('GND', 20.0)):
        t.add(REF('TP'), net, 'Connector:TestPoint', 'TestPoint:TestPoint_Pad_1.5x1.5mm', {'1': G(net)},
              x=x, y=66.2)
    # board temperature beside the COB (charz die: every record logs it), TMP117 at I2C 0x48 (ADD0 to GND)
    fixed(t, REF('U'), 'TMP117', f'{LIB}:TMP117', 'Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm',
          {1: G('SCL'), 2: G('GND'), 3: None, 4: G('GND'), 5: G('+3V3'), 6: G('SDA'), 7: G('GND')}, 15.5, 42.8)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 18.1, 42.8, 90)
    return t


def t_io(d):
    t = d.tpl('io', 'User I/O: LEDs, button, Pmod')
    for i in range(4):
        x = 64.5 + 2.4 * i
        two(t, 'LED', f'led{i + 1}_a', G('GND'), 'LED', x, 60.0, 90)
        two(t, 'R', G(f'LED{i + 1}'), f'led{i + 1}_a', '1k', x, 63.6, 90)
    t.add(REF('SW'), 'button', 'Switch:SW_Push', 'Button_Switch_SMD:SW_SPST_TL3342', {'1': G('BTN'), '2': G('GND')},
          x=77.5, y=62.0)
    two(t, 'R', G('BTN'), G('+3V3'), '10k', 77.5, 67.0, 0)
    pm = {}
    for k in range(1, 7):                        # odd pads: Pmod pins 1-6, even pads: 7-12
        pm[2 * k - 1] = G({5: 'GND', 6: '+3V3'}.get(k, f'PMOD{k}'))
        pm[2 * k] = G({11: 'GND', 12: '+3V3'}.get(k + 6, f'PMOD{k + 6}'))
    fixed(t, 'J3', 'Pmod', 'Connector_Generic:Conn_02x06_Odd_Even',
          'Connector_PinHeader_2.54mm:PinHeader_2x06_P2.54mm_Horizontal', pm, 60.0 - 6.35, 5.2, 90)
    for i, (x, y) in enumerate(HOLES):           # board corners, written in this sheet's frame
        t.add(f'H{i + 1}', 'M3', 'Mechanical:MountingHole', 'MountingHole:MountingHole_3.2mm_M3', {}, x=x - DX, y=y)
    return t


# ---------------------------------------------------------------- the analog island (frame 0: board coordinates)

def ic(t, value, sym, fp, nets, x, y, rot=0, side='F', prefix='U'):
    return fixed(t, REF(prefix), value, sym, fp, nets, x, y, rot, side)


def t_apower(d):
    """+5 V -> ferrite -> MT3608 boost to +7V9 -> LP2985-5.0 (+5V0A: SMU op-amps, ADC, reference, switches) and
    AMS1117-ADJ (+5V9B: the bias buffers, which also carry the VS load).  The bring-up board's AMS1117-3.3 makes
    +3V3 for everything digital, the die rails and AVDD."""
    t = d.tpl('apower', 'Analog power: boost, +5V0A, +5V9B')
    two(t, 'FB', G('+5V'), G('+5V_ISL'), '120R', 36.4, 3.4, 90)
    two(t, 'C', G('+5V_ISL'), G('GND'), '22u', 34.2, 3.4, 90, fp=C0805)
    ic(t, 'MT3608', 'Regulator_Switching:MT3608', SOT236,
       {1: 'bst_sw', 2: G('GND'), 3: 'bst_fb', 4: G('+5V_ISL'), 5: G('+5V_ISL'), 6: None}, 30.0, 3.4)
    fixed(t, REF('L'), '22u', 'Device:L_Small', 'Inductor_SMD:L_APV_ANR4030', {1: G('+5V_ISL'), 2: 'bst_sw'},
          24.4, 4.2)
    fixed(t, REF('D'), 'B5819W', 'Device:D_Schottky_Small', 'Diode_SMD:D_SOD-123', {1: G('+7V9'), 2: 'bst_sw'},
          24.4, 8.6)
    # Vout = 0.6 V x (1 + 100k / 8.2k) = 7.9 V (as charz tester v2): headroom for the 5.9 V AMS1117 at 100 mA
    two(t, 'R', G('+7V9'), 'bst_fb', '100k', 30.0, 6.8, 0)
    two(t, 'R', 'bst_fb', G('GND'), '8k2', 30.0, 8.3, 0)
    two(t, 'C', G('+7V9'), G('GND'), '22u 25V', 19.2, 3.4, 0, fp=C1206)
    two(t, 'C', G('+7V9'), G('GND'), '22u 25V', 19.2, 6.4, 0, fp=C1206)
    ic(t, 'LP2985-5.0', 'Regulator_Linear:LP2985-5.0', SOT235,
       {1: G('+7V9'), 2: G('GND'), 3: G('+7V9'), 4: 'ldo_bp', 5: G('+5V0A')}, 10.4, 3.4)
    two(t, 'C', G('+7V9'), G('GND'), '1u', 14.2, 2.6, 0)
    two(t, 'C', 'ldo_bp', G('GND'), '10n', 10.4, 6.6, 0)
    two(t, 'C', G('+5V0A'), G('GND'), '2u2', 10.4, 8.1, 0)
    # +5V9B for the bias buffers: TLV9154 needs ~1.5 V headroom to source tens of mA at 3.3 V (data sheet Fig 6-14);
    # the outputs still follow a DAC that cannot exceed its own 3.3 V supply.  1.25 V x (1 + 560 / 150) = 5.92 V;
    # the 150 ohm divider is also the AMS1117's 8 mA minimum load
    ic(t, 'AMS1117-ADJ', 'Regulator_Linear:AMS1117', 'Package_TO_SOT_SMD:SOT-223-3_TabPin2',
       {1: 'adj', 2: G('+5V9B'), 3: G('+7V9')}, 8.0, 15.4)
    two(t, 'R', G('+5V9B'), 'adj', '150 1%', 16.8, 12.0, 90)
    two(t, 'R', 'adj', G('GND'), '560 1%', 16.8, 15.4, 90)
    two(t, 'C', G('+7V9'), G('GND'), '10u 25V', 14.0, 12.6, 90, fp=C0805)
    two(t, 'C', G('+5V9B'), G('GND'), '22u', 14.0, 17.4, 90, fp=C1206)
    for net in ('+5V_ISL', '+7V9'):
        flag(t, G(net))
    return t


def t_avdd(d):
    """The die AVDD (the band's switch supply): +3V3 -> TPS22918 -> 0.5 ohm -> INA226 0x43 -> SPDT -> contact 12.  From
    the same +3V3 as DUT_IO, so AVDD never sits above the die's DVDD (F2); the gateware enables it only after IO_EN."""
    t = d.tpl('avdd', 'Die AVDD: switch + INA226 (0x43)')
    ic(t, 'TPS22918DBV', 'Power_Management:TPS22917DBV', SOT236,
       {1: G('+3V3'), 2: G('GND'), 3: G('AVDD_EN'), 4: 'ct', 5: 'avdd_sw', 6: 'avdd_sw'}, 30.6, 13.4)
    two(t, 'C', G('+3V3'), G('GND'), '1u', 27.6, 13.4, 90)
    two(t, 'C', 'ct', G('GND'), '1n', 30.6, 16.6, 0)
    two(t, 'R', G('AVDD_EN'), G('GND'), '4k7', 30.6, 18.1, 0)
    two(t, 'R', 'avdd_sw', G('AVDD_MON'), '0.5 1%', 35.8, 12.0, 0, fp=R1206)
    t.add(REF('U'), 'INA226', f'{LIB}:INA226', MSOP10,
          {'A1': G('GND'), 'A0': G('SCL'), '~{ALERT}': G('ALERT_AN'), 'SDA': G('SDA'), 'SCL': G('SCL'),
           'VS': G('+3V3'), 'GND': G('GND'), 'VBUS': G('AVDD_MON'), 'IN-': G('AVDD_MON'), 'IN+': 'avdd_sw'},
          x=36.0, y=16.4)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 36.0, 16.4, 0, 'B')
    two(t, 'C', G('AVDD_MON'), G('GND'), '1u', 40.4, 12.0, 90)
    return t


def t_bias(d):
    """MCP4728 (internal 2.048 V x 2, clipped at its 3.3 V supply) -> TLV9154 unity followers on +5V9B: VG, VD (49.9 ohm
    isolation), VS (Kelvin: the sense SPDT closes the loop at the contact), the SMU set point.  VS runs through a 1 ohm
    shunt read by INA226 0x42 and is clamped to 0 V by a 2N7002 until the gateware releases it."""
    t = d.tpl('bias', 'Bias: DAC, buffers VG VD VS + set point, VS monitor (0x42)')
    ic(t, 'MCP4728', 'Analog_DAC:MCP4728', MSOP10,
       {1: G('+3V3A'), 2: G('SCL'), 3: G('SDA'), 4: G('DAC_LDAC'), 5: None, 6: 'dac_vg', 7: 'dac_vd', 8: 'dac_vs',
        9: 'dac_set', 10: G('GND')}, 25.6, 24.4)
    two(t, 'C', G('+3V3A'), G('GND'), '100n', 25.6, 24.4, 0, 'B')
    two(t, 'R', G('DAC_LDAC'), G('GND'), '10k', 21.6, 24.4, 90)
    two(t, 'FB', G('+3V3'), G('+3V3A'), '600R', 24.6, 28.4, 0)
    two(t, 'C', G('+3V3A'), G('GND'), '10u', 27.6, 28.4, 0)
    flag(t, G('+3V3A'))
    # TLV9154 drawn with KiCad's LM324 symbol (the standard quad pinout): A VG, B VD, C VS, D set point
    ic(t, 'TLV9154', 'Amplifier_Operational:LM324', 'Package_SO:SOIC-14_3.9x8.7mm_P1.27mm',
       {1: 'vg_out', 2: 'vg_out', 3: 'dac_vg', 4: G('+5V9B'), 5: 'dac_vd', 6: 'vd_out', 7: 'vd_out', 8: 'vs_out',
        9: 'vs_fbn', 10: 'vs_in', 11: G('GND'), 12: 'dac_set', 13: G('SET_OUT'), 14: G('SET_OUT')}, 13.0, 39.4)
    two(t, 'C', G('+5V9B'), G('GND'), '100n', 13.0, 39.4, 0, 'B')
    two(t, 'R', 'vg_out', G('VG_ISL'), '49.9', 20.4, 33.8, 0)
    two(t, 'R', 'vd_out', G('VD_ISL'), '49.9', 20.4, 35.4, 0)
    two(t, 'C', G('VG_ISL'), G('GND'), '10n', 23.6, 33.8, 0)
    two(t, 'C', G('VD_ISL'), G('GND'), '10n', 23.6, 35.4, 0)
    two(t, 'R', 'dac_vs', 'vs_in', '1k', 20.6, 37.4, 0)
    fixed(t, REF('Q'), '2N7002', 'Transistor_FET:2N7002', SOT23, {1: G('VS_CLAMP'), 2: G('GND'), 3: 'vs_in'},
          20.8, 40.0)
    two(t, 'R', G('VS_CLAMP'), G('+3V3'), '100k', 20.6, 42.6, 0)         # clamp on by default
    two(t, 'R', G('VS_FB'), 'vs_fbn', '1k', 18.4, 44.4, 0)
    two(t, 'C', 'vs_out', 'vs_fbn', '1n', 21.6, 44.4, 0)
    two(t, 'R', 'vs_out', G('VS_MON'), '1 1%', 13.0, 46.4, 0, fp=R1206)   # 82 mA full scale on the INA226
    t.add(REF('U'), 'INA226', f'{LIB}:INA226', MSOP10,
          {'A1': G('GND'), 'A0': G('SDA'), '~{ALERT}': G('ALERT_AN'), 'SDA': G('SDA'), 'SCL': G('SCL'),
           'VS': G('+3V3'), 'GND': G('GND'), 'VBUS': G('VS_MON'), 'IN-': G('VS_MON'), 'IN+': 'vs_out'}, x=13.0, y=50.6)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 13.0, 50.6, 0, 'B')
    two(t, 'R', G('ALERT_AN'), G('+3V3'), '10k', 7.8, 50.6, 90)
    return t


def t_smu(d):
    """The mini-SMU (charz tester v2's front end, unchanged but for its supplies): OPA392 TIA holds FORCE at the set
    point GUARD; 10 M always in, 100 k and 1 k switched in by guarded T-switches (TMUX1112, expander 0x20); OPA392
    Kelvin buffer on SENSE; ADS1220 reads the three range taps against SENSE on a REF5040 4.096 V reference."""
    t = d.tpl('smu', 'mini-SMU: TIA ranges, Kelvin buffer, ADS1220, reference')
    ic(t, 'REF5040', 'Reference_Voltage:REF5040AD', 'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm',
       {1: None, 2: G('+5V0A'), 3: None, 4: G('GND'), 5: 'ref_nr', 6: G('VREF'), 7: None, 8: None}, 5.6, 25.6)
    two(t, 'C', G('+5V0A'), G('GND'), '1u', 5.6, 21.6, 0)
    two(t, 'C', G('VREF'), G('GND'), '10u', 10.4, 26.0, 90)
    two(t, 'C', 'ref_nr', G('GND'), '1u', 5.6, 29.6, 0)
    ic(t, 'ADS1220', 'Analog_ADC:ADS1220xPW', TSSOP16,
       {1: G('ADC_SCLK'), 2: G('ADC_CS'), 3: G('GND'), 4: G('GND'), 5: G('GND'), 6: 'ain3', 7: 'ain2', 8: G('GND'),
        9: G('VREF'), 10: 'ain1', 11: 'ain0', 12: G('+5V0A'), 13: G('+3V3'), 14: None, 15: G('ADC_DOUT'),
        16: G('ADC_DIN')}, 16.4, 25.6)
    for i, net in enumerate(('+5V0A', '+3V3', 'VREF')):
        two(t, 'C', G(net), G('GND'), '100n', 16.4, 24.0 + 1.6 * i, 0, 'B')
    for i, (src, dst) in enumerate((('TIA_OUT', 'ain0'), ('M100K', 'ain1'), ('M1K', 'ain2'), ('SENSE_BUF', 'ain3'))):
        x = 8.8 + 3.1 * i
        two(t, 'R', G(src), dst, '1k', x, 30.4, 0)
        two(t, 'C', dst, G('GND'), '1n', x, 32.0, 0)
    # ---- front end, inside GUARD_BOX
    two(t, 'R', G('SET_OUT'), G('GUARD'), '1k', 26.6, 38.2, 90)
    two(t, 'C', G('GUARD'), G('GND'), '100n', 26.6, 41.4, 90)
    # ch1 TIA_OUT -> M1K (1 k range on), ch2 M1K -> GUARD (1 k off), ch3 M100K -> GUARD, ch4 TIA_OUT -> M100K
    ic(t, 'TMUX1112', f'{LIB}:TMUX1112', TSSOP16,
       tmux_nets({1: (G('RNG1K_ON'), G('TIA_OUT'), G('M1K')), 2: (G('RNG1K_GRD'), G('GUARD'), G('M1K')),
                  3: (G('RNG100K_GRD'), G('GUARD'), G('M100K')), 4: (G('RNG100K_ON'), G('TIA_OUT'), G('M100K'))}),
       31.8, 42.2)
    two(t, 'C', G('+5V0A'), G('GND'), '100n', 31.8, 42.2, 0, 'B')
    ic(t, 'OPA392', f'{LIB}:OPA392', SOT235,
       {1: G('TIA_OUT'), 2: G('GND'), 3: G('GUARD'), 4: G('FORCE'), 5: G('+5V0A')}, 38.0, 39.6)
    ic(t, 'OPA392', f'{LIB}:OPA392', SOT235,
       {1: G('SENSE_BUF'), 2: G('GND'), 3: G('SENSE'), 4: G('SENSE_BUF'), 5: G('+5V0A')}, 38.0, 43.6)
    two(t, 'C', G('+5V0A'), G('GND'), '100n', 38.0, 36.9, 0)
    two(t, 'C', G('+5V0A'), G('GND'), '100n', 38.0, 46.2, 0)
    two(t, 'R', G('TIA_OUT'), G('FORCE'), '10M 1%', 41.3, 39.8, 90, fp=R1206)
    two(t, 'C', G('TIA_OUT'), G('FORCE'), '10p C0G', 41.3, 43.8, 90)
    two(t, 'R', G('M100K'), G('FORCE'), '100k 0.1%', 30.6, 38.4, 0)
    two(t, 'C', G('M100K'), G('FORCE'), '1n C0G', 33.7, 38.4, 0)
    two(t, 'R', G('M1K'), G('FORCE'), '1k 0.1%', 30.6, 46.0, 0)
    two(t, 'C', G('M1K'), G('FORCE'), '10n', 33.7, 46.0, 0)
    two(t, 'R', G('FORCE'), 'cal_r', '1M 0.1%', 26.6, 45.0, 90, fp=R0805)
    fixed(t, REF('JP'), 'CAL', 'Jumper:SolderJumper_2_Open', 'Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm',
          {1: 'cal_r', 2: G('GND')}, 26.6, 48.4, 90)
    # ---- range expander 0x20: power-on = inputs, so the pulls hold ranges off and guards on (10 M only)
    ic(t, 'TCA9534', 'Interface_Expansion:TCA9534', TSSOP16,
       {1: G('GND'), 2: G('GND'), 3: G('GND'), 4: G('RNG1K_ON'), 5: G('RNG1K_GRD'), 6: G('RNG100K_ON'),
        7: G('RNG100K_GRD'), 8: G('GND'), 9: G('DAC_LDAC'), 10: None, 11: None, 12: None, 13: None, 14: G('SCL'),
        15: G('SDA'), 16: G('+3V3')}, 22.0, 54.0)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 22.0, 54.0, 0, 'B')
    for i, (net, pull) in enumerate((('RNG1K_ON', 'GND'), ('RNG1K_GRD', '+3V3'), ('RNG100K_ON', 'GND'),
                                     ('RNG100K_GRD', '+3V3'))):
        two(t, 'R', G(net), G(pull), '100k', 30.0, 49.6 + 1.5 * i, 0)
    # ---- island test points along the bottom edge (none on FORCE / SENSE: a bare pad is a leakage path)
    for i, net in enumerate(TPS):
        t.add(REF('TP'), net.lstrip('+'), 'Connector:TestPoint', 'TestPoint:TestPoint_Pad_D1.5mm', {'1': G(net)},
              x=TP_X0 + TP_DX * i, y=TP_Y)
    return t


TPS = ['AVDD_MON', 'VG_ISL', 'VD_ISL', 'VS_MON', 'GUARD', 'VREF', '+5V0A', '+5V9B', '+7V9', 'GND']
TP_X0, TP_DX, TP_Y = 9.0, 2.8, 66.4


def t_amode(d):
    """Contact modes, on the back right of J1 between it and the resistor column.  12-15: a 74LVC1G3157 each (A = the
    contact, B1 = island, B2 = the FPGA line DUT_P<pad>; S low = island, pulled low; VS's force path is a TS5A3159A
    instead, NC = island), plus a 74LVC1G3157 for VS's sense line
    (A = VS_FB, B1 = the contact, B2 = VS_MON: the VS loop closes at the contact in island mode, on the board in FPGA
    mode).  28-29: the contact stays on the SMU; a TMUX1112 T-switch joins it to the FPGA line (S1 / S4 in series),
    and in island mode holds the FPGA line at GUARD (S2 / S3), so the off switch has ~0 V across it.  Expander 0x21
    holds the eight lines; its pulls give island mode at power-on."""
    t = d.tpl('amode', 'Contact modes: island or FPGA (contacts 12-15, 28, 29)')
    names = {}
    nets, _, _ = st.ref_nets()
    sig = st.sig_names(nets)
    y = 21.0
    for k, (isl, mode) in SPDT.items():
        names[k] = 'DUT_' + sig[k]
        if k == 15:
            # VS carries the p-lane source current (tens of mA): TS5A3159A, 0.9 ohm max, +/-200 mA, on +5V0A so a
            # fault up to 5 V stays in its signal range; IN low = NC (pin 3) to COM = island
            ic(t, 'TS5A3159A', f'{LIB}:TS5A3159A', SOT236,
               {1: G(names[k]), 2: G('GND'), 3: G(isl), 4: G(ANALOG[k]), 5: G('+5V0A'), 6: G(mode)}, 60.0, y, 0, 'B')
            two(t, 'C', G('+5V0A'), G('GND'), '100n', 63.4, y, 90, 'B')
        else:
            ic(t, '74LVC1G3157', '74xGxx:74LVC1G3157', SOT236,
               {1: G(names[k]), 2: G('GND'), 3: G(isl), 4: G(ANALOG[k]), 5: G('+3V3'), 6: G(mode)}, 60.0, y, 0, 'B')
            two(t, 'C', G('+3V3'), G('GND'), '100n', 63.4, y, 90, 'B')
        y += 4.0
    ic(t, '74LVC1G3157', '74xGxx:74LVC1G3157', SOT236,
       {1: G('VS_MON'), 2: G('GND'), 3: G('DIE_VS'), 4: G('VS_FB'), 5: G('+3V3'), 6: G('MODE_VS')}, 60.0, y, 0, 'B')
    two(t, 'C', G('+3V3'), G('GND'), '100n', 63.4, y, 90, 'B')
    f_fp, s_fp = 'DUT_' + sig[29], 'DUT_' + sig[28]
    # ch1 FORCE -> FPGA line (series), ch2 FPGA line -> GUARD, ch3 FPGA line -> GUARD, ch4 SENSE -> FPGA line
    ic(t, 'TMUX1112', f'{LIB}:TMUX1112', TSSOP16,
       tmux_nets({1: (G('F_SER'), G(f_fp), G('FORCE')), 2: (G('F_GRD'), G(f_fp), G('GUARD')),
                  3: (G('S_GRD'), G(s_fp), G('GUARD')), 4: (G('S_SER'), G(s_fp), G('SENSE'))}),
       60.4, 43.0, 0, 'B')
    two(t, 'C', G('+5V0A'), G('GND'), '100n', 65.4, 43.0, 90, 'B')
    ic(t, 'TCA9534', 'Interface_Expansion:TCA9534', TSSOP16,
       {1: G('+3V3'), 2: G('GND'), 3: G('GND'), 4: G('MODE_AVDD'), 5: G('MODE_VG'), 6: G('MODE_VD'), 7: G('MODE_VS'),
        8: G('GND'), 9: G('F_SER'), 10: G('F_GRD'), 11: G('S_SER'), 12: G('S_GRD'), 13: None, 14: G('SCL'),
        15: G('SDA'), 16: G('+3V3')}, 60.4, 50.6, 0, 'B')
    two(t, 'C', G('+3V3'), G('GND'), '100n', 65.4, 50.6, 90, 'B')
    pulls = [('MODE_AVDD', 'GND'), ('MODE_VG', 'GND'), ('MODE_VD', 'GND'), ('MODE_VS', 'GND'), ('F_SER', 'GND'),
             ('F_GRD', '+3V3'), ('S_SER', 'GND'), ('S_GRD', '+3V3')]
    for i, (net, pull) in enumerate(pulls):
        two(t, 'R', G(net), G(pull), '100k', 69.0, 36.0 + 1.6 * i, 0, 'B')
    return t


# ---------------------------------------------------------------- design

def design(sig):
    d = hdn.Design()
    bring = (lambda: t_dut(d, sig), lambda: t_fpga(d, sig), lambda: t_usb(d), lambda: t_power(d),
             lambda: t_rails(d), lambda: t_io(d))
    island = (lambda: t_apower(d), lambda: t_avdd(d), lambda: t_bias(d), lambda: t_smu(d), lambda: t_amode(d))
    for fn in bring:
        t = fn()
        d.inst(t, t.name, base=0, label=t.title, frame=(DX, 0.0, 0))
    for fn in island:
        t = fn()
        d.inst(t, t.name, base=0, label=t.title)
    d.sheet_comment = lambda tpl: f'{PROJ}: sheet {tpl.name}'
    d.root_title_block = ('Mezzanine COB tester: bring-up + gf803 charz (iCE40HX4K)', [
        'Any wafer.space mezzanine COB: 56 x 100 ohm to an iCE40HX4K, FT2232H on USB-C, monitored 3.3 V rails',
        'gf803 FPGA die: analog island (bias DAC, AVDD, VS monitor, mini-SMU), contact modes for 12-15 and 28-29',
        f'Generated by {GEN}; boards/{PROJ}/PLAN.md'])
    return d


def check_pads(nets):
    """The six contacts against the 1 x 1 pad map: the charz die's analog pads land where ANALOG says."""
    pad = {r['cob_net']: r['template_name'] for r in csv.DictReader(open(PAD_CSV, newline='', encoding='utf-8'))}
    for k, want in ANALOG_PAD.items():
        assert pad[nets[k]] == want, (k, nets[k], pad[nets[k]], want)
    return pad


# ---------------------------------------------------------------- the board

NEXTPCB = dict(
    track=0.08, clearance=0.10, annular=0.10, hole_to_hole=0.30, via_to_track=0.18, pth_to_track=0.23,
    smd_to_smd=0.15, pth_to_pad=0.40, edge=0.20, mask_expansion=0.04, mask_web=0.09, silk_line=0.12, silk_text=0.76,
    silk_to_pad=0.15, dk=4.2)            # NextPCB standard 4-layer process, as bringup_board.py (read 2026-11-24)

STACK = (('F.Mask', 'Top Solder Mask', 0.01), ('F.Cu', 'copper', 0.035), ('dielectric 1', 'prepreg', 0.2104),
         ('In1.Cu', 'copper', 0.0152), ('dielectric 2', 'core', 1.065), ('In2.Cu', 'copper', 0.0152),
         ('dielectric 3', 'prepreg', 0.2104), ('B.Cu', 'copper', 0.035), ('B.Mask', 'Bottom Solder Mask', 0.01))


class Board(hb.Board):
    def __init__(self):
        self.b = pcbnew.BOARD()
        self.b.SetCopperLayerCount(4)
        self.b.SetLayerName(pcbnew.In1_Cu, 'GND')
        self.b.SetLayerName(pcbnew.In2_Cu, 'PWR')
        self.b.SetLayerType(pcbnew.In1_Cu, pcbnew.LT_POWER)
        self.b.SetLayerType(pcbnew.In2_Cu, pcbnew.LT_MIXED)
        self.nets, self.netlist, self.fps, self.parts, self.overflow = {}, None, {}, {}, []

    def outline(self):
        for (x1, y1), (x2, y2) in (((0, 0), (W, 0)), ((W, 0), (W, H)), ((W, H), (0, H)), ((0, H), (0, 0))):
            s = pcbnew.PCB_SHAPE(self.b)
            s.SetShape(pcbnew.SHAPE_T_SEGMENT)
            s.SetLayer(pcbnew.Edge_Cuts)
            s.SetStart(self.P(x1, y1))
            s.SetEnd(self.P(x2, y2))
            s.SetWidth(FromMM(0.1))
            self.b.Add(s)

    def rules(self):
        ds = self.b.GetDesignSettings()
        ds.m_TrackMinWidth = FromMM(NEXTPCB['track'])
        ds.m_MinClearance = FromMM(NEXTPCB['clearance'])
        ds.m_ViasMinSize = FromMM(0.5)
        ds.m_ViasMinAnnularWidth = FromMM(NEXTPCB['annular'])
        ds.m_MinThroughDrill = FromMM(0.3)
        ds.m_HoleClearance = FromMM(0.25)
        ds.m_HoleToHoleMin = FromMM(NEXTPCB['hole_to_hole'])
        ds.m_CopperEdgeClearance = FromMM(0.3)
        ds.m_SolderMaskExpansion = FromMM(NEXTPCB['mask_expansion'])
        ds.m_SolderMaskMinWidth = FromMM(NEXTPCB['mask_web'])
        ds.SetBoardThickness(FromMM(sum(t for _, _, t in STACK)))
        nc = ds.m_NetSettings.GetDefaultNetclass()
        nc.SetTrackWidth(FromMM(0.2))
        nc.SetClearance(FromMM(0.15))
        nc.SetViaDiameter(FromMM(0.6))
        nc.SetViaDrill(FromMM(0.3))

    def pour(self, layer, net, rect=None, prio=0):
        z = pcbnew.ZONE(self.b)
        z.SetLayer(layer)
        z.SetNetCode(self.net(net).GetNetCode())
        ol = z.Outline()
        ol.NewOutline()
        m = 0.3
        x1, y1, x2, y2 = rect or (m, m, W - m, H - m)
        for px, py in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
            ol.Append(self.P(px, py))
        z.SetAssignedPriority(prio)
        z.SetLocalClearance(FromMM(0.2))
        z.SetMinThickness(FromMM(0.15))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetThermalReliefGap(FromMM(0.3))
        z.SetThermalReliefSpokeWidth(FromMM(0.4))
        z.SetZoneName(f'{net} {self.b.GetLayerName(layer)}' + (' island' if rect and rect[0] < 1 else ''))
        self.b.Add(z)

    def planes(self):
        """F.Cu, In1, B.Cu: GND over the whole board.  In2: +3V3 under the bring-up part (as that board), GND under
        the analog island, so no digital supply plane runs under the SMU and the bias buffers."""
        self.pour(pcbnew.F_Cu, 'GND')
        self.pour(pcbnew.In1_Cu, 'GND')
        m = 0.3
        self.pour(pcbnew.In2_Cu, 'GND', (m, m, ISLAND_X - 0.2, H - m))
        self.pour(pcbnew.In2_Cu, '+3V3', (ISLAND_X + 0.2, m, W - m, H - m))
        self.pour(pcbnew.B_Cu, 'GND')

    def clash(self, ref, gap=0.05):
        fp = self.fps[ref]
        a = self.crt(fp)
        for r, o in self.fps.items():
            if o is fp or o.GetLayer() != fp.GetLayer():
                continue
            b = self.crt(o)
            if a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap:
                return r
        return None

    def settle(self, ref, axis, step=0.4, n=20):
        fp = self.fps[ref]
        v0 = fp.GetPosition()
        for ax in (axis, 'y' if axis == 'x' else 'x'):
            for k in range(n + 1):
                for sg in ((1,) if k == 0 else (1, -1)):
                    dd = FromMM(sg * k * step)
                    fp.SetPosition(VECTOR2I(v0.x + dd * (ax == 'x'), v0.y + dd * (ax == 'y')))
                    if not self.clash(ref):
                        return True
        fp.SetPosition(v0)
        return False

    def to_edge(self, ref, direction='+x', overhang=0.3):
        fp = self.fps[ref]
        best = None
        for rot in (0, 90, 180, 270):
            fp.SetOrientationDegrees(rot)
            x1, y1, x2, y2 = self.crt(fp)
            px = sum(ToMM(p.GetPosition().x) for p in fp.Pads()) / len(fp.Pads()) - hb.X0
            score = x2 - px if direction == '+x' else px - x1
            if best is None or score > best[0]:
                best = (score, rot)
        fp.SetOrientationDegrees(best[1])
        x1, y1, x2, y2 = self.crt(fp)
        d = (W + overhang - x2) if direction == '+x' else (-overhang - x1)
        v = fp.GetPosition()
        fp.SetPosition(VECTOR2I(v.x + FromMM(d), v.y))
        return best[1]

    def overlaps(self):
        out = []
        items = [(r, self.crt(f), f.GetLayer()) for r, f in self.fps.items()]
        for i, (ra, a, la) in enumerate(items):
            for rb, b, lb in items[i + 1:]:
                if la == lb and a[0] < b[2] - 0.02 and b[0] < a[2] - 0.02 and a[1] < b[3] - 0.02 and b[1] < a[3] - 0.02:
                    out.append((ra, rb))
        return out

    def under_cob(self):
        """Front-side parts under the COB (it sits 1.5 mm above the board on the receptacle)."""
        cx, cy = JX + DX, JY
        x1, y1, x2, y2 = cx - COB[0] / 2, cy - COB[1] / 2, cx + COB[0] / 2, cy + COB[1] / 2
        out = []
        for r, f in self.fps.items():
            if r == 'J1' or f.GetLayer() != pcbnew.F_Cu:
                continue
            a = self.crt(f)
            if a[0] < x2 and x1 < a[2] and a[1] < y2 and y1 < a[3]:
                out.append(r)
        return out

    def off_board(self):
        out = []
        for r, f in self.fps.items():
            if r in ('J2', 'J3'):
                continue
            x1, y1, x2, y2 = self.crt(f)
            if x1 < 0 or y1 < 0 or x2 > W or y2 > H:
                out.append(r)
        return out

    def box(self, x1, y1, x2, y2, label, layer=pcbnew.F_SilkS, h=0.9, below=False):
        for a, b in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
            self.silk_line(*a, *b, layer=layer)
        self.text(label, (x1 + x2) / 2, (y2 + 0.9) if below else (y1 - 0.9), layer, h)

    def save(self):
        pcb = os.path.join(OUT, PROJ + '.kicad_pcb')
        self.b.BuildConnectivity()
        pcbnew.SaveBoard(pcb, self.b)
        txt = open(pcb, encoding='utf-8').read()
        assert '(stackup' not in txt and '\t(setup\n' in txt
        rows = ['\t\t(stackup', '\t\t\t(layer "F.SilkS" (type "Top Silk Screen"))',
                '\t\t\t(layer "F.Paste" (type "Top Solder Paste"))']
        for name, typ, th in STACK:
            extra = (f' (material "FR4") (epsilon_r {NEXTPCB["dk"]}) (loss_tangent 0.02)'
                     if name.startswith('dielectric') else '')
            rows.append(f'\t\t\t(layer "{name}" (type "{typ}") (thickness {th}){extra})')
        rows += ['\t\t\t(layer "B.Paste" (type "Bottom Solder Paste"))',
                 '\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen"))', '\t\t\t(copper_finish "ENIG")',
                 '\t\t\t(dielectric_constraints no)', '\t\t)']
        open(pcb, 'w', encoding='utf-8', newline='\n').write(
            txt.replace('\t(setup\n', '\t(setup\n' + '\n'.join(rows) + '\n', 1))
        return pcb


COB = (14.05, 16.05)                     # the 1 x 1 mezzanine COB's outline (reference board), centred on J1

SILK = [   # (x1, y1, x2, y2, label), bring-up frame: the bring-up board's blocks, drawn at x + DX
    (31.4, 11.8, 34.6, 52.4, '100 Ω'), (43.6, 19.6, 68.4, 44.4, 'iCE40HX4K'), (74.6, 14.4, 89.4, 29.0, 'FT2232H'),
    (59.0, 46.0, 75.2, 56.2, 'flash'), (5.8, 45.4, 31.2, 64.2, 'DUT rails'), (75.4, 47.4, 81.0, 56.2, '1.2 V'),
    (82.6, 53.0, 96.0, 62.4, '3.3 V'), (62.8, 58.0, 82.2, 66.0, 'LEDs, button'), (81.2, 30.6, 90.6, 43.2, 'EEPROM'),
    (90.8, 25.0, 97.4, 33.6, '12 MHz'),
]
ISLAND_SILK = [   # board frame: (x1, y1, x2, y2, label, (label x, y, angle))
    (26.0, 10.6, 42.0, 19.6, 'AVDD', (34.0, 9.7, 0)), (2.0, 20.2, 21.0, 33.0, 'ADC, ref', (7.5, 19.6, 0)),
    (21.0, 21.6, 30.4, 30.0, 'DAC', (25.7, 20.7, 0)), (8.4, 34.2, 25.6, 45.6, 'bias buffers', (7.6, 40.0, 90)),
    (6.0, 45.8, 17.0, 54.0, 'VS monitor', (11.5, 54.9, 0)),
    (GUARD_BOX[0], GUARD_BOX[1], GUARD_BOX[2] - 0.4, GUARD_BOX[3], 'mini-SMU', (33.8, 35.7, 0)),
    (18.0, 49.0, 31.6, 57.4, 'ranges', (24.8, 58.3, 0)),
]
ISLAND_TEXT = [('boost 7.9 V', 30.0, 1.0, 0), ('5.0 V', 10.4, 1.0, 0), ('5.9 V', 2.3, 15.4, 90)]


def silk(bd):
    for x1, y1, x2, y2, label in SILK:
        if label == '12 MHz':
            label = 'crystal'
        bd.box(x1 + DX, y1, x2 + DX, y2, label)
    for x1, y1, x2, y2, label, (lx, ly, ang) in ISLAND_SILK:
        for (ax, ay), (bx, by) in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
            bd.silk_line(ax, ay, bx, by)
        bd.text(label, lx, ly, h=0.9, angle=ang)
    for label, x, y, ang in ISLAND_TEXT:
        bd.text(label, x, y, h=0.8, angle=ang)
    bd.text('mezzanine COB', JX + DX, JY - 9.4, h=0.9)
    bd.text('pin 1', JX + DX + 4.4, JY - 7.2, h=0.8)
    bd.text('Pmod', 50.0 + DX, 6.8, h=0.8)
    bd.text('USB-C', 93.0 + DX, 5.0, h=0.8)
    bd.text('16 MHz TCXO', 71.5 + DX, 33.6, h=0.8)
    bd.text('core  I/O  GND', 16.0 + DX, 68.6, h=0.8)
    bd.text(f'{PROJ}  rev A  {DATE}', 45.0 + DX, 66.4, h=1.0)
    bd.text('wafer.space COB bring-up + gf803 charz tester', 45.0 + DX, 68.2, h=0.8)
    bd.text('analog island', 20.0, 69.0, h=1.0)
    for i, net in enumerate(TPS):
        bd.text(net.lstrip('+').replace('_ISL', '').replace('_MON', ''), TP_X0 + TP_DX * i, 62.6, h=0.8, angle=90)
    bd.text('rail decoupling, AUX jumper', JX + DX, JY + 13.6, pcbnew.B_SilkS, 0.8)
    bd.text('contact modes', 61.5, 18.4, pcbnew.B_SilkS, 0.8)
    bd.text('decoupling, PLL filters', FX + DX, FY + 9.0, pcbnew.B_SilkS, 0.8)


# ---------------------------------------------------------------- files around the board

def write_dru():
    rules = [('via to track', NEXTPCB['via_to_track'], "A.Type == 'Via' && B.Type == 'Track'"),
             ('PTH to track', NEXTPCB['pth_to_track'], "A.Pad_Type == 'Through-hole' && B.Type == 'Track'"),
             ('SMD pad to SMD pad', NEXTPCB['smd_to_smd'], "A.Pad_Type == 'SMD' && B.Pad_Type == 'SMD'"),
             ('pad with hole to pad', NEXTPCB['pth_to_pad'], "A.Pad_Type == 'Through-hole' && B.Type == 'Pad'")]
    text = '(version 1)\n# NextPCB standard process (www.nextpcb.com/pcb-capabilities); written by ' + GEN + '\n'
    for name, mm, cond in rules:
        text += f'\n(rule "NextPCB {name}"\n\t(constraint clearance (min {mm}mm))\n\t(condition "{cond}"))\n'
    open(os.path.join(OUT, PROJ + '.kicad_dru'), 'w', encoding='utf-8', newline='\n').write(text)


ANALOG_NETS = ['DIE_AVDD', 'DIE_VG', 'DIE_VD', 'DIE_VS', 'FORCE', 'SENSE', 'GUARD', 'TIA_OUT', 'M1K', 'M100K',
               'SENSE_BUF', 'VS_FB']


def project_file(d):
    pro = {
        "meta": {"filename": PROJ + ".kicad_pro", "version": 3},
        "board": {"design_settings": {
            "rules": {"min_clearance": NEXTPCB['clearance'], "min_track_width": NEXTPCB['track'],
                      "min_via_diameter": 0.5, "min_through_hole_diameter": 0.3, "min_copper_edge_clearance": 0.3,
                      "min_via_annular_width": NEXTPCB['annular'], "min_hole_clearance": 0.25,
                      "min_hole_to_hole": NEXTPCB['hole_to_hole'], "min_silk_clearance": 0.0,
                      "min_text_height": NEXTPCB['silk_text'], "min_text_thickness": NEXTPCB['silk_line'],
                      "solder_mask_to_copper_clearance": 0.0},
            "rule_severities": {"lib_footprint_mismatch": "ignore", "lib_footprint_issues": "ignore",
                                "footprint_type_mismatch": "ignore", "silk_over_copper": "warning",
                                "silk_overlap": "warning", "unconnected_items": "warning"},
            "track_widths": [0.0, 0.127, 0.2, 0.3, 0.4, 0.6],
            "via_dimensions": [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.6, "drill": 0.3},
                               {"diameter": 0.8, "drill": 0.4}]}},
        "net_settings": {"meta": {"version": 4}, "classes": [
            dict(name="Default", clearance=0.15, track_width=0.2, via_diameter=0.6, via_drill=0.3, priority=2147483647),
            dict(name="DUT", clearance=0.127, track_width=0.127, via_diameter=0.6, via_drill=0.3, priority=0),
            dict(name="USB", clearance=0.15, track_width=0.25, via_diameter=0.6, via_drill=0.3, priority=1,
                 diff_pair_width=0.25, diff_pair_gap=0.15),
            dict(name="Power", clearance=0.2, track_width=0.4, via_diameter=0.8, via_drill=0.4, priority=2),
            dict(name="DUT_PWR", clearance=0.127, track_width=0.3, via_diameter=0.6, via_drill=0.3, priority=3),
            # the analog contact nets leave the 0.4 mm receptacle: narrow at the pads, wider spacing elsewhere is
            # left to the router; the guard pour (after routing) does the leakage work
            dict(name="Analog", clearance=0.127, track_width=0.127, via_diameter=0.6, via_drill=0.3, priority=4)],
            "netclass_assignments": None,
            "netclass_patterns": [{"netclass": "DUT", "pattern": "DUT_P*"}, {"netclass": "DUT", "pattern": "FPGA_P*"},
                                  {"netclass": "USB", "pattern": "USB_D*"},
                                  {"netclass": "Power", "pattern": "+*"}, {"netclass": "Power", "pattern": "VBUS"},
                                  {"netclass": "DUT_PWR", "pattern": "DUT_CORE"},
                                  {"netclass": "DUT_PWR", "pattern": "DUT_IO"},
                                  {"netclass": "DUT_PWR", "pattern": "DUT_AUX"},
                                  {"netclass": "Power", "pattern": "/rails/sw_*"}]
                                 + [{"netclass": "Analog", "pattern": n} for n in ANALOG_NETS]},
        "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
        "sheets": [[hs.ROOT_UUID, "Root"]] + [[hl.uid('sheet', i.name), i.name] for i in d.instances],
        "text_variables": {},
    }
    for c in pro["net_settings"]["classes"]:
        c.setdefault("diff_pair_width", c["track_width"])
        c.setdefault("diff_pair_gap", 0.15)
        c.update(diff_pair_via_gap=0.25, microvia_diameter=0.3, microvia_drill=0.1, pcb_color="rgba(0, 0, 0, 0.000)",
                 schematic_color="rgba(0, 0, 0, 0.000)", wire_width=6, bus_width=12, line_style=0)
    json.dump(pro, open(os.path.join(OUT, PROJ + '.kicad_pro'), 'w', encoding='utf-8'), indent=2)
    write_dru()
    lib = (f'  (lib (name "{LIB}")(type "KiCad")(uri "${{KIPRJMOD}}/lib/{LIB}%s")(options "")'
           '(descr "combined tester parts"))\n')
    open(os.path.join(OUT, 'sym-lib-table'), 'w', encoding='utf-8', newline='\n').write(
        '(sym_lib_table\n  (version 7)\n' + lib % '.kicad_sym' + ')\n')
    open(os.path.join(OUT, 'fp-lib-table'), 'w', encoding='utf-8', newline='\n').write(
        '(fp_lib_table\n  (version 7)\n' + lib % '.pretty' + ')\n')


def libraries(contact_names, cob_size, centre):
    """lib/Tester.kicad_sym (INA226, the receptacle, OPA392, TMUX1112, TMP117), lib/Tester.pretty (the receptacle
    footprint), lib/Tester.3dshapes (its moulding, the COB)."""
    os.makedirs(hl.LIB_DIR, exist_ok=True)
    syms = tester_symbols(contact_names)
    open(os.path.join(hl.LIB_DIR, LIB + '.kicad_sym'), 'w', encoding='utf-8', newline='\n').write(
        hl.symbol_lib_text(syms))
    hl._LIBS.pop(LIB, None)
    st.FP_DIR = os.path.join(hl.LIB_DIR, LIB + '.pretty')
    st.MODEL_DIR = os.path.join(hl.LIB_DIR, LIB + '.3dshapes')
    st.receptacle_footprint(cob_size)
    st.receptacle_wrl()
    if not os.path.exists(os.path.join(st.MODEL_DIR, 'mezz_1x1_cob.step')):
        st.cob_step(centre)


def kicad_env():
    env = dict(os.environ)
    for v in ('KICAD6_3DMODEL_DIR', 'KICAD7_3DMODEL_DIR', 'KICAD8_3DMODEL_DIR', 'KICAD9_3DMODEL_DIR',
              'KICAD10_3DMODEL_DIR'):
        env.setdefault(v, KI_3D)
    return env


def drc(pcb):
    rep = os.path.join(OUT, 'renders', 'drc.json')
    subprocess.run([KICAD_CLI, 'pcb', 'drc', '--severity-all', '--schematic-parity', '--refill-zones',
                    '--save-board', '--format', 'json', '-o', rep, pcb], capture_output=True, text=True)
    d = json.load(open(rep, encoding='utf-8'))
    v = Counter(f"{x['severity']}:{x['type']}" for x in d.get('violations', []))
    par = Counter(f"{x['severity']}:{x['type']}" for x in d.get('schematic_parity', []))
    return dict(violations=dict(v), unconnected=len(d.get('unconnected_items', [])), parity=dict(par))


def renders(pcb):
    out = os.path.join(OUT, 'renders')
    env = kicad_env()
    views = [('top', ['--side', 'top']), ('bottom', ['--side', 'bottom']),
             ('top-oblique', ['--side', 'top', '--rotate', '-45,0,45', '--perspective', '--zoom', '0.8'])]
    for name, args in views:
        png = os.path.join(out, name + '.png')
        subprocess.run([KICAD_CLI, 'pcb', 'render', *args, '--width', '2000', '--height', '1100', '--quality',
                        'basic', '-o', png, pcb], capture_output=True, env=env)
        if os.path.exists(png):
            st.crop_black(png)


ROUTE_VARIANTS = 'inner3,inner3+pour-spacing,inner3+fewer-vias,inner5'
ROUTE_PASSES = 20


def route(pcb):
    """The boards repo pipeline (../boards/tools/route_board.py), as bringup_board.py.  Only with --route."""
    java = st.find_java()
    if not os.path.isdir(st.BOARDS_TOOLS):
        raise SystemExit(f'routing needs the boards repo tools at {st.BOARDS_TOOLS} (set BOARDS_TOOLS)')
    if not java:
        raise SystemExit('routing needs Java 21+ for Freerouting (none on PATH or under Program Files)')
    n = len(ROUTE_VARIANTS.split(','))
    cmd = [sys.executable, os.path.join(st.BOARDS_TOOLS, 'route_board.py'), pcb, '--from-scratch',
           '--variants', ROUTE_VARIANTS, '--jobs', str(n), '--passes', str(ROUTE_PASSES), '--batches', '1',
           f"--dsn-clearance=wire_via={NEXTPCB['via_to_track']}", '--neck-um', '127']
    print('routing:', ' '.join(cmd[1:]), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, env=kicad_env())
    with open(os.path.join(OUT, 'renders', 'route.log'), 'w', encoding='utf-8') as fh:
        fh.write(r.stdout + r.stderr)
    for f in glob.glob(os.path.join(OUT, PROJ + '-*.json')):
        os.remove(f)
    pick = ('kept variant', 'DRC violations', 'Unconnected', 'Parity', 'ERC', 'Ground vias', 'Pour', 'RESULT')
    summary = [ln.strip() for ln in r.stdout.splitlines() if ln.strip().startswith(pick)]
    print('\n'.join(summary))
    if 'no variant produced a routed board' in r.stdout or r.returncode == 2:
        raise SystemExit('routing failed (see renders/route.log)')
    add_guard(pcb)
    return dict(exit=r.returncode, summary=summary, variants=ROUTE_VARIANTS, passes=ROUTE_PASSES)


def add_guard(pcb):
    """After routing: the driven guard (net GUARD, the set point) poured on F.Cu over the SMU front end, above GND, so
    FORCE, SENSE and the range nodes are surrounded by copper at their own potential (charz tester v2's method; a zone
    Freerouting sees would make it treat the GUARD pins as joined already)."""
    b = pcbnew.LoadBoard(pcb)
    z = pcbnew.ZONE(b)
    z.SetLayer(pcbnew.F_Cu)
    z.SetNet(b.FindNet('GUARD'))
    ol = z.Outline()
    ol.NewOutline()
    x1, y1, x2, y2 = GUARD_BOX
    for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
        ol.Append(FromMM(hb.X0 + x), FromMM(hb.Y0 + y))
    z.SetLocalClearance(FromMM(0.25))
    z.SetMinThickness(FromMM(0.2))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(FromMM(0.3))
    z.SetThermalReliefSpokeWidth(FromMM(0.3))
    z.SetAssignedPriority(2)
    z.SetZoneName('GUARD')
    b.Add(z)
    b.Save(pcb)


def write_pcf(sig):
    """gateware/pins.pcf: every used FPGA pin, one file for both personalities (the bring-up names DUT pins by their
    COB pad, P<n>; the charz gateware maps them to the die's pad names with the table in the README)."""
    rows = dict(st.FPGA_SPI)
    rows.update(st.FIFO)
    rows.update({p: n for p, n in OTHER.items() if not n.startswith('VCCPLL') and n not in ('CDONE', 'CRESET')})
    rows.update(FPGA_EXTRA)
    rows.update(ISLAND_IO)
    rows.update({p: 'FPGA_' + sig[k] for p, k in st.DUT_ORDER})
    d = os.path.join(OUT, 'gateware')
    os.makedirs(d, exist_ok=True)
    lines = [f'# iCE40HX4K-TQ144 pin constraints for {PROJ} (generated by {GEN})',
             '# dut_p<n>: FPGA side of the 100 ohm resistor of COB pad n.  Contacts 12-15 / 28-29 (pads 69-66 / 53-52)',
             '# reach the die only in FPGA mode (expander 0x21); in island mode keep them high-Z with no pull-up.',
             '# Defaults that matter: AVDD_EN 4.7k pull-down (off), VS_CLAMP 100k pull-up (VS held at 0 V).']
    for p, n in sorted(rows.items()):
        name = n.replace('FPGA_', 'dut_').lower()
        lines.append(f'set_io {name:16s} {p}')
    open(os.path.join(d, 'pins.pcf'), 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')
    return rows


# ---------------------------------------------------------------- README

def write_readme(f, sig, pad):
    drc_ = f['drc']
    erc_ = ', '.join(f'{k} {n}' for k, n in sorted(f['erc'].items())) or 'clean'
    viol = ', '.join(f'{k} {n}' for k, n in sorted(drc_['violations'].items())) or 'none'
    par = ', '.join(f'{k} {n}' for k, n in sorted(drc_['parity'].items())) or 'none (board matches schematic)'
    ov = ', '.join('/'.join(p) for p in f['overlaps']) or 'none'
    sheets = '\n'.join(f'| `{n}.kicad_sch` | {t} | {c} |' for n, t, c in f['sheets'])
    budget = '\n'.join(f'| {n} | {c} |' for n, c in BUDGET)
    fp_pin = {k: p for p, k in st.DUT_ORDER}
    six = '\n'.join(
        f'| {k} | `{sig[k]}` | `{pad[nets_k]}` | `{ANALOG[k]}` | `DUT_{sig[k]}` → FPGA {fp_pin[k]} | '
        f'{SWITCH_OF[k]} |'
        for k, nets_k in sorted(f['_six'].items()))
    routed = f.get('routed')
    status = (f"**routed** ({DATE}): " + '; '.join(routed['summary'][:3]) if routed else
              f"**placed, not routed** ({DATE})")
    text = f"""# {PROJ}

One tester for both jobs that lga_tests split over two boards: **bring-up of any wafer.space die** on the mezzanine
COB (the `mezz70-ice40-bringup` board, `lga_tests/docs/bringup.html`) and **characterization of the gf803 FPGA die**
(`mezz70-ice40-charz-tester`, `dies/fpga/PLAN.md` §6 and F2). Design notes and decisions: [PLAN.md](PLAN.md).

Status: {status}. {f['parts']} parts, {f['nets']} nets, {W:.0f} x {H:.0f} mm, 4 layers.

Generated by `{GEN}` (KiCad 10's Python; it rewrites the schematic, the board, `lib/`, `renders/`, `gateware/pins.pcf`,
`facts.json` and this README). Edit the generator, not the files, until the board is handed over to hand editing.

## What it is

- The bring-up board's six sheets, unchanged but for three points, moved 32 mm right: all 56 signal contacts
  through 100 Ω to an iCE40HX4K-TQ144 (same FPGA pins), two switched and monitored 3.3 V die rails, FT2232HL on
  USB-C, 3.3 V / 1.2 V, Pmod, LEDs, button. Changes: a 16 MHz TCXO replaces the 12 MHz oscillator (same footprint),
  the USB fuse is 750 mA, and a TMP117 sits beside the COB.
- An analog island on the new left strip, from the charz tester v2 with every die-facing output held to 0–3.3 V
  (F2): a third switched/monitored rail for the die's AVDD (from the same +3V3 as DUT_IO), an MCP4728 DAC into TLV9154
  unity followers for VG, VD, VS and the SMU set point, VS through a 1 Ω shunt (INA226 0x42) with a 0 V clamp, and
  the mini-SMU on FORCE / SENSE: OPA392 TIA (10 M, 100 k, 1 k on guarded TMUX1112 T-switches), OPA392 Kelvin buffer,
  ADS1220 on a REF5040. Island power: MT3608 boost to 7.9 V, LP2985-5.0 (+5V0A), AMS1117-ADJ at 5.9 V (+5V9B).
- **Contact modes**: the six analog-capable contacts reach the island or the FPGA, set over I²C (TCA9534 0x21) and in
  island mode at power-on:

| Contact | COB pad | Template name | Island net | FPGA side | Switch |
|---|---|---|---|---|---|
{six}

In island mode the six FPGA pins must be high-Z with no pull-up (the bitstream's job). In FPGA mode for 28–29, turn
all four range switches off (expander 0x20 = 0): the 1 nF / 10 nF range capacitors then float, and the line sees
only the 10 pF feedback capacitor plus op-amp and switch capacitance.

## Schematic

| Sheet | What | Parts |
|---|---|---|
{sheets}

Every net between sheets is a global label; sheet-local nets are `/<sheet>/<name>` on the board.
ERC (kicad-cli, all severities, `renders/erc.json`): {erc_}.

## FPGA pins ({sum(c for _, c in BUDGET)} of 107)

| Use | Pins |
|---|---|
{budget}

Island pins: {', '.join(f'{p} {n}' for p, n in sorted(ISLAND_IO.items()))}. Spare: 81, 90, 110, 112, 113, 114, 124.
I²C: INA226 0x40 core, 0x41 I/O, 0x42 VS, 0x43 AVDD; TCA9534 0x20 ranges, 0x21 modes; TMP117 0x48; MCP4728 0x60.
Full list: `gateware/pins.pcf`.

## Board

Stack-up and rules as the bring-up board: 4-layer 1.6 mm FR-4 for NextPCB's standard process, F.Cu signals + GND
pour, In1 solid GND, In2 +3V3 pour + signals east of x = {ISLAND_X:.0f} mm and GND under the island, B.Cu signals +
GND pour. The GUARD pour over the SMU front end ({GUARD_BOX[0]:.0f}–{GUARD_BOX[2]:.0f} × {GUARD_BOX[1]:.0f}–{GUARD_BOX[3]:.0f} mm,
F.Cu) is added after routing (`add_guard`). Net classes: the bring-up board's, plus Analog (0.127 mm) for the
contact and front-end nets.

Courtyard overlaps (same side): {ov}. Front parts under the COB: {', '.join(f['under_cob']) or 'none'}. Parts off the
board: {', '.join(f['off_board']) or 'none'}.

DRC (kicad-cli, all severities, with schematic parity, `renders/drc.json`): {viol}; {drc_['unconnected']}
unconnected{'' if routed else ' (nothing is routed yet)'}. Schematic parity: {par}.

Renders (`renders/`): `top.png`, `bottom.png`, `top-oblique.png`.

## To check before routing and ordering

See [PLAN.md](PLAN.md) section 6 (pin tables typed from data sheets, the receptacle land pattern, footprints chosen
as stand-ins). Routing follows the boards repo pipeline (`--route`); not started.
"""
    open(os.path.join(OUT, 'README.md'), 'w', encoding='utf-8', newline='\n').write(text)


# ---------------------------------------------------------------- main

def main(argv):
    os.makedirs(os.path.join(OUT, 'renders'), exist_ok=True)
    nets, centre, cob_size = st.ref_nets()
    assert abs(cob_size[0] - COB[0]) < 0.01 and abs(cob_size[1] - COB[1]) < 0.01, cob_size
    sig = st.sig_names(nets)
    pad = check_pads(nets)
    names = {k: (('P' + nets[k][len('/pad_'):]) if k in st.MEZZ_SIG else
                 'GND' if k in st.MEZZ_GND else 'VDD_IO' if k in st.MEZZ_IO else
                 'VDD_CORE' if k in st.MEZZ_CORE else 'PWR_AUX') for k in range(1, 71)}
    libraries(names, cob_size, centre)
    d = design(sig)
    parts = d.expand()
    by_ref = {p['ref']: p for p in parts}
    for r in NUDGE:
        assert by_ref[r]['tpl'] in ('fpga', 'usb', 'dut'), (r, by_ref[r]['tpl'])
    root = hs.write_all(d, parts)
    project_file(d)
    snets, _ = hs.netlist(root)
    seen, bad = hs.compare(parts, snets)
    assert not bad, bad[:8]
    erc_counts, _ = hs.erc(root)
    erc_ = {f'{s}:{t}': n for (s, t), n in (erc_counts or {}).items()}
    print(f'schematic: {len(d.templates)} sheets, {seen} pins match the netlist; ERC {erc_}')

    bd = Board()
    bd.netlist = snets
    bd.rules()
    bd.outline()
    bd.place_all(d, parts)
    usb_rot = bd.to_edge('J2', '+x', 0.3)
    for p in bd.fps['J2'].Pads():
        if p.GetNetname() == 'GND' and p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD:
            p.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
    for ref, fp in bd.fps.items():                 # 4x0402 arrays and 0.5 mm MSOP-10 (KiCad 10 pads): with the
        if ref.startswith('RN') or 'MSOP-10' in fp.GetFPIDAsString():    # board's 0.04 mm mask opening the dam is
            fp.SetLocalSolderMaskMargin(0)         # under NextPCB's 0.09 mm; opening = pad keeps it at 0.15 mm
    unsettled = [r for r, ax in SETTLE.items() if not bd.settle(r, ax)]
    for ref, (dx, dy) in NUDGE.items():
        p = bd.fps[ref].GetPosition()
        bd.fps[ref].SetPosition(VECTOR2I(p.x + FromMM(dx), p.y + FromMM(dy)))
    bd.planes()
    silk(bd)
    pcb = bd.save()
    project_file(d)
    ov, off, cob = bd.overlaps(), bd.off_board(), bd.under_cob()
    print(f'board: {len(bd.fps)} footprints, {len(bd.nets)} nets; USB-C at {usb_rot}°; not settled {unsettled}; '
          f'overlaps {ov}; under the COB {cob}; off board {off}')
    routed = None
    if '--route' in argv:
        routed = route(pcb)
        project_file(d)
    dr = drc(pcb)
    print('DRC', dr)
    pins = write_pcf(sig)
    by_tpl = Counter(p['tpl'] for p in parts if not p['ref'].startswith('#'))
    facts = dict(parts=sum(by_tpl.values()), nets=len(bd.nets), w=W, h=H, layers=4, erc=erc_, drc=dr,
                 overlaps=ov, off_board=off, under_cob=cob, unsettled=unsettled, routed=routed,
                 sheets=[(t.name, t.title, by_tpl[t.name]) for t in d.templates.values()],
                 budget=BUDGET, fpga_pins_used=len(pins),
                 dut_map=[(p, k, sig[k]) for p, k in sorted(st.DUT_ORDER, key=lambda t: t[1])],
                 analog=[(k, ANALOG_PAD[k], n) for k, n in sorted(ANALOG.items())])
    json.dump(facts, open(os.path.join(OUT, 'facts.json'), 'w', encoding='utf-8'), indent=1)
    facts['_six'] = {k: nets[k] for k in ANALOG}
    write_readme(facts, sig, pad)
    if '--no-render' not in argv:
        renders(pcb)
        print('renders written')


if __name__ == '__main__':
    main(sys.argv[1:])
