# mezz70-ice40-charz-bringup — design notes

One board for the two jobs that `lga_tests` split over two boards:

| Job | Parent board (lga_tests @ a110e3b) | What it needs |
|---|---|---|
| **Bring-up** of any wafer.space die on the mezzanine COB | `breakouts/mezz70-ice40-bringup` (`tools/lga/bringup_board.py`, `docs/bringup.html`) | All 56 signal contacts to FPGA pins through 100 Ω, two switched and monitored 3.3 V rails, USB, a pin census, presets for the template and TT pin layouts |
| **Characterization** of the gf803 FPGA die | `breakouts/mezz70-ice40-charz-tester` (`tools/lga/charz_tester.py`, `dies/fpga/PLAN.md` §6) | 50 digital contacts to the FPGA, 6 analog contacts to an analog island (bias DAC, AVDD, VS monitor, mini-SMU on FORCE/SENSE), a ppm time base, board temperature |

The generated [README.md](README.md) has the state of the board (part count, ERC, DRC, the contact table).
The generator is [`boards/gen/charz_bringup_board.py`](../gen/charz_bringup_board.py).

---

## 1. Where the two jobs conflict

Only six contacts differ between the jobs. The other 50 are digital in both and keep the bring-up board's wiring
(same FPGA pins, same crossing-free order).

| Contact | COB pad | Template 1×1 | TT layout | gf803 FPGA die |
|---|---|---|---|---|
| 12 | P69 | `inputs[11]` (digital in) | `analog_20` | AVDD (supply, ≤ 3.3 V) |
| 13 | P68 | `inputs[10]` | `analog_19` | VG (gate bias) |
| 14 | P67 | `inputs[9]` | `analog_19` | VD (drain bias) |
| 15 | P66 | `inputs[8]` | `analog_18` | VS (pFET source / supply, tens of mA) |
| 28 | P53 | `analog[1]` | `ui_7` (digital in) | SENSE (Kelvin, pA) |
| 29 | P52 | `analog[0]` | `ui_6` (digital in) | FORCE (pA) |

The bring-up job needs the FPGA on all six, because the template and TT layouts use them as digital pins. The charz
job must keep FPGA pins off them: an iCE40 pin's leakage and clamp diodes would swamp a pA measurement, and the
die's analog pads must stay inside 0–3.3 V (F2). So each of the six gets a switch. For 28–29 the switch must not sit
in the pA path.

The matrix die is out of scope. It runs DVDD = 5 V and has 41 analog pins (matrix D21) and its own adapter, while
this board's FPGA pins are 3.3 V.

## 2. What the board is

```
 x 0 ............................... 42 | 42 ........................................... 132
 analog island (new)                    | the bring-up board, unchanged, shifted 32 mm right
   island power: boost 7.9 V,           |   J1 + COB   100 Ω column   iCE40HX4K   FT2232H  USB-C
     LP2985 5.0 V, AMS1117-ADJ 5.9 V    |   (back: contact-mode switches between J1 and the column)
   AVDD rail (3rd TPS22918 + INA226)    |   DUT rails core / I/O, TMP117, flash, TCXO, 3.3 / 1.2 V,
   ADC + REF5040, DAC, bias buffers     |   Pmod, LEDs, button
   VS monitor, mini-SMU, range expander |
   10 test points                       |
```

