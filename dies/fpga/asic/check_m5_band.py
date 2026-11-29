"""Top-level M5 (chip routes) vs M5 inside dut_band, on the real chip GDS (PLAN.md F13, F15).

Chip LVS black-boxes the band (F7), so a route shorted to the band's internal M5 would pass
both chip LVS and the band's own LVS. Magic's extraction also reports "Illegal overlap between
obsm5 and metal5" along every route over the band: that is its abstract view, not metal. This
check is the real one: every overlap region must lie on one of the band's LEF pin pads.
    python3 dies/fpga/asic/check_m5_band.py <chip.gds> <band.lef>     (eda container)
Exit 0 only if every overlap is a pin."""
import re, sys
import klayout.db as kdb
gds, lef = sys.argv[1], sys.argv[2]
ly = kdb.Layout(); ly.read(gds)
top = ly.top_cell()
M5 = ly.layer(81, 0)
band = next(c for c in ly.each_cell() if c.name == "dut_band")
inst = next(i for i in top.each_inst() if i.cell.name == "dut_band")
t = inst.dcplx_trans
own = kdb.Region(top.shapes(M5))                 # top-cell M5 only (routes, special wires)
bnd = kdb.Region(band.begin_shapes_rec(M5)).transformed(inst.trans)
bb = bnd.bbox()
ov = (own & bnd).merged()
# pins from LEF (band coordinates, um)
txt = open(lef).read(); pins = {}
for m in re.finditer(r"PIN (\S+)(.*?)END \1", txt, re.S):
    for lm in re.finditer(r"LAYER Metal5 ;\s*RECT ([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)", m.group(2)):
        x0, y0, x1, y1 = map(float, lm.groups())
        pins.setdefault(m.group(1), []).append(kdb.DBox(x0, y0, x1, y1).transformed(t))
dbu = ly.dbu
bad = 0
print(f"band at {inst.dcplx_trans}, M5 overlap regions: {ov.count()}")
for p in ov.each():
    b = p.bbox().to_dtype(dbu)
    hit = [n for n, bs in pins.items() if any(bx.enlarged(0.001, 0.001).contains(b.p1)
                                             and bx.enlarged(0.001, 0.001).contains(b.p2) for bx in bs)]
    bad += 0 if hit else 1
    print(f"  {b}  area {p.area() * dbu * dbu:.1f} um2  -> {'pin ' + ','.join(hit) if hit else 'NOT A PIN'}")
print("OK: every route/band M5 overlap is a band pin" if not bad else f"FAIL: {bad} overlaps off the pins")
sys.exit(1 if bad else 0)
