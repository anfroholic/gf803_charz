#!/usr/bin/env python3
"""Four-layer front end for the kicad_ai_tools routing kit (route_board.py).

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/route4.py BOARD.kicad_pcb --from-scratch
        --variants inner3,inner5 [any other route_board.py option]

The kit (github.com/anfroholic/kicad_ai_tools, a sibling checkout; KICAD_AI_TOOLS or BOARDS_TOOLS overrides the
path) is used unchanged.  It was built on two-layer boards, so this adds what a board with a routable inner layer
needs, and nothing else:

- variants that price the inner signal layer (In2, named PWR on these boards) above the outer layers, so tracks go
  there only where F.Cu and B.Cu are full and the +3V3 pour on it stays mostly whole;
- a layer rule for every layer in the rules file (Freerouting 2.5 applies them by position);
- the board's custom clearances that Freerouting cannot see in a net class: via to track and through-hole pad to
  track (the NextPCB rules in the board's .kicad_dru), as grown via and through-hole padstacks; the import puts the
  vias back to their real size;
- staged variants: the nets that cross between the analog island and the rest are routed first and locked;
- a neck-down floor that keeps Freerouting's 3/4-width pieces at 0.1 mm or more;
- a memory guard (see MEMORY below): a heap cap on every JVM, --jobs cut to what fits in free RAM, each Freerouting
  run held until there is room, and killed (its variant fails) if the machine runs short while it routes.

route_board.py re-runs itself for every pcbnew step and every variant; those child runs come back through this file
(its __file__ is pointed here), so they see the same additions.
"""
import ctypes
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
GITHUB = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
KIT = os.environ.get('KICAD_AI_TOOLS') or os.environ.get('BOARDS_TOOLS') or os.path.join(GITHUB, 'kicad_ai_tools')
if not os.path.exists(os.path.join(KIT, 'route_board.py')):
    sys.exit(f'routing needs the kicad_ai_tools kit at {KIT} (set KICAD_AI_TOOLS)')
sys.path.insert(0, KIT)
import route_board as rb  # noqa: E402

INNER = 'PWR'            # In2's layer name on these boards (In1, GND, is a power layer: not routable)
VIA_TO_TRACK = 0.18      # mm, .kicad_dru "NextPCB via to track"
PTH_TO_TRACK = 0.23      # mm, .kicad_dru "NextPCB PTH to track"
NECK_UM = 134            # 3/4 of it is 0.1 mm

# MEMORY.  This machine (80 GB) also runs Docker jobs that may take 56 GB (the bldc_driver harden queue; .wslconfig
# lets WSL have 68).  On 2026-11-29 Windows logged low virtual memory three times while routing experiments shared it
# with them, and up to six Freerouting runs went at once.  Freerouting itself peaks at 0.55-0.74 GB of heap here (its
# log), but under a 3 GB cap; a JVM with no cap may take a quarter of the RAM.
JAVA_HEAP = '-Xms256m -Xmx3g'
JOB_GB = 5.0             # one variant at its peak: the 3 GB heap, the JVM's own memory, the variant's pcbnew process
RESERVE_GB = 12.0        # left free for Windows and everything else running
KILL_GB = 4.0            # a running Freerouting is killed when free RAM or free commit falls below this
WAIT_MIN = 60            # a Freerouting run waits at most this long for JOB_GB + RESERVE_GB to be free


class _MemStatus(ctypes.Structure):
    _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong)] + [
        (n, ctypes.c_ulonglong) for n in ('total_phys', 'avail_phys', 'total_commit', 'avail_commit',
                                          'total_virtual', 'avail_virtual', 'avail_ext_virtual')]


