"""KiCad side of the board router (PLAN §7, B14): export a board for Router.java, import its result, fill, check.

Run with KiCad 10's python (it needs pcbnew):

    python bridge.py export BOARD.kicad_pcb OUT.rt
    python bridge.py import BOARD.kicad_pcb RESULT.rt [--lock NET,NET...]
    python bridge.py check  BOARD.kicad_pcb [DRC.json]

The .rt files are plain text, one item per line, millimetres, copper layers by stack index (0 = F.Cu):

    BOARD x0 y0 x1 y1
    LAYER idx name routable
    RULE key value                      edge, via_track, pth_track, hole_hole, hole_clear, min_clear
    CLASS name clearance width neck via_dia via_drill
    NET code name class
    EDGE n x y x y ...                  board outline polygon
    PAD net layers kind hole cx cy REF:NUM n x y ...   kind S (SMD) / P (plated hole) / N (unplated); layers = bits
    SHAPE net layers n x y ...          other copper (footprint graphics)
    TRACK net layer locked width x1 y1 x2 y2
    VIA net locked dia drill x y
"""
import json
import os
import re
import subprocess
import sys

import pcbnew

MM = 1e6
# route widths per net class (mm): class default where it fits, 0.3 for power (B11's 0.3 mm), neck-down at pins
WIDTH = {'DUT': 0.127, 'Analog': 0.127, 'Default': 0.2, 'USB': 0.25, 'Power': 0.3, 'DUT_PWR': 0.3}
NECK = 0.127
# the board's .kicad_dru and design rules (NextPCB standard process)
RULES = {'edge': 0.3, 'via_track': 0.18, 'pth_track': 0.23, 'hole_hole': 0.3, 'hole_clear': 0.25, 'min_clear': 0.1}
ROUTABLE_TYPES = (pcbnew.LT_SIGNAL, pcbnew.LT_MIXED)


def _mm(v):
    return f'{v / MM:.4f}'


def _poly(ps):
    """'n x y x y ...' for the first outline of a SHAPE_POLY_SET."""
    ch = ps.Outline(0)
    pts = [ch.CPoint(i) for i in range(ch.PointCount())]
    return f'{len(pts)} ' + ' '.join(f'{_mm(p.x)} {_mm(p.y)}' for p in pts)


def pad_names(fp):
    """REF:NUM for each pad of fp, in Pads() order; a repeated number (fitting pads 'MP') gets #2, #3, ..."""
    seen, out = {}, []
    for p in fp.Pads():
        n = f'{fp.GetReference()}:{p.GetNumber() or "-"}'
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f'{n}#{seen[n]}')
    return out


def stack(b):
    return list(b.GetEnabledLayers().CuStack())


def class_widths(path):
    """Track width per net class from the board's .kicad_pro (the project is where KiCad 10 keeps them; until
    2026-11-30 a table here was used, and a class change in the generator never reached the router).  WIDTH fills
    in for a board without a project."""
    w = dict(WIDTH)
    pro = os.path.splitext(path)[0] + '.kicad_pro'
    if os.path.exists(pro):
        for c in json.load(open(pro, encoding='utf-8')).get('net_settings', {}).get('classes', []):
            w[c['name']] = c['track_width']
    return w


def canon(b):
    """KiCad net code -> the router's: 1.. in net-name order.  KiCad 10 stores no codes; it numbers the nets in the
    order it reads them, and the generator's footprints (random uuids, saved in uuid order) come in a new order every
    regeneration: the same board got new codes, and the router (ties, history) a different input."""
    named = sorted((net.GetNetname(), int(code)) for code, net in b.GetNetsByNetcode().items() if int(code) > 0)
    return {code: i + 1 for i, (_, code) in enumerate(named)}


