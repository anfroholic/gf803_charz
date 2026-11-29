"""Schematic writer for the test harness: one .kicad_sch per template (label style: every pin gets a stub and a
label; hierarchical labels for the ports of the repeated sheets, global labels for the board-wide nets, local labels
for the sheet's own nets, no-connect flags on open pins) and a root sheet with one sheet symbol per instance, its
ports wired to global labels.  Symbol references per instance come from harness_design's expansion, so the PCB
written from the same expansion matches (harness_board.py sets the footprint paths to these sheet / symbol UUIDs).

    python tools/lga/harness_sch.py     # writes breakouts/lga100-test-harness/*.kicad_sch (+ .kicad_pro, lib tables),
                                        # runs ERC, exports the netlist and checks it against the model
"""
import json
import os
import subprocess
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness_design as hdn  # noqa: E402
import harness_lib as hl  # noqa: E402
from common import KICAD_CLI  # noqa: E402
from sexpr import parse, children, child, dumps, q  # noqa: E402

PROJ = hl.PROJ
OUT = hl.OUT
STUB = 5.08
GRID = 1.27
ROOT_UUID = hl.uid('sheet', 'root')
DIRS = {0: (-1, 0), 180: (1, 0), 90: (0, 1), 270: (0, -1)}
LABEL_STYLE = {(-1, 0): (180, 'right'), (1, 0): (0, 'left'), (0, 1): (270, 'right'), (0, -1): (90, 'left')}
DATE = '2026-10-22'
GENERATOR = 'tools/lga/harness_sch.py'


def configure(proj, out, date, generator):
    """Write another board's schematic with this writer (bringup_board.py); call hl.configure() too.  Title blocks
    then come from the design: design.sheet_comment(tpl) and design.root_title_block, when it has them."""
    global PROJ, OUT, DATE, GENERATOR
    PROJ, OUT, DATE, GENERATOR = proj, out, date, generator


def snap(v):
    return round(round(v / GRID) * GRID, 4)


def font(size=1.27, just=None):
    j = f' (justify {just})' if just else ''
    return f'(effects (font (size {size} {size})){j})'


def prop(name, value, x, y, hide=False, just=None):
    h = ' (hide yes)' if hide else ''
    return f'(property "{name}" "{esc(value)}" (at {x} {y} 0) (show_name no) (do_not_autoplace no){h} {font(1.27, just)})'


def esc(s):
    return str(s).replace('\\', '\\\\').replace('"', '\\"')


def wire(x1, y1, x2, y2, key):
    return f'(wire (pts (xy {x1} {y1}) (xy {x2} {y2})) (stroke (width 0) (type default)) (uuid "{hl.uid("w", key)}"))'


def label(kind, text, x, y, rot, just, key, shape='bidirectional'):
    u = hl.uid(kind, key)
    if kind == 'label':
        return f'(label "{esc(text)}" (at {x} {y} {rot}) {font(1.27, just + " bottom")} (uuid "{u}"))'
    if kind == 'hierarchical_label':
        return f'(hierarchical_label "{esc(text)}" (shape {shape}) (at {x} {y} {rot}) {font(1.27, just)} (uuid "{u}"))'
    return (f'(global_label "{esc(text)}" (shape {shape}) (at {x} {y} {rot}) (fields_autoplaced yes) {font(1.27, just)} '
            f'(uuid "{u}") (property "Intersheetrefs" "${{INTERSHEET_REFS}}" (at {x} {y} 0) (hide yes) {font(1.27, just)}))')


def no_connect(x, y, key):
    return f'(no_connect (at {x} {y}) (uuid "{hl.uid("nc", key)}"))'


