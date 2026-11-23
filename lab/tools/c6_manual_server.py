#!/usr/bin/env python3
"""Local HTTP server for the manual, human-paced C6 crowbar review UI.

Run:  python3 lab/tools/c6_manual_server.py
Open: http://localhost:8765

Endpoints:
  GET  /              -> c6_manual.html
  GET  /status        -> JSON state (LED, last reply, crowbar status, log)
  POST /action        -> JSON {"cmd": ..., ...}
  GET  /waveform.png  -> last ADC capture of a crowbar pulse
"""
from __future__ import annotations

import glob
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import serial  # noqa: E402
import faultycat as fc  # noqa: E402
from faultycmd.core.framing import FrameTimeout  # noqa: E402

PREFIXES = ("GPIO:", "SHELL:", "ADC:")
def find_c6_port() -> str | None:
    for p in ["/dev/ttyUSB0"] + sorted(glob.glob("/dev/ttyUSB*")):
        try:
            s = serial.Serial(p, 115200, timeout=0.05)
            s.dtr = False
            s.rts = False
            s.close()
            return p
        except Exception:  # noqa: BLE001
            pass
    return None

C6_PORT = None  # auto-discovered; the CP210x can re-enumerate
HTML = Path(__file__).with_name("c6_manual.html")
CAPTURE = ROOT / "runs" / "crowbar_adc_review.png"

lock = threading.Lock()
state = {
    "led": "blue",
    "last_reply": "",
    "crowbar": {"state": "?", "err": "?", "delay_us": 0, "width_ns": 0, "repeat": 1},
    "log": [],
    "message": "",
    "step": 0,
    "connected": False,
}
cat = None
ser = None


def log(line: str) -> None:
    state["log"].append({"t": time.strftime("%H:%M:%S"), "text": line})
    state["log"] = state["log"][-40:]
    state["last_reply"] = line


def disconnect() -> None:
    """Release every CDC/UART handle so other tools can use the ports."""
    global cat, ser
    if ser is not None:
        try:
            ser.close()
        except Exception:  # noqa: BLE001
            pass
        ser = None
    if cat is not None:
        try:
            cat.close()
        except Exception:  # noqa: BLE001
            pass
        cat = None
    state["connected"] = False
    log("Desconectado. Puertos liberados.")


def connect() -> None:
    """Open a fresh FaultyCat session and C6 UART (idempotent)."""
    global cat, ser
    disconnect()
    global C6_PORT
    cat = fc.connect()
    C6_PORT = find_c6_port()
    if C6_PORT is None:
        raise RuntimeError("C6 UART not found (no /dev/ttyUSB* answered)")
    ser = serial.Serial(C6_PORT, 115200, timeout=0.2)
    ser.dtr = False
    ser.rts = False
    time.sleep(0.8)
    ser.reset_input_buffer()
    cat.scanner.client.send_line("gpio 2 0", accept_prefixes=PREFIXES)
    state["connected"] = True
    log(f"Conectado. FaultyCat + C6 en {C6_PORT}.")


def reconnect() -> None:
    connect()


def read_reply(timeout: float = 0.6) -> str:
    buf = ""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if ser.in_waiting:
            c = ser.read(1).decode("utf-8", "replace")
            if c == "\n":
                if buf.strip():
                    return buf.strip()
            else:
                buf += c
        else:
            time.sleep(0.002)
    return buf.strip()


