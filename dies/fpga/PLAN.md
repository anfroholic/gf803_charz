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

> **2026-11-28: superseded by the combined tester**
> [`boards/mezz70-ice40-charz-bringup`](../../boards/mezz70-ice40-charz-bringup/PLAN.md). It is one board that also
> does generic bring-up. The six analog contacts are switched between the island and the FPGA. Every analog output
> is held to 0–3.3 V (F2), and the TMUX1112 wiring is corrected (v2's was wrong). The table below is the original
> v2 plan.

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

---

## 11. Tapeout v1 (gf803 run, closes ~2026-12-09)

Sections 1–10 are the full design. The run closes about two weeks after
2026-11-25, which is too little time to design, simulate and sign off 32 custom
analog engines (§4.2). v1 keeps the pins, the tester, the lane idea and the
software model. It builds the analog part only from cells that are already
signed off, and does everything else in standard cells.

```
 north pads ─ FORCE SENSE                          west pads ─ AVDD VG VD VS
 ┌────────────────────────────────────────────────────────────────────────┐
 │ dut_band (one hard macro, generated by charzlib, foundry DRC/LVS)      │
 │   analog buses along the top: FORCE SENSE VG VD VS AVDD                │
 │   DUT lanes side by side; each = lane cells + 2 columns × 16 sites     │
 │   lane cells: T(FORCE↔DF)  T(SENSE↔DS)  TG precharge(VD↔DF)  CMP(DF)   │
 │   digital pins along the bottom: ROW, COL, FSEL, SSEL, PRE, CEN, CMP   │
 ├────────────────────────────────────────────────────────────────────────┤
 │ chip_core standard cells (LibreLane): SPI registers, per-lane          │
 │ decoders + engine sequencers, 16 RO banks, prescalers, lane-pin muxes, │
 │ pad test modes, ID                                                     │
 └────────────────────────────────────────────────────────────────────────┘
```

**How a DUT lane measures.**
- *SMU mode (precise):* select one site, close FSEL/SSEL. The tester's
  mini-SMU forces the drain through FORCE and reads it through SENSE (Kelvin);
  the gate bus is VG and the source is VSS (n lanes) or VS (p lanes). One lane
  at a time.
- *Timing mode (parallel):* the lane's drain bus DF is precharged to VD through
  a small TG, then released. The selected DUT discharges DF (n) or charges it
  (p); a comparator trips, and the trip edge goes to the lane pin. The FPGA
  times release-to-trip, so t = C·ΔV / I. Either on SYNC (all lanes at once) or
  free-running (re-precharge on every trip, divided). C and the trip voltage
  are calibrated per lane through the SMU path: ramp FORCE to find the trip
  voltage, and measure one DUT both ways to get C·ΔV.

**Decision log (v1).** Newest last. Overturn any by editing the row and the
sections it points to.

| # | Date | Decision | Why / evidence |
|---|---|---|---|
| F1 | 2026-11-25 | **Standard 1x1 pad ring; only the signal-pad types change.** `inputs[8..11]` become `asig_5p0` (AVDD, VG, VD, VS), as §2–3 planned. NUM_INPUT = 8, NUM_BIDIR = 40, NUM_ANALOG = 6. | The user confirmed the standard ring. The template README allows changing the type of signal pads ("e.g. to bidirectional, input-only or e.g. analog pads") as long as the pad count, the bondpad positions and the power pads stay. |
| F2 | 2026-11-25 | **Every analog pad stays inside 0–3.3 V. AVDD ≤ VDD = DVDD = 3.3 V.** Replaces §2/§6's AVDD 4.5 V and the 6–7 V boost. 6 V devices are characterized only up to 3.3 V on this die. | `gf180mcu_fd_io__asig_5p0` has `diode_pd2nw_06v0` from the pad to DVDD (PDK CDL), the template shorts core VDD to DVDD, and DVDD must be 3.3 V because the pads drive the iCE40 directly. Anything above ~3.8 V on an analog pad forward-biases that diode. |
| F3 | 2026-11-25 | **No custom OTA/integrator engines in v1.** The lane "engine" is a precharge TG + a comparator (both already signed-off charzlib cells) + standard-cell sequencing, read by the FPGA as a time (above). §4.2 is the v2 engine. | Two weeks. Every analog cell in v1 already passes foundry DRC + LVS. Its accuracy comes from SMU calibration, which §5 already requires. |
| F4 | 2026-11-25 | **DUT sites are the matrix die's site cell** (guarded T-switches, park, AND select), promoted to `charzlib`. The FPGA die drops the column level: a lane's two columns join straight onto the lane buses. G and GG go to VG; GD (the drain guard) goes to VD; S and B go to VSS (n lanes) or VS (p lanes). | Reuse of signed-off work. With 31 off sites per lane bus and the guard 1 mV off, the off-switch floor is ~2.7 pA at the worst corner and ~0.1 pA typical (matrix `sim/tswitch`, 2/4 + force size at 27 °C). It is measured by the empty site in every column. |
| F5 | 2026-11-25 | **Pin use as §3, except the "hard" loopbacks are soft:** bidir[14]→[15] and bidir[26]→[27] are connected through core logic when enabled. | Shorting two pad nets in metal puts two top-level ports on one net, which the template flow does not support. A soft loopback still measures pad + harness delay. |
| F6 | 2026-11-25 | **Standard cells: `gf180mcu_fd_sc_mcu7t5v0` with `gf180mcu_fd_io` pads (the template default), run at 3.3 V.** No SRAM. ROs use only this library (the 9-track library would need its own rows). | Foundry library; the PDK ships 3.0 V and 3.6 V corners for it. One cell library keeps the flow at template defaults. |
| F7 | 2026-11-25 | **Chip-level LVS treats `dut_band` as a black box** (`MAGIC_EXT_ABSTRACT_CELLS`); the band itself is signed off by the foundry KLayout DRC + LVS before it goes in. Full-chip KLayout DRC covers its geometry again. | Signoff law in `CLAUDE.md`: the foundry deck is the authority. Netgen cannot compare against a bodiless black box. |
| F8 | 2026-11-25 | **dut_band = 12 lanes × 2 columns × 32 rows = 768 sites (744 DUTs, 24 empty).** Lanes 0–6 n, 7–11 p: nfet/pfet_03v3 W×L grids (two copies each), 06v0 grids, Pelgrom pairs (31 + 31 copies), an LOD / finger study. List in `gen/lanes.py`, per-site manifest written next to the GDS. Site force switch stays 25/50 µm; the lane force switch is 50/100. 2,916 × 2,994 µm at the top of the core. | 6 V TG Ron at ≤ 3.3 V drive (`sim/ron33`): 25/50 = 533 Ω typical / 1,015 Ω worst at 27 °C, 10/20 = 1,330 / 2,535 Ω. The 25/50 site (92.6 µm wide) gives 12 lanes across the core; the digital core needs < 1 mm² of the ~1.2 mm left below the band. |
| F9 | 2026-11-25 | **Timing on the PDK's 3.3 V liberty (`tt_025C_3v30`, `ss_125C_3v00`, `ff_n40C_3v60`) at 80 ns (12.5 MHz); the tester runs the die at ≤ 12 MHz.** *(Revised the same day: first set to LibreLane's default 5 V corners at 40 ns.)* | Core VDD is DVDD = 3.3 V on this die (F2). The first version assumed the pad library had no matching corners; it does (the PDK's `gf180mcu_fd_io` LibreLane config defines `*_3v30/3v60/3v00`), so `asic/config.yaml` overrides `CELL_LIBS`, `STA_CORNERS` and `DEFAULT_CORNER`. |
| F10 | 2026-11-25 | **Antenna ties inside the band:** a 0.6 × 1.4 µm N+ diffusion (no `diode_mk`, so LVS sees no device) at the foot of every ROW and control line, with a P+ substrate tap strip next to them. | Foundry DRC on the first full band: 2,736 × ANT.16_ii_ANT.5 (2.9 mm M4 lines on two 6 V gates, ratio ~870 vs 400). The deck counts contacted N+ outside nwell as diode area (×15). After the fix: full band DRC 0, LVS match. |
| F11 | 2026-11-25 | **Band power:** one VDD and one VSS M4 stripe per lane, full height, joined inside the band by M3 bars. The chip's core M4 straps use the lane pitch (243 µm) and phase (`asic/emit.py` computes `PDN_VOFFSET`), and the macro PDN halo is 0, so the core straps meet the band's stripes at its top and bottom edges. *(Revised 2026-11-26, F13:)* pdngen makes no same-layer join to a macro pin, so the straps run untrimmed (`PDN_SKIPTRIM`) to 0.56 µm from the band and `asic/pdn/analog_routes.tcl` extends each into its stripe after pdngen (48 joins: 12 lanes × VDD/VSS × top/bottom). No macro grid at all. | First tried bldc_driver's analog-island method (a macro grid laying straps on the stripes, with an M5 ring): pdngen drops those straps as floating (PDN-0200), because they meet the band's pins on the same layer with no via. With aligned core straps and halo 0 the connectivity check passed, but only because M5 strap stubs reached lane 0's stripes through its OBS hole: the M4 straps never touched the band (trimmed 14.6 / 16.7 µm short). Now every lane is joined at both edges; PSM: all VDD and VSS shapes connected. Core VDD feeds only the 12 comparators; AVDD (the switches) comes from its pad as a routed signal. |
| F12 | 2026-11-25 | **No combinational clk → pad path, and the asynchronous pads are false paths.** Lane-pin source 3 is a flop-made clk/2 (was raw clk); the lane, debug and loopback pads are `set_false_path -to` in `asic/chip_top.sdc`; MISO and ALERT stay timed. Each ring oscillator buffers its own enable (two kept `buf_4`). No CTS non-default rule. Long core-to-pad wires are repeated (`DESIGN_REPAIR_MAX_WIRE_LENGTH` 800 µm, post-GRT repair on). | First full chip runs. (1) RSZ-3006: a ring's enable reached only dont_touch stage pins. (2) Raw clk through the lane-pin mux made STA treat the 3 mm wires to the north pads as clock network: the resizer skipped them (14–17 ns slew at pad inputs with a 1 ns limit), and `repair_timing` crashed undoing the CTS NDR on them (ODB-0445). RTL regression after the change: ALL PASS (tb_chip checks clk/2 and clk/32). |
| F13 | 2026-11-26 | **The six analog pad routes are drawn, not routed:** fixed M5 special wires from `asic/pdn/analog_routes.tcl`, sourced in `OpenROAD.GeneratePDN` before pdngen. At each pad, an M2 bar on ASIG5V's eight fingers and an M2→M5 via stack (3 × 710 cuts) sit in the gap between the pad and the core ring (8.7 µm west, 11.7 µm north). FORCE and SENSE drop straight down on 20 µm M5. VS, VD, VG and AVDD run 20 µm M5 across the ring, up four risers just inside the core (chip x 446–541; the lowest pad gets the rightmost riser), and turn in on 12 µm M5 above lane 0's column spines. The band's pins become M5 pads on their M3 bars over lane 0 (`band.py` `TOP_PIN_X`), ordered so no route crosses another. | First full chip LVS: each analog pad net and its band pin were separate nets. `OpenROAD.Padring`'s `place_io_terminals` on `asig_5p0/ASIG5V` makes the whole net special, because that pin is also the pad's core-side pin, so the router never wires it. A routed min-width wire would also have added ~1 kΩ to VS and FORCE. Band with the new pins: foundry DRC 0, LVS match. Fixing this also exposed the F11 power gap. **v1 chip run (RUN_2026-11-26_07-05-23):** netgen LVS "Circuits match uniquely" (0 unmatched nets, devices, pins; all six `analog_PAD[i]` nets include their band pin), KLayout DRC 0, KLayout and OpenROAD antenna 0, routing DRC 0, PSM VDD/VSS connected. It stopped on 1979 Magic illegal overlaps (obsm5 vs metal5): the band LEF's M5 OBS covered the whole lane, so every route shape landing on the band crossed it in the abstract. The LEF now leaves two corridors out of the M5 OBS (`band.py` `M5_FREE_*`): lane 0 x 0–34 full height, and x 0–208 from 1 µm above the highest non-pin M5 (v1: y 2894.4) to the top. `_draw` asserts no drawn M5 but the pins lies in them. GDS unchanged (LayoutDiff identical; DRC 0, LVS match). The rest of the band stays obstructed, so the router keeps off the DUTs. **v2 chip run (RUN_2026-11-26_17-34-56, F15 band 2916 × 3258.94):** netgen "Circuits match uniquely" (0 unmatched nets/devices/pins), KLayout DRC 0, antenna 0, routing DRC 0, Magic illegal overlaps 0, 48 band power joins. The routes are unchanged: turns at y 4543–4600, above the lane zones (≤ 4527.5). The flow's only failure was hold on one pad-input synchronizer per corner (F16). |
| F14 | 2026-11-26 | **dut_band v2: crossbar lanes, 61,960 DUTs (v1: 744).** Each lane is a gate-row × drain-column array: G on a row gate line (M2), D on a column line (M5), S plus tap on a row source line (M3, VSS for n lanes, VS for p lanes). Each of ~190 rows has a driver: AND(RA, RB) closes a TG from VG, otherwise a park TG holds the row at the off level. Each of 16–40 columns has a set: AND(CA, CB) closes a force TG to DF and a sense TG to DS, otherwise it parks the column at the source level. The support cells use 3.3 V devices (F2). Footprint, lane pitch, power stripes, join bars, lane head, global bars and M5 top pins are v1's, at the same coordinates (F11, F13 carry over). Only the bottom pins change: per lane `RA[13] RB[16] CA[6] CB[8]` + CTRL, 612 in all; row = RA[r>>4] & RB[r&15], column = CA[c>>3] & CB[c&7] (`rtl/fc_lane_xsel.sv`). Lane contents (`gen/xlanes.py`): n/p 03v3 and 06v0 W×L grids (12 W per column), Pelgrom columns (~190 identical devices each, side by side), LOD (S/D extension), dense minimum geometry, and one empty column per lane. Generator: `gen/xbar.py`, `xband.py`, `build_xband.py`; per-DUT manifest with x/y. v1 (`band.py`) stays as the fallback until the chip flow runs with v2. | The user asked for as many testable items as possible (identical dies across many chips are fine, so variety goes inside the die). v1 spends 8,300 µm² of switches on each 6 µm² DUT. Crossbar costs, all simulated: off DUTs on the selected column leak ≤ 9 pA each typ, 175 pA ff (nfet_03v3 10/0.28, Vds 3.3 V), 15 pA for everything else. That background is measured with every row off and subtracted, and it is above the T-switch floor, so plain TGs suffice. Sense is at the column top, not the DUT (a crossbar cannot sense per DUT), so the column-line drop is a computed correction. No multi-finger DUTs (their M2 drain bar crosses the row lines). Signoff of the full band: foundry KLayout DRC 0 (deep, all decks but density, 835 s), LVS match (512 s). Fixes on the way: support-cell devices got their own names (Mosfet's default name has no strap flag, so the first run drew W=1 L=0.28 DUTs as the strapped AND device; **v1 has the same quirk on its `nfet_06v0` 1/0.7 DUTs: drawn strapped, LVS-equivalent**); lane-level pin labels, so floating unused predecode lines pair by name (the deck's `flag_missing_ports` failed otherwise); antenna ties of 0.6 × 7.0 µm (4.2 µm² N+), because a 2.6 mm predecode line feeds as little as 0.84 µm² of 3.3 V gate (1,723 × ANT.16_i, ratio up to 962, with v1's 0.6 × 1.4 tie). |
| F15 | 2026-11-26 | **dut_band v2 grows 20 rows into the digital strip: 2916 × 3258.94 µm, 66,711 DUTs; RA predecode 13 → 15 lines per lane.** `xbar.py` `Y_TOP` 2883 → 3147.6 (+264.6 µm = 20 × 13.23 µm row pitch); the band's top stays at chip y 4640, so its bottom moves from 1645.66 to 1381.06 and the digital strip from 3048 × 1204 to 3048 × 939 µm. Lanes draw 207–224 rows (were 186–204), so the row address space is RA[15] × RB[16] = 240 rows: `fpga_defines.vh` `XB_NA` 15, `ROWS_PER_LANE` 240, `LANE_SEL_W` 45, `XB_EMPTY_ROW0` 237, column-background row 239 (`XB_EMPTY_ROW`, was 207); 636 bottom pins (were 612). `build_xband.py` reads the `XB_*` defines and fails on a mismatch; `asic/emit.py` reads the band version from its LEF, checks the predecode pin counts against the defines, and adds `VERILOG_DEFINES: [DUT_BAND_V1]` for a v1 band; `harden.sh` defaults to `build/fpga/xband`. `PL_TARGET_DENSITY_PCT` 45 → 60. | The first v1 chip runs left ~60 % of the digital strip as filler: 1.60 mm² of std cells (39.5 % utilization; 35,768 logic cells + 8,586 repair buffers) in 4.05 mm² of non-macro core. v2's chip_core synthesizes to 0.681 mm² (yosys, tt 3.3 V) against v1's 0.649, so ~1.68 mm² after layout, ~51 % of the 3.3 mm² left. Gain +4,751 DUTs (+7.7 %), not the ~+8,000 the extra rows alone give: each RA line costs 1.12 µm of array width, and 10 of 12 lanes lost a column. At this height, without signoff: RA 13 → 66,659 (rows capped at 208), RA 14 → 66,876 (but lane 9's 224 rows leave no spare empty row), RA 15 → 66,711; kept 15. Full band: foundry KLayout DRC 0 (883 s), LVS match (461 s) (`gen/xband_results.md`). RTL regression ALL PASS (tb_chip 97/97 at N = 12, 14; 96/96 at N = 16; tb_lane_xsel 776/776). Column background grows with the rows (up to 223 off DUTs per column, was 203): up to ~10 % more, still measured and subtracted. Chip run with this band: `RUN_2026-11-26_17-34-56`. **Result:** netgen LVS "Circuits match uniquely" (0 device/net/pin differences), Magic illegal overlaps 0 (the F13 corridors work), KLayout DRC 0, setup slack +8.78 ns; one hold violation, the same path at every corner: input `bidir_PAD[19]` (lane pin L15) → flop `_20948_`, −1.49 ns at ss (v1 run: +0.17 ns), still open. |
| F16 | 2026-11-27 | **dut_band v3: lanes 6 (n) and 11 (p) are v1 switched-site lanes inside the crossbar band; 52,784 DUTs, of which 132 precise.** `gen/slane.py` `SiteLane` is band.py's v1 `Lane` at 34 rows (the most its channel holds), with a crossbar lane's 45 select pins: lane select bit r = ROW r (r < 34), bits 34/35 = COL 0/1, bits 36–44 unused M4 stubs (lane-level labels, as F14's unused predecode lines). So the band's ports, `dut_band_bb.v`, chip_core's wiring and `asic/` are unchanged; only `fpga_defines.vh` `XB_SITE_LANES` (32'h840) and `XB_SITE_ROWS` (34) pick `fc_lane_site` instead of `fc_lane_xsel` for those lanes (`fc_lane_engine` `SITE`). New RO register `LANE_TYPE` (0x05): site-lane mask and rows. ID / version 0x6F803F03 / 0x03. Each site lane holds 33 geometries twice (column 1 = column 0 reversed, `xlanes.site_list`): the 3.3 V W and L sweeps and the crossbar's Pelgrom geometries (a device-for-device check of the crossbar's background subtraction and column-drop correction on the same die), 6 V W/L, 2- and 5-finger devices (the crossbar cannot hold them) and LOD at 4 µm. Lanes 6 and 11 were the least unique crossbar lanes (third n and second p copy of the 03v3 grid). **Also fixed: `Mosfet`'s default name had no `sd_extra`**, and `Drawable` caches cells by name, so every LOD device in v1 and v2 was drawn as the plain device (v2 GDS: one cell, COMP 1.95 µm wide, for sd 0.5–4; LVS cannot see it, W and L are equal). The name now carries `_sd<x>`. The real LOD columns are up to 8 µm wider, so lanes 2, 4, 8, 10 drop 3,795 filler/grid DUTs (lane 2 most of its second 03v3 grid copy); the LOD devices themselves stay (1,792 in lane 2). | The user chose the hybrid after the precision-vs-count trade-off (2026-11-26): the crossbar answers size coverage and mismatch, which more chips cannot add; switched sites answer pA leakage and Kelvin-at-the-DUT, which the crossbar's ~200-DUT column background cannot. Cost: 66,711 → 52,784 DUTs (−10,094 for the two lanes, −3,795 from the real LOD widths); geometries 801 → 806. Full band: foundry KLayout DRC 0 (3015 s), LVS match (1527 s) (`gen/xband_results.md`). RTL regression ALL PASS, 17/17 steps: lint ×4 (v3, v1, power pins, SIM), tb_chip 104/104 at N = 12 and 14, 103/103 at N = 16 (incl. LANE_TYPE and lane 6's ROW/COL decode, out-of-range row/column, empty site), the new site-mode `tb_lane_fuzz` (200k cycles, 0 violations, 12,235 site connects), v1 fallback 93/93. Chip flow (RUN_2026-11-27_16-16-09, band snapshot `build/fpga/asic/band_snap/20261127_101532`): netgen LVS 0 errors, KLayout DRC 0, antenna 0, Magic illegal overlaps 0, routing DRC 0, `check_m5_band.py` 6/6 overlaps at pins, analog_PAD[0..5] on FORCE/SENSE/AVDD/VG/VD/VS, 48 band power joins; the 18 band nets of their own are lanes 6 and 11's unused select stubs (CA[41], CB[48..55], CA[71], CB[88..95]). Hold WS +0.35 ns, setup WS +2.39 ns (max_ss; v2 +8.78: SPI readback u_regs.phase -> sh_out), std-cell utilization 50.2 %. wafer.space precheck (`gf180mcu-precheck:1.7.1`, RUN_2026-11-28_03-45-38, `build/fpga/precheck_v3/`) on its GDS: **all pass** (2026-11-28, 7 h 41 min): KLayout DRC 0 (3.7 h), antenna 0 (2.8 h), density 0, 1 × 1 slot size, top cell, zero-area 0; Magic DRC 77,748 (PP.8a / NP.8a inside the band; a warning, not a gate). v2's band views are kept in `build/fpga/xband_v2/`. |
| F17 | 2026-11-26 | **Pad inputs are false paths in the SDC** (`asic/chip_top.sdc`: `set_false_path -from [get_ports {input_PAD[*] bidir_PAD[*]}]`). Every pad input reaches the core only through `fc_sync2` (`u_in_sync`, `u_bidir_sync`; SPI is oversampled on clk), except the two soft-loopback bits, which go combinationally to pads already false-pathed; the tester drives them asynchronously, so a pad → s1 hold check measures nothing. The first v2 chip run (RUN_2026-11-26_17-34-56) signed off geometry (LVS 0, KLayout DRC 0, antenna 0, Magic illegal overlaps 0, `check_m5_band.py` 6/6 at pins, setup WS +8.78 ns) but failed the hold checker: one endpoint per corner, bidir_PAD[19] → u_bidir_sync.s1[19], −0.96 ns tt / −1.61 ns max_ss. Post-CTS repair had closed it with the 0.35 ns margin; no hold repair runs after global routing. v1 passed the same kind of path by +0.17 ns, i.e. by luck. Rejected: enabling post-GRT resizer timing (another repair_timing pass on a 140k-instance design for a check with no meaning). The re-run (RUN_2026-11-27_03-58-13, v2 band) is **void**: F16 rebuilt `build/fpga/xband` in place 1 h 50 min into it, so it routed on v2's LEF and streamed out v3's GDS (lanes 6 and 11 pins moved): KLayout DRC 3 (M4.2a, 0.23 um from a moved pin), LVS 60 (59 band select pins open); its timing was clean (hold WS +0.36 ns, setup +8.75 ns). `asic/harden.sh` now copies the band views to `build/fpga/asic/band_snap/<time>/` and runs the flow on the copy. |
