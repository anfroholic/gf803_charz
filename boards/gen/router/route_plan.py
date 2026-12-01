"""Driver for the board router (PLAN §7): export -> Router.java -> import -> fill -> DRC.

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/router/route_plan.py BOARD.kicad_pcb
        [--job JOB.txt] [--work DIR] [--plus3-x0 MM] [--extra 'RIPPEN 0.3;SOFTEPS 1.5']

With no --job the whole board is routed in one job (make_job).  Intermediate files (.rt, the job, the router's
output) go to --work (default build/boards/<board name>/route/).  Every step that starts a process first checks free
memory and refuses to start under its need plus RESERVE_GB: a check that only prints a number stops nothing
(2026-11-29: a run started at 0.0 GB free RAM because the check and the launch were one shell line).  The router is
one JVM, heap capped at JAVA_HEAP_GB.
"""
import ctypes
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
CLASSES = os.environ.get('ROUTER_CLASSES') or os.path.join(REPO, 'build', 'router-classes')
JAVA_HEAP_GB = 3
RESERVE_GB = 8.0        # left free for everything else on the machine

# Layer costs: F.Cu cheapest, the two inner signal layers nearly as cheap with crossed preferred directions, B.Cu
# (the back parts) a little dearer, PWR (the +3V3 / GND pour layer) only where nothing else fits.
SETTINGS = """VIA 0.6 0.3
VIACOST 1.0
EPS 1.2
RIPPEN 0.5
SOFTPOP 6000000
HIST 0.05 1.0
RIPLIMIT 60
MAXITER 30000
LCOST F.Cu 1.0
LCOST SIG2 1.1
LCOST SIG3 1.1
LCOST B.Cu 1.3
LCOST PWR 6.0
DIR SIG2 1.0 1.6
DIR SIG3 1.6 1.0
"""


class _MemStatus(ctypes.Structure):
    _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong)] + [
        (n, ctypes.c_ulonglong) for n in ('total_phys', 'avail_phys', 'total_commit', 'avail_commit',
                                          'total_virtual', 'avail_virtual', 'avail_ext_virtual')]


def free_gb():
    """(free RAM, free commit) in GB."""
    s = _MemStatus()
    s.dwLength = ctypes.sizeof(s)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return s.avail_phys / 2 ** 30, s.avail_commit / 2 ** 30


def gate(need_gb, what):
    ram, commit = free_gb()
    if min(ram, commit) < need_gb + RESERVE_GB:
        raise SystemExit(f'memory gate: {what} needs {need_gb:.0f} GB + {RESERVE_GB:.0f} GB reserve; free RAM '
                         f'{ram:.1f} GB, free commit {commit:.1f} GB. Not started.')


def compile_router():
    src = os.path.join(HERE, 'Router.java')
    cls = os.path.join(CLASSES, 'Router.class')
    if not os.path.exists(cls) or os.path.getmtime(cls) < os.path.getmtime(src):
        gate(1, 'javac')
        subprocess.run(['javac', '-d', CLASSES, src], check=True)


# NUMA nodes with memory.  This machine's Threadripper 2970WX has four dies and two of them (nodes 1 and 3) have no
# memory of their own; a router JVM Windows started there ran 2-3x slower on the same job (batch 5, 2026-11-30: f1
# took 3000 s to iteration 1300, the same run pinned to node 0 took 820 s).  ROUTER_NUMA_NODES='' turns it off.
NUMA = [n.strip() for n in os.environ.get('ROUTER_NUMA_NODES', '0,2').split(',') if n.strip().isdigit()]


def run_router(rt_in, job, rt_out, log_path):
    """One router JVM, on Windows pinned to a NUMA node with memory (the one with fewer JVMs, by count).  `start`
    drops the exit code, so success is the output's STAT line."""
    if os.path.exists(rt_out):
        os.remove(rt_out)
    cmd = ['java', f'-Xmx{JAVA_HEAP_GB}g', '-cp', CLASSES, 'Router', rt_in, job, rt_out]
    if os.name == 'nt' and NUMA:
        n = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq java.exe', '/NH'], capture_output=True,
                           text=True).stdout.count('java.exe')
        # /NODE alone only prefers the node; /AFFINITY (relative to the node's own processors) keeps it there
        cmd = ['cmd', '/c', 'start', '', '/NODE', NUMA[n % len(NUMA)], '/AFFINITY', 'FFF', '/B', '/WAIT'] + cmd
    with open(log_path, 'w', encoding='utf-8') as fh:
        subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, text=True)
    return os.path.exists(rt_out) and any(ln.startswith('STAT') for ln in open(rt_out, encoding='utf-8'))


