# matrix die

Switch-matrix characterization die, measured packaged (chip-on-board) with SMUs, optionally
with needles; 300 K, 77 K and 4 K. The plan is [PLAN.md](PLAN.md); every design decision since
the plan was written is in its section 10 (decision log, D1–D20).

## State (2026-11-21)

| Piece | Where | State |
|---|---|---|
| Switch leakage / Ron study | `sim/tswitch/` | done: guarded T-switch with a bootstrapped well (D3) |
| Column at transistor level | `sim/column/` | done: 0.12 % (A1) / 0.15 % (A2) error to 1 mA, ≤ 3.7 pA background at 27 °C (D11, D14, D15) |
| Region A site cell | `charzlib/cells/dutsite.py` | **drawn, DRC-clean + LVS-match** for empty / dogbone nfet / wide pfet / 6 V nfet sites |
| Site tiling | `gen/tile_signoff.py` | 3 × 2 patch DRC-clean + LVS-match |
| Column (16 sites + column switches + S sense) | — | next |
| Row/column decode + scan chain | — | next (Verilog → LibreLane) |
| Regions B, C, D; padframe; floorplan | — | not started |

## Commands (eda container unless noted)

```sh
python3 dies/matrix/gen/site_signoff.py        # site cells: foundry DRC + LVS
python3 dies/matrix/gen/tile_signoff.py        # 3 x 2 abutted patch
# spice container:
python3 dies/matrix/sim/tswitch/study.py       # switch leakage / Ron
python3 dies/matrix/sim/column/column.py       # channel slice, accuracy + floor
```

Shared cells (FETs, switches, select logic, routing, DRC/LVS) come from `charzlib/` at the
repo root; their signoff tests are `python3 -m charzlib.tests.fet_signoff` and
`python3 -m charzlib.tests.switch_signoff`.
