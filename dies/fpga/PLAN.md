# FPGA-native characterization die — plan

A second GF180MCU characterization die, separate from the bench chip in
[the matrix die plan](../matrix/PLAN.md) (packaged, measured with SMUs). It is built to be measured
on a cheap FPGA tester, with no SMUs and no probes. The die carries its own measurement circuits, the FPGA counts,
and a PC (and an LLM agent) drives the experiments.

Decisions so far (2026-11-21):

| Question | Answer |
|---|---|
| Tester | The mezzanine tester, `lga_tests/breakouts/mezz70-ice40-tester`, modified as needed |
| Relation to PLAN.md | A separate die |
| Temperature | Room temperature only |
| Slot | Full slot (1 × 1), like PLAN.md. The slots are already paid for by a sponsor, who wants the designs |
| Budget | Die cost is not a constraint. Keep the tester parts cheap |
| Hardware on hand | None. The tester, gateware and software are all built to suit |

---

## 1. What the tester gives, and what follows from it

The mezzanine tester as drawn (`lga_tests/docs/test_harness.html`, part 1):

- 56 signal contacts, each through 100 Ω to an iCE40HX4K-TQ144 pin, all at 3.3 V.
- Two switched 3.3 V rails (core, I/O), each with an INA226 on a 0.5 Ω shunt
  (5 µA steps).
- An FT2232H: channel A programs the flash, channel B is a FIFO to the PC
  (about 8 MB/s).
- No measurement unit on any pin, no variable supply.

**Consequence:** a pin cannot measure a transistor. So the die turns every
analog quantity into a **frequency or a period**, and the FPGA counts it. The
pins carry configuration, addresses and readout lanes, not DUT terminals. The
number of DUTs is then set by die area, not pin count.

A few analog pads are still worth having, to bias the arrays and to calibrate
the on-chip measurements against an external meter. Section 6 adds a small
analog front end to the tester for that.

---

## 2. Slot: 1 × 1 (full slot)

Every wafer.space slot offers the same 56 signal pads on the mezzanine COB.
They differ in core area and in how many of the 56 pads are analog
(`gf180mcu-project-template/librelane/slots/*.yaml`):

| Slot | Core (µm) | Core area | Digital pads | Analog pads (`asig_5p0`) |
|---|---|---|---|---|
| **1 × 1** | 3048 × 4238 | **12.9 mm²** | 54 (clk, rst_n, 40 bidir, 12 input) | 2 |
| 0.5 × 1 | 1052 × 4238 | 4.5 mm² | 50 (clk, rst_n, 44 bidir, 4 input) | 6 |
| 1 × 0.5 | 3048 × 1647 | 5.0 mm² | 52 (clk, rst_n, 46 bidir, 4 input) | 4 |

**Decision: 1 × 1.** Both dies in this repo are full slots. The slots are
already paid for by a sponsor, and the deliverable is the designs, so die cost
does not drive the choice. The full slot gives about 3.5× the array area of a
half slot.

The 1 × 1 frame has only two analog pads, and the design needs six (section 3).
Four of the twelve input-only pads, `inputs[8..11]` at the top of the west
edge, are therefore built as `asig_5p0` instead. Pad types and positions are
ours to choose on wafer.space. After the swap the die has 50 digital pads,
the same count the tester's FPGA already serves, and 6 analog pads.

---

## 3. Pin plan (1 × 1)

The 1 × 1 padring (`slot_1x1.yaml`) puts `clk`, `rst_n` and `bidir[0..13]` on
the **south** edge, `bidir[14..25]` on the **east** edge, the two analog pads
and `bidir[26..39]` on the **north** edge, and the twelve input-only pads on
the **west** edge. Configuration enters at the south-west, next to the config
spine. The bias buses enter at both ends of the north header: AVDD, VG, VD and
VS at the north-west (the swapped pads), FORCE and SENSE at the north-east.
The lanes leave south, east and north.

