# matrix die generators

- `charzlib/cells/dutsite.py` (moved there 2026-11-25, shared with the FPGA die) — region A site: T(G), T(DF), T(DS), park pair, DUT, select logic; column spine
  on the left (M5: DF S VDD VSS; M4: G DS GG GD B COL), local channel on the right (M4: EN ENB
  DG DD ROW), ROW band at the bottom. Pins: G DF DS S B GG GD VDD VSS COL ROW.
- `site_signoff.py` — DRC + LVS of representative sites.
- `tile_signoff.py` — 3 × 2 abutted patch: seams and line continuity.

Next: the column (16 sites + column T-switches + switched S sense), then the decoder.