class SheetWriter:
    """One template as a sheet file: units packed in rows, labels on every pin."""

    def __init__(self, design, tpl, instances, parts_by_inst):
        self.d, self.tpl, self.instances = design, tpl, instances
        self.parts_by_inst = parts_by_inst        # inst name -> {local ref: expanded part}
        self.items = []
        self.lib_syms = {}
        self.file_uuid = hl.uid('file', tpl.name)

    def unit_boxes(self):
        """(part, unit, box) for every unit to draw."""
        out = []
        for p in self.tpl.parts:
            if p.sym.startswith('power:'):
                continue
            for u in hl.symbol_units(p.sym):
                out.append((p, u, hl.symbol_box(p.sym, u)))
        return out

    def spec_label(self, p, pin):
        spec = p.nets[pin['num']]
        return spec

    def place(self):
        """Shelf packing: each unit with room for stubs and labels; rows up to ~420 mm wide."""
        MAXW = 420.0
        x, y, row_h = 10.0, 25.0, 0.0
        placed = []
        for p, u, (bx1, by1, bx2, by2) in self.unit_boxes():
            pins = [pin for pin in hl.symbol_pins(p.sym) if pin['unit'] in (0, u)]
            lab = max([len(self.label_text(p, pin)) for pin in pins] + [6])
            margin = STUB + 1.3 * lab + 4
            w = (bx2 - bx1) + 2 * margin
            h = (by2 - by1) + 12
            if x + w > MAXW and placed:
                x, y, row_h = 10.0, y + row_h, 0.0
            X = snap(x + margin - bx1)
            Y = snap(y + 6 + by2)                 # symbol y up: the top of the box sits at y + 6
            placed.append((p, u, X, Y))
            x += w
            row_h = max(row_h, h)
        self.width, self.height = MAXW + 20, y + row_h + 20
        return placed

    def label_text(self, p, pin):
        spec = p.nets[pin['num']]
        if spec is None:
            return ''
        return spec[1:] if spec[0] in '=^' else spec

    def symbol_text(self, p, u, X, Y):
        pins = [pin for pin in hl.symbol_pins(p.sym) if pin['unit'] in (0, u)]
        bx1, by1, bx2, by2 = hl.symbol_box(p.sym, u)
        key = (self.tpl.name, p.ref, u)
        su = hl.uid('sym', *key)
        lines = [f'(symbol (lib_id "{p.sym}") (at {X} {Y} 0) (unit {u}) (body_style 1) (exclude_from_sim no) (in_bom yes) '
                 f'(on_board yes) (in_pos_files yes) (dnp {"yes" if p.dnp else "no"}) (fields_autoplaced yes) (uuid "{su}")']
        ref0 = p.ref if not self.instances else self.parts_by_inst[self.instances[0].name][p.ref]['ref']
        lines.append(prop('Reference', ref0, snap(X + bx1), snap(Y - by2 - 1.27), just='left'))
        lines.append(prop('Value', p.value, snap(X + bx1), snap(Y - by1 + 1.9), just='left'))
        lines.append(prop('Footprint', p.fp, X, Y, hide=True))
        lines.append(prop('Datasheet', '', X, Y, hide=True))
        lines.append(prop('Description', '', X, Y, hide=True))
        for pin in pins:
            lines.append(f'(pin "{pin["num"]}" (uuid "{hl.uid("pin", *key, pin["num"])}"))')
        inst = ' '.join(f'(path "/{ROOT_UUID}/{hl.uid("sheet", i.name)}" (reference "{self.parts_by_inst[i.name][p.ref]["ref"]}") (unit {u}))'
                        for i in self.instances)
        lines.append(f'(instances (project "{PROJ}" {inst})))')
        self.lib_syms[p.sym] = True
        # stubs and labels
        for pin in pins:
            cx, cy = snap(X + pin['x']), snap(Y - pin['y'])
            spec = p.nets[pin['num']]
            k = (*key, pin['num'])
            if spec is None:
                self.items.append(no_connect(cx, cy, k))
                continue
            d = DIRS[pin['ang'] % 360]
            ex, ey = snap(cx + d[0] * STUB), snap(cy + d[1] * STUB)
            self.items.append(wire(cx, cy, ex, ey, k))
            rot, just = LABEL_STYLE[d]
            if spec.startswith('='):
                self.items.append(label('global_label', spec[1:], ex, ey, rot, just, k))
            elif spec.startswith('^'):
                shape = dict(self.tpl.ports)[spec[1:]]
                self.items.append(label('hierarchical_label', spec[1:], ex, ey, rot, just, k, shape))
            else:
                self.items.append(label('label', spec, ex, ey, rot, just, k))
        return '\n'.join(lines)

    def write(self):
        placed = self.place()
        syms = [self.symbol_text(p, u, X, Y) for p, u, X, Y in placed]
        # power symbols (PWR_FLAG) as instances with their own labels
        for p in self.tpl.parts:
            if not p.sym.startswith('power:'):
                continue
            k = (self.tpl.name, p.ref)
            X, Y = snap(10 + 12 * (len(syms) % 30)), snap(self.height - 8)
            su = hl.uid('sym', *k, 1)
            net = p.nets['1']
            txt = [f'(symbol (lib_id "{p.sym}") (at {X} {Y} 0) (unit 1) (body_style 1) (exclude_from_sim no) (in_bom yes) '
                   f'(on_board yes) (in_pos_files yes) (dnp no) (fields_autoplaced yes) (uuid "{su}")',
                   prop('Reference', p.ref, X, Y - 4, hide=True), prop('Value', p.value, X, Y - 2.5),
                   prop('Footprint', '', X, Y, hide=True), prop('Datasheet', '', X, Y, hide=True),
                   prop('Description', 'Power flag', X, Y, hide=True), f'(pin "1" (uuid "{hl.uid("pin", *k, "1")}"))']
            inst = ' '.join(f'(path "/{ROOT_UUID}/{hl.uid("sheet", i.name)}" (reference "{self.parts_by_inst[i.name][p.ref]["ref"]}") (unit 1))'
                            for i in self.instances)
            txt.append(f'(instances (project "{PROJ}" {inst})))')
            syms.append('\n'.join(txt))
            self.lib_syms[p.sym] = True
            self.items.append(wire(X, Y, X, Y + STUB, k))
            if net.startswith('='):
                self.items.append(label('global_label', net[1:], X, snap(Y + STUB), 270, 'right', k))
            else:
                self.items.append(label('label', net, X, snap(Y + STUB), 270, 'right', k))
        self.height += 14
        if hasattr(self.d, 'sheet_comment'):
            c1 = self.d.sheet_comment(self.tpl)
        else:
            c1 = "LGA-100 test harness, sheet " + self.tpl.name + (", repeated %d times" % len(self.instances) if self.tpl.repeated else "")
        head = [f'(kicad_sch (version 20260306) (generator "harness_sch") (generator_version "10.0") (uuid "{self.file_uuid}")',
                f'(paper "User" {snap(self.width)} {snap(self.height)})',
                f'(title_block (title "{esc(self.tpl.title)}") (date "{DATE}") (rev "A") (company "wafer.space") '
                f'(comment 1 "{esc(c1)}") '
                f'(comment 2 "Generated by {GENERATOR}"))']
        lib = ['(lib_symbols'] + [dumps(hl.symbol_node(s)) for s in self.lib_syms] + [')']
        body = head + lib + self.items + syms + ['(embedded_fonts no))']
        path = os.path.join(OUT, self.tpl.name + '.kicad_sch')
        open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(body) + '\n')
        return path


