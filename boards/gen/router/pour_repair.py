"""Pour repair: join the lost pieces of GND pour that a stitching via cannot reach.

After routing, the GUARD pour and stitching (route_plan.stitch), the pieces still lost are fenced by tracks: on F.Cu
by a bus whose lines run closer than the pour's 0.55 mm pass-through gap, and with every via spot inside the piece
taken by inner-layer copper.  The lost pieces of min_area mm2 or more (the kit's pour_check.py, In1 counted as
ground, as bridge.pour_report) are tried one at a time: the nets that fence it route again (route_plan.resume, their
REDO set) with its box made `mult` x dearer on its own layer (RCOST).  A try is kept only if nothing opens and the
pour gets better (fewer lost pieces of min_area or more, else more F.Cu reach); otherwise the board goes back.

Every step that loads the board runs in a fresh python: after import_result's removals, pcbnew's SWIG hands the next
LoadBoard back as a bare SwigPyObject (see route_plan.stitch).

    python pour_repair.py BOARD.kicad_pcb --pieces MIN_AREA OUT.json      {"reach": {...}, "pieces": [...]}
    python pour_repair.py BOARD.kicad_pcb --try SPEC_JSON OUT.json        one try (resume kwargs) -> {"res", "log"}
"""
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _pieces_here(board, min_area):
    """{reach, pieces: [{layer, area, box (KiCad mm), fence}]}: the lost GND pieces on F.Cu / B.Cu."""
    import pcbnew
    import bridge
    bridge._kit()
    import pour_check
    pour_check.LAYERS = {pcbnew.F_Cu: 'F.Cu', pcbnew.In1_Cu: 'In1.Cu', pcbnew.B_Cu: 'B.Cu'}
    rep = pour_check.analyse(pcbnew.LoadBoard(board), re.compile(r'^GND$'), min_area=min_area)
    out = []
    for d in rep.get('_draw', []):
        for f in d['frags']:
            if f['kind'] == 'main' or f['area'] < min_area or f['layer'] not in (pcbnew.F_Cu, pcbnew.B_Cu):
                continue
            bb = f['poly'].BBox()
            out.append(dict(layer=pour_check.LAYERS[f['layer']], area=round(f['area'], 2),
                            box=[round(pcbnew.ToMM(v), 3) for v in (bb.GetX(), bb.GetY(), bb.GetRight(), bb.GetBottom())],
                            fence=list(f['fence'])))
    out.sort(key=lambda p: (-p['area'], p['layer'], p['box']))
    reach = {k: v for k, v in rep['reach'].items() if 'In1' not in k}
    return dict(reach=reach, pieces=out)


def pieces(board, min_area=2.0):
    """_pieces_here in a fresh python; the result comes back in a file (SWIG's leak warnings go to stdout)."""
    out = board + '.pieces.json'
    if os.path.exists(out):
        os.remove(out)
    r = subprocess.run([sys.executable, os.path.abspath(__file__), board, '--pieces', str(min_area), out],
                       capture_output=True, text=True, errors='replace')
    if not os.path.exists(out):
        raise SystemExit('pour analysis failed (exit %d): %s' % (r.returncode, r.stderr[-3000:]))
    got = json.load(open(out, encoding='utf-8'))
    os.remove(out)
    return got


def _try_here(board, spec, out):
    """One try's route_plan.resume (spec: its keyword arguments, prev included); writes {res, log} to OUT."""
    import route_plan
    lines = []
    res = route_plan.resume(board, log=lambda s: lines.append(str(s)), **spec)
    json.dump(dict(res=res, log=lines), open(out, 'w', encoding='utf-8'))


def one_try(board, spec, log=print):
    """_try_here in a fresh python, as the stitch rounds: the route chain has already loaded and imported this board
    in the calling process, and pcbnew's SWIG hands a second LoadBoard back as a bare SwigPyObject (the first --route
    rebuild with pour repair, 2026-12-01: try 1 ran, try 2 died in bridge.export)."""
    out = board + '.try.json'
    if os.path.exists(out):
        os.remove(out)
    r = subprocess.run([sys.executable, os.path.abspath(__file__), board, '--try', json.dumps(spec), out],
                       capture_output=True, text=True, errors='replace')
    if not os.path.exists(out):
        raise SystemExit('pour try failed (exit %d): %s' % (r.returncode, r.stderr[-3000:]))
    got = json.load(open(out, encoding='utf-8'))
    os.remove(out)
    for ln in got['log']:
        log(ln)
    return got['res']


