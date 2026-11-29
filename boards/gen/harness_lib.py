"""Library side of the test harness generator: the project-local symbol library Harness.kicad_sym and footprint
library Harness.pretty in breakouts/lga100-test-harness/lib/, and a loader for the symbols of KiCad's own libraries
(pin tables and flattened definitions for embedding in the schematic).

    python tools/lga/harness_lib.py     # writes the libraries and checks them with kicad-cli (svg exports)

Custom symbols (box style, pins on the left and right): TMUX1119, DAC80508, INA226, INA301, ADS8866, AD5522 (3 units),
ADGM1004, an LVDS oscillator, and the ECP5-5G in caBGA554 (one unit per bank, plus SERDES, config, supplies and GND)
from Lattice's pinout CSV (harness_data.ecp5_balls).  Custom footprints: the 554-ball BGA, the ADGM1004 LFCSP-24,
the generic clamshell socket.  Everything else comes from KiCad 10's libraries.
"""
import copy
import math
import os
import re
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness_data as hd  # noqa: E402
from common import KI_FP, KI_SYM, KICAD_CLI, REPO  # noqa: E402,F401
from sexpr import parse, children, child, dumps, q  # noqa: E402

PROJ = 'lga100-test-harness'
OUT = os.path.join(REPO, 'breakouts', PROJ)
LIB_DIR = os.path.join(OUT, 'lib')
SYM_LIB = 'Harness'
FP_LIB = 'Harness'
WS_SYM = os.path.join(REPO, 'lib', 'WaferSpace_LGA.kicad_sym')
NS = uuid.UUID('7b1b3c4e-5a6d-4e7f-8a9b-0c1d2e3f4a5b')


def configure(proj, out, lib):
    """Point the symbol loader at another board's project library (bringup_board.py): <out>/lib/<lib>.kicad_sym and
    <lib>.pretty.  The harness itself never calls this."""
    global PROJ, OUT, LIB_DIR, SYM_LIB, FP_LIB
    PROJ, OUT, LIB_DIR, SYM_LIB, FP_LIB = proj, out, os.path.join(out, 'lib'), lib, lib
    _LIBS.pop(lib, None)


def uid(*key):
    """A stable UUID for a key (the same board on every run)."""
    return str(uuid.uuid5(NS, '|'.join(str(k) for k in key)))


# ---------------------------------------------------------------- symbol text

def _font(size=1.27):
    return f'(effects (font (size {size} {size})))'


def _prop(name, value, x, y, hide=False, just=None):
    h = ' (hide yes)' if hide else ''
    j = f' (justify {just})' if just else ''
    return f'(property "{name}" "{value}" (at {x} {y} 0) (show_name no) (do_not_autoplace no){h} (effects (font (size 1.27 1.27)){j}))'


def _pin(ptype, x, y, ang, name, num, length=2.54):
    return (f'(pin {ptype} line (at {x} {y} {ang}) (length {length}) '
            f'(name "{name}" {_font()}) (number "{num}" {_font()}))')


def box_symbol(name, units, ref='U', value=None, footprint='', desc='', keywords='', datasheet=''):
    """A box symbol.  units: list of (unit_name, left, right) with left / right lists of (num, name, type); one entry
    = a single-unit symbol.  Pins are 2.54 mm apart, stubs 2.54 mm; the box is as wide as the longest pair of names.
    Returns the s-expression text of the symbol (lib or embedded form, the same)."""
    value = value or name
    out = [f'(symbol "{name}" (pin_names (offset 1.016)) (exclude_from_sim no) (in_bom yes) (on_board yes) '
           f'(in_pos_files yes) (duplicate_pin_numbers_are_jumpers no)']
    # box size from the biggest unit
    W = H = 0
    for _, left, right in units:
        ml = max([len(n) for _, n, _ in left] + [0])
        mr = max([len(n) for _, n, _ in right] + [0])
        W = max(W, 2.54 * math.ceil((1.0 * (ml + mr) + 4) / 2.54))
        H = max(H, 2.54 * (max(len(left), len(right)) + 1))
    W = max(W, 10.16)
    hx, hy = W / 2, H / 2
    out.append(_prop('Reference', ref, -hx, hy + 1.27, just='left'))
    out.append(_prop('Value', value, -hx, -hy - 1.27, just='left'))
    out.append(_prop('Footprint', footprint, 0, 0, hide=True))
    out.append(_prop('Datasheet', datasheet, 0, 0, hide=True))
    out.append(_prop('Description', desc, 0, 0, hide=True))
    if keywords:
        out.append(_prop('ki_keywords', keywords, 0, 0, hide=True))
    for u, (uname, left, right) in enumerate(units, 1):
        n = max(len(left), len(right))
        uh = 2.54 * (n + 1) / 2
        out.append(f'(symbol "{name}_{u}_1" (rectangle (start {-hx} {uh}) (end {hx} {-uh}) '
                   f'(stroke (width 0.254) (type default)) (fill (type background)))')
        if len(units) > 1:
            out.append(f'(text "{uname}" (at 0 {uh - 1.27} 0) {_font(1.0)})')
        for i, (num, pname, ptype) in enumerate(left):
            y = uh - 2.54 * (i + 1)
            out.append(_pin(ptype, -hx - 2.54, round(y, 3), 0, pname, num))
        for i, (num, pname, ptype) in enumerate(right):
            y = uh - 2.54 * (i + 1)
            out.append(_pin(ptype, hx + 2.54, round(y, 3), 180, pname, num))
        out.append(')')
    out.append('(embedded_fonts no))')
    return '\n'.join(out)