def mem_free_gb():
    """min(free RAM, free commit) in GB; inf where neither can be read."""
    if os.name == 'nt':
        s = _MemStatus()
        s.dwLength = ctypes.sizeof(s)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            return min(s.avail_phys, s.avail_commit) / 2 ** 30
    try:
        kb = dict(re.findall(r'(\w+):\s+(\d+) kB', open('/proc/meminfo').read()))
        return min(int(kb['MemAvailable']), int(kb['CommitLimit']) - int(kb['Committed_AS'])) / 2 ** 20
    except (OSError, KeyError):
        return float('inf')


def _v(name, inner, bcu=2.0, via=100, **kw):
    return dict(name=name, style='inner', widths=True, fanout=False, via_cost=via,
                layer_costs={'F.Cu': 1.0, 'B.Cu': bcu, INNER: inner}, **kw)


rb.VARIANTS += [
    _v('inner3', 3.0),
    _v('inner5', 5.0),
    _v('inner3+fewer-vias', 3.0, via=250),
    _v('inner2-B1', 2.0, bcu=1.0),
    _v('inner3+pour-spacing', 3.0, spacing=True),
    _v('inner1-B1', 1.0, bcu=1.0, via=50),
    # staged (route_once below): the island's crossing nets first, then the rest.  The crossing stage prices the
    # inner layer lowest and vias cheap: priced like the rest, Freerouting ran them round the island and the DUT
    # bundle on F.Cu and 12 of 89 connections stayed open on an empty board (2026-11-29).
    _v('staged3', 3.0, via=50, stages=True, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0}, cross_via=30),
    _v('staged2-B1', 2.0, bcu=1.0, via=50, stages=True, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0},
       cross_via=30),
    # many small stages: +3V3 escapes, crossing nets, the DUT bundle, island-local, east-local, then the rest
    _v('multi3', 3.0, via=50, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0}, cross_via=30,
       stages=['nets:+3V3', 'cross', 'class:DUT|DUT_PWR', 'west', 'east']),
    _v('multi3-cross-first', 3.0, via=50, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0}, cross_via=30,
       stages=['cross', 'nets:+3V3', 'class:DUT|DUT_PWR', 'west', 'east']),
    _v('multi3-bundle-first', 3.0, via=50, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0}, cross_via=30,
       stages=['class:DUT|DUT_PWR', 'cross', 'nets:+3V3', 'west', 'east']),
    _v('multi2-bundle-first', 2.0, bcu=1.0, via=50, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0},
       cross_via=30, stages=['class:DUT|DUT_PWR', 'cross', 'nets:+3V3', 'west', 'east']),
    # most constrained first (the J1 bundle, then the island's and the east part's local nets, the +3V3 escapes),
    # the long crossing nets last, then a final stage that may rip up anything
    _v('ordered3', 3.0, via=50, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0}, cross_via=30, unlock_last=True,
       stages=['class:DUT|DUT_PWR', 'west', 'east', 'nets:+3V3', 'cross']),
    _v('ordered2-B1', 2.0, bcu=1.0, via=50, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0}, cross_via=30,
       unlock_last=True, stages=['class:DUT|DUT_PWR', 'west', 'east', 'nets:+3V3', 'cross']),
    # +3V3 escapes first (routed late they lose their via spots: 21-26 of 91 open), then the J1 bundle with the
    # Analog class (the contact lines to the back-side switches, FORCE / SENSE)
    _v('pwr-first3', 3.0, via=50, cross_costs={'F.Cu': 2.0, 'B.Cu': 2.0, INNER: 1.0}, cross_via=30, unlock_last=True,
       stages=['nets:+3V3', 'class:DUT|DUT_PWR|Analog', 'west', 'east', 'cross']),
    # six layers: F.Cu / GND / SIG2 / SIG3 / PWR (the mixed pour layer) / B.Cu
    dict(name='six', style='inner', widths=True, fanout=False, via_cost=50,
         layer_costs={'F.Cu': 1.0, 'SIG2': 1.5, 'SIG3': 1.5, INNER: 5.0, 'B.Cu': 2.0}),
    dict(name='six-staged', style='inner', widths=True, fanout=False, via_cost=50, stages=True, cross_via=30,
         layer_costs={'F.Cu': 1.0, 'SIG2': 1.5, 'SIG3': 1.5, INNER: 5.0, 'B.Cu': 2.0},
         cross_costs={'F.Cu': 2.0, 'SIG2': 1.0, 'SIG3': 1.0, INNER: 5.0, 'B.Cu': 2.0}),
    dict(name='six-multi', style='inner', widths=True, fanout=False, via_cost=50, cross_via=30,
         stages=['nets:+3V3', 'cross', 'class:DUT|DUT_PWR', 'west', 'east'],
         layer_costs={'F.Cu': 1.0, 'SIG2': 1.5, 'SIG3': 1.5, INNER: 5.0, 'B.Cu': 2.0},
         cross_costs={'F.Cu': 2.0, 'SIG2': 1.0, 'SIG3': 1.0, INNER: 5.0, 'B.Cu': 2.0}),
    dict(name='six-ordered', style='inner', widths=True, fanout=False, via_cost=50, cross_via=30, unlock_last=True,
         stages=['class:DUT|DUT_PWR', 'west', 'east', 'nets:+3V3', 'cross'],
         layer_costs={'F.Cu': 1.0, 'SIG2': 1.5, 'SIG3': 1.5, INNER: 5.0, 'B.Cu': 2.0},
         cross_costs={'F.Cu': 2.0, 'SIG2': 1.0, 'SIG3': 1.0, INNER: 5.0, 'B.Cu': 2.0}),
    dict(name='six-pwr-first', style='inner', widths=True, fanout=False, via_cost=50, cross_via=30, unlock_last=True,
         stages=['nets:+3V3', 'class:DUT|DUT_PWR|Analog', 'west', 'east', 'cross'],
         layer_costs={'F.Cu': 1.0, 'SIG2': 1.5, 'SIG3': 1.5, INNER: 5.0, 'B.Cu': 2.0},
         cross_costs={'F.Cu': 2.0, 'SIG2': 1.0, 'SIG3': 1.0, INNER: 5.0, 'B.Cu': 2.0}),
    dict(name='six-bundle-first', style='inner', widths=True, fanout=False, via_cost=50, cross_via=30,
         stages=['class:DUT|DUT_PWR', 'cross', 'nets:+3V3', 'west', 'east'],
         layer_costs={'F.Cu': 1.0, 'SIG2': 1.5, 'SIG3': 1.5, INNER: 5.0, 'B.Cu': 2.0},
         cross_costs={'F.Cu': 2.0, 'SIG2': 1.0, 'SIG3': 1.0, INNER: 5.0, 'B.Cu': 2.0}),
]
# Power nets at 0.3 mm (the kit's hand style: 0.5 mm).  These rails carry 0.75 A at most (the USB fuse), and 0.5 mm
# tracks at 0.2 mm clearance could not reach the island's SOT-23 and TSSOP pins.
rb.HAND_WIDTHS = dict(rb.HAND_WIDTHS, power=0.3)

