# GF180MCU Characterization Chip — Implementation Plan

Goal: an open, fully generated characterization die for GF180MCU, modelled on
the Google / NIST / U-Michigan sky130 MPW-5 test tile, but larger. **It must be
measurable without a probe card**, using packaged (chip-on-board) parts, ordinary
SMUs, and optionally a manual needle probe station. Data should be comparable to
the sky130 NIST dataset and usable to check the open gf180mcu models at room
temperature and cryogenic temperatures.

Revision 2. Changes after review:
- No probe card exists, so packaged access through a switch matrix is now the
  main architecture.
- Pads can be placed anywhere.
- Structures already covered by RLCM are skipped (section 4).
- The antenna/ESD approach is decided (section 6).

---

## 1. What the reference chip is

Findings from the MPW-5 design (`msaligane/openfasoc_cryo_caravel`, extracted
netlist `netgen/user_analog_project_wrapper.spice`) and the Google raw-data docs
(`docs/sky130-testtile-open/`):

- **It is a probe-card tile.** The test block `cryo_top` has no ports. Caravel
  was only the carrier. There are 1,400+ pads of 40 µm on a 60 × 80 µm grid,
  each device sits between two pad rows, and a two-row probe card lands on a
  row at a time. **We cannot copy this access method.** We copy the structure
  list instead.
- **Structure list:**
  - 416 transistors in per-flavor W × L grids (W ≈ 0.42–7 µm, L ≈ Lmin–20 µm,
    plus 30 µm wide/long devices). Each column shares a gate pad; neighbouring
    devices share source/drain pads; bulk goes to substrate. 16 more
    transistors have fully separate pads.
  - MOS caps in pairs: large-area plates plus finger structures, which separate
    the area and overlap/perimeter components.
  - MIM cap arrays.
  - Area/perimeter diodes of each junction type.
  - Poly resistors at two widths.
  - Line and via chains.
  - 24 ring oscillators, one per standard-cell library. Each comes from
    OpenFASOC `cryo-gen`: an enable NAND, N inverters and a divider.
- **NIST pptx/xlsx specs.** Neither of us could download them; the record moved
  to mds2-3196. **This does not block us.** The structure list above comes from
  the extracted netlist, and the test conditions in section 7 follow standard
  practice. If the files appear later, compare them against
  `manifest/structures.xlsx`.

---

## 2. Architecture

Without a probe card, every structure needs either a path to a **bond pad**
(measured in the chip-on-board package, on the bench or in a cryostat) or a
**large in-core pad** a hand-placed needle can hit. One full slot holds four
regions:

| Region | Share of core | What | Access |
|---|---|---|---|
| **A. Addressable DUT array** | ~60% | ~1,000+ transistor sites (all flavors, W × L grid, several copies of each for mismatch statistics), plus Kelvin resistors and line/via chains | Through a switch matrix to 2 Kelvin measurement channels on frame pads |
| **B. Direct-pin structures** | ~10% | Structures that switches or package would spoil: reference transistors of each flavor, large MOS caps, diode leakage, high-current devices, on-die thermometers | Wired straight to frame pads, no switches |
| **C. Manual-probe field** | ~10% | Copies of key structures (isolated 4-terminal transistors, Kelvin resistors, diodes) with 80 µm pads on ≥150 µm pitch | Any manual needle probe station, room temperature or cryogenic. Also calibrates region A |
| **D. Ring oscillators, CBCM, control logic** | ~20% | ROs for each GF180 std-cell library, charge-based capacitance (CBCM) cells, scan chain / address decoder | Frame pads (digital) |

This works with the standard wafer.space chip-on-board package, so anyone with
two SMUs, a microcontroller and a cryostat or LN₂/LHe dip-stick can contribute
data. Region C covers labs that do have a manual probe station.

**Target:** the wafer.space GF180MCU **full slot (1x1)**, 3.93 × 5.12 mm. That
gives about 12.9 mm² of core, 56 signal pads and 18 power pads. Use the
standard frame so the standard chip-on-board boards fit. The slot is already
paid for by a sponsor, and the deliverable is the design. The second die in
[dies/fpga/PLAN.md](../fpga/PLAN.md) is also a full slot.