def split_lr(pins, left_nums):
    """(left, right) pin lists from a pin table, left_nums the numbers that go left (the rest right, table order)."""
    left = [p for n in left_nums for p in pins if str(p[0]) == str(n)]
    right = [p for p in pins if str(p[0]) not in {str(n) for n in left_nums}]
    return [(str(a), b, c) for a, b, c in left], [(str(a), b, c) for a, b, c in right]


def by_name(pins, names):
    return [(str(a), b, c) for nm in names for a, b, c in pins if b == nm]


def by_num(pins, nums):
    return [(str(a), b, c) for n in nums for a, b, c in pins if a == n]


def custom_symbols():
    """name -> symbol text for the Harness library."""
    S = {}
    p = hd.TMUX1119
    S['TMUX1119'] = box_symbol('TMUX1119', [('', by_num(p, (1, 2, 3)), by_num(p, (4, 5, 6)))],
                               footprint='Package_TO_SOT_SMD:SOT-363_SC-70-6',
                               desc='2:1 1-channel precision analog switch, 5.5 V, 3 pA leakage, 250 MHz, SC70-6 (DCK)',
                               keywords='analog switch mux SPDT', datasheet='https://www.ti.com/lit/ds/symlink/tmux1119.pdf')
    p = hd.DAC80508
    S['DAC80508'] = box_symbol('DAC80508', [('', by_num(p, (1, 7, 16, 6, 17, 12, 13, 14, 15)), by_num(p, range(2, 12)))],
                               footprint='Package_DFN_QFN:WQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm',
                               desc='8-channel 16-bit DAC, 2.5 V reference, SPI, WQFN-16 (RTE)',
                               keywords='dac octal', datasheet='https://www.ti.com/lit/ds/symlink/dac80508.pdf')
    p = hd.INA226
    S['INA226'] = box_symbol('INA226', [('', by_num(p, (10, 9, 8, 6, 7)), by_num(p, (2, 1, 4, 5, 3)))],
                             footprint='Package_SO:MSOP-10_3x3mm_P0.5mm',
                             desc='Current / voltage / power monitor, 16-bit, I2C, 36 V bus, 2.5 uV LSB, VSSOP-10',
                             keywords='current sense monitor i2c', datasheet='https://www.ti.com/lit/ds/symlink/ina226.pdf')
    p = hd.INA301
    S['INA301'] = box_symbol('INA301', [('', by_num(p, (8, 7, 1, 4)), by_num(p, (2, 3, 5, 6)))],
                             footprint='Package_SO:VSSOP-8_3x3mm_P0.65mm',
                             desc='High-speed current sense amplifier with 1 us overcurrent comparator, VSSOP-8 (DGK)',
                             keywords='current sense comparator trip', datasheet='https://www.ti.com/lit/ds/symlink/ina301.pdf')
    p = hd.ADS8866
    S['ADS8866'] = box_symbol('ADS8866', [('', by_num(p, (3, 4, 1, 2, 10, 5)), by_num(p, (6, 8, 9, 7)))],
                              footprint='Package_SO:MSOP-10_3x3mm_P0.5mm',
                              desc='16-bit 100 kSPS SAR ADC, SPI, daisy-chain, VSSOP-10 (DGS)',
                              keywords='adc sar', datasheet='https://www.ti.com/lit/ds/symlink/ads8866.pdf')
    p = hd.AD5522
    ch = lambda c: by_name(p, [f'FOH{c}', f'MEASVH{c}', f'EXTFOH{c}', f'EXTMEASIH{c}', f'EXTMEASIL{c}', f'GUARD{c}',
                               f'GUARDIN{c}/DUTGND{c}', f'CCOMP{c}', f'CFF{c}', f'MEASOUT{c}'])
    sup_l = by_name(p, ['AVDD', 'AVSS', 'EP', 'AGND', 'DGND', 'DVCC', 'VREF', 'REFGND', 'DUTGND', 'SYS_FORCE',
                        'SYS_SENSE'])
    dig_r = by_name(p, ['SCLK', 'SDI', 'SDO', 'SYNC', 'LOAD', 'BUSY', '~{RESET}', 'SPI/~{LVDS}', '~{CGALM}', '~{TMPALM}',
                        'CPOL0/SCLK', 'CPOH0/SDI', 'CPOL1/SYNC', 'CPOH1/SDO', 'CPOL2/CPO0', 'CPOH2/CPO1',
                        'CPOL3/CPO2', 'CPOH3/CPO3'])
    S['AD5522'] = box_symbol('AD5522', [('channels 0 / 1', ch(0), ch(1)), ('channels 2 / 3', ch(2), ch(3)),
                                        ('supplies / interface', sup_l, dig_r)],
                             footprint='Package_QFP:LQFP-80_14x14mm_P0.65mm',
                             desc='Quad parametric measurement unit with 16-bit DACs, +-80 mA, TQFP-80 (exposed pad = AVSS)',
                             keywords='pmu smu parametric', datasheet='https://www.analog.com/media/en/technical-documentation/data-sheets/AD5522.pdf')
    p = hd.ADGM1004
    gnd = [n for n, nm, _ in p if nm == 'GND']
    S['ADGM1004'] = box_symbol('ADGM1004', [('', by_num(p, [1, 2, 3, 4, 7, 23, 24] + gnd + [25, 26]),
                                             by_num(p, (15, 20, 18, 12, 10)))],
                               footprint=f'{FP_LIB}:{hd.ADGM1004_PKG["fp"]}',
                               desc='0 Hz to 13 GHz SP4T MEMS switch with driver, 3.3 V, LFCSP-24 (pins marked VERIFY in harness_data)',
                               keywords='mems rf switch sp4t', datasheet='https://www.analog.com/media/en/technical-documentation/data-sheets/ADGM1004.pdf')
    p = hd.OSC_LVDS
    S['OSC_LVDS_2520'] = box_symbol('OSC_LVDS_2520', [('', by_num(p, (1, 6, 3, 2)), by_num(p, (5, 4)))],
                                    footprint='Oscillator:Oscillator_SMD_Kyocera_2520-6Pin_2.5x2.0mm',
                                    desc='LVDS oscillator, 6-pin 2.5 x 2.0 mm (SiT9120 / KC2520Z class)', keywords='oscillator lvds')
    S['ECP5_BG554'] = ecp5_symbol()
    return S


