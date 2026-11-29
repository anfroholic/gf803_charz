"""Part data for the test harness board (harness_lib.py, harness_design.py, harness_board.py): pin tables read from
the datasheets on 2026-10-22, the ECP5 ball map from Lattice's pinout CSV, package constants.  Pure data, no KiCad.

Pin tables are lists of (number, name, type) with KiCad's electrical types.  A table marked VERIFY has pins read
from secondary sources (search snippets) and must be checked against the datasheet before an order.
"""
import csv
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))

# ---------------------------------------------------------------- Lattice ECP5-5G, caBGA554
# Lattice "ECP5UM5G-85 Pinout" CSV v1.0 (2016-02-23), latticesemi.com view_document?document_id=51579, read 2026-10-22.
ECP5_CSV = os.path.join(REPO, 'reference', 'lattice', 'ECP5UM5G-85_pinout.csv')
ECP5_PKG = 'CABGA554'
ECP5_PART = 'LFE5UM5G-85F-8BG554C'
# 26 x 26 ball matrix (rows G and Y and parts of columns 7 and 20 are not populated: 554 balls), JEDEC row letters
ECP5_ROWS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J', 'K', 'L', 'M', 'N', 'P', 'R', 'T', 'U', 'V', 'W', 'Y',
             'AA', 'AB', 'AC', 'AD', 'AE', 'AF']
ECP5 = dict(pitch=0.8, body=23.0, pad=0.4, n=26, fp='Lattice_caBGA-554_23x23mm_Layout26x26_P0.8mm')


def ecp5_balls(path=ECP5_CSV):
    """ball -> dict(func, bank, dual, diff, dqs, row, col) for every ball of the caBGA554 (554 entries).  row / col
    are 0-based matrix indices (row A = 0, column 1 = 0); x = (col - 12.5) * pitch, y = (row - 12.5) * pitch in the
    top view."""
    if not os.path.exists(path):
        raise SystemExit(f'{path} missing: download "ECP5UM5G-85 Pinout" (CSV) from latticesemi.com, document 51579')
    rows = list(csv.reader(open(path, encoding='utf-8', errors='replace')))
    hdr = next(r for r in rows if r and r[0] == 'PAD')
    col = {h: k for k, h in enumerate(hdr)}
    out = {}
    for r in rows[rows.index(hdr) + 1:]:
        if len(r) < len(hdr):
            continue
        ball = r[col[ECP5_PKG]]
        if ball in ('', '-'):
            continue
        m = re.match(r'([A-Z]+)(\d+)$', ball)
        assert m and ball not in out, ball
        out[ball] = dict(func=r[col['Pin/Ball Function']], bank=r[col['Bank']], dual=r[col['Dual Function']],
                         diff=r[col['Differential']], hs=r[col['High Speed']], dqs=r[col['DQS']],
                         row=ECP5_ROWS.index(m.group(1)), col=int(m.group(2)) - 1)
    assert len(out) == 554, len(out)
    return out


def ecp5_io(balls):
    """The 259 user I/O balls: ball -> info, func PL/PR/PT/PB."""
    return {b: v for b, v in balls.items() if re.match(r'P[LRTB]\d+[A-D]$', v['func'])}


# the ECP5-5G supplies (ECP5 / ECP5-5G data sheet FPGA-DS-02012, recommended operating conditions): the -5G core is
# 1.2 V (the plain ECP5 is 1.1 V); SERDES VCCA / VCCHRX / VCCHTX 1.2 V, VCCAUX and VCCAUXA 2.5 V
ECP5_RAILS = {'VCC': '+1V2', 'VCCAUX': '+2V5', 'VCCA': '+1V2_A', 'VCCAUXA': '+2V5_A', 'VCCHRX': '+1V2_A',
              'VCCHTX': '+1V2_A'}
# sysCONFIG: master SPI boot uses these dual-function balls of bank 8 (ECP5 sysCONFIG usage guide)
ECP5_SPI_FLASH = {'CCLK': 'CLK', 'HOLDN/DI/BUSY/CSSPIN/CEN': 'CS', 'D0/MOSI/IO0': 'MOSI', 'D1/MISO/IO1': 'MISO'}

# ---------------------------------------------------------------- pin tables
# TI TMUX1119 (SLDS... rev 2024), SC70-6 (DCK) and SOT-23-6 (DBV) share the numbering
TMUX1119 = [(1, 'SEL', 'input'), (2, 'VDD', 'power_in'), (3, 'GND', 'power_in'), (4, 'S1', 'passive'),
            (5, 'D', 'passive'), (6, 'S2', 'passive')]
# TI DAC80508 (SLASEL1D), WQFN-16 (RTE), thermal pad = pin 17 (connect to GND)
DAC80508 = [(1, 'REF', 'passive'), (2, 'OUT0', 'output'), (3, 'OUT1', 'output'), (4, 'OUT2', 'output'),
            (5, 'OUT3', 'output'), (6, 'GND', 'power_in'), (7, 'VDD', 'power_in'), (8, 'OUT4', 'output'),
            (9, 'OUT5', 'output'), (10, 'OUT6', 'output'), (11, 'OUT7', 'output'), (12, '~{CS}', 'input'),
            (13, 'SCLK', 'input'), (14, 'SDI', 'input'), (15, 'SDO/~{ALARM}', 'tri_state'), (16, 'VIO', 'power_in'),
            (17, 'EP', 'passive')]
