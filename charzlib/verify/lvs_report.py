"""Explain an LVS mismatch from the .lvsdb cross-reference (the deck's log only says "don't match").

    python3 -m charzlib.verify.lvs_report build/.../lvs/<cell>.lvsdb [--all]

Prints, per circuit pair that is not a match: the status, then every net, pin, device and
subcircuit pair whose status is not Match (with the layout and schematic names side by side).
"""
import sys

import klayout.db as kdb

def _ok(status: str) -> bool:
    """Match / MatchWithWarning are fine; NoMatch, Mismatch, Skipped are not."""
    s = status.split(".")[-1]
    return s in ("Match", "MatchWithWarning")


def _name(x):
    if x is None:
        return "-"
    for attr in ("expanded_name", "name"):
        f = getattr(x, attr, None)
        if f:
            try:
                n = f()
                if n:
                    return n
            except Exception:
                pass
    return str(x)


def main(path, show_all=False):
    lvs = kdb.LayoutVsSchematic()
    lvs.read(path)
    xref = lvs.xref()
    bad = 0
    for cp in xref.each_circuit_pair():
        st = str(cp.status())
        a, b = cp.first(), cp.second()
        if _ok(st) and not show_all:
            continue
        bad += 1
        print(f"circuit layout={a.name if a else '-'} schematic={b.name if b else '-'}: {st}")
        for kind, it in (("net", xref.each_net_pair(cp)), ("pin", xref.each_pin_pair(cp)),
                         ("device", xref.each_device_pair(cp)),
                         ("subcircuit", xref.each_subcircuit_pair(cp))):
            for p in it:
                s = str(p.status())
                if _ok(s) and not show_all:
                    continue
                print(f"   {kind:10s} {s:16s} layout={_name(p.first()):30s} schematic={_name(p.second())}")
    if not bad:
        print("all circuits match")


if __name__ == "__main__":
    main(sys.argv[1], "--all" in sys.argv)
