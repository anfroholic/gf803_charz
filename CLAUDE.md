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
- Matrix die decisions live in `dies/matrix/PLAN.md` section 10. The user asked (2026-11-21)
  for decisions to be made and logged there, not waited on.

## Prior art on this machine

`F:/GIT2/bldc_driver/hw/analog/` (README) — a signed-off GF180 analog tree by the same
user: decks, layout scripts, and a long list of PDK lessons. Its `pathfinder/` spec
(Kelvin bus + scan switch matrix) is close to this repo's region A.
