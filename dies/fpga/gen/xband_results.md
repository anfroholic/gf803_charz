# dut_band v3 (crossbar + switched-site lanes) — signoff, 2026-11-27

`python3 dies/fpga/gen/build_xband.py` (eda container, `PDK_ROOT=/pdk`) → `build/fpga/xband/`.
PLAN.md F14, F15, F16. The v2 band (all crossbar, 66,711 DUTs) is kept in `build/fpga/xband_v2/`.

| | |
|---|---|
| Size | 2916.00 × 3258.94 µm (v2 the same; v1: 2916.00 × 2994.34) |
| DUTs | 52,784: 52,652 crossbar + 132 switched-site (v2: 66,711; v1: 744) |
| Distinct geometries | 806 (v2: 801) |
| Foundry KLayout DRC | **0** (variant D, deep, all decks but density), 3015 s |
| Foundry KLayout LVS | **match**, 1527 s |
| Bottom pins | 636 (per lane RA[15] RB[16] CA[6] CB[8] + 8 CTRL) + 8 top globals; same names and count as v2 |
| LEF M5 OBS | open at x 0–34 (full height) and x 0–208 above the lane-0 spines (`band.py` `M5_FREE_*`, analog pad routes) |

| Lane | Type | Kind | Contents | Rows | Columns | DUTs |
|---|---|---|---|---|---|---|
| 0 | crossbar | n | nfet_03v3 W×L grid | 215 | 28 | 5,805 |
| 1 | crossbar | n | nfet_03v3 Pelgrom (6 geometries) | 208 | 39 | 7,904 |
| 2 | crossbar | n | nfet_03v3 LOD (S/D +0.5…4 µm, L 0.28 and 1) + part of a second grid | 224 | 16 | 3,584 |
| 3 | crossbar | n | nfet_06v0 W×L grid | 221 | 20 | 4,199 |
| 4 | crossbar | n | nfet_06v0 Pelgrom + LOD | 218 | 26 | 5,450 |
| 5 | crossbar | n | nfet_03v3 dense min geometry + Pelgrom | 207 | 35 | 7,038 |
| **6** | **sites** | n | 33 geometries × 2 (03v3 W/L sweeps, Pelgrom geometries, 2/5 fingers, LOD 4 µm; 06v0 W/L) | 34 | 2 | 66 |
| 7 | crossbar | p | pfet_03v3 W×L grid | 220 | 23 | 4,840 |
| 8 | crossbar | p | pfet_03v3 Pelgrom + LOD | 215 | 30 | 6,235 |
| 9 | crossbar | p | pfet_06v0 W×L grid | 224 | 15 | 3,360 |
| 10 | crossbar | p | pfet_06v0 Pelgrom + LOD | 223 | 20 | 4,237 |
| **11** | **sites** | p | as lane 6, p devices | 34 | 2 | 66 |

Every crossbar lane has one empty column (switches and line only) as the leakage standard;
every site column's row 0 is an empty site (the switch floor). The per-DUT manifest
(`manifest.csv`: lane, row, column, predecode bits or ROW/COL band pins, device, W, L, S/D extra,
fingers, x/y, `lane_type` xbar/site) is written next to the GDS.

**Switched-site lanes (F16).** v1 sites (`charzlib` `Site`: guarded T-switches, Kelvin force and
sense at the DUT, ~0.1 pA typical off-switch floor) behind a crossbar lane's pins: select bit r =
ROW r (r < 34), bits 34/35 = COL 0/1, bits 36–44 unused stubs. RTL: `XB_SITE_LANES`
= 32'h840, `XB_SITE_ROWS` = 34, register `LANE_TYPE` (0x05).

**LOD fix (F16).** `Mosfet`'s default name now carries `sd_extra`. Before, every LOD device
(v1 and v2) shared the plain device's cached cell, so the S/D-extension study was not in the
layout; LVS cannot see that (W and L equal). The real LOD columns are up to 8 µm wider, which is
why lanes 2, 4, 8 and 10 hold fewer DUTs than in v2 (−3,795, filler and lane 2's second grid).

**Row predecode width (F15).** Each RA line costs 1.12 µm of array width. At this height, drawn
without signoff (v2): RA 13 → 66,659 DUTs, RA 14 → 66,876, RA 15 → 66,711. Kept 15.

Off-state leakage of an unselected crossbar DUT on the selected column (ngspice, 27 °C,
|Vds| = 3.3 V, Vgs = 0): nfet_03v3 10/0.28 is 8.9 pA typ / 175 pA ff, nfet_03v3 1/0.28 is
0.6 / 12 pA, pfet_03v3 10/0.28 is 0.7 / 2.7 pA, and the 06v0 devices are ≤ 0.9 / 4 pA. A column
holds up to 223 off DUTs; its background is measured with every row off (row 239,
`XB_EMPTY_ROW`) and subtracted. Site lanes have no such background.

History: v2 first built at 2916 × 2994.34 (61,960 DUTs), rebuilt after the M5 corridor fix
(F13), grown by F15 to 66,711 DUTs (DRC 0, LVS match; chip run `RUN_2026-11-26_17-34-56`: LVS
match, DRC 0), then v3 (F16).