def _better(new, old):
    """Fewer lost pieces of min_area or more; at equal count, more F.Cu reach."""
    a, b = len(new['pieces']), len(old['pieces'])
    return a < b or (a == b and new['reach'].get('GND F.Cu', 0) > old['reach'].get('GND F.Cu', 0) + 0.05)


def repair(board, prev, where, again, stitch_exclude=(), log=print, mult=4.0, min_area=2.0, most=12, grow=0.3,
           extra='SEED 1;LCOST PWR 1.5', keep=('GND', '+3V3')):
    """Pour repair on BOARD (routed, GUARD-poured, stitched), whose last route result is PREV (.rt), one lost piece
    at a time, largest first, at most `most` tries: the piece's fence nets go again (route_plan.resume, redo_nets)
    with its box, grown by `grow` mm, `mult` x dearer on its layer.  A try is kept only if no net opens and the pour
    gets better, else the board goes back.  All of them at once (83 fence nets, mostly the DUT bundle's, 2026-12-01)
    ran 28 min and opened 4 bundle nets.  Then one more stitching.  where / again: resume's placement and job options,
    as the route chain used them.  Returns (before, after) pour states."""
    import route_plan
    work = os.path.dirname(prev)
    state = pieces(board, min_area)
    first = state
    log(f'pour: {len(state["pieces"])} lost pieces of {min_area:g} mm2 or more, reach {state["reach"]}')
    tried = set()
    for k in range(most):
        todo = [p for p in state['pieces'] if (p['layer'], round(p['box'][0]), round(p['box'][1])) not in tried
                and set(p['fence']) - set(keep)]
        if not todo:
            break
        p = todo[0]
        tried.add((p['layer'], round(p['box'][0]), round(p['box'][1])))
        fence = sorted(set(p['fence']) - set(keep))
        x0, y0, x1, y1 = p['box']
        rc = f'RCOST {p["layer"]} {mult:g} {x0 - grow:.3f} {y0 - grow:.3f} {x1 + grow:.3f} {y1 + grow:.3f}'
        backup = board + '.pour_backup'
        shutil.copyfile(board, backup)
        spec = dict(prev=prev, out_name=f'pour{k + 1}', extra=';'.join([extra, rc]), redo_nets=fence, **again,
                    **{o: v for o, v in where.items() if o != 'log'})
        res = one_try(board, spec, log)
        drc = res['drc'] or {}
        opened = res['failed'] or drc.get('unconnected', 0) or drc.get('errors')
        new = None if opened else pieces(board, min_area)
        what = f'{p["layer"]} {p["area"]:g} mm2 at ({(x0 + x1) / 2:.1f}, {(y0 + y1) / 2:.1f}), {len(fence)} fence nets'
        if opened or not _better(new, state):
            shutil.copyfile(backup, board)
            os.remove(backup)
            log(f'pour try {k + 1}, {what}: ' + ('a net opened' if opened else
                f'no better ({len(new["pieces"])} pieces, reach {new["reach"]})') + '; board restored')
            continue
        os.remove(backup)
        log(f'pour try {k + 1}, {what}: kept, {len(new["pieces"])} lost pieces, reach {new["reach"]}')
        state, prev = new, res['out']
    if state is not first:
        route_plan.stitch(board, work=work, exclude=stitch_exclude, log=log)
        state = pieces(board, min_area)
        log(f'pour after the repair and stitching: {len(state["pieces"])} lost pieces, reach {state["reach"]}')
    return first, state


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) >= 4 and a[1] == '--pieces':
        json.dump(_pieces_here(os.path.abspath(a[0]), float(a[2])), open(a[3], 'w', encoding='utf-8'))
    elif len(a) >= 4 and a[1] == '--try':
        _try_here(os.path.abspath(a[0]), json.loads(a[2]), a[3])
