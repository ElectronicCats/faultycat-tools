#!/usr/bin/env python3
"""Crowbar campaign on an Arduino Uno running glitch_target_lock.ino.

Wiring (notebook 04 / attack_arduino pattern, VREF switch at 5 V):
  FaultyCat J7 (GLITCHER, HP) -> Uno 5V
  common GND
  Uno D7  -> FaultyCat J9 (TRIGGER_IN)
  Uno D0  <- FaultyCat CH0/GP0 (UART TX)
  Uno D1  -> FaultyCat CH1/GP1 (UART RX)
  FaultyCat GP2 -> Uno RESET (clean state each attempt)

Outcome comes from the target UART via cat.uart, never from firmware
fire/verify status (those are diagnostics only).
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


def axis(spec: str) -> list[int]:
    p = [int(x) for x in spec.split(":")]
    if len(p) == 1:
        return [p[0]]
    if len(p) != 3 or p[2] <= 0:
        raise argparse.ArgumentTypeError("START:END:STEP or single value")
    return list(range(p[0], p[1] + 1, p[2]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--delay", type=axis, default=axis("0:2000:50"), help="us")
    ap.add_argument("--width", type=axis, default=axis("100:12000:500"), help="ns")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--reset", action="store_true",
                    help="pulse Uno RESET via FaultyCat GP2 before each attempt; "
                         "default off: the sketch reinitialises g_ok on every P")
    ap.add_argument("--rst-gp", type=int, default=2)
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--output", choices=("lp", "hp"), default="lp",
                    help="crowbar MOSFET path (start with lp)")
    ap.add_argument("--out", default="runs/uno-crowbar.jsonl")
    args = ap.parse_args()

    cat = fc.connect()
    if cat.crowbar is None or cat.uart is None:
        raise SystemExit("crowbar or target UART CDC unavailable")
    cat.uart.open(baud=args.baud)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    total = len(args.delay) * len(args.width)
    print(f"Uno crowbar: {total} intentos -> {out}", flush=True)
    n = 0
    try:
        with out.open("a") as fh:
            for w in args.width:
                for d in args.delay:
                    n += 1
                    t0 = time.monotonic()
                    try:
                        if args.reset:
                            cat.target_reset(args.rst_gp, 10)
                            time.sleep(1.8)  # Uno bootloader + setup
                        cat.uart.reset_input()
                        time.sleep(0.05)

                        cb = cat.crowbar
                        try:
                            cb.disarm()
                        except Exception:  # noqa: BLE001
                            pass
                        cb.trigger = fc.CrowbarTrigger.EXT_RISING
                        cb.output = (fc.CrowbarOutput.LP if args.output == "lp"
                                     else fc.CrowbarOutput.HP)
                        cb.delay_us = int(d)
                        cb.width_ns = int(w)
                        cb.repeat = int(args.repeat)
                        cb.arm()
                        cb.fire()  # ARMED -> WAITING; UNO D7 edge fires it

                        cat.uart.write(b"P0000\n")  # wrong PIN
                        line = cat.uart.read_until(b"\n", timeout=0.5)
                        state = cb.status
                        try:
                            cb.disarm()
                        except Exception:  # noqa: BLE001
                            pass
                    except (FrameTimeout, ConnectionError, OSError,
                            fc.EngineError) as exc:
                        print(f"[{n}] recover {type(exc).__name__}: {exc}", flush=True)
                        try:
                            cat = fc.connect()
                            cat.uart.open(baud=args.baud)
                        except Exception:  # noqa: BLE001
                            pass
                        if args.reset:
                            cat.target_reset(args.rst_gp, 10)
                            time.sleep(1.8)
                        continue

                    s = line.decode("utf-8", "replace").strip()
                    if "GRANTED" in s:
                        result = "granted"
                    elif "DENIED" in s:
                        result = "locked"
                    elif "BOOT" in s or "READY" in s:
                        result = "reset"
                    elif not s:
                        result = "crash"
                    else:
                        result = "success"  # corrupted answer, target survived

                    rec = {"n": n, "delay_us": int(d), "width_ns": int(w),
                           "result": result, "line": s[:60],
                           "state": state.state.name, "err": state.err.name,
                           "elapsed_s": round(time.monotonic() - t0, 3)}
                    fh.write(json.dumps(rec) + "\n")
                    fh.flush()
                    print(f"[{n}/{total}] d={d} w={w} -> {result} {s!r}", flush=True)
                    if result in ("granted", "success"):
                        print(f"BYPASS at d={d}us w={w}ns", flush=True)
                        return

        print("sweep finished", flush=True)
    finally:
        try:
            cat.uart.close()
        except Exception:  # noqa: BLE001
            pass
        cat.close()


if __name__ == "__main__":
    main()