### 2.1 Region A: addressable array (main design effort)

- **Hierarchy.** Device site → column bus → bank bus → frame pads.
  - Each site has switches only on the terminals that differ between devices:
    gate and drain, each with a force switch and a sense switch.
  - Source and bulk are shared per bank, with their own Kelvin lines.
  - A row/column address decoder (std cells) selects one site per channel.
- **Kelvin connection.** Force and sense take separate switches and buses. The
  sense path carries almost no current, so switch resistance and bus IR drop
  drop out of the voltage the device sees. Force switches are sized for about
  10 mA. Devices that need more current go to region B.
- **Switches.** 6 V thick-oxide transmission gates driven from 5 V logic, so
  0–5 V passes for every device flavor. Use the T-switch form (two series
  switches with the midpoint pulled to the park voltage when off) to cut
  leakage into the bus. Full 6 V testing of the 6 V devices happens in
  regions B and C.
  > **Decided 2026-11-21 (section 10, D3–D14):** the midpoint and the bus-side
  > pfets' nwell follow **guards** at the bus voltage (split into mid and well nets), not the park voltage
  > (≈180× lower leakage, [sim/tswitch/README.md](sim/tswitch/README.md));
  > unselected DUTs park to their own source line; 1 mA array limit.
- **Unselected devices are parked.** Their gate and drain are switched to
  `VPARK_G` / `VPARK_D` (normally 0 V) so no gate floats.
- **Leakage handling.**
  - The hierarchy means a bus sees about √N off switches instead of N.
  - Every column has an **empty site**: the same switches, no device. Measuring
    it gives the background current to subtract.
  - At room temperature the expected floor is about 1–10 pA. At 77 K and 4 K it
    falls by orders of magnitude.
- **Two independent channels** (A1 and A2). One can measure nFETs while the
  other measures pFETs, or the pair can measure matched devices.
- **Self-test.** The scan chain shifts back out on `SDO` (loopback check). One
  site per bank holds a known resistor, to check the switch path at every
  temperature.

### 2.2 Pin budget (56 signal pads)

| Function | Pins |
|---|---|
| Channel A1 + A2: G, D, S, B × force/sense | 16 |
| `VPARK_G`, `VPARK_D` | 2 |
| Control: `SCLK`, `SDI`, `SDO`, `LATCH`, `RSTn` | 5 |
| RO outputs (2, via digital mux) + RO supplies per library group (4) | 6 |
| CBCM: 2 non-overlapping clocks + 2 current pins | 4 |
| Region B direct structures, including 2 thermometers | 23 |

Power pads carry the 5 V digital supply for the logic and switches.

---

## 3. Device inventory: sky130 MPW-5 → GF180MCU

GF180 names follow open_pdks `gf180mcu_fd_pr`. Confirm minimum dimensions
against the PDK docs. The region column says where each structure goes (A/B/C/D).