def ecp5_units(balls=None):
    """The ECP5 symbol's units: list of (name, left, right) with (ball, function, type) pins."""
    balls = balls or hd.ecp5_balls()
    io = hd.ecp5_io(balls)

    def key(b):
        f = balls[b]['func']
        m = re.match(r'P([LRTB])(\d+)([A-D])', f)
        return (m.group(1), int(m.group(2)), m.group(3)) if m else (f, 0, '')

    units = []
    for bank in ('0', '1', '2', '3', '4', '6', '7', '8'):
        bl = sorted((b for b in io if io[b]['bank'] == bank), key=key)
        pins = [(b, balls[b]['func'] + ('/' + balls[b]['dual'] if balls[b]['dual'] not in ('-', '') and
                 not balls[b]['dual'].startswith(('True', 'Comp')) else ''), 'bidirectional') for b in bl]
        h = (len(pins) + 1) // 2
        units.append((f'bank {bank}', pins[:h], pins[h:]))
    cfg = [b for b in balls if balls[b]['func'] in ('TCK', 'TMS', 'TDI', 'TDO', 'PROGRAMN', 'INITN', 'DONE', 'CCLK')
           or balls[b]['func'].startswith('CFG_')]
    cfg.sort(key=lambda b: balls[b]['func'])
    ctype = {'TCK': 'input', 'TMS': 'input', 'TDI': 'input', 'TDO': 'output', 'PROGRAMN': 'input', 'INITN': 'bidirectional',
             'DONE': 'bidirectional', 'CCLK': 'bidirectional'}
    units.append(('config', [(b, balls[b]['func'] + ('/' + balls[b]['dual'] if balls[b]['dual'] not in ('-', '') else ''),
                              ctype.get(balls[b]['func'], 'input')) for b in cfg], []))
    ser = sorted((b for b in balls if balls[b]['func'].startswith(('HDRX', 'HDTX', 'REFCLK', 'RESERVED'))),
                 key=lambda b: (balls[b]['func'][-4:], balls[b]['func']))
    sl = [b for b in ser if 'D0' in balls[b]['func'] or balls[b]['func'] == 'RESERVED' and balls[b]['row'] < 24 and b in ('AD13', 'AD14')]
    sr = [b for b in ser if b not in sl]
    stype = lambda f: 'input' if f.startswith(('HDRX', 'REFCLK')) else 'output' if f.startswith('HDTX') else 'no_connect'
    units.append(('SERDES', [(b, balls[b]['func'], stype(balls[b]['func'])) for b in sl],
                  [(b, balls[b]['func'], stype(balls[b]['func'])) for b in sr]))
    pw = sorted((b for b in balls if balls[b]['func'].startswith('VCC')), key=lambda b: (balls[b]['func'], b))
    pl = [b for b in pw if balls[b]['func'].startswith(('VCC', 'VCCAUX', 'VCCIO')) and not balls[b]['func'].startswith(('VCCA', 'VCCH'))]
    pr = [b for b in pw if b not in pl]
    units.append(('supplies', [(b, balls[b]['func'], 'power_in') for b in pl], [(b, balls[b]['func'], 'power_in') for b in pr]))
    g = sorted(b for b in balls if balls[b]['func'] == 'GND')
    h = (len(g) + 1) // 2
    units.append(('GND', [(b, 'GND', 'power_in') for b in g[:h]], [(b, 'GND', 'power_in') for b in g[h:]]))
    nc = sorted(b for b in balls if balls[b]['func'] == 'NC')
    units.append(('NC', [(b, 'NC', 'no_connect') for b in nc], []))
    n = sum(len(l) + len(r) for _, l, r in units)
    assert n == 554, n
    return units


