#!/usr/bin/env python3
"""Clock-glitch phase sweep on the Uno counter target (Timer1 trigger on D9).

The target generates the trigger on D9 with Timer1 (1 CPU cycle = 62.5 ns
resolution). The FaultyCat crowbar fires at that edge on XTAL1 with delay 0.
Sweeping OCR1A (phase) moves the crowbar pulse across the 16 MHz clock phase.

Wiring:
  J7  -> XTAL1 (ATmega pin 9), GND -> Arduino GND
  J9  -> D9 (PB1/OC1A)
  UART CH0/CH1 -> D2/D3

Checkpoint: one JSON line per point; re-running skips completed phases.
Stops on a count mismatch (the demo) or on a reset/hang (needs power cycle).
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import faultycat as fc  # noqa: E402
from faultycmd.core.framing import FrameTimeout  # noqa: E402

COUNT_RE = re.compile(r"COUNT\s+(\d+)\s+(\d+)\s+(\d+)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", default="10:200:1", help="inicio:fin:paso (ciclos)")
    ap.add_argument("--width", type=int, default=50, help="ancho del crowbar (ns)")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--output", choices=("HP", "LP"), default="HP")
    ap.add_argument("--out", default="runs/uno-clock-timer.jsonl")
    args = ap.parse_args()

    p = [int(x) for x in args.phase.split(":")]
    phases = list(range(p[0], p[1] + 1, p[2])) if len(p) == 3 else [p[0]]
    output = fc.CrowbarOutput.HP if args.output == "HP" else fc.CrowbarOutput.LP

    cat = fc.connect()
    cat.uart.open(baud=9600)
    time.sleep(0.3)

    # Baseline with a long enough D9 high time for the level shifter.
    cat.uart.reset_input()
    cat.uart.write(b"T10\n")
    base = cat.uart.read_until(b"\n", timeout=3.0).decode("utf-8", "replace").strip()
    m = COUNT_RE.search(base)
    if not m or not (m.group(1) == m.group(2) == m.group(3)):
        raise SystemExit(f"baseline inesperado: {base!r}")
    print(f"baseline OK: {base}", flush=True)

    points = [
        {"phase": ph, "width": args.width, "repeat": args.repeat}
        for ph in phases
    ]
    gc = fc.GlitchController(
        ["phase", "width", "repeat"],
        groups=("clean", "fault", "reset", "hang", "desync"),
        checkpoint=args.out,
    )
    gc.set_points(points)
    print(f"clock sweep: total={gc.total_points()} done={gc.done_count()} "
          f"remaining={gc.remaining_points()} phases={phases[0]}..{phases[-1]} "
          f"width={args.width} repeat={args.repeat} out={args.output}", flush=True)

    n = 0
    try:
        for point in gc.glitch_values():
            n += 1
            cb = cat.crowbar
            try:
                cb.disarm()
            except Exception:  # noqa: BLE001
                pass
            cb.trigger = fc.CrowbarTrigger.EXT_RISING
            cb.output = output
            cb.delay_us = 0
            cb.delay2_us = 0
            cb.width_ns = int(point["width"])
            cb.repeat = int(point["repeat"])
            cb.arm()
            cb.fire(trigger_timeout_ms=1000)

            cat.uart.reset_input()
            cat.uart.write(f"T{point['phase']}\n".encode())
            try:
                resp = cat.uart.read_until(b"\n", timeout=3.0).decode(
                    "utf-8", "replace"
                ).strip()
            except Exception:  # noqa: BLE001
                resp = ""
            try:
                cb.disarm()
            except Exception:  # noqa: BLE001
                pass

            m = COUNT_RE.search(resp)
            if m:
                a, b, expected = (int(x) for x in m.groups())
                group = "clean" if (a == b == expected) else "fault"
            elif "READY" in resp or "BOOT" in resp:
                group = "reset"
            elif not resp:
                group = "hang"
            else:
                group = "desync"

            gc.add(group, response=resp[:60])
            print(f"[{n}/{gc.total_points()}] phase={point['phase']:3d} "
                  f"w={point['width']} rep={point['repeat']} -> {group} "
                  f"{resp[:40]!r}", flush=True)

            if group == "fault":
                print(f"*** CLOCK FAULT en phase={point['phase']} ***", flush=True)
                break
            if group in ("reset", "hang"):
                print(f"*** {group} en phase={point['phase']}: "
                      f"cicla la alimentación del Uno y relanza ***", flush=True)
                break
    except (FrameTimeout, ConnectionError, OSError) as exc:
        print(f"FaultyCat perdido: {type(exc).__name__}: {exc}", flush=True)
        raise SystemExit(2)
    finally:
        try:
            cat.crowbar.disarm()
        except Exception:  # noqa: BLE001
            pass
        gc.close()
        cat.close()

    print(f"resultado: {dict(gc.counts())} total={len(gc)}", flush=True)


if __name__ == "__main__":
    main()
