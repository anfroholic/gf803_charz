"""The combined tester: boards/mezz70-ice40-charz-bringup (4 or 6 layers: LAYERS, 132 x 70 mm), schematic first.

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
schematic parity passes.  Routing is off by default (--route runs the board router in router/, minutes).  Writes the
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
DATE = '2026-11-30'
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
ISLAND_X = 38.0                          # the PWR layer is GND west of this line (under the island), +3V3 east
GUARD_BOX = (18.4, 34.3, 35.9, 45.8)     # the SMU front end, board frame: GUARD poured on F.Cu here after routing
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
# island's seven lines on bank-1 pins (bank 1 = the right side, 73 at its bottom end; B23 below)
OTHER = dict(st.OTHER)
OTHER[93] = 'CLK_REF'
# B20: a second I2C bus on 121 / 120 for the parts north of the DUT bundle (INA226 0x43 AVDD, MCP4728; TMP117, B21), so bus 1
# (62 / 63, the iCE40's bottom edge) stays south of it; the Pmod moves one block east onto 112-119 (spare until now)
# to free the pair between the bundle's top pins and the Pmod's lines.  Every bank runs at 3.3 V.
for _p in range(115, 123):
    OTHER.pop(_p)
OTHER.update({119: 'PMOD1', 118: 'PMOD2', 117: 'PMOD3', 116: 'PMOD4', 115: 'PMOD7', 114: 'PMOD8', 113: 'PMOD9',
              112: 'PMOD10', 121: 'SDA2', 120: 'SCL2'})
FPGA_EXTRA = {91: 'FIFO_SIWU'}
# B23: the six lines that run south from the right side (ALERT_IO to U11, the LEDs' resistors, the button) take its
# bottom pins, in the order their parts lie west to east, and the island's seven move up into their place.  On
# 82-88 they ran down past the island pins' fan-outs (73-80, two via columns at 0.5 mm pitch) and took the outer
# column: ADC_DOUT / ADC_CS were open in all three B22 first passes and in 9 of the 12 runs before.
for _p in (82, 83, 84, 85, 87, 88):
    OTHER.pop(_p)
OTHER.update({73: 'ALERT_IO', 74: 'LED1', 75: 'LED2', 76: 'LED3', 78: 'LED4', 79: 'BTN'})
ISLAND_IO = {80: 'ADC_SCLK', 82: 'ADC_DIN', 83: 'ADC_DOUT', 84: 'ADC_CS', 85: 'AVDD_EN', 87: 'VS_CLAMP',
             88: 'ALERT_AN'}
BUDGET = [('DUT signals (100 Ω)', len(st.DUT_PINS)), ('FT2232H channel B (+ SI/WU)', len(st.FIFO) + 1),
          ('Configuration SPI', len(st.FPGA_SPI)), ('Clock (TCXO)', 1), ('Rail control (core, I/O)', 6),
          ('Analog island (ADC SPI, AVDD_EN, VS_CLAMP, ALERT_AN)', len(ISLAND_IO)), ('LEDs and button', 5),
          ('Pmod', 8), ('I²C bus 2 (AVDD monitor, DAC)', 2)]

SETTLE = {}                              # ref -> axis: slide along it until the courtyard is clear (decoupling)
# ref -> (dx, dy) mm after settling (the bring-up board's moves for ground-via room, 2026-11-24; same refs here
# because the dut / fpga / usb sheets are unchanged and numbered first)
NUDGE = {'C34': (0.0, -0.4), 'C36': (-0.4, -0.4), 'C35': (0.0, 0.4), 'C12': (-0.8, 0.0)}
# ref -> (x, y, rot), board frame, applied last (B15): the user's hand placement of 2026-11-30 (the island packed to
# the left, the 100 ohm arrays ringed round J1, the DUT-rail and AVDD monitors moved to the middle), rounded to
# 0.05 mm, with the J1 ring re-spaced at 2.7 mm just outside J1's courtyard (the COB outline) and RN13 / RN14
# swapped so no fan-out crosses, and C9 back clear of the contact-mode switches.  Sides are unchanged.
# parts added after the hand placement get their designators after every sheet is built (LATE), so no existing
# designator moves; their board-frame spots are in LATE_AT, by the placeholder name
LATE, LATE_AT = [], {'R_SCL2': (67.6, 9.7, 90), 'R_SDA2': (69.2, 9.7, 90)}
HAND = {
    'C9': (56, 32, 90), 'C53': (61.8, 54, 90), 'C54': (63.6, 54, 90), 'C55': (66.6, 61.4, 0),
    'C56': (74.3, 54, 90), 'C57': (76.1, 54, 90), 'C58': (79.1, 61.4, 0), 'C59': (54.6, 13.6, 90),
    'C68': (54.4, 6.7, 90), 'C69': (57.9, 9.9, 0), 'C70': (63.3, 9.7, 180), 'C71': (67.7, 5.3, 90),
    'C72': (44.6, 10.6, 0), 'C73': (42.6, 6.6, 180), 'C74': (24, 21.7, 180), 'C75': (34.6, 16.1, 0),
    'C76': (34.6, 17.7, 0), 'C77': (32.6, 26.7, 0), 'C78': (11.4, 53.2, 180), 'C79': (3.6, 40.5, 90),
    'C80': (8, 35.7, 180), 'C81': (11.6, 40.5, 90), 'C82': (6, 29.7, 270), 'C83': (7.6, 29.3, 270),
    'C84': (9.2, 29.7, 270), 'C85': (14, 37.3, 90), 'C86': (14, 34.2, 90), 'C87': (14, 31.1, 90),
    'C88': (14, 28, 90), 'C89': (34.6, 40.2, 270), 'C90': (29.4, 39.4, 0), 'C91': (23.15, 44.7, 180),
    'C92': (23.15, 35.4, 180), 'C93': (19.9, 37.8, 270), 'C94': (27.5, 43.2, 180), 'C95': (27.5, 35.6, 180),
    'C96': (25, 56.4, 180), 'FB4': (45.6, 6.6, 180), 'JP2': (29.6, 50.8, 90), 'Q1': (31.75, 22.3, 0),
    'R15': (70.1, 50.4, 90), 'R16': (61.8, 61.9, 90), 'R17': (63.6, 61.9, 90), 'R18': (82.6, 50.4, 90),
    'R19': (74.3, 61.9, 90), 'R20': (76.1, 61.9, 90), 'R21': (83.6, 57.9, 90), 'R22': (83.6, 61.4, 90),
    'R32': (57.9, 11.4, 0), 'R33': (63.1, 5.3, 0), 'R34': (48.6, 10.6, 270), 'R35': (31.4, 16.1, 0),
    'R36': (31.4, 17.7, 0), 'R37': (31.6, 19.7, 0), 'R38': (31.6, 24.9, 0), 'R39': (29.4, 26.7, 0),
    'R40': (11.4, 49, 0), 'R41': (6.2, 53.2, 90), 'R42': (12.4, 37.3, 90), 'R43': (12.4, 34.2, 90),
    'R44': (12.4, 31.1, 90), 'R45': (12.4, 28, 90), 'R46': (34.6, 43.4, 270), 'R47': (19.9, 41.8, 270),
    'R48': (30.6, 43.2, 180), 'R49': (30.6, 35.6, 180), 'R50': (34.6, 36.6, 270), 'R51': (33, 52, 0),
    'R52': (33, 53.5, 0), 'R53': (33, 55, 0), 'R54': (33, 56.5, 0), 'RN1': (41.55, 30.65, 180),
    'RN2': (41.55, 27.95, 180), 'RN3': (41.55, 25.25, 180), 'RN4': (50, 21.9, 90), 'RN5': (58.45, 25.25, 0),
    'RN6': (58.45, 27.95, 0), 'RN7': (58.45, 30.65, 0), 'RN8': (58.45, 33.35, 0), 'RN9': (58.45, 36.05, 0),
    'RN10': (58.45, 38.75, 0), 'RN11': (50.6, 41.45, 270), 'RN12': (41.55, 38.75, 180),
    'RN13': (41.55, 36.05, 180), 'RN14': (41.55, 33.35, 180), 'U8': (63.6, 50.4, 0), 'U9': (66.6, 57.9, 0),
    'U10': (76.1, 50.4, 0), 'U11': (79.1, 57.9, 0), 'U12': (52.0, 13.6, 0), 'U16': (57.9, 6.7, 0),
    'U17': (63.3, 9.7, 0), 'U18': (44.6, 10.6, 180), 'U19': (24, 21.7, 0), 'U20': (11.4, 53.2, 0),
    'U21': (7.6, 40.5, 90), 'U22': (7.6, 29.7, 90), 'U23': (29.4, 39.4, 180), 'U24': (23.15, 42, 180),
    'U25': (23.15, 38, 180), 'U26': (25, 56.4, 0)
}
# B22: the DUT_AUX jumper (template spot JX, JY + 11, on B.Cu) stood under RN11's FPGA pads, where their fan-out
# vias go, and DUT_CORE / DUT_IO, which meet on its pads, cut across RN11 to reach it (batch 12: RN11:7 / 8 open
# in 5 of 6 runs).  East onto those rails' own way in from U9 / U11, clear of U32.
HAND['JP1'] = (53.8, 45.5, 180)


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
          {1: G('+3V3'), 2: G('GND'), 3: G('CLK_REF'), 4: G('+3V3')}, 74.5, 36.5)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 74.5, 40.0, 0)
    # 3 mm further from the iCE40 than the bring-up board (2026-11-30): 2-3 mm off its east row they stood in front
    # of the island's pins 73-80, whose lines then had no way in (routing v15-v18)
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
    # board temperature beside the COB (charz die: every record logs it), TMP117 at I2C 0x48 (ADD0 to GND).
    # B21: north of J1 on bus 2, pins 1 / 6 facing that bus.  South of J1 it stood in the DUT bundle's south channel
    # with both bus-1 pins facing the bundle: SDA there was open in every route of batches 6-11, with RN12's lines.
    fixed(t, REF('U'), 'TMP117', f'{LIB}:TMP117', 'Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm',
          {1: G('SCL2'), 2: G('GND'), 3: None, 4: G('GND'), 5: G('+3V3'), 6: G('SDA2'), 7: G('GND')}, 15.5, 42.8)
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
    # x 27.1, not 27.6: at 27.6 its +3V3 pad sat on the only via spot of the switch's GND pin 2 (2026-11-29)
    two(t, 'C', G('+3V3'), G('GND'), '1u', 27.1, 13.4, 90)
    two(t, 'C', 'ct', G('GND'), '1n', 30.6, 16.6, 0)
    two(t, 'R', G('AVDD_EN'), G('GND'), '4k7', 30.6, 18.1, 0)
    two(t, 'R', 'avdd_sw', G('AVDD_MON'), '0.5 1%', 35.8, 12.0, 0, fp=R1206)
    t.add(REF('U'), 'INA226', f'{LIB}:INA226', MSOP10,
          {'A1': G('GND'), 'A0': G('SCL2'), '~{ALERT}': G('ALERT_AN'), 'SDA': G('SDA2'), 'SCL': G('SCL2'),
           'VS': G('+3V3'), 'GND': G('GND'), 'VBUS': G('AVDD_MON'), 'IN-': G('AVDD_MON'), 'IN+': 'avdd_sw'},
          x=36.0, y=16.4)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 36.0, 16.4, 0, 'B')
    two(t, 'C', G('AVDD_MON'), G('GND'), '1u', 40.4, 12.0, 90)
    # I2C bus 2's pull-ups (B20), beside the INA226
    for net in ('SCL2', 'SDA2'):
        LATE.append(fixed(t, f'R_{net}', '4k7', SYM['R'], R0603, {1: G(net), 2: G('+3V3')}, 40.4, 15.4, 90))
    return t


def t_bias(d):
    """MCP4728 (internal 2.048 V x 2, clipped at its 3.3 V supply) -> TLV9154 unity followers on +5V9B: VG, VD (49.9 ohm
    isolation), VS (Kelvin: the sense SPDT closes the loop at the contact), the SMU set point.  VS runs through a 1 ohm
    shunt read by INA226 0x42 and is clamped to 0 V by a 2N7002 until the gateware releases it."""
    t = d.tpl('bias', 'Bias: DAC, buffers VG VD VS + set point, VS monitor (0x42)')
    ic(t, 'MCP4728', 'Analog_DAC:MCP4728', MSOP10,
       {1: G('+3V3A'), 2: G('SCL2'), 3: G('SDA2'), 4: G('DAC_LDAC'), 5: None, 6: 'dac_vg', 7: 'dac_vd', 8: 'dac_vs',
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
    # the middle cap sits 0.4 mm east: in line with the other two its GND pad had no via spot (its row-mates above and
    # below, the ADS1220's GND pins 4-5 on the front beside it; 2026-11-29)
    for i, net in enumerate(('+5V0A', '+3V3', 'VREF')):
        two(t, 'C', G(net), G('GND'), '100n', 16.4 + (0.4 if i == 1 else 0.0), 24.0 + 1.6 * i, 0, 'B')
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


SW_X, SW_Y = 46.0, 46.5          # contact-mode switch column (board frame), 4 mm pitch, caps 3.4 mm right


def t_amode(d):
    """Contact modes, on the back south-west of J1 (SW_X, SW_Y; PLAN B16: under the east arrays their vias blocked the
    arrays' fan-out to the iCE40).  12-15: a 74LVC1G3157 each (A = the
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
    y = SW_Y
    for k, (isl, mode) in SPDT.items():
        names[k] = 'DUT_' + sig[k]
        if k == 15:
            # VS carries the p-lane source current (tens of mA): TS5A3159A, 0.9 ohm max, +/-200 mA, on +5V0A so a
            # fault up to 5 V stays in its signal range; IN low = NC (pin 3) to COM = island
            ic(t, 'TS5A3159A', f'{LIB}:TS5A3159A', SOT236,
               {1: G(names[k]), 2: G('GND'), 3: G(isl), 4: G(ANALOG[k]), 5: G('+5V0A'), 6: G(mode)}, SW_X, y, 0, 'B')
            two(t, 'C', G('+5V0A'), G('GND'), '100n', SW_X + 3.4, y, 90, 'B')
        else:
            ic(t, '74LVC1G3157', '74xGxx:74LVC1G3157', SOT236,
               {1: G(names[k]), 2: G('GND'), 3: G(isl), 4: G(ANALOG[k]), 5: G('+3V3'), 6: G(mode)}, SW_X, y, 0, 'B')
            two(t, 'C', G('+3V3'), G('GND'), '100n', SW_X + 3.4, y, 90, 'B')
        y += 4.0
    ic(t, '74LVC1G3157', '74xGxx:74LVC1G3157', SOT236,
       {1: G('VS_MON'), 2: G('GND'), 3: G('DIE_VS'), 4: G('VS_FB'), 5: G('+3V3'), 6: G('MODE_VS')}, SW_X, y, 0, 'B')
    two(t, 'C', G('+3V3'), G('GND'), '100n', SW_X + 3.4, y, 90, 'B')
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
        15: G('SDA'), 16: G('+3V3')}, 60.4, 50.6, 180, 'B')     # turned (2026-11-30): pins 1-8 face the switches
    # it drives, and GND pins 2-3 leave the side under U8 (front), whose pads covered both via spots of pin 3
    # 6.0 mm right, not 5.0: closer, its pad sat 0.1 mm from the via spot on pin 3's outward spoke (every run until
    # 2026-11-30 left U33:3 without a ground via)
    two(t, 'C', G('+3V3'), G('GND'), '100n', 66.0, 50.6, 90, 'B')
    pulls = [('MODE_AVDD', 'GND'), ('MODE_VG', 'GND'), ('MODE_VD', 'GND'), ('MODE_VS', 'GND'), ('F_SER', 'GND'),
             ('F_GRD', '+3V3'), ('S_SER', 'GND'), ('S_GRD', '+3V3')]
    # B24: two columns of four south of the TCA9534 that drives them (MODE_* west, toward the switches; the TMUX
    # controls east).  At (69, 36-47) they were a column of 16 B.Cu pads and their plane vias across the channel the
    # DUT bundle crosses between J1 and the iCE40's bottom-left corner, off every one of their own nets' paths.
    for i, (net, pull) in enumerate(pulls):
        two(t, 'R', G(net), G(pull), '100k', 55.5 + 5.5 * (i // 4), 54.5 + 1.6 * (i % 4), 0, 'B')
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
    for p in LATE:                                  # the next free designators: none of the placed parts moves
        HAND[REF(p.ref[0])] = LATE_AT[p.ref]
        p.ref = list(HAND)[-1]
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
    silk_to_pad=0.15, dk=4.2)            # NextPCB standard multilayer process, as bringup_board.py (read 2026-11-24)

# Copper layers.  4: F.Cu / GND / PWR / B.Cu, the bring-up board's stack.  6: F.Cu / GND / SIG2 / SIG3 / PWR / B.Cu,
# two inner signal layers between the GND plane and the PWR layer (PWR keeps the 4-layer board's In2 pours).
LAYERS = 6
STACK4 = (('F.Mask', 'Top Solder Mask', 0.01), ('F.Cu', 'copper', 0.035), ('dielectric 1', 'prepreg', 0.2104),
          ('In1.Cu', 'copper', 0.0152), ('dielectric 2', 'core', 1.065), ('In2.Cu', 'copper', 0.0152),
          ('dielectric 3', 'prepreg', 0.2104), ('B.Cu', 'copper', 0.035), ('B.Mask', 'Bottom Solder Mask', 0.01))
# nominal 1.6 mm six-layer build (confirm NextPCB's stack when ordering; nothing here is impedance-controlled)
STACK6 = (('F.Mask', 'Top Solder Mask', 0.01), ('F.Cu', 'copper', 0.035), ('dielectric 1', 'prepreg', 0.2104),
          ('In1.Cu', 'copper', 0.0152), ('dielectric 2', 'core', 0.3), ('In2.Cu', 'copper', 0.0152),
          ('dielectric 3', 'prepreg', 0.4284), ('In3.Cu', 'copper', 0.0152), ('dielectric 4', 'core', 0.3),
          ('In4.Cu', 'copper', 0.0152), ('dielectric 5', 'prepreg', 0.2104), ('B.Cu', 'copper', 0.035),
          ('B.Mask', 'Bottom Solder Mask', 0.01))
STACK = STACK6 if LAYERS == 6 else STACK4


class Board(hb.Board):
    def __init__(self):
        self.b = pcbnew.BOARD()
        self.b.SetCopperLayerCount(LAYERS)
        inner = [(pcbnew.In1_Cu, 'GND', pcbnew.LT_POWER)]
        if LAYERS == 6:
            inner += [(pcbnew.In2_Cu, 'SIG2', pcbnew.LT_SIGNAL), (pcbnew.In3_Cu, 'SIG3', pcbnew.LT_SIGNAL)]
        self.pwr = pcbnew.In4_Cu if LAYERS == 6 else pcbnew.In2_Cu
        inner.append((self.pwr, 'PWR', pcbnew.LT_MIXED))
        for lid, name, typ in inner:
            self.b.SetLayerName(lid, name)
            self.b.SetLayerType(lid, typ)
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
        nc.SetTrackWidth(FromMM(DEFAULT_W))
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
        """F.Cu, In1, B.Cu: GND over the whole board.  PWR (In2 of 4, In4 of 6): +3V3 under the bring-up part (as
        that board), GND under the analog island, so no digital supply plane runs under the SMU and the bias buffers.
        SIG2 / SIG3 (6 layers): signals only."""
        self.pour(pcbnew.F_Cu, 'GND')
        self.pour(pcbnew.In1_Cu, 'GND')
        m = 0.3
        self.pour(self.pwr, 'GND', (m, m, ISLAND_X - 0.2, H - m))
        self.pour(self.pwr, '+3V3', (ISLAND_X + 0.2, m, W - m, H - m))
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

# silk boxes: label, members; each box is drawn 0.3 mm round its members' front courtyards with the label above it,
# so the boxes follow the placement (B15).  The mini-SMU box is GUARD_BOX.
GROUPS = [
    ('iCE40HX4K', 'U1'), ('FT2232H', 'U2'), ('flash', 'C31 R3 R4 R5 U3'), ('1.2 V', 'C51 C52 U7'),
    ('3.3 V', 'C49 C50 U6'), ('LEDs, button', 'D2 D3 D4 D5 R23 R24 R25 R26 SW1'), ('EEPROM', 'C47 R8 R9 R10 R11 U4'),
    ('crystal', 'C45 C46 Y1'),
    ('DUT rails', 'C53 C54 C55 C56 C57 C58 R15 R16 R17 R18 R19 R20 R21 R22 U8 U9 U10 U11'),
    ('AVDD', 'C68 C69 C71 R32 R33 U16 U17'), ('ADC, ref', 'C79 C80 C81 C85 C86 C87 C88 R42 R43 R44 R45 U21 U22'),
    ('DAC', 'C73 FB4 R34 U18'), ('bias buffers', 'C75 C76 C77 Q1 R35 R36 R37 R38 R39 U19'),
    ('VS monitor', 'R40 R41 U20'), ('ranges', 'R51 R52 R53 R54 U26'),
]
ISLAND_TEXT = [('boost 7.9 V', 30.0, 1.0, 0), ('5.0 V', 10.4, 1.0, 0), ('5.9 V', 2.3, 15.4, 90)]


def _hits(bd, item, layer):
    """Pads on layer's side (0.1 mm: the mask opening) and silk on layer (0.05 mm) that item's shape meets, as KiCad's
    silk_over_copper / silk_overlap test them (shape against shape; the boxes only pre-filter)."""
    cu = pcbnew.F_Cu if layer == pcbnew.F_SilkS else pcbnew.B_Cu
    me, sh = item.m_Uuid.AsString(), item.GetEffectiveShape(layer)
    g = item.GetBoundingBox()
    g.Inflate(FromMM(0.2))
    out = []
    for fp in bd.b.GetFootprints():
        if not g.Intersects(fp.GetBoundingBox(False, False)):
            continue
        out += [p for p in fp.Pads() if p.IsOnLayer(cu) and g.Intersects(p.GetBoundingBox())
                and sh.Collide(p.GetEffectiveShape(cu), FromMM(0.1))]
        out += [i for i in fp.GraphicalItems() if i.GetLayer() == layer and g.Intersects(i.GetBoundingBox())
                and sh.Collide(i.GetEffectiveShape(layer), FromMM(0.05))]
    out += [i for i in bd.b.GetDrawings() if i.GetLayer() == layer and i.m_Uuid.AsString() != me
            and g.Intersects(i.GetBoundingBox()) and sh.Collide(i.GetEffectiveShape(layer), FromMM(0.05))]
    return out


SILK_STUCK = []


def _mm(v):
    """A board point (IU) in board mm, as bd.P takes it."""
    return ToMM(v.x) - hb.X0, ToMM(v.y) - hb.Y0


def _label(bd, s, spots, layer=pcbnew.F_SilkS, h=0.8, angle=0):
    """Silk text at the first of spots (board mm) clear of pads and other silk; else at the first (listed in
    SILK_STUCK, printed by main)."""
    t = pcbnew.PCB_TEXT(bd.b)
    t.SetText(s)
    t.SetLayer(layer)
    t.SetTextSize(VECTOR2I(FromMM(h), FromMM(h)))
    t.SetTextThickness(FromMM(h * 0.15))
    t.SetTextAngleDegrees(angle)
    t.SetMirrored(layer == pcbnew.B_SilkS)
    bd.b.Add(t)
    for x, y in spots:
        t.SetPosition(bd.P(x, y))
        if not _hits(bd, t, layer):
            return
    t.SetPosition(bd.P(*spots[0]))
    SILK_STUCK.append(s)


def _near(x, y, step=1.0):
    """Candidate spots round (x, y): itself, then up / down, then sideways, widening."""
    return [(x, y)] + [(x + dx * step, y + dy * step) for k in (1, 2, 3)
                       for dx, dy in ((0, -k), (0, k), (-2 * k, 0), (2 * k, 0), (-2 * k, -k), (2 * k, -k))]


def _bounds(bd, refs):
    """Board-mm bbox of the front parts' courtyards and front silk (a pin-1 mark can stand outside the courtyard)."""
    out = []
    for r in refs:
        f = bd.fps[r]
        if f.GetLayer() != pcbnew.F_Cu:
            continue
        out.append(bd.crt(f))
        for g in f.GraphicalItems():
            if g.GetLayer() == pcbnew.F_SilkS:
                bb = g.GetBoundingBox()
                (ax, ay), (bx, by) = _mm(bb.GetOrigin()), _mm(bb.GetEnd())
                out.append((ax, ay, bx, by))
    return (min(b[0] for b in out), min(b[1] for b in out), max(b[2] for b in out), max(b[3] for b in out))


def silk(bd):
    # group boxes first, all of them, then every label (so no label lands on a box drawn after it).  A box takes in
    # any other front part whose courtyard its outline would cut (it would cross that part's pads or silk).
    boxes = []
    for label, refs in GROUPS:
        members = set(refs.split())
        while True:
            x1, y1, x2, y2 = _bounds(bd, members)
            x1, y1, x2, y2 = x1 - 0.3, y1 - 0.3, x2 + 0.3, y2 + 0.3
            cut = []
            for r, f in bd.fps.items():
                if r in members or f.GetLayer() != pcbnew.F_Cu:
                    continue
                c = bd.crt(f)
                meets = c[0] < x2 and x1 < c[2] and c[1] < y2 and y1 < c[3]
                inside = x1 <= c[0] and c[2] <= x2 and y1 <= c[1] and c[3] <= y2
                if meets and not inside:
                    cut.append(r)
            if not cut:
                break
            members |= set(cut)
        for a, b in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
            bd.silk_line(*a, *b)
        boxes.append((label, x1, y1, x2, y2))
    gx1, gy1, gx2, gy2 = GUARD_BOX
    for a, b in (((gx1, gy1), (gx2, gy1)), ((gx2, gy1), (gx2, gy2)), ((gx2, gy2), (gx1, gy2)), ((gx1, gy2), (gx1, gy1))):
        bd.silk_line(*a, *b)
    boxes.append(('mini-SMU', gx1, gy1, gx2, gy2))
    for label, x1, y1, x2, y2 in boxes:
        cx, top, bot = (x1 + x2) / 2, y1 - 0.9, y2 + 0.9
        q = (x2 - x1) / 4
        spots = [(cx, top), (cx, bot), (cx - q, top), (cx + q, top), (cx - q, bot), (cx + q, bot)]
        if y1 < 2.0:
            spots = spots[1:2] + spots[0:1] + spots[2:]
        _label(bd, label, spots, h=0.9)
    for label, x, y, ang in ISLAND_TEXT:
        _label(bd, label, _near(x, y), h=0.8, angle=ang)
    _label(bd, 'mezzanine COB', _near(JX + DX, JY - 9.4), h=0.9)
    _label(bd, 'pin 1', _near(JX + DX + 4.4, JY - 7.2, 0.5), h=0.8)
    _label(bd, 'Pmod', _near(50.0 + DX, 6.8), h=0.8)
    _label(bd, 'USB-C', _near(93.0 + DX, 5.0), h=0.8)
    _label(bd, '16 MHz TCXO', _near(74.5 + DX, 34.1, 0.5), h=0.8)
    _label(bd, 'core  I/O  GND', _near(16.0 + DX, 68.6, 0.5), h=0.8)
    _label(bd, f'{PROJ}  rev A  {DATE}', _near(45.0 + DX, 66.4, 0.5), h=1.0)
    _label(bd, 'wafer.space COB bring-up + gf803 charz tester', _near(45.0 + DX, 68.2, 0.5), h=0.8)
    _label(bd, 'analog island', _near(20.0, 69.0, 0.5), h=1.0)
    for i, net in enumerate(TPS):
        _label(bd, net.lstrip('+').replace('_ISL', '').replace('_MON', ''), _near(TP_X0 + TP_DX * i, 62.6, 0.5),
               h=0.8, angle=90)
    # JP1 left the decoupling ring (B22): its own label beside it
    _label(bd, 'rail decoupling', _near(JX + DX, JY + 11.6, 0.5), pcbnew.B_SilkS, 0.8)
    jp = _mm(bd.fps['JP1'].GetPosition())
    _label(bd, 'AUX jumper', _near(jp[0], jp[1] + 2.0, 0.5) + _near(jp[0], jp[1] - 2.0, 0.5), pcbnew.B_SilkS, 0.8)
    _label(bd, 'contact modes', _near(61.5, 18.4, 0.5), pcbnew.B_SilkS, 0.8)
    _label(bd, 'decoupling, PLL filters', _near(FX + DX, FY + 9.0, 0.5), pcbnew.B_SilkS, 0.8)
    # footprint silk past the board edge (the USB-C and the right-angle Pmod overhang it): 'clipped by board edge'
    lo, hi = bd.P(0, 0), bd.P(W, H)
    for f in bd.fps.values():
        for g in list(f.GraphicalItems()):
            if g.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
                bb = g.GetBoundingBox()
                if bb.GetLeft() < lo.x or bb.GetTop() < lo.y or bb.GetRight() > hi.x or bb.GetBottom() > hi.y:
                    f.Remove(g)


# ---------------------------------------------------------------- files around the board

def write_dru():
    rules = [('via to track', NEXTPCB['via_to_track'], "A.Type == 'Via' && B.Type == 'Track'"),
             ('PTH to track', NEXTPCB['pth_to_track'], "A.Pad_Type == 'Through-hole' && B.Type == 'Track'"),
             ('SMD pad to SMD pad', NEXTPCB['smd_to_smd'], "A.Pad_Type == 'SMD' && B.Pad_Type == 'SMD'"),
             ('pad with hole to pad', NEXTPCB['pth_to_pad'], "A.Pad_Type == 'Through-hole' && B.Type == 'Pad'")]
    text = '(version 1)\n# NextPCB standard process (www.nextpcb.com/pcb-capabilities); written by ' + GEN + '\n'
    for name, mm, cond in rules:
        text += f'\n(rule "NextPCB {name}"\n\t(constraint clearance (min {mm}mm))\n\t(condition "{cond}"))\n'
    # every SMD ground pad has its own via to the GND plane (the router's plane step), so one pour spoke is enough
    # (B15: the routed runs of 2026-11-29 had 19-28 starved_thermal errors at fine-pitch ground pins)
    text += '\n(rule "one pour spoke"\n\t(constraint min_resolved_spokes 1))\n'
    open(os.path.join(OUT, PROJ + '.kicad_dru'), 'w', encoding='utf-8', newline='\n').write(text)


# Default-class signal width (PLAN B18): 0.15 mm, was 0.2.  Six layers, every signal layer next to a plane; the
# fastest Default net is the 60 MHz FIFO; the 0.2 mm tracks cost the crowded middle of the board ~15 % of its room.
DEFAULT_W = 0.15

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
                                "silk_overlap": "warning", "unconnected_items": "error", "hole_to_hole": "error",
                                "track_dangling": "error", "via_dangling": "error"},   # routed board (B15)
            "track_widths": [0.0, 0.127, 0.15, 0.2, 0.3, 0.4, 0.6],
            "via_dimensions": [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.6, "drill": 0.3},
                               {"diameter": 0.8, "drill": 0.4}]}},
        "net_settings": {"meta": {"version": 4}, "classes": [
            dict(name="Default", clearance=0.15, track_width=DEFAULT_W, via_diameter=0.6, via_drill=0.3,
                 priority=2147483647),
            dict(name="DUT", clearance=0.127, track_width=0.127, via_diameter=0.6, via_drill=0.3, priority=0),
            dict(name="USB", clearance=0.15, track_width=0.25, via_diameter=0.6, via_drill=0.3, priority=1,
                 diff_pair_width=0.25, diff_pair_gap=0.15),
            # 0.3 mm / 0.6 mm vias (was 0.4 / 0.8): at most 0.75 A (the USB fuse); the wider ones could not reach the
            # island's SOT-23 and TSSOP pins (routing, 2026-11-29)
            dict(name="Power", clearance=0.2, track_width=0.3, via_diameter=0.6, via_drill=0.3, priority=2),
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


# Routing (PLAN section 7, B14/B15): the board router in router/ -- bridge.py exports the board, Router.java (one JVM,
# 3 GB heap, minutes) routes the whole board in one job (route_plan.make_job: the DUT bundle, the other signals, power,
# then a via per SMD +3V3 pad into the PWR layer's +3V3 pour and a via on a thermal spoke of every SMD ground pad, as
# the kicad_ai_tools kit's gnd_via_check judges it), bridge.py imports, fills and runs DRC.  Freerouting is retired
# for this board (B13: it left 61-205 open after hours).  route_plan refuses to start a step without the memory for it.
# The router is deterministic: the same board, job and seed give the same route (bridge.export numbers nets and
# orders pads canonically, so a regenerated board gives the same input).  ROUTE_FIRST is the first pass that led to
# the best board of the seeded batches on this placement (PLAN section 7: w6, B24; the PWR layer at 1.5, not 6.0, and
# the iCE40's +1V2 vias straight inward), ROUTE_AGAIN the second passes after it, in order, as (seed, r[, job
# lines]): each routes the still-open nets again, and with r > 0 also every net with copper within r mm of a pin
# left open (route_plan.resume neighbors).
ROUTE_FIRST = dict(extra='SEED 6;LCOST PWR 1.5', j1_mode='split', fix=('j1', 'pwin'), anchors=True, rn_avoid=4.0,
                   order='name')
ROUTE_AGAIN = [(1, 0.0, 'LCOST PWR 1.5')]


ROUTE_WORK = os.path.join(os.path.dirname(REPO), 'build', 'boards', PROJ, 'route')   # route_plan's work dir (REPO is boards/)
ROUTED_JSON = os.path.join(ROUTE_WORK, 'routed.json')


def route_fresh():
    """route() in a fresh KiCad python.  In the process that built the board, pcbnew keeps the project it made when
    the board was saved, before project_file() wrote the net classes: LoadBoard there gave every net the Default
    class, so the router's export had no DUT / DUT_PWR / Analog / Power / USB nets (no J1 fan-outs, Default widths;
    2026-12-01, the first --route rebuild).  The seeded batches each ran in a process of their own."""
    if os.path.exists(ROUTED_JSON):
        os.remove(ROUTED_JSON)
    subprocess.run([sys.executable, os.path.abspath(__file__), '--route-only'], check=True)
    return json.load(open(ROUTED_JSON, encoding='utf-8'))


def route(pcb):
    """Routes the board in place with the board router, adds the GUARD pour, then stitches every lost piece of GND
    pour it can (route_plan.stitch; none inside the GUARD box) and routes the fences of the rest again
    (pour_repair).  Only with --route.  The log is renders/route.log; the
    router's own progress is build/boards/<proj>/route/router.log."""
    sys.path.insert(0, os.path.join(HERE, 'router'))
    import route_plan
    lines = []

    def log(s):
        lines.append(str(s))
        print(s, flush=True)

    jx, jy = hb.X0 + JX + DX, hb.Y0 + JY          # J1 on the sheet: its ring of arrays and the switches beside it
    # the island's lines arrive at U1's far (east) side; each pin gets its own via first (B17)
    where = dict(plus3_x0=hb.X0 + ISLAND_X + 0.9, log=log, ring=(jx - 14, jy - 15, jx + 22, jy + 24),
                 fan_pins=[f'U1:{p}' for p in sorted(ISLAND_IO)])
    res = route_plan.route(pcb, **where, **ROUTE_FIRST)
    prev = os.path.join(ROUTE_WORK, 'routed.rt')
    for k, (seed, near, *more) in enumerate(ROUTE_AGAIN):     # second passes over the nets still open
        if not res['failed']:
            break
        again = {o: ROUTE_FIRST[o] for o in ('j1_mode', 'fix', 'rn_avoid')}
        res = route_plan.resume(pcb, prev, out_name=f'again{k + 1}', extra=';'.join([f'SEED {seed}'] + more),
                                neighbors=near, **where, **again)
        prev = res.get('out', prev)
    add_guard(pcb)
    gx0, gy0, gx1, gy1 = GUARD_BOX
    excl = [(hb.X0 + gx0 - 0.5, hb.Y0 + gy0 - 0.5, hb.X0 + gx1 + 0.5, hb.Y0 + gy1 + 0.5)]
    pieces, stitched = route_plan.stitch(pcb, exclude=excl, log=log)
    # the pieces no via can reach: their fence nets routed again round them (pour_repair; kept only if better)
    import pour_repair
    again = {o: ROUTE_FIRST[o] for o in ('j1_mode', 'fix', 'rn_avoid')}
    before, after = pour_repair.repair(pcb, prev, where, again, stitch_exclude=excl, log=log)
    with open(os.path.join(OUT, 'renders', 'route.log'), 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(lines) + '\n')
    return dict(failed=res['failed'], stat=res['stat'], drc=res['drc'], stitch=[pieces, stitched],
                pour=[before, after])


def write_gnd_via_ignore(bd):
    """gnd_via_ignore.txt next to the board (read by the kit's gnd_via_place.py / gnd_via_check.py): ground pads that
    need no via of their own.  The mode expander (TCA9534 0x21: A0 = pin 1 high, A1 / A2 = pins 2-3 low): pins 2 and
    3 are both GND at 0.65 mm pitch, too close for a via on each outward spoke (0.6 mm vias); pin 3 has the via, and
    the B.Cu pour joins the two pads (0.25 mm apart, same net)."""
    exp = [r for r, fp in bd.fps.items() if fp.GetValue() == 'TCA9534'
           and {p.GetNumber(): p.GetNetname() for p in fp.Pads()}.get('1') == '+3V3']
    assert len(exp) == 1, exp
    nets = {p.GetNumber(): p.GetNetname() for p in bd.fps[exp[0]].Pads()}
    assert nets['2'] == nets['3'] == 'GND', nets
    with open(os.path.join(OUT, 'gnd_via_ignore.txt'), 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(f'# written by {GEN}\n{exp[0]}:2  # TCA9534 0x21 A1 strap: pin 3 beside it is GND with a via; the '
                 f'pour joins the two pads\n')


def route_text(routed):
    """The README's routing section."""
    how = ("`--route` runs the board router in [`router/`](../gen/router/) (PLAN section 7): `bridge.py` exports the "
           "board, `Router.java` routes it in one job -- A* on a 0.05 mm grid over F.Cu, SIG2, SIG3, B.Cu and PWR (a "
           "little dearer: its +3V3 pour must stay whole), with this board's clearances checked exactly, rip-up and "
           "reroute with history "
           "costs, neck-down at fine-pitch pins. Order: a via per SMD +3V3 pad into the PWR layer's +3V3 pour and a "
           "via on a thermal spoke of every SMD ground pad (the kicad_ai_tools kit's `gnd_via_check.py` rule), the "
           "island's +3V3 tree; then the J1 -> 100 ohm -> iCE40 bundle and the nets of the parts round J1; then the "
           "other signals and power. The west arrays' FPGA pads, J1's DUT rail pins and the iCE40's island pins join "
           "their nets through a via of their own (fan-out, PLAN B17); J1's rail and analog fan-outs are laid first and "
           "locked, the iCE40's +1V2 pins each get a locked via straight in under the package, and the island's +3V3 "
           "reaches the PWR pour through two locked anchor vias (B19). Then second "
           "passes over the nets still open (seed, and the radius of the neighbourhood routed again with them: "
           f"{', '.join(f'{a[0]} / {a[1]:g} mm' + ''.join(f' ({m})' for m in a[2:]) for a in ROUTE_AGAIN)}; the "
           "router is deterministic, so this rebuilds "
           "the same board). `bridge.py` imports each result, fills the zones and runs DRC; then the "
           "GUARD pour (`add_guard`) and one GND via into each piece of pour the routing cut off "
           "(`route_plan.stitch`). Log: `renders/route.log`.")
    if not routed:
        return how + "\n\nNot run yet."
    fails = '\n'.join(f'    {ln}' for ln in routed['failed']) or '    (none)'
    st = routed.get('stitch')
    sti = f"\n\nStitching: {st[1]} of {st[0]} cut-off pieces of GND pour joined." if st else ''
    po = routed.get('pour')
    if po:
        b, a = po

        def say(p):
            return (f"{len(p['pieces'])} lost pieces of 2 mm² or more, reach "
                    + ', '.join(f"{k.replace('GND ', '')} {v:g} %" for k, v in sorted(p['reach'].items())))
        sti += f"\n\nGND pour (In1 counted as ground): {say(b)} after stitching; {say(a)} after the fence repair."
    return f"{how}\n\n    {routed['stat']}\n\nNot routed:\n\n{fails}{sti}"


def add_guard(pcb):
    """After routing: the driven guard (net GUARD, the set point) poured on F.Cu over the SMU front end, above GND, so
    FORCE, SENSE and the range nodes are surrounded by copper at their own potential (charz tester v2's method; it is
    added after routing so the GUARD pins are joined by tracks, not by a pour that may not reach them)."""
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
    status = (f"**routed** ({DATE}): {len(routed['failed'])} router task(s) left, DRC errors "
              f"{sum(routed['drc']['errors'].values())}, {routed['drc']['unconnected']} unconnected" if routed else
              f"**placed, not routed** ({DATE})")
    pwr_text = (f"+3V3 pour + signals east of x = {ISLAND_X:.0f} mm and GND under the island")
    stack_text = (f"Stack-up and rules as the bring-up board: 4-layer 1.6 mm FR-4 for NextPCB's standard process, F.Cu "
                  f"signals + GND pour, In1 solid GND, In2 (PWR) {pwr_text}, B.Cu signals + GND pour."
                  if LAYERS == 4 else
                  f"6-layer 1.6 mm FR-4 for NextPCB's standard process (the bring-up board's rules; PLAN.md B15): F.Cu "
                  f"signals + GND pour, In1 solid GND, In2 / In3 (SIG2 / SIG3) signals, In4 (PWR) {pwr_text}, B.Cu "
                  f"signals + GND pour.")
    text = f"""# {PROJ}

One tester for both jobs that lga_tests split over two boards: **bring-up of any wafer.space die** on the mezzanine
COB (the `mezz70-ice40-bringup` board, `lga_tests/docs/bringup.html`) and **characterization of the gf803 FPGA die**
(`mezz70-ice40-charz-tester`, `dies/fpga/PLAN.md` §6 and F2). Design notes and decisions: [PLAN.md](PLAN.md).

Status: {status}. {f['parts']} parts, {f['nets']} nets, {W:.0f} x {H:.0f} mm, {LAYERS} layers.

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

Island pins: {', '.join(f'{p} {n}' for p, n in sorted(ISLAND_IO.items()))}. Spare: 81, 90, 110, 122, 124.
I²C bus 1 (62 SCL / 63 SDA): INA226 0x40 core, 0x41 I/O, 0x42 VS; TCA9534 0x20 ranges, 0x21 modes.
I²C bus 2 (120 SCL2 / 121 SDA2, B20): INA226 0x43 AVDD; MCP4728 0x60; TMP117 0x48 (B21).
Full list: `gateware/pins.pcf`.

## Board

{stack_text} The GUARD pour over the SMU front end ({GUARD_BOX[0]:.0f}–{GUARD_BOX[2]:.0f} × {GUARD_BOX[1]:.0f}–{GUARD_BOX[3]:.0f} mm,
F.Cu) is added after routing (`add_guard`). Net classes: the bring-up board's, plus Analog (0.127 mm) for the
contact and front-end nets.

Courtyard overlaps (same side): {ov}. Front parts under the COB: {', '.join(f['under_cob']) or 'none'}. Parts off the
board: {', '.join(f['off_board']) or 'none'}.

DRC (kicad-cli, all severities, with schematic parity, `renders/drc.json`): {viol}; {drc_['unconnected']}
unconnected{'' if routed else ' (nothing is routed yet)'}. Schematic parity: {par}.

Renders (`renders/`): `top.png`, `bottom.png`, `top-oblique.png`.

## Routing

{route_text(routed)}

## To check before ordering

See [PLAN.md](PLAN.md) section 6 (pin tables typed from data sheets, the receptacle land pattern, footprints chosen
as stand-ins).
"""
    open(os.path.join(OUT, 'README.md'), 'w', encoding='utf-8', newline='\n').write(text)


# ---------------------------------------------------------------- main

def main(argv):
    if '--route-only' in argv:              # route_fresh's child: route the board as saved, in a fresh pcbnew
        routed = route(os.path.join(OUT, PROJ + '.kicad_pcb'))
        json.dump(routed, open(ROUTED_JSON, 'w', encoding='utf-8'), indent=1)
        return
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
    for ref, (x, y, rot) in HAND.items():
        bd.fps[ref].SetOrientationDegrees(rot)
        bd.fps[ref].SetPosition(bd.P(x, y))
    bd.planes()
    silk(bd)
    if SILK_STUCK:
        print('silk: no clear spot for', SILK_STUCK)
    pcb = bd.save()
    write_gnd_via_ignore(bd)
    project_file(d)
    ov, off, cob = bd.overlaps(), bd.off_board(), bd.under_cob()
    print(f'board: {len(bd.fps)} footprints, {len(bd.nets)} nets; USB-C at {usb_rot}°; not settled {unsettled}; '
          f'overlaps {ov}; under the COB {cob}; off board {off}')
    routed = None
    if '--route' in argv:
        routed = route_fresh()
        project_file(d)
    dr = drc(pcb)
    print('DRC', dr)
    pins = write_pcf(sig)
    by_tpl = Counter(p['tpl'] for p in parts if not p['ref'].startswith('#'))
    facts = dict(parts=sum(by_tpl.values()), nets=len(bd.nets), w=W, h=H, layers=LAYERS, erc=erc_, drc=dr,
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
