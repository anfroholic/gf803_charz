"""On-resistance of a 6 V transmission gate driven at 3.3 V (FPGA die, PLAN.md F2/F4).

On the FPGA die every switch gate swings 0..AVDD <= 3.3 V (the analog pads clamp to DVDD), so
the matrix die's 5 V Ron numbers (sim/tswitch, 311 ohm for 25/50 at 27 C) do not apply.
Sweeps the signal 0..3.3 V through one TG (nfet_06v0 L=0.7, pfet_06v0 L=0.55, pfet well at
AVDD) and reports the worst Ron over the sweep, per corner and temperature.

    docker compose run --rm spice python3 dies/fpga/sim/ron33/ron.py   # writes results.md/json
"""
import json
import math
import os
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(os.environ.get("PDK_ROOT", "/pdk"), "gf180mcuD", "libs.tech", "ngspice")
SD = 0.44e-6
SIZES = [(2, 4), (10, 20), (25, 50)]
AVDDS = [3.3, 3.0]
CORNERS = ["typical", "ff", "ss", "fs", "sf"]
TEMPS = [27, 85]
IPROBE = 10e-6


def fet(name, kind, d, g, s, b, w_um, l_um):
    m = int(math.ceil(w_um / 50.0 - 1e-9))
    wf = w_um / m
    w = wf * 1e-6
    a, p = w * SD, 2 * (w + SD)
    return (f"X{name} {d} {g} {s} {b} {kind}_06v0 w={wf:g}u l={l_um}u m={m} "
            f"as={a:.4e} ad={a:.4e} ps={p:.4e} pd={p:.4e}")


def run(corner, temp, avdd):
    lines = ["* tg ron at 3.3 V drive", f".include {MODELS}/design.ngspice",
             f".lib {MODELS}/sm141064.ngspice {corner}", f".temp {temp}",
             ".option gmin=1e-18", f"vdd vdd 0 {avdd}", "vsig a 0 0"]
    for i, (wn, wp) in enumerate(SIZES):
        # force a small current from a into b, b held by a current sink: Ron = (Va - Vb) / I
        lines += [fet(f"n{i}", "nfet", "a", "vdd", f"b{i}", "0", wn, 0.7),
                  fet(f"p{i}", "pfet", "a", "0", f"b{i}", "vdd", wp, 0.55),
                  f"i{i} b{i} 0 {IPROBE}"]
    lines += [".control", "set filetype=ascii", f"dc vsig 0.05 {avdd} 0.05",
              "wrdata {out} " + " ".join(f"v(b{i})" for i in range(len(SIZES))),
              ".endc", ".end"]
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "o.txt")
        deck = os.path.join(td, "d.sp")
        with open(deck, "w") as fh:
            fh.write("\n".join(lines).replace("{out}", out) + "\n")
        subprocess.run(["ngspice", "-b", deck], check=True, capture_output=True)
        rows = [list(map(float, l.split())) for l in open(out) if l.strip()]
    worst = []
    for i in range(len(SIZES)):
        # wrdata columns: (x, y) pairs per vector
        r = [(row[2 * i] - row[2 * i + 1]) / IPROBE for row in rows
             if row[2 * i] >= 0.1 and row[2 * i] <= avdd - 0.1]
        worst.append(max(r))
    return worst


def main():
    res = []
    for avdd in AVDDS:
        for temp in TEMPS:
            per = [run(c, temp, avdd) for c in CORNERS]
            for i, (wn, wp) in enumerate(SIZES):
                res.append({"avdd": avdd, "temp": temp, "size": f"{wn}/{wp}",
                            "typical": per[0][i], "worst": max(p[i] for p in per)})
    json.dump(res, open(os.path.join(HERE, "results.json"), "w"), indent=1)
    md = ["# 6 V TG on-resistance at <= 3.3 V gate drive (worst over the 0.1..AVDD-0.1 V signal)",
          "", "| AVDD | T °C | nfet/pfet W (µm) | typical | worst of 5 corners |", "|---|---|---|---|---|"]
    for r in res:
        md.append(f"| {r['avdd']} V | {r['temp']} | {r['size']} | {r['typical']:.0f} Ω | {r['worst']:.0f} Ω |")
    open(os.path.join(HERE, "results.md"), "w").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
