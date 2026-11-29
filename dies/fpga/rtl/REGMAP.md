# chip_core — pins, SPI protocol, register map

The digital core of the FPGA-native charz die, tapeout v1 ([PLAN.md](../PLAN.md) §11).
The tester gateware and the Python API are written against this page. RTL is in this folder;
`fpga_defines.vh` sets the build parameters:

| Define | Value | Meaning |
|---|---|---|
| `DUT_BAND_XBAR` / `DUT_BAND_V1` | XBAR (default) | dut_band version, chosen once in `fpga_defines.vh`: **v3, crossbar lanes plus switched-site lanes** (PLAN.md F14, F16), or v1 switched sites with `-DDUT_BAND_V1`. `ID` and the `PARAMS` version byte say which one is on the die (0x03 / 0x01) |
| `XB_SITE_LANES` | `32'h0000_0840` | v3: bit l = lane l is a **switched-site lane** (v1 sites behind the crossbar pins): lanes 6 (n) and 11 (p). Read it back from `LANE_TYPE` (0x05). 0 = all crossbar (v2) |
| `XB_SITE_ROWS` | 34 | v3: rows per site-lane column, row 0 the empty reference site |
| `N_DUT_LANES` (N) | 12 | DUT lanes in `dut_band`; lane pins 0..N-1 carry them (12..16 supported) |
| `ROWS_PER_LANE` (R) | 240 (v2) / 32 (v1) | v2: addressable rows (15 × 16 predecode; each lane draws ~206..224, see the band manifest). v1: rows per column, row 0 the empty reference site (2..32) |
| `RO_PER_BANK` (M) | 16 | Ring oscillators per RO bank (32 banks, one per lane pin) |

Read N, R and M back from `PARAMS` (0x01) and the lane types from `LANE_TYPE` (0x05); software
must not hard-code them. Which (row, column) of a lane holds which DUT is in the band's
`manifest.csv` (`lane_type` column: `xbar` or `site`).

Clock: `clk` pad, 12 MHz nominal from the tester; the design is built to close at 25 MHz.
`Tclk` below is its period. All registers reset to 0 on `rst_n` low (asynchronous assert,
2-flop synchronous release).

---

## 1. Pins (chip_core index)

| Pin | Dir | Function |
|---|---|---|
| `input_in[0]` | in | SCK |
| `input_in[1]` | in | MOSI |
| `input_in[2]` | in | CS_N (active low) |
| `input_in[3]` | in | SYNC: rising edge releases every armed SINGLE lane |
| `input_in[4..7]` | in | spare, readable in `ST_IN[7:4]` |
| `bidir[0]` | out | MISO (Hi-Z while CS_N is high, unless `CTRL.MISO_DRIVE`) |
| `bidir[1]` | out | ALERT (source chosen by `CTRL.ALERT_SEL`, §6) |
| `bidir[2..13]` | out | lane pins L0..L11 |
| `bidir[14]` → `bidir[15]` | in → out | soft loopback A (`CTRL.LB_A`) |
| `bidir[16..23]` | out | lane pins L12..L19 |
| `bidir[24]` | out | RO debug: selected bank's raw ring, ÷1..÷128 (`CTRL.DBG_RO_*`) |
| `bidir[25]` | out | CMP debug: raw comparator of lane `CTRL.DBG_CMP_LANE` |
| `bidir[26]` → `bidir[27]` | in → out | soft loopback B (`CTRL.LB_B`) |
| `bidir[39..28]` | out | lane pins L20..L31 (L20 on `bidir[39]`, L31 on `bidir[28]`) |
| `analog[0..5]` | — | FORCE, SENSE, AVDD, VG, VD, VS: wires straight to `dut_band` |

Lane pin k ↔ pad: `k < 12: bidir[2+k]`, `12 ≤ k < 20: bidir[4+k]`, `k ≥ 20: bidir[59-k]`.