def write_root(design):
    """The root sheet: a sheet symbol per instance in a grid, ports wired to global labels."""
    items = []
    sheets = []
    COLS = 10
    x0, y0 = 15.0, 25.0
    col_w, cur_x, cur_y, row_h = 72.0, x0, y0, 0.0
    pages = {}
    for n, inst in enumerate(design.instances):
        ports = inst.tpl.ports
        w = 36.0
        h = max(12.7, snap(2.54 * (len(ports) + 2)))
        if n % COLS == 0 and n:
            cur_x, cur_y, row_h = x0, cur_y + row_h + 12, 0.0
        X, Y = snap(cur_x), snap(cur_y)
        su = hl.uid('sheet', inst.name)
        pages[inst.name] = n + 2
        lines = [f'(sheet (at {X} {Y}) (size {w} {h}) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) '
                 f'(fields_autoplaced yes) (stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0000)) (uuid "{su}")',
                 f'(property "Sheetname" "{inst.name}" (at {X} {snap(Y - 0.8)} 0) {font(1.27, "left bottom")})',
                 f'(property "Sheetfile" "{inst.tpl.name}.kicad_sch" (at {X} {snap(Y + h + 0.6)} 0) {font(1.27, "left top")})']
        for i, (pname, shape) in enumerate(ports):
            py = snap(Y + 2.54 * (i + 1))
            lines.append(f'(pin "{pname}" {shape} (at {X} {py} 180) {font(1.27, "right")} (uuid "{hl.uid("spin", inst.name, pname)}"))')
            net = inst.ports[pname]
            items.append(wire(X, py, snap(X - STUB), py, (inst.name, pname)))
            items.append(label('global_label', net, snap(X - STUB), py, 180, 'right', ('root', inst.name, pname)))
        lines.append(f'(instances (project "{PROJ}" (path "/{ROOT_UUID}" (page "{n + 2}")))))')
        sheets.append('\n'.join(lines))
        items.append(f'(text "{esc(inst.label or inst.tpl.title)}" (at {X} {snap(Y + h + 4.5)} 0) {font(1.0, "left")} (uuid "{hl.uid("txt", inst.name)}"))')
        cur_x += col_w
        row_h = max(row_h, h + 6)
    width, height = snap(x0 + COLS * col_w + 10), snap(cur_y + row_h + 20)
    title, comments = getattr(design, 'root_title_block', (
        'LGA-100 COB test harness',
        ['Clamshell socket, ECP5-5G, per-pin switch cells, 8 rails, 21 AD5522 PMUs, FT601 + FT2232H',
         'Generated by tools/lga/harness_sch.py from harness_design.py; docs/test_harness.html',
         'Every sheet port is wired to a global label of the same net name']))
    cm = ' '.join(f'(comment {i + 1} "{esc(c)}")' for i, c in enumerate(comments))
    head = [f'(kicad_sch (version 20260306) (generator "harness_sch") (generator_version "10.0") (uuid "{ROOT_UUID}")',
            f'(paper "User" {width} {height})',
            f'(title_block (title "{esc(title)}") (date "{DATE}") (rev "A") (company "wafer.space") {cm})',
            '(lib_symbols)']
    body = head + items + sheets + ['(sheet_instances (path "/" (page "1")))', '(embedded_fonts no))']
    path = os.path.join(OUT, PROJ + '.kicad_sch')
    open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(body) + '\n')
    return path, pages


