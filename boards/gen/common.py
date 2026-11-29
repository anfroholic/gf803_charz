"""Paths shared by the board generators in boards/gen.

The generators were copied from lga_tests/tools/lga at commit a110e3b (2026-11-25); this file replaces that repo's
common.py, which also held the LGA COB constants that no board here uses.  REPO is the boards/ folder: the
generators read their inputs from boards/reference/ and write each KiCad project to boards/<project>/.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
REPO = os.path.abspath(os.path.join(HERE, '..'))              # boards/
GF803 = os.path.dirname(REPO)                                  # the gf803_charz checkout
GITHUB = os.path.dirname(GF803)                                # where the sibling checkouts live (boards, kicad_lib)
BUILD = os.path.join(GF803, 'build', 'boards')                 # scratch output (gitignored)

KICAD_BIN = os.environ.get('KICAD_BIN', r'C:\Program Files\KiCad\10.0\bin')
KICAD_CLI = os.path.join(KICAD_BIN, 'kicad-cli.exe')
KICAD_PY = os.path.join(KICAD_BIN, 'python.exe')


def _kicad_share():
    """KiCad's stock libraries (a folder holding symbols/, footprints/, 3dmodels/): $KICAD_LIBS, else the install's
    share/kicad, else a kicad_lib checkout next to this repo (this machine's KiCad 10 has no stock libraries; that
    checkout holds KiCad 6-era copies, either at kicad_lib/kicad or kicad_lib/kicad_lib/kicad)."""
    cands = [os.environ.get('KICAD_LIBS', ''), os.path.join(os.path.dirname(KICAD_BIN), 'share', 'kicad'),
             os.path.join(GITHUB, 'kicad_lib', 'kicad'), os.path.join(GITHUB, 'kicad_lib', 'kicad_lib', 'kicad')]
    for c in cands:
        if c and os.path.isdir(os.path.join(c, 'symbols')):
            return c
    return cands[1]


KI_SHARE = _kicad_share()
KI_SYM = os.path.join(KI_SHARE, 'symbols')
KI_FP = os.path.join(KI_SHARE, 'footprints')
KI_3D = os.path.join(KI_SHARE, '3dmodels')
