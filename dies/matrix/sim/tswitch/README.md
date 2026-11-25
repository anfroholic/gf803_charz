# Region A switch study — the guarded, well-bootstrapped T-switch

`study.py` → `results.md` / `results.json` (ngspice, gf180mcuD 792ef670 models, 5 corners,
27/85/125 °C, 6 V devices driven from 5 V, bus swept 0–5 V). Run:

```
docker compose run --rm spice python3 dies/matrix/sim/tswitch/study.py
```

## Result

Leakage one **off** site puts into a measurement bus, worst over the 0–5 V bus range, worst of
five corners, 27 °C (full table in `results.md`):

| switch W n/p (µm) | plain TG | T, midpoint to VPARK (PLAN rev 2) | T, midpoint to guard | **T, midpoint + bus-side pfet well to guard** (1 mV guard error) |
|---|---|---|---|---|
| 2/4 (sense, gate) | 1.46 pA | 1.46 pA | 0.67 pA | **0.008 pA** |
| 25/50 (force) | 15.3 pA | 15.3 pA | 6.4 pA | **0.086 pA** |
| 50/100 | 30.3 pA | 30.3 pA | 12.8 pA | **0.17 pA** |

Three findings, in the order they were found:

1. **A T-switch whose midpoint goes to the park voltage buys nothing here** (ratio exactly
   1.0). The off site's DUT terminal is already parked at 0 V, so the bus-side switch sees
   the same Vds either way. The T only helps when the midpoint follows the *bus*.
2. **Guarding the midpoint removes subthreshold leakage** (125 °C: 4.2 nA → 10 pA for 25/50)
   **but not the floor at room temperature.** That floor is the bus-side pfet's drain/source
   junction to its nwell at 5 V: linear in reverse bias (~1 pA/V per 20 µm in the typical
   model), nearly flat in temperature, so a tunnelling-type term. The nfet junctions to
   substrate are fA.
3. **Tie the bus-side pfets' nwell to the guard too**, and that junction has ~0 V across it.
   The pfet stays off (its gate at 5 V is above the well) and passes signal with no body
   effect when on. This is the variant to build.

Guard accuracy sets the floor: per 25/50 switch at 27 °C worst corner, 0.05 fA exact,
0.086 pA at 1 mV, 0.74 pA at 10 mV. **The guard buffer needs ≲1 mV offset** — a precision
op-amp on the adapter board driven from the Kelvin sense line, or an SMU's triax guard.

Two things that cost time and are worth knowing before touching another leakage deck:

- **ngspice's default `gmin` (1e-12 S across every junction) is 5 pA at 5 V.** The first run
  showed a 5.6 pA floor flat in W, temperature and guard: it was the simulator.
  `study.py` sets `.option gmin=1e-18`.
- **The PDK FET wrappers default `as/ad/ps/pd` to 0**, which deletes every junction from the
  model. `study.py` passes the drawn geometry (S/D extension 0.44 µm from
  `charzlib.cells.mosfet`).

## What it means for the design

> **Superseded in part (2026-11-21):** the single sense-derived guard below forward-biases the
> bus-side wells at high current. The column simulation replaced it with a D guard at
> max(force pin, sense pin) (PLAN.md D11, `../column/README.md`). The leakage numbers in this file still stand.

Original proposal:

- **Site cell, per switched terminal (gate, drain):** force T and sense T, each T =
  bus-side TG → midpoint → DUT-side TG; a small TG pulls the midpoint to the terminal's
  guard line when the site is off; a small nfet parks the off DUT terminal at VPARK.
- **Wells:** every bus-side pfet on a bus shares one nwell strip, which *is* that bus's guard
  line. DUT-side pfets sit in a separate VDD well (NW.2b: 1.7 µm between them for 6 V).
- **Pins:** four guard pins (G and D for channels A1 and A2), driven on the adapter board
  from the matching sense line. Taken from region B's 23 → 19. The guard is only needed
  where leakage matters, i.e. when the current is small, so I×Ron between bus levels never
  spoils it.
- **Floor estimate:** ~50 off force switches on a bank bus at 25/50 µm → ~4 pA worst corner
  at 27 °C with a 1 mV guard, inside PLAN.md's 1–10 pA target. Without the guard: ~750 pA.

## Open items before the site cell is drawn

- **A floating guard forward-biases the bus-side pfets** (bus at 5 V, well at 0 V) and can
  trigger the parasitic PNP. Rules: the guard buffer is powered and driven whenever any bus
  is; power-up order VDD → guard → bus; consider a weak on-chip clamp of each guard well to
  its bus (cannot leak into the bus if it is a pfet with the same well — to be simulated).
- **Force-path compliance.** A force path is bank switch + column switch + two site TGs in
  series: 4 × 311 Ω = 1.2 kΩ at 25/50 µm (worst corner, 27 °C). At 1 mA that is 1.2 V of the
  0–5 V window. Kelvin sense removes it from the reading, but a 3.3 V device at 1 mA needs
  the force bus near 4.5 V. Proposal: array current limit ≈ 1 mA; larger devices go to
  region B (as PLAN.md already says for > 10 mA — that number was optimistic by 10×).
  Column and bank switches are few, so they can be 100/200 µm.
- **Cryogenic temperatures are outside the models** (−40..125 °C). The subthreshold part
  falls away when cold; whether the pfet junction's tunnelling term does is exactly what
  the empty sites will measure.
- Transient behaviour (charge injection, settling of the guard loop) is not simulated yet.
