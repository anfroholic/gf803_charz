"""The LGA-100 pinout of the COB lga-1x1-9p5x9p5-100: which land each of the 100 finger pins is wired to.

All 100 lands of the 10 x 10 grid at 0.922 mm (land A1 included; pin 1 is marked by the body's chamfered corner and
the silk, not by a missing land).  GND on the 16-land lattice, rows B D G J x columns 2 4 7 9 (90 deg symmetric),
tied to the 16 GND fingers; the 84 signal fingers on the 84 other lands, 180 deg symmetric: pin k + 50 sits on pin
k's land turned 180 deg.  Approved 2026-10-12 as derived in pinout_map.py (the shortest symmetric assignment from
route100's microvias, supplies kept on the outer ring) and frozen here, so the COB (route100.py), lands.json and the
breakout boards do not move when the router or the study changes.

Plain data, no imports from the other tools: route100, sketch100, pinout_map and the breakout scripts can all import
it.  Land names are row letter + column (rows A-K without I, top to bottom; columns 1-10 left to right), COB top view.
"""
ROWS = 'ABCDEFGHJK'
ALL_LANDS = [r + str(c) for r in ROWS for c in range(1, 11)]
NPINS = 100
TURN = NPINS // 2                    # the ring turned 180 deg: pin k -> k + 50

# docs/die_partition.html, '16 GND, even' on the 100-finger ring (mirror-symmetric, about every 6th pin)
GND_PINS = (4, 11, 18, 25, 31, 36, 43, 48, 54, 61, 68, 75, 81, 86, 93, 98)
GND_LANDS = frozenset(r + str(c) for r in 'BDGJ' for c in (2, 4, 7, 9))

# pin -> land of the 84 signal fingers
LAND = {
    1: 'A1', 2: 'B1', 3: 'C3', 5: 'C2', 6: 'C1', 7: 'D3', 8: 'E5', 9: 'D1', 10: 'E4', 12: 'E1', 13: 'E2', 14: 'E3',
    15: 'F3', 16: 'F2', 17: 'F1', 19: 'F4', 20: 'G1', 21: 'F5', 22: 'G3', 23: 'H1', 24: 'H2', 26: 'H3', 27: 'J1',
    28: 'K1', 29: 'K2', 30: 'K3', 32: 'J3', 33: 'H4', 34: 'K4', 35: 'G5', 37: 'K5', 38: 'J5', 39: 'H5', 40: 'H6',
    41: 'J6', 42: 'K6', 44: 'G6', 45: 'K7', 46: 'H7', 47: 'J8', 49: 'K8', 50: 'K9',
    51: 'K10', 52: 'J10', 53: 'H8', 55: 'H9', 56: 'H10', 57: 'G8', 58: 'F6', 59: 'G10', 60: 'F7', 62: 'F10',
    63: 'F9', 64: 'F8', 65: 'E8', 66: 'E9', 67: 'E10', 69: 'E7', 70: 'D10', 71: 'E6', 72: 'D8', 73: 'C10', 74: 'C9',
    76: 'C8', 77: 'B10', 78: 'A10', 79: 'A9', 80: 'A8', 82: 'B8', 83: 'C7', 84: 'A7', 85: 'D6', 87: 'A6', 88: 'B6',
    89: 'C6', 90: 'C5', 91: 'B5', 92: 'A5', 94: 'D5', 95: 'A4', 96: 'C4', 97: 'B3', 99: 'A3', 100: 'A2',
}
PIN_AT = {n: k for k, n in LAND.items()}        # land -> pin (signal lands)

# docs/die_partition.html section 4: the supply pins, one core + one I/O per quadrant (decided 2026-10-16, on the COB
# as SUP_NET); route100, template_slots.py and the breakouts read them from here
SUP_CORE = (12, 17, 62, 67)
SUP_IO = (37, 42, 87, 92)

# the half slots as arcs of the ring, (first, last) counter-clockwise, as template_slots.compute() finds them with
# die_partition's planner (asserted there); the second position of each is the first turned 180 deg (pin + 50)
HALF_ARCS = {('0p5x1', 'left'): (84, 45), ('0p5x1', 'right'): (34, 95),
             ('1x0p5', 'top'): (59, 20), ('1x0p5', 'bottom'): (9, 70)}


def rot180(name):
    """The land a land turns into when the LGA is turned 180 deg about its centre."""
    return ROWS[9 - ROWS.index(name[0])] + str(11 - int(name[1:]))


def turned(k):
    return (k - 1 + TURN) % NPINS + 1


def arc(first, last):
    """Pins from first to last counter-clockwise around the ring (100 runs on to 1)."""
    out = [first]
    while out[-1] != last:
        out.append(out[-1] % NPINS + 1)
    return out


def land_xy(name, pitch=0.922):
    """Land centre (x, y) in mm from the body centre, COB top view (A1 top left, y down)."""
    return (int(name[1:]) - 5.5) * pitch, (ROWS.index(name[0]) - 4.5) * pitch


def quadrant(name):
    """'TL', 'TR', 'BL' or 'BR': the quadrant of the LGA a land sits in, COB top view."""
    x, y = land_xy(name)
    return ('T' if y < 0 else 'B') + ('L' if x < 0 else 'R')


# the COB's supply nets, by pin: named by quadrant (VDD_CORE_TL .. VDD_IO_BR)
SUP_NET = {k: f'VDD_{kind}_{quadrant(LAND[k])}' for kind, pins in (('CORE', SUP_CORE), ('IO', SUP_IO)) for k in pins}


assert sorted(set(LAND) | set(GND_PINS)) == list(range(1, NPINS + 1)) and not set(LAND) & set(GND_PINS)
assert sorted(set(LAND.values()) | GND_LANDS) == sorted(ALL_LANDS) and len(set(LAND.values())) == len(LAND)
assert all(LAND[turned(k)] == rot180(LAND[k]) for k in LAND) and {rot180(g) for g in GND_LANDS} == GND_LANDS
assert {turned(k) for k in GND_PINS} == set(GND_PINS)
assert len(set(SUP_NET.values())) == 8 and all(sorted(quadrant(LAND[k]) for k in pins) == ['BL', 'BR', 'TL', 'TR']
                                               for pins in (SUP_CORE, SUP_IO))
assert all(turned(a) == c and turned(b) == d for (a, b), (c, d) in
           ((HALF_ARCS[(s, p1)], HALF_ARCS[(s, p2)]) for s, p1, p2 in (('0p5x1', 'left', 'right'), ('1x0p5', 'top', 'bottom'))))