def ecp5_symbol():
    return box_symbol('ECP5_BG554', ecp5_units(), footprint=f'{FP_LIB}:{hd.ECP5["fp"]}', value=hd.ECP5_PART,
                      desc='Lattice ECP5-5G 85K, 259 I/O, 4 SERDES, caBGA554; pin numbers are balls, names the '
                           'pinout CSV functions', keywords='fpga lattice ecp5',
                      datasheet='https://www.latticesemi.com/Products/FPGAandCPLD/ECP5')


def symbol_lib_text(symbols):
    return ('(kicad_symbol_lib (version 20251024) (generator "harness_lib") (generator_version "10.0")\n'
            + '\n'.join(symbols.values()) + '\n)\n')


# ---------------------------------------------------------------- footprint text

def _fp_head(name, descr, tags, attr, ref_y):
    return [f'(footprint "{name}" (version 20260206) (generator "harness_lib") (generator_version "10.0") (layer "F.Cu")',
            f'(descr "{descr}") (tags "{tags}")',
            f'(property "Reference" "REF**" (at 0 {ref_y} 0) (layer "F.SilkS") (uuid "{uid(name, "ref")}") '
            '(effects (font (size 1 1) (thickness 0.15))))',
            f'(property "Value" "{name}" (at 0 {-ref_y} 0) (layer "F.Fab") (uuid "{uid(name, "val")}") '
            '(effects (font (size 1 1) (thickness 0.15))))',
            f'(property "Datasheet" "" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{uid(name, "ds")}") '
            '(effects (font (size 1.27 1.27) (thickness 0.15))))',
            f'(property "Description" "" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{uid(name, "de")}") '
            '(effects (font (size 1.27 1.27) (thickness 0.15))))',
            f'(attr {attr}) (duplicate_pad_numbers_are_jumpers no)']


def _line(name, k, x1, y1, x2, y2, layer, w):
    return (f'(fp_line (start {x1} {y1}) (end {x2} {y2}) (stroke (width {w}) (type solid)) (layer "{layer}") '
            f'(uuid "{uid(name, "l", k)}"))')