Every bidir pad also has a test mode (`PADMODE`, §5). `input_pu/pd` are always 0.
Normal-function outputs drive with `cs = 0` (CMOS input), `sl = CTRL.SLEW`, `ie = 0`
(`ie = 1` on the input pads 14, 26 and on Hi-Z pads).

---

## 2. SPI protocol

Mode 0 (CPOL = 0, CPHA = 0), MSB first, CS_N low for the whole transaction. The chip
oversamples SCK, MOSI and CS_N with 2-flop synchronizers in the `clk` domain.

```
CS_N  ‾‾\_________________________________________________________/‾‾‾
MOSI      [W A6 A5 A4 A3 A2 A1 A0][D31 ... D0 (word 0)][D31 ... D0 (word 1)] ...
MISO      [ 1  0  1  0  0  1  0  1][R31 ... R0 (reg A) ][R31 ... R0 (reg A+1)] ...
```

- **Command byte** `{W, A[6:0]}`: W = 1 write, W = 0 read; A = word address.
- **Data words**, 32 bits each. Word k addresses `A + k` (7-bit, wraps). Any number of words.
- **MISO always returns the register's value before the write** (read-before-write), so a
  write also reads back the old value. During the command byte MISO shifts `0xA5`, a
  link check on every transaction.
- A word is written when its 32nd bit is received. A transaction cut short by CS_N rising
  writes nothing for the incomplete word.
- Reserved bits read 0; write 0 to them. Read-only registers ignore writes. Unmapped
  addresses read 0.

**Timing** (`Tclk` = chip clock period):

| Parameter | Min |
|---|---|
| SCK high, SCK low | 2 Tclk each (SCK ≤ clk/4; clk/6 or slower recommended) |
| CS_N low → first SCK rising edge | 4 Tclk |
| last SCK falling edge → CS_N high | 1 Tclk |
| CS_N high between transactions | 4 Tclk |

The chip samples MOSI on SCK rising edges (2–3 Tclk late, through the synchronizers; MOSI
must be stable from 1 Tclk before to 1 Tclk after the edge, which mode 0 gives).
**MISO changes 2–3 Tclk after each SCK rising edge** (not on the falling edge), so the
master samples MISO on the SCK rising edge, as in mode 0: the bit is valid from ≤ 3 Tclk
+ pad delay after the previous rising edge until ≥ 2 Tclk after the sampling edge.

Example (Python-ish, `xfer(bytes) -> bytes` full duplex):
```
def rd(a, n=1):  r = xfer([a & 0x7F] + [0]*4*n);  assert r[0] == 0xA5;  return words(r[1:])
def wr(a, *v):   r = xfer([0x80 | a] + bytes_be(v)); return words(r[1:])   # old values
```

---

## 3. Register map

| Addr | Name | Access | Reset | Content |
|---|---|---|---|---|
| 0x00 | `ID` | RO | `0x6F803F03` | constant: "6F"(gf) "803"(run) "F"(fpga die) "03"(v3 band: crossbar + switched-site lanes; `0x6F803F01` on a v1-band build) |
| 0x01 | `PARAMS` | RO | — | `[7:0]` RTL version (0x03 v3 band, 0x01 v1), `[15:8]` N, `[23:16]` R, `[31:24]` M |
| 0x02 | `SCRATCH` | RW | 0 | 32 bits, no function |
| 0x03 | `CTRL` | RW | 0 | global controls, §3.1 |
| 0x04 | `CMD` | WO (reads 0) | — | one-shot commands, §3.2 |
| 0x05 | `LANE_TYPE` | RO | — | `[15:0]` bit l = lane l is a switched-site lane (`XB_SITE_LANES`; lanes ≥ N read 0; every lane on a v1 build), `[23:16]` rows per site column (`XB_SITE_ROWS`; R on a v1 build) |
| 0x08 | `ST_DONE` | RO | — | `[15:0]` DONE per lane, `[31:16]` ARMED per lane |
| 0x09 | `ST_BUSY` | RO | — | `[15:0]` BUSY per lane, `[31:16]` CMP per lane (synchronized) |
| 0x0A | `ST_IN` | RO | — | `[7:0]` `input_in[7:0]`, `[15:8]` `bidir_in[39:32]`, `[31:16]` SYNC_COUNT |
| 0x0B | `ST_BIDIR` | RO | — | `bidir_in[31:0]` |
| 0x10 | `LANE_ALL` | WO (reads 0) | — | broadcast: writes the word to every `LANE[l]` |
| 0x11 | `PIN_ALL` | WO (reads 0) | — | broadcast: writes the word to every `PIN[k]` |
| 0x18–0x1C | `PADMODE[0..4]` | RW | 0 | pad test modes, 8 pads per word, §5 |
| 0x20–0x2F | `LANE[0..15]` | RW | 0 | DUT lane l config, §4.1 (only l < N exist; others read 0) |
| 0x40–0x5F | `PIN[0..31]` | RW | 0 | lane pin k config, §4.3 |