def write_project(design, pages):
    pro = {
        "meta": {"filename": PROJ + ".kicad_pro", "version": 3},
        "board": {"design_settings": {"rules": {
            "min_clearance": 0.1, "min_track_width": 0.1, "min_via_diameter": 0.4, "min_through_hole_diameter": 0.2,
            "min_copper_edge_clearance": 0.3, "min_via_annular_width": 0.1, "min_hole_clearance": 0.2, "min_hole_to_hole": 0.25,
            "solder_mask_to_copper_clearance": 0.0},
            "rule_severities": {"lib_footprint_mismatch": "ignore", "lib_footprint_issues": "ignore", "footprint_type_mismatch": "ignore",
                                "missing_courtyard": "ignore", "silk_over_copper": "warning", "silk_overlap": "warning",
                                "unconnected_items": "warning"},
            "track_widths": [0.0, 0.1, 0.127, 0.2, 0.3, 0.5, 1.0],
            "via_dimensions": [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.4, "drill": 0.2}, {"diameter": 0.5, "drill": 0.3},
                               {"diameter": 0.8, "drill": 0.4}]}},
        "net_settings": {"meta": {"version": 4}, "classes": [
            {"name": "Default", "clearance": 0.127, "track_width": 0.127, "via_diameter": 0.5, "via_drill": 0.3,
             "diff_pair_gap": 0.15, "diff_pair_width": 0.15, "diff_pair_via_gap": 0.25, "microvia_diameter": 0.3,
             "microvia_drill": 0.1, "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647,
             "schematic_color": "rgba(0, 0, 0, 0.000)", "wire_width": 6, "bus_width": 12, "line_style": 0},
            {"name": "BGA", "clearance": 0.1, "track_width": 0.1, "via_diameter": 0.4, "via_drill": 0.2,
             "diff_pair_gap": 0.12, "diff_pair_width": 0.1, "diff_pair_via_gap": 0.25, "microvia_diameter": 0.3,
             "microvia_drill": 0.1, "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 0,
             "schematic_color": "rgba(0, 0, 0, 0.000)", "wire_width": 6, "bus_width": 12, "line_style": 0},
            {"name": "Power", "clearance": 0.2, "track_width": 0.5, "via_diameter": 0.8, "via_drill": 0.4,
             "diff_pair_gap": 0.2, "diff_pair_width": 0.5, "diff_pair_via_gap": 0.25, "microvia_diameter": 0.3,
             "microvia_drill": 0.1, "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 1,
             "schematic_color": "rgba(0, 0, 0, 0.000)", "wire_width": 6, "bus_width": 12, "line_style": 0}],
            "netclass_assignments": None,
            "netclass_patterns": [{"netclass": "BGA", "pattern": "FPGA_P*"}, {"netclass": "BGA", "pattern": "DDR_*"},
                                  {"netclass": "BGA", "pattern": "FT_*"}, {"netclass": "BGA", "pattern": "SER_*"},
                                  {"netclass": "Power", "pattern": "+*"}, {"netclass": "Power", "pattern": "-10V"},
                                  {"netclass": "Power", "pattern": "VDD_*"}, {"netclass": "Power", "pattern": "V_*_SH"},
                                  {"netclass": "Power", "pattern": "V_*_REG"}]},
        "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
        "sheets": [[ROOT_UUID, "Root"]] + [[hl.uid('sheet', i.name), i.name] for i in design.instances],
        "text_variables": {},
    }
    json.dump(pro, open(os.path.join(OUT, PROJ + '.kicad_pro'), 'w', encoding='utf-8'), indent=2)
    open(os.path.join(OUT, 'sym-lib-table'), 'w', encoding='utf-8', newline='\n').write(
        '(sym_lib_table\n  (version 7)\n'
        '  (lib (name "WaferSpace_LGA")(type "KiCad")(uri "${KIPRJMOD}/../../lib/WaferSpace_LGA.kicad_sym")(options "")(descr "wafer.space LGA COB"))\n'
        f'  (lib (name "{hl.SYM_LIB}")(type "KiCad")(uri "${{KIPRJMOD}}/lib/{hl.SYM_LIB}.kicad_sym")(options "")(descr "test harness parts"))\n)\n')
    open(os.path.join(OUT, 'fp-lib-table'), 'w', encoding='utf-8', newline='\n').write(
        '(fp_lib_table\n  (version 7)\n'
        '  (lib (name "WaferSpace_LGA")(type "KiCad")(uri "${KIPRJMOD}/../../lib/WaferSpace_LGA.pretty")(options "")(descr "wafer.space LGA COB"))\n'
        f'  (lib (name "{hl.FP_LIB}")(type "KiCad")(uri "${{KIPRJMOD}}/lib/{hl.FP_LIB}.pretty")(options "")(descr "test harness parts"))\n)\n')


