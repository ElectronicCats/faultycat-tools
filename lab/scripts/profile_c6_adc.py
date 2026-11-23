#!/usr/bin/env python3
"""Profile the C6 comparison with the FaultyCat GP29 ADC ring (HV-safe).

Wire first (power off):
  FaultyCat GP29 (J8 ANALOG / ADC3) -> C6 ESP_3V3 (module side of J5)
  common GNDFaultyCat GP29 is the target-monitor analog input; no HV is fired.

The script sets the NOP sled over serial, starts the 8 KB ADC ring via the
shell command `adc start`, sends P0000, stops the ring, downloads the samples
with the existing EMFI CAPTURE protocol, and plots them.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import serial  # noqa: E402
import faultycat as fc  # noqa: E402
from faultycmd.core.framing import FrameTimeout  # noqa: E402

PREFIXES = ("ADC:", "SHELL:")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--c6-port", default="/dev/ttyUSB0")
    ap.add_argument("--sled", type=int, default=0, help="NOPs before the comparison")
    ap.add_argument("--out", default="runs/c6_adc_profile")
    args = ap.parse_args()

    cat = fc.connect()
    s = serial.Serial(args.c6_port, 115200, timeout=0.2)
    s.dtr = False
    s.rts = False
    time.sleep(1.2)
    s.read_all()

    # Set the timing sled (known cycles between trigger and the if).
    s.write(f"S{args.sled}\n".encode())
    time.sleep(0.2)
    print("target:", repr(s.read_all().decode("utf-8", "replace").strip()))

    # HV-safe ADC capture: no emfi.arm(), no fire(), no crowbar.
    print(cat.scanner.client.send_line("adc start", accept_prefixes=PREFIXES))
    s.reset_input_buffer()
    s.write(b"P0000\n")
    # Stop the ring as soon as the target answers, so the comparison is
    # still inside the last 8192 samples (the ring wraps every ~16 ms).
    reply = ""
    end = time.monotonic() + 0.3
    while time.monotonic() < end:
        if s.in_waiting:
            c = s.read(1).decode("utf-8", "replace")
            if c == "\n":
                break
            reply += c
        else:
            time.sleep(0.0005)
    print("target reply:", repr(reply.strip()))
    print(cat.scanner.client.send_line("adc stop", accept_prefixes=PREFIXES))

    # CAPTURE frames are limited to 512 B; stitch the full 8 KB ring.
    raw = b"".join(bytes(cat.emfi.capture(off, 512)) for off in range(0, 8192, 512))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(str(out) + ".bin", "wb") as fh:
        fh.write(bytes(raw))
    print(f"saved {len(raw)} ADC samples to {out}.bin")

    try:
        import numpy as np
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        a = np.frombuffer(bytes(raw), dtype=np.uint8)
        plt.figure(figsize=(11, 4))
        plt.plot(a, lw=0.5)
        plt.xlabel("sample (full ADC speed)")
        plt.ylabel("GP29 / 8-bit")
        plt.title(f"C6 comparison profile — sled={args.sled}")
        plt.grid(alpha=0.3)
        plt.tight_layout()
        plt.savefig(str(out) + ".png", dpi=130)
        print("plot:", str(out) + ".png")
    except ImportError as exc:
        print("plot skipped:", exc)

    s.close()
    cat.close()


if __name__ == "__main__":
    main()