def _rect(name, k, x1, y1, x2, y2, layer, w):
    return (f'(fp_rect (start {x1} {y1}) (end {x2} {y2}) (stroke (width {w}) (type solid)) (fill no) '
            f'(layer "{layer}") (uuid "{uid(name, "r", k)}"))')


def _circle(name, k, x, y, r, layer, w, fill=False):
    return (f'(fp_circle (center {x} {y}) (end {x + r} {y}) (stroke (width {w}) (type solid)) '
            f'(fill {"yes" if fill else "no"}) (layer "{layer}") (uuid "{uid(name, "c", k)}"))')


def _text(name, k, s, x, y, layer, size=1.0):
    return (f'(fp_text user "{s}" (at {x} {y} 0) (layer "{layer}") (uuid "{uid(name, "t", k)}") '
            f'(effects (font (size {size} {size}) (thickness {size * 0.15:.3f}))))')


def _pad_smd(name, num, shape, x, y, w, h, extra=''):
    rr = ' (roundrect_rratio 0.25)' if shape == 'roundrect' else ''
    return (f'(pad "{num}" smd {shape} (at {x} {y}) (size {w} {h}) (layers "F.Cu" "F.Paste" "F.Mask"){rr}{extra} '
            f'(uuid "{uid(name, "p", num, x, y)}"))')


def _pad_npth(name, k, x, y, d):
    return (f'(pad "" np_thru_hole circle (at {x} {y}) (size {d} {d}) (drill {d}) (layers "*.Cu" "*.Mask") '
            f'(uuid "{uid(name, "h", k)}"))')


def fp_bga554(balls=None):
    balls = balls or hd.ecp5_balls()
    E = hd.ECP5
    name, p, B = E['fp'], E['pitch'], E['body']
    h = B / 2
    out = _fp_head(name, f'Lattice caBGA-554, ECP5-5G FPGAs, {B}x{B}mm, 554 balls, 26x26 layout, {p}mm pitch, '
                   'balls from the ECP5UM5G-85 pinout CSV', 'BGA 554 0.8', 'smd', -(h + 1.0))
    out.append('(solder_mask_margin 0.075)')
    s = h + 0.11
    out += [_line(name, 1, -s, s, -s, -s + 1, 'F.SilkS', 0.12), _line(name, 2, -s + 1, -s, s, -s, 'F.SilkS', 0.12),
            _line(name, 3, s, -s, s, s, 'F.SilkS', 0.12), _line(name, 4, s, s, -s, s, 'F.SilkS', 0.12),
            _circle(name, 5, -s - 0.6, -s - 0.6, 0.3, 'F.SilkS', 0.12, fill=True)]
    c = 1.0
    out += [_line(name, 6, -h + c, -h, h, -h, 'F.Fab', 0.1), _line(name, 7, h, -h, h, h, 'F.Fab', 0.1),
            _line(name, 8, h, h, -h, h, 'F.Fab', 0.1), _line(name, 9, -h, h, -h, -h + c, 'F.Fab', 0.1),
            _line(name, 10, -h, -h + c, -h + c, -h, 'F.Fab', 0.1)]
    cy = h + 0.5
    out.append(_rect(name, 11, -cy, -cy, cy, cy, 'F.CrtYd', 0.05))
    out.append(_text(name, 12, '${REFERENCE}', 0, 0, 'F.Fab', 1.5))
    for b, v in sorted(balls.items(), key=lambda kv: (kv[1]['row'], kv[1]['col'])):
        x = round((v['col'] - (E['n'] - 1) / 2) * p, 3)
        y = round((v['row'] - (E['n'] - 1) / 2) * p, 3)
        out.append(_pad_smd(name, b, 'circle', x, y, E['pad'], E['pad'], ' (property pad_prop_bga)'))
    out.append('(embedded_fonts no))')
    return name, '\n'.join(out)


