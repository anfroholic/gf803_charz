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
  SPI, AVDD_EN, VS_CLAMP, ALERT_AN). Spare: 81, 90, 110, 112, 113, 114, 124.
- **I²C:** INA226 0x40 core, 0x41 I/O, 0x42 VS, 0x43 AVDD; TCA9534 0x20 (SMU ranges, DAC LDAC) and 0x21 (contact
  modes); TMP117 0x48; MCP4728 0x60.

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
