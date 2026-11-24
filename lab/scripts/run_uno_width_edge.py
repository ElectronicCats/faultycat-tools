#!/usr/bin/env python3
"""Adaptive width edge for the Uno at repeat=8 (last safe energy point).

Fix d0=d1=50 us and repeat=8. Sweep width upward from 20.0 us in 0.1 us steps;
stop the sweep at the first reset (higher widths would reset too). Then hammer
the last DENIED width with many trials looking for a GRANTED.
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", type=int, default=20000)
    ap.add_argument("--end", type=int, default=22000)
    ap.add_argument("--step", type=int, default=100)
    ap.add_argument("--trials", type=int, default=5)
    ap.add_argument("--edge-trials", type=int, default=30)
    ap.add_argument("--d0", type=int, default=50)
    ap.add_argument("--d1", type=int, default=50)
    ap.add_argument("--repeat", type=int, default=8)
    ap.add_argument("--out", default="runs/uno-width-edge.jsonl")
    args = ap.parse_args()

    cat = fc.connect()
    cat.uart.open(baud=9600)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    last_safe = None

    def attempt(width: int, trial: int) -> str:
        cb = cat.crowbar
        try:
            cb.disarm()
        except Exception:  # noqa: BLE001
            pass
        cb.trigger = fc.CrowbarTrigger.EXT_RISING
        cb.output = fc.CrowbarOutput.HP
        cb.delay_us = args.d0
        cb.delay2_us = args.d1
        cb.width_ns = width
        cb.repeat = args.repeat
        cb.arm()
        cb.fire()
        cat.uart.reset_input()
        cat.uart.write(b"P0000\n")
        try:
            line = cat.uart.read_until(b"\n", timeout=1.5).decode("utf-8", "replace").strip()
        except Exception:  # noqa: BLE001
            line = ""
        try:
            cb.disarm()
        except Exception:  # noqa: BLE001
            pass
        if "GRANTED" in line:
            res = "granted"
        elif "DENIED" in line:
            res = "locked"
        elif "READY" in line or "BOOT" in line:
            res = "reset"
        elif not line:
            res = "crash"
        else:
            res = "success"
        with out.open("a") as fh:
            fh.write(json.dumps({"width": width, "trial": trial, "result": res,
                                 "line": line[:40]}) + "\n")
        print(f"w={width} t={trial} -> {res} {line[:14]!r}", flush=True)
        return res

    try:
        for w in range(args.start, args.end + 1, args.step):
            hit_reset = False
            for t in range(args.trials):
                r = attempt(w, t)
                if r in ("granted", "success"):
                    print(f"BYPASS width={w}", flush=True)
                    return
                if r in ("reset", "crash"):
                    hit_reset = True
                    time.sleep(1.5)
                    cat.uart.reset_input()
                    break
            if hit_reset:
                print(f"edge: first reset at width={w}; last safe={last_safe}", flush=True)
                break
            last_safe = w
        if last_safe is not None:
            print(f"hammering last safe width={last_safe} x{args.edge_trials}", flush=True)
            for t in range(args.edge_trials):
                r = attempt(last_safe, t)
                if r in ("granted", "success"):
                    print(f"BYPASS width={last_safe} edge trial={t}", flush=True)
                    return
                if r in ("reset", "crash"):
                    time.sleep(1.5)
                    cat.uart.reset_input()
    except (FrameTimeout, ConnectionError, OSError) as exc:
        print(f"FaultyCat lost: {type(exc).__name__}: {exc}", flush=True)
        raise SystemExit(2)
    finally:
        try:
            cat.uart.close()
        except Exception:  # noqa: BLE001
            pass
        cat.close()


if __name__ == "__main__":
    main()