RING = (56.0, 37.0, 92.0, 76.0)     # KiCad mm: J1, its 100 ohm ring and the contact-mode cluster under / beside it


def make_job(rt, job, plus3_region, ring=RING, ring_local=False, fan_pins=(), dpwr_prio3=False, avoid=1.0,
             j1_mode='both', power_fan=False, fix=(), anchors=False, rn_avoid=1.0, order='name'):
    """The whole board in one job.  Priority 2 (never ripped up by the rest): the J1 -> 100 ohm -> iCE40 bundle, the
    DUT rails, every other net of a part in the ring box, and the plane vias of those parts and of the iCE40.  Then
    the island's +3V3 pads (west of plus3_region) as one tree into the +3V3 copper, the other signals (longest
    first), power at 0.3 mm, and one via per SMD pad into the +3V3 pour (inside plus3_region, KiCad mm) and onto a
    thermal spoke of every SMD ground pad."""
    nets, cls, pads, refs_of, rn_pos, rn_ref = {}, {}, {}, {}, {}, {}
    ring_refs, j1, padlist = set(), [], []
    for line in open(rt, encoding='utf-8'):
        f = line.split()
        if f[0] == 'NET':
            nets[int(f[1])], cls[int(f[1])] = f[2], f[3]
        elif f[0] == 'PAD' and int(f[1]) > 0:
            x, y, ref = float(f[5]), float(f[6]), f[7].split(':')[0]
            pads.setdefault(int(f[1]), []).append((x, y))
            padlist.append((int(f[1]), x, y, f[7]))
            refs_of.setdefault(ref, set()).add(int(f[1]))
            if ring[0] <= x <= ring[2] and ring[1] <= y <= ring[3]:
                ring_refs.add(ref)
            if ref.startswith('RN'):
                rn_pos[int(f[1])] = (x, y)
                rn_ref[int(f[1])] = ref
            if ref == 'J1':
                j1.append((x, y))

    def span(c):
        xs, ys = [p[0] for p in pads[c]], [p[1] for p in pads[c]]
        return max(xs) - min(xs) + max(ys) - min(ys)

    planes = {c for c in nets if nets[c] in ('GND', '+3V3')}
    # by name first, so every order below breaks its ties by name, not by net code: the codes change whenever the
    # schematic gains a net, and with them the route (B20's regeneration reordered the bundle)
    # (order='code' keeps the net-code order of batches 1-5, so a route begun then can still be rebuilt)
    by_name = order == 'name'
    multi = [c for c in nets if len(pads.get(c, ())) > 1 and c not in planes]
    if by_name:
        multi.sort(key=lambda c: nets[c])
    bundle = [c for c in multi if cls[c] in ('DUT', 'DUT_PWR')]
    ring_nets = sorted({c for r in ring_refs for c in refs_of[r]} - planes - set(bundle),
                       key=(lambda c: (span(c), nets[c])) if by_name else span)
    ring_nets = [c for c in ring_nets if c in multi]
    if ring_local:                  # only nets with every pad in the ring box (long nets that touch it rank as signals)
        ring_nets = [c for c in ring_nets if all(ring[0] <= x <= ring[2] and ring[1] <= y <= ring[3] for x, y in pads[c])]
    first = set(bundle) | set(ring_nets)
    power = sorted([c for c in multi if cls[c] == 'Power' and c not in first], key=span, reverse=True)
    signals = sorted([c for c in multi if c not in first and c not in power], key=span, reverse=True)
    # priority 2, first: the 100 ohm -> iCE40 nets.  The west arrays face away from the iCE40; their nets run as two
    # F.Cu buses along the column, north (RN3, RN2, RN1 -> the iCE40's top pins) and south (RN14, RN13, RN12 -> its
    # bottom pins), in the iCE40's pin order.  Routed outermost pin first, each bus nests without a crossing; in any
    # other order they wander along the column and shut the middle pins in (2026-11-30, runs 1-3: 17-31 left open).
    jx = sum(p[0] for p in j1) / len(j1) if j1 else 0
    jy = sum(p[1] for p in j1) / len(j1) if j1 else 0
    # the west arrays: west of J1, FPGA pads beside their DUT pads (facing away from the iCE40), not below them as
    # RN11's south of J1 (or any array turned so), whose lines leave straight toward the iCE40
    rn_x = {}
    for c, x, y, n in padlist:
        if n.startswith('RN'):
            rn_x.setdefault(n.split(':')[0], {}).setdefault(nets[c].startswith('FPGA_P'), []).append(x)
    west_rn = {r for r, d in rn_x.items() if True in d and False in d and min(d[True]) < jx - 3
            and abs(sum(d[True]) / len(d[True]) - sum(d[False]) / len(d[False])) > 0.5}
    fpga = [c for c in bundle if nets[c].startswith('FPGA_P') and c in rn_pos]
    north = sorted([c for c in fpga if rn_ref[c] in west_rn and rn_pos[c][1] < jy], key=lambda c: rn_pos[c][1])
    south = sorted([c for c in fpga if rn_ref[c] in west_rn and rn_pos[c][1] >= jy], key=lambda c: -rn_pos[c][1])
    rest = [c for c in fpga if c not in north and c not in south]
    if by_name:
        rest.sort(key=lambda c: (rn_pos[c][1], rn_pos[c][0]))
    bus = north + south + rest
    bundle = [c for c in bundle if c not in bus]
    # fan-outs (B17): the west arrays' FPGA pads face away from the iCE40 and J1's DUT rail pins sit at 0.4 mm
    # pitch; each joins its net only through a via of its own (FANOUTAT spots, else the nearest within 2 mm), laid
    # with the net before its tree.  Without them the last few of those pads lost their via spots to nets
    # crossing there (v10-v11: 5-9 west pads and DUT_IO / DUT_CORE / DUT_AUX left open in every run).
    by_ref = {}
    for c, x, y, n in padlist:
        by_ref.setdefault(n.split(':')[0], []).append((c, x, y, n))
    fans, fixed = [], {'j1': [], 'rn': [], 'u1': list(fan_pins)}
    rn_box, rn_own = [], set()
    # west arrays: a fixed stagger per array, by the FPGA pads' order along the array (2026-11-30, v12: the nearest
    # free spot, taken pad by pad, shut the middle pads in).  Offsets (mm, away from the array, along it): the first
    # pad's via sits in the gap before the array, the others in three columns; checked against NextPCB's via-track
    # 0.18 and the DUT clearance, within an array and across the 1.2 mm gap to the next.
    stagger = [(0.90, -0.45), (1.70, -0.15), (2.50, 0.0), (1.70, 0.20)]
    jitter = [(0, 0), (0.15, 0), (0, -0.1), (0, 0.1), (0.3, 0), (-0.1, 0)]
    for ref, ps in sorted(by_ref.items()):
        fp = sorted([q for q in ps if nets[q[0]].startswith('FPGA_P')], key=lambda q: q[2])
        dut = [q for q in ps if q not in fp]
        if ref not in west_rn or len(fp) != 4 or not dut:
            continue
        d = 1 if fp[0][1] > dut[0][1] else -1
        for (c, x, y, n), (a, b) in zip(fp, stagger):
            cand = [(x + d * (a + ja), y + b + jb) for ja, jb in jitter]
            fans.append(f'FANOUTAT {n} ' + ' '.join(f'{u:.3f} {v:.3f}' for u, v in cand))
            fixed['rn'].append(n)
            if rn_avoid > 1:
                rn_box.append((x + d * 3.0, y - 0.6, x - d * 1.6, y + 0.6))
                rn_own.update(nets[q[0]] for q in ps)
    # the west arrays' via field is theirs: the island's lines to the iCE40 and J1 crossed it on every layer and
    # walled in the fixed vias of RN12 / RN13 (c1-c3: 'no path to RN12:6-8'); they pay rn_avoid x there and go
    # round the column's ends
    if rn_box:
        xs = [v for b in rn_box for v in (b[0], b[2])]
        ys = [v for b in rn_box for v in (b[1], b[3])]
        fans.append(f'AVOID {rn_avoid:g} {min(xs):.2f} {min(ys):.2f} {max(xs):.2f} {max(ys):.2f} {",".join(sorted(rn_own))}')
    # J1's DUT rail pins and its analog contacts (DIE_*, FORCE, SENSE: they leave the east row for the switches and
    # the SMU, both west of J1): a via between its two pad rows (under the connector body), nearest the pin first
    for c, x, y, n in by_ref.get('J1', []):
        if cls[c] not in ('DUT_PWR', 'Analog'):
            continue
        side = 1 if x > jx else -1
        grid = [(jx + 0.1 * i, y + 0.1 * k) for i in range(-6, 7) for k in range(-8, 9)]
        grid.sort(key=lambda q: (q[0] - (jx + side * 0.6)) ** 2 + (q[1] - y) ** 2)
        # then outside the row, past the pad tips: the strip holds ~2 vias per 0.75 mm and the east row has seven
        # such pins in 2.4 mm (J1:9-15); facing them across the gap are the switched channels' array pads, so no
        # J1 -> array track runs there (v16: DUT_IO / DUT_CORE / DIE_VD / FORCE / SENSE still found no spot)
        out = [(x + side * (0.95 + 0.1 * i), y + 0.1 * k) for i in range(0, 16) for k in range(-8, 9)]
        out.sort(key=lambda q: (q[0] - x) ** 2 + (q[1] - y) ** 2)
        # the strip also carries J1's own end-pin tracks to RN4 / RN11 on F.Cu (t1), which a stub inward has to
        # cross: j1='out' leaves the strip to them
        # j1='split': the rails outward (their caps are there), the analog contacts between the rows first (they go
        # west, to the switches and the SMU; outward, J1:15 found no spot after J1:12-14 in every seed-2 run)
        outward = j1_mode == 'out' or (j1_mode == 'split' and cls[c] == 'DUT_PWR')
        cand = out[:160] if outward else grid[:100] + out[:100]
        fans.append(f'FANOUTAT {n} ' + ' '.join(f'{u:.3f} {v:.3f}' for u, v in cand))
        fixed['j1'].append((cls[c] != 'DUT_PWR', n))
    fixed['j1'] = [n for _, n in sorted(fixed['j1'], key=lambda q: (q[0], int(q[1].split(':')[1])))]
    # FIXFAN group 'pwin' (only when asked: FANOUTAT makes the pad a fan-out pin): the iCE40's +1V2 pins, each with
    # a via straight inward under the package, where its decoupling sits on B.Cu; outward each sits between bundle
    # pins (+1V2 open at U1:27 / U1:40 in most runs)
    u1 = by_ref.get('U1', [])
    if 'pwin' in fix and u1:
        ux, uy = sum(q[1] for q in u1) / len(u1), sum(q[2] for q in u1) / len(u1)
        fixed['pwin'] = []
        for c, x, y, n in u1:
            if cls[c] != 'Power' or c in planes:
                continue
            dx, dy = ux - x, uy - y
            ix, iy = ((1 if dx > 0 else -1), 0) if abs(dx) > abs(dy) else (0, (1 if dy > 0 else -1))
            cand = [(x + ix * d + iy * t, y + iy * d + ix * t) for d in (1.25, 1.5, 1.75, 2.0, 2.3)
                    for t in (0, 0.25, -0.25, 0.5, -0.5)]
            fans.append(f'FANOUTAT {n} ' + ' '.join(f'{u:.3f} {v:.3f}' for u, v in cand))
            fixed['pwin'].append(n)
    # the iCE40's power pins other than the planes' (+1V2 core, PLL): between bundle pins a 0.3 mm track cannot
    # reach them (v15: +1V2 open at U1:27 / U1:40); a via of their own first, nearest free spot
    pw = [n for c, x, y, n in by_ref.get('U1', []) if cls[c] == 'Power' and c not in planes]
    # FIXFAN group 'pw': the same pins' vias (and the PLL supply pins') laid first and locked
    fixed['pw'] = pw + [n for c, x, y, n in by_ref.get('U1', []) if nets[c].startswith('VCCPLL')]
    if pw and power_fan:
        fans.append('FANOUT 2.0 ' + ' '.join(pw))
    if fan_pins:
        fans.append('FANOUT 2.0 ' + ' '.join(fan_pins))
    # the strip between J1's pad rows (no F.Cu pads: the one place there for vias) is for J1's own GND and rail
    # vias; a searched via of any other net costs 6 mm more there (v15a: DUT_IO / DUT_CORE still found it full)
    if j1:
        y0, y1 = min(p[1] for p in j1), max(p[1] for p in j1)
        fans.append(f'VRCOST 6 {jx - 0.75:.2f} {y0:.2f} {jx + 0.75:.2f} {y1:.2f}')
        # and J1's whole footprint area, on every layer, is for J1's own nets: the rest pay 6x there and go round
        # its ends (v17a: the west bus and the island's nets crossed under J1 on SIG2 / SIG3, and every via J1's
        # rails and contacts need between its rows was a wall to them; they ripped each other to the limit)
        x0, x1 = min(p[0] for p in j1), max(p[0] for p in j1)
        own = sorted({nets[c] for c, x, y, n in by_ref.get('J1', [])})
        if avoid > 1:
            fans.append(f'AVOID {avoid:g} {x0 - 0.6:.2f} {y0 - 0.6:.2f} {x1 + 0.6:.2f} {y1 + 0.6:.2f} {",".join(own)}')
    region = ' '.join(f'{v:.2f}' for v in plus3_region)
    # (2026-11-30: routed at one priority, the long island nets pushed 31 bundle connections out of the J1 ring; with
    # only the bundle first, the back-side switches' nets and ground vias under J1 found no room)
    # Plane vias first, on the empty board, and never ripped up: each has a few legal spots (on a thermal spoke for a
    # ground pad, inward first), a signal has many paths.  Placed last, they found no room near J1, the iCE40 and the
    # back-side decoupling (runs 2-4, 2026-11-30: 5-35 ground pads without a via).
    # The island's +3V3 tree goes with them: the router ranks copper by net, so a +3V3 track is priority 3 whenever
    # it was laid (run 5: laid at priority 1, it was a wall the island's signals could not rip).  A task walled in by
    # higher-priority copper may rip it at 4x the penalty, up to 6 times (ESC); failed nets keep what fits.
    # The island's +3V3 pads join the PWR layer's pour through locked anchor vias just inside it (B19), one per group
    # of pads, out of the west arrays' rows.  Without them the tree ran to the nearest +3V3 pad east of the arrays: a
    # 0.3 mm priority-3 F.Cu track diagonally between RN13 and RN14 (through their fan-out vias) to J1's south end.
    anchor = []
    if anchors:
        x0 = plus3_region[0] + 0.05
        west = [rn_pos[c][1] for c in rn_pos if rn_ref[c] in west_rn]
        lo, hi = (min(west) - 1.9, max(west) + 2.0) if west else (1e9, -1e9)
        ys = sorted(y for c in planes if nets[c] == '+3V3' for x, y in pads[c] if x < plus3_region[0])
        groups = []
        for y in ys:
            if groups and y - groups[-1][-1] < 4.0:
                groups[-1].append(y)
            else:
                groups.append([y])
        spots = []
        for g in groups:
            y = sum(g) / len(g)
            if lo < y < hi:
                y = lo if y - lo < hi - y else hi
            if all(abs(y - q) > 3.0 for q in spots):
                spots.append(y)
        for y in spots:
            cand = sorted(((x0 + 0.1 * i, y + 0.1 * k) for i in range(7) for k in range(-6, 7)),
                          key=lambda q: (q[0] - x0) ** 2 + (q[1] - y) ** 2)
            anchor.append('ANCHOR +3V3 ' + ' '.join(f'{u:.3f} {v:.3f}' for u, v in cand))
    lines = [SETTINGS.rstrip(), 'ESC 4 6'] + fans + ['PRIO 3', f'PLANE +3V3 80 {region}', 'PLANE GND 2.5'] + anchor + [
             f'NETPART +3V3 0 0 {plus3_region[0]:.2f} 200', 'PRIO 2']
    # FIXFAN groups (B19): those fan-outs laid once, after the plane vias (which keep their spoke spots), and locked:
    # placed with their nets they were ripped up with them, and a net ripped to its limit lost its via spot to the
    # nets crossing there (batch 2: DUT_IO / DUT_CORE 'no fan-out via' in 6 of 6 runs)
    fx = [n for g in fix for n in fixed.get(g, [])]
    if fx:
        lines[-1:-1] = ['FIXFAN ' + ' '.join(fx)]
    # J1's DUT rails first: their fan-out vias go between J1's pad rows, which the bus's vias filled before them
    # (v12-v14: DUT_IO / DUT_CORE / DUT_AUX open in every run)
    dpwr = [c for c in bundle if cls[c] == 'DUT_PWR']
    rest = [c for c in bundle if c not in dpwr]
    if dpwr_prio3:
        lines[lines.index('PRIO 2'):lines.index('PRIO 2')] = [f'NET {nets[c]}' for c in dpwr]
        dpwr = []
    lines += [f'NET {nets[c]}' for c in dpwr + bus + rest + ring_nets]
    lines += ['PRIO 1']
    lines += [f'NET {nets[c]}' for c in signals + power]
    with open(job, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    return len(bus) + len(bundle) + len(ring_nets), len(signals), len(power)


def route(board, job=None, work=None, plus3_x0=58.9, log=print, ring=RING, extra='', ring_local=False, fan_pins=(),
          dpwr_prio3=False, avoid=1.0, j1_mode='both', power_fan=False, fix=(), anchors=False, rn_avoid=1.0,
          order='name'):
    """Route BOARD in place.  Returns {'failed': [...], 'stat': str, 'drc': {...}}."""
    import bridge
    name = os.path.splitext(os.path.basename(board))[0]
    work = work or os.path.join(REPO, 'build', 'boards', name, 'route')
    os.makedirs(work, exist_ok=True)
    rt_in, rt_out = os.path.join(work, 'board.rt'), os.path.join(work, 'routed.rt')
    gate(1, 'export')
    bridge.export(board, rt_in)
    if job is None:
        job = os.path.join(work, 'job.txt')
        log('job: %d J1-ring nets (priority 2), %d signal, %d power nets, then +3V3 and GND plane vias'
            % make_job(rt_in, job, (plus3_x0, 20.6, 151.4, 89.4), ring, ring_local, fan_pins, dpwr_prio3, avoid,
                       j1_mode, power_fan, fix, anchors, rn_avoid, order))
        if extra:                                    # experiments: global settings that override SETTINGS
            with open(job, 'a', encoding='utf-8') as fh:
                fh.write(extra.replace(';', '\n') + '\n')
    compile_router()
    gate(JAVA_HEAP_GB + 1, 'Router.java')
    rlog = os.path.join(work, 'router.log')          # the router's progress, readable while it runs
    ok = run_router(rt_in, job, rt_out, rlog)
    tail = open(rlog, encoding='utf-8').read().strip().splitlines()
    log('\n'.join(tail[-3:]))
    if not ok:
        raise SystemExit('router failed (see %s): %s' % (rlog, '\n'.join(tail[-20:])))
    gate(1, 'import')
    log('imported %d tracks, %d vias' % bridge.import_result(board, rt_out))
    failed = [ln.rstrip() for ln in open(rt_out, encoding='utf-8') if ln.startswith('FAIL')]
    stat = next((ln.rstrip() for ln in open(rt_out, encoding='utf-8') if ln.startswith('STAT')), '')
    for ln in failed + [stat]:
        log(ln)
    gate(2, 'DRC')
    drc = bridge.check(board, os.path.join(work, 'drc.json'))
    log(drc)
    return {'failed': failed, 'stat': stat, 'drc': drc}


def neighbours(rt_in, prev, r):
    """The nets (but the planes) with router copper within r mm of a pin PREV left open."""
    pins = set()
    for ln in open(prev, encoding='utf-8'):
        if ln.startswith('FAIL') and ' plane ' not in ln and '| open: ' in ln:
            pins.update(ln.split('| open: ')[1].split(' |')[0].strip().split(','))
    name, at, cu = {}, [], []
    for ln in open(rt_in, encoding='utf-8'):
        f = ln.split()
        if not f:
            continue
        if f[0] == 'NET':
            name[int(f[1])] = f[2]
        elif f[0] == 'PAD' and f[7] in pins:
            at.append((float(f[5]), float(f[6])))
        elif f[0] == 'TRACK' and f[3] == '0':
            cu.append((int(f[1]), float(f[5]), float(f[6]), float(f[7]), float(f[8])))
        elif f[0] == 'VIA' and f[2] == '0':
            cu.append((int(f[1]), float(f[5]), float(f[6]), float(f[5]), float(f[6])))

    def dist(px, py, ax, ay, bx, by):
        dx, dy = bx - ax, by - ay
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        return ((ax + t * dx - px) ** 2 + (ay + t * dy - py) ** 2) ** 0.5

    near = {name[n] for n, ax, ay, bx, by in cu if n in name
            and any(dist(px, py, ax, ay, bx, by) < r for px, py in at)}
    return near - {'GND', '+3V3'}


def resume(board, prev, work=None, plus3_x0=58.9, log=print, ring=RING, extra='', fan_pins=(), out_name='resumed',
           j1_mode='both', fix=(), rn_avoid=1.0, order='name', neighbors=0.0, redo_nets=()):
    """A second pass over a routed board: the nets that failed in PREV (a router output) are routed again from
    scratch, every other net keeps its copper but may be ripped up for them (fresh rip budgets), the plane vias and
    the +3V3 tree stay.  Same job otherwise.  neighbors=r: the nets with copper within r mm of a pin left open go
    again too, queued after the failed ones of their priority (a finishing step: the failed net first, the crowd round
    it re-routed after it).  redo_nets: more nets to route again, as failed ones (pour_repair: the nets that fence a
    lost piece of GND pour).  Returns as route()."""
    import bridge
    name = os.path.splitext(os.path.basename(board))[0]
    work = work or os.path.join(REPO, 'build', 'boards', name, 'route')
    failed = sorted({ln.split()[1] for ln in open(prev, encoding='utf-8')
                     if ln.startswith('FAIL') and ' plane ' not in ln} | set(redo_nets))
    if not failed:
        return {'failed': [], 'stat': '', 'drc': None}
    rt_in, job, rt_out = (os.path.join(work, f'{out_name}{e}') for e in ('_in.rt', '_job.txt', '.rt'))
    gate(1, 'export')
    bridge.export(board, rt_in)
    make_job(rt_in, job, (plus3_x0, 20.6, 151.4, 89.4), ring, fan_pins=fan_pins, j1_mode=j1_mode, fix=fix,
             rn_avoid=rn_avoid, order=order)
    redo = sorted(set(failed) | (neighbours(rt_in, prev, neighbors) if neighbors > 0 else set()))
    # FIXFAN stays: the router finds each pad's stub and via again and locks them (B19)
    lines = [ln.rstrip('\n') for ln in open(job, encoding='utf-8') if not ln.startswith(('PLANE', 'NETPART', 'ANCHOR'))]
    if neighbors > 0:               # within each run of NET lines (one priority), the failed nets first
        out, run = [], []
        for ln in lines + ['']:
            if ln.startswith('NET '):
                run.append(ln)
                continue
            out += sorted(run, key=lambda s: s.split()[1] not in failed)
            run = []
            out.append(ln)
        lines = out[:-1]
    lines += ['RESUME'] + [f'REDO {n}' for n in redo] + ([extra.replace(';', '\n')] if extra else [])
    with open(job, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    log(f'resume: {len(redo)} nets again ({", ".join(redo)})')
    compile_router()
    gate(JAVA_HEAP_GB + 1, 'Router.java')
    rlog = os.path.join(work, f'{out_name}.log')
    ok = run_router(rt_in, job, rt_out, rlog)
    tail = open(rlog, encoding='utf-8').read().strip().splitlines()
    log('\n'.join(tail[-3:]))
    if not ok:
        raise SystemExit('router failed (see %s): %s' % (rlog, '\n'.join(tail[-20:])))
    gate(1, 'import')
    log('imported %d tracks, %d vias' % bridge.import_result(board, rt_out))
    failed = [ln.rstrip() for ln in open(rt_out, encoding='utf-8') if ln.startswith('FAIL')]
    stat = next((ln.rstrip() for ln in open(rt_out, encoding='utf-8') if ln.startswith('STAT')), '')
    for ln in failed + [stat]:
        log(ln)
    gate(2, 'DRC')
    drc = bridge.check(board, os.path.join(work, f'{out_name}_drc.json'))
    log(drc)
    return {'failed': failed, 'stat': stat, 'drc': drc, 'out': rt_out}


def stitch_round(board, work, k, exclude=(), min_area=1.0, via=0.5):
    """One stitching round (see stitch): (lost pieces, vias placed)."""
    import bridge
    head = f'VIA {via} {SETTINGS.split()[2]}'
    rt_in, job, out = (os.path.join(work, f) for f in (f'stitch{k}.rt', f'stitch{k}_job.txt', f'stitched{k}.rt'))
    gate(2, 'pour analysis')
    n = bridge.stitch_job(board, job, min_area, step=0.1, via=via, exclude=exclude, head=head, most=600)
    if not n:
        return 0, 0
    gate(1, 'export')
    bridge.export(board, rt_in)
    compile_router()
    gate(JAVA_HEAP_GB + 1, 'Router.java')
    if not run_router(rt_in, job, out, os.path.join(work, f'stitch{k}.log')):
        raise SystemExit('stitch router failed, see ' + os.path.join(work, f'stitch{k}.log'))
    gate(1, 'import')
    bridge.import_result(board, out)
    return n, n - sum(1 for ln in open(out, encoding='utf-8') if ln.startswith('FAIL'))


def stitch(board, work=None, exclude=(), log=print, min_area=1.0, via=0.5, rounds=3):
    """After routing (and the GUARD pour): one GND via into every lost piece of F.Cu / B.Cu pour of min_area mm2 or
    more (the kit's pour_check.py finds them; its own stitcher checks F.Cu and B.Cu only, so on six layers it could
    put a via through an inner track).  The router places each at the first candidate legal on every layer.  Rounds
    until one places nothing (a via can leave a piece's remainder lost, or join two), each in a fresh python: after
    import_result's removals, pcbnew's SWIG hands the next LoadBoard back as a bare SwigPyObject.  Stitching vias are
    the board's smallest legal via (0.5 / 0.3: min_via_diameter, min_through_hole_diameter), on a 0.1 mm grid: at
    0.6 mm and 0.25 mm, y2's board kept F.Cu at 92.4 % (29 of 61 pieces stitched; the rest had no spot clear of the
    inner layers' tracks), 93.1 % this way after one round.  Returns (pieces, vias placed) of all rounds."""
    name = os.path.splitext(os.path.basename(board))[0]
    work = work or os.path.join(REPO, 'build', 'boards', name, 'route')
    os.makedirs(work, exist_ok=True)
    total = placed = 0
    for k in range(rounds):
        # the result comes back in a file: pcbnew's SWIG prints its leak warnings to stdout from C, into the middle
        # of a printed line ('swig/python detected a mROUND 41 4')
        res = os.path.join(work, f'stitch{k}.json')
        if os.path.exists(res):
            os.remove(res)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), board, '--stitch-round', str(k), '--work', work,
                            '--exclude', json.dumps([list(e) for e in exclude]), '--min-area', str(min_area),
                            '--via', str(via)], capture_output=True, text=True, errors='replace')
        if not os.path.exists(res):
            raise SystemExit('stitch round %d failed (exit %d): %s' % (k + 1, r.returncode, r.stderr[-3000:]))
        n, ok = json.load(open(res, encoding='utf-8'))
        if not n:
            break
        log(f'stitching round {k + 1}: {n} lost pieces of GND pour, {ok} vias placed')
        total, placed = total + n, placed + ok
        if not ok:
            break
    return total, placed


