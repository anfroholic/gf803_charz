# fpga die

FPGA-native characterization die, measured on the iCE40 mezzanine tester at room
temperature. The plan is [PLAN.md](PLAN.md); the tapeout scope for the gf803 run is its
section 11 (decisions F1–F11).

## State (2026-11-25)

| Piece | Where | State |
|---|---|---|
| Analog hard macro `dut_band` (12 lanes × 2 × 32 sites, 744 DUTs) | `gen/band.py`, `gen/lanes.py` | foundry DRC 0 (deep, all decks but density) + LVS match |
| Digital core (SPI registers, 12 lane engines, 32 lane pins, 32 × 16 ROs) | `rtl/`, `rtl/REGMAP.md` | `tb/run.sh`: lint ×3, RO cells 28/28, fuzz 200k cycles, tb_chip 93/93 at N = 12, 14, 16 |
| 6 V switch Ron at 3.3 V drive | `sim/ron33/` | done (F8) |
| Chip (template padring, band placement, PDN) | `asic/` | floorplan + pads + PDN pass; full flow in progress |

## Commands

```sh
# eda container
python3 dies/fpga/gen/build_band.py                     # band -> build/fpga/band (+ DRC/LVS)
python3 dies/fpga/gen/build_band.py --rows 4 --lanes 2  # quick check, one n and one p lane
bash dies/fpga/tb/run.sh                                # RTL regression
# host (Git Bash), needs build/fpga/band and ../gf180mcu-project-template
bash dies/fpga/asic/harden.sh                           # full LibreLane chip flow
STUB=1 bash dies/fpga/asic/harden.sh --to OpenROAD.GeneratePDN   # floorplan/PDN check only
# spice container
python3 dies/fpga/sim/ron33/ron.py
```

`asic/config.yaml` is the source config; `asic/emit.py` fills in the band position, the
PDN phase and the RTL file list and writes `config.gen.yaml`, which is what LibreLane reads.
Runs land in `asic/runs/` (gitignored), final views in `build/fpga/asic/final`.