_tune = rb.tune_dsn
_import = rb.STEPS['import']


def _per_mm(text):
    m = re.search(r'\(resolution\s+(\w+)\s+([\d.]+)\)', text)
    return {'um': 1000.0, 'mm': 1.0, 'mil': 1000 / 25.4, 'inch': 1 / 25.4}[m.group(1) if m else 'um']


def _padstacks(text, fn):
    """text with fn(name, block) applied to every (padstack ...) block."""
    out, pos = [], 0
    for m in re.finditer(r'\(padstack\s+"?([^\s")]+)', text):
        if m.start() < pos:
            continue
        end = rb._sexpr_end(text, m.start())
        out.append(text[pos:m.start()] + fn(m.group(1), text[m.start():end]))
        pos = end
    out.append(text[pos:])
    return ''.join(out)


def _grow(block, add):
    block = re.sub(r'\(circle (\S+) ([\d.]+)', lambda m: f'(circle {m.group(1)} {float(m.group(2)) + add:.1f}', block)
    return re.sub(r'\(path (\S+) ([\d.]+)', lambda m: f'(path {m.group(1)} {float(m.group(2)) + add:.1f}', block)


def tune_dsn(dsn, **kw):
    """The kit's tune, then the via-to-track and PTH-to-track rules as larger copper: every via padstack and every
    through-hole padstack ('[A]', all layers) grows by twice the rule minus the smallest net-class clearance, so
    Freerouting's own class clearance from the grown shape is the rule from the real one.  (Typed clearances
    wire_via / pin_wire do not work: Freerouting 2.5 files them under its 'via' and 'pin' clearance classes, and
    neither the vias it places for a net class nor the pre-placed ground vias are in them; 2026-11-29 run: 91 tracks
    0.15 mm from vias.)  import_ses puts the vias back to their real size."""
    _tune(dsn, **kw)
    text = open(dsn, encoding='utf-8').read()
    per_mm = _per_mm(text)
    base = min(float(c) / per_mm for c in
               re.findall(r'\(rule\s+\(width\s+[\d.]+\)\s+\(clearance\s+([\d.]+)\)', text))
    via_add, pth_add = 2 * (VIA_TO_TRACK - base) * per_mm, 2 * (PTH_TO_TRACK - base) * per_mm

    def fn(name, block):
        if name.startswith('Via['):
            return _grow(block, via_add)
        return _grow(block, pth_add) if '[A]' in name else block

    with open(dsn, 'w', encoding='utf-8') as fh:
        fh.write(_padstacks(text, fn))


