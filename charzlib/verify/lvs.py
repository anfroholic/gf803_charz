"""Foundry KLayout LVS on a GDS against a SPICE netlist. Runs INSIDE the eda container.

Calls gf180mcu.lvs directly with the switches the PDK's run_lvs.py would pass for variant D
(run_lvs.py itself needs docopt, which the LibreLane image lacks).

The verdict is read from the deck's own log line ("Netlists match." / "Netlists don't match"),
and a run without that line is `crashed`. Remember LVS merges series/parallel devices before
comparing, so a structure whose spec is a ratio or a count needs a separate walk of the
extracted netlist (bldc_driver ldo/thr lesson).
"""
import os
import subprocess
import time

from ..pdk import klayout_tech

VARIANT_D = {"metal_top": "11K", "mim_option": "B", "metal_level": "5LM", "poly_res": "1k",
             "mim_cap": "2"}


def run(gds: str, topcell: str, netlist: str, outdir: str, timeout: int = 7200,
        lvs_sub: str = "gf180mcu_gnd") -> dict:
    os.makedirs(outdir, exist_ok=True)
    rep = os.path.join(outdir, f"{topcell}.lvsdb")
    ext = os.path.join(outdir, f"{topcell}_extracted.cir")
    log = os.path.join(outdir, f"{topcell}.lvs.log")
    sw = dict(VARIANT_D, thr="2", run_mode="deep", lvs_sub=lvs_sub, verbose="false",
              spice_net_names="true", spice_comments="false", scale="false",
              schematic_simplify="false", net_only="false", top_lvl_pins="true", combine="false",
              purge="false", purge_nets="false", topcell=topcell, input=os.path.abspath(gds),
              schematic=os.path.abspath(netlist), report=os.path.abspath(rep),
              target_netlist=os.path.abspath(ext))
    cmd = ["klayout", "-b", "-r", os.path.join(klayout_tech(), "lvs", "gf180mcu.lvs")]
    for k, v in sw.items():
        cmd += ["-rd", f"{k}={v}"]
    t0 = time.time()
    with open(log, "w", encoding="utf-8") as fh:
        try:
            rc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    text = open(log, encoding="utf-8", errors="replace").read()
    if "Netlists match" in text:
        status = "match"
    elif "Netlists don't match" in text:
        status = "mismatch"
    else:
        status = "crashed"
    return {"cell": topcell, "status": status, "rc": rc, "seconds": round(time.time() - t0, 1),
            "report": rep, "extracted": ext, "log": log}
