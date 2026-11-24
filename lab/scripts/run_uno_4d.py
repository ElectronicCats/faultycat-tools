#!/usr/bin/env python3
"""True 1-step sequential campaign on the Uno: delay0, delay1, pulses, width.

A full 4-D Cartesian product at step 1 is millions of attempts. This script
runs coordinate sweeps at native resolution with a resumable JSONL checkpoint:
  phase delay0 : d0 0..2000 us step 1   (d1/repeat/width fixed)
  phase delay1 : d1 1..200 us step 1    (d0/repeat/width fixed)
  phase repeat : 1..32 step 1           (d0/d1/width fixed)
  phase width  : 30000..35000 ns step 10 (d0/d1/repeat fixed)

Every attempt uses HP, EXT_RISING and P0000; the FaultyCat UART is the oracle.
No target_reset: the sketch reinitialises g_ok on each P.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import faultycat as fc  # noqa: E402
from faultycmd.core.framing import FrameTimeout  # noqa: E402


def rng(spec: str) -> list[int]:
    p = [int(x) for x in spec.split(":")]
    if len(p) == 1:
        return [p[0]]
    if len(p) != 3 or p[2] <= 0:
        raise argparse.ArgumentTypeError("START:END:STEP")
    return list(range(p[0], p[1] + 1, p[2]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", choices=("delay0", "delay1", "repeat", "width", "all"),
                    default="all")
    ap.add_argument("--d0", default="0:2000:1")
    ap.add_argument("--d1", default="1:200:1")
    ap.add_argument("--repeat", default="1:32:1")
    ap.add_argument("--width", default="30000:35000:10")
    ap.add_argument("--fix-d0", type=int, default=50)
    ap.add_argument("--fix-d1", type=int, default=50)
    ap.add_argument("--fix-repeat", type=int, default=4)
    ap.add_argument("--fix-width", type=int, default=34900)
    ap.add_argument("--out", default="runs/uno-4d.jsonl")
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            try:
                r = json.loads(line)
                done.add((r["phase"], r["d0"], r["d1"], r["repeat"], r["width"]))
            except Exception:  # noqa: BLE001
                pass

    phases = []
    if args.phase in ("delay0", "all"):
        phases += [("delay0", d, args.fix_d1, args.fix_repeat, args.fix_width)
                   for d in rng(args.d0)]
    if args.phase in ("delay1", "all"):
        phases += [("delay1", args.fix_d0, d, args.fix_repeat, args.fix_width)
                   for d in rng(args.d1)]
    if args.phase in ("repeat", "all"):
        phases += [("repeat", args.fix_d0, args.fix_d1, r, args.fix_width)
                   for r in rng(args.repeat)]
    if args.phase in ("width", "all"):
        phases += [("width", args.fix_d0, args.fix_d1, args.fix_repeat, w)
                   for w in rng(args.width)]

    todo = [p for p in phases if p not in done]
    print(f"4D campaign: {len(todo)} intentos nuevos ({len(done)} ya hechos) -> {out}", flush=True)

    cat = fc.connect()
    cat.uart.open(baud=9600)
    n = 0
    try:
        with out.open("a") as fh:
            for (phase, d0, d1, rep, width) in todo:
                n += 1
                cb = cat.crowbar
                try:
                    cb.disarm()
                except Exception:  # noqa: BLE001
                    pass
                cb.trigger = fc.CrowbarTrigger.EXT_RISING
                cb.output = fc.CrowbarOutput.HP
                cb.delay_us = d0
                cb.delay2_us = d1
                cb.width_ns = width
                cb.repeat = rep
                try:
                    cb.arm()
                    cb.fire()
                except (FrameTimeout, ConnectionError, OSError) as exc:
                    print(f"[{n}] FaultyCat lost: {type(exc).__name__}: {exc}", flush=True)
                    raise SystemExit(2)
                cat.uart.reset_input()
                cat.uart.write(b"P0000\n")
                try:
                    line = cat.uart.read_until(b"\n", timeout=1.5).decode(
                        "utf-8", "replace"
                    ).strip()
                except Exception:  # noqa: BLE001
                    line = ""
                try:
                    cb.disarm()
                except Exception:  # noqa: BLE001
                    pass

                if "GRANTED" in line:
                    result = "granted"
                elif "DENIED" in line:
                    result = "locked"
                elif "READY" in line or "BOOT" in line:
                    result = "reset"
                elif not line:
                    result = "crash"
                else:
                    result = "success"

                rec = {"phase": phase, "d0": d0, "d1": d1, "repeat": rep,
                       "width": width, "result": result, "line": line[:40]}
                fh.write(json.dumps(rec) + "\n")
                fh.flush()
                print(f"[{n}/{len(todo)}] {phase} d0={d0} d1={d1} rep={rep} "
                      f"w={width} -> {result} {line[:14]!r}", flush=True)
                if result in ("granted", "success"):
                    print(f"BYPASS {phase} d0={d0} d1={d1} rep={rep} w={width}", flush=True)
                    return
                if result in ("reset", "crash"):
                    time.sleep(1.5)
                    cat.uart.reset_input()
    finally:
        try:
            cat.uart.close()
        except Exception:  # noqa: BLE001
            pass
        cat.close()


if __name__ == "__main__":
    main()