# TI INA226 (SBOS547C), VSSOP-10 (DGS)
INA226 = [(1, 'A1', 'input'), (2, 'A0', 'input'), (3, '~{ALERT}', 'open_collector'), (4, 'SDA', 'bidirectional'),
          (5, 'SCL', 'input'), (6, 'VS', 'power_in'), (7, 'GND', 'power_in'), (8, 'VBUS', 'input'),
          (9, 'IN-', 'input'), (10, 'IN+', 'input')]
# TI INA301 (SBOS713A), VSSOP-8 (DGK)
INA301 = [(1, 'VS', 'power_in'), (2, 'OUT', 'output'), (3, 'LIMIT', 'input'), (4, 'GND', 'power_in'),
          (5, 'RESET', 'input'), (6, '~{ALERT}', 'open_collector'), (7, 'IN-', 'input'), (8, 'IN+', 'input')]
# TI ADS8866 (SBAS614C), VSSOP-10 (DGS); 16-bit SAR, chains on DIN -> DOUT with a shared CONVST
ADS8866 = [(1, 'REF', 'passive'), (2, 'AVDD', 'power_in'), (3, 'AINP', 'input'), (4, 'AINN', 'input'),
           (5, 'GND', 'power_in'), (6, 'CONVST', 'input'), (7, 'DOUT', 'output'), (8, 'SCLK', 'input'),
           (9, 'DIN', 'input'), (10, 'DVDD', 'power_in')]
# ADI AD5522 rev F (Table 6, exposed pad on the bottom = pin 81, internally AVSS), TQFP-80 14 x 14 mm 0.65 mm
_AD5522_SIDES = {
    1: 'AVDD', 2: 'CFF0', 3: 'CCOMP0', 4: 'EXTMEASIH0', 5: 'EXTMEASIL0', 6: 'FOH0', 7: 'GUARD0',
    8: 'GUARDIN0/DUTGND0', 9: 'MEASVH0', 10: 'AGND', 11: 'AGND', 12: 'MEASVH2', 13: 'GUARDIN2/DUTGND2',
    14: 'GUARD2', 15: 'FOH2', 16: 'EXTMEASIL2', 17: 'EXTMEASIH2', 18: 'CCOMP2', 19: 'CFF2', 20: 'AVDD',
    21: 'EXTFOH2', 22: 'AVSS', 23: 'BUSY', 24: 'SCLK', 25: 'CPOL0/SCLK', 26: 'CPOH0/SDI', 27: 'SDI', 28: 'SYNC',
    29: 'CPOL1/SYNC', 30: 'DGND', 31: 'CPOH1/SDO', 32: 'SDO', 33: 'LOAD', 34: 'DVCC', 35: 'CPOL2/CPO0',
    36: 'CPOH2/CPO1', 37: 'CPOL3/CPO2', 38: 'CPOH3/CPO3', 39: 'AVSS', 40: 'EXTFOH3',
    41: 'AVDD', 42: 'CFF3', 43: 'CCOMP3', 44: 'EXTMEASIH3', 45: 'EXTMEASIL3', 46: 'FOH3', 47: 'GUARD3',
    48: 'GUARDIN3/DUTGND3', 49: 'MEASVH3', 50: 'AGND', 51: 'AGND', 52: 'MEASVH1', 53: 'GUARDIN1/DUTGND1',
    54: 'GUARD1', 55: 'FOH1', 56: 'EXTMEASIL1', 57: 'EXTMEASIH1', 58: 'CCOMP1', 59: 'CFF1', 60: 'AVDD',
    61: 'EXTFOH1', 62: 'AVSS', 63: 'MEASOUT3', 64: 'MEASOUT2', 65: 'MEASOUT1', 66: 'MEASOUT0', 67: 'AVSS',
    68: 'SYS_FORCE', 69: 'AGND', 70: 'SYS_SENSE', 71: 'REFGND', 72: 'VREF', 73: 'DUTGND', 74: 'AVDD',
    75: 'SPI/~{LVDS}', 76: '~{CGALM}', 77: '~{TMPALM}', 78: '~{RESET}', 79: 'AVSS', 80: 'EXTFOH0', 81: 'EP'}


def _ad5522_type(name):
    if name in ('AVDD', 'AVSS', 'AGND', 'DGND', 'DVCC', 'REFGND'):
        return 'power_in'
    if name.startswith(('FOH', 'EXTFOH', 'GUARD', 'MEASOUT', 'SYS_SENSE')) and not name.startswith('GUARDIN'):
        return 'output'
    if name == 'SDO':
        return 'tri_state'
    if name.startswith(('CPO', 'BUSY', '~{CGALM}', '~{TMPALM}')):
        return 'open_collector' if name in ('BUSY', '~{CGALM}', '~{TMPALM}') else 'output'
    if name in ('SCLK', 'SDI', 'SYNC', 'LOAD', '~{RESET}', 'SPI/~{LVDS}'):
        return 'input'
    return 'passive'


