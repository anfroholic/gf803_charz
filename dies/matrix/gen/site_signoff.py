"""Foundry DRC + LVS on region A site cells: an empty site, minimum and wide DUTs of each
polarity. Run in the eda container:  python3 dies/matrix/gen/site_signoff.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from charzlib.cells.mosfet import Mosfet   # noqa: E402
from charzlib.verify import signoff        # noqa: E402
from site_cell import Site                     # noqa: E402

ITEMS = [
    Site(None),
    Site(Mosfet("nfet_03v3", 0.22, 0.28)),
    Site(Mosfet("pfet_03v3", 10, 0.28)),
    Site(Mosfet("nfet_06v0", 1, 0.7)),
]

if __name__ == "__main__":
    ok = signoff.run(ITEMS, "build/matrix/site_signoff", "site_signoff")
    for it in ITEMS:
        print(f"{it.name:36s} {it.size[0]:7.2f} x {it.size[1]:7.2f} um = {it.size[0] * it.size[1]:8.0f} um2")
    sys.exit(0 if ok else 1)