Status bits for lane l are at bit l (lanes ≥ N read 0). All status inputs (`input_in`,
`bidir_in`, CMP) pass through 2-flop synchronizers; `ST_*` are sampled when the command
byte's last bit arrives (or, in a burst, when the previous word completes).

### 3.1 `CTRL` (0x03)

| Bits | Field | Meaning |
|---|---|---|
| 0 | `SLEW` | 1: slow slew on every bidir pad (`bidir_sl`) |
| 1 | `LB_A` | 1: soft loopback A, `bidir[15]` drives `bidir_in[14]` (combinational) |
| 2 | `LB_B` | 1: soft loopback B, `bidir[27]` drives `bidir_in[26]` |
| 3 | `MISO_DRIVE` | 1: MISO driven also while CS_N is high |
| 5:4 | `ALERT_SEL` | ALERT source: 0 ALL_DONE, 1 ANY_DONE, 2 ALL_ARMED, 3 SYNC (§6) |
| 11:8 | `DBG_CMP_LANE` | lane whose raw CMP drives `bidir[25]` (≥ N: 0) |
| 20:16 | `DBG_RO_BANK` | RO bank whose raw (selected) ring drives the debug path |
| 23:21 | `DBG_RO_TAP` | debug divider: 0 = raw, t = raw / 2^t (t = 1..7) |
| 24 | `DBG_RO_EN` | 1: `bidir[24]` = debug RO signal; 0: `bidir[24]` = 0 |

The debug path only shows a bank whose ring is running (its `PIN[k].RO_EN` = 1); the lane
pin of that bank can be set to source 0 meanwhile.

### 3.2 `CMD` (0x04, write-only, bits act once)

| Bits | Field | Meaning |
|---|---|---|
| 0 | `SYNC` | software SYNC: releases armed SINGLE lanes, exactly like a SYNC pad edge |
| 1 | `CLR_DONE` | clear every lane's DONE flag |
| 31:16 | `RESTART[15:0]` | restart lane l's engine (bit 16+l), as a write to `LANE[l]` would |

`SYNC_COUNT` (`ST_IN[31:16]`) counts SYNC events (pad edges and `CMD.SYNC`), wrapping at
2^16, so the tester can confirm a SYNC arrived.

---

## 4. DUT lanes, lane pins, RO banks

### 4.1 `LANE[l]` (0x20 + l) and `LANE_ALL` (0x10)

v3 band (default build), **crossbar lanes** (`LANE_TYPE` bit l = 0):

| Bits | Field | Meaning |
|---|---|---|
| 5:0 | `COL` | column c (0..47; c ≥ 48 selects nothing). Columns a lane did not draw connect nothing |
| 6 | `SEL` | 1: turn on row r's gates (VG) and connect column c to the lane buses; 0: no site |
| 31:24 | `ROW` | row r (0..239; r ≥ 240 selects nothing). Rows a lane did not draw drive nothing |