def write_all(design, parts):
    """All sheet files + root + project.  parts: design.expand()."""
    os.makedirs(OUT, exist_ok=True)
    by_inst = defaultdict(dict)
    for p in parts:
        by_inst[p['inst']][p['local_ref']] = p
    inst_of = defaultdict(list)
    for i in design.instances:
        inst_of[i.tpl.name].append(i)
    for name, tpl in design.templates.items():
        SheetWriter(design, tpl, inst_of[name], by_inst).write()
    root, pages = write_root(design)
    write_project(design, pages)
    return root


# ---------------------------------------------------------------- checks

def erc(root):
    rep = os.path.join(OUT, 'renders', 'erc.json')
    os.makedirs(os.path.dirname(rep), exist_ok=True)
    r = subprocess.run([KICAD_CLI, 'sch', 'erc', '--severity-all', '--format', 'json', '-o', rep, root], capture_output=True, text=True)
    if not os.path.exists(rep):
        return None, r.stderr[-800:] + r.stdout[-800:]
    d = json.load(open(rep, encoding='utf-8'))
    counts = defaultdict(int)
    for sh in d.get('sheets', []):
        for v in sh.get('violations', []):
            counts[(v['severity'], v['type'])] += 1
    return dict(counts), d


def netlist(root):
    """(ref, pin) -> net name from kicad-cli's netlist export, and the footprint path per ref."""
    out = os.path.join(OUT, 'renders', 'netlist.net')
    r = subprocess.run([KICAD_CLI, 'sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', out, root], capture_output=True, text=True)
    if not os.path.exists(out):
        raise RuntimeError(r.stderr[-800:])
    doc = parse(open(out, encoding='utf-8').read())
    nets = {}
    for n in children(child(doc, 'nets'), 'net'):
        name = str(child(n, 'name')[1])
        for node in children(n, 'node'):
            nets[(str(child(node, 'ref')[1]), str(child(node, 'pin')[1]))] = name
    paths = {}
    for c in children(child(doc, 'components'), 'comp'):
        ref = str(child(c, 'ref')[1])
        sp = child(c, 'sheetpath')
        ts = child(c, 'tstamps')
        paths[ref] = (str(child(sp, 'tstamps')[1]) if sp else '/') + (str(ts[1]) if ts else '')
    return nets, paths


def compare(parts, nets):
    """Model nets vs the exported netlist: KiCad names a net by its labels; the model's names must match."""
    bad = []
    seen = 0
    for p in parts:
        if p['ref'].startswith('#'):
            continue
        for pin, net in p['nets'].items():
            k = (p['ref'], pin)
            got = nets.get(k)
            if net is None:
                if got and not got.startswith('unconnected-'):
                    bad.append((k, net, got))
                continue
            seen += 1
            if got != net:
                bad.append((k, net, got))
    return seen, bad


if __name__ == '__main__':
    hl.write_libs(check=False)
    d = hdn.build()
    parts = d.expand()
    root = write_all(d, parts)
    print('wrote', len(d.templates) + 1, 'sheet files')
    nets, paths = netlist(root)
    seen, bad = compare(parts, nets)
    print(f'netlist: {seen} pins checked, {len(bad)} mismatches', bad[:8])
    counts, rep = erc(root)
    print('ERC:', counts if counts is not None else rep)
