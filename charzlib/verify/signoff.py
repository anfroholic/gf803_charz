"""Foundry DRC + LVS over a set of generated cells, the same way for every cell family.

An item is anything with:
    .name                 cell name (unique)
    .draw(ly) -> Cell     draws the cell into layout `ly` (may create child cells)
    .netlist() -> str     reference SPICE containing `.subckt <name> ...` (+ any children)

All items are placed on one top cell, DRC runs once over it (violations attributed to the cell
they were found in), then LVS runs per item. Pass = no DRC item anywhere and every LVS
"Netlists match".
"""
import collections
import concurrent.futures as cf
import json
import os

import klayout.db as kdb

from ..geom import new_layout
from . import drc, lvs


def _drc_by_cell(lyrdb):
    import klayout.rdb as rdb
    db = rdb.ReportDatabase("drc")
    db.load(lyrdb)
    by = collections.defaultdict(collections.Counter)
    for it in db.each_item():
        by[db.cell_by_id(it.cell_id()).name()][db.category_by_id(it.category_id()).name()] += 1
    return by


def run(items, out: str, top: str, jobs: int = 4, row_width: float = 300.0) -> bool:
    os.makedirs(out, exist_ok=True)
    ly = new_layout()
    topc = ly.create_cell(top)
    x = y = row_h = 0.0
    cells = {}
    for it in items:
        c = it.draw(ly)
        cells[it.name] = c
        bb = c.bbox()
        if x > row_width:
            x, y, row_h = 0.0, y + row_h + 20, 0.0
        topc.insert(kdb.DCellInstArray(c.cell.cell_index(),
                                       kdb.DTrans(kdb.DVector(x - bb.left, y - bb.bottom))))
        x += bb.width() + 20
        row_h = max(row_h, bb.height())
    gds = os.path.join(out, f"{top}.gds")
    ly.write(gds)
    print(f"{len(items)} cells -> {gds}", flush=True)

    d = drc.run(gds, top, out)
    print(f"DRC {d['status']} total={d.get('total')} in {d['seconds']}s", flush=True)
    per_cell = _drc_by_cell(d["report"]) if d["status"] != "crashed" else {}

    def one(it):
        net = os.path.join(out, it.name + ".spice")
        with open(net, "w") as fh:
            fh.write(it.netlist())
        return it, lvs.run(gds, it.name, net, os.path.join(out, "lvs"))

    results = {}
    with cf.ThreadPoolExecutor(jobs) as ex:
        for it, r in ex.map(one, items):
            results[it.name] = {"lvs": r["status"], "meta": getattr(it, "meta", {})}
    # a DRC item in any cell drawn for an item (its children included) fails that item
    names = set(per_cell)
    for name, res in results.items():
        sub = {ly.cell(i).name for i in cells[name].cell.called_cells()} | {name}
        res["drc"] = {cn: dict(per_cell[cn]) for cn in names & sub}
        res["ok"] = d["status"] != "crashed" and not res["drc"] and res["lvs"] == "match"
        print(f"  {'PASS' if res['ok'] else 'FAIL'} {name:40s} lvs={res['lvs']:8s} "
              f"drc={res['drc'] or 0}", flush=True)
    claimed = set()
    for name in results:
        claimed |= {ly.cell(i).name for i in cells[name].cell.called_cells()} | {name}
    stray = {k: dict(v) for k, v in per_cell.items() if k not in claimed}
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump({"drc": {k: d[k] for k in ("status", "total", "rc") if k in d}, "stray": stray,
                   "cells": results}, fh, indent=1)
    n_ok = sum(r["ok"] for r in results.values())
    print(f"{n_ok}/{len(results)} cells pass; stray violations: {stray or 'none'}")
    return n_ok == len(results) and not stray and d["status"] != "crashed"