The band decodes row r as RA[r >> 4] & RB[r & 15] and column c as CA[c >> 3] & CB[c & 7];
the RTL drives those four one-hot groups (or all zero). **Column background:** select row 239
(no lane draws more than 237 rows): column c is on the lane buses with every gate of the lane
off, so the reading is the column's off-state leakage, to subtract from its DUTs (PLAN.md F14).

v3 band, **switched-site lanes** (`LANE_TYPE` bit l = 1; lanes 6 and 11): the same `ROW` and
`COL` fields, decoded as v1 sites. Row r (0..33; r ≥ 34 selects nothing), row 0 = the empty
reference site; column c (0/1; c ≥ 2 selects nothing, no ROW either). The lane's select bus
carries one-hot ROW[r] in bits 0..33 and COL[c] in bits 34..35 (band pins RA0..14, RB0..15,
CA0..2 = ROW0..33; CA3/CA4 = COL0/COL1; CA5 and CB are unused). The DUT is Kelvin-connected
through guarded switches: FORCE/SENSE reach its own drain (no column-line correction) and the
off-switch floor is ~0.1 pA typical (PLAN.md F4, F16). There is no column background to
subtract; the empty site (row 0) measures the switch floor.

v1 band (`-DDUT_BAND_V1`):

| Bits | Field | Meaning |
|---|---|---|
| 4:0 | `ROW` | row r of the site (0..R-1; r ≥ R selects nothing). Row 0 = empty reference site |
| 5 | `COL` | column c (0/1) |
| 6 | `SEL` | 1: connect site (r, c) to the lane buses (ROW/COL one-hot); 0: no site |

Both versions:

| Bits | Field | Meaning |
|---|---|---|
| 7 | `POL` | 0 n lane: precharge high, DUT discharges DF, trip = CMP falling. 1 p lane: precharge low, DUT charges DF, trip = CMP rising |
| 9:8 | `MODE` | 0 OFF/SMU, 1 HOLD, 2 SINGLE, 3 AUTO (§4.2) |
| 10 | `FSEL` | close the FORCE T-switch (lane DF bus ↔ FORCE pad) |
| 11 | `SSEL` | close the SENSE T-switch (lane DS bus ↔ SENSE pad) |
| 12 | `CEN` | comparator enable (forced on in SINGLE and AUTO) |
| 23:16 | `T_PRE` | precharge length in clk cycles (0 and 1 both mean 1) |

**Every write to `LANE[l]` (or `LANE_ALL`, or `CMD.RESTART`) restarts that lane's engine**:
the state goes to PRECHARGE (or idle in OFF), `T_PRE` counts from zero, DONE and the AUTO
toggle clear, and a running SINGLE pulse is cut. `LANE_ALL` writes the identical word to
every lane (parallel mode: every lane on the same site index).

`POL` only sets how CMP is read. The precharge level is the shared VD bus, which the tester
sets (high for n lanes, low for p lanes).

**Hard interlocks** (in RTL; no register can override them):

- PRE and FSEL are never both on in a lane (that would short FORCE to VD). If `FSEL` = 1,
  the precharge request is ignored (FORCE wins) and the timing modes stall in PRECHARGE.
- Break-before-make, ≥ 2 full clk cycles: PRE turns on only after FSEL has been off for
  2 cycles, and FSEL only after PRE has been off for 2 cycles. The site select (v1 ROW/COL,
  v2 RA/RB/CA/CB) goes all-zero for
  ≥ 2 cycles before any site is (re)connected, including after reset and after `SEL` 0 → 1.
- Reset (asynchronous, no clock needed): site select all zero, FSEL = SSEL = PRE = CEN = 0
  (FSELB = SSELB = PREB = 1).
- FSEL/FSELB, SSEL/SSELB, PRE/PREB each come from two flops on the same clk edge with no
  logic between flop and macro pin. The site-select lines are flop outputs too.

So a site change takes 3 clk cycles before the new site is connected (1 to drop, 2 gap).

### 4.2 Engine modes