def act(req: dict) -> None:
    cmd = req.get("cmd")
    if cmd == "connect":
        connect()
    elif cmd == "disconnect":
        disconnect()
    elif cmd == "reconnect":
        reconnect()
    elif cmd == "reset":
        cat.target_reset(0, 10)
        time.sleep(1.2)
        ser.reset_input_buffer()
        boot = read_reply(0.5)
        state["led"] = "blue"
        log(f"RESET -> {boot[:60] or 'BOOT/READY'}")
    elif cmd == "pin":
        pin = str(req.get("pin", "0000"))[:4]
        ser.reset_input_buffer()
        ser.write(f"P{pin}\n".encode())
        time.sleep(0.12)
        ack = read_reply(0.3)
        log(f"PIN guardado: {pin} ({ack})")
    elif cmd == "go":
        cat.scanner.client.send_line("gpio 2 1", accept_prefixes=PREFIXES)
        time.sleep(0.3)
        r = read_reply(0.6)
        cat.scanner.client.send_line("gpio 2 0", accept_prefixes=PREFIXES)
        state["led"] = "green" if "GRANTED" in r else ("red" if "DENIED" in r else state["led"])
        log(f"GO -> {r or '(sin respuesta)'}")
    elif cmd == "fire":
        delay0 = int(req.get("delay0", req.get("delay", 0)))
        delay1 = int(req.get("delay1", delay0))
        width = int(req.get("width", 1000))
        repeat = int(req.get("repeat", 1))
        output = str(req.get("output", "hp"))
        cb = cat.crowbar
        try:
            cb.disarm()
        except Exception:  # noqa: BLE001
            pass
        cb.trigger = fc.CrowbarTrigger.EXT_RISING
        cb.output = fc.CrowbarOutput.LP if output == "lp" else fc.CrowbarOutput.HP
        cb.width_ns = width

        if delay1 == delay0:
            # Single configured delay: use the on-device multipulse engine.
            cb.delay_us = delay0
            cb.repeat = repeat
            cb.arm()
            cb.fire()
            cat.scanner.client.send_line("gpio 2 1", accept_prefixes=PREFIXES)
            time.sleep(0.4)
            r = read_reply(0.8)
            cat.scanner.client.send_line("gpio 2 0", accept_prefixes=PREFIXES)
        else:
            # Two distinct delays: fire each pulse from the host so the first
            # uses delay0 and every subsequent pulse uses delay1.
            r = ""
            for i in range(repeat):
                try:
                    cb.disarm()
                except Exception:  # noqa: BLE001
                    pass
                cb.delay_us = delay0 if i == 0 else delay1
                cb.repeat = 1
                cb.arm()
                cb.fire()
                cat.scanner.client.send_line("gpio 2 1", accept_prefixes=PREFIXES)
                time.sleep(0.05)
                cat.scanner.client.send_line("gpio 2 0", accept_prefixes=PREFIXES)
                if i == repeat - 1:
                    r = read_reply(0.8)
                time.sleep(0.02)
        st = cb.status
        state["crowbar"] = {
            "state": st.state.name, "err": st.err.name,
            "delay_us": delay0, "delay2_us": delay1,
            "width_ns": st.pulse_width_ns_actual,
            "repeat": repeat,
        }
        state["led"] = "green" if "GRANTED" in r else ("red" if "DENIED" in r else "yellow")
        log(f"CROWBAR d0={delay0}us d1={delay1}us w={width}ns x{repeat} {output} -> "
            f"{st.state.name}/{st.err.name} | {r[:50] or '(sin respuesta)'}")
        try:
            cb.disarm()
        except Exception:  # noqa: BLE001
            pass
    elif cmd == "capture":
        cb = cat.crowbar
        try:
            cb.disarm()
        except Exception:  # noqa: BLE001
            pass
        cb.trigger = fc.CrowbarTrigger.EXT_RISING
        cb.output = fc.CrowbarOutput.HP
        cb.delay_us = int(req.get("delay", 0))
        cb.width_ns = int(req.get("width", 20000))
        cb.repeat = int(req.get("repeat", 1))
        cat.scanner.client.send_line("adc start", accept_prefixes=PREFIXES)
        cb.arm()
        cb.fire()
        cat.scanner.client.send_line("gpio 2 1", accept_prefixes=PREFIXES)
        time.sleep(0.3)
        r = read_reply(0.6)
        cat.scanner.client.send_line("gpio 2 0", accept_prefixes=PREFIXES)
        cat.scanner.client.send_line("adc stop", accept_prefixes=PREFIXES)
        raw = b"".join(bytes(cat.emfi.capture(o, 512)) for o in range(0, 8192, 512))
        (ROOT / "runs" / "crowbar_adc_review.bin").write_bytes(raw)
        try:
            import numpy as np
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            a = np.frombuffer(raw, dtype=np.uint8)
            fig, ax = plt.subplots(figsize=(11, 3.2))
            ax.plot(a, lw=0.4)
            ax.set_ylim(240, 256)
            ax.set_title(f"GP29 / ESP_3V3 - crowbar {cb.width_ns}ns (resp: {r[:20]})")
            ax.grid(alpha=0.3)
            fig.tight_layout()
            CAPTURE.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(CAPTURE, dpi=110)
            log(f"ADC capturado: min={int(a.min())} base={int(np.median(a[-200:]))} ({len(raw)} muestras)")
        except Exception as exc:  # noqa: BLE001
            log(f"ADC guardado, grafica omitida: {exc}")
        try:
            cb.disarm()
        except Exception:  # noqa: BLE001
            pass
    else:
        log(f"Comando desconocido: {cmd}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        pass

    def _send(self, body: bytes, ctype: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/waveform.png"):
            if CAPTURE.exists():
                self._send(CAPTURE.read_bytes(), "image/png")
            else:
                self._send(b"", "image/png", 404)
        elif self.path.startswith("/status"):
            with lock:
                self._send(json.dumps(state).encode(), "application/json")
        else:
            self._send(HTML.read_bytes(), "text/html; charset=utf-8")

    def do_POST(self) -> None:
        if not self.path.startswith("/action"):
            self._send(b"{}", "application/json", 404)
            return
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n) or b"{}")
        with lock:
            try:
                act(req)
                state["message"] = "ok"
            except (FrameTimeout, ConnectionError, serial.SerialException,
                    OSError, fc.EngineError) as exc:
                state["message"] = f"{type(exc).__name__}: {exc}"
                log(state["message"])
                try:
                    reconnect()
                except Exception:  # noqa: BLE001
                    pass
        self._send(json.dumps({"message": state["message"]}).encode(), "application/json")


if __name__ == "__main__":
    try:
        connect()
    except Exception as exc:  # noqa: BLE001
        state["message"] = f"startup: {type(exc).__name__}: {exc}"
        log(state["message"])
    print("C6 manual UI: http://localhost:8765", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
    finally:
        disconnect()
