#!/usr/bin/env python3
"""Fine crowbar sweep on the Arduino Uno.

Boundary found experimentally: 4 pulses x 50 us -> DENIED, 8 pulses x 30 us
(with 50 us gap) -> reset. This sweep explores the transition with the pulses
concentrated inside the Uno's ~2.5 ms auth window.

Uses the FaultyCat target UART (CH0/CH1) as oracle. No target_reset: the
sketch reinitialises g_ok on every P command, and reset via the TXS0108E was
found to hang the FaultyCat.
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
    ap.add_argument("--repeats", default="4,5,6,7,8")
    ap.add_argument("--widths", default="20000,25000,30000,35000,40000,45000,50000")
    ap.add_argument("--delays", default="30,40,50,60,70")
    ap.add_argument("--out", default="runs/uno-crowbar-fine.jsonl")
    args = ap.parse_args()

    reps = [int(x) for x in args.repeats.split(",")]
    widths = [int(x) for x in args.widths.split(",")]
    delays = [int(x) for x in args.delays.split(",")]

    cat = fc.connect()
    if cat.crowbar is None or cat.uart is None:
        raise SystemExit("crowbar or target UART CDC unavailable")
    cat.uart.open(baud=9600)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    total = len(reps) * len(widths) * len(delays)
    print(f"Uno fine crowbar: {total} intentos -> {out}", flush=True)
    n = 0
    try:
        with out.open("w") as fh:
            for rep in reps:
                for w in widths:
                    for d in delays:
                        n += 1
                        cb = cat.crowbar
                        try:
                            cb.disarm()
                        except Exception:  # noqa: BLE001
                            pass
                        cb.trigger = fc.CrowbarTrigger.EXT_RISING
                        cb.output = fc.CrowbarOutput.HP
                        cb.delay_us = d
                        cb.width_ns = w
                        cb.repeat = rep
                        cb.arm()
                        cb.fire()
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

                        rec = {"n": n, "repeat": rep, "width_ns": w,
                               "delay_us": d, "result": result, "line": line[:40]}
                        fh.write(json.dumps(rec) + "\n")
                        fh.flush()
                        print(f"[{n}/{total}] rep={rep} w={w} d={d} -> {result} "
                              f"{line[:18]!r}", flush=True)
                        if result in ("granted", "success"):
                            print(f"BYPASS rep={rep} w={w} d={d}", flush=True)
                            return
                        if result in ("reset", "crash"):
                            # let the Uno bootloader + sketch come back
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