| Mode | PRE | Lane signal (pin source 1) |
|---|---|---|
| 0 OFF/SMU | off. FSEL/SSEL/CEN as their bits (SMU path: one lane at a time) | 0 |
| 1 HOLD | on (unless FSEL) | 0 |
| 2 SINGLE | on until SYNC, then off until the trip is seen, then on again | trip pulse, undivided |
| 3 AUTO | free-running: off until trip, on for `T_PRE`, off, … | toggles once per trip, through the prescaler |

**Precharge count.** `T_PRE` counts clk cycles during which PRE is on *and* the site has
reached its configured value, starting at the last write to the lane.

**SINGLE.** States: PRECHARGE (`T_PRE` cycles) → ARMED (PRE held on) → *release* →
RELEASED (BUSY) → trip seen → PRECHARGE → ARMED …
- *Release*: on the rising edge of SYNC (pad edge, 3rd clk rising edge after it through
  the synchronizer; or `CMD.SYNC`) every ARMED lane releases **on the same clk edge**:
  PRE falls and the lane's trip flop sets, so the lane pin rises on that clk edge.
- *Trip*: the first time CMP (polarity-corrected) trips, it clears the trip flop
  **asynchronously**, so the lane pin falls at the comparator's own edge, not on clk.
  Once cleared, the flop cannot set again until the next release, so comparator chatter
  after the first trip does not reach the pin. **Pulse width = release-to-trip time**
  (measured by the FPGA). A lane that was not precharged at release (CMP already tripped)
  gives a zero-width pulse (no rising edge on the pin).
- The engine sees the trip through a 2-flop synchronizer, sets DONE, and re-precharges
  and re-arms by itself (after `T_PRE`). DONE stays set until the lane's next release (or
  `CMD.CLR_DONE` / a restart). ARMED and BUSY are in `ST_DONE` / `ST_BUSY`.
- SYNC is ignored by lanes that are not ARMED (still precharging, or still waiting for a
  trip). A lane that never trips (no site, empty site with tiny leakage) stays BUSY until
  it is restarted (rewrite `LANE[l]` or `CMD.RESTART`).

**AUTO.** Release; the trip is seen through the synchronizer; PRE on for `T_PRE` cycles;
release again. Each cycle takes `L = ceil(t_trip / Tclk) + 3 + max(T_PRE, 1)` clk cycles
(t_trip from release; the +3 is synchronizer + decision + PRE turn-on). The lane signal
toggles once per cycle, so the pin frequency is `f = 1 / (2^(p+1) · L · Tclk)` with
prescaler p. AUTO is quantized to Tclk per cycle (use the average over many cycles, or
SINGLE for a continuous-time measurement).

### 4.3 `PIN[k]` (0x40 + k) and `PIN_ALL` (0x11)

| Bits | Field | Meaning |
|---|---|---|
| 1:0 | `SRC` | 0: constant 0. 1: DUT lane k (0 for k ≥ N). 2: RO bank k. 3: clk/2 (pin frequency clk / 2^(p+1)) |
| 7:4 | `PSC` | prescaler p: output = source / 2^p (p = 0..15) |
| 11:8 | `RO_SEL` | ring (0..M-1) enabled in RO bank k |
| 12 | `RO_EN` | 1: run the selected ring of bank k (0: every ring of bank k stopped) |

Source 1 in SINGLE mode bypasses the prescaler (the pulse is combinational from the trip
flop to the pad). Every other source goes through a 15-stage ripple divider; its taps are
flop outputs selected by a static mux, so the output is glitch-free while `SRC`/`PSC` are
held (changing them, or rewriting the lane's `MODE`, may produce one short pulse on the
pin; ignore the pin while reconfiguring). `RO_EN`/`RO_SEL` work regardless of `SRC`,
so a ring can run for the debug pin while the lane pin shows something else.

RO source frequency at the pin: `f_ring / 2^(p+1)` (the bank's first ÷2 stage sits right
after the ring mux).

### 4.4 RO banks

