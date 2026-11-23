#!/usr/bin/env python3
"""C6-victim crowbar campaign — FaultyCat glitches an ESP32-C6 dev board.

The C6 runs `lab/esp32c6/c6_auth_victim`: it prints READY, accepts `P0000\\n`,
raises GPIO6, and keeps a volatile auth flag in IRAM/DRAM for ~7 ms.

Wiring (see docs/demo-romperlo/ESP32-C6-VICTIM-FAULTYCAT.md):
  * FaultyCat J7 (GLITCHER) -> C6 module VCC (J5 module side, ESP_3V3)
  * FaultyCat GND           -> C6 GND
  * C6 GPIO6                -> FaultyCat J9 (TRIGGER_IN)
  * 3.3 V                   -> FaultyCat J10 (TRIGGER_VREF)
  * FaultyCat CH0 (GP0)      -> C6 RST (J1 pin 2), VREF switch at 3.3 V
  * C6 UART USB cable        -> --c6-port (logs / DENIED / GRANTED)

Every attempt:
  1. optionally reset C6 via the scanner shell (needs --reset and CH0 -> RST)
  2. configure crowbar HP + EXT_RISING with this (delay, width)
  3. arm, send `P0000\\n` to the C6 (its GPIO6 edge fires the crowbar)
  4. read DENIED / GRANTED / BOOT from the C6 and crowbar status
  5. write one JSON line to the run file; stop on GRANTED

No hardware is required to import this file; nothing is connected at import.
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
from pathlib import Path

# Allow running straight from the repo without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import serial  # noqa: E402
import faultycat as fc  # noqa: E402
from faultycmd.core.framing import FrameTimeout  # noqa: E402


def axis(spec: str) -> list[int]:
    parts = [int(p) for p in spec.split(":")]
    if len(parts) == 1:
        return [parts[0]]
    if len(parts) != 3:
        raise argparse.ArgumentTypeError("use START:END:STEP or a single value")
    start, end, step = parts
    if step <= 0 or end < start:
        raise argparse.ArgumentTypeError("bad axis range")
    return list(range(start, end + 1, step))


def find_c6_port(preferred: str) -> str | None:
    """Re-discover the C6 USB-UART after a glitch re-enumerates it."""
    for p in [preferred] + sorted(glob.glob("/dev/ttyUSB*")):
        try:
            s = serial.Serial(p, 115200, timeout=0.05)
            s.dtr = False
            s.rts = False   # don't kick the C6 into download mode while probing
            s.close()
            return p
        except Exception:  # noqa: BLE001
            pass
    return None


def open_c6(port: str) -> serial.Serial:
    """Open C6 UART forcing a clean app boot (DTR=RTS=False = normal boot)."""
    s = serial.Serial(port, 115200, timeout=0.2)
    s.dtr = False
    s.rts = False
    return s


def read_line(ser: serial.Serial, timeout_s: float) -> str:
    end = time.monotonic() + timeout_s
    buf = ""
    while time.monotonic() < end:
        if ser.in_waiting:
            c = ser.read(1).decode("utf-8", "replace")
            if c in ("\n", "\r"):
                if buf:
                    return buf
            else:
                buf += c
        else:
            time.sleep(0.001)
    return buf


def read_stream(ser: serial.Serial, timeout_s: float) -> str:
    """Collect every byte for timeout_s; a GRANTED may follow a BOOT banner."""
    buf = ""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if ser.in_waiting:
            try:
                buf += ser.read(ser.in_waiting).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                break
        else:
            time.sleep(0.005)
    return buf


def wait_ready(ser: serial.Serial, timeout_s: float = 3.0) -> bool:
    end = time.monotonic() + timeout_s
    saw_boot = False
    while time.monotonic() < end:
        line = read_line(ser, 0.2)
        if not line:
            continue
        if line.startswith("BOOT"):
            saw_boot = True
        if line.startswith("READY"):
            return True
    return saw_boot  # booted but READY lost — still a clean state


def wait_fired(cat: fc.FaultyCat, timeout_s: float = 1.0) -> tuple[str, str]:
    end = time.monotonic() + timeout_s
    state, err = "?", "?"
    while time.monotonic() < end:
        try:
            st = cat.crowbar.status
            state = getattr(st.state, "name", str(st.state))
            err = getattr(st.err, "name", str(st.err))
            if state in ("FIRED", "ERROR"):
                return state, err
        except Exception:  # noqa: BLE001 — a glitch can drop the CDC briefly
            pass
        time.sleep(0.005)
    return state, err


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--c6-port", required=True, help="C6 USB-UART port (e.g. /dev/ttyACM1)")
    ap.add_argument("--delay", type=axis, default=axis("0:1000:10"),
                    help="crowbar delay axis in us, START:END:STEP")
    ap.add_argument("--width", type=axis, default=axis("100:500:50"),
                    help="crowbar width axis in ns, START:END:STEP")
    ap.add_argument("--reset-gp", type=int, default=0,
                    help="FaultyCat scanner GPIO wired to C6 RST (default CH0/GP0)")
    ap.add_argument("--reset", action="store_true",
                    help="pulse C6 RST before every attempt (needs CH0 -> RST wired); "
                         "default off: the firmware resets g_ok on each command")
    ap.add_argument("--out", default="runs/esp32c6-victim-crowbar.jsonl")
    ap.add_argument("--settle-ms", type=int, default=30, help="post-reset settle")
    ap.add_argument("--repeat", type=int, default=1,
                    help="glitch pulses per trigger (multipulse, 1..8192); "
                         "delay_us is the gap before EACH pulse")
    ap.add_argument("--sled", type=int, default=0,
                    help="NOP sled before the if() in the victim (S<n> command)")
    args = ap.parse_args()

    cat = fc.connect()
    if cat.crowbar is None:
        raise SystemExit("crowbar CDC unavailable — check FaultyCat USB")
    if cat.scanner is None:
        raise SystemExit("scanner CDC unavailable — needed for target_reset()")

    port = find_c6_port(args.c6_port)
    if port is None:
        raise SystemExit(f"C6 UART port not found (tried {args.c6_port} and /dev/ttyUSB*)")
    ser = open_c6(port)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    total = len(args.delay) * len(args.width)
    print(f"C6 victim: {total} attempts, delay={args.delay[0]}..{args.delay[-1]}us "
          f"width={args.width[0]}..{args.width[-1]}ns -> {out_path}", flush=True)

    try:
        n = 0
        with out_path.open("a") as fh:
            for w in args.width:
                for d in args.delay:
                    n += 1
                    t0 = time.monotonic()
                    try:
                        try:
                            cat.crowbar.disarm()
                        except Exception:  # noqa: BLE001 — "not armed" is normal
                            pass

                        if args.reset:
                            cat.target_reset(args.reset_gp, 10)
                            time.sleep(args.settle_ms / 1000.0)
                            # Re-open with DTR=RTS=False to force a normal boot
                            # even if the previous attempt left the bridge in
                            # download mode or held the C6 in reset.
                            try:
                                ser.close()
                            except Exception:  # noqa: BLE001
                                pass
                            ser = open_c6(port)
                            if not wait_ready(ser, 3.0):
                                print(f"[{n}] C6 not READY after reset — skipping", flush=True)
                                continue
                            if args.sled:
                                ser.write(f"S{args.sled}\n".encode())
                                time.sleep(0.05)
                                ser.reset_input_buffer()
                        else:
                            # No RST line: emulate a clean reset by cycling
                            # DTR/RTS (open_c6 forces DTR=RTS=False).
                            try:
                                ser.close()
                            except Exception:  # noqa: BLE001
                                pass
                            ser = open_c6(port)
                            if not wait_ready(ser, 2.0):
                                print(f"[{n}] C6 not READY — skipping", flush=True)
                                continue
                            if args.sled:
                                ser.write(f"S{args.sled}\n".encode())
                                time.sleep(0.05)
                                ser.reset_input_buffer()

                        cat.crowbar.trigger = fc.CrowbarTrigger.EXT_RISING
                        cat.crowbar.output = fc.CrowbarOutput.HP
                        cat.crowbar.delay_us = int(d)
                        cat.crowbar.width_ns = int(w)
                        cat.crowbar.repeat = int(args.repeat)
                        cat.crowbar.arm()
                        cat.crowbar.fire()   # ARMED -> WAITING; the C6 edge fires it

                        ser.reset_input_buffer()
                        ser.write(b"P0000\n")
                        line = read_stream(ser, 3.0)
                        state, err = wait_fired(cat, 1.0)

                        try:
                            cat.crowbar.disarm()
                        except Exception:  # noqa: BLE001
                            pass

                    except (FrameTimeout, ConnectionError, serial.SerialException,
                            OSError, fc.EngineError) as exc:
                        # A glitch can drop the FaultyCat or re-enumerate the C6.
                        print(f"[{n}] recover: {type(exc).__name__}: {exc}", flush=True)
                        try:
                            cat = cat.reconnect()
                        except Exception:  # noqa: BLE001
                            pass
                        try:
                            ser.close()
                        except Exception:  # noqa: BLE001
                            pass
                        time.sleep(2.0)  # let the CP210x re-enumerate
                        new_port = None
                        for _ in range(5):
                            new_port = find_c6_port(port)
                            if new_port:
                                break
                            time.sleep(0.5)
                        if new_port:
                            port = new_port
                            ser = open_c6(port)
                        wait_ready(ser, 2.0)
                        continue

                    if "GRANTED" in line:
                        result = "granted"
                    elif "DENIED" in line:
                        result = "locked"
                    elif line.startswith("BOOT") or "BOOT" in line:
                        result = "reset"
                    elif not line:
                        result = "timeout"
                    else:
                        result = "desync"

                    rec = {
                        "n": n, "delay_us": int(d), "width_ns": int(w),
                        "result": result, "line": line[:40],
                        "state": state, "err": err,
                        "elapsed_s": round(time.monotonic() - t0, 3),
                    }
                    fh.write(json.dumps(rec) + "\n")
                    fh.flush()
                    print(f"[{n}/{total}] d={d}us w={w}ns -> {result} "
                          f"({state}/{err}) {line!r}", flush=True)

                    if result == "granted":
                        print(f"BYPASS at delay={d}us width={w}ns (attempt {n})", flush=True)
                        return

        print("sweep finished without a bypass", flush=True)
    finally:
        try:
            ser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            cat.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