| MPW-5 structure | GF180MCU equivalent(s) | Region | Notes |
|---|---|---|---|
| nfet/pfet_01v8 W×L arrays | `nfet_03v3`, `pfet_03v3` | A (+ refs in B, C) | Lmin 0.28 µm. W {0.22…10}, L {0.28, 0.35, 0.5, 1, 2, 5, 10, 20}. Several copies each. |
| nfet/pfet_01v8_lvt | — (no LVT in gf180mcu) | — | Drop. Optionally `_dss` variants. |
| nfet/pfet_g5v0d10v5 | `nfet_06v0`, `pfet_06v0` | A (0–5 V), B/C (full 6 V) | DUALGATE thick oxide. Lmin ≈0.7 / 0.5 µm. |
| nfet_03v3_nvt | `nfet_06v0_nvt` (native) | A + C | Lmin ≈1.8 µm. Vt is near 0 V, so a 0 V gate doesn't turn it off. When unselected, its drain is parked at the source voltage, so no current flows anyway. |
| — | `nfet_10v0_asym`, `pfet_10v0_asym` (LDMOS) | C | New for gf180; a small set. Needle access only: a 10 V drain is beyond the switches and the 5 V frame. |
| isofets | Isolated 4-terminal versions of every flavor, plus nfet in DNWELL / LVPWELL | C (+ refs in B) | The switch-free reference set. |
| moscap / moscapovl | `cap_nmos/pmos_03v3`, `_06v0`, `_b` (varactor) | B (large area, LCR meter) + D (finger/overlap structures via CBCM) | |
| areamimc / mimcap arrays | **Mostly skipped**: RLCM covers MIM (section 4) | D (optional) | Optional: a few small perimeter-ratio MIM cells on CBCM to separate fringe capacitance. Cut freely. |
| areadiode | `diode_nd2ps_03v3/06v0`, `pd2nw_03v3/06v0`, `nw2ps`, `pw2dw`, `dw2ps`, `sc_diode` (Schottky) | B + C | Reverse leakage is too small to measure through switches. Area + perimeter pairs. |
| prres | `ppolyf_u`, `npolyf_u`, `ppolyf_s`, `npolyf_s`, `ppolyf_u_1k/2k/3k(_6p0)`, `nplus_u/s`, `pplus_u/s`, nwell R | A (Kelvin) + C | Widths {min, 2×, 10×}. |
| — | `vpnp_10x10/5x5/0p42x*`, `vnpn_10x10/5x5/0p54x*` | B + C | Gummel plots. BJT behaviour at cryogenic temperatures is poorly known. |
| line / via chains | M1–M5 serpentine/comb, contact chains (poly/N+/P+), via1–via4 chains, Greek cross / van der Pauw | A (Kelvin) | Sheet R, contact R, opens/shorts. |
| ROs (hd/hs/hvl + OSU) | `gf180mcu_fd_sc_mcu7t5v0`, `mcu9t5v0` (3.3 V and 5 V), `gf180mcu_osu_sc_9T/12T` | D | Same NAND + inverters + divider. |
| — | **On-die thermometers**: diode-connected `vpnp` + Metal1 serpentine resistor | B | Gives true die temperature in a cryostat. The metal resistor stays usable down to ~20 K, where the diode becomes non-linear. |
| — (optional) | eFuse, small SRAM macro | — | Stretch goals. |

---

## 4. Overlap with RLCM (skip these)

`EngGhaith/RLCM-Test-Passives-For-GF180MCUD` (Ghaith Al Sabagh, JKU Linz) is on
wafer.space Run 2 (G802): half slot, chip-on-board, silicon expected Nov 2026.
It is entirely **RF passives**, measured with S-parameters on GSSG/GSSSG launches:

| RLCM structure | Our plan |
|---|---|
| MIM caps, 100 × 100 µm and 54 × 25 µm (Metal4–Metal5) | **Skip.** Use RLCM's MIM data. At most, a few small perimeter-ratio cells (optional). |
| Spiral inductors (2 and 4 turns), symmetric inductor with centre tap, 1- and 2-turn transformers | **Skip.** Not in our scope. |
| RF open / joined / thru launches for de-embedding | **Skip.** We have no RF structures. |

RLCM also documents what the process looks like on wafer.space, which answers
two earlier questions:
- `gf180mcuD`: 5 metals with a thick Metal5 (11 kÅ, about 0.04 Ω/sq), MIM between
  Metal4 and Metal5.
- Pad openings on GDS 37/0. Standard frame pads.

Everything in section 3 except MIM is DC/low-frequency device data RLCM does
not cover, so there is no other overlap.

---

## 5. Tooling and generator architecture

Principle: **one Python generator is the single source of truth**. Every
structure emits four things together, so the pin map, address map and spec
sheet cannot drift from the GDS:

1. A GDS cell.
2. A reference SPICE netlist.
3. Manifest rows: address or pad → terminal → device, W/L/m, flavor, tests,
   bias limits.
4. Expected curves simulated with the gf180 models.