- **132 × 70 mm, 4 layers**, NextPCB standard process (the bring-up board's rules and stack). In2 is the +3V3
  pour east of x = 42 mm and GND under the island.
- **11 schematic sheets**: the bring-up board's six (dut, fpga, usb, power, rails, io) plus apower, avdd, bias,
  smu and amode. 250 parts, 301 nets.
- **FPGA pins: 100 of 107.** These are the bring-up board's 93 plus the island's 7 on spare bank-1 pins 73–80 (ADC
  SPI, AVDD_EN, VS_CLAMP, ALERT_AN), and (B20) a second I²C bus on 120 / 121, the Pmod moved to 112–119.
  B23 swaps the island with the bring-up board's south-going lines: ALERT_IO, LED1–4 and BTN on 73–76 / 78 / 79,
  the island on 80 / 82–85 / 87 / 88.
  Spare: 81, 90, 110, 122, 124.
- **I²C bus 1** (62 SCL / 63 SDA): INA226 0x40 core, 0x41 I/O, 0x42 VS; TCA9534 0x20 (SMU ranges, DAC LDAC) and
  0x21 (contact modes). **Bus 2** (120 SCL2 / 121 SDA2, B20): INA226 0x43 AVDD; MCP4728 0x60; TMP117 0x48 (B21).

### Contact modes (sheet `amode`)

| Contacts | Switch | Island mode (power-on) | FPGA mode |
|---|---|---|---|
| 12, 13, 14 | 74LVC1G3157, VCC 3.3 V (A = contact, B1 = island, B2 = FPGA line) | S low: contact ↔ AVDD_MON / VG_ISL / VD_ISL | S high: contact ↔ 100 Ω ↔ FPGA |
| 15 force | TS5A3159A, V+ 5 V (COM = contact, NC = VS_MON, NO = FPGA line) | IN low: contact ↔ VS shunt | IN high: contact ↔ FPGA |
| 15 sense | 74LVC1G3157 (A = VS feedback, B1 = contact, B2 = VS_MON) | the VS loop senses at the contact | the loop closes on the board side |
| 28, 29 | TMUX1112 as two T-switches: series S1 / S4 (contact ↔ FPGA line), guard S2 / S3 (FPGA line ↔ GUARD) | series off, guard on: the FPGA line sits at GUARD ≈ FORCE, so the off switch has ~0 V across it | series on, guard off |

The eight control lines come from expander 0x21. Its pins are inputs at power-on, so 100 k pulls set island mode:
MODE_* and *_SER low, *_GRD high. The island side is safe for any die at power-on. The DAC loads its factory EEPROM
(0 V out), VS is clamped to 0 V, and AVDD's switch is off. A template die's `inputs[8..11]` therefore see logic 0.

## 3. Decision log

Newest last. Overturn any decision by editing its row and the generator.

| # | Date | Decision | Why / evidence |
|---|---|---|---|
| B1 | 2026-11-28 | **One board, schematic first, built on the bring-up board's generator.** Its six sheets are kept part for part, with the same FPGA pins and DUT order, and instanced 32 mm right. The analog island from charz tester v2 becomes five new sheets. v2's board-only model (`charz_tester.py`) is not carried forward. | The bring-up generator gives ERC and schematic parity (`kicad-cli`), v2 had no schematic, and keeping the bring-up pin map keeps its gateware and the census unchanged. |
| B2 | 2026-11-28 | **The board lives in this repo**, in `boards/`. The generators are copied from `lga_tests/tools/lga` @ a110e3b; only `common.py` (paths) and `simple_tester.py`'s routing-tools path changed. Inputs are copied to `boards/reference/` (1×1 mezzanine COB board, 1×1 pad map). The parent boards stay in lga_tests. **Symbols and footprints come from KiCad 10's own libraries.** | The user asked for the board's design here. KiCad 10 on this machine now has stock libraries (the lga_tests note that it had none is out of date). Three IDs were renamed: `Connector:USB_C_Receptacle_USB2.0_16P`, `Package_SO:SOIC-8_5.3x5.3mm_P1.27mm` for the flash, and `Inductor_SMD:L_APV_ANR4030` for the boost inductor. |
| B3 | 2026-11-28 | **Contacts 12–15: SPDTs, island side at power-on.** 74LVC1G3157 for AVDD, VG, VD and VS's sense line. **TS5A3159A for VS's current path.** | Bring-up needs the FPGA on `inputs[8..11]` / TT `analog_18..20`. The 74LVC1G3157 is 7–9 Ω typ (25 Ω worst over 0..VCC) and ±128 mA abs max, with A/B limited to VCC + 0.5 V, which is too weak for VS's tens of mA. The TS5A3159A is 0.9 Ω max at 25 °C (V+ = 4.5 V) and ±200 mA abs max, and accepts IN VIH 2.4 V, so 3.3 V logic works. Its Ron sits inside the VS Kelvin loop. |
| B4 | 2026-11-28 | **Contacts 28–29 stay hard-wired to the SMU. A guarded series T-switch (TMUX1112) joins them to the FPGA.** In FPGA mode the gateware turns all four range switches off, so the 1 nF / 10 nF range capacitors float. | There is no switch in the pA path. In island mode the series switch has GUARD on its far side, and GUARD equals FORCE within the TIA's offset. Its leakage spec (±5 pA typ, ±80 pA max at 25 °C, with volts across it) therefore does not apply. This is the die's own T-switch idea (dies/fpga F4). The TT layout puts `ui_6` / `ui_7` on these two contacts. The OPA392 has no input-to-input clamps (abs max differential (V+)−(V−)+0.2 V), so driving FORCE from the FPGA does not pull GUARD. |
| B5 | 2026-11-28 | **Every die-facing analog output stays within 0–3.3 V (dies/fpga F2).** AVDD becomes a third switched and monitored rail from the same +3V3 as DUT_IO (TPS22918, 0.5 Ω, INA226 0x43). The MCP4728 runs on +3V3A, so its ×2 internal-reference range clips at 3.3 V. The TLV9154 buffers are unity followers (v2's ×2.2 gain networks are gone). | v2 drove AVDD to 4.5 V and the biases to 4.5 V. `asig_5p0` clamps each pad to DVDD = 3.3 V. Because a follower cannot exceed its DAC, no software path can set a bias above 3.3 V. The gateware must still order rails: IO_EN before AVDD_EN and before releasing VS_CLAMP, and the reverse on the way down. It should also set the INA226 bus-over-voltage alert (Mask/Enable bit 13) at 3.4 V on VS and AVDD, wired to ALERT_AN. |
| B6 | 2026-11-28 | **Island power:** MT3608 boost to 7.9 V (v2's 100 k / 8.2 k). LP2985-5.0 makes +5V0A for the SMU op-amps, ADC, REF5040, TMUX1112 and TS5A3159A. AMS1117-ADJ at 5.92 V (150 Ω / 560 Ω) makes +5V9B for the bias buffers. v2's 4.5 V and 6.0 V AMS1117-ADJ rails are gone. | TLV9154 Fig 6-14 (16 V supply): at 50 mA the output sits ~1.4 V below V+ at 25 °C and 1.8 V at 125 °C. A 5 V rail cannot hold VS at 3.3 V plus the shunt and switch drop, so the buffers get 5.9 V. REF5040 needs VIN ≥ 4.296 V, which +5V0A gives. LP2985 dropout is 280 mV typ at 150 mA. |
| B7 | 2026-11-28 | **TMUX1112 wired from the data sheet's pin table** (SCDS408C Table 5-1: 1 SEL1, 2 D1, 3 S1, 6 S4, 7 D4, 8 SEL4, 9 SEL3, 10 D3, 11 S3, 14 S2, 15 D2, 16 SEL2), by channel (`tmux_nets`). | **charz tester v2 in lga_tests uses a wrong table** (S/D swapped on every channel, channels 2 and 4 on the wrong side), so its range switches are mis-wired. Don't order that board as it is. |
| B8 | 2026-11-28 | **In2: +3V3 pour east of x = 42 mm only, GND under the island.** The GUARD pour (F.Cu, 25–43 × 36.6–47 mm) is added after routing, as in v2. | No digital supply plane under the SMU and bias buffers. A zone Freerouting can see would make it treat the GUARD pins as already joined. |
| B9 | 2026-11-28 | **16 MHz TCXO** (ASTX-H11: pin 1 tri-state, high = run; ±2.0 ppm at 25 °C, ±2.5 ppm over −30..+75 °C) in place of the 12 MHz oscillator, with the same footprint. **TMP117** (0x48) beside the COB. **USB fuse 750 mA.** | Every charz reading is a count against the time base. Bring-up loses nothing, since the PLL makes its clocks either way. The island adds ~100 mA at full VS load. |
| B10 | 2026-11-28 | **Not routed in this round.** `--route` runs the boards repo pipeline (`../boards/tools/route_board.py`, Freerouting variants `inner3…`), then adds the GUARD pour. | Routing takes hours. The placement is the input, and it is clean: 0 courtyard overlaps, 0 DRC errors, parity clean. |
| B11 | 2026-11-29 | **Route with the user's kicad_ai_tools kit, unchanged, through `boards/gen/route4.py`.** Variants `inner3`, `inner5`, `inner3+fewer-vias`, `inner2-B1` (In2 at 3x, 5x, 3x with via cost 250, 2x with B.Cu at 1x), 12 passes, 7 h cap per Freerouting run, no pour-repair rounds, 3 GB heap per JVM. The three SMD ground pads with no legal via spot (C83:2, U16:2, U33:2, all inherited placement) are flagged, not moved: each still joins its own layer's GND pour through a thermal. | The user asked for their kit. It is two-layer only: Freerouting 2.5 applies a rules file's layer rules by position, so the kit's signal-layers-only file put In2's cost on the In1 GND plane and left B.Cu at Freerouting's defaults (its log, 2026-11-29). route4.py writes a rule for all four layers and adds the NextPCB via-to-track (0.18 mm) and PTH-to-track (0.23 mm) clearances as Specctra `wire_via` / `pin_wire`, which the old generator passed as options the kit does not have. One pass here takes 8–25 min and the v2 board's unrouted count was flat from pass 1 to 21; each repair trial is another multi-hour run (v2's repair loop ran for 8 days). Two smoke tests died at JVM start or mid-pass because the machine's commit charge was full (136.6 of 138 GB). |
| B12 | 2026-11-29 | **Two ground-via moves, one listed exception, 8 passes (amends B11).** The AVDD switch's input cap (1 µF, now C68) moves to x = 27.1 mm (was 27.6), and the ADS1220's middle 100 nF (+3V3, now C83) 0.4 mm east of its row. TCA9534 0x21 pin 2 (U33:2) goes in `gnd_via_ignore.txt` (the generator writes it). Routing passes 12 → 8. | At 27.6 mm the cap's +3V3 pad sat on the only via spot of the switch's GND pin 2. The ADS1220 cap was boxed in by its row-mates (0.65 mm pad gaps) and, on the front, the ADC's GND pins 4–5. U33:2 has the DUT array RN14 on the front over its via spot; pin 3 beside it is GND with a via and the B.Cu pour joins the two pads. After the moves the kit's dry run places every via (205 pads served, 0 with no spot) and the generator reports no courtyard overlaps. With four variants at once, pass 1 took 35–59 min and pass 2 22 min, so 12 passes would have run past the 7 h cap per Freerouting run; that first run was stopped after pass 1. |
| B13 | 2026-11-29 | **Freerouting alone does not finish this placement; the repo board stays the 06:10 `inner3` run (166 open, 177 DRC).** The staged variants in `route4.py` (one stage per net group, earlier stages locked) are the best results so far, kept in `build/boards/mezz70-ice40-charz-bringup/route-2026-11-29/`: `multi2-bundle-first` 61 open (74 lost GND pieces), `pwr-first3` 63 (53), `multi3` 65 (36), `ordered2-B1` 77 (55). **Six layers** (F / GND / SIG2 / SIG3 / PWR / B, same placement) did worse: every variant stuck at 91–99 open or hit the 7 h cap. **`route4.py` now guards memory**: every JVM gets `-Xmx3g`, `--jobs` drops to what fits in free RAM (5 GB per job, 12 GB kept free), each Freerouting run waits for room, and it is killed if free RAM or commit falls under 4 GB. | Single-shot runs leave 157–205 open. Staging got to 61–77, but the leftovers differ from run to run (the J1 bundle, the island's ICs U22–U33, +3V3 / +5V0A, I2C / SPI / ADC), so this is congestion, not unreachable pins. The DUT bundle (COB → RN column → iCE40) spans the board's height between x ≈ 65 and 100 mm, and the 20 nets between the island and the FPGA have to cross it. Windows logged low virtual memory three times (00:57–02:05) while these runs shared the machine with the bldc_driver Docker jobs (WSL VM at 56 GB, one python.exe at 20 GB), and up to six Freerouting runs ran at once from 12:30 to 13:50. Freerouting's own peak heap was 0.55–0.74 GB per run. |
| B14 | 2026-11-29 | **Retire Freerouting for this board; route by plan (§7) with a router written for it.** Floorplan fixes first (island pins, J1 west-row escape, a reserved island–FPGA corridor), then a Java maze router run stage by stage, each stage checked with KiCad DRC. Four layers unless gate G1 says six. | The user asked (2026-11-29) for another attempt by whatever router works, drawing it by hand included. B13's numbers show congestion from topology, not capacity, and Freerouting cannot be told the plan. A deterministic router reruns in minutes, so placement and routing can be iterated together and the result rebuilt by the generator. |
| B15 | 2026-11-30 | **Six layers, the user's placement, tracks on any layer.** The user moved 101 parts by hand. They packed the island to the left, ringed the 100 Ω arrays round J1 so each pin row feeds its own arrays, and moved the DUT-rail and AVDD monitors to mid-board. They asked for six layers. The generator now owns that placement as `HAND` (board frame, 0.05 mm grid), applied after its own. Cleanup: the twelve side arrays move just outside J1's courtyard (the COB outline; they were 0.4–1.0 mm inside it) at 2.7 mm pitch. RN13 and RN14 swap places (their fan-outs crossed), RN4 is centred on J1, RN11 clears C59, and C9 moves back off U29/U30 (three mask bridges). Stack F.Cu / GND / SIG2 / SIG3 / PWR / B.Cu (`LAYERS = 6`). The PWR-layer split moves to x = 38 (board frame) and the GUARD box to the SMU's new place (18.4–35.9 × 34.3–45.8). Silk boxes are drawn round their parts. One pour spoke is enough (`min_resolved_spokes 1`), because every SMD ground pad gets its own via on a spoke (the kit's `gnd_via_check.py` rule, which the router places to). | The user, 2026-11-30: switch directly to six layers, route on any layer, and take the layout as "a generalization ... clean it up". The ring keeps the 24 west-row nets beside their own arrays, so they leave toward the FPGA's north and south sides round J1 instead of crossing it. It also frees F.Cu between the east arrays and the FPGA's west pins (straight runs, same order). The generator's checks on the result: 0 courtyard overlaps, nothing under the COB, no DRC errors before routing. |
| B16 | 2026-11-30 | **The contact-mode switches U27–U31 and their 100 n caps move from under the east arrays (RN5–RN10) to a column on the back south-west of J1: board (46, 46.5–62.5), 4 mm pitch, caps 3.4 mm right (`SW_X`, `SW_Y` in the generator).** TMUX1112 (U32), the expander (U33) and the pulls stay. | On B.Cu under the arrays, each switch put 3–5 through vias (GND, supply, contact, FPGA line) 1–3 mm east of the arrays' FPGA pads, which is where the arrays' F.Cu fan to the iCE40's west pins starts; the middle pads (6, 7) of the arrays could not escape. Every switch net runs west or south anyway (J1's middle pins, the arrays' DUT side, the island, the test points at the bottom edge, the expander), so the new place costs ~15 mm of stub on DC-ish lines. Measured with the same router: 22 failed tasks against 31 in place (v7s / v7a, §7). |
| B17 | 2026-11-30 | **Fan-out first, stitch last.** Three pin groups join their nets only through a via of their own, laid when the net is routed, before its tree: the west arrays' 24 FPGA pads (a fixed stagger, three via columns 0.9–2.5 mm west of the pads, the first pad's via in the gap before the array), J1's 8 DUT rail pins (a via between J1's two pad rows, under the connector body), and the iCE40's 7 island pins (nearest free spot). After routing and the GUARD pour, every cut-off piece of GND pour of 1 mm² or more gets one GND via (`route_plan.stitch`), placed by the router so it clears every layer. Pour reach is measured with In1 counted as ground (`bridge.pour_report`; the kit's `pour_check.py` joins F.Cu and B.Cu only). | v10–v12: with the nearest free via spot taken pad by pad, the west arrays' middle pads and J1's 0.4 mm-pitch rail pins lost their spots to nets crossing there in every run, and a 0.3 mm rail track cannot run among 0.4 mm-pitch pins at all. The kit's own stitcher checks F.Cu and B.Cu only, so on six layers it could drop a via through an inner track. A stitching via lands on In1 wherever it is: v11b stitched went from 84.1 % to 93.4 % F.Cu reach (743 → 149 mm² lost) with In1 counted. |
| B18 | 2026-11-30 | **Default-class tracks 0.15 mm (were 0.2), clearance 0.15 unchanged** (`DEFAULT_W`). The router now reads every class width from the project (`bridge.class_widths`; a fixed table in `bridge.py` had kept the router at 0.2 whatever the generator said). | Six layers, every signal layer next to a plane; the fastest Default-class net is the 60 MHz FIFO, and 0.15 mm is a standard width for that. The crowded middle of the board gains ~15 % room. Same router, same job: 9 failed nets at 0.15 against 14 at 0.2 (v17a / v17b). |
| B19 | 2026-11-30 | **J1's rail and analog fan-outs are laid first and locked; the island's +3V3 joins the PWR pour through anchor vias.** `FIXFAN`: after the plane vias and before any net, each of J1's 8 DUT rail pins and 6 analog contacts gets its stub and via (the first legal spot outside its pad row, else the nearest), then locked: copper of the net that nothing rips up, which the net's tree reaches as it would the pad. A fixed via whose pin stays open is removed after the partial pass. `ANCHOR`: one locked +3V3 via per group of island +3V3 pads, just inside the PWR layer's +3V3 pour (x = 58.95 mm) and beyond the ends of the west arrays' column (y = 42.6 and 74.3 mm). | Laid with their nets, the rail vias were ripped up with them, and a rail net ripped to its limit lost the only via spots a 0.3 mm rail can reach from 0.4 mm-pitch pins to the island's lines crossing in front of J1: DUT_IO and DUT_CORE were open in 12 of 12 runs (o1–o3, b1–b3). Without anchors the island's +3V3 tree ran to the nearest +3V3 pad east of the arrays, a 0.3 mm priority-3 F.Cu track diagonally between RN13 and RN14 through their via field. Seeds 1–3: 10, 11, 10 failed nets and 13, 12, 12 open, against 8, 11, 10 and 25, 22, 21 (o1–o3); the rails routed in every run (a1–a3). |
| B20 | 2026-11-30 | **Two I²C buses.** Bus 1 stays on the iCE40's bottom pins 62 / 63 for the parts south of the DUT bundle (INA226 0x40 / 0x41 / 0x42, TCA9534 0x20 / 0x21, TMP117); bus 2 on top-bank pins 120 / 121 serves the two north of it (INA226 0x43 AVDD, MCP4728), with its own 4.7 kΩ pull-ups (R63 / R64) beside the INA226. The Pmod moves one block east onto 112–119, spare until now, so the pair sits between the bundle's top pins and the Pmod's lines (planar: the bundle turns west, bus 2 runs north-west above it, the Pmod north). New parts get their designators after every sheet is built (`LATE`), so no placed part is renumbered. | One bus had to run from the iCE40's bottom edge to U17 / U18 at the top of the board: across the whole DUT bundle (down x ≈ 84.6 mm), and down x ≈ 65 mm between the west arrays and J1's west row. SDA or SCL failed in all 12 runs of batches 2–3, at pins on both sides. For the gateware a second I²C master costs nothing. |
| B21 | 2026-12-01 | **The TMP117 (U12, with C59) moves north of J1 onto I²C bus 2**, pins 1 / 6 facing that bus, 7 mm above the bundle's north rows (was 5 mm south of J1). South of J1 it stood in the bundle's south channel, beside RN11 and in the path of RN12's lines, with both bus-1 pins facing the bundle: SDA was open there in every route of batches 6–11 (U12:6 walled in by SCL's track along the package's top edge), and RN12's lines failed beside it. Bus 1 now stays along the south edge (INA226s, TCA9534s). The sensor still logs the board temperature beside the COB; 0x48 does not clash with bus 2's 0x43 / 0x60. The routes of batches 1–11 were on the B20 board and are not rebuilt by the generator any more. |
| B22 | 2026-12-01 | **The DUT_AUX jumper JP1 moves 4 mm east and 2.5 mm south on B.Cu**, to (73.8, 65.5), between C97 and U32. At its template spot, JX / JY + 11, it stood under RN11's FPGA pads, where their fan-out vias go. DUT_CORE and DUT_IO, which meet on its pads, cut diagonally across RN11 to reach it: RN11:7 / 8 were open in 5 of the 6 first passes on the B21 board. It now sits on those rails' own way in from U9 / U11. |
| B23 | 2026-12-01 | **The island's seven lines and the right side's six south-going lines swap pins.** ALERT_IO (to U11), LED1–4 and BTN, whose parts lie south at y 78–87, take 73–76 / 78 / 79, in their parts' west-to-east order; the island takes 80 / 82–85 / 87 / 88. On 82–88 those six ran south on F.Cu past the island pins' fan-outs (two via columns at 0.5 mm pitch) and took the outer column: ADC_DOUT / ADC_CS were open in all three B22 first passes and in 9 of the 12 runs before. The gateware's `pins.pcf` follows (generated). |
| B24 | 2026-12-01 | **The eight 100 kΩ pulls (R55–R62: MODE_*, the TMUX's F_/S_ controls) move from a column at x = 89 (y 56–67) to two columns of four just south of the TCA9534 U33 that drives them**, on B.Cu at (75.5 / 81.0, 74.5–79.3). The old column put 16 B.Cu pads, and the pulls' GND / +3V3 vias, across the channel the DUT bundle crosses between J1 and the iCE40's bottom-left corner, off every one of their own nets' paths. That corner (RN12 / RN13 → U1:39–48, RN11 → U1:33–38) holds all the bundle failures left on the B23 board. |
| B25 | 2026-12-01 | **RN12 (DUT_P39–42 → U1:39–43) leaves the bottom of J1's west column for the spot south of J1 that the TMP117 left (B21)**, beside RN11 and turned as it is, at (66.1, 61.45). Its DUT pads face north, with short stubs from J1:38–41 at the bottom of the west row, and its FPGA pads face south, so its lines run straight east just south of RN11's, in U1:39–43's order. In the column its FPGA pads faced west, away from the iCE40: each line dropped a via west of the array and came back round J1's south end through RN13's via field (RN12:5–8 open in 15 of the 17 runs of batches 12–16). `route_plan.make_job` now picks the west arrays (south / north bus order, fixed stagger, AVOID box) by orientation, FPGA pads beside the DUT pads, not by x alone. The job for the B24 board is unchanged. **Withdrawn the same day:** the B24 board routed completely first (y2, then a second pass), so the generator keeps B24's placement. The orientation test in `make_job` stays: it gives the B24 board the same job. |

## 4. Using it

**Bring-up (any die).** Leave the board in island mode unless the die's pin file uses contacts 12–15 or 28–29 as
digital pins. If it does, set those bits of expander 0x21 for FPGA mode before the census. In FPGA mode the FPGA
sees, compared with the bring-up board:

- **12–14:** +7–9 Ω and ~17 pF on-capacitance (74LVC1G3157).
- **15:** +0.7 Ω and ~55 pF (TS5A3159A).
- **28–29:** +2 Ω (TMUX1112), plus the SMU front end: 10 MΩ and 10 pF to the saturated TIA output on FORCE, and an
  OPA392 input on SENSE.

The census may read that 10 MΩ as a very weak driver.

New for bring-up: on a template die, the SMU measures `analog[0..1]` directly (island mode). On a TT die, the DAC
can drive `analog_18..20` on 13–15.

**Charz (gf803 FPGA die).** Island mode throughout. The bitstream keeps the six FPGA pins high-Z with no pull-up (the
iCE40's pull-ups are fixed in the bitstream). Order: CORE_EN, IO_EN → AVDD_EN → DAC codes → release VS_CLAMP; reverse
to stop. Use the pin map in `gateware/pins.pcf`. The DUT pins are named by COB pad (`dut_p<n>`); the die's pad names
are in the generated README's table and `boards/reference/partition/die_pads.csv`. This differs from v2's
`charz_tester.pcf`, whose digital contacts were packed onto other pins.

## 5. Checked against data sheets (2026-11-28)

Read from the manufacturers' PDFs: the TMUX1112 pinout (corrected, B7), polarity (on at SEL = 1), leakage and Ron;
the SN74LVC1G3157 pinout (1 B2, 2 GND, 3 B1, 4 A, 5 VCC, 6 S; S low = B1), Ron, leakage and current; the TS5A3159A
pinout (1 NO, 2 GND, 3 NC, 4 COM, 5 V+, 6 IN); the TPS22918 pinout (it does not block reverse current when off, which
is why the AVDD switch sits behind the SPDT); OPA392 DBV; the TLV9154 quad pinout; TMP117 pins 1–6; INA226 addresses
and the BOL alert; MCP4728 address, power-on state and output range; LP2985 pinout, dropout and ON threshold; the
REF5040 pinout (pin 3 is TEMP, an output: left open); MT3608 FB 0.6 V and pinout; ASTX-H11 pinout.

## 6. To check before routing and ordering

- **J1 land pattern** (inherited): row spacing, pad size and fitting pads are placeholders. Take them from the HCTL
  HC-PBB40C-70DS drawing.
- **TMP117 thermal pad**: the footprint has an exposed pad (pin 7, tied to GND); confirm the DRV package's EP and
  its connection.
- **AMS1117 dropout at 100 mA** is not given in the data sheet (1.1 V typ / 1.3 V max at 0.8 A). 7.9 V in for 5.92 V
  out leaves 2 V.
- **VS loop stability**: a TLV9154 follower sensing through 1 kΩ / 1 nF (local) and a switch plus 1 Ω shunt into the
  die's VS bus. Simulate it (the `spice` service) with the die's VS bus capacitance before routing.
- **74LVC1G3157 B ports**: abs max VCC + 0.5 = 3.8 V. The island side stays ≤ 3.3 V while the followers work. A
  failed buffer on the 5.9 V rail could exceed that.
- **Boost inductor**: footprint `L_APV_ANR4030` for a 22 µH 4 × 4 mm part (v2: SWPA4030S220MT). Match them.
- **BOM / LCSC numbers** are not carried over yet. v2's `charz_bom.py` priced the island; port it, or reuse its
  `jlc/` cache. Plan §6 put the island at about $20–25 of parts. The mode switches and second expander are a few
  dollars more (not priced).
- **Routing**: route with `--route`, then look over the DUT bundle, the six contact lines under J1 to the back-side
  switches, the FORCE / SENSE runs into the guard, and the USB pair. The stack-up (In2 a *mixed* layer with a +3V3
  pour) is the bring-up board's, which has not been routed yet either. The charz tester v2 found that Freerouting
  could not join pins to a +3V3 plane on a *power* layer (60 left open). If the mixed layer fails the same way, fall
  back to v2's GND/GND inner planes and route +3V3 as tracks.

## 7. Routing plan (2026-11-29, replaces Freerouting)

**Done means:** 0 unconnected and 0 DRC errors (`kicad-cli`, this board's `.kicad_dru`), parity clean, a via on every
SMD ground pad (the kit's `gnd_via_check.py`), GND pour reach ≥ 95 % on F.Cu and B.Cu with no lost piece ≥ 2 mm²,
+3V3 on In2 in one piece, the GUARD pour added. `charz_bringup_board.py --route` rebuilds it from the placement in
minutes, so a placement change never strands hand work.

**Why Freerouting failed (B13), measured:** not capacity. The busiest vertical cut (x = 80 mm, J1 to the RN column)
carries 84 nets; three routable layers hold well over 150 tracks each at 0.254 mm pitch across 70 mm. The failure is
topology Freerouting cannot plan:
- J1 has two 35-pad rows at 0.4 mm pitch (x = 68.4 and 71.6). The west row escapes west, toward the island, but all
  its 28 DUT signals go east to the RN column and the iCE40. Under J1, B.Cu holds the contact-mode switches.
- The island's seven control lines are on bank-1 pins 73–80 (80–88 since B23), on the iCE40's **east** side (far from the island), and
  its I2C is on the south side. All of them must cross the DUT bundle, which spans the board's height between
  x ≈ 65 and 100 mm.
- 193 ground vias were placed and locked before any signal, in front of the fine-pitch escapes.

**Approach: plan the floor, then route in a fixed order with a router written for this board, and check every stage
with KiCad's DRC.** No autorouter on offer fixes the topology. KiCad 10 has none; Freerouting has had two boards and
days of compute; the cloud routers need an account and the design uploaded, and still leave the same planning to do.
"By hand", here, means routes the generator draws, with a maze router doing the point-to-point work under the plan.

- **R0 Floorplan (generator).**
  - Move the island's seven lines to the spare iCE40 pins on the side their corridor reaches (spare I/O: 81, 90 east;
    110, 112–114, 124 north). The bring-up pins stay (B1).
  - Plan J1's west-row escape: a staggered via field west of J1, then under J1 on a layer kept free for it. Move the
    contact-mode cluster if B.Cu is that layer.
  - Reserve a corridor (place and layer) for the ~20 island–FPGA nets.
  - Fix the silk findings (silk_edge_clearance, silk_overlap, silk_over_copper) at the source.
- **R1 Router.** Java 25 (the JDK is on this machine; no C compiler is), one process with a heap of 3 GB or less,
  minutes per run. A* on a 0.05 mm grid over F.Cu / In2 / B.Cu, with clearances computed exactly from this board's
  rules (net-class pairs, via–track 0.18, PTH–track 0.23, edge 0.3, hole–hole), vias, and multi-pin trees. It
  rips up and reroutes, takes per-region layer costs and waypoints, smooths paths, and necks down at fine-pitch pins.
  A KiCad-python bridge exports obstacles, nets and rules, then imports tracks and vias, fills the zones and runs
  DRC.
- **R2 Route, in this order, with DRC after each step:**
  1. The J1 → RN → U1 bundle.
  2. The island–FPGA corridor.
  3. The FPGA periphery: FIFO to FT2232H, USB, flash, Pmod, TCXO, LEDs.
  4. Island-local nets.
  5. Power tracks.
  6. Plane vias for GND and +3V3, which the router places where they block least.
  7. Stitching, the GUARD pour, and the zone fill.
- **R3 Signoff** against the list at the top; renders and README regenerated.

**Gates:**
- G1, after R0: count each corridor's tracks against its room. If the bundle or the corridor does not fit on four
  layers, go to six (F / GND / SIG / SIG / PWR / B), log it and continue.
- G2: if the router leaves a few nets, change the placement in the generator. Don't spend hours tuning costs.
- Every run goes through the memory guard (route4.py's limits). No multi-hour runs; at most six router runs at
  once, each behind the gate (amended 2026-11-30: a run holds ~1.5 GB, the machine 33 GB free of 80, 48 threads).

**Progress.** 2026-11-29: R1 router written: `boards/gen/router/` (`Router.java`, `bridge.py`, and `route_plan.py`,
which refuses to start any step without the memory it needs). First test, stage 1 alone on the unchanged placement,
3 min in one 3 GB JVM: 91 of the 112 DUT-bundle nets routed (F.Cu 1172 mm, B.Cu 238 mm, 76 vias, no In2). The 21
left are all at J1's rows and RN2 / RN12 / RN13, the escape R0 plans. Not yet imported or DRC-checked.

2026-11-30, six layers, the user's placement (B15), whole board in one job (`route_plan.make_job`). Every run below
imported and checked with `kicad-cli` DRC at all severities: **0 errors in every run**, only the 20 silk warnings
of the placement. One 3 GB JVM per run, 17–36 min each, 0.8 GB resident.

| Run | Change | Failed tasks | Unconnected |
|---|---|---|---|
| 1–4 | orderings of bundle / ring / signals | 31–87 | 73–140 |
| 5 | plane vias first (priority 3), then bus / bundle / ring (2), then the rest | 36 | 65 |
| v6a / v6s | escalation (rip higher priority at 4x), failed nets keep what fits / + switches moved (B16) | 35 / 33 | 47 / 42 |
| v7a / v7s | rip penalty 2.0 → 0.5 per node | 31 / 22 | 43 / 51 |
| v8a / v8b | switches moved; soft search weight 2.0 / penalty 0.3, weight 1.6 | 28 / 33 | 39 / 41 |
| v9a / v9b | history 0.3 per conflict, uncapped → 0.02 capped at 0.25 / 0.05 capped at 0.5 | 30 / 36 | 33 / 41 |
| v10a / v10b | **pin-entrance bug fixed** / + only the ring's local nets at priority 2 | 20 / 23 | 26 / 37 |
| v11a / v11b | rip limit 12 → 30, 15 000 iterations / + history 0.05 capped at 1.0 | 19 / 15 | 29 / 26 |
| v12a / v12b | fan-outs, nearest free spot (B17) / + the iCE40's island pins | 18 / 15 | 35 / 23 |
| v13a / v13b | fan-outs at fixed spots (west arrays' stagger, J1 between its rows) / + F.Cu dearer, vias cheaper | 14 / 15 | 22 / 32 |
| v14a / v14b | C103 moved; fan-out limit a length / + rip limit 60, 30 000 iterations | 15 / 12 | 34 / 21 |
| v15a / v15b | U33 turned (its last ground via); DUT rails first in the bundle / rails at priority 3 | 11 / 14 | 21 / 22 |
| rs15a / rs15b | second pass from v15a / v15b, failed nets again with fresh rip budgets | 11 / 14 | 16 / 22 |
| v16a / v16b | J1's analog pins and the iCE40's +1V2 / PLL pins fanned out, J1's strip reserved (VRCOST) | 11 / 10 | 29 / 16 |
| v17a / v17b | + spots outside J1's rows; Default 0.15 mm (B18) / 0.2 mm | 9 / 14 | 33 / 20 |
| v18a / v18b | J1's footprint area 6x / 3x dearer for every net but J1's own (AVOID) | 15 / 9 | 27 / 23 |
| v19a / v19b | TCXO X1 and C32 3 mm further east (they stood in front of the island's U1 pins); AVOID 3 / none | 16 / 13 | 20 / 19 |
| s1–s3 / t1–t3 | seeds 1–3: AVOID 3 / none | 13, 16, 14 / 10, 14, 12 | 18, 17, 31 / 19, 23, 21 |
| o1–o3 / b1–b3 | seeds 1–3, the iCE40's power fan-outs dropped: J1's rail and analog vias outside its rows only / in the strip or outside | 8, 11, 10 / 12, 9, 14 | 25, 22, 21 / 21, 12, 33 |
| a1–a3 / c1–c3 | J1's fan-outs fixed, +3V3 anchors (B19) / + the west arrays' and the iCE40's island-pin fan-outs fixed | 10, 11, 10 / 8, 9, 12 | 13, 12, 12 / 13, 18, 14 (c: 3–4 via_dangling) |
| d1–d3 / e1–e3 | a + the iCE40's island-pin fan-outs fixed / + the west arrays' via field 4x dearer for every other net (AVOID) | 15, 12, 11 / 9, 11, 8 | 26, 15, 15 / 19, 21, 9 |
| f3 (f1–f2, g1–g3 stopped) | two I²C buses (B20), J1's analog vias between its rows first (`--j1 split`), J1 fixed, anchors, AVOID 4 / + the iCE40's +1V2 and PLL pins fixed (`pw`) | 11 | 15 |
| h1–h3 / f3_r1–r3 | f's job, nets in name order, JVMs on memory nodes / second passes from f3 (its failed nets again, fixed fan-outs kept) | 11, 7, 12 / **6**, 7, 11 | 16, 9, 17 / **8**, 9, 13 |
| f3_r1_r4–r6 / h2_r1–r3 | second passes from f3_r1 / from h2 | 10, 6, 15 / 10, 8, 7 | 13, 8, 17 / 11, 8, 16 |
| f3_r1_r7–r9 / f3_r1_ur1–ur2 | second passes from f3_r1 / + the iCE40's island-pin fan-outs fixed | 11, **6**, 8 / 9, 8 | 12, **7**, 9 / 11, 11 |
| f3_r1_r8_n15r1–r2 / n20r1–r2 / r1 | from f3_r1_r8: + every net with copper within 1.5 / 2.0 mm of an open pin routed again (failed nets first) / plain | 12, 10 / **5**, 9 / 10 | 15, 11 / **6**, 11 / 13 |
| …_n20r1_n20r1–r3 / n25r1 / n30r1 | from f3_r1_r8_n20r1: neighbourhood 2.0 / 2.5 / 3.0 mm | 9, 9, 10 / 5 / 10 | 12, 11, 12 / 7 / 17 |
| p1 | a fresh first pass, nets in name order, J1 fixed and the iCE40's +1V2 pins each with a via straight inward under the package (`fix j1,pwin`) | 7 | 9 |
| …_n20r1_w20r1–r2 / _wr1 / p1_r1–r2 / p1_n20r1 | from f3_r1_r8_n20r1, the PWR layer at 1.5 instead of 6.0 (`LCOST PWR 1.5`) with neighbourhood 2.0 / plain / from p1: plain / neighbourhood 2.0 | 7, 9 / **4** / 8, 7 / 9 | 9, 11 / 6 / 10, 8 / 11 |
| q1–q3 / k1–k2 / k3 | **B21 board** (TMP117 on bus 2, north of J1): first passes, PWR at 1.5, seeds 1–3 (q3 net-code order) / + `pwin` / the f3 recipe, PWR at 6.0 | 8, 9, 11 / **6**, 7 / 11 | 9, 12, 11 / **7**, 7 / 13 |
| k1_r1–r2, k1_n20r1 / k2_r1–r2, k2_n20r1 | second passes from k1 / k2, PWR at 1.5: plain / neighbourhood 2.0 | 5, **3**, 7 / 6, 7, 11 | 6, **3**, 7 / 6, 7, 11 |
| k1_r2_r1–r3 / m1–m2, m4 | second passes from k1_r2 (B21) / **B22 board** (JP1 moved): first passes as k1, seeds 1–2 / + the west arrays' fan-outs fixed (`rn`) | 7, 5, 4 / **4**, 7 / 8 | 7, 5, 4 / **4**, 7 / 8 |
| m1_r1–r3 / m6 / x1–x2 | second passes from m1 / B22, + the island pins' fan-outs fixed (`u1`) / **B23 board** (island and LED pins swapped): first passes as k1 | 7, 7, 4 / 7 / **4**, 7 | 7, 11, 4 / 7 / **4**, 8 |
| x1_r1–r3 / x3–x5 | second passes from x1 / B23 first passes, seeds 3–5 | 4, 4, 9 / 8, 5, 7 | 5, 4, 9 / 8, 5, 7 |
| y1–y6 | **B24 board** (the pulls south of U33): first passes as x1, seeds 1–6 | 8, **2**, 3, 5, 5, 4 | 14, **2**, 4, 5, 5, 4 |
| y2_r1–r2, y2_n15r1 / z1–z3 | second passes from y2 (its two: ALERT_CORE / ALERT_IO, each INA226's pin 3 shut in between a GND via and SDA / SCL) / **B25 board** (RN12 south of J1): first passes, seeds 1–3 | **0, 0, 0** / 5, 4, 4 | **0, 0, 0** / 5, 4, 4 |
| rebuild / c1, c3–c6 | **canonical input** (B24, as `--route` now exports it): y2's job, seed 2 / seeds 1, 3–6 | 6 / 6, 3, 2, 2, 3 | 6 / 11, 2, 1, 1, 2 |
| w1–w6 | canonical input, plane vias most constrained first (`Router.java`: every c run left U2:51 without a ground via) | 10, 7, 5, 7, 4, **1** | 9, 7, 5, 8, 4, **1** |
| w6_r1–r3, w6_n15r1 | second passes from w6 | **0, 0, 0, 0** | **0, 0, 0, 0** |
| w6_cr1–cr4, w6_cn15r1 | the same with the routed copper exported in canonical order too (the rebuild's second pass, on KiCad's track order, left FPGA_P39 / P40 open): **the generator's chain** (w6, then seed 1) | **0, 0, 0**, 3, **0** | **0, 0, 0**, 3, **0** |

**Routed (2026-12-01, B24 board):** first pass y2 (seed 2, PWR at 1.5, J1's fan-outs and the +1V2 vias inward locked), then
one second pass (seed 1): 0 failed tasks, 0 unconnected, 0 DRC errors. The two seeds of the second pass and a 1.5 mm
neighbourhood pass all reached 0. What got there were placement changes, each aimed at the spot that failed most in
the batch before: B21 (TMP117 off the bundle's south channel: SDA), B22 (JP1 off RN11's via field), B23 (island and LED
pins swapped: the island pins' fan-outs) and B24 (the pulls off the J1 → iCE40 channel). Each one took the best first
pass down a step: 7/9 → 6/7 → 4/4 → 4/4 → 2/2 (failed / open).

**Reproducible export (2026-12-01).** KiCad 10 stores no net codes: it numbers nets in the order it reads them, and the
generator's footprints (random uuids, saved in uuid order) came in a new order every regeneration, so the same board
gave the router new net codes and a new pad order each time. `bridge.export` now numbers the nets in name order and
writes pads and spokes in reference order; `import_result` maps back by name. Two regenerations now give byte-identical
router input. A result written before this change cannot be imported with the new numbering. And `--route` now routes in a fresh KiCad python (`route_fresh`): in the process that built the board, pcbnew kept the project it made at the first save, before `project_file()` wrote the net classes, so the first rebuild exported every net as Default (no J1 fan-outs, Default widths) and diverged from y2 at once. The batches never saw this: each ran in its own process. With both fixed, the rebuild's job matched y2's line for line and its input differed only in net numbering and line order, yet the route parted from y2's at iteration ~150. The router's result depends on that order (each net's tree grows from its pads in file order), so y2's route cannot be rebuilt: its order came from that day's random footprint uuids. The first `--route` rebuild after that reproduced w6's first pass exactly but not its second: KiCad saves tracks in uuid order too, and every import makes new uuids, so a routed board read back gave the router its copper in a new order. The export now sorts the copper lines as well. From here every run uses the canonical input, which the generator reproduces exactly; batch 19 searches the B24 board again on it.

**Silk (2026-12-01).** `silk()` now draws every group box first, then places each label at the first of a few spots
clear of pads and silk (KiCad's own shape test, `GetEffectiveShape` / `Collide`). A box takes in any part whose
courtyard its outline would cut, and footprint silk past the board edge (the USB-C J2 and the Pmod J3 overhang it) is
dropped. The unrouted board's 26 silk warnings are now 0.

**Plane vias, most constrained first (2026-12-01).** On the canonical order every first pass left U2:51 (FT2232H GND,
0.5 mm pitch) without its ground via: C35, a B.Cu decoupling cap under U2's pins 50 / 51, came first and put its GND
via on U2:51's inward spot, and U2:51's outward spots are under C35. `Router.java` now sorts each PLANE line's pads
by their number of via spots free of the board's fixed copper, then by name: a plane-only run places all 324.

**GND pour (2026-12-01).** On the routed y2 board the pour reached F.Cu 83.8 % / B.Cu 97.3 % before stitching (70 lost
pieces, 757 mm²). Stitching with the board's 0.6 mm via on a 0.25 mm grid joined 29 of 61 pieces (F.Cu 92.4 %). With
the smallest legal via (0.5 / 0.3, the board's own minimums) on a 0.1 mm grid, 40 of 76 (F.Cu 93.1 %, 34 pieces of
2 mm² or more left). Of those, 19 have room for a via on F.Cu and B.Cu but inner-layer tracks under every spot, and
15 have no room at all (strips between parallel buses, such as the Pmod's). `router/pour_repair.py` routes a piece's
fence nets again with its box dearer on its layer (`RCOST`). All pieces at once (83 nets, mostly the DUT bundle's)
opened 4 bundle nets and was undone, so it now goes one piece at a time, largest first, keeping only tries that open
nothing and leave the pour better.

**The board in the repo (2026-12-01, 16:27): the first full `--route` rebuild with stitching and pour repair.** The first
pass matched w6 line for line (1 open: FPGA_P40 → RN12:6); the second pass (seed 1) closed it, 0 unconnected, 0 DRC.
GUARD poured; stitching round 1 placed 61 vias in 86 lost pieces, round 2 found no legal spot in the 27 left (F.Cu
93.3 %, B.Cu 97.6 %, 28 pieces of 2 mm² or more). Pour try 1 (the 35.5 mm² piece at (83.9, 43.6), 4 fence nets: DUT_P5 /
P7, FPGA_P5 / P6) kept, every net closed, but it joined no piece (F.Cu 93.4 %); a try is ~6 min, of which the router
takes 1 s (export, import, DRC with refill, the pour analysis). Try 2 died: `route_plan.resume` loaded the board a
second time in the route process and pcbnew's SWIG gave back a bare SwigPyObject. Each try now runs in its own python
(`pour_repair.one_try`, as the stitch rounds). The board was finished as it stood (the generator's `drc()` with refill
and save, and `renders()`): **0 DRC violations of any severity, 0 unconnected, parity clean; gnd_via_check 210 SMD
ground pads, 209 pass, 1 ignored (U33:2, `gnd_via_ignore.txt`); +3V3 on PWR one piece; GUARD poured (F.Cu, 5
pieces, each on a GUARD pad: DRC has no isolated copper); 3427 tracks, 885 vias.** The README, `facts.json`,
`gateware/pins.pcf` and `renders/route.log` are the 12:04 unrouted run's (the generator writes them after routing);
the next `--route` rebuild rewrites them. Short of §7's bar: F.Cu 93.4 % (95 %) and 28 lost pieces of 2 mm² or more
(none), every one without a legal via spot: 150 mm² together (all 186 lost pieces, 235 mm²), the largest strips
15–25 mm long between the DUT bundle's F.Cu lines (x 71–96, y 39–61). Try 1 suggests the per-piece repair joins little: the fence nets move,
but the piece stays shut by its neighbours on the other layers.

What the runs taught (each fixed in `Router.java`):
- A net that fails on one pin dropped every connection: the final pass now keeps all that fit (+5V0A alone was 16
  open items in run 5), retrying from another start pad when the first is walled in.
- The soft search (the one that finds which nets to rip up) ran out of its pop budget, not out of room: a rip
  penalty of 2.0 per grid node is 40 free steps, so it explored the whole window before crossing one track. Now 0.5,
  with its own budget (`SOFTPOP`) and a greedier heuristic (`SOFTEPS 2.0`).
- History cost was 0.3 per conflict per node against 0.05 for a free step, unbounded; now 0.02, capped at 0.25.
- **The pin-entrance bug** (found from v9a's diagnostics, history 0 next to pins that never routed): a grid node in
  reach of the asking net's own pad *and* another net's track was encoded HARD, because "two nets, one of them
  locked" meant a wall for everyone. A pad whose entrance another net's copper touched could never be reached,
  rip-up or not: RN5:6/7, RN10:6/7, U1:96, J2:A6 failed in every run. The state now records which net is locked.
- The island's +3V3 tree ranks with the plane vias (priority 3): copper is ranked by net, so a +3V3 track laid at
  priority 1 was already a wall for the island's signals.
- After the fix the failures changed character: every one is a rip-limit negotiation, no soft search runs out of
  budget. More rounds (rip limit 30) and stronger history (0.05, cap 1.0) then helped; so did fan-outs (B17).
- A fan-out's 2 mm limit was compared with the search cost, which carries history and rip penalties: next to busy
  pins a 1 mm stub cost more than 2, so the iCE40's island pins found no via (v13a). It is a length now.
- The partial pass left the fan-out via of a pin it then could not reach (`via_dangling`, v12); it removes them now.
- **The outcome is chaotic**: one small change moves 3-5 failures between the same places, so pairs of runs
  stopped telling configurations apart (v15-v19). `SEED n` jitters every step cost by up to 1 %; a
  configuration is now judged on several seeds (`build/route_batch.sh`, six at once), and the best board is
  improved by seeded second passes (`build/resume_batch.sh`). AVOID loses on average (14.3 against 12).
- What stays open is always in the same five places: J1's DUT rails and its FORCE / SENSE pins, the south-west
  arrays RN12 / RN13 (and RN11's lines into U1:33-38), the iCE40's island pins 73-80, SDA / SCL, +1V2.
  Measured on t1: only ~22 nets cross J1's strip, mostly J1's own (its end pins' tracks to RN4 / RN11 run
  along it on F.Cu, and the DIE_* lines leave across it); the rails' stubs into the strip have to cross those.
- Fixing the west arrays' vias (c1–c3) only turned 'no fan-out via for RN12:x' into 'no path to RN12:x': the
  island's lines to the iCE40 and J1 (ADC_CS on SIG2, SCL on B.Cu, SENSE on F.Cu, VG_ISL / VD_ISL / cal_r on SIG3)
  cross the arrays' via field on every layer and wall the vias in. R0's island corridor was never enforced.
- Fixed fan-outs pay only where a via spot is the scarce thing. J1's rails: yes (a). The iCE40's island pins: no,
  fixed they lose (d against a: 12.7 against 10.3 failed nets, 18.7 against 12.3 open). Keeping the island's lines
  out of the west arrays' via field (AVOID 4, e) wins against d (9.3 / 16.3); e3 is the best run so far (8 / 9).
- **Half the machine is slow for this job.** The Threadripper 2970WX has four NUMA nodes and two of them (1, 3) have
  no memory; a router JVM Windows starts there runs 2-3x slower on the same deterministic job (f1: 3000 s to
  iteration 1300; the same job pinned to node 0, 820 s), while still showing one full core busy. Five of batch 5's
  six runs were slow; moving them afterwards did not help (their memory stays where it was), so they were stopped.
  `route_plan.run_router` now starts every JVM with `start /NODE 0|2`.
- Nets are now queued in name order wherever two rank equal (and the east column's bundle top to bottom): they were
  in net-code order, and B20's regeneration, which only added two nets, renumbered and so reshuffled the bundle.
- Second passes (the failed nets from scratch, the rest rippable with fresh budgets, J1's fixed fan-outs found again
  and kept) take a board from 11 / 15 to 6 / 8 (f3_r1), but a second pass from there is as likely to lose: what is
  left sits in the same five places. The generator rebuilds the best chain exactly (`ROUTE_FIRST`, `ROUTE_AGAIN`):
  the router is deterministic, and f3's input export is byte-identical to the current board's.
- The neighbourhood pass (`route_plan.resume(neighbors=r)`) reroutes the crowd round each open pin with the failed
  net queued first in its priority: r = 2.0 mm took f3_r1_r8 from 6 / 7 to 5 / 6 (f3_r1_r8_n20r1, `ROUTE_AGAIN`).
- The +1V2 pins' vias straight inward (`pwin`, laid on the empty board and locked) routed +1V2 completely in the
  first pass, and p1 (7 / 9) is the best first pass so far; laid in a second pass they find the spots under the
  package taken (U1:40 on f3_r1_r8).

Gate amended: at most **six** router runs at once (first two), each behind `memgate.sh` / `route_plan.gate` (one
JVM ≤ 3 GB, ~1.2 GB resident; 33–40 GB free). The "no parallel runs" rule was for the 5 GB Freerouting jobs of B13.
