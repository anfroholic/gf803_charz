# gf803_charz — working notes for agents

Two GF180MCU characterization dies in one repo. Read [README.md](README.md) for the layout,
then the plan of the die you are working on (`dies/<die>/PLAN.md`).

## Structure rules

- `charzlib/` is shared and die-agnostic. `dies/matrix/` and `dies/fpga/` never import from
  each other; promote shared code into `charzlib` instead.
- Generated output goes under `build/` (gitignored). Committed results are small summaries
  (`results.md`, `results.json`) next to the script that made them.
- Everything runs in the two compose services: `eda` (klayout + python module, magic, netgen,
  yosys, openroad, iverilog) and `spice` (ngspice + numpy). PDK at `/pdk`, repo at `/work`,
  `PYTHONPATH=/work`.
- The PDK is pinned in `charzlib/pdk.py` (open_pdks 792ef670, gf180mcuD). Don't bump it as a
  side effect of another task.
- `boards/` is the exception to Docker: tester PCBs generated with KiCad 10's own python on the
  host (`boards/README.md`). Its KiCad projects are design files (committed). Edit the generator,
  not the generated files; each board's decisions are in its `PLAN.md`.
- `docs/` is a static site. `index.html` is the overview, and the matrix concept page is `matrix_die.html`.
  `tools/docs_nav.py` owns everything between the `site-nav` markers (nav bar, footer, lightbox), so
  don't hand-edit there. After adding or renaming a page or an `id`, add the page to its `PAGES` and
  run `python3 tools/docs_nav.py`; it fails on any broken relative link or anchor.

## Signoff law

- **The foundry KLayout deck is the authority** (`charzlib.verify.drc`: variant D,
  `run_mode=deep`, `decks=all,-density`). magic DRC 0 is not a result. A run counts only if
  klayout exits 0 and the report exists; `deep` is required because `flat` crashes on DNWELL
  cells and leaves an empty report that reads as clean.
- LVS with the PDK's KLayout deck (`charzlib.verify.lvs`). LVS merges series/parallel
  devices, so structures whose spec is a count or ratio (chains, dividers, arrays) also need
  a walk of the extracted netlist.
- Every generator coordinate is on the 5 nm grid (`charzlib.geom.snap/up/dn`; `Cell.box`
  asserts it). Every rule value in `charzlib/tech.py` carries its deck rule ID.
- Never call a cell done without running its signoff test; report numbers, not adjectives.

## Gotchas already paid for (don't pay again)

- **PDK device generators are not usable as-is for DUTs.** magic's `nfet/pfet_03v3` PCells
  fail M1.2a below L = 0.40 µm; the PDK's KLayout API cells (`pymacros/klayout_api_cells`)
  pass spacing at L = 0.28 but put CONTACT off-grid in every device. Use
  `charzlib.cells.mosfet` (222/222: full W x L grid + multi-finger, DRC-clean + LVS-match).
- `nfet_06v0_nvt`: NAT must overlap COMP by 2.0 µm (NAT.1) and no poly may sit inside NAT
  outside the gate (NAT.12) — the generator does not support it yet.
- ngspice: the default `gmin` (1e-12 S) puts 5 pA across every junction at 5 V — set
  `.option gmin=1e-18` in any leakage deck. The PDK FET wrappers default `as/ad/ps/pd` to 0
  (no junctions) — always pass drawn geometry. Mismatch MC needs `sw_stat_global=1
  sw_stat_mismatch=1` and the wrapper subckts. ngspice names are case-insensitive.
- Binned FET models have no bin above ~50 µm per finger: use `m=` / fingers.
- The LibreLane image has no `docopt`, so the PDK's `run_lvs.py` can't run; `verify/lvs.py`
  calls the deck directly with the same switches.
- 6 V corners: `ff`/`ss`/`fs`/`sf` sections shift 6 V devices by `.param`s and load the same
  `_t` cards — `.lib sm141064.ngspice ff` does move them.
- **Every generated cell class derives from `charzlib.geom.Drawable`** (draw-once per layout).
  A reused sub-cell drawn twice becomes `name$1`, and LVS silently dissolves the instance it
  cannot pair (first site cell run).
- Don't name a module `site.py` (shadows Python's `site`).
- `charzlib.route.track_route` refuses access points of different nets that would collide on
  M2–M4 (x within 0.70 µm and vertical runs within 0.28 µm). Route G up and S/D/B down on
  single-finger devices.
- An nFET's bulk is the substrate = VSS; LVS merges them. Map nFET DUT bulk to VSS in
  reference netlists (matrix D19).