32 banks; bank k feeds lane pin k. Each bank: M identical rings of standard cells
(`gf180mcu_fd_sc_mcu7t5v0`), only the selected one enabled; an M:1 mux; a ÷2 flop; then the
lane prescaler. Ring stage 0 is a `nand2_1` (A1 = feedback, A2 = enable); multi-input
stages take their side inputs from the enable so they act as inverters/buffers. Every ring
cell and net is named `*ro_stg*` (the LibreLane resizer must not touch `.*ro_stg.*`).

Stage counts target ≈ 80 MHz at tt/25 °C/3.3 V. Estimate: NLDM tables of the PDK liberty,
each stage loaded by the next stage's input pin + 4 fF of wire, iterated to a
self-consistent slew; period = Σ (rise + fall) over the ring. Real wiring adds load, so
silicon will likely run somewhat slower.

| Bank | Cell | Stages (incl. NAND) | est. f tt 25 °C 3.3 V | ss 125 °C 3.0 V | ff −40 °C 3.6 V |
|---|---|---|---|---|---|
| 0–3 | inv_1 | 33 | 77.8 MHz | 40.8 | 129.9 |
| 4 | inv_2 | 41 | 79.7 | 41.7 | 132.5 |
| 5 | inv_4 | 45 | 80.9 | 42.2 | 133.8 |
| 6 | inv_8 | 45 | 79.2 | 41.1 | 131.6 |
| 7 | clkinv_1 | 29 | 78.6 | 40.9 | 132.1 |
| 8 | clkinv_4 | 43 | 79.5 | 41.5 | 132.7 |
| 9 | nand2_1 | 25 | 78.7 | 40.3 | 133.5 |
| 10 | nand2_2 | 29 | 81.7 | 41.6 | 139.0 |
| 11 | nand2_4 | 31 | 79.0 | 39.9 | 135.1 |
| 12 | nor2_1 | 19 | 83.1 | 41.5 | 145.6 |
| 13 | nor2_2 | 25 | 79.4 | 40.0 | 138.6 |
| 14 | nor2_4 | 25 | 80.7 | 40.3 | 141.6 |
| 15 | nand3_1 | 19 | 80.8 | 40.4 | 139.7 |
| 16 | nor3_1 | 15 | 78.3 | 38.6 | 139.6 |
| 17 | nand4_1 | 17 | 75.3 | 37.3 | 131.5 |
| 18 | nor4_1 | 13 | 73.9 | 36.2 | 133.5 |
| 19 | aoi21_1 | 17 | 84.4 | 41.8 | 148.8 |
| 20 | oai21_1 | 17 | 80.9 | 39.9 | 143.1 |
| 21 | aoi22_1 | 21 | 78.0 | 38.9 | 136.2 |
| 22 | oai22_1 | 15 | 84.2 | 42.1 | 146.8 |
| 23 | xor2_1 (as buffer) | 15 | 78.3 | 39.0 | 137.6 |
| 24 | xnor2_1 (as inverter) | 13 | 84.0 | 41.5 | 148.6 |
| 25 | buf_1 | 18 | 77.9 | 39.7 | 133.2 |
| 26 | buf_4 | 25 | 79.6 | 41.4 | 132.9 |
| 27 | clkbuf_1 | 18 | 81.1 | 41.8 | 137.4 |
| 28 | mux2_1 | 11 | 80.8 | 39.7 | 143.2 |
| 29 | dlyb_1 | 5 | 82.4 | 39.8 | 149.5 |
| 30 | inv_1, fanout 4 (3 dummy inv_1 per stage) | 13 | 78.8 | 41.6 | 130.4 |
| 31 | inv_1, long | 97 | 26.6 | 14.0 | 44.4 |

Banks 0–3 give 64 identical inv_1 rings for mismatch statistics. Bank 31 has 3× the stages
of banks 0–3: the period difference gives the per-stage delay free of the fixed mux/divider
overhead. 13,984 ring cells in total, ≈ 0.25 mm² of cell area. The rings run from the core
VDD.

### 4.5 RO debug pin (`bidir[24]`)