def fp_adgm1004():
    K = hd.ADGM1004_PKG
    name = K['fp']
    bw, bh = K['body']
    out = _fp_head(name, 'ADI ADGM1004 24-lead LFCSP 5x4x1.45 mm, 0.5 mm pitch, two exposed pads (sizes assumed, '
                   'verify against the outline drawing)', 'LFCSP 24 MEMS', 'smd', -(bh / 2 + 1.2))
    lw, ll = K['lead']
    pw, pl = 0.3, 0.8                                 # pad across the lead, pad along the lead
    hx, hy = bw / 2, bh / 2
    ins = pl / 2 - 0.2                                 # pad centre this far inside the body edge
    pads = []
    pitch = K['pitch']
    for i in range(K['short']):                        # 1-5 down the left side
        pads.append((i + 1, -hx + ins, -pitch * (K['short'] - 1) / 2 + i * pitch, pl, pw))
    for i in range(K['long']):                         # 6-12 along the bottom, left to right
        pads.append((K['short'] + 1 + i, -pitch * (K['long'] - 1) / 2 + i * pitch, hy - ins, pw, pl))
    for i in range(K['short']):                        # 13-17 up the right side
        pads.append((K['short'] + K['long'] + 1 + i, hx - ins, pitch * (K['short'] - 1) / 2 - i * pitch, pl, pw))
    for i in range(K['long']):                         # 18-24 along the top, right to left
        pads.append((2 * K['short'] + K['long'] + 1 + i, pitch * (K['long'] - 1) / 2 - i * pitch, -hy + ins, pw, pl))
    assert len(pads) == 24
    for num, x, y, w, h in pads:
        out.append(_pad_smd(name, num, 'roundrect', round(x, 3), round(y, 3), w, h))
    ew, eh = K['ep']
    for num, dx in ((25, -K['ep_dx']), (26, K['ep_dx'])):
        out.append(_pad_smd(name, num, 'rect', dx, 0, ew, eh))
    out += [_rect(name, 1, -hx, -hy, hx, hy, 'F.Fab', 0.1), _line(name, 2, -hx, -hy + 0.8, -hx + 0.8, -hy, 'F.Fab', 0.1),
            _rect(name, 3, -hx - 0.75, -hy - 0.75, hx + 0.75, hy + 0.75, 'F.CrtYd', 0.05),
            _circle(name, 4, -hx - 0.9, -hy + 0.1, 0.2, 'F.SilkS', 0.12, fill=True),
            _line(name, 5, -hx - 0.11, -hy - 0.11, -hx + 1.2, -hy - 0.11, 'F.SilkS', 0.12),
            _line(name, 6, hx - 1.2, -hy - 0.11, hx + 0.11, -hy - 0.11, 'F.SilkS', 0.12),
            _line(name, 7, -hx - 0.11, hy + 0.11, -hx + 1.2, hy + 0.11, 'F.SilkS', 0.12),
            _line(name, 8, hx - 1.2, hy + 0.11, hx + 0.11, hy + 0.11, 'F.SilkS', 0.12),
            _text(name, 9, '${REFERENCE}', 0, 0, 'F.Fab', 0.8), '(embedded_fonts no))']
    return name, '\n'.join(out)