| Pads | Edge | Count | Use |
|---|---|---|---|
| `clk_pad` | S | 1 | Reference clock from the FPGA (from the tester's TCXO). Times the on-die gates and the CBCM clock phases |
| `rst_n_pad` | S | 1 | Reset |
| `inputs[0..3]` | W | 4 | SCK, MOSI, CS_N, SYNC (the start pulse for every lane at once) |
| `inputs[4..7]` | W | 4 | Spare inputs (mode straps, or swap them to `bidir` for four more lanes) |
| `bidir[0..1]` | S | 2 | MISO (config readback, ID, status), ALERT |
| `bidir[2..13]` | S | 12 | **Lane outputs L0–L11** |
| `bidir[14..15]` | E | 2 | Hard loopback pair A: pad tied to pad in metal, buffers off by default |
| `bidir[16..23]` | E | 8 | **Lane outputs L12–L19** |
| `bidir[24..25]` | E | 2 | Undivided RO output, comparator debug |
| `bidir[26..27]` | N | 2 | Hard loopback pair B (a different edge from pair A) |
| `bidir[28..39]` | N | 12 | **Lane outputs L20–L31** (L20 on `bidir[39]` … L31 on `bidir[28]`) |
| `analog[0]` FORCE | N | 1 | Analog bus to the tester's SMU (a native frame analog pad) |
| `analog[1]` SENSE | N | 1 | Kelvin sense of the analog bus (next to FORCE) |
| `analog[2]` AVDD | W | 1 | 4.5 V analog supply for the measurement engines (in place of `inputs[11]`) |
| `analog[3]` VG | W | 1 | Gate bias bus, tester DAC (in place of `inputs[10]`) |
| `analog[4]` VD | W | 1 | Drain bias reference, tester DAC (in place of `inputs[9]`) |
| `analog[5]` VS | W | 1 | pFET source bias / RO supply, buffered on the tester and current-monitored (in place of `inputs[8]`) |

All 40 `bidir` pads are used. Every engine sits at the east end of its stripe.
A lane output is a logic-level square wave (≤ 20 MHz), so it can be routed
from the engine round the core edge to its pad. The lanes are numbered in
padring order, so no two of these routes cross.

---

## 4. Die architecture

### 4.1 Floorplan

```
 AVDD VG VD VS (NW)                          FORCE SENSE (NE)
 ┌────────────────────── 3048 µm ──────────────────────┐
 │ bias header: AVDD VG VD VS FORCE SENSE              │
 ├─────────────────────────────────────────────┬───────┤
 │ lane 31  array ............................ │ E     │  ┐ L20–L31 → north pads
 ├─────────────────────────────────────────────┼───────┤  │
 │   ⋮                                         │  ⋮    │  │ 32 stripes, ~118 µm pitch
 ├─────────────────────────────────────────────┼───────┤  │ E = the lane's engine
 │ lane 12  array ............................ │ E     │  │   (~150 × 106 µm, analog, glayout)
 ├─────────────────────────────────────────────┼───────┤  │ array = addressable DUT sites
 │   ⋮                                         │  ⋮    │  │   (~2,880 × 106 µm)
 ├─────────────────────────────────────────────┼───────┤  │ L12–L19 → east pads
 │ lane 0   array ............................ │ E     │  ┘ L0–L11  → south pads
 ├─────────────────────────────────────────────┴───────┤
 │ config spine: SPI regs, lane address decode,        │  ~0.7 mm²: digital
 │ prescalers, ID                                      │  (LibreLane, std cells)
 └─────────────────────────────────────────────────────┘
 SPI inputs on the west edge; clk, rst_n at the south-west; 4238 µm tall core
```

- **Lanes run in parallel.** All 32 lanes take the same bias step at the same
  time, each on a different DUT, and each reports on its own pin. Shared bias
  buses (VG, VD, VS) therefore need no per-lane DACs. For precision work one
  lane runs alone, so lanes cannot disturb each other's ground. The two modes
  give a direct check of that crosstalk.
- **Addressing.** An SPI write sets each lane's row/column address, engine
  range and mode. The selected site's terminals connect through thick-oxide
  (6 V) T-switches to the engine and to the shared bias buses. Gate and sense
  lines carry no current, so switch resistance does not matter on them.
- **Density estimate** (to be firmed up in layout). The array area per lane is
  about 305,000 µm², and a site is 200–600 µm² depending on the switch style.
  That gives **about 500–1,500 sites per lane, or roughly 16,000–49,000 DUT
  sites on the full slot**. MPW-5 has about 400 transistors on 1,400 probe pads.

### 4.2 The lane engine: an on-chip mini-SMU with frequency output

One engine design covers transistors, diodes, resistors and capacitors (CBCM):

- **Force.** A regulated cascode, an OTA driving a 6 V device, holds the DUT's
  drain at VD while the DUT current flows straight through it into the
  integrator. There is no current mirror, so there is no mirror gain error.
- **Measure.** An integrating MIM cap with a Schmitt comparator and a reset
  switch converts current to frequency: f = I / (C · ΔV). It has three ranges
  (0.1, 1 and 10 pF) and an on-chip ÷N prescaler for the lane pin.
- **Ranges,** with ΔV = 0.5 V: 1 pA on 0.1 pF gives 20 Hz, and 100 µA on 10 pF
  gives 20 MHz. The FPGA counts reciprocally against a 100 MHz time base, so
  slow signals still resolve finely. A 20 Hz signal measured over one period is
  50 ms, or 5 million ticks. The floor is set by the integrator node's own
  leakage, which the empty cells measure (section 5).
- **Polarity.** N-type engines sink current, for nFETs and diodes. P-type
  engines source current from VS, for pFETs. A lane is one or the other.
- **Modes:** DC force-V/measure-I (Id–Vg and Id–Vd sweeps, leakage, diode IV,
  R as V/I) and **CBCM** for capacitance. In CBCM the `clk_pad` phases drive a
  DUT/empty pair, and the engine measures the difference in charging current.
- **Self-test inputs.** Each engine can be switched onto an on-die reference
  (a poly R from VD, or a known MIM C under CBCM) and onto the FORCE/SENSE bus.
  This calibrates its gain and offset against the external SMU on every run.

**RO lanes** use a different engine: a mux tree over many small ring
oscillators, an enable, and a divider to the lane pin. Their supply is VS, so
delay vs VDD can be swept and the tester can measure RO current.

### 4.3 What goes in the 32 lanes (first cut)

| Lanes | Engine | Contents |
|---|---|---|
| 8 | N | `nfet_03v3`, `nfet_06v0`, `nfet_06v0_nvt`: W × L grid (as PLAN.md §3) plus many identical copies of 3–4 geometries for Pelgrom mismatch |
| 6 | P | `pfet_03v3`, `pfet_06v0`: the same |
| 2 | N/P | Isolated-well and DNWELL devices, plus `nfet/pfet_10v0_asym` up to the AVDD limit |
| 3 | N | Resistors (poly, diffusion, well, metal), contact and via chains (ratiometric against on-die reference R), and opens/shorts combs |
| 3 | N (CBCM) | MIM, MOS caps (area vs finger pairs), wire caps per metal layer, coupling caps |
| 2 | N | Diodes (area/perimeter pairs) and vpnp/vnpn BJTs (Gummel plots, β) |
| 4 | RO | Std-cell ROs per library (`mcu7t5v0`, `mcu9t5v0`) and cell type (INV, NAND2, NOR2, buffer, FF loop), wire/via-loaded ROs, RO pairs for mismatch, Vernier delay lines |
| 1 | mixed | Mismatch counts: SRAM-cell power-up states and latch offsets (pure digital readout) |
| 2 | N | Reference lane (known R and C, empty and short cells, PTAT sensors at the die's corners and middle) and a **sacrificial lane**: stress structures (HCI, oxide stress at high VD) that experiments may destroy |
| 1 | — | Spare, or a second reference lane at the far end of the die for gradients |

---

## 5. Characterizing the box (de-embedding)

Every number the chip reports passes through the COB, the receptacle, 100 Ω,
the FPGA pin and an on-die engine. The die includes standards to measure each
of those layers:

1. **Harness, per pin.**
   - Every digital pad can be configured as open (tristated), driven, or
     looped to a neighbour through the pad buffers. The FPGA times the decay
     of a released pin through its weak pull-up to get each pin's
     capacitance and leakage.
   - The two hard loopback pairs are a pure metal wire between two pads, with no
     buffer in the path. They measure the harness's round-trip delay and
     crosstalk, and the skew of every FPGA pin.
   - A daisy chain through the pads checks bonding continuity.
   - On the analog side: FORCE with every switch open measures the leakage of
     the pad, COB and tester path.
2. **Array, per site.** About one site in sixteen is a standard, placed in every
   row and column:
   - *empty*: switches and wiring, no DUT
   - *short*: the DUT replaced by metal
   - *reference*: a known poly R or MIM C

   Reported value = DUT − nearest empty. Spreading the standards across the die
   also maps gradients across it.
3. **Engine, per run.** Self-test against on-die references and against the
   external SMU through FORCE/SENSE (§4.2). Two engines of the same type in
   different lanes measuring the same reference separate engine error from DUT
   variation.
4. **Board and die.** Every die carries the same structures. Swapping COBs
   between testers separates board effects from die effects. Keep one
   "golden" COB as a reference.

---

## 6. Tester changes ("mezz70-ice40-tester v2")

A variant of the existing board, generated by the same `simple_tester.py`
model, built in one assembly order. Parts are typical cheap choices and must be
verified before an order.

| Add / change | Part class (example) | Why | ≈ Cost |
|---|---|---|---|
| Route the 6 analog contacts to the front end, not the FPGA | 0 Ω options | The analog pads must not see FPGA pins | — |
| Quad DAC for VG, VD, VS, SMU setpoint | MCP4728 (12-bit, I²C, shares the INA226 bus) | Bias buses; 1.1 mV steps at 4.5 V | $2 |
| VS buffer with current monitor | Op-amp (tens of mA) plus a third INA226 | Lets RO and pFET source supply be swept and measured | $3 |
| AVDD 4.5 V | LDO from USB 5 V | Engine supply. A small boost to 6–7 V is an option for full 6 V device stress | $1 |
| Mini-SMU on FORCE/SENSE | fA-bias CMOS op-amps, TIA ranges 1 k / 100 k / 10 M on a low-leakage switch, ADS1220 24-bit ADC, 2.5 V or 4.096 V reference | The trusted meter that calibrates the on-chip engines; pA-class floor | $12–15 |
| TCXO instead of the 12 MHz oscillator | 12 MHz, ±0.5–2.5 ppm | Every frequency reading is only as good as the time base | $2 |
| Board temperature sensor near the COB | TMP102 / TMP117 | Room temperature drifts; every record logs it | $1–3 |

Parts add up to about **$20–25**, plus a few extended-part fees, on top of the
≈ $77 first board. Each extra board costs much less.

**FPGA capacity.** 32 reciprocal counters, plus SPI/I²C masters, the sequencer
and the FIFO bridge, may overflow 3,520 LUTs. The iCE40HX4K is the HX8K die, and
the open toolchain can use all 7,680 LUTs (`nextpnr-ice40 --hx8k --package
tq144:4k`; verify on the first build). If not, time-multiplex the counters.

---

## 7. Gateware (fixed, reviewed)

The gateware is an instrument, not an experiment. It changes rarely, and every
change is human-reviewed and simulated:

- Register file on FT2232H channel B.
- 32 reciprocal counters (edge count + period ticks over a gate) and a SYNC
  start for all lanes. The I/O DDR registers double the edge timing
  resolution.
- SPI master for die configuration and the ADS1220. An I²C master for the
  INA226s, the DAC and the temperature sensor.
- **Sequencer**: runs a whole sweep from a table in block RAM (set bias, settle,
  count, store), so USB latency never affects measurement timing.
- **Hard limits in gateware**: a rail trip on INA226 ALERT, DAC code limits per
  bus loaded from the manifest, and a pin contention guard. No software,
  including the agent, can bypass them.
- Harness calibration blocks: pin decay timing, loopback skew, daisy chain.

Toolchain: yosys + nextpnr-ice40 + icestorm. A build takes under a minute.

---

## 8. Software and the agent loop

```
 manifest (from the die generator)    ─┐
 digital twin  ──or──  real tester     ├─►  Python API  ─►  experiment runner  ─►  raw store
                                       │      ▲                    ▲                    │
                                       │      │                    │                    ▼
                                       └──────┴──── agent: writes experiments, reads results, fits models
```

- **Manifest.** The die generator emits every site's lane, row, column, device,
  geometry, location, standard type and voltage limits, just as the PLAN.md
  generator does for the probe chip.
- **Python API**, typed and the only way in: `select(lane, site)`,
  `set_bias(vg, vd, vs)`, `measure(lanes, range, gate_ms)`, `sweep(table)`,
  `rails()`, `temps()`, `smu(...)`.
- **Experiments are data** (YAML): which sites, which sweep, how many repeats,
  which standards to interleave. The runner checks every experiment against the
  manifest limits before running it.
- **Raw store.** Raw counts plus provenance: die ID, board ID, gateware hash,
  experiment hash, temperatures, time. Derived values (Id, C, R, delay) are
  recomputed from raw data, so recalibrating later never means re-measuring.
- **The agent loop.**
  1. The agent proposes an experiment.
  2. The runner executes it.
  3. A fit runs: a compact model or Gaussian process per device, and
     distributions per geometry.
  4. The agent reads the residuals and outliers and decides what to do next.
     Options: re-measure suspicious sites, add points where the model is
     uncertain, interleave more standards, retire a broken site, or write a
     new kind of test.

  Choosing bias points by uncertainty is a numerical optimizer's job. The LLM
  earns its place by noticing anomalies, writing new tests and analysis,
  debugging the setup, and keeping the lab notebook.
- **Gateware changes proposed by the agent** go through the same gate as a
  human's: a cocotb simulation of the gateware against the die's RTL, then
  review, then load.

### Digital twin (start here; there is no hardware yet)

The die's digital part is RTL in the wafer.space template. So the chip
interface, the gateware and the software can all be built and tested before
any hardware exists:

- **Co-simulation:** the die's config/lane RTL plus the FPGA gateware in
  Verilator/cocotb.
- **Behavioral engines:** lane frequency computed from ngspice/BSIM4 DUT
  curves at the requested bias, with mismatch, noise, leakage floor, harness
  delay and fault injection (opens, shorts, dead lanes).
- **The same Python API on top.** The agent loop is developed and tested
  against the twin. When silicon arrives, only the transport changes.

The twin also checks the design itself. If the agent cannot recover the
injected parameters from the twin's data, the die needs more standards or
lanes.

---

## 9. Phases

| Phase | Deliverables | Exit criteria |
|---|---|---|
| **0. Confirm** | wafer.space: the `inputs[8..11]` → `asig_5p0` swap, what PWR_AUX bonds to, MIM option, fill blockage. Which mezzanine contacts the six analog pads land on | Pin plan frozen |
| **1. Twin + API** | Python API, manifest format, behavioral twin, first agent loop | The agent recovers injected Vt/mismatch from twin data |
| **2. Engine design** | Lane engine (N and P types), switch cell, site cell in glayout. ngspice over corners: range, linearity, leakage floor | Engine meets ranges in post-layout sim |
| **3. Die RTL + generator** | Config spine, prescalers, RO lanes (LibreLane), array generator emitting GDS + netlist + manifest rows | One full lane DRC/LVS clean; RTL co-sims with the gateware |
| **4. Tester v2** | `simple_tester.py` variant with the section 6 additions; gateware | Board routed, DRC clean, gateware runs the twin's register map in simulation |
| **5. Assembly + tapeout** | 32 lanes into the 1 × 1 template, full-chip DRC/LVS, precheck | Submitted |
| **6. Bring-up** | Harness calibration first, then engines against the SMU, then arrays; agent loop on real data | First public dataset with manifest and raw counts |

---

## 10. Risks and things to verify

1. **Pad swap.** The design needs four `inputs` pads built as `asig_5p0`.
   Confirm that the frame generator and precheck accept this, and which COB
   contacts they land on (the tester v2 routes those six to the analog front
   end).
2. **Analog pad leakage.** The `asig_5p0` ESD structure leaks into FORCE/SENSE
   and sets the external SMU's floor. Measure it on the open-FORCE standard and
   subtract it.
3. **Lane crosstalk.** 32 lanes integrating at once share ground and bias
   buses. Mitigation: Kelvin-sense the buses, use parallel mode for coarse data
   and single-lane mode for precision, and compare the two modes.
4. **Switch leakage.** Off T-switches leak into the integrator and set the pA
   floor. Simulate this across corners, and measure it through the empty cells.
5. **AVDD at 4.5 V** limits 6 V device characterization. A small boost on the
   tester fixes this if it matters.
6. **iCE40 capacity.** Check that the HX4K-as-HX8K build works, or time-share
   the counters.
7. **Receptacle wear.** Many COBs per tester; the receptacle is rated for tens
   of cycles. Plan for replacing it, or a sacrificial adapter.
8. **Sweep time.** With up to ~1,500 sites per lane, sweeping every site on
   every run takes hours. The agent samples sites and geometries, and full
   sweeps run overnight.