def export(path, out):
    b = pcbnew.LoadBoard(path)
    st = stack(b)
    idx = {lid: i for i, lid in enumerate(st)}
    bb = b.GetBoardEdgesBoundingBox()
    lines = [f'BOARD {_mm(bb.GetX())} {_mm(bb.GetY())} {_mm(bb.GetRight())} {_mm(bb.GetBottom())}']
    for i, lid in enumerate(st):
        lines.append(f'LAYER {i} {b.GetLayerName(lid)} {int(b.GetLayerType(lid) in ROUTABLE_TYPES)}')
    lines += [f'RULE {k} {v}' for k, v in RULES.items()]
    ds = b.GetDesignSettings()
    width = class_widths(path)
    for name, nc in ds.m_NetSettings.GetNetclasses().items():
        name = str(name)
        lines.append(f'CLASS {name} {nc.GetClearance() / MM:.4f} {width.get(name, 0.2)} {NECK} '
                     f'{nc.GetViaDiameter() / MM:.4f} {nc.GetViaDrill() / MM:.4f}')
    dflt = ds.m_NetSettings.GetDefaultNetclass()
    lines.append(f'CLASS Default {dflt.GetClearance() / MM:.4f} {width["Default"]} {NECK} '
                 f'{dflt.GetViaDiameter() / MM:.4f} {dflt.GetViaDrill() / MM:.4f}')
    cn = canon(b)
    for code, net in sorted(b.GetNetsByNetcode().items(), key=lambda kv: cn.get(int(kv[0]), 0)):
        if code > 0:
            lines.append(f'NET {cn[int(code)]} {net.GetNetname()} {net.GetNetClassName().split(",")[0]}')
    ps = pcbnew.SHAPE_POLY_SET()
    b.GetBoardPolygonOutlines(ps, False)
    for k in range(ps.OutlineCount()):
        ch = ps.Outline(k)
        lines.append(f'EDGE {ch.PointCount()} ' + ' '.join(f'{_mm(ch.CPoint(i).x)} {_mm(ch.CPoint(i).y)}'
                                                         for i in range(ch.PointCount())))
    for fp in sorted(b.GetFootprints(), key=lambda f: f.GetReference()):   # canonical, as canon()
        for p, name in zip(fp.Pads(), pad_names(fp)):
            attr = p.GetAttribute()
            kind = {pcbnew.PAD_ATTRIB_PTH: 'P', pcbnew.PAD_ATTRIB_NPTH: 'N'}.get(attr, 'S')
            mask = sum(1 << idx[l] for l in st if p.IsOnLayer(l))
            hole = p.GetDrillSize().x / MM if kind != 'S' else 0
            c = p.GetPosition()
            shape_layer = next((l for l in st if p.IsOnLayer(l)), None)
            poly = '0'
            if shape_layer is not None and mask:
                ps = pcbnew.SHAPE_POLY_SET()
                p.TransformShapeToPolygon(ps, shape_layer, 0, int(0.002 * MM), pcbnew.ERROR_OUTSIDE)
                if ps.OutlineCount():
                    poly = _poly(ps)
            net = cn[p.GetNetCode()] if p.GetNetCode() > 0 else -1
            lines.append(f'PAD {net} {mask} {kind} {hole:.4f} {_mm(c.x)} {_mm(c.y)} {name} {poly}')
        for g in fp.GraphicalItems():
            if g.IsOnCopperLayer() and g.GetLayer() in idx:
                ps = pcbnew.SHAPE_POLY_SET()
                g.TransformShapeToPolygon(ps, g.GetLayer(), 0, int(0.002 * MM), pcbnew.ERROR_OUTSIDE)
                if ps.OutlineCount():
                    lines.append(f'SHAPE -1 {1 << idx[g.GetLayer()]} {_poly(ps)}')
    lines += ground_spokes(b, path)
    lines += ground_spokes(b, path, r'^\+3V3$')       # no +3V3 pour on F/B: NEAR, via within 1 mm
    copper = []
    for t in b.GetTracks():
        net = cn[t.GetNetCode()] if t.GetNetCode() > 0 else -1
        if t.GetClass() == 'PCB_VIA':
            copper.append(f'VIA {net} {int(t.IsLocked())} {_mm(t.GetWidth(pcbnew.F_Cu))} {_mm(t.GetDrill())} '
                          f'{_mm(t.GetPosition().x)} {_mm(t.GetPosition().y)}')
        elif t.GetClass() == 'PCB_TRACK':
            s, e = t.GetStart(), t.GetEnd()
            copper.append(f'TRACK {net} {idx[t.GetLayer()]} {int(t.IsLocked())} {_mm(t.GetWidth())} '
                          f'{_mm(s.x)} {_mm(s.y)} {_mm(e.x)} {_mm(e.y)}')
    # canonical order: KiCad saves tracks in uuid order and every import makes new uuids, so the same routed board
    # read back gave the router its copper in a new order (the generator's second pass parted from w6_r1's)
    lines += sorted(copper)
    with open(out, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    return len(lines)


def _kit():
    """The kicad_ai_tools kit (sibling checkout, or KICAD_AI_TOOLS): its gnd_via_check is the ground-via authority."""
    gh = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    kit = os.environ.get('KICAD_AI_TOOLS') or os.path.join(os.path.dirname(gh), 'kicad_ai_tools')
    if kit not in sys.path:
        sys.path.insert(0, kit)
    import gnd_via_check
    return gnd_via_check


def pour_report(path, min_area=2.0, with_plane=True):
    """The kit's pour_check analysis; with_plane adds In1 (this stack's GND plane) to its ground layers, so a piece
    joined to the plane by a via counts as main ground (the kit's model knows F.Cu and B.Cu only).  Returns
    {'reach': {...}, 'lost': n} for F.Cu and B.Cu."""
    _kit()
    import pour_check
    saved = dict(pour_check.LAYERS)
    if with_plane:
        pour_check.LAYERS = {pcbnew.F_Cu: 'F.Cu', pcbnew.In1_Cu: 'In1.Cu', pcbnew.B_Cu: 'B.Cu'}
    try:
        rep = pour_check.analyse(pcbnew.LoadBoard(path), re.compile(r'^GND$'), min_area=min_area)
    finally:
        pour_check.LAYERS = saved
    lost = [p for n in rep['nets'] for p in n['lost'] if p['layer'] in ('F.Cu', 'B.Cu')]
    return {'reach': {k: v for k, v in rep['reach'].items() if 'In1' not in k}, 'lost': len(lost),
            'lost_mm2': round(sum(p['area'] for p in lost), 1)}


def stitch_job(path, job, min_area=1.0, step=0.25, via=0.6, exclude=(), head='', most=300):
    """A router job with one STITCH task per lost piece of GND pour on F.Cu / B.Cu of at least min_area mm2, as the
    kit's pour_check.py finds them (its model joins the two outer layers through vias only).  Candidates: a grid inside
    the piece shrunk by the via radius + 0.05, those over the main ground of the other outer layer first (a via there
    joins the piece in the kit's model too; anywhere, it joins In1's plane), nearest the piece's middle first; none
    inside an exclude box (x0, y0, x1, y1, KiCad mm).  Returns the number of pieces."""
    _kit()
    import pour_check
    b = pcbnew.LoadBoard(path)
    rep = pour_check.analyse(b, re.compile(r'^GND$'), min_area=min_area, via_size=via)
    er = int((via / 2 + 0.05) * MM)

    def shrunk(ps):
        c = pcbnew.SHAPE_POLY_SET(ps)
        c.Deflate(er, pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS, 5000)
        return c

    lines, n = [head.rstrip()] if head else [], 0
    for d in rep.get('_draw', []):
        frags = d['frags']
        main = {L: [shrunk(f['poly']) for f in frags if f['kind'] == 'main' and f['layer'] == L]
                for L in pour_check.LAYERS}
        for f in frags:
            if f['kind'] == 'main' or f['area'] < min_area:
                continue
            a = shrunk(f['poly'])
            if a.OutlineCount() == 0:
                continue
            other = [L for L in pour_check.LAYERS if L != f['layer']][0]
            bb = a.BBox()
            cx, cy = (bb.GetX() + bb.GetWidth() / 2) / MM, (bb.GetY() + bb.GetHeight() / 2) / MM
            good, rest = [], []
            s = int(step * MM)
            for x in range(bb.GetX(), bb.GetRight() + 1, s):
                for y in range(bb.GetY(), bb.GetBottom() + 1, s):
                    v = pcbnew.VECTOR2I(x, y)
                    if not a.Contains(v):
                        continue
                    xm, ym = x / MM, y / MM
                    if any(e[0] <= xm <= e[2] and e[1] <= ym <= e[3] for e in exclude):
                        continue
                    (good if any(m.Contains(v) for m in main[other]) else rest).append((xm, ym))
            pts = sorted(good, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
            pts += sorted(rest, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
            if pts:
                lines.append('STITCH GND ' + ' '.join(f'{x:.3f} {y:.3f}' for x, y in pts[:most]))
                n += 1
    with open(job, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    return n


def ground_spokes(b, path, net_re=r'^GND$', max_gap=1.0, cap_gap=0.5, spoke_reach=0.2):
    """Where a via serves each SMD ground pad, as the kit's gnd_via_check.py judges it (its defaults):
        SPOKE REF:NUM cx cy half limit ux uy ux uy ux uy ux uy    on a thermal spoke, via edge <= limit from the pad
        NEAR REF:NUM limit                                        no spokes: via edge <= limit from the pad
    Pads in gnd_via_ignore.txt next to the board are left out."""
    import re
    gvc = _kit()
    rx = re.compile(net_re)
    ign = gvc.read_ignores(os.path.join(os.path.dirname(path), 'gnd_via_ignore.txt'), [])
    zones = gvc.ground_zones(b, rx)
    out = []
    for fp in sorted(b.GetFootprints(), key=lambda f: f.GetReference()):
        ref = fp.GetReference()
        for p, name in zip(fp.Pads(), pad_names(fp)):
            if p.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or not rx.search(p.GetNetname() or ''):
                continue
            if ref in ign or name in ign or name.split('#')[0] in ign:
                continue
            rule = gvc.spoke_rule(p, zones, spoke_reach)
            if rule is None:
                out.append(f'NEAR {name} {cap_gap if ref.startswith("C") and len(list(fp.Pads())) == 2 else max_gap}')
            else:
                d = ' '.join(f'{u:.6f} {v:.6f}' for u, v in rule['dirs'])
                out.append(f'SPOKE {name} {rule["centre"][0]:.4f} {rule["centre"][1]:.4f} {rule["half"]:.4f} '
                           f'{rule["limit"]:.4f} {d}')
    return out


def import_result(path, res, lock_nets=()):
    """Replace every unlocked track and via with RESULT's, fill the zones, save.  Nets in lock_nets are then locked
    (a later stage routes around them)."""
    b = pcbnew.LoadBoard(path)
    st = stack(b)
    cn = canon(b)                                                   # the router's codes (export) -> net info
    nets = {cn[int(k)]: v for k, v in b.GetNetsByNetcode().items() if int(k) > 0}   # before any Remove: after one, SWIG returns
    for t in list(b.Tracks()):                                      # a bare SwigPyObject for the board's net info
        if not t.IsLocked():
            b.Remove(t)
    lock_nets = set(lock_nets)
    n_t = n_v = 0
    for line in open(res, encoding='utf-8'):
        f = line.split()
        if not f or f[0] not in ('TRACK', 'VIA'):
            continue
        if (f[0] == 'TRACK' and f[3] == '1') or (f[0] == 'VIA' and f[2] == '1'):
            continue                             # locked: already on the board
        code = int(f[1])
        if f[0] == 'TRACK':                      # TRACK net layer locked width x1 y1 x2 y2
            t = pcbnew.PCB_TRACK(b)
            t.SetLayer(st[int(f[2])])
            t.SetWidth(pcbnew.FromMM(float(f[4])))
            t.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(float(f[5])), pcbnew.FromMM(float(f[6]))))
            t.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(float(f[7])), pcbnew.FromMM(float(f[8]))))
            n_t += 1
        else:
            t = pcbnew.PCB_VIA(b)
            t.SetViaType(pcbnew.VIATYPE_THROUGH)
            t.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            t.SetWidth(pcbnew.FromMM(float(f[3])))
            t.SetDrill(pcbnew.FromMM(float(f[4])))
            t.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(float(f[5])), pcbnew.FromMM(float(f[6]))))
            n_v += 1
        if code > 0:
            t.SetNet(nets[code])
            if nets[code].GetNetname() in lock_nets:
                t.SetLocked(True)
        b.Add(t)
    fill(b)
    b.Save(path)
    return n_t, n_v