AD5522 = [(n, nm, _ad5522_type(nm)) for n, nm in sorted(_AD5522_SIDES.items())]
AD5522_GROUPS = dict(AVDD=(1, 20, 41, 60, 74), AVSS=(22, 39, 62, 67, 79, 81), AGND=(10, 11, 50, 51, 69))
AD5522_CAPS = dict(ccomp='100p', cff='220p')     # Table 1 test conditions: CCOMPx = 100 pF, CFFx = 220 pF
# AD5522 operating conditions (Table 1): AVDD >= 10 V, AVSS <= -5 V, 20 V <= AVDD - AVSS <= 33 V, DVCC 2.3-5.25 V,
# VREF 5 V; FOH range AVSS + 4 V to AVDD - 4 V.  Chosen: AVDD +12 V, AVSS -10 V (22 V span, FOH -6 to +8 V).

# ADI ADGM1004 rev E, 24-lead LFCSP 5 x 4 x 1.45 mm, SP4T MEMS with its driver.  Pins 1-5, 7, 10-12, 15, 18, 20, 23,
# 24 and the two exposed pads are from the datasheet text; pins 6, 8, 9, 13, 14, 16, 17, 19, 21, 22 are GND by the
# figure's symmetry.  VERIFY against Figure 5 / Table 5 before an order.
ADGM1004 = [(1, 'IN1/SDI', 'input'), (2, 'IN2/~{CS}', 'input'), (3, 'IN3/SCLK', 'input'), (4, 'IN4/SDO', 'bidirectional'),
            (5, 'GND', 'power_in'), (6, 'GND', 'power_in'), (7, 'EXTD_EN', 'input'), (8, 'GND', 'power_in'),
            (9, 'GND', 'power_in'), (10, 'RF4', 'passive'), (11, 'GND', 'power_in'), (12, 'RF3', 'passive'),
            (13, 'GND', 'power_in'), (14, 'GND', 'power_in'), (15, 'RFC', 'passive'), (16, 'GND', 'power_in'),
            (17, 'GND', 'power_in'), (18, 'RF2', 'passive'), (19, 'GND', 'power_in'), (20, 'RF1', 'passive'),
            (21, 'GND', 'power_in'), (22, 'GND', 'power_in'), (23, 'VDD', 'power_in'), (24, 'VCP', 'passive'),
            (25, 'EP1', 'passive'), (26, 'EP2', 'passive')]
ADGM1004_VERIFY = (6, 8, 9, 13, 14, 16, 17, 19, 21, 22)
# LFCSP 5 x 4 mm: 7 leads on each 5 mm side, 5 on each 4 mm side, 0.5 mm pitch; lead 0.25 x 0.4 mm; the two exposed
# pads side by side under the body (sizes assumed, VERIFY against the outline drawing)
ADGM1004_PKG = dict(body=(5.0, 4.0), pitch=0.5, lead=(0.25, 0.4), long=7, short=5, ep=(1.4, 1.6), ep_dx=1.0,
                    fp='Analog_LFCSP-24_5x4mm_P0.5mm_ADGM1004')

# generic 6-pin 2.5 x 2.0 mm LVDS oscillator (Kyocera KC2520Z-class, SiTime SiT9120 pinout): 1 OE, 2 NC, 3 GND,
# 4 OUT-, 5 OUT+, 6 VDD
OSC_LVDS = [(1, 'OE', 'input'), (2, 'NC', 'no_connect'), (3, 'GND', 'power_in'), (4, 'OUT-', 'output'),
            (5, 'OUT+', 'output'), (6, 'VDD', 'power_in')]

# Omron G6K-2F-Y (KiCad Relay:G6K-2 symbol, pins 1-8 as the footprint pads): coil 1 / 8, pole 1 = 2 / 3 / 4, pole 2 =
# 5 / 6 / 7 with 3 and 6 the common contacts.  Which of 2 / 4 (and 7 / 5) is NO is assumed: VERIFY on the data sheet.
G6K = dict(coil=('1', '8'), com=('3', '6'), no=('2', '7'), nc=('4', '5'))

# ---------------------------------------------------------------- the clamshell socket (no part chosen yet)
# Generic Ironwood CBT-class clamshell over a 9.5 mm LGA-100: body 32 x 32 mm on the land pattern, four M2.5 screws
# through the board to a backing plate, two alignment pins (unequal, so the socket is keyed).  Nothing taller than
# 2 mm inside the body, nothing within 1 mm of the body.
SOCKET = dict(body=32.0, screw=(13.0, 2.7), align=((0.0, -14.5, 1.0), (0.0, 14.5, 1.2)), keep=1.0,
              fp='Socket_LGA100_Clamshell_32mm')