```
gf803_charz/
  pdk/               # pinned open_pdks / ciel version for gf180mcuD
  gen/
    pdk_ext/         # glayout gf180_mapped extensions (6V, nvt, LDMOS, resistors, BJTs, diodes)
    pads.py          # in-core manual-probe pad cell (+ gate diode), frame-pad hookup
    structures/      # fet, isofet, moscap, diode, resistor, bjt, linevia, thermometer, cbcm
    array/           # region A: site cell, T-switch, column/bank bus, decoder, tiler
    ro/              # cryo-gen port: Verilog template + LibreLane config per std-cell lib
    floorplan.py     # places regions A–D, emits top GDS + manifest
  manifest/          # generated: structures.xlsx, addressmap.csv, pinmap.csv, plots
  verify/            # KLayout DRC, LVS, antenna, density, manifest check, CI
  sim/               # ngspice: expected curves, switch leakage/R_on vs temperature
  hw/                # adapter PCB for the CoB board, MCU firmware for the scan chain
  measure/           # Python instrument drivers + test sequences -> .mdm/.csv
  data/              # released data (Google raw-data naming)
  librelane/         # wafer.space template integration
```

**Glayout extensions.** Glayout's `gf180_mapped` only maps `nfet_03v3`,
`pfet_03v3` and `mimcap_1p0fF`. To add:
- DUALGATE handling for 6 V devices.
- The native-implant layer for NVT.
- Diodes, BJTs (reuse the open_pdks fixed cells), poly/diffusion resistors and
  MOS caps.
- A port of the archived gdsfactory line/via-chain scripts.

**Region A generator.**
- The site and switch cells are hand-checked once, then tiled by the generator.
- The decoder and scan chain are hardened with LibreLane from Verilog.
- Leakage and R_on of the T-switch are simulated at all model corners before
  tiling. At 77 K and 4 K there are no models, so build in margin: about 2×
  gate overdrive and switch W.

**Ring oscillators.** Port `cryo-gen` (`cryo_ro.v`, `divider.v`, technology
neutral) to LibreLane with the gf180 std-cell libraries. Choose the inverter
count so the divided output stays under about 10 MHz, which survives package,
cable and cryostat wiring.

**Verification CI.**
- KLayout gf180mcu DRC, including antenna and density.
- LVS for each structure and for the array.
- Manifest consistency check.
- A behavioural sim of the scan chain/decoder (cocotb) against
  `addressmap.csv`.
- The wafer.space precheck before submission.

---

## 6. Antenna and ESD protection (decided)

Antenna rules matter during manufacturing: while a metal layer is etched, a big
piece of metal attached to a tiny gate collects charge and can damage the gate
oxide.

- **Region A devices need no extra diode.** Every gate connects to switch
  diffusions, which drain that charge. Bus pads use the frame's analog I/O cell
  with its standard ESD. Its leakage shows up in the empty-site measurement and
  is subtracted.
- **Region B/C small-gate devices.** One minimum-size reverse-biased N+/P-sub
  diode sits on the gate pad: `diode_nd2ps_03v3` for 3.3 V gates,
  `diode_nd2ps_06v0` for 6 V gates. Size it to just pass the antenna ratio.
  Each die also gets one **diode-only pad** so its leakage can be measured and
  subtracted.
  - Measurement constraint: these gates must stay above about −0.3 V relative
    to the substrate, or the diode turns on.
  - pFETs are measured with source/nwell at +VDD and gate swept 0 → VDD, so the
    gate never goes negative. This is the normal method anyway.
- **Large-area MOS caps get no diode.** Their gate area is large enough to pass
  the antenna rule without one. This keeps accumulation-region CV (negative
  gate) possible.
- **Frame pads.** Use standard wafer.space I/O cells: analog pads for analog
  signals, normal digital pads for the control pins.

---

## 7. Measurement and data plan

**Equipment.** The minimum kit works in many labs:
- 2–4 SMU channels (any Keithley 24xx/26xx, Keysight B29xx, or similar).
- An LCR meter.
- A frequency counter or an oscilloscope.
- A microcontroller board (RP2040-class) running the scan chain.

