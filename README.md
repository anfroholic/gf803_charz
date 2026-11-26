# gf803_charz — open GF180MCU characterization dies

Two characterization dies for wafer.space GF180MCU (gf180mcuD) full slots, generated from
Python and checked with the foundry KLayout DRC/LVS decks. They live in one repo and share
one library; each die keeps its own plan, generators, simulations and outputs.

| Die | Folder | Measured with | Status |
|---|---|---|---|
| **matrix** — switch-matrix DUT array, direct-pin structures, manual-probe field, ROs | [`dies/matrix/`](dies/matrix/) ([plan](dies/matrix/PLAN.md)) | packaged (chip-on-board) + SMUs, optional needles; 300 K / 77 K / 4 K | design started |
| **fpga** — on-chip current-to-frequency lanes | [`dies/fpga/`](dies/fpga/) ([plan](dies/fpga/PLAN.md)) | iCE40 mezzanine tester, room temperature | analog band + RTL signed off; chip hardening |

Concept pages: [`docs/index.html`](docs/index.html), [`docs/fpga_die.html`](docs/fpga_die.html). Build status (runs, signoff numbers, layout renders): [`docs/status.html`](docs/status.html); re-render its images with `tools/render_docs.py`.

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
tools/docker/        the two container images
docs/                concept pages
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