def import_ses(path, ses):
    """The kit's import, after setting each via padstack in the SES back to the diameter in its name
    ('Via[0-3]_600:300_um' -> 600 um), undoing tune_dsn's growth (KiCad takes a via's size from the SES shape)."""
    text = open(ses, encoding='utf-8').read()
    dsn = os.path.splitext(ses)[0] + '.dsn'
    grown = {}
    if os.path.exists(dsn):
        d = open(dsn, encoding='utf-8').read()
        for m in re.finditer(r'\(padstack\s+"?(Via\[[^\s")]+)"?\s*\(shape\s+\(circle\s+\S+\s+([\d.]+)', d):
            grown[m.group(1)] = float(m.group(2))

    def fn(name, block):
        real = re.search(r'_([\d.]+):[\d.]+_um$', name)
        if not name.startswith('Via[') or not real or name not in grown:
            return block
        k = float(real.group(1)) * _per_mm(d) / 1000.0 / grown[name]
        return re.sub(r'\(circle (\S+) ([\d.]+)', lambda m: f'(circle {m.group(1)} {float(m.group(2)) * k:.1f}', block)

    with open(ses, 'w', encoding='utf-8') as fh:
        fh.write(_padstacks(text, fn))
    _import(path, ses)


def write_rules(dsn, layer_costs):
    """As the kit's write_rules, but with one layer_rule for EVERY layer of the DSN, in board order.  Freerouting 2.5
    applies the rules file's layer rules by position, not by name: with only the signal layers listed (F.Cu, PWR,
    B.Cu) it gave In1 (the GND power layer) PWR's cost, PWR got B.Cu's, and B.Cu fell back to Freerouting's own
    1.6 / 5.0 with a direction preference (its log, 2026-11-29: "Layer 3: ... preferredDirectionTraceCost 0.0 -> 1.6")."""
    text = open(dsn, encoding='utf-8').read()
    layers = re.findall(r'\(layer\s+"?([^\s")]+)"?\s*\n?\s*\(type\s+(\w+)\)', text)
    if not any(n in layer_costs for n, _ in layers):
        return None
    stem = os.path.splitext(dsn)[0]
    body = ''
    for i, (name, kind) in enumerate(layers):
        c = float(layer_costs.get(name, 1.0))
        body += (f"    (layer_rule {name}\n      (active {'on' if kind == 'signal' else 'off'})\n"
                 f"      (preferred_direction {'horizontal' if i % 2 == 0 else 'vertical'})\n"
                 f"      (preferred_direction_trace_costs {c:g})\n      (against_preferred_direction_trace_costs {c:g})\n"
                 f"    )\n")
    path = stem + '.rules'
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(f"(rules PCB {os.path.basename(stem)}\n  (autoroute_settings\n    (autoroute on)\n"
                 f"    (postroute on)\n    (vias on)\n{body}  )\n)\n")
    return path