if __name__ == '__main__':
    a = sys.argv[1:]
    opt = {a[i]: a[i + 1] for i in range(1, len(a) - 1) if a[i].startswith('--')}
    if opt.get('--resume'):
        resume(os.path.abspath(a[0]), opt['--resume'], opt.get('--work'), extra=opt.get('--extra', ''),
               fan_pins=[p for p in opt.get('--fan-pins', '').split(',') if p],
               out_name=opt.get('--name', 'resumed'), j1_mode=opt.get('--j1', 'both'),
               fix=[g for g in opt.get('--fix', '').split(',') if g], rn_avoid=float(opt.get('--rnavoid', 1)),
               order=opt.get('--order', 'name'), neighbors=float(opt.get('--neighbors', 0)))
    elif opt.get('--stitch-round'):
        k = int(opt['--stitch-round'])
        got = stitch_round(os.path.abspath(a[0]), opt['--work'], k, [tuple(e) for e in json.loads(opt.get('--exclude', '[]'))],
                           float(opt.get('--min-area', 1.0)), float(opt.get('--via', 0.5)))
        json.dump(list(got), open(os.path.join(opt['--work'], f'stitch{k}.json'), 'w', encoding='utf-8'))
    elif opt.get('--stitch-only') == '1':
        print(stitch(os.path.abspath(a[0]), opt.get('--work')))
    else:
        route(os.path.abspath(a[0]), opt.get('--job'), opt.get('--work'), float(opt.get('--plus3-x0', 58.9)),
              extra=opt.get('--extra', ''), ring_local=opt.get('--ring-local', '0') == '1',
              fan_pins=[p for p in opt.get('--fan-pins', '').split(',') if p],
              dpwr_prio3=opt.get('--dpwr3', '0') == '1', avoid=float(opt.get('--avoid', 1)),
              j1_mode=opt.get('--j1', 'both'), power_fan=opt.get('--power-fan', '0') == '1',
              fix=[g for g in opt.get('--fix', '').split(',') if g], anchors=opt.get('--anchors', '0') == '1',
              rn_avoid=float(opt.get('--rnavoid', 1)), order=opt.get('--order', 'name'))
