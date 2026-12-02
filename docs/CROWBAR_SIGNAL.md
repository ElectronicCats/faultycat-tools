# Parameters you can control

What each CLI and firmware parameter does to the crowbar attack signal. The
crowbar is a **controlled VCC→GND short** across the target rail: every pulse
pulls the rail to 0 V for `--width-ns` and then lets it recover.

![Target rail and FET gate as separate charts, with dimension lines per region](crowbar_signal.png)

*The dark box at the top is the terminal: the two real CLI commands
(`crowbar configure` + `crowbar fire`), with the flags that map to the
dimension lines (`--delay-us`, `--width-ns`) highlighted. Below it: the
trigger pulse (`--trigger immediate`, the event that starts
`--delay-us`). Middle: target rail (0–5 V). Bottom: FET gate (0–3.3 V).
The dashed vertical guides mark every pulse boundary (start and end), so
the `inter_pulse_gap_us` dimension reads directly from the end of one
pulse to the start of the next. The colored bands mark the region
controlled by each parameter, and P1–P3 are the pulses produced by
`repeat`. The rail does **not** switch as a clean square: each pulse
decays exponentially toward a residual floor (MOSFET `R_DS(on)`) and the
rail climbs back with an RC curve; the final recovery shows a small
damped overshoot. Edge shapes are drawn non-to-scale — at this timebase
the real edges (LP: fall ~57 ns, recovery ~132 ns, fixed offset ~130 ns,
scope-measured in the crowbar characterization) are sub-pixel.*

## What each parameter controls

| Parameter | Where | What it controls in the signal |
|---|---|---|
| `--delay-us` | CLI (`crowbar configure`) · firmware `delay_us` | **Trigger → first pulse** delay. During that time the rail stays at 5 V, untouched. |
| `--width-ns` | CLI · firmware `width_ns` | **Width of every pulse** (how long the rail is shorted to 0 V). Safe default ceiling: **50000 ns (50 µs)**. |
| `inter_pulse_gap_us` | firmware (campaign host: `delay2`) | **Gap between pulses 2..N**. The rail recovers to 5 V during the gap. `0` = same as `--delay-us`. |
| `repeat` | optional u32 in the protocol / campaign axis | **Pulses per trigger**: how many dips each `crowbar fire` produces. |
| `--output lp\|hp` | CLI · firmware `output` | Which MOSFET leg conducts (LP = soft, HP = real). Shown in the **gate** chart. |

## Signal anatomy (left to right)

1. **TRIG**: the trigger fires (pulse in the top chart, dashed guide at
   t=0); `--delay-us` starts counting.
2. **First pulse**: the FET turns on and the rail decays exponentially
   (~57 ns turn-on, LP) toward a residual floor near 0 V (the MOSFET's
   `R_DS(on)` short-circuits the rail); it stays there for `--width-ns`.
3. **`inter_pulse_gap_us`**: the rail recovers to 5 V (RC rise, ~132 ns
   LP through the pull-up — much faster than the gap) before the next
   pulse.
4. Repeats until `repeat` pulses are done (P1–P3 in the figure).
5. **Final recovery**: the rail returns to 5 V (exponential curve, rail
   caps charging) with a small damped overshoot from the supply
   inductance.

The target rule is the same one used by the UART/SPI challenge: the figure is
the *physical effect* of that configuration on the rail; the LA measures the
digital pins that drive the gate.

## Safety and compatibility notes

- `--width-ns` safe ceiling: **50 µs by default** (commit `a411b00`,
  *safe-by-default*); the full hardware range sits behind
  `CROWBAR_UNLOCK_HW_LIMITS` and is for bench characterization only.
- The gap parameter is `inter_pulse_gap_us` in the firmware (renamed from
  `delay2_us`, commit `3327501`); the wire protocol is unchanged and hosts
  sending `delay2` stay compatible.
- The figure uses the same renderer as the web app playground
  (section **03 · Signal ↔ Config**); the example values are
  `--delay-us 50`, `--width-ns 10000`, 60 µs gap and `repeat 3`.
