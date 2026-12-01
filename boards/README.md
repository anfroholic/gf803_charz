# boards — tester PCBs

KiCad boards that carry and test the dies. Unlike `dies/`, nothing here runs in Docker: the generators use KiCad
10's own Python (`pcbnew`) and `kicad-cli` on the host.

| Board | What | Status |
|---|---|---|
| [`mezz70-ice40-charz-bringup/`](mezz70-ice40-charz-bringup/README.md) ([design notes](mezz70-ice40-charz-bringup/PLAN.md)) | Combined tester: bring-up of any wafer.space die on the mezzanine COB, plus characterization of the gf803 FPGA die (analog island, mini-SMU, contact modes for the six analog-capable contacts) | schematic + placed board; routing (2026-11-29) |

## Layout

```
boards/
  gen/                generators (KiCad 10 python); copied from lga_tests/tools/lga @ a110e3b
    charz_bringup_board.py   the combined tester (new)
    board_docs.py            images for docs/tester_board.html: 3D renders, close-ups, schematic SVGs (new)
    route4.py                four-layer front end for the kicad_ai_tools routing kit (new)
    simple_tester.py         receptacle footprint, COB contact map, DUT pin order, routing helpers
    harness_*.py, sexpr.py   design-as-data -> hierarchical schematic + board with schematic parity
    pinout100.py             imported by harness_design (LGA-100 data; unused by these boards)
    common.py                paths for this repo (replaces lga_tests' common.py)
  reference/          inputs: wafer.space's 1x1 mezzanine COB board, the 1x1 pad map (die_pads.csv)
  <board>/            one KiCad project per board: generated files + README.md, hand-written PLAN.md
```

## Run

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/charz_bringup_board.py               # schematic, board, checks, renders
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/charz_bringup_board.py --no-render   # faster
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/charz_bringup_board.py --route       # + Freerouting (hours)
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/gen/board_docs.py                        # docs page images (~3 min)
```

The board's docs page is [`docs/tester_board.html`](../docs/tester_board.html). After the board changes, re-run
`board_docs.py`; its image hotspots are placed in `board_docs.py`'s `TOP_WINDOW` (board mm), so they stay aligned.

The script rewrites the board folder except `PLAN.md`. It prints the sheet count, the pins checked against
`kicad-cli`'s netlist, ERC, courtyard overlaps, parts under the COB and DRC with schematic parity.

Routing (`--route`) runs `gen/route4.py`, which drives the kicad_ai_tools kit
([github.com/anfroholic/kicad_ai_tools](https://github.com/anfroholic/kicad_ai_tools), a sibling checkout at
`../kicad_ai_tools`; `KICAD_AI_TOOLS` overrides the path) unchanged and adds what four layers need: inner-layer
variants, the board's via-to-track and PTH-to-track clearances, and a layer rule for every layer (Freerouting 2.5
applies the rules file's layer rules by position, so the kit's signal-layers-only file put In2's cost on the GND plane
and left B.Cu at Freerouting's defaults). It needs Java 21+ and the Freerouting 2.x jar from KiCad's plugin manager.
Each Freerouting JVM is capped at a 3 GB heap; a run of four variants needs ~16 GB of free commit.

## Rules

- **Edit the generator, not the generated KiCad files**, until a board is handed over to hand editing. After that,
  edit it in KiCad and stop regenerating.
- **Symbols and footprints come from KiCad 10's stock libraries** (`common.py` finds them; `KICAD_LIBS` overrides).
  Parts KiCad lacks are box symbols in the generator, with their pin tables taken from the data sheet; each board's
  PLAN.md says which were checked.
- The parent boards (`mezz70-ice40-bringup`, `mezz70-ice40-charz-tester`, `mezz70-ice40-tester`) stay in
  lga_tests. Changes to the copied modules are listed in `gen/common.py`'s docstring and the board's PLAN.md (B2).
