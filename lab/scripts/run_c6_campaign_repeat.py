#!/usr/bin/env python3
"""On-device crowbar campaign with multipulse repeat propagation.

The firmware campaign executor now copies `repeat` from the engine CONFIGURE
into every sweep step. This script sets trigger/ext, output HP and repeat=N,
runs the on-device delay/width/power sweep, and drives one GO edge per step
so the C6 supplies the external trigger. A second thread watches the C6 UART
for GRANTED (the campaign's fire_status is only firmware diagnostics).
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

    # victim: set the NOP sled so the if() sits at a known offset
    ser = serial.Serial("/dev/ttyUSB0", 115200, timeout=0.2)
    ser.dtr = False
    ser.rts = False
    time.sleep(1.0)
    ser.reset_input_buffer()
    ser.write(b"S1000\n")
    time.sleep(0.1)
    ser.reset_input_buffer()

    stop = threading.Event()
    serial_buf = {"data": ""}

    def go_driver() -> None:
        while not stop.is_set():
            for v in (0, 1, 0):
                try:
                    cat.scanner.client.send_line(f"gpio 2 {v}", accept_prefixes=PREFIXES)
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(0.02)
            time.sleep(0.04)

    def uart_reader() -> None:
        while not stop.is_set():
            if ser.in_waiting:
                serial_buf["data"] += ser.read(ser.in_waiting).decode("utf-8", "replace")
            else:
                time.sleep(0.005)

    t1 = threading.Thread(target=go_driver, daemon=True)
    t2 = threading.Thread(target=uart_reader, daemon=True)
    t1.start()
    t2.start()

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
        t1.join(timeout=1)
        t2.join(timeout=1)
        try:
            cat.scanner.client.send_line("gpio 2 0", accept_prefixes=PREFIXES)
        except Exception:  # noqa: BLE001
            pass

    with out.open("w") as fh:
        for r in results:
            fh.write(json.dumps(vars(r), default=str) + "\n")

    text = serial_buf["data"]
    print(f"steps={len(results)}  GRANTED en UART?: {'GRANTED' in text}", flush=True)
    print(f"respuestas DENIED: {text.count('DENIED')}  BOOT: {text.count('BOOT')}", flush=True)

    # NVS latch survives a reset; check it by forcing a clean boot
    ser.reset_input_buffer()
    ser.dtr = True
    ser.rts = False
    time.sleep(0.2)
    ser.dtr = False
    ser.rts = False
    time.sleep(1.5)
    boot = ser.read_all().decode("utf-8", "replace")
    print(f"NVS latch GRANTED tras reset?: {'GRANTED' in boot}", flush=True)

    ser.close()
    cat.close()


if __name__ == "__main__":
    main()