- LVS mismatch? `python3 -m charzlib.verify.lvs_report <cell>.lvsdb` lists the unmatched
  nets / devices / subcircuits (the deck's log only says "don't match").
- **`asig_5p0` analog pads clamp to DVDD** (`diode_pd2nw_06v0` pad→DVDD), and the template
  shorts core VDD to DVDD. No analog pad can go above DVDD: 3.3 V on the FPGA die, 5 V on the
  matrix die (FPGA F2, matrix D21).
- Long gate-only lines in generated macros fail ANT.16_ii (M4 perimeter / thick-gate area ≤ 400).
  The deck counts any contacted N+ outside nwell as diode area; an unmarked N+ tie (no
  `diode_mk`) fixes DRC without adding an LVS device, but needs a P+ tap within 20 µm (DF.14).
- LibreLane chip flow: a pad whose core signal is unused (e.g. `rst_n`) is removed by synthesis
  and `Odb.SetPowerConnections` then fails; `USE_SLANG` breaks the template's power wiring.
- A net whose loads are all `RSZ_DONT_TOUCH_RX` cells (e.g. a ring oscillator's enable) makes
  `RepairDesignPostGPL` die with RSZ-3006: drive such fanout from a kept buffer inside the
  dont_touch region, and add the outer net to the regex (FPGA `fc_ro_ring`).
- Never let `clk` reach a pad combinationally (e.g. a "clk" source on an output mux): STA
  then treats the whole path as clock network, the resizer skips it (multi-ns slews on long
  pad wires) and `repair_timing` can crash on the CTS non-default rule (ODB-0445). Use a
  flop-made clk/2. The template's LibreLane corners are 5 V; a 3.3 V die overrides
  `CELL_LIBS`/`STA_CORNERS`/`DEFAULT_CORNER` (fd_io already has the 3v30 corners).
- pdngen `-offset` is to the strap **centre line**, from the snapped core origin (442.4). Macro
  grids whose straps land on the macro's own same-layer pins are dropped as floating (PDN-0200);
  connect a macro's M4 power stripes by aligning the core grid to them with halo 0 instead.
- Don't wrap `pdngen` with `rename` in a PDN script: OpenROAD hangs silently (empty step log).
  Use LibreLane's own switches (`PDN_SKIPTRIM` etc.). A hung `docker run` survives its client;
  `docker stop` it.
- `--last-run --from OpenROAD.GeneratePDN` after that step has already run feeds pdngen its
  own output ODB (PDN and special wires already in it): it runs for an hour with an empty log.
  Re-test a PDN change from a fresh run (`--to OpenROAD.GeneratePDN`).
- pdngen never joins a strap to a macro pin on the same layer: it stops 0.56 um short
  (`PDN_SKIPTRIM`) or trims back to the last row via; a macro grid laid on the pins is floating
  (PDN-0200); pre-drawn same-net stubs are obstructions (PDN-0179). Close such gaps after it
  runs with `trace add execution pdngen leave <proc>` (FPGA `asic/pdn/analog_routes.tcl`).
  With `PDN_SKIPTRIM` an empty macro grid is fatal (PDN-0233).
- Drawn routes over a hard macro must avoid its LEF OBS on that layer, or Magic's extraction
  (abstract view) counts every overlapping shape as an "illegal overlap" and the flow fails at
  the end, after a 3 h extraction. Carve OBS corridors to match the real layout (`band.py` `M5_FREE_*`).
- **`asig_5p0` pad nets are never routed.** `OpenROAD.Padring`'s `place_io_terminals` on
  `ASIG5V` makes the whole net special (that pin is also the core-side pin), so the router
  skips it and LVS splits every analog pad from its load. Draw those routes yourself as
  special wires (FPGA `asic/pdn/analog_routes.tcl`, F13).
- Routes drawn over a black-boxed macro whose LEF OBS covers them make Magic's extraction
  report "Illegal overlap between obsm5 and metal5" (1,979 in run 2026-11-26_07-05-23, LVS
  still matched); the band LEF now leaves the route corridors out of OBS (`band.py`
  `M5_FREE_*`). Either way, a real short to the macro's internal M5 would pass chip LVS *and*
  the macro's own LVS: check the real GDS with `dies/fpga/asic/check_m5_band.py` (every
  route/band M5 overlap must be a band pin; that run: 6/6 pins).
- The wafer.space precheck (`ghcr.io/wafer-space/gf180mcu-precheck:1.7.1`, run locally on
  the final GDS) takes 8–13 h on this machine. v1 chip 12.5 h (KLayout DRC 8.7 h, antenna
  3.1 h, density 0.4 h), v3 chip 7.7 h (DRC 3.7 h, antenna 2.8 h, density 0.3 h).
  Its gates are KLayout DRC, antenna, density, size, top cell and zero-area; Magic DRC only
  warns (`ERROR_ON_MAGIC_DRC` off). All pass for v1 (run 2026-11-26_07-05-23) and v3
  (run 2026-11-27_16-16-09, precheck `build/fpga/precheck_v3/`).
- LibreLane's flow runs no hold repair after global routing. A path closed post-CTS at the
  0.35 ns margin can end routing negative; check that it is a real path before buying buffers
  (FPGA F17: pad -> synchronizer s1, now a false path).
- LibreLane reads a macro's LEF/GDS at every step, hours apart. Rebuilding the band during a
  chip run mixes two bands into one chip (FPGA run 2026-11-27_03-58-13: 59 select pins open,
  M4.2a at a moved pin). `harden.sh` now runs on a copy (`build/fpga/asic/band_snap/<time>/`).
  Rebuild `build/fpga/xband` whenever you need to; check a finished run against its snapshot.
- Matrix die decisions live in `dies/matrix/PLAN.md` section 10. The user asked (2026-11-21)
  for decisions to be made and logged there, not waited on.

## Prior art on this machine

`F:/GIT2/bldc_driver/hw/analog/` (README) — a signed-off GF180 analog tree by the same
user: decks, layout scripts, and a long list of PDK lessons. Its `pathfinder/` spec
(Kelvin bus + scan switch matrix) is close to this repo's region A.