def fp_socket():
    K = hd.SOCKET
    name = K['fp']
    s = K['body'] / 2
    out = _fp_head(name, 'Generic clamshell probe socket over the 9.5 mm LGA-100 COB (Ironwood CBT class, no part '
                   'chosen): 32 mm body, 4 x M2.5 through the board, 2 alignment pins; board-only, the land pattern '
                   'is the COB footprint U1', 'socket clamshell LGA100', 'smd board_only exclude_from_pos_files exclude_from_bom', -(s + 1.5))
    at, d = K['screw']
    for k, (sx, sy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
        out.append(_pad_npth(name, k, sx * at, sy * at, d))
    for k, (x, y, dd) in enumerate(K['align']):
        out.append(_pad_npth(name, 10 + k, x, y, dd))
    c = K['keep']
    out += [_rect(name, 1, -s, -s, s, s, 'F.Fab', 0.1), _rect(name, 2, -s - 0.1, -s - 0.1, s + 0.1, s + 0.1, 'F.SilkS', 0.15),
            _rect(name, 3, -s - c, -s - c, s + c, s + c, 'F.CrtYd', 0.05),
            _rect(name, 4, -4.85, -4.85, 4.85, 4.85, 'F.Fab', 0.1),
            _circle(name, 5, -s - 1.0, -s - 1.0, 0.3, 'F.SilkS', 0.15, fill=True),
            _text(name, 6, 'HINGE', -s + 4.0, 0, 'F.Fab', 1.0), _text(name, 7, 'LATCH', s - 4.0, 0, 'F.Fab', 1.0),
            _text(name, 8, 'clamshell socket, 32 mm; COB A1 at the dot', 0, s - 2.0, 'F.Fab', 0.8),
            _text(name, 9, '${REFERENCE}', 0, -s + 2.0, 'F.Fab', 1.0), '(embedded_fonts no))']
    return name, '\n'.join(out)


def fp_lqfp80_ep():
    """KiCad's LQFP-80 14 x 14 mm with an exposed pad 81 (the AD5522's, size assumed 6 x 6 mm: verify)."""
    name = 'LQFP-80-1EP_14x14mm_P0.65mm_EP6x6mm'
    src = open(os.path.join(KI_FP, 'Package_QFP.pretty', 'LQFP-80_14x14mm_P0.65mm.kicad_mod'), encoding='utf-8').read()
    txt = src.replace('"LQFP-80_14x14mm_P0.65mm"', f'"{name}"', 1)
    txt = re.sub(r'\(property "Description" "[^"]*"', '(property "Description" ""', txt, count=1)
    pad = (chr(9) + '(pad "81" smd rect (at 0 0) (size 6 6) (layers "F.Cu" "F.Paste" "F.Mask") (uuid "'
           + uid(name, 'p', 81) + '"))' + chr(10))
    i = txt.rstrip().rfind(')')
    txt = txt[:i] + pad + txt[i:]
    return name, txt


def custom_footprints(balls=None):
    return dict([fp_bga554(balls), fp_adgm1004(), fp_socket(), fp_lqfp80_ep()])


# ---------------------------------------------------------------- KiCad library symbols (loader)

_LIBS = {}


def _lib(libname):
    """Parsed symbol nodes of a library: name -> node."""
    if libname not in _LIBS:
        if libname == SYM_LIB:
            path = os.path.join(LIB_DIR, SYM_LIB + '.kicad_sym')
        elif libname == 'WaferSpace_LGA':
            path = WS_SYM
        else:
            path = os.path.join(KI_SYM, libname + '.kicad_sym')
        doc = parse(open(path, encoding='utf-8').read())
        _LIBS[libname] = {str(s[1]): s for s in children(doc, 'symbol')}
    return _LIBS[libname]


def symbol_node(lib_id):
    """The flattened definition of 'Lib:Name' for embedding: a derived symbol gets its parent's drawing and pins
    with its own properties, named 'Lib:Name'."""
    lib, name = lib_id.split(':', 1)
    syms = _lib(lib)
    if name not in syms:
        raise KeyError(lib_id)
    s = copy.deepcopy(syms[name])
    ext = child(s, 'extends')
    if ext:
        base = copy.deepcopy(syms[str(ext[1])])
        props = {str(p[1]): p for p in children(s, 'property')}
        out = [x for x in base if not (isinstance(x, list) and x and x[0] in ('property', 'symbol', 'embedded_fonts'))]
        for p in children(base, 'property'):
            out.append(props.pop(str(p[1]), p))
        out += list(props.values())
        for sub in children(base, 'symbol'):
            sub = copy.deepcopy(sub)
            sub[1] = q(str(sub[1]).replace(str(ext[1]), name, 1))
            out.append(sub)
        ef = child(base, 'embedded_fonts')
        if ef:
            out.append(copy.deepcopy(ef))
        s = [x for x in out if not (isinstance(x, list) and x and x[0] == 'extends')]
    s[1] = q(lib_id)                   # the sub-symbols keep their unprefixed '<name>_<unit>_<style>' names
    for pname, ptype in PIN_TYPE_OVERRIDE.get(lib_id, {}).items():
        for sub in children(s, 'symbol'):
            for p in children(sub, 'pin'):
                if str(child(p, 'name')[1]) == pname:
                    p[1] = ptype
    return s


# library pins typed Output that are tri-stated on a shared bus (ERC would flag output-to-output)
PIN_TYPE_OVERRIDE = {'Interface_Expansion:MCP23S17x-x-SS': {'SO': 'tri_state'}}


def symbol_pins(lib_id):
    """Pins of 'Lib:Name': list of dict(num, name, type, unit, x, y, ang, length) in symbol coordinates (y up)."""
    s = symbol_node(lib_id)
    out = []
    for sub in children(s, 'symbol'):
        m = re.search(r'_(\d+)_(\d+)$', str(sub[1]))
        unit = int(m.group(1))
        for p in children(sub, 'pin'):
            at = child(p, 'at')
            out.append(dict(num=str(child(p, 'number')[1]), name=str(child(p, 'name')[1]), type=str(p[1]), unit=unit,
                            x=float(at[1]), y=float(at[2]), ang=int(float(at[3])) if len(at) > 3 else 0,
                            length=float(child(p, 'length')[1])))
    return out


def symbol_box(lib_id, unit):
    """(x1, y1, x2, y2) of a unit's drawing (pins included) in symbol coordinates, for placing it on a sheet."""
    pins = [p for p in symbol_pins(lib_id) if p['unit'] in (0, unit)]
    xs = [p['x'] for p in pins] + [p['x'] + (p['length'] if p['ang'] == 0 else -p['length'] if p['ang'] == 180 else 0)
                                   for p in pins]
    ys = [p['y'] for p in pins] + [p['y'] + (p['length'] if p['ang'] == 90 else -p['length'] if p['ang'] == 270 else 0)
                                   for p in pins]
    s = symbol_node(lib_id)
    for sub in children(s, 'symbol'):
        m = re.search(r'_(\d+)_(\d+)$', str(sub[1]))
        if int(m.group(1)) in (0, unit):
            for g in sub[2:]:
                if isinstance(g, list) and g[0] in ('rectangle', 'polyline', 'circle', 'arc'):
                    for pt in g:
                        if isinstance(pt, list) and pt[0] in ('start', 'end', 'center', 'mid', 'xy'):
                            xs.append(float(pt[1]))
                            ys.append(float(pt[2]))
                        if isinstance(pt, list) and pt[0] == 'pts':
                            for xy in pt[1:]:
                                xs.append(float(xy[1]))
                                ys.append(float(xy[2]))
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (-2.54, -2.54, 2.54, 2.54)


def symbol_units(lib_id):
    return sorted({p['unit'] for p in symbol_pins(lib_id)} - {0}) or [1]


def symbol_footprint(lib_id):
    s = symbol_node(lib_id)
    return next((str(p[2]) for p in children(s, 'property') if str(p[1]) == 'Footprint'), '')


# ---------------------------------------------------------------- write + check

def write_libs(check=True):
    os.makedirs(os.path.join(LIB_DIR, FP_LIB + '.pretty'), exist_ok=True)
    balls = hd.ecp5_balls()
    syms = custom_symbols()
    open(os.path.join(LIB_DIR, SYM_LIB + '.kicad_sym'), 'w', encoding='utf-8', newline='\n').write(symbol_lib_text(syms))
    fps = custom_footprints(balls)
    for name, txt in fps.items():
        open(os.path.join(LIB_DIR, FP_LIB + '.pretty', name + '.kicad_mod'), 'w', encoding='utf-8', newline='\n').write(txt + '\n')
    _LIBS.pop(SYM_LIB, None)
    if check:
        tmp = os.path.join(LIB_DIR, '_check')
        os.makedirs(tmp, exist_ok=True)
        r = subprocess.run([KICAD_CLI, 'sym', 'export', 'svg', '-o', tmp, os.path.join(LIB_DIR, SYM_LIB + '.kicad_sym')],
                           capture_output=True, text=True)
        ok_s = r.returncode == 0 and len([f for f in os.listdir(tmp) if f.endswith('.svg')]) >= len(syms)
        r2 = subprocess.run([KICAD_CLI, 'fp', 'export', 'svg', '-o', tmp, os.path.join(LIB_DIR, FP_LIB + '.pretty')],
                            capture_output=True, text=True)
        n_fp = len([f for f in os.listdir(tmp) if f.endswith('.svg')])
        ok_f = r2.returncode == 0 and n_fp >= len(syms) + len(fps)
        for f in os.listdir(tmp):
            os.remove(os.path.join(tmp, f))
        os.rmdir(tmp)
        print(f'symbols {len(syms)} ({"ok" if ok_s else "FAILED: " + r.stderr[-400:]}), footprints {len(fps)} '
              f'({"ok" if ok_f else "FAILED: " + r2.stderr[-400:]})')
        for lib_id in [f'{SYM_LIB}:{n}' for n in syms]:
            ps = symbol_pins(lib_id)
            assert ps, lib_id
    return syms, fps


if __name__ == '__main__':
    write_libs()
    for n in ('ECP5_BG554', 'AD5522'):
        ps = symbol_pins(f'{SYM_LIB}:{n}')
        print(n, len(ps), 'pins,', len(symbol_units(f'{SYM_LIB}:{n}')), 'units')
