"""Signoff for charzlib.cells.switch and .logic: foundry DRC + LVS on every switch size the matrix die
uses (PLAN.md D8, D12), as bare transmission gates and as guarded T-switches.

    python3 -m charzlib.tests.switch_signoff
"""
import sys

from charzlib.cells.logic import AndSelect
from charzlib.cells.switch import TG, TSwitch
from charzlib.verify import signoff

ITEMS = [
    TG(2, 4, wf=1),                         # gate / sense / midpoint pull
    TG(25, 50, wf=5),                       # site drain force
    TG(50, 100, wf=10),                     # column drain force
    TG(0.36, 0.36, wf=0.36, ln=1, lp=1),    # park
    TSwitch(2, 4, wf=1),                    # gate / sense T
    TSwitch(25, 50, wf=5),                  # site drain-force T
    TSwitch(50, 100, wf=10),                # column drain-force T
    AndSelect(),                            # per-site select (D16)
]

if __name__ == "__main__":
    ok = signoff.run(ITEMS, "build/charzlib/switch_signoff", "switch_signoff")
    sys.exit(0 if ok else 1)