PLANE_NETS = ('GND', '+3V3')   # joined by the planes; never a stage of their own


def _positions(text):
    """{ref: (x, y)} in DSN units from the placement."""
    pl = text[text.index('(placement'):text.index('(library')]
    return {r: (float(x), float(y)) for r, x, y in re.findall(r'\(place\s+"?([^\s")]+)"?\s+([-\d.]+)\s+([-\d.]+)', pl)}


def _nets(text):
    """[(name, [pin refs], match)] from the network."""
    net = text[text.index('(network'):]
    off = text.index('(network')
    out = []
    for m in re.finditer(r'\(net\s+"?([^\s")]+)"?\s*\(pins\s+([^)]*)\)', net):
        out.append((m.group(1), m.group(2).split(), (off + m.start(2), off + m.end(2))))
    return out


def split_x(text):
    """x (DSN units) between the two pours of the mixed inner layer (GND under the analog island, +3V3 east of it),
    or None."""
    span = {}
    for n, layer, coords in re.findall(r'\(plane\s+"?([^\s")]+)"?\s+\(polygon\s+(\S+)\s+[\d.]+\s+([-\d.\s]+)\)', text):
        if layer == INNER:
            xs = [float(c) for c in coords.split()][0::2]
            span[n] = (min(xs), max(xs))
    if 'GND' in span and '+3V3' in span and span['GND'][1] <= span['+3V3'][0]:
        return (span['GND'][1] + span['+3V3'][0]) / 2
    return None


def crossing_nets(text):
    """Nets with pins on both sides of split_x (the island's links to the rest of the board), plane nets excluded."""
    sx = split_x(text)
    if sx is None:
        return set()
    pos = _positions(text)
    out = set()
    for n, pins, _ in _nets(text):
        xs = [pos[p.rsplit('-', 1)[0]][0] for p in pins if p.rsplit('-', 1)[0] in pos]
        if n not in PLANE_NETS and xs and min(xs) < sx < max(xs):
            out.add(n)
    return out


def _classes(text):
    """{net: class name} from the DSN's (class NAME net net ...) blocks."""
    out = {}
    for m in re.finditer(r'\(class\s+"?([^\s")]+)"?\s+([^(]*)\(circuit', text):
        for n in re.findall(r'"[^"]*"|\S+', m.group(2)):
            out[n.strip('"')] = m.group(1)
    return out


def stage_nets(text, sel):
    """The nets a stage selector picks: 'cross' (both sides of split_x), 'west' / 'east' (all pins on one side),
    'class:A|B' (net classes, any '<class>_power' split of them included), 'rest' (every net)."""
    names = {n for n, pins, _ in _nets(text) if len(pins) > 1}
    if sel == 'rest':
        return names
    if sel.startswith('nets:'):
        return names & set(sel[5:].split('|'))
    if sel == 'cross':
        return crossing_nets(text)
    if sel.startswith('class:'):
        want = set(sel[6:].split('|'))
        cls = _classes(text)
        return {n for n in names if cls.get(n, '').removesuffix('_power') in want}
    sx, pos = split_x(text), _positions(text)
    if sx is None:
        return set()
    out = set()
    for n, pins, _ in _nets(text):
        xs = [pos[p.rsplit('-', 1)[0]][0] for p in pins if p.rsplit('-', 1)[0] in pos]
        if n in PLANE_NETS or len(xs) < 2:
            continue
        if (sel == 'west' and max(xs) < sx) or (sel == 'east' and min(xs) > sx):
            out.add(n)
    return out