def fill(b):
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())


def check(path, out=None):
    """kicad-cli DRC, every severity (zones refilled, parity on) -> errors / warnings by type, unconnected."""
    out = out or os.path.splitext(path)[0] + '-drc.json'
    cli = os.path.join(os.path.dirname(sys.executable), 'kicad-cli.exe')
    if not os.path.exists(cli):
        cli = 'kicad-cli'
    # every severity: the project may file unconnected items or hole-to-hole as warnings (2026-11-30: a check of
    # errors only reported 0 unconnected on a board with 77)
    subprocess.run([cli, 'pcb', 'drc', '--format', 'json', '--severity-all', '--refill-zones', '--schematic-parity',
                    '--output', out, path], capture_output=True, text=True)
    d = json.load(open(out, encoding='utf-8'))
    errs, warns = {}, {}
    for v in d.get('violations', []):
        k = errs if v['severity'] == 'error' else warns
        k[v['type']] = k.get(v['type'], 0) + 1
    return {'errors': errs, 'warnings': warns, 'unconnected': len(d.get('unconnected_items', [])),
            'parity': len(d.get('schematic_parity', [])), 'report': out}


if __name__ == '__main__':
    cmd, board = sys.argv[1], sys.argv[2]
    if cmd == 'export':
        print('wrote', export(board, sys.argv[3]), 'lines to', sys.argv[3])
    elif cmd == 'import':
        lock = sys.argv[sys.argv.index('--lock') + 1].split(',') if '--lock' in sys.argv else ()
        print('imported %d tracks, %d vias' % import_result(board, sys.argv[3], lock))
    elif cmd == 'check':
        print(json.dumps(check(board, sys.argv[3] if len(sys.argv) > 3 else None)))
    else:
        sys.exit(__doc__)
