# gf803_charz — open GF180MCU characterization dies

Two characterization dies for wafer.space GF180MCU (gf180mcuD) full slots, generated from
Python and checked with the foundry KLayout DRC/LVS decks. They live in one repo and share
one library; each die keeps its own plan, generators, simulations and outputs.

| Die | Folder | Measured with | Status |
|---|---|---|---|
| **matrix** — switch-matrix DUT array, direct-pin structures, manual-probe field, ROs | [`dies/matrix/`](dies/matrix/) ([plan](dies/matrix/PLAN.md)) | packaged (chip-on-board) + SMUs, optional needles; 300 K / 77 K / 4 K | design started |
| **fpga** — on-chip current-to-frequency lanes | [`dies/fpga/`](dies/fpga/) ([plan](dies/fpga/PLAN.md)) | iCE40 mezzanine tester, room temperature | analog band + RTL signed off; chip hardening |

Tester board: [`boards/mezz70-ice40-charz-bringup/`](boards/mezz70-ice40-charz-bringup/PLAN.md), one board that
brings up any wafer.space mezzanine COB and characterizes the FPGA die ([`boards/`](boards/README.md)).

## FPGA die, v3 layout

The v3 chip (run `RUN_2026-11-27_16-16-09`): netgen LVS match, foundry KLayout DRC 0, timing met at all
9 corners, and every wafer.space precheck gate passed. More renders and the numbers behind them are in
[`docs/status.html`](docs/status.html#chipv3).

| Full chip, 3932 × 5122 µm | `dut_band` v3, 2916 × 3258.94 µm |
|---|---|
| <img src="docs/img/status/chip_full_v3.png" alt="Full-chip layout render of the FPGA die with the v3 hybrid band"> | <img src="docs/img/status/xband_v3_full.png" alt="dut_band v3 render: ten crossbar lanes and two switched-site lanes"> |
| The analog band (52,784 DUTs) on top, the standard-cell core below, the pad ring around both. | Ten crossbar lanes (gate-row × drain-column arrays under their column switches) and two switched-site lanes: lane 6 just right of centre, lane 11 at the east edge. |

| Site lane 6, 300 × 210 µm | Band/core seam, 600 × 420 µm |
|---|---|
| <img src="docs/img/status/chip_site_lane_zoom_v3.png" alt="Zoom on site lane 6 of the v3 band, two site columns"> | <img src="docs/img/status/chip_seam_zoom_v3.png" alt="Zoom on the seam between the v3 band and the standard-cell core"> |
| Each row is one DUT with its own switches, so force and sense reach the device itself rather than a shared crossbar column. | The band's bottom-left corner: crossbar rows end at the band's foot and the standard-cell rows begin. |

**Docs: open [`docs/index.html`](docs/index.html)**, the overview, which links every page through a shared nav bar.

| Page | What |
|---|---|
| [`docs/index.html`](docs/index.html) | Overview: where each piece stands, how they fit, the repo map |
| [`docs/fpga_die.html`](docs/fpga_die.html) | FPGA die concept |
| [`docs/status.html`](docs/status.html) | Build status: runs, signoff numbers, layout renders (images: `tools/render_docs.py`) |
| [`docs/tester_board.html`](docs/tester_board.html) | Tester board: 3D renders, contact modes, analog island, power, schematic (images: `boards/gen/board_docs.py`) |
| [`docs/matrix_die.html`](docs/matrix_die.html) | Matrix die concept |
| [`docs/padring_study.html`](docs/padring_study.html) | One-sided pad-ring study (variants in `dies/fpga/asic/padstudy/`) |

After adding or renaming a page, list it in `PAGES` in `tools/docs_nav.py` and run `python3 tools/docs_nav.py`. That
rewrites the nav bar and footer on every page and checks every relative link and `#anchor` (exit 1 on a broken one).

## Layout

```
charzlib/            shared, die-agnostic Python (import charzlib)
  tech.py            gf180mcuD layers + design rules, each tagged with its foundry-deck rule ID
  geom.py            micron helpers; everything snaps to the 5 nm grid
  pdk.py             the PDK pin and where it lives
  route.py           via stacks, wires, and a track router (M3 tracks, M4 verticals)
  cells/mosfet.py    on-grid FET generator (nfet/pfet_03v3, _06v0; multi-finger, strapped)
  cells/switch.py    6 V transmission gate and guarded T-switch
  cells/logic.py     AND-select (NAND2 + inverter) from the FET generator
  cells/row.py       RoutedRow: place cells in a row, bring nets out as tracks
  cells/dutsite.py   DUT site: DUT + guarded T-switches + park + AND select (both dies)
  verify/drc.py      foundry KLayout DRC (variant D, deep mode)
  verify/lvs.py      foundry KLayout LVS
  verify/signoff.py  DRC + LVS over a set of cells, violations attributed per cell
  verify/lvs_report.py  explains an LVS mismatch from the .lvsdb
  tests/             signoff regressions for the shared cells
dies/matrix/         die 1: PLAN.md (+ decision log), gen/ (layout generators), sim/ (studies)
dies/fpga/           die 2: PLAN.md, gen/ (dut_band), rtl/ + tb/, asic/ (LibreLane chip), sim/
boards/              tester PCBs (KiCad 10 python, on the host): the combined bring-up + charz tester
tools/docker/        the two container images
docs/                the docs site (start at docs/index.html; nav + link check: tools/docs_nav.py)
build/               generated output (gitignored)
```

Rule: **a die never imports from the other die.** Anything both need moves into `charzlib`.

## Setup

Everything runs in Docker; the host needs only Docker.

1. Get the PDK (open_pdks `792ef67037d74c8c51811eab3ce23cf793491296`, gf180mcuD) — the same
   pin as `gf180mcu-project-template`. Either point at an existing copy, or fetch it:
   `docker compose run --rm -v <empty-folder>:/pdk eda ciel enable 792ef67037d74c8c51811eab3ce23cf793491296 --pdk-root /pdk --pdk-family gf180mcuD --include-libraries all`
2. `cp .env.example .env` and set `PDK_ROOT` to that folder.
3. Images: `docker compose build` (the eda image is the LibreLane 3.1.0.dev2 image, ~5.6 GB).

## Common commands

```sh
# shared FET generator: foundry DRC + LVS over W x L corners (~3 min), or the whole grid
docker compose run --rm eda python3 -m charzlib.tests.fet_signoff
docker compose run --rm eda python3 -m charzlib.tests.fet_signoff --full
# switches and select logic
docker compose run --rm eda python3 -m charzlib.tests.switch_signoff
# matrix die: region A site cells and tiling
docker compose run --rm eda python3 dies/matrix/gen/site_signoff.py
docker compose run --rm eda python3 dies/matrix/gen/tile_signoff.py

# matrix die: switch study, and the channel slice at transistor level
docker compose run --rm spice python3 dies/matrix/sim/tswitch/study.py
docker compose run --rm spice python3 dies/matrix/sim/column/column.py
```

From Git Bash on Windows, prefix with `MSYS_NO_PATHCONV=1` if an argument starts with `/`.