def keep_only(dsn, keep):
    """Cut every net not in keep down to its first pin, so Freerouting routes only keep (the other pads stay, as
    obstacles)."""
    text = open(dsn, encoding='utf-8').read()
    for n, pins, (a, b) in reversed(_nets(text)):
        if n not in keep and len(pins) > 1:
            text = text[:a] + pins[0] + text[b:]
    with open(dsn, 'w', encoding='utf-8') as fh:
        fh.write(text)


_route_once = rb.route_once


def route_once(board, cfg, fr, args, info, env):
    """The kit's route_once, or for a variant with stages: route the board a few nets at a time, each stage on the
    board the earlier ones left (their routing locked), then the kit's stitch and evaluation.  cfg['stages'] lists
    stage_nets selectors; True means ['cross', 'rest'].  The last stage is 'rest' (every net still open) with
    args.passes; the others get cfg['stage_passes'] (default 6).  The 'cross' stage uses cfg['cross_costs'] and
    cfg['cross_via'].  Routed in one go, Freerouting's rip-up never settled on this board: 157-205 unrouted with 4 or
    6 layers, with or without pre-placed ground vias, while the same nets routed a few at a time go through in a few
    passes (2026-11-29)."""
    if not cfg.get('stages'):
        return _route_once(board, cfg, fr, args, info, env)
    stages = ['cross', 'rest'] if cfg['stages'] is True else list(cfg['stages'])
    if stages[-1] != 'rest':
        stages.append('rest')
    stem = os.path.splitext(board)[0]
    dsn, ses = stem + '.dsn', stem + '.ses'
    threads = max(1, (os.cpu_count() or 4) // max(1, getattr(args, 'jobs', 1)) - 1)
    base = ['--gui.enabled=false', f'--router.neck_width_um={rb.neck_um(info):.0f}', '--router.fanout.enabled=false',
            f'--router.optimizer.max_threads={threads}'] + [f'--{k}={v}' for k, v in cfg.get('fr', {}).items()]
    locks, done = [], set()
    via = cfg.get('via_cost', 100)
    for i, name in enumerate(stages):
        last = i == len(stages) - 1
        passes = args.passes if last else cfg.get('stage_passes', 6)
        costs = cfg.get('cross_costs', cfg['layer_costs']) if name == 'cross' else cfg['layer_costs']
        vc = cfg.get('cross_via', via) if name == 'cross' else via
        if last and cfg.get('unlock_last'):
            # the last stage may rip up and re-route anything the earlier stages placed (Freerouting keeps its best
            # board, so it can only improve on the staged result)
            for lst in locks:
                rb.step('unlock', board, lst, quiet=True)
                os.remove(lst)
            locks = []
        rb.step('export', board, dsn, quiet=True)
        tune_dsn(dsn, widths=rb.HAND_WIDTHS if cfg.get('widths') else None, edge=info.get('edge_clear'))
        if not last:
            keep = stage_nets(open(dsn, encoding='utf-8').read(), name) - done
            if not name.startswith('nets:'):
                keep -= set(PLANE_NETS)
            done |= keep
            rb.log(f'  stage {name}: {len(keep)} nets')
            if not keep:
                continue
            keep_only(dsn, keep | {'GND'})
        rules = write_rules(dsn, costs)
        if os.path.exists(ses):
            os.remove(ses)
        r = rb.run(fr + ['-de', dsn, '-do', ses] + (['-dr', rules] if rules else [])
                   + [f'--router.autorouter.max_passes={passes}', f'--router.scoring.via_costs={vc}'] + base,
                   timeout=getattr(args, 'fr_timeout', 30) * 60 or None)
        if r.returncode == -9 or not os.path.exists(ses):
            for lst in locks:
                rb.step('unlock', board, lst, quiet=True)
            why = r.stderr.strip()[-200:] if r.returncode == -9 else 'Freerouting produced no SES'
            return None, None, [f'stage {name}: {why}']
        rb.step('import', board, ses, quiet=True)
        if not last:
            lst = f'{stem}-locked{i}.txt'
            rb.step('lock', board, lst, quiet=True)
            locks.append(lst)
    for lst in locks:
        rb.step('unlock', board, lst, quiet=True)
        os.remove(lst)
    res, lines = rb.stitch_loop(board, stem, env, args.net_pattern)
    m, p = rb.evaluate(board, stem, env, args.net_pattern, res)
    return m, p, lines


_run = rb.run


def run(cmd, env=None, check=False, timeout=None):
    """The kit's run, except for a Freerouting run (it has -de): that one starts only with JOB_GB + RESERVE_GB free
    (waiting up to WAIT_MIN), gets the JAVA_HEAP cap, and is killed if free memory falls below KILL_GB or it passes
    timeout.  Either way it comes back as the kit's timed-out result (returncode -9), the reason in stderr."""
    if '-de' not in cmd:
        return _run(cmd, env=env, check=check, timeout=timeout)
    need, t0 = JOB_GB + RESERVE_GB, time.time()
    while mem_free_gb() < need:
        if time.time() - t0 > WAIT_MIN * 60:
            return subprocess.CompletedProcess(cmd, -9, '', f'memory guard: less than {need:.0f} GB free for '
                                                            f'{WAIT_MIN} min; Freerouting not started')
        time.sleep(30)
    env = dict(os.environ if env is None else env)
    env.setdefault('JAVA_TOOL_OPTIONS', JAVA_HEAP)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    t0 = time.time()
    while True:
        try:
            out, err = p.communicate(timeout=15)
            return subprocess.CompletedProcess(cmd, p.returncode, out, err)
        except subprocess.TimeoutExpired:
            pass
        free = mem_free_gb()
        why = (f'timed out after {timeout:.0f} s' if timeout and time.time() - t0 > timeout else
               f'memory guard: killed Freerouting with {free:.1f} GB free' if free < KILL_GB else None)
        if why:
            p.kill()
            p.communicate()
            print(why, file=sys.stderr, flush=True)
            return subprocess.CompletedProcess(cmd, -9, '', why)


def cap_jobs(argv):
    """argv with --jobs cut to the variants that fit in free memory now (the kit's default is 4)."""
    argv = list(argv)
    i = next((k for k, a in enumerate(argv) if a == '--jobs' or a.startswith('--jobs=')), None)
    jobs = 4 if i is None else int(argv[i].split('=', 1)[1] if '=' in argv[i] else argv[i + 1])
    free = mem_free_gb()
    fit = max(1, int((free - RESERVE_GB) // JOB_GB)) if free != float('inf') else jobs
    if fit < jobs:
        print(f'memory guard: {free:.0f} GB free, so --jobs {fit} (asked {jobs})', flush=True)
        if i is None:
            argv += ['--jobs', str(fit)]
        elif '=' in argv[i]:
            argv[i] = f'--jobs={fit}'
        else:
            argv[i + 1] = str(fit)
    return argv


rb.tune_dsn = tune_dsn
rb.route_once = route_once
rb.STEPS['import'] = import_ses
rb.write_rules = write_rules
rb.run = run
rb.neck_um = lambda info: max(NECK_UM, -(-info['min_track_um'] // 0.75))
rb.__file__ = os.path.abspath(__file__)

if __name__ == '__main__':
    os.environ.setdefault('JAVA_TOOL_OPTIONS', JAVA_HEAP)
    if len(sys.argv) > 1 and sys.argv[1] not in ('--step', '--variant'):
        sys.argv = cap_jobs(sys.argv)
    sys.exit(rb.main())
