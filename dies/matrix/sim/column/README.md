# Region A column simulation — the switch matrix at transistor level

`column.py` → `results.md` / `results.json`. One channel slice in ngspice: a selected column of
16 sites (selected site, 13 parked DUTs, 2 empty sites) built from `../netlist.py` exactly as
PLAN.md D3–D12 specify, plus the other 31 columns as off column switches. An ideal Kelvin SMU
forces the drain-force pin until the drain-sense pin reads the target; guards follow the pins
with a 1 mV error. A bare copy of the selected DUT, driven ideally, is the reference.
Five runs per case: typical/ff/ss at 27 °C, typical/ff at 125 °C.

```
docker compose run --rm spice python3 dies/matrix/sim/column/column.py
```

## Result (final design: D guard = max(force, sense), A2 at VS = 4.6 V — PLAN.md D11, D15)

| | A1, nfet_03v3 2/0.28 | A2, pfet_03v3 4/0.28 |
|---|---|---|
| Id range swept | to 0.86–1.19 mA | to 0.84–1.16 mA |
| worst error above 1 µA, 27 °C, 3 corners | **0.12 %** | **0.15 %** |
| worst error above 1 µA, 125 °C, 2 corners | 0.11 % | 0.14 % |
| background, empty site selected, 27 °C | ≤ 3.7 pA | ≤ 1.9 pA |
| gate-bus leakage, 27 °C | ≤ 1.9 pA | ≤ 1.1 pA |
| force pin at full current | 3.30–3.97 V | 0.88–1.30 V |

The background is the empty-site reading and is subtracted (D14). In A1 most of it is the
selected site's own ON switches: their DUT-side pfets sit in VDD wells and are reverse-biased by
VDD − Vd. Shrinking the park switches (D12) moved it little.

## How the design got here (the controls in `results.md`)

| variant | what broke | worst case |
|---|---|---|
| D guard from the sense line (first design, `n_dut_senseguard`) | the force bus sits I×Ron above the sense line, so bus-side pfet junctions forward-bias into the guard well, and the SMU counts it | 5 % at 1 mA, 27 °C ss; **169×** at 125 °C; 150 mA out of the guard |
| A2 with source at 3.3 V (`p_dut_vs33`) | a 1 mA pFET pulls the force pin to −0.27 V; the nfet switch junctions forward-bias to substrate | 0.36 % at 27 °C, 41 % at 125 °C ff |
| split D guard: mid = force pin, well = max (`p_dut_splitguard`) | nothing — but no better than one max net, so not worth two more pins | same as final |
| all bus-side wells at VDD (`*_vddwell`) | accurate (0.1 %) but the background rises to ~0.5 nA | — |

The A2 failure was first blamed on the off column switches and "fixed" with the split guard;
the VS = 3.3 V control showed the real cause was the force pin going below ground.

## Not covered yet

- Parasitics of the real layout (bus capacitance, metal R beyond the 2 Ω source rail).
- Settling / transient behaviour of the guard loops and switch charge injection.
- 77 K / 4 K: outside the model range.
- Mismatch between sites, which sets the residual after empty-site subtraction.
