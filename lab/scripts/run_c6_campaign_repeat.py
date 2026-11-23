#!/usr/bin/env python3
"""On-device crowbar campaign with multipulse repeat propagation.

The C6 victim runs in auto mode (`A` command): it re-arms and raises CHECK
every ~120 ms by itself, so the on-device campaign consumes external trigger
edges without a host thread driving GO (which hung the scanner CDC).
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import serial  # noqa: E402
import faultycat as fc  # noqa: E402

PREFIXES = ("GPIO:", "ADC:", "SHELL:")


def main() -> None:
    cat = fc.connect()
    cb = cat.crowbar
    try:
        cb.disarm()
    except Exception:  # noqa: BLE001
        pass
    cb.trigger = fc.CrowbarTrigger.EXT_RISING
    cb.output = fc.CrowbarOutput.HP
    cb.delay_us = 0
    cb.width_ns = 1000
    cb.repeat = 4  # extended CONFIGURE; the campaign now preserves this

    ser = serial.Serial("/dev/ttyUSB0", 115200, timeout=0.2)
    ser.dtr = False
    ser.rts = False
    time.sleep(1.0)
    ser.reset_input_buffer()
    ser.write(b"S1000\n")
    time.sleep(0.08)
    ser.write(b"A\n")  # self-trigger mode
    time.sleep(0.08)
    ser.reset_input_buffer()
    print("C6 auto mode ON", flush=True)

    stop = threading.Event()
    serial_buf = {"data": ""}

    def uart_reader() -> None:
        while not stop.is_set():
            if ser.in_waiting:
                serial_buf["data"] += ser.read(ser.in_waiting).decode("utf-8", "replace")
            else:
                time.sleep(0.005)

    t = threading.Thread(target=uart_reader, daemon=True)
    t.start()

    out = Path("runs/esp32c6-campaign-repeat4.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    camp = cat.campaign("crowbar").configure(
        delay=(0, 40, 2), width=(1000, 10000, 500), power=(2, 2, 0), settle_ms=50
    )
    print("campaign start: delay 0..40us, width 1..10us, HP, repeat=4", flush=True)
    try:
        results = camp.run(progress=False)
    finally:
        stop.set()
        t.join(timeout=1)
        ser.write(b"A\n")  # back to GO-driven mode
        time.sleep(0.05)

    with out.open("w") as fh:
        for r in results:
            fh.write(json.dumps(vars(r), default=str) + "\n")

    text = serial_buf["data"]
    print(f"steps={len(results)}  GRANTED en UART?: {'GRANTED' in text}", flush=True)
    print(f"DENIED={text.count('DENIED')}  BOOT={text.count('BOOT')}", flush=True)

    # NVS latch survives a reset; force a clean boot and look for GRANTED.
    ser.reset_input_buffer()
    cat.target_reset(0, 10)
    time.sleep(1.5)
    boot = ser.read_all().decode("utf-8", "replace")
    print(f"NVS latch GRANTED tras reset?: {'GRANTED' in boot}", flush=True)

    ser.close()
    cat.close()


if __name__ == "__main__":
    main()
