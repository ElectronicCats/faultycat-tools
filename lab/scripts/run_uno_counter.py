#!/usr/bin/env python3
"""Brute-force campaign against the Uno "counter skip" target.

The sketch ``glitch_target_counter.ino`` runs a fixed loop of RUN_ITERS
iterations with D7 high, increments two independent SRAM counters, and
prints ``COUNT <a> <b> <expected>``. A voltage glitch during the loop can
skip an increment, corrupt a counter, or corrupt the loop counter; the host
compares the reported values with the expected one.

Unlike the password target, the trigger window is the whole loop (~125 ms),
so the delay sweep has a huge target instead of a single instruction.

Usage:
    python3 lab/scripts/run_uno_counter.py --delays auto --step 100
    python3 lab/scripts/run_uno_counter.py --delays 0:50000:100 --width 20000

Checkpoint: one JSON line per attempt; re-running skips completed points.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import faultycat as fc  # noqa: E402
from faultycmd.core.framing import FrameTimeout  # noqa: E402

COUNT_RE = re.compile(r"COUNT\s+(\d+)\s+(\d+)\s+(\d+)")


def parse_delays(spec: str, loop_us: int, step: int) -> list[int]:
    if spec == "auto":
        return list(range(0, max(1, int(loop_us * 0.95)), step))
    parts = [int(x) for x in spec.split(":")]
    if len(parts) == 3:
        return list(range(parts[0], parts[1] + 1, parts[2]))
    return [parts[0]]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--delays", default="auto",
                    help="'auto' (mide el bucle) o inicio:fin:paso en µs")
    ap.add_argument("--step", type=int, default=100, help="paso del barrido auto (µs)")
    ap.add_argument("--width", type=int, default=20000, help="ancho del pulso (ns)")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--trials", type=int, default=1)
    ap.add_argument("--out", default="runs/uno-counter.jsonl")
    args = ap.parse_args()

    cat = fc.connect()
    cat.uart.open(baud=9600)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    # --- baseline + measure the loop duration -------------------------------
    cat.uart.reset_input()
    t0 = time.monotonic()
    cat.uart.write(b"C\n")
    line = cat.uart.read_until(b"\n", timeout=3.0).decode("utf-8", "replace").strip()
    loop_s = time.monotonic() - t0
    m = COUNT_RE.search(line)
    if not m:
        raise SystemExit(f"baseline inesperado: {line!r}")
    a, b, expected = (int(x) for x in m.groups())
    if not (a == b == expected):
        raise SystemExit(f"baseline ya corrupto: a={a} b={b} expected={expected}")
    print(f"baseline OK: {line}  (bucle ~{loop_s * 1e6:.0f} µs)", flush=True)

    delays = parse_delays(args.delays, int(loop_s * 1e6), args.step)
    points = [
        {"delay0": d, "width": args.width, "repeat": args.repeat}
        for d in delays
        for _ in range(args.trials)
    ]
    gc = fc.GlitchController(
        ["delay0", "width", "repeat"],
        groups=("clean", "fault", "reset", "crash", "desync"),
        checkpoint=args.out,
    )
    gc.set_points(points)
    print(f"counter campaign: total={gc.total_points()} done={gc.done_count()} "
          f"remaining={gc.remaining_points()} delays={delays[0]}..{delays[-1]}",
          flush=True)

    n = 0
    try:
        for p in gc.glitch_values():
            n += 1
            cb = cat.crowbar
            try:
                cb.disarm()
            except Exception:  # noqa: BLE001
                pass
            cb.trigger = fc.CrowbarTrigger.EXT_RISING
            cb.output = fc.CrowbarOutput.HP
            cb.delay_us = int(p["delay0"])
            cb.delay2_us = int(p["delay0"])
            cb.width_ns = int(p["width"])
            cb.repeat = int(p["repeat"])
            cb.arm()
            cb.fire(trigger_timeout_ms=2000)

            cat.uart.reset_input()
            cat.uart.write(b"C\n")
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
                group = "crash"
            else:
                group = "desync"

            gc.add(group, response=resp[:60])
            print(f"[{n}/{gc.total_points()}] d0={p['delay0']:6d} "
                  f"w={p['width']} rep={p['repeat']} -> {group} {resp[:40]!r}",
                  flush=True)
            if group == "fault":
                print(f"*** FALLO DE CONTEO en delay0={p['delay0']} ***", flush=True)
                break
            if group in ("reset", "crash"):
                time.sleep(2.0)  # dejar arrancar el Uno
                cat.uart.reset_input()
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