A small **adapter PCB** (in `hw/`) mates with the wafer.space chip-on-board
board. It uses triax/guarded routing for the four Kelvin pairs and has an
on-board thermometer socket.

**Temperatures.**
1. 300 K on the bench first, to validate against the gf180mcu BSIM4 models.
2. 77 K by LN₂ dip.
3. 4 K by LHe dip-stick or cryocooler.
4. Optionally 125 °C on a hotplate.

On-die thermometers give the true temperature.

**Tests:**
- **Transistors.** Id–Vg in linear and saturation regions, Id–Vd families, gate
  leakage. Extract Vt, subthreshold slope, DIBL and mobility, plus mismatch
  statistics from the repeated sites.
- **Capacitance.** CV on large caps with the LCR meter through the package,
  subtracting an open-pad structure. Small caps by CBCM.
- **Others.** Diode IV; Kelvin R vs T for resistors and line/via chains; BJT
  Gummel plots; RO frequency and supply current vs VDD.

**Output format.** Mirror the Google raw-data repo: `.mdm` files named
`<device>_w<W>_l<L>_m<M>(<die>_<site>_<TEST>).mdm`, so its notebooks work.
Also ship flat CSV/Parquet plus the manifest.

---

## 8. Phased plan

| Phase | Deliverables | Exit criteria |
|---|---|---|
| **0. Align** (2 wk) | Structure list frozen. Slot/run chosen. Pin budget agreed. | `manifest/structures.xlsx` v0 signed off. |
| **1. Infrastructure** (3–4 wk) | Pinned PDK, glayout extensions, pad cells, DRC/LVS/manifest CI. | One nfet_03v3 reference structure (region B/C) clean. |
| **2. Region A core** (5–6 wk) | Site cell, T-switch, buses, decoder, tiler. Leakage/R_on sims. | 8 × 8 test array LVS-clean. Simulated background current < 10 pA at 300 K. |
| **3. Structure generators** (4–6 wk, parallel with 2) | Everything in section 3 for regions B/C/D, plus expected-curve sims. | Every structure DRC/LVS-clean in isolation. |
| **4. ROs + CBCM** (2–3 wk, parallel) | cryo-gen on gf180 libraries, CBCM cells. | Post-layout frequencies and CBCM currents in the manifest. |
| **5. Assembly + signoff** (2–3 wk) | Floorplan, fill, full-chip DRC/LVS, cocotb address test, precheck. | Precheck passes. Tapeout. |
| **6. Bench kit** (during fab) | Adapter PCB, MCU firmware, Python drivers, test sequences run against simulated data. | A dry run produces correctly named data files. |
| **7. Bring-up + data** (post-fab) | Scan-chain loopback, then 300 K, 77 K and 4 K campaigns. Public release. | Data plus model-vs-measurement report published. |

---

## 9. Decisions and remaining risks

**Resolved**

1. **NIST spec files.** Unavailable. Not blocking, because the structure list is
   reconstructed from the netlist (section 1).
2. **Pads.** Any pad type and location is allowed. Used for the region C
   in-core probe pads.
3. **Probe card.** None available. The design needs only packaged parts and
   optionally manual needles (section 2).
4. **Antenna/ESD.** Decided in section 6.
5. **Fill.** Standard fill. Expected-curve sims include extracted fill
   parasitics where they matter.
6. **RLCM overlap.** MIM and RF structures skipped (section 4).

**Remaining risks**

- **Cryogenic operation of the chip's own circuits.** Devices behave differently
  at 77 K and especially 4 K:
  - Lightly doped resistors and wells "freeze out": the dopants stop supplying
    carriers, so resistance rises sharply.
  - BJT gain collapses.
  - Transistors get higher Vt and can show "kink" jumps in their curves.

  On the devices under test, those effects are the results we want. Two
  practical consequences:
  - Measurement scripts need current limits and wide ranges, so a device that
    suddenly conducts or blocks doesn't damage anything or saturate a reading.
  - **The helper circuits (switches, decoder, dividers) must keep working at
    4 K.** They therefore use only MOS transistors and metal: no poly/well
    resistors and no BJTs. They get extra gate overdrive, and their operation
    is confirmed by the scan loopback and the known-resistor site.

  CMOS logic is already shown to work at 4 K on sky130, so this is manageable.
  It is still the main reason for the self-test features.