`CTRL.DBG_RO_EN` = 1 puts the raw (undivided) mux output of bank `DBG_RO_BANK` through a
7-stage ripple divider with tap `DBG_RO_TAP` on `bidir[24]`: tap 0 = raw ring frequency
(up to ≈ 150 MHz at ff: too fast for the pad and the FPGA, use tap ≥ 2 there).

---

## 5. Pad test modes (`PADMODE[w]`, 0x18 + w)

Pad i uses `PADMODE[i / 8]` bits `[4·(i mod 8) + 2 : 4·(i mod 8)]` (bit 3 of each nibble
reserved). Modes apply to every bidir pad, including MISO and ALERT.

| Mode | oe | out | ie | pu | pd | cs | Use |
|---|---|---|---|---|---|---|---|
| 0 | normal | normal | normal | 0 | 0 | 0 | normal function |
| 1 | 0 | – | 1 | 0 | 0 | 0 | Hi-Z (released pin; read the level in `ST_BIDIR`/`ST_IN`) |
| 2 | 1 | 0 | 1 | 0 | 0 | 0 | drive 0 |
| 3 | 1 | 1 | 1 | 0 | 0 | 0 | drive 1 |
| 4 | 0 | – | 1 | 1 | 0 | 0 | weak pull-up only |
| 5 | 0 | – | 1 | 0 | 1 | 0 | weak pull-down only |
| 6 | 0 | – | 1 | 0 | 0 | 1 | Hi-Z with Schmitt input |
| 7 | normal | normal | 1 | 0 | 0 | 0 | normal function, input enabled (read back own output) |

`sl` = `CTRL.SLEW` in every mode. Setting MISO (pad 0) to a non-normal mode breaks SPI
reads (writes still work, so it can be set back).

Harness decay measurement: drive the pin from the FPGA (or mode 2/3), switch to mode 1, 4
or 5 and time the decay at the FPGA, or read `ST_BIDIR` repeatedly.

---

## 6. ALERT (`bidir[1]`), registered

| `ALERT_SEL` | ALERT = 1 when |
|---|---|
| 0 ALL_DONE | no lane BUSY and at least one lane DONE: rises when the last lane released by a SYNC trips, falls at the next release |
| 1 ANY_DONE | any lane DONE |
| 2 ALL_ARMED | at least one lane in SINGLE and every SINGLE lane ARMED: ready for SYNC |
| 3 SYNC | synchronized SYNC pad level (checks the SYNC path and its latency) |

---

## 7. Typical sequences

```
# link
assert rd(ID) == 0x6F803F03;   // 0x6F803F01 on a v1-band build;  N, R, M = params(rd(PARAMS))
site_lanes, site_rows = lane_type(rd(LANE_TYPE))     # which lanes decode (ROW, COL) as v1 sites

# parallel timing measurement, every lane on site (r, c), n lanes
wr(PIN_ALL,  SRC=1)                                   # lane pins show the DUT lanes
wr(LANE_ALL, ROW=r, COL=c, SEL=1, POL=0, MODE=SINGLE, T_PRE=16)
wr(CTRL, ALERT_SEL=2); wait ALERT                     # all armed
wr(CTRL, ALERT_SEL=0); pulse SYNC                     # FPGA times every lane pin's pulse
wait ALERT; rd(ST_DONE)                               # all tripped; lanes re-arm by themselves

# SMU calibration of one lane: comparator trip voltage
wr(LANE[l], ROW=0, COL=c, SEL=1, MODE=OFF, FSEL=1, SSEL=1, CEN=1)
wr(CTRL, DBG_CMP_LANE=l)                              # ramp FORCE, watch bidir[25] or ST_BUSY.CMP

# ring oscillator k, ring i, pin divided by 2^(p+1)
wr(PIN[k], SRC=2, PSC=p, RO_SEL=i, RO_EN=1)

# harness: release all lane pins to the weak pull-up, time the rise at the FPGA
wr(PADMODE[0..4], 0x44444440)                         # keep MISO (pad 0) normal
```
