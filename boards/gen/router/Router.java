import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.Comparator;
import java.util.IdentityHashMap;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Board router for the mezz70 charz board (boards/mezz70-ice40-charz-bringup/PLAN.md section 7, B14).
 *
 * <pre>java -Xmx3g -cp build Router BOARD.rt JOB.txt OUT.rt</pre>
 *
 * BOARD.rt comes from bridge.py export (format in its docstring). JOB.txt lists what to route, in order:
 * <pre>
 *   NET name                      route every pad of the net as one tree
 *   PLANE name maxlen [x0 y0 x1 y1]   one via per SMD pad of the net (to its plane), within maxlen mm of track,
 *                                 placed inside the box if given
 *   VIA dia drill | VIACOST mm | LCOST layer mult | RCOST layer mult x0 y0 x1 y1 | EPS e | MAXPOP n
 *   RIPLIMIT n | MAXITER n | HIST mm [max] | RIPPEN mm (both per grid node; a free step is 0.05 x layer cost) | SOFTPOP n | SOFTEPS e (pop limit and heuristic
 *                                weight of a soft search, which only has to find the nets in the way)
 *   STITCH net x y x y ...       one via of the net at the first legal candidate (joins a lost piece of pour)
 *   ANCHOR net x y x y ...       as STITCH, and the via is locked (a fixed point other tasks' copper ends on)
 *   RESUME, REDO net             second pass over a routed board: the NET tasks own their nets' copper and are
 *                                done, except the REDO nets (copper dropped, queued); no PLANE / NETPART lines
 *   FANOUTAT REF:PAD x y ...     a FANOUT pad's via at the first legal candidate (stub out along the pad's long
 *                                axis, then to the via); the nearest-spot search (2 mm) only when none fits
 *   FANOUT maxlen REF:PAD ...    these pads join their net only through a via of their own, at most maxlen mm of
 *                                stub away (laid when the net is routed, before its tree)
 *   FIXFAN REF:PAD ...           a task per pad, run where it stands in the job: the pad's fan-out (FANOUTAT spots,
 *                                else the nearest) laid on the board as it is and locked, never ripped up; the
 *                                net's tree reaches its via as it would the pad; in a RESUME pass the stub and via
 *                                the first pass laid are found again and locked (laid afresh for a REDO net)
 *   ESC mult n                  a task whose soft search finds no way may, up to n times, search again with
 *                                higher-priority copper passable at mult x the rip penalty (and rip it up)
 *   DIR layer hmult vmult        cost of horizontal / vertical steps on a layer (diagonals: the mean)
 *   SEED n                       jitter every step cost by up to 1 % (a different, equally good route)
 *   AVOID mult x0 y0 x1 y1 [net,net,...]   every step and via inside the box costs mult x for every net but the
 *                                listed ones (a part's own nets keep its footprint area, the rest go round)
 *   VRCOST mm x0 y0 x1 y1        a searched via inside the box costs mm more (fixed-spot fan-outs and plane vias
 *                                are not searched, so the box stays theirs)
 *   PRIO n                       priority of the tasks below (default 1): a task never rips up a higher one
 *   PLANE ... REFS A,B           only the pads of footprints A, B, ...
 *   NETPART name x0 y0 x1 y1     join the net's pads inside the box to its copper outside it
 * </pre>
 * OUT.rt holds every unlocked track and via (bridge.py import replaces the board's unlocked ones with them) and
 * FAIL / STAT lines.
 *
 * A* on a 0.05 mm grid over the routable layers; every grid node is checked exactly against the board's rules
 * (class clearances, via-track, PTH-track, hole-hole, NPTH hole, board edge) and the answer cached per (width,
 * clearance). A net's tracks neck down to the class neck width within 0.6 mm of its own pads. A connection that
 * cannot be made is searched again with other nets' unlocked copper passable at a cost; the nets in its way are
 * ripped up and queued again, and the conflict nodes get a history cost.
 */
public final class Router {
    static final double G = 0.05, MARGIN = 0.004, BS = 0.5, INFL = 0.8, SQ2 = Math.sqrt(2), NECK_D = 0.6;
    static final int K_PAD = 0, K_TRK = 1, K_VIA = 2, K_HOLE = 3, K_EDGE = 4, K_SHAPE = 5;
    static final int G_POLY = 0, G_SEG = 1, G_CIRC = 2;
    static final short FREE = 1, HARD = 2, MULTI = 3;

    static final class Shape {
        int kind, geo, net = -1, cls, mask, task = -1, stamp;
        boolean locked, pth, alive = true, writeBack;
        double[] c;                     // polygon x0 y0 x1 y1 ... | segment ax ay bx by | circle cx cy
        double r, hr, hx, hy, x0, y0, x1, y1;
        String name = "";
        double[] spoke;                 // ground pads: half, limit, then 4 spoke directions (ux, uy)
        double scx, scy, nearLimit = -1;
    }

    static final class Prof {
        final double hw, clr;
        final short[][] cache;
        Prof(double hw, double clr, int nr) { this.hw = hw; this.clr = clr; cache = new short[nr][]; }
    }

    static final class VProf {
        final double vr, vhr, clr;
        short[] cache;
        VProf(double vr, double vhr, double clr) { this.vr = vr; this.vhr = vhr; this.clr = clr; }
    }

    static final class Task {
        int net, rips, prio = 1, esc;
        final List<String> missed = new ArrayList<>();      // pins the partial pass could not reach
        boolean plane, done, failed, fix;   // fix: a FIXFAN pad's locked fan-out
        double[] part;                  // NETPART: x0 y0 x1 y1
        Shape pad;
        double maxLen = 1e9;
        double[] region;
        double[] cand;                  // STITCH: candidate via centres x y x y ..., best first
        final List<Shape> shapes = new ArrayList<>();
        String why = "";
    }

    // rules and stack
    double edgeClr = 0.3, viaTrack = 0.18, pthTrack = 0.23, holeHole = 0.3, holeClr = 0.25;
    double viaDia = 0.6, viaDrill = 0.3, viaCost = 1.5, eps = 1.2, hist = 0.3, ripPen = 2.0;
    int maxPop = 2_000_000, softPop = 6_000_000, ripLimit = 12, maxIter = 6000, prio = 1, escLimit = 6;
    double escMul = 4.0, softEps = 2.0, sEps = 1.2, histMax = 1e9;
    long seed;
    String sStart;          // partial pass: start the tree at this pad
    int[] netPrio = new int[1];
    double boxMargin = 8.0;           // mm round a net's pins for the first, bounded, search
    String[] stackName;
    int[] routable;                     // routable index -> stack index
    int R;
    final Map<String, Integer> layerByName = new HashMap<>();
    // classes and nets
    final Map<String, Integer> clsIdx = new HashMap<>();
    double[] clsClr = new double[32], clsW = new double[32], clsNeck = new double[32];
    final Map<Integer, String> netName = new HashMap<>();
    final Map<String, Integer> netCode = new HashMap<>();
    final Map<Integer, Integer> netCls = new HashMap<>();
    final Map<Integer, List<Shape>> netPads = new HashMap<>();
    final Map<String, Shape> padByName = new HashMap<>();
    final Set<Shape> planePads = new java.util.HashSet<>();
    final Map<String, double[]> refCentre = new HashMap<>();   // footprint: pad centroid
    // geometry
    double bx0, by0, bx1, by1, ox, oy;
    int W, H, WH, NBX, NBY;
    boolean[] onBoard;
    final List<Shape> shapes = new ArrayList<>();
    ArrayList<Shape>[] bucket;
    double[] edgePoly;
    // costs
    float[][] lcost;
    float[] histCost;
    float minCost = 1f;
    double[] baseCost;
    float[][] stepMul;
    final List<double[]> regionCosts = new ArrayList<>();
    final List<double[]> viaRegions = new ArrayList<>();   // VRCOST: extra cost of a searched via in a box
    final List<Object[]> avoids = new ArrayList<>();       // AVOID: {mult x0 y0 x1 y1, exempt net codes}
    float[] viaExtra;
    // profiles
    final List<Prof> profs = new ArrayList<>();
    final List<VProf> vprofs = new ArrayList<>();
    // tasks
    final List<Task> tasks = new ArrayList<>();
    final Set<Integer> jobNets = new LinkedHashSet<>();
    final List<String> log = new ArrayList<>();

    // ------------------------------------------------------------------ loading
    @SuppressWarnings("unchecked")
    void load(Path p) throws IOException {
        List<String[]> pads = new ArrayList<>();
        List<String> lines = Files.readAllLines(p, StandardCharsets.UTF_8);
        List<String> layers = new ArrayList<>();
        List<Integer> rout = new ArrayList<>();
        for (String line : lines) {
            String[] f = line.trim().split("\\s+");
            switch (f[0]) {
                case "BOARD" -> { bx0 = d(f[1]); by0 = d(f[2]); bx1 = d(f[3]); by1 = d(f[4]); }
                case "LAYER" -> { layers.add(f[2]); if (f[3].equals("1")) rout.add(Integer.parseInt(f[1])); }
                case "RULE" -> {
                    double v = d(f[2]);
                    switch (f[1]) {
                        case "edge" -> edgeClr = v;
                        case "via_track" -> viaTrack = v;
                        case "pth_track" -> pthTrack = v;
                        case "hole_hole" -> holeHole = v;
                        case "hole_clear" -> holeClr = v;
                        default -> { }
                    }
                }
                case "CLASS" -> {
                    int i = clsIdx.computeIfAbsent(f[1], k -> clsIdx.size());
                    clsClr[i] = d(f[2]); clsW[i] = d(f[3]); clsNeck[i] = d(f[4]);
                }
                case "NET" -> {
                    int code = Integer.parseInt(f[1]);
                    netName.put(code, f[2]); netCode.put(f[2], code);
                    netCls.put(code, clsIdx.getOrDefault(f.length > 3 ? f[3] : "Default", clsIdx.get("Default")));
                }
                case "EDGE" -> {
                    if (edgePoly == null) edgePoly = parsePts(f, 1);
                }
                default -> pads.add(f);
            }
        }
        stackName = layers.toArray(new String[0]);
        for (int i = 0; i < stackName.length; i++) layerByName.put(stackName[i], i);
        R = rout.size();
        routable = rout.stream().mapToInt(Integer::intValue).toArray();
        ox = Math.floor(bx0 / G) * G; oy = Math.floor(by0 / G) * G;
        W = (int) Math.ceil((bx1 - ox) / G) + 1; H = (int) Math.ceil((by1 - oy) / G) + 1; WH = W * H;
        NBX = (int) Math.ceil((bx1 - ox) / BS) + 1; NBY = (int) Math.ceil((by1 - oy) / BS) + 1;
        bucket = new ArrayList[R * NBX * NBY];
        int all = (1 << stackName.length) - 1;
        int dflt = clsIdx.get("Default");
        // board edge: outline segments, and the on-board mask
        for (int i = 0; i < edgePoly.length; i += 2) {
            int j = (i + 2) % edgePoly.length;
            Shape s = seg(K_EDGE, -1, all, edgePoly[i], edgePoly[i + 1], edgePoly[j], edgePoly[j + 1], 0);
            s.locked = true; s.cls = dflt; insert(s);
        }
        onBoard = new boolean[WH];
        for (int n = 0; n < WH; n++) onBoard[n] = inPoly(edgePoly, nx(n), ny(n));
        for (String[] f : pads) {
            switch (f[0]) {
                case "PAD" -> {
                    int net = Integer.parseInt(f[1]), mask = Integer.parseInt(f[2]);
                    String kind = f[3];
                    double hole = d(f[4]), cx = d(f[5]), cy = d(f[6]);
                    String name = f[7];
                    double[] poly = parsePts(f, 8);
                    if (kind.equals("N")) {
                        Shape s = circ(K_HOLE, -1, all, cx, cy, hole / 2);
                        s.hr = hole / 2; s.hx = cx; s.hy = cy; s.locked = true; s.cls = dflt; s.name = name;
                        insert(s);
                        if (poly.length < 6) continue;
                    }
                    if (poly.length < 6 || mask == 0) continue;
                    Shape s = poly(K_PAD, net, mask, poly);
                    s.pth = kind.equals("P"); s.locked = true; s.name = name;
                    s.cls = net > 0 ? netCls.get(net) : dflt;
                    if (s.pth) { s.hr = hole / 2; s.hx = cx; s.hy = cy; }
                    s.hx = cx; s.hy = cy;
                    insert(s);
                    padByName.put(name, s);
                    if (net > 0) netPads.computeIfAbsent(net, k -> new ArrayList<>()).add(s);
                }
                case "SPOKE" -> {
                    Shape s = padByName.get(f[1]);
                    if (s == null) continue;
                    s.scx = d(f[2]); s.scy = d(f[3]);
                    s.spoke = new double[10];
                    for (int i = 0; i < 10; i++) s.spoke[i] = d(f[4 + i]);
                }
                case "NEAR" -> {
                    Shape s = padByName.get(f[1]);
                    if (s != null) { s.nearLimit = d(f[2]); s.scx = s.hx; s.scy = s.hy; }
                }
                case "SHAPE" -> {
                    Shape s = poly(K_SHAPE, Integer.parseInt(f[1]), Integer.parseInt(f[2]), parsePts(f, 3));
                    s.locked = true; s.cls = dflt; insert(s);
                }
                case "TRACK" -> {
                    int net = Integer.parseInt(f[1]);
                    Shape s = seg(K_TRK, net, 1 << Integer.parseInt(f[2]), d(f[5]), d(f[6]), d(f[7]), d(f[8]),
                            d(f[4]) / 2);
                    s.locked = true; s.writeBack = f[3].equals("0"); s.cls = net > 0 ? netCls.get(net) : dflt;
                    insert(s);
                }
                case "VIA" -> {
                    int net = Integer.parseInt(f[1]);
                    Shape s = circ(K_VIA, net, all, d(f[5]), d(f[6]), d(f[3]) / 2);
                    s.hr = d(f[4]) / 2; s.hx = s.c[0]; s.hy = s.c[1];
                    s.locked = true; s.writeBack = f[2].equals("0"); s.cls = net > 0 ? netCls.get(net) : dflt;
                    insert(s);
                }
                default -> { }
            }
        }
    }

    void centres() {
        Map<String, double[]> acc = new HashMap<>();
        for (Shape s : padByName.values()) {
            double[] a = acc.computeIfAbsent(s.name.substring(0, s.name.indexOf(':')), k -> new double[3]);
            a[0] += s.hx; a[1] += s.hy; a[2]++;
        }
        acc.forEach((k, a) -> refCentre.put(k, new double[]{a[0] / a[2], a[1] / a[2]}));
    }

    void job(Path p) throws IOException {
        centres();
        baseCost = new double[R];
        Arrays.fill(baseCost, 1.0);
        stepMul = new float[R][8];
        for (float[] m : stepMul) Arrays.fill(m, 1f);
        for (String line : Files.readAllLines(p, StandardCharsets.UTF_8)) {
            String[] f = line.trim().split("\\s+");
            if (f[0].isEmpty() || f[0].startsWith("#")) continue;
            switch (f[0]) {
                case "VIA" -> { viaDia = d(f[1]); viaDrill = d(f[2]); }
                case "VIACOST" -> viaCost = d(f[1]);
                case "EPS" -> eps = d(f[1]);
                case "SOFTEPS" -> softEps = d(f[1]);
                case "MAXPOP" -> maxPop = Integer.parseInt(f[1]);
                case "SOFTPOP" -> softPop = Integer.parseInt(f[1]);
                case "RIPLIMIT" -> ripLimit = Integer.parseInt(f[1]);
                case "MAXITER" -> maxIter = Integer.parseInt(f[1]);
                case "HIST" -> { hist = d(f[1]); if (f.length > 2) histMax = d(f[2]); }
                case "RIPPEN" -> ripPen = d(f[1]);
                case "BOX" -> boxMargin = d(f[1]);
                case "ESC" -> { escMul = d(f[1]); escLimit = Integer.parseInt(f[2]); }
                case "STITCH", "ANCHOR" -> {
                    Integer code = netCode.get(f[1]);
                    if (code == null) { log.add("NOTE unknown net " + f[1]); continue; }
                    Task t = new Task(); t.net = code; t.prio = prio; t.fix = f[0].equals("ANCHOR");
                    t.cand = new double[f.length - 2];
                    for (int k = 2; k < f.length; k++) t.cand[k - 2] = d(f[k]);
                    tasks.add(t);           // not a job net: the net keeps its copper
                }
                case "SEED" -> seed = Long.parseLong(f[1]);
                case "RESUME" -> resume = true;
                case "REDO" -> {
                    Integer code = netCode.get(f[1]);
                    if (code == null) log.add("NOTE unknown net " + f[1]);
                    else redo.add(code);
                }
                case "FANOUTAT" -> {
                    Shape pad = padByName.get(f[1]);
                    if (pad == null) { log.add("NOTE unknown fan-out pad " + f[1]); continue; }
                    double[] c = new double[f.length - 2];
                    for (int k = 2; k < f.length; k++) c[k - 2] = d(f[k]);
                    fanAt.put(pad, c);
                    fanMax.putIfAbsent(pad, 2.0);
                }
                case "FIXFAN" -> {
                    for (int k = 1; k < f.length; k++) {
                        Shape pad = padByName.get(f[k]);
                        if (pad == null || pad.net <= 0) { log.add("NOTE unknown fan-out pad " + f[k]); continue; }
                        Task t = new Task(); t.net = pad.net; t.fix = true; t.pad = pad; t.prio = prio;
                        fanMax.putIfAbsent(pad, 2.0);
                        tasks.add(t);       // not a job net: the net's copper stays until its NET task runs
                    }
                }
                case "FANOUT" -> {
                    for (int k = 2; k < f.length; k++) {
                        Shape pad = padByName.get(f[k]);
                        if (pad == null) log.add("NOTE unknown fan-out pad " + f[k]);
                        else fanMax.put(pad, d(f[1]));
                    }
                }
                case "PRIO" -> prio = Integer.parseInt(f[1]);
                case "LCOST" -> baseCost[rIdx(f[1])] = d(f[2]);
                case "DIR" -> {
                    float hm = (float) d(f[2]), vm = (float) d(f[3]);
                    for (int k = 0; k < 8; k++)
                        stepMul[rIdx(f[1])][k] = DY[k] == 0 ? hm : DX[k] == 0 ? vm : (hm + vm) / 2;
                }
                case "RCOST" -> regionCosts.add(new double[]{rIdx(f[1]), d(f[2]), d(f[3]), d(f[4]), d(f[5]), d(f[6])});
                case "VRCOST" -> viaRegions.add(new double[]{d(f[1]), d(f[2]), d(f[3]), d(f[4]), d(f[5])});
                case "AVOID" -> {
                    Set<Integer> ex = new java.util.HashSet<>();
                    if (f.length > 6) for (String nm : f[6].split(",")) { Integer c = netCode.get(nm); if (c != null) ex.add(c); }
                    avoids.add(new Object[]{new double[]{d(f[1]), d(f[2]), d(f[3]), d(f[4]), d(f[5])}, ex});
                }
                case "NET" -> {
                    Integer code = netCode.get(f[1]);
                    if (code == null) { log.add("NOTE unknown net " + f[1]); continue; }
                    Task t = new Task(); t.net = code; t.prio = prio; tasks.add(t); jobNets.add(code);
                }
                case "NETPART" -> {
                    Integer code = netCode.get(f[1]);
                    if (code == null) { log.add("NOTE unknown net " + f[1]); continue; }
                    Task t = new Task(); t.net = code; t.prio = prio;
                    t.part = new double[]{d(f[2]), d(f[3]), d(f[4]), d(f[5])};
                    tasks.add(t); jobNets.add(code);
                }
                case "PLANE" -> {
                    Integer code = netCode.get(f[1]);
                    if (code == null) { log.add("NOTE unknown net " + f[1]); continue; }
                    jobNets.add(code);
                    int ri = Arrays.asList(f).indexOf("REFS");
                    int nf = ri < 0 ? f.length : ri;
                    double[] region = nf >= 7 ? new double[]{d(f[3]), d(f[4]), d(f[5]), d(f[6])} : null;
                    String[] refs = ri < 0 ? null : f[ri + 1].split(",");
                    List<Task> made = new ArrayList<>();
                    for (Shape pad : netPads.getOrDefault(code, List.of())) {
                        if (pad.pth || planePads.contains(pad)) continue;
                        String ref = pad.name.substring(0, pad.name.indexOf(':'));
                        if (refs != null && Arrays.stream(refs).noneMatch(ref::equals)) continue;
                        if (region != null && (pad.hx < region[0] || pad.hx > region[2] || pad.hy < region[1]
                                || pad.hy > region[3])) continue;
                        planePads.add(pad);
                        Task t = new Task(); t.net = code; t.plane = true; t.pad = pad; t.maxLen = d(f[2]);
                        t.region = region; t.prio = prio; made.add(t);
                    }
                    // the most constrained pad first: fewest via spots free of the board's fixed copper (pads), then by
                    // name.  In pad (file) order a neighbour with many spots could take a fine-pitch pin's only one
                    // (canonical order, 2026-12-01: C35:2 under the FT2232H took U2:51's inward spot, its outward
                    // one is under C35; every first pass left U2:51 without a ground via)
                    Map<Task, Integer> free = new IdentityHashMap<>();
                    for (Task t : made) {
                        double clr = clsClr[netCls.get(t.net)];
                        int n = 0;
                        for (double[] sp : spots(t.pad, t.region))
                            if (viaCheckAt(sp[0], sp[1], t.net, clr, new LinkedHashSet<>()) == 0) n++;
                        free.put(t, n);
                    }
                    made.sort(Comparator.comparingInt((Task t) -> free.get(t)).thenComparing(t -> t.pad.name));
                    tasks.addAll(made);
                }
                default -> log.add("NOTE unknown job line " + line);
            }
        }
        int maxNet = netName.keySet().stream().max(Integer::compare).orElse(0);
        netPrio = new int[maxNet + 1];
        for (Task t : tasks) if (!t.fix) netPrio[t.net] = Math.max(netPrio[t.net], t.prio);   // fixed copper is locked
        if (resume) {
            // a second pass over a routed board: each net task owns its net's unlocked copper (rippable again) and
            // is done, except the REDO nets, whose copper goes and which are queued; copper of nets without a task
            // (plane vias, the +3V3 tree) stays fixed
            Map<Integer, Task> own = new HashMap<>();
            for (Task t : tasks) if (!t.plane && !t.fix && t.part == null && t.cand == null) own.putIfAbsent(t.net, t);
            for (Shape s : new ArrayList<>(shapes)) {
                if (!s.writeBack || !own.containsKey(s.net)) continue;
                if (redo.contains(s.net)) { remove(s); continue; }
                Task t = own.get(s.net);
                s.locked = false; s.task = taskId(t); t.shapes.add(s);
            }
            for (Task t : own.values()) t.done = !redo.contains(t.net);
            int found = 0, lost = 0;
            for (Task ft : tasks) {
                if (!ft.fix || ft.cand != null || redo.contains(ft.net)) continue;
                List<Shape> chain = stubOf(ft.pad);
                if (chain == null) { lost++; continue; }    // queued: laid afresh before anything else
                found++;
                Task owner = own.get(ft.net);
                for (Shape sh : chain) {
                    if (owner != null) owner.shapes.remove(sh);
                    sh.locked = true; sh.task = taskId(ft); ft.shapes.add(sh);
                }
                Shape v = chain.get(chain.size() - 1);
                int pr = 0;
                while (pr < R && (ft.pad.mask >> routable[pr] & 1) == 0) pr++;
                fixedFan.put(ft.pad, viaStates(gy(v.c[1]) * W + gx(v.c[0]), pr));
                fixTask.put(ft.pad, ft);
                ft.done = true;
            }
            log.add("NOTE resume: " + found + " fixed fan-outs found again, " + lost + " not found (laid afresh)");
            return;
        }
        // the job's nets are routed again: drop their unlocked copper
        for (Shape s : new ArrayList<>(shapes))
            if (s.writeBack && jobNets.contains(s.net)) remove(s);
    }

    boolean resume;

    /** A fan-out stub of a routed board: the net's tracks on the pad's layer from the pad to the first via, or null. */
    List<Shape> stubOf(Shape pad) {
        int st = -1;
        for (int r = 0; r < R && st < 0; r++) if ((pad.mask >> routable[r] & 1) != 0) st = routable[r];
        if (st < 0) return null;
        final double tol = 2e-3;
        List<Shape> chain = new ArrayList<>();
        Shape cur = null;
        double x = 0, y = 0;
        for (Shape sh : shapes) {
            if (!sh.alive || sh.kind != K_TRK || sh.net != pad.net || (sh.mask >> st & 1) == 0) continue;
            for (int e = 0; e < 2 && cur == null; e++) {
                double ex = sh.c[2 * e], ey = sh.c[2 * e + 1];
                if (ex >= pad.x0 - tol && ex <= pad.x1 + tol && ey >= pad.y0 - tol && ey <= pad.y1 + tol) {
                    cur = sh; x = sh.c[2 - 2 * e]; y = sh.c[3 - 2 * e];
                }
            }
            if (cur != null) break;
        }
        while (cur != null && chain.size() < 12) {
            chain.add(cur);
            for (Shape sh : shapes)
                if (sh.alive && sh.kind == K_VIA && sh.net == pad.net && Math.hypot(sh.c[0] - x, sh.c[1] - y) < tol) {
                    chain.add(sh);
                    return chain;
                }
            Shape nxt = null;
            for (Shape sh : shapes) {
                if (!sh.alive || sh.kind != K_TRK || sh.net != pad.net || (sh.mask >> st & 1) == 0 || chain.contains(sh))
                    continue;
                if (Math.hypot(sh.c[0] - x, sh.c[1] - y) < tol) { nxt = sh; x = sh.c[2]; y = sh.c[3]; break; }
                if (Math.hypot(sh.c[2] - x, sh.c[3] - y) < tol) { nxt = sh; x = sh.c[0]; y = sh.c[1]; break; }
            }
            cur = nxt;
        }
        return null;
    }
    final Set<Integer> redo = new java.util.HashSet<>();

    int rIdx(String layer) {
        int st = layerByName.get(layer);
        for (int r = 0; r < R; r++) if (routable[r] == st) return r;
        throw new IllegalArgumentException("layer not routable: " + layer);
    }

    void setupCosts() {
        lcost = new float[R][WH];
        for (int r = 0; r < R; r++) Arrays.fill(lcost[r], (float) baseCost[r]);
        for (double[] rc : regionCosts) {
            int r = (int) rc[0];
            int x0 = gx(rc[2]), y0 = gy(rc[3]), x1 = gx(rc[4]), y1 = gy(rc[5]);
            for (int y = Math.max(0, y0); y <= Math.min(H - 1, y1); y++)
                for (int x = Math.max(0, x0); x <= Math.min(W - 1, x1); x++) lcost[r][y * W + x] *= (float) rc[1];
        }
        if (seed != 0) {
            // a seed jitters every step cost by up to 1 %: same job, a different but equally good route; the
            // outcome of a congested job is sensitive to small changes, so the best of several seeds is kept
            java.util.SplittableRandom rnd = new java.util.SplittableRandom(seed);
            for (int r = 0; r < R; r++)
                for (int k = 0; k < WH; k++) lcost[r][k] *= (float) (1.0 + 0.01 * rnd.nextDouble());
        }
        viaExtra = new float[WH];
        for (double[] vr : viaRegions) {
            int x0 = gx(vr[1]), y0 = gy(vr[2]), x1 = gx(vr[3]), y1 = gy(vr[4]);
            for (int y = Math.max(0, y0); y <= Math.min(H - 1, y1); y++)
                for (int x = Math.max(0, x0); x <= Math.min(W - 1, x1); x++) viaExtra[y * W + x] += (float) vr[0];
        }
        minCost = Float.MAX_VALUE;
        for (int r = 0; r < R; r++) {
            float sm = Float.MAX_VALUE;
            for (float v : stepMul[r]) sm = Math.min(sm, v);
            for (float v : lcost[r]) minCost = Math.min(minCost, v * sm);
        }
        histCost = new float[R * WH];
        g = new float[R * WH]; par = new int[R * WH]; seen = new int[R * WH]; closed = new int[R * WH];
        glen = new float[R * WH];
        tgt = new int[R * WH]; nk = new byte[R * WH];
    }

    // ------------------------------------------------------------------ shapes and the spatial index
    static double d(String s) { return Double.parseDouble(s); }

    static double[] parsePts(String[] f, int at) {
        int n = Integer.parseInt(f[at]);
        double[] c = new double[2 * n];
        for (int i = 0; i < 2 * n; i++) c[i] = Double.parseDouble(f[at + 1 + i]);
        return c;
    }

    Shape poly(int kind, int net, int mask, double[] c) {
        Shape s = new Shape(); s.kind = kind; s.geo = G_POLY; s.net = net; s.mask = mask; s.c = c;
        s.x0 = s.y0 = Double.MAX_VALUE; s.x1 = s.y1 = -Double.MAX_VALUE;
        for (int i = 0; i < c.length; i += 2) {
            s.x0 = Math.min(s.x0, c[i]); s.x1 = Math.max(s.x1, c[i]);
            s.y0 = Math.min(s.y0, c[i + 1]); s.y1 = Math.max(s.y1, c[i + 1]);
        }
        return s;
    }

    Shape seg(int kind, int net, int mask, double ax, double ay, double bx, double by, double r) {
        Shape s = new Shape(); s.kind = kind; s.geo = G_SEG; s.net = net; s.mask = mask; s.r = r;
        s.c = new double[]{ax, ay, bx, by};
        s.x0 = Math.min(ax, bx) - r; s.x1 = Math.max(ax, bx) + r; s.y0 = Math.min(ay, by) - r; s.y1 = Math.max(ay, by) + r;
        return s;
    }

    Shape circ(int kind, int net, int mask, double cx, double cy, double r) {
        Shape s = new Shape(); s.kind = kind; s.geo = G_CIRC; s.net = net; s.mask = mask; s.r = r;
        s.c = new double[]{cx, cy};
        s.x0 = cx - r; s.x1 = cx + r; s.y0 = cy - r; s.y1 = cy + r;
        return s;
    }

    int bxi(double x) { return Math.max(0, Math.min(NBX - 1, (int) ((x - ox) / BS))); }
    int byi(double y) { return Math.max(0, Math.min(NBY - 1, (int) ((y - oy) / BS))); }
    int gx(double x) { return (int) Math.round((x - ox) / G); }
    int gy(double y) { return (int) Math.round((y - oy) / G); }
    double nx(int node) { return ox + (node % W) * G; }
    double ny(int node) { return oy + (node / W) * G; }

    void insert(Shape s) {
        s.alive = true;
        shapes.add(s);
        index(s, true);
    }

    void remove(Shape s) {
        s.alive = false;
        index(s, false);
    }

    void index(Shape s, boolean add) {
        int bxa = bxi(s.x0 - INFL), bxb = bxi(s.x1 + INFL), bya = byi(s.y0 - INFL), byb = byi(s.y1 + INFL);
        boolean any = false;
        for (int r = 0; r < R; r++) {
            if ((s.mask >> routable[r] & 1) == 0) continue;
            any = true;
            for (int y = bya; y <= byb; y++)
                for (int x = bxa; x <= bxb; x++) {
                    int k = (r * NBY + y) * NBX + x;
                    if (add) {
                        if (bucket[k] == null) bucket[k] = new ArrayList<>(8);
                        bucket[k].add(s);
                    } else if (bucket[k] != null) bucket[k].remove(s);
                }
        }
        if (any) invalidate(s);
    }

    void invalidate(Shape s) {
        int x0 = Math.max(0, gx(s.x0 - INFL) - 1), x1 = Math.min(W - 1, gx(s.x1 + INFL) + 1);
        int y0 = Math.max(0, gy(s.y0 - INFL) - 1), y1 = Math.min(H - 1, gy(s.y1 + INFL) + 1);
        for (Prof p : profs)
            for (int r = 0; r < R; r++) {
                short[] c = p.cache[r];
                if (c == null || (s.mask >> routable[r] & 1) == 0) continue;
                for (int y = y0; y <= y1; y++) Arrays.fill(c, y * W + x0, y * W + x1 + 1, (short) 0);
            }
        for (VProf p : vprofs) {
            if (p.cache == null) continue;
            for (int y = y0; y <= y1; y++) Arrays.fill(p.cache, y * W + x0, y * W + x1 + 1, (short) 0);
        }
    }

    // ------------------------------------------------------------------ geometry
    static double segPt(double ax, double ay, double bx, double by, double px, double py) {
        double dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy;
        double t = l2 > 0 ? ((px - ax) * dx + (py - ay) * dy) / l2 : 0;
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        double qx = ax + t * dx - px, qy = ay + t * dy - py;
        return Math.sqrt(qx * qx + qy * qy);
    }

    static double cross(double ax, double ay, double bx, double by, double cx, double cy) {
        return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
    }

    static boolean segsCross(double ax, double ay, double bx, double by, double cx, double cy, double dx, double dy) {
        double d1 = cross(cx, cy, dx, dy, ax, ay), d2 = cross(cx, cy, dx, dy, bx, by);
        double d3 = cross(ax, ay, bx, by, cx, cy), d4 = cross(ax, ay, bx, by, dx, dy);
        return ((d1 > 0) != (d2 > 0)) && ((d3 > 0) != (d4 > 0)) && d1 != 0 && d2 != 0 && d3 != 0 && d4 != 0;
    }

    static double segSeg(double ax, double ay, double bx, double by, double cx, double cy, double dx, double dy) {
        if (segsCross(ax, ay, bx, by, cx, cy, dx, dy)) return 0;
        return Math.min(Math.min(segPt(ax, ay, bx, by, cx, cy), segPt(ax, ay, bx, by, dx, dy)),
                Math.min(segPt(cx, cy, dx, dy, ax, ay), segPt(cx, cy, dx, dy, bx, by)));
    }

    static boolean inPoly(double[] c, double px, double py) {
        boolean in = false;
        int n = c.length / 2;
        for (int i = 0, j = n - 1; i < n; j = i++) {
            double xi = c[2 * i], yi = c[2 * i + 1], xj = c[2 * j], yj = c[2 * j + 1];
            if ((yi > py) != (yj > py) && px < (xj - xi) * (py - yi) / (yj - yi) + xi) in = !in;
        }
        return in;
    }

    /** Distance from a point to a shape's copper (0 inside). */
    static double dPoint(Shape s, double px, double py) {
        double[] c = s.c;
        switch (s.geo) {
            case G_POLY: {
                if (inPoly(c, px, py)) return 0;
                double m = Double.MAX_VALUE;
                int n = c.length / 2;
                for (int i = 0, j = n - 1; i < n; j = i++)
                    m = Math.min(m, segPt(c[2 * j], c[2 * j + 1], c[2 * i], c[2 * i + 1], px, py));
                return m;
            }
            case G_SEG: return Math.max(0, segPt(c[0], c[1], c[2], c[3], px, py) - s.r);
            default: return Math.max(0, Math.hypot(px - c[0], py - c[1]) - s.r);
        }
    }

    /** Distance from a segment to a shape's copper. */
    static double dSeg(Shape s, double ax, double ay, double bx, double by) {
        double[] c = s.c;
        switch (s.geo) {
            case G_POLY: {
                if (inPoly(c, ax, ay) || inPoly(c, bx, by)) return 0;
                double m = Double.MAX_VALUE;
                int n = c.length / 2;
                for (int i = 0, j = n - 1; i < n; j = i++)
                    m = Math.min(m, segSeg(ax, ay, bx, by, c[2 * j], c[2 * j + 1], c[2 * i], c[2 * i + 1]));
                return m;
            }
            case G_SEG: return Math.max(0, segSeg(ax, ay, bx, by, c[0], c[1], c[2], c[3]) - s.r);
            default: return Math.max(0, segPt(ax, ay, bx, by, c[0], c[1]) - s.r);
        }
    }

    // ------------------------------------------------------------------ rules
    double need(boolean via, double selfClr, Shape s) {
        if (s.kind == K_EDGE) return edgeClr;
        if (s.kind == K_HOLE) return holeClr;
        double c = Math.max(selfClr, clsClr[s.cls]);
        if (!via) {
            if (s.kind == K_VIA) c = Math.max(c, viaTrack);
            else if (s.kind == K_PAD && s.pth) c = Math.max(c, pthTrack);
        } else if (s.kind == K_TRK) c = Math.max(c, viaTrack);
        return c;
    }

    Prof prof(double w, double clr) {
        for (Prof p : profs) if (p.hw == w / 2 && p.clr == clr) return p;
        Prof p = new Prof(w / 2, clr, R);
        profs.add(p);
        return p;
    }

    VProf vprof(double clr) {
        for (VProf p : vprofs) if (p.clr == clr) return p;
        VProf p = new VProf(viaDia / 2, viaDrill / 2, clr);
        vprofs.add(p);
        return p;
    }

    /** A node's state from the copper in reach: lk the net of locked copper (pads), lk2 locked copper of two nets, u
     *  the net of unlocked copper, um unlocked copper of two nets.  Encoded 4 + 4 net + code: code 0 one net's unlocked
     *  copper, 1 one net's locked copper, 2 one net's locked copper and other nets' unlocked copper (free to rip for
     *  the locked net: a pad's own entrance with someone else's track beside it; until 2026-11-30 this was HARD, so a
     *  pad whose entrance another net's copper touched could never be reached, ripping or not). */
    static short encode(int lk, boolean lk2, int u, boolean um) {
        if (lk2) return HARD;
        if (lk >= 0) return (short) (4 + 4 * lk + (u >= 0 && (u != lk || um) ? 2 : 1));
        if (u < 0) return FREE;
        return um ? MULTI : (short) (4 + 4 * u);
    }

    /** 0 free for net n, 1 blocked only by other nets' unlocked copper, 2 blocked. */
    static int classify(short v, int n) {
        if (v == FREE) return 0;
        if (v == HARD) return 2;
        if (v == MULTI) return 1;
        int m = (v - 4) >> 2, code = (v - 4) & 3;
        if (code == 0) return m == n ? 0 : 1;
        if (code == 1) return m == n ? 0 : 2;
        return m == n ? 1 : 2;
    }

    short trackState(Prof p, int r, int node) {
        short[] c = p.cache[r];
        if (c == null) c = p.cache[r] = new short[WH];
        short v = c[node];
        if (v == 0) c[node] = v = computeTrack(p, r, node);
        return v;
    }

    short computeTrack(Prof p, int r, int node) {
        if (!onBoard[node]) return HARD;
        double px = nx(node), py = ny(node);
        ArrayList<Shape> L = bucket[(r * NBY + byi(py)) * NBX + bxi(px)];
        if (L == null) return FREE;
        int lk = -1, u = -1;
        boolean lk2 = false, um = false;
        for (int i = 0, n = L.size(); i < n; i++) {
            Shape s = L.get(i);
            double nd = need(false, p.clr, s) + p.hw + MARGIN;
            if (px < s.x0 - nd || px > s.x1 + nd || py < s.y0 - nd || py > s.y1 + nd) continue;
            if (dPoint(s, px, py) >= nd) continue;
            if (s.net < 0) return HARD;
            if (s.locked) { if (lk < 0) lk = s.net; else if (s.net != lk) lk2 = true; }
            else { if (u < 0) u = s.net; else if (s.net != u) um = true; }
        }
        return encode(lk, lk2, u, um);
    }

    short viaState(VProf p, int node) {
        if (p.cache == null) p.cache = new short[WH];
        short v = p.cache[node];
        if (v == 0) p.cache[node] = v = computeVia(p, node);
        return v;
    }

    short computeVia(VProf p, int node) {
        if (!onBoard[node]) return HARD;
        double px = nx(node), py = ny(node);
        int lk = -1, u = -1;
        boolean lk2 = false, um = false;
        for (int r = 0; r < R; r++) {
            ArrayList<Shape> L = bucket[(r * NBY + byi(py)) * NBX + bxi(px)];
            if (L == null) continue;
            for (int i = 0, n = L.size(); i < n; i++) {
                Shape s = L.get(i);
                double nd = need(true, p.clr, s) + p.vr + MARGIN;
                boolean hit = !(px < s.x0 - nd || px > s.x1 + nd || py < s.y0 - nd || py > s.y1 + nd)
                        && dPoint(s, px, py) < nd;
                if (!hit && s.hr > 0) hit = Math.hypot(px - s.hx, py - s.hy) - s.hr - p.vhr < holeHole + MARGIN;
                if (!hit) continue;
                if (s.net < 0) return HARD;
                if (s.locked) { if (lk < 0) lk = s.net; else if (s.net != lk) lk2 = true; }
                else { if (u < 0) u = s.net; else if (s.net != u) um = true; }
            }
        }
        return encode(lk, lk2, u, um);
    }

    /** A via of net n here keeps hole-hole from n's own holes and stays out of n's own SMD pads. */
    boolean viaOwnOk(VProf p, int node, int n) {
        double px = nx(node), py = ny(node);
        for (int r = 0; r < R; r++) {
            ArrayList<Shape> L = bucket[(r * NBY + byi(py)) * NBX + bxi(px)];
            if (L == null) continue;
            for (Shape s : L) {
                if (s.net != n) continue;
                if (s.hr > 0 && Math.hypot(px - s.hx, py - s.hy) - s.hr - p.vhr < holeHole + MARGIN) return false;
                if (s.kind == K_PAD && !s.pth && dPoint(s, px, py) < p.vr + 0.05) return false;
            }
        }
        return true;
    }

    int segStamp;

    boolean segClear(int r, double ax, double ay, double bx, double by, double hw, double clr, int net) {
        int xa = bxi(Math.min(ax, bx)), xb = bxi(Math.max(ax, bx)), ya = byi(Math.min(ay, by)), yb = byi(Math.max(ay, by));
        segStamp++;
        double lx = Math.min(ax, bx), hx = Math.max(ax, bx), ly = Math.min(ay, by), hy = Math.max(ay, by);
        for (int y = ya; y <= yb; y++)
            for (int x = xa; x <= xb; x++) {
                ArrayList<Shape> L = bucket[(r * NBY + y) * NBX + x];
                if (L == null) continue;
                for (Shape s : L) {
                    if (s.stamp == segStamp) continue;
                    s.stamp = segStamp;
                    if (s.net == net && net > 0) continue;
                    double nd = need(false, clr, s) + hw + MARGIN / 2;
                    if (hx < s.x0 - nd || lx > s.x1 + nd || hy < s.y0 - nd || ly > s.y1 + nd) continue;
                    if (dSeg(s, ax, ay, bx, by) < nd) return false;
                }
            }
        return true;
    }

    // ------------------------------------------------------------------ search
    float[] g;
    float[] glen;           // plane-mode searches: track length so far (their limit is a length, not a cost)
    int[] par, seen, closed, tgt;
    byte[] nk;
    int stamp;
    long[] heap = new long[1 << 16];
    int hn;
    // per search
    int sNet;
    Prof sFull, sNeck;
    VProf sVia;
    boolean sSoft, sPlane;
    double[] sNeckBox = new double[0];
    double[] sRegion;
    double sMaxLen;
    int tX0, tY0, tX1, tY1;
    int bxa, bya, bxb = Integer.MAX_VALUE, byb = Integer.MAX_VALUE;   // search window, grid nodes
    boolean lastNeck;

    void push(float f, int s) {
        if (hn == heap.length) heap = Arrays.copyOf(heap, hn * 2);
        long key = ((long) Float.floatToRawIntBits(f) << 32) | (s & 0xffffffffL);
        int i = hn++;
        while (i > 0) {
            int p = (i - 1) >> 1;
            if (heap[p] <= key) break;
            heap[i] = heap[p];
            i = p;
        }
        heap[i] = key;
    }

    long pop() {
        long top = heap[0], last = heap[--hn];
        int i = 0;
        while (true) {
            int l = 2 * i + 1;
            if (l >= hn) break;
            int c = l + 1 < hn && heap[l + 1] < heap[l] ? l + 1 : l;
            if (heap[c] >= last) break;
            heap[i] = heap[c];
            i = c;
        }
        if (hn > 0) heap[i] = last;
        return top;
    }

    boolean inNeck(int node) {
        double px = nx(node), py = ny(node);
        for (int i = 0; i < sNeckBox.length; i += 4)
            if (px >= sNeckBox[i] && px <= sNeckBox[i + 2] && py >= sNeckBox[i + 1] && py <= sNeckBox[i + 3]) return true;
        return false;
    }

    /** Cost to stand on (r, node) for the current net: -1 blocked, else 0 or the rip penalty; sets lastNeck. */
    float usable(int r, int node) {
        lastState = trackState(sFull, r, node);
        int c = classify(lastState, sNet);
        lastNeck = false;
        if (c == 0) return 0;
        if (sNeck != sFull && inNeck(node)) {
            short v2 = trackState(sNeck, r, node);
            int c2 = classify(v2, sNet);
            if (c2 == 0) { lastNeck = true; return 0; }
            if (c2 < c) { c = c2; lastNeck = true; lastState = v2; }
        }
        if (c == 1 && sSoft) { if (!above(lastState)) return (float) ripPen; if (sEsc) return (float) (ripPen * escMul); }
        return -1;
    }

    short lastState;
    int sPrio = 1;
    boolean sEsc;           // escalated soft search: higher-priority copper is passable too, at escMul x the penalty
    boolean sPartial;       // final pass for failed nets: skip a pin that cannot be reached, keep the rest

    /** A single-net cache entry whose net outranks the current task (it may not be ripped up for it).  Mixed entries
     *  (MULTI, a pad with other nets' copper beside it) are judged per shape when the blockers are collected. */
    boolean above(short v) {
        if (v < 4 || ((v - 4) & 3) != 0) return false;
        int m = (v - 4) >> 2;
        return m < netPrio.length && netPrio[m] > sPrio;
    }

    /** Task k's copper may not be ripped up for the current task (outside an escalated search). */
    boolean outranks(int k) { return !sEsc && tasks.get(k).prio > sPrio; }

    float viaUsable(int node) {
        short v = viaState(sVia, node);
        int c = classify(v, sNet);
        if (c == 0) {
            if (v != FREE && !viaOwnOk(sVia, node, sNet)) return -1;
            return 0;
        }
        if (c == 1 && sSoft) { if (!above(v)) return (float) ripPen; if (sEsc) return (float) (ripPen * escMul); }
        return -1;
    }

    float h(int node) {
        if (sPlane) return 0;
        int x = node % W, y = node / W;
        int dx = Math.max(0, Math.max(tX0 - x, x - tX1)), dy = Math.max(0, Math.max(tY0 - y, y - tY1));
        double oct = Math.max(dx, dy) + (SQ2 - 1) * Math.min(dx, dy);
        return (float) (sEps * oct * G * minCost);
    }

    boolean planeTarget(int node) {
        if (sRegion != null) {
            double px = nx(node), py = ny(node);
            if (px < sRegion[0] || px > sRegion[2] || py < sRegion[1] || py > sRegion[3]) return false;
        }
        return viaUsable(node) >= 0 && (sSoft || viaUsable(node) == 0);
    }

    int found;
    int popHits, softPopHits;     // searches that ended at the pop limit (all, soft)

    /** A* from the source states to a target state (tgt stamp, or a legal via spot in plane mode). */
    boolean search(int[] src, int ns) {
        hn = 0;
        for (int i = 0; i < ns; i++) {
            int s = src[i];
            if (seen[s] == stamp) continue;
            usable(s / WH, s % WH);
            seen[s] = stamp; g[s] = 0; glen[s] = 0; par[s] = -1; nk[s] = (byte) (lastNeck ? 1 : 0);
            push(h(s % WH), s);
        }
        int pops = 0;
        while (hn > 0) {
            int s = (int) pop();
            if (closed[s] == stamp) continue;
            closed[s] = stamp;
            int r = s / WH, node = s - r * WH;
            if (sPlane ? planeTarget(node) && par[s] != -1 : tgt[s] == stamp) { found = s; return true; }
            if (++pops > (sSoft ? softPop : maxPop)) { popHits++; if (sSoft) softPopHits++; return false; }
            float gs = g[s];
            // a length: history and rip penalties near busy pins made a 1 mm stub cost more than its 2 mm limit
            if (sPlane && glen[s] > sMaxLen) continue;
            int x = node % W, y = node / W;
            float[] lc = lcost[r], sm = stepMul[r];
            for (int d = 0; d < 8; d++) {
                int xx = x + DX[d], yy = y + DY[d];
                if (xx < bxa || yy < bya || xx > bxb || yy > byb || xx >= W || yy >= H) continue;
                int nn = yy * W + xx, t = r * WH + nn;
                if (closed[t] == stamp) continue;
                float u = usable(r, nn);
                if (u < 0) continue;
                float ng = gs + (float) ((d < 4 ? G : G * SQ2) * lc[nn] * sm[d]) * avoidMul(xx, yy) + histCost[t] + u;
                if (seen[t] != stamp || ng < g[t]) {
                    seen[t] = stamp; g[t] = ng; par[t] = s; nk[t] = (byte) (lastNeck ? 1 : 0);
                    glen[t] = glen[s] + (float) (d < 4 ? G : G * SQ2);
                    push(ng + h(nn), t);
                }
            }
            if (R > 1) {
                float uv = viaUsable(node);
                if (uv < 0) continue;
                for (int r2 = 0; r2 < R; r2++) {
                    if (r2 == r) continue;
                    int t = r2 * WH + node;
                    if (closed[t] == stamp) continue;
                    float u = usable(r2, node);
                    if (u < 0) continue;
                    float ng = gs + (float) viaCost * avoidMul(x, y) + viaExtra[node] + uv + u + histCost[t];
                    if (seen[t] != stamp || ng < g[t]) {
                        seen[t] = stamp; g[t] = ng; par[t] = s; nk[t] = (byte) (lastNeck ? 1 : 0);
                        glen[t] = glen[s];
                        push(ng + h(node), t);
                    }
                }
            }
        }
        return false;
    }

    static final int[] DX = {1, -1, 0, 0, 1, 1, -1, -1}, DY = {0, 0, 1, -1, 1, -1, 1, -1};

    // ------------------------------------------------------------------ nets
    /** AVOID boxes that apply to the current net: grid x0 y0 x1 y1 and a cost multiplier each. */
    int[] sAv = new int[0];
    float[] sAvM = new float[0];

    float avoidMul(int x, int y) {
        float m = 1f;
        for (int k = 0; k < sAvM.length; k++)
            if (x >= sAv[4 * k] && x <= sAv[4 * k + 2] && y >= sAv[4 * k + 1] && y <= sAv[4 * k + 3]) m *= sAvM[k];
        return m;
    }

    void beginNet(int net) {
        sNet = net;
        int na = 0;
        for (Object[] a : avoids) if (!((Set<?>) a[1]).contains(net)) na++;
        sAv = new int[4 * na]; sAvM = new float[na];
        int ka = 0;
        for (Object[] a : avoids) {
            if (((Set<?>) a[1]).contains(net)) continue;
            double[] bx = (double[]) a[0];
            sAv[4 * ka] = gx(bx[1]); sAv[4 * ka + 1] = gy(bx[2]); sAv[4 * ka + 2] = gx(bx[3]); sAv[4 * ka + 3] = gy(bx[4]);
            sAvM[ka++] = (float) bx[0];
        }
        int c = netCls.getOrDefault(net, clsIdx.get("Default"));
        sFull = prof(clsW[c], clsClr[c]);
        sNeck = prof(Math.min(clsNeck[c], clsW[c]), clsClr[c]);
        sVia = vprof(clsClr[c]);
        List<Shape> pads = netPads.getOrDefault(net, List.of());
        sNeckBox = new double[4 * pads.size()];
        for (int i = 0; i < pads.size(); i++) {
            Shape p = pads.get(i);
            sNeckBox[4 * i] = p.x0 - NECK_D; sNeckBox[4 * i + 1] = p.y0 - NECK_D;
            sNeckBox[4 * i + 2] = p.x1 + NECK_D; sNeckBox[4 * i + 3] = p.y1 + NECK_D;
        }
    }

    /** The states inside a pad's copper that the current net may stand on. */
    int[] padStates(Shape pad) {
        int[] out = new int[64];
        int n = 0;
        for (int r = 0; r < R; r++) {
            if ((pad.mask >> routable[r] & 1) == 0) continue;
            for (int y = Math.max(0, gy(pad.y0) - 1); y <= Math.min(H - 1, gy(pad.y1) + 1); y++)
                for (int x = Math.max(0, gx(pad.x0) - 1); x <= Math.min(W - 1, gx(pad.x1) + 1); x++) {
                    int node = y * W + x;
                    if (dPoint(pad, nx(node), ny(node)) > 0) continue;
                    if (usable(r, node) != 0) continue;
                    if (n == out.length) out = Arrays.copyOf(out, n * 2);
                    out[n++] = r * WH + node;
                }
        }
        return Arrays.copyOf(out, n);
    }

    /** The states covered by a committed track or via (connection targets for the rest of the net). */
    void coveredStates(Shape s, IntList out) {
        for (int r = 0; r < R; r++) {
            if ((s.mask >> routable[r] & 1) == 0) continue;
            for (int y = Math.max(0, gy(s.y0)); y <= Math.min(H - 1, gy(s.y1)); y++)
                for (int x = Math.max(0, gx(s.x0)); x <= Math.min(W - 1, gx(s.x1)); x++) {
                    int node = y * W + x;
                    double px = nx(node), py = ny(node);
                    double dist = s.geo == G_SEG ? segPt(s.c[0], s.c[1], s.c[2], s.c[3], px, py)
                            : Math.hypot(px - s.c[0], py - s.c[1]);
                    if (dist > s.r - 0.01) continue;
                    if (usable(r, node) != 0) continue;
                    out.add(r * WH + node);
                }
        }
    }

    static final class IntList {
        int[] a = new int[256];
        int n;
        void add(int v) { if (n == a.length) a = Arrays.copyOf(a, n * 2); a[n++] = v; }
        void addAll(int[] v) { for (int x : v) add(x); }
    }

    final Map<Integer, Task> netTask = new HashMap<>();
    final Map<Shape, Double> fanMax = new HashMap<>();     // FANOUT pads: max stub length to their via
    final Map<Shape, double[]> fanAt = new HashMap<>();    // FANOUTAT pads: candidate via centres, best first
    final Map<Shape, int[]> fixedFan = new HashMap<>();    // FIXFAN pads: their locked via's states (the pin)
    final Map<Shape, Task> fixTask = new HashMap<>();      // FIXFAN pads: the task holding the stub and via

    boolean routeTask(Task t, boolean soft, Set<Task> blockers) {
        beginNet(t.net);
        if (t.cand != null) return !soft && routeStitch(t);
        if (t.fix) return !soft && routeFix(t);
        sSoft = soft;
        sEps = soft ? softEps : eps;
        sPrio = t.prio;
        if (t.plane) {
            Shape p = t.pad;
            sNeckBox = new double[]{p.x0 - NECK_D, p.y0 - NECK_D, p.x1 + NECK_D, p.y1 + NECK_D};
            if (p.spoke != null || p.nearLimit > 0) {
                if (routeSpot(t, blockers)) return true;
                // the spoke rule is the kit's ground-via check; another plane net's pad may take a routed stub instead
                if ("GND".equals(netName.get(t.net))) return false;
                String why = t.why;
                if (routePlane(t, blockers)) return true;
                t.why = why + "; " + t.why;
                return false;
            }
            return routePlane(t, blockers);
        }
        return routeNet(t, blockers);
    }

    /** A stitching via for a lost piece of pour: the first candidate that is legal on every layer. */
    boolean routeStitch(Task t) {
        double clr = clsClr[netCls.get(t.net)];
        for (int i = 0; i + 1 < t.cand.length; i += 2) {
            if (viaCheckAt(t.cand[i], t.cand[i + 1], t.net, clr, null) != 0) continue;
            Shape v = circ(K_VIA, t.net, (1 << stackName.length) - 1, t.cand[i], t.cand[i + 1], viaDia / 2);
            v.hr = viaDrill / 2; v.hx = v.c[0]; v.hy = v.c[1]; v.cls = netCls.get(t.net); v.task = taskId(t);
            v.writeBack = true;
            if (t.fix) v.locked = true;
            insert(v); t.shapes.add(v);
            t.done = true;
            return true;
        }
        t.why = "no legal stitch spot among " + t.cand.length / 2;
        return false;
    }

    /** FIXFAN: the pad's stub and via, on the board as it stands (first legal FANOUTAT spot, else the nearest within
     *  its FANOUT length), then locked: copper of the net nothing rips up, which its tree reaches like a pad. */
    boolean routeFix(Task t) {
        sSoft = false; sEps = eps; sPrio = t.prio;
        List<Shape> made = new ArrayList<>();
        int[] f = fanout(t, t.pad, fanMax.getOrDefault(t.pad, 2.0), null, made);
        if (f == null) {        // left to its net (an ordinary fan-out, rippable)
            log.add("NOTE no fixed fan-out spot for " + t.pad.name + "; laid with its net");
            t.done = true;
            return true;
        }
        for (Shape s : made) { s.locked = true; invalidate(s); }
        fixedFan.put(t.pad, f);
        fixTask.put(t.pad, t);
        t.done = true;
        return true;
    }

    boolean inPart(Task t, Shape p) {
        return p.hx >= t.part[0] && p.hx <= t.part[2] && p.hy >= t.part[1] && p.hy <= t.part[3];
    }

    /** FANOUT pins: the stub from the pad to the nearest legal via within maxlen (committed, or in a soft search its
     *  blockers collected); returns the via's states on the layers other than the pad's, which stand for the pin in
     *  the net's tree (so the via always carries the connection: never left dangling), or null. */
    int[] fanout(Task t, Shape pad, double maxLen, Set<Task> blockers, List<Shape> made) {
        int[] at = fanoutAt(t, pad, blockers, made);
        if (at != null) return at;
        stamp++;
        int[] src = padStates(pad);
        if (src.length == 0) return null;
        sPlane = true; sRegion = null; sMaxLen = maxLen;
        boolean ok = search(src, src.length);
        sPlane = false;
        if (!ok) return null;
        int[] path = path(found);
        int node = found % WH, padLayer = found / WH;
        if (sSoft) {
            collectBlockers(path, blockers);
            collectViaBlockers(node, blockers);
        } else {
            made.addAll(commit(t, path, null));
            made.add(placeVia(t, nx(node), ny(node)));
        }
        return viaStates(node, padLayer);
    }

    int[] viaStates(int node, int padLayer) {
        IntList out = new IntList();
        for (int r = 0; r < R; r++) if (r != padLayer) out.add(r * WH + node);
        return Arrays.copyOf(out.a, out.n);
    }

    Shape placeVia(Task t, double x, double y) {
        Shape v = circ(K_VIA, t.net, (1 << stackName.length) - 1, x, y, viaDia / 2);
        v.hr = viaDrill / 2; v.hx = v.c[0]; v.hy = v.c[1]; v.cls = netCls.get(t.net); v.task = taskId(t);
        v.writeBack = true;
        insert(v); t.shapes.add(v);
        return v;
    }

    /** FANOUTAT candidates, in order: a stub out along the pad's long axis to just past its end, then straight to the
     *  via.  Hard: the first legal one.  Soft: the one with fewest blockers.  null when no candidate is usable (the
     *  caller then searches for the nearest spot).  The via snaps to the grid so the tree can reach it. */
    int[] fanoutAt(Task t, Shape pad, Set<Task> blockers, List<Shape> made) {
        double[] cs = fanAt.get(pad);
        if (cs == null) return null;
        int r = -1;
        for (int k = 0; k < R && r < 0; k++) if ((pad.mask >> routable[k] & 1) != 0) r = k;
        if (r < 0) return null;
        double hw = sNeck.hw, clr = sFull.clr, vclr = clsClr[netCls.get(t.net)];
        double[] best = null;
        Set<Task> bestB = null;
        for (int i = 0; i + 1 < cs.length; i += 2) {
            int node = gy(cs[i + 1]) * W + gx(cs[i]);
            double x = nx(node), y = ny(node);
            double[] ex = padExit(pad, x, y);
            Set<Task> bs = new LinkedHashSet<>();
            int v = viaCheckAt(x, y, t.net, vclr, bs);
            if (v == 2 || (v == 1 && !sSoft)) continue;
            int c1 = segCheck(r, pad.hx, pad.hy, ex[0], ex[1], hw, clr, t.net, bs);
            if (c1 == 2 || (c1 == 1 && !sSoft)) continue;
            int c2 = segCheck(r, ex[0], ex[1], x, y, hw, clr, t.net, bs);
            if (c2 == 2 || (c2 == 1 && !sSoft)) continue;
            if (!sSoft) {
                for (double[] sg : new double[][]{{pad.hx, pad.hy, ex[0], ex[1]}, {ex[0], ex[1], x, y}}) {
                    Shape s = seg(K_TRK, t.net, 1 << routable[r], sg[0], sg[1], sg[2], sg[3], hw);
                    s.cls = netCls.get(t.net); s.task = taskId(t); s.writeBack = true;
                    insert(s); t.shapes.add(s); made.add(s);
                }
                made.add(placeVia(t, x, y));
                return viaStates(node, r);
            }
            if (best == null || bs.size() < bestB.size()) { best = new double[]{node}; bestB = bs; }
            if (bs.isEmpty()) break;
        }
        if (best == null) return null;
        blockers.addAll(bestB);
        return viaStates((int) best[0], r);
    }

    /** Just past the end of a pad's long axis, on the side facing (x, y). */
    static double[] padExit(Shape p, double x, double y) {
        double cx = (p.x0 + p.x1) / 2, cy = (p.y0 + p.y1) / 2;
        if (p.x1 - p.x0 >= p.y1 - p.y0) return new double[]{x < cx ? p.x0 - 0.05 : p.x1 + 0.05, cy};
        return new double[]{cx, y < cy ? p.y0 - 0.05 : p.y1 + 0.05};
    }

    boolean routeNet(Task t, Set<Task> blockers) {
        List<Shape> pins = netPads.getOrDefault(t.net, List.of());
        List<Shape> left = new ArrayList<>();
        IntList tree = new IntList();
        List<double[]> anchors = new ArrayList<>();
        Map<Shape, int[]> fan = new HashMap<>();
        Map<Shape, List<Shape>> fanMade = new HashMap<>();
        Shape first = null;
        int joined = 0;
        if (t.part == null) {
            for (Shape p : pins) if ((p.mask & routableMask()) != 0) left.add(p);
            if (left.size() < 2) { t.done = !sSoft; return true; }
            for (Shape p : new ArrayList<>(left)) {
                int[] fx = fixedFan.get(p);
                if (fx != null) { fan.put(p, fx); continue; }
                Double fm = fanMax.get(p);
                if (fm == null) continue;
                List<Shape> made = new ArrayList<>();
                int[] f = fanout(t, p, fm, blockers, made);
                if (f == null) {
                    if (sPartial) { t.missed.add(p.name); left.remove(p); continue; }
                    t.why = "no fan-out via for " + p.name;
                    return false;
                }
                fan.put(p, f);
                fanMade.put(p, made);
            }
            if (left.size() < 2) { t.done = !sSoft; return true; }
            // start at the pad nearest the centre of the net
            double cx = 0, cy = 0;
            for (Shape p : left) { cx += p.hx; cy += p.hy; }
            cx /= left.size(); cy /= left.size();
            first = left.get(0);
            for (Shape p : left) if (Math.hypot(p.hx - cx, p.hy - cy) < Math.hypot(first.hx - cx, first.hy - cy)) first = p;
            for (Shape p : left) if (p.name.equals(sStart)) first = p;      // partial pass: a given start pad
            left.remove(first);
            tree.addAll(fan.containsKey(first) ? fan.get(first) : padStates(first));
            anchors.add(new double[]{first.hx, first.hy});
        } else {
            // the net's pads inside the part box join the copper the net already has outside it
            for (Shape p : pins) {
                if ((p.mask & routableMask()) == 0) continue;
                if (inPart(t, p)) left.add(p);
                else { tree.addAll(padStates(p)); anchors.add(new double[]{p.hx, p.hy}); }
            }
            for (Shape sh : shapes)
                if (sh.alive && sh.net == t.net && (sh.kind == K_TRK || sh.kind == K_VIA)) {
                    coveredStates(sh, tree);
                    if (sh.kind == K_VIA) anchors.add(new double[]{sh.c[0], sh.c[1]});
                }
            if (left.isEmpty()) { t.done = !sSoft; return true; }
            if (tree.n == 0) { t.why = "nothing of the net outside the part box"; return false; }
        }
        while (!left.isEmpty()) {
            Shape pin = null;
            double best = Double.MAX_VALUE;
            double[] near = null;
            for (Shape p : left)
                for (double[] a : anchors) {
                    double dd = Math.hypot(p.hx - a[0], p.hy - a[1]);
                    if (dd < best) { best = dd; pin = p; near = a; }
                }
            // search window: the pin and the nearest point of the tree, plus boxMargin (then the whole board)
            double[] box = {Math.min(pin.x0, near[0]), Math.min(pin.y0, near[1]), Math.max(pin.x1, near[0]),
                    Math.max(pin.y1, near[1])};
            left.remove(pin);
            stamp++;
            int[] tg = fan.containsKey(pin) ? fan.get(pin) : padStates(pin);
            if (tg.length == 0 || tree.n == 0) {
                if (sPartial) { t.missed.add(pin.name); dropFan(t, fanMade.get(pin)); continue; }
                t.why = "no free spot on " + pin.name;
                return false;
            }
            for (int s : tg) tgt[s] = stamp;
            tX0 = gx(pin.x0); tY0 = gy(pin.y0); tX1 = gx(pin.x1); tY1 = gy(pin.y1);
            sPlane = false;
            boolean ok = false;
            for (double m : new double[]{boxMargin, 1e4}) {
                bxa = Math.max(0, gx(box[0] - m)); bya = Math.max(0, gy(box[1] - m));
                bxb = Math.min(W - 1, gx(box[2] + m)); byb = Math.min(H - 1, gy(box[3] + m));
                if (search(tree.a, tree.n)) { ok = true; break; }
                stamp++;
                for (int s : tg) tgt[s] = stamp;
            }
            bxa = bya = 0; bxb = byb = Integer.MAX_VALUE;
            if (!ok && sPartial) { t.missed.add(pin.name); dropFan(t, fanMade.get(pin)); continue; }
            if (!ok) { t.why = "no path to " + pin.name; return false; }
            int[] path = path(found);
            if (sSoft) {
                collectBlockers(path, blockers);
                tree.addAll(path);
            } else {
                for (Shape s : commit(t, path, fan.containsKey(pin) ? null : pin)) coveredStates(s, tree);
            }
            tree.addAll(tg);
            anchors.add(new double[]{pin.hx, pin.hy});
            joined++;
        }
        if (sPartial && joined == 0 && first != null) {
            dropFan(t, fanMade.get(first));         // its via would dangle
            if (fixTask.containsKey(first)) t.missed.add(first.name);   // and a fixed one goes after the pass
        }
        t.done = !sSoft;
        return true;
    }

    /** Remove a fan-out stub and via that will carry nothing (partial pass): a lone via is a DRC error. */
    void dropFan(Task t, List<Shape> made) {
        if (made == null) return;
        for (Shape s : made) if (s.alive) { remove(s); t.shapes.remove(s); }
    }

    boolean routePlane(Task t, Set<Task> blockers) {
        stamp++;
        int[] src = padStates(t.pad);
        if (src.length == 0) { t.why = "no free spot on " + t.pad.name; return false; }
        sPlane = true; sRegion = t.region; sMaxLen = t.maxLen;
        boolean ok = search(src, src.length);
        sPlane = false; sRegion = null;
        if (!ok) { t.why = "no via spot for " + t.pad.name; return false; }
        int[] path = path(found);
        if (sSoft) { collectBlockers(path, blockers); collectViaBlockers(found % WH, blockers); return true; }
        commit(t, path, null);
        Shape v = circ(K_VIA, t.net, (1 << stackName.length) - 1, nx(found % WH), ny(found % WH), viaDia / 2);
        v.hr = viaDrill / 2; v.hx = v.c[0]; v.hy = v.c[1]; v.cls = netCls.get(t.net); v.task = taskId(t);
        v.writeBack = true;
        insert(v); t.shapes.add(v);
        t.done = true;
        return true;
    }

    /** Candidate via centres that serve a ground pad as the kit's gnd_via_check judges it, nearest the pad first:
     *  on a thermal spoke (within half its width, outward), or for a pad with no spokes anywhere round it, with the via
     *  edge 0.02 mm to limit - 0.02 mm from the pad edge. */
    List<double[]> spots(Shape p, double[] region) {
        List<double[]> out = new ArrayList<>();
        double vr = viaDia / 2;
        // a spot on the side away from the footprint's centre costs 0.6 mm more: inward spokes (under a QFP, between
        // its pins and body) keep the pins' own escape lanes free
        double[] fc = refCentre.get(p.name.substring(0, p.name.indexOf(':')));
        double fx = fc[0] - p.scx, fy = fc[1] - p.scy;
        if (p.spoke != null) {
            double half = p.spoke[0], limit = p.spoke[1];
            for (int k = 0; k < 4; k++) {
                double ux = p.spoke[2 + 2 * k], uy = p.spoke[3 + 2 * k];
                for (double l = 0; l <= half - 0.03; l += 0.05)
                    for (int sg = -1; sg <= 1; sg += 2) {
                        if (l == 0 && sg > 0) continue;
                        double lx = -uy * l * sg, ly = ux * l * sg;
                        for (double t = 0; t < 4; t += 0.025) {
                            double x = p.scx + ux * t + lx, y = p.scy + uy * t + ly;
                            double gap = dPoint(p, x, y) - vr;
                            if (gap < 0.02) continue;
                            if (gap > limit - 0.02) break;
                            if (region != null && (x < region[0] || x > region[2] || y < region[1] || y > region[3])) continue;
                            out.add(new double[]{x, y, gap + l + (ux * fx + uy * fy < -1e-9 ? 0.6 : 0)});
                        }
                    }
            }
        } else {
            for (int a = 0; a < 24; a++) {
                double ux = Math.cos(a * Math.PI / 12), uy = Math.sin(a * Math.PI / 12);
                for (double t = 0; t < 5; t += 0.025) {
                    double x = p.scx + ux * t, y = p.scy + uy * t;
                    double gap = dPoint(p, x, y) - vr;
                    if (gap < 0.02) continue;
                    if (gap > p.nearLimit - 0.02) break;
                    if (region != null && (x < region[0] || x > region[2] || y < region[1] || y > region[3])) continue;
                    out.add(new double[]{x, y, gap + (ux * fx + uy * fy < -1e-9 ? 0.6 : 0)});
                }
            }
        }
        out.sort((u, v) -> Double.compare(u[2], v[2]));
        return out;
    }

    /** A via of net n at (px, py), checked exactly: 0 fits, 1 only other nets' unlocked copper is in the way (their
     *  tasks go to out), 2 never. */
    int viaCheckAt(double px, double py, int n, double clr, Set<Task> out) {
        if (!inPoly(edgePoly, px, py)) return 2;
        double vr = viaDia / 2, vhr = viaDrill / 2;
        int res = 0;
        for (int r = 0; r < R; r++) {
            ArrayList<Shape> L = bucket[(r * NBY + byi(py)) * NBX + bxi(px)];
            if (L == null) continue;
            for (Shape s : L) {
                if (s.net == n && n > 0) {
                    if (s.hr > 0 && Math.hypot(px - s.hx, py - s.hy) - s.hr - vhr < holeHole + MARGIN) return 2;
                    if (s.kind == K_PAD && !s.pth && dPoint(s, px, py) < vr + 0.02) return 2;
                    continue;
                }
                boolean hit = dPoint(s, px, py) < need(true, clr, s) + vr + MARGIN;
                if (!hit && s.hr > 0) hit = Math.hypot(px - s.hx, py - s.hy) - s.hr - vhr < holeHole + MARGIN;
                if (!hit) continue;
                if (s.locked || s.task < 0 || s.net < 0 || outranks(s.task)) return 2;
                if (out != null) out.add(tasks.get(s.task));
                res = 1;
            }
        }
        return res;
    }

    /** As segClear, classified: 0 clear, 1 only other nets' unlocked copper in the way (tasks to out), 2 blocked. */
    int segCheck(int r, double ax, double ay, double bx, double by, double hw, double clr, int net, Set<Task> out) {
        int xa = bxi(Math.min(ax, bx)), xb = bxi(Math.max(ax, bx)), ya = byi(Math.min(ay, by)), yb = byi(Math.max(ay, by));
        segStamp++;
        int res = 0;
        for (int y = ya; y <= yb; y++)
            for (int x = xa; x <= xb; x++) {
                ArrayList<Shape> L = bucket[(r * NBY + y) * NBX + x];
                if (L == null) continue;
                for (Shape s : L) {
                    if (s.stamp == segStamp) continue;
                    s.stamp = segStamp;
                    if (s.net == net && net > 0) continue;
                    if (dSeg(s, ax, ay, bx, by) >= need(false, clr, s) + hw + MARGIN / 2) continue;
                    if (s.locked || s.task < 0 || s.net < 0 || outranks(s.task)) return 2;
                    if (out != null) out.add(tasks.get(s.task));
                    res = 1;
                }
            }
        return res;
    }

    /** A ground pad's via on one of its spokes, joined by a straight stub from the pad centre. */
    boolean routeSpot(Task t, Set<Task> blockers) {
        Shape p = t.pad;
        int r = -1;
        for (int k = 0; k < R && r < 0; k++) if ((p.mask >> routable[k] & 1) != 0) r = k;
        if (r < 0) { t.why = "pad not on a routable layer"; return false; }
        double clr = clsClr[netCls.get(t.net)];
        double[] widths = {0.3, 0.2, 0.127};
        double[] best = null;
        Set<Task> bestB = null;
        for (double[] sp : spots(p, t.region)) {
            Set<Task> bv = new LinkedHashSet<>();
            int v = viaCheckAt(sp[0], sp[1], t.net, clr, bv);
            if (v == 2 || (v == 1 && !sSoft)) continue;
            for (double w : widths) {
                Set<Task> bs = new LinkedHashSet<>(bv);
                int c = segCheck(r, p.scx, p.scy, sp[0], sp[1], w / 2, clr, t.net, bs);
                if (c == 2 || (c == 1 && !sSoft)) continue;
                if (!sSoft) { placeSpot(t, r, p, sp, w); return true; }
                if (best == null || bs.size() < bestB.size()) { best = sp; bestB = bs; }
                break;
            }
            if (best != null && bestB.isEmpty()) break;
        }
        if (sSoft && best != null) { blockers.addAll(bestB); return true; }
        t.why = "no free via spot on a spoke of " + p.name;
        return false;
    }

    void placeSpot(Task t, int r, Shape p, double[] sp, double w) {
        int tid = taskId(t), cls = netCls.get(t.net);
        Shape s = seg(K_TRK, t.net, 1 << routable[r], p.scx, p.scy, sp[0], sp[1], w / 2);
        s.cls = cls; s.task = tid; s.writeBack = true;
        insert(s); t.shapes.add(s);
        Shape v = circ(K_VIA, t.net, (1 << stackName.length) - 1, sp[0], sp[1], viaDia / 2);
        v.hr = viaDrill / 2; v.hx = sp[0]; v.hy = sp[1]; v.cls = cls; v.task = tid; v.writeBack = true;
        insert(v); t.shapes.add(v);
        t.done = true;
    }

    int routableMask() {
        int m = 0;
        for (int r : routable) m |= 1 << r;
        return m;
    }

    int[] path(int end) {
        IntList l = new IntList();
        for (int s = end; s != -1; s = par[s]) l.add(s);
        int[] p = new int[l.n];
        for (int i = 0; i < l.n; i++) p[i] = l.a[l.n - 1 - i];
        return p;
    }

    void collectBlockers(int[] path, Set<Task> out) {
        for (int s : path) {
            int r = s / WH, node = s % WH;
            if (classify(trackState(sFull, r, node), sNet) == 0) continue;
            Prof p = sNeck != sFull && inNeck(node) ? sNeck : sFull;
            double px = nx(node), py = ny(node);
            ArrayList<Shape> L = bucket[(r * NBY + byi(py)) * NBX + bxi(px)];
            if (L == null) continue;
            boolean hit = false;
            for (Shape sh : L) {
                if (sh.net == sNet || sh.locked || sh.task < 0 || outranks(sh.task)) continue;
                if (dPoint(sh, px, py) < need(false, p.clr, sh) + p.hw + MARGIN) { out.add(tasks.get(sh.task)); hit = true; }
            }
            if (hit) bumpHist(s);
        }
        for (int i = 1; i < path.length; i++)
            if (path[i] % WH == path[i - 1] % WH) collectViaBlockers(path[i] % WH, out);
    }

    void collectViaBlockers(int node, Set<Task> out) {
        double px = nx(node), py = ny(node);
        for (int r = 0; r < R; r++) {
            ArrayList<Shape> L = bucket[(r * NBY + byi(py)) * NBX + bxi(px)];
            if (L == null) continue;
            for (Shape sh : L) {
                if (sh.net == sNet || sh.locked || sh.task < 0 || outranks(sh.task)) continue;
                boolean hit = dPoint(sh, px, py) < need(true, sVia.clr, sh) + sVia.vr + MARGIN;
                if (!hit && sh.hr > 0) hit = Math.hypot(px - sh.hx, py - sh.hy) - sh.hr - sVia.vhr < holeHole + MARGIN;
                if (hit) { out.add(tasks.get(sh.task)); bumpHist(r * WH + node); }
            }
        }
    }

    void bumpHist(int s) { histCost[s] = (float) Math.min(histCost[s] + hist, histMax); }

    /** Largest history cost on any layer within d mm of a pad (diagnostic for pins left open). */
    double histNear(Shape p, double d) {
        double m = 0;
        for (int r = 0; r < R; r++)
            for (int y = Math.max(0, gy(p.y0 - d)); y <= Math.min(H - 1, gy(p.y1 + d)); y++)
                for (int x = Math.max(0, gx(p.x0 - d)); x <= Math.min(W - 1, gx(p.x1 + d)); x++)
                    m = Math.max(m, histCost[r * WH + y * W + x]);
        return m;
    }

    int taskId(Task t) { return tasks.indexOf(t); }

    /** Turn a path of states into tracks and vias (simplified, checked exactly), insert them, return them. */
    List<Shape> commit(Task t, int[] path, Shape endPad) {
        List<Shape> made = new ArrayList<>();
        int tid = taskId(t), cls = netCls.get(t.net);
        int i = 0;
        while (i < path.length) {
            int r = path[i] / WH;
            int j = i;
            while (j + 1 < path.length && path[j + 1] / WH == r) j++;
            // run i..j on layer r, cut into pieces of one width (an edge is necked if either end is)
            int a = i;
            while (a < j) {
                boolean neck = edgeNeck(path, a);
                int b = a + 1;
                while (b < j && edgeNeck(path, b) == neck) b++;
                double hw = neck ? sNeck.hw : sFull.hw, clr = sFull.clr;
                int k = a;
                while (k < b) {
                    int m = k + 1;
                    while (m + 1 <= b && segClear(r, nx(path[k] % WH), ny(path[k] % WH), nx(path[m + 1] % WH),
                            ny(path[m + 1] % WH), hw, clr, t.net)) m++;
                    if (!segClear(r, nx(path[k] % WH), ny(path[k] % WH), nx(path[m] % WH), ny(path[m] % WH), hw, clr,
                            t.net)) unclear++;
                    Shape s = seg(K_TRK, t.net, 1 << routable[r], nx(path[k] % WH), ny(path[k] % WH),
                            nx(path[m] % WH), ny(path[m] % WH), hw);
                    s.cls = cls; s.task = tid; s.writeBack = true;
                    insert(s); made.add(s); t.shapes.add(s);
                    k = m;
                }
                a = b;
            }
            if (j + 1 < path.length) {           // layer change: a via
                int node = path[j] % WH;
                Shape v = circ(K_VIA, t.net, (1 << stackName.length) - 1, nx(node), ny(node), viaDia / 2);
                v.hr = viaDrill / 2; v.hx = v.c[0]; v.hy = v.c[1]; v.cls = cls; v.task = tid; v.writeBack = true;
                insert(v); made.add(v); t.shapes.add(v);
            }
            i = j + 1;
        }
        // finish on the pad centre where that is clear
        if (endPad != null && path.length > 0) {
            int last = path[path.length - 1], r = last / WH;
            double px = nx(last % WH), py = ny(last % WH);
            double hw = nk[last] == 1 ? sNeck.hw : sFull.hw;
            if (Math.hypot(px - endPad.hx, py - endPad.hy) > 1e-6
                    && segClear(r, px, py, endPad.hx, endPad.hy, hw, sFull.clr, t.net)) {
                Shape s = seg(K_TRK, t.net, 1 << routable[r], px, py, endPad.hx, endPad.hy, hw);
                s.cls = cls; s.task = tid; s.writeBack = true;
                insert(s); made.add(s); t.shapes.add(s);
            }
        }
        for (Shape s : made) s.writeBack = true;
        return made;
    }

    int unclear;

    boolean edgeNeck(int[] path, int k) { return nk[path[k]] == 1 || nk[path[k + 1]] == 1; }

    void rip(Task t) {
        for (Shape s : t.shapes) if (s.alive) remove(s);
        t.shapes.clear();
        t.done = false;
    }

    // ------------------------------------------------------------------ the run
    void run() {
        ArrayDeque<Task> q = new ArrayDeque<>();
        for (Task t : tasks) if (!t.done) q.add(t);           // a resumed job queues only its REDO nets
        int iter = 0;
        long t0 = System.nanoTime();
        while (!q.isEmpty() && iter++ < maxIter) {
            if (iter % 50 == 0) {
                long done = tasks.stream().filter(x -> x.done).count(), bad = tasks.stream().filter(x -> x.failed).count();
                System.out.printf(Locale.ROOT, "iter %d: queue %d, routed %d, failed %d, %.0f s; slowest %s %.1f s%n", iter,
                        q.size(), done, bad, (System.nanoTime() - t0) / 1e9, slowName, slowSec);
                System.out.flush();
                slowSec = 0; slowName = "-";
            }
            Task t = q.poll();
            if (t.done || t.failed) continue;
            long ts = System.nanoTime();
            try {
            if (routeTask(t, false, null)) continue;
            String why = t.why;
            rip(t);
            if (t.rips >= ripLimit) { t.failed = true; t.why = why + " (rip limit)"; continue; }
            Set<Task> blockers = new LinkedHashSet<>();
            boolean way = routeTask(t, true, blockers) && !blockers.isEmpty();
            if (!way && t.esc < escLimit) {
                // walled in by higher-priority copper: search again with it passable at a higher cost
                blockers.clear();
                sEsc = true;
                way = routeTask(t, true, blockers) && !blockers.isEmpty();
                sEsc = false;
                if (way) { t.esc++; escalations++; }
            }
            if (!way) { t.failed = true; t.why = why; continue; }
            t.rips++;
            // ripped higher-priority tasks go back first, while there is still room for them
            for (Task b : blockers) { rip(b); b.rips++; if (b.prio > t.prio) q.addFirst(b); else q.addLast(b); }
            if (!routeTask(t, false, null)) { rip(t); q.addLast(t); }
            } finally {
                double sec = (System.nanoTime() - ts) / 1e9;
                netTime.merge(t.net, sec, Double::sum);
                if (sec > slowSec) { slowSec = sec; slowName = netName.get(t.net) + (t.plane ? " plane" : ""); }
            }
        }
        netTime.entrySet().stream().sorted((a, b) -> Double.compare(b.getValue(), a.getValue())).limit(15)
                .forEach(e -> log.add(String.format(Locale.ROOT, "NOTE time %s %.0f s", netName.get(e.getKey()), e.getValue())));
        for (Task t : tasks) if (!t.done && !t.failed) { t.failed = true; t.why = "iteration limit: " + t.why; }
        // failed nets, highest priority first: keep every connection that still fits, so only the pins that cannot be
        // reached stay open (a net that failed on one pin otherwise leaves all of its connections open)
        sPartial = true;
        List<Task> failed = new ArrayList<>();
        for (Task t : tasks) if (t.failed && !t.plane && !t.fix && t.cand == null) failed.add(t);
        failed.sort((a, b) -> b.prio - a.prio);
        for (Task t : failed) {
            String why = t.why;
            // a start pad that is itself walled in leaves every pin open: try again from a pad the last try missed
            List<String> best = null;
            String bestStart = null, start = null;
            for (int k = 0; k < (t.part == null ? 3 : 1); k++) {
                rip(t);
                t.missed.clear();
                sStart = start;
                routeTask(t, false, null);
                if (best == null || t.missed.size() < best.size()) { best = new ArrayList<>(t.missed); bestStart = start; }
                if (t.missed.size() <= 1) break;
                start = t.missed.get(0);
            }
            if (!java.util.Objects.equals(sStart, bestStart) || t.missed.size() != best.size()) {
                rip(t);
                t.missed.clear();
                sStart = bestStart;
                routeTask(t, false, null);
            }
            sStart = null;
            t.done = false;
            // a fixed fan-out of a pin that stays open would leave its via dangling (via_dangling, c1-c3)
            for (String m : t.missed) {
                Task ft = fixTask.get(padByName.get(m));
                if (ft != null) for (Shape s : ft.shapes) if (s.alive) remove(s);
            }
            StringBuilder hn = new StringBuilder();
            for (String m : t.missed) {
                Shape p = padByName.get(m);
                if (p != null) hn.append(String.format(Locale.ROOT, " %s:%.2f", m, histNear(p, 1.0)));
            }
            t.why = why + (t.missed.isEmpty() ? " | partial pass: all pins joined"
                    : " | open: " + String.join(",", t.missed) + " | hist within 1 mm:" + hn);
            if (t.missed.isEmpty()) { t.failed = false; t.done = true; }
        }
        sPartial = false;
        System.out.printf(Locale.ROOT, "escalations %d%n", escalations);
    }

    int escalations;
    double slowSec;
    String slowName = "-";
    final Map<Integer, Double> netTime = new HashMap<>();     // seconds per net in the main loop (diagnostics)

    void write(Path out) throws IOException {
        int nt = 0, nv = 0, failed = 0;
        double[] len = new double[R];
        try (BufferedWriter w = Files.newBufferedWriter(out, StandardCharsets.UTF_8)) {
            for (Shape s : shapes) {
                if (!s.alive || !s.writeBack) continue;
                if (s.kind == K_TRK) {
                    int st = Integer.numberOfTrailingZeros(s.mask);
                    w.write(String.format(Locale.ROOT, "TRACK %d %d 0 %.4f %.4f %.4f %.4f %.4f%n", s.net, st, 2 * s.r,
                            s.c[0], s.c[1], s.c[2], s.c[3]));
                    nt++;
                    for (int r = 0; r < R; r++) if (routable[r] == st) len[r] += Math.hypot(s.c[2] - s.c[0], s.c[3] - s.c[1]);
                } else if (s.kind == K_VIA) {
                    w.write(String.format(Locale.ROOT, "VIA %d 0 %.4f %.4f %.4f %.4f%n", s.net, 2 * s.r, 2 * s.hr,
                            s.c[0], s.c[1]));
                    nv++;
                }
            }
            for (Task t : tasks)
                if (t.failed) {
                    failed++;
                    w.write("FAIL " + netName.get(t.net) + (t.plane ? " plane " + t.pad.name : "") + " : " + t.why + "\n");
                }
            StringBuilder sb = new StringBuilder();
            for (int r = 0; r < R; r++) sb.append(String.format(Locale.ROOT, " %s=%.0fmm", stackName[routable[r]], len[r]));
            w.write(String.format("STAT tasks %d failed %d tracks %d vias %d unclear %d poplimit %d soft %d esc %d%s%n", tasks.size(), failed, nt,
                    nv, unclear, popHits, softPopHits, escalations, sb));
            for (String l : log) w.write(l + "\n");
        }
        System.out.printf(Locale.ROOT, "tasks %d, failed %d, tracks %d, vias %d%n", tasks.size(), failed, nt, nv);
    }

    public static void main(String[] a) throws IOException {
        long t0 = System.nanoTime();
        Router rt = new Router();
        rt.load(Path.of(a[0]));
        rt.job(Path.of(a[1]));
        rt.setupCosts();
        rt.run();
        rt.write(Path.of(a[2]));
        System.out.printf(Locale.ROOT, "%.1f s%n", (System.nanoTime() - t0) / 1e9);
    }
}