- **Switch leakage at room temperature** limits subthreshold and leakage data
  measured through region A. That is why regions B/C exist.
- **Package and cable capacitance** limits direct CV on small structures. CBCM
  handles those.
- **Scope.** If area or time is short, cut in this order: optional MIM cells,
  LDMOS, region C size, RO library count. Region A and the thermometers are
  the core of the chip.

---

## 10. Decision log

Decisions made during design, newest last. Each says what was decided, why, and where the
evidence is. The user asked (2026-11-21) for decisions to be made and recorded rather than
waited on; overturn any of them by editing this table and the sections it points to.

| # | Date | Decision | Why / evidence |
|---|---|---|---|
| D1 | 2026-11-21 | **Tooling:** Docker (`eda` = LibreLane 3.1.0.dev2 image, `spice` = ngspice), PDK open_pdks `792ef670` gf180mcuD (same pin as the wafer.space template and bldc_driver). The foundry KLayout DRC/LVS decks are the signoff authority. | One toolchain for both dies; decks match what bldc_driver signed off with. `README.md`, `CLAUDE.md`. |
| D2 | 2026-11-21 | **Device layout comes from our own generator** (`charzlib/cells/mosfet.py`), not glayout and not the PDK's PCells. Replaces section 5's "glayout extensions". | Magic PCells fail M1.2a below L = 0.40; the PDK KLayout cells put contacts off-grid. Ours: 212/212 devices of the full W × L grid DRC-clean + LVS-match (`python3 -m charzlib.tests.fet_signoff --full`). |
| D3 | 2026-11-21 | **Switch = guarded T-switch with a bootstrapped well:** bus-side TG → midpoint → DUT-side TG; when off, a small TG pulls the midpoint to a **guard** that follows the bus, and every bus-side pfet's nwell sits on that guard. DUT-side pfets keep a VDD well. Supersedes section 2.1's "midpoint to park". | Per 25/50 µm switch at 27 °C, worst corner: 15.3 pA (TG or park-T) → 0.086 pA with a 1 mV guard error. `sim/tswitch/README.md`. A DUT-side well on the guard would forward-bias when a pFET bank's source is high, so it stays at VDD; its leakage is removed by empty-site subtraction. |
| D4 | 2026-11-21 | Guard pins: see D11 (the count did not change; what the D guard follows did). | |
| D5 | 2026-11-21 | **Unselected DUTs park to their own source line** (gate and drain, through small TGs), not to `VPARK_G`/`VPARK_D`. The two VPARK pins are dropped. | Parking a pFET gate at 0 V turns it **on** and it conducts from the shared source into its parked drain. With Vgs = Vds = 0 no flavor conducts, including the native nfet. The selected site's off park switch leaks into its DUT node; the empty site has the same switch, so subtraction removes it. |
| D6 | 2026-11-21 | **Array current limit 1 mA** (was 10 mA). Larger currents go to region B. | Force path = column T + site T = 2 × 156 + 2 × 311 Ω = 0.93 kΩ worst corner at 27 °C; at 1 mA that is 0.93 V of the 0–5 V window. Kelvin sense removes it from the reading, not from the headroom. |
| D7 | 2026-11-21 | **Channel split:** A1 = n-type DUTs (nfet_03v3, nfet_06v0, nvt) plus resistors and line/via chains; A2 = p-type DUTs. Each channel is **32 columns × 16 sites = 512 sites** (1,024 total), with one **empty** and one **reference** site per column (896 DUT sites). | Bulk differs by type (substrate vs nwell), so a channel per type keeps B a single net. Two-level hierarchy keeps the off-switch count on any bus at 15 (site) + 31 (column). |
| D8 | 2026-11-21 | **Switch sizes (nfet/pfet W, minimum L):** site D-force 25/50 µm; column D-force 50/100 µm; every gate and sense switch 2/4 µm; midpoint pull and park TGs 2/4 µm. | Floor, worst corner, 27 °C, 1 mV guard: 15 × 0.086 + 31 × 0.17 ≈ 6.6 pA (typical corner ≈ 0.4 pA), inside the 1–10 pA target. Ron per D6. |
| D9 | 2026-11-21 | **Gate is not Kelvin on chip:** one T-switch per site on G (G carries no DC current). D has a force T and a sense T. The G force/sense pins join at the channel bus. **S is hard-wired** per channel (mesh), with a switched S-sense line per column; B is the substrate (A1) or the common pFET nwell net (A2), with force/sense pins. | Saves one T per site. The remaining S IR drop inside a column is computed from extraction and listed per site in the manifest, and the reference site measures it. |
| D10 | 2026-11-21 | ~~Pin budget with 4 guards, region B = 21~~ superseded by D13. | |
| D11 | 2026-11-21 | **Guards: G and D per channel (4 pins).** G follows the gate pin; **D = max(force pin, sense pin)**, both from ≤1 mV buffers on the adapter board. Bus-side pfet wells and off midpoints go to their terminal's guard. | Column simulation (`sim/column/README.md`). A D guard from the sense line alone sits I×Ron below the force bus, forward-biases the bus-side pfet junctions and the SMU counts it: 5 % error at 1 mA (27 °C ss), 169× at 125 °C, 150 mA out of the guard. max(force, sense) is the highest point of the force path in either current direction: worst error 0.12 % (A1) / 0.15 % (A2) at 27 and 125 °C. A split guard (mid = force pin, well = max) was tried and is no better; it was briefly adopted on a misattributed A2 failure that was really D15. |
| D12 | 2026-11-21 | **Park TGs minimum size: 0.36/0.36 µm, L = 1 µm** (simulated at 0.3/0.3; 0.36 keeps every switch device strapped without a dogbone, so one TG layout serves all sizes). | They only hold a node. Gate-leak floor 1.8 → 1.3 pA at 0.3 µm. `charzlib/cells/switch.py`: all four TG sizes DRC-clean + LVS-match (`python3 -m charzlib.tests.switch_signoff`). |
| D13 | 2026-11-21 | **Pin budget (56):** channels G/D/S/B × F/S = 16, guards = 4, control = 5, RO = 6, CBCM = 4, **region B = 21** (was 23). Supersedes section 2.2. | D5 (VPARK pins dropped) + D11. |
| D14 | 2026-11-21 | **Background current is removed by empty-site subtraction, not designed to zero.** Simulated background with an empty site selected, 27 °C, all 5 corners: A1 ≤ 3.7 pA, A2 ≤ 9.9 pA (at 125 °C: up to 0.3 nA / 2 nA). | The largest term is the selected site's own ON switches (DUT-side pfets in VDD wells, reverse-biased by VDD − Vd). The empty site has identical switches at identical bias, so it measures exactly that. |
| D15 | 2026-11-21 | **Every force-path node stays inside 0.3–4.7 V.** A2 (pFET) runs with source/bulk at **VS = 4.6 V**, so a 3.3 V pFET at full \|Vds\| ends at Vd = 1.3 V. The measurement software checks I × Ron_max (from the manifest) against the margin before each point. | With VS = 3.3 V the A2 force pin went to −0.27 V at 1 mA and forward-biased the nfet switch junctions to substrate: 0.36 % error at 27 °C, 41 % at 125 °C. With 4.6 V the force pin stays at 0.88–1.30 V and the error is 0.15 %. A1 force pin: 3.30–3.97 V at 1 mA. 6 V devices at full 5 V Vds can only be measured at low current in the array; region B/C cover them. |
| D16 | 2026-11-21 | **Per-site select = our own NAND2 + inverter in 6 V devices** (`charzlib/cells/logic.py` `AndSelect`, nfet_06v0 1/0.7, pfet_06v0 2/0.55): ENB = NAND(ROW, COL), EN = NOT ENB. Every unselected site is parked, including sites of the selected row in unselected columns. *Revised the same day from `nand2_1` + `inv_1` standard cells.* | Row-only select would leave those DUTs with floating gates. The std cells' pins are too tight for via stacks (A1/A2 0.6 µm apart; a via pad on A2 sits 0.22 µm from A1 against M1.2a 0.23) and they bring 5 V devices with their own marker rules into the 6 V switch area. Our cell: 6 devices, DRC-clean + LVS-match on the first run, same thick oxide as the switches (good at 4 K), ~2 % of the site budget. |
| D17 | 2026-11-21 | **Region A metal plan.** M1/M2: inside cells. M3: horizontal — cell tracks, and one ROW line per site row in a band at the bottom of the site. M4: vertical — in-cell stubs, and in each column's spine the low-current lines (G bus, DS bus, B, G guard, D guard, COL select). M5: vertical, in the spine — DF force bus, S rail, VDD, VSS (thick top metal for the current carriers). Spine at each column's left edge; site tracks run left into it. | The switch cells already use M1/M2 inside and M3/M4 for their own routing, so global wiring has to cross them on separate layers and bands. M5 (≈0.04 Ω/sq per RLCM) keeps the 1 mA force path's bus drop small. |
| D18 | 2026-11-21 | **Site area budget ≈ 7,500 µm²** (60 % of the core over 1,024 sites). Measured cells: T-switch 2/4 = 425 µm², 25/50 = 878 µm², TG park = 26 µm², select logic ≈ 29 µm²; per site ≈ 1,800 µm² of cells before the DUT and routing. | `python3 -m charzlib.tests.switch_signoff` (7/7 cells DRC-clean + LVS-match). |
| D19 | 2026-11-21 | **A1 (nFET) DUT bulk ties to VSS in the site; the B line serves only A2's pFET nwells.** The A1 channel's B force/sense pins are substrate Kelvin taps. | The substrate under an nFET DUT is the same node as every switch nfet's VSS tap; LVS sees them as one net, and so does the silicon. Back-biased nFETs need DNWELL isolation and belong to region C. |
| D20 | 2026-11-21 | **Region A site cell is drawn and tiles.** 92.6 µm wide (22 µm of it the column spine) × 68 µm (empty) to 86 µm (10 µm-wide DUT); an array uses one fixed tile height (`Site(height=...)`). 1,024 sites at ~90 µm tall ≈ 8.5 mm², over D18's 7.7 mm² budget by ~10 %. | `dies/matrix/gen/site_signoff.py`: empty, nfet_03v3 0.22/0.28 (dogbone), pfet_03v3 10/0.28, nfet_06v0 1/0.7 — all DRC-clean + LVS-match. `tile_signoff.py`: 3 × 2 patch at 90 µm, seams DRC-clean, spines and ROW bands join (LVS). Shrink options, in order: mirror adjacent columns to share one spine; stack the three TGs of each T-switch in two rows instead of one (the 25/50 T is 62 µm long); trim the site count per channel. Decide when the floorplan is drawn. |

| D21 | 2026-11-25 | **Standard 1x1 pad ring (user, 2026-11-25), signal pads changed to `asig_5p0` where needed, and DVDD = 5 V on this die.** Every 0–5 V node in D6/D15 reaches a pad, and `asig_5p0` clamps its pad to DVDD (`diode_pd2nw_06v0`, PDK CDL), so DVDD must sit at or above the highest analog voltage. The control pins (SCLK, SDI, LATCH, RSTn in; SDO out) then switch at 5 V levels; the adapter board level-shifts them for a 3.3 V MCU. | Found while planning the FPGA die (dies/fpga/PLAN.md F2), whose tester forces DVDD = 3.3 V and so limits that die to 0–3.3 V. The template README allows any signal-pad type in the standard ring as long as pad count, positions and power pads are unchanged. Pin count: D13's 41 analog pins fit in the 54 non-clock signal pads. |
