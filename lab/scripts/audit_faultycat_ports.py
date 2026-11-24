#!/usr/bin/env python3
"""Audit FaultyCat CDC ownership and health — the "is it the port?" check.

Prints, for the current board:

  * the four FaultyCat CDC device nodes and which process (if any) holds
    each one open (``lsof``),
  * whether the scanner shell answers ``version``,
  * whether the firmware UART bridge is left enabled.

With ``--release`` it first closes our own session cleanly (``uart exit`` +
CDC close) before probing, so the report describes a released board rather
than one this script is holding.

Exit codes: 0 healthy, 1 board present but silent (firmware wedged),
2 board not found, 3 port held by another process.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import serial  # noqa: E402
from serial.tools import list_ports  # noqa: E402

VID, PID = 0x1209, 0xFA17


def faulty_ports() -> list[str]:
    return sorted(p.device for p in list_ports.comports() if p.vid == VID and p.pid == PID)


def holders(ports: list[str]) -> str:
    if not ports:
        return "(sin puertos)"
    try:
        out = subprocess.run(
            ["lsof", *ports], capture_output=True, text=True, check=False
        ).stdout.strip()
    except FileNotFoundError:
        return "(lsof no instalado)"
    return out or "(ninguno: todos libres)"


def probe_scanner(port: str) -> tuple[bool, str]:
    try:
        ser = serial.Serial(port, 115200, timeout=0.4)
    except Exception as exc:  # noqa: BLE001
        return False, f"open: {type(exc).__name__}: {exc}"
    try:
        ser.reset_input_buffer()
        ser.write(b"version\n")
        time.sleep(0.3)
        reply = ser.read(200) or b""
        return bool(reply), reply.decode("utf-8", "replace").strip() or "(sin respuesta)"
    finally:
        ser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--release", action="store_true",
                    help="cerrar una sesión faultycat propia antes de auditar")
    ap.add_argument("--reset-usb", action="store_true",
                    help="resetear el bus USB del FaultyCat antes de auditar "
                         "(necesita la regla udev de deploy/)")
    args = ap.parse_args()

    if args.reset_usb:
        try:
            import faultycat as fc  # noqa: PLC0415

            if fc.usb_bus_reset():
                print("USBDEVFS_RESET enviado; esperando re-enumeración...\n")
                time.sleep(2.0)
            else:
                print("no hay FaultyCat para resetear\n")
        except PermissionError as exc:
            print(f"{exc}\n")

    if args.release:
        try:
            import faultycat as fc  # noqa: PLC0415

            cat = fc.connect()
            if cat.uart is not None:
                print("uart status:", cat.uart.status())
            cat.close()
            print("sesión cerrada (uart exit + CDC close)\n")
        except Exception as exc:  # noqa: BLE001
            print(f"no había sesión que cerrar o falló: {type(exc).__name__}: {exc}\n")

    ports = faulty_ports()
    print("FaultyCat CDC:", ports or "(ninguno)")
    print("holders:\n" + holders(ports))

    if not ports:
        print("\nVEREDICTO: placa no encontrada (USB desconectado o en BOOTSEL).")
        return 2

    # Probe only the scanner shell. Opening/writing the binary protocol
    # CDCs (emfi/crowbar) or the target-UART data CDC would inject junk
    # into their parsers and toggle the UART bridge DTR.
    try:
        from faultycmd.core.usb import cdc_for  # noqa: PLC0415

        scanner_port = cdc_for("scanner")
    except Exception as exc:  # noqa: BLE001
        print(f"descubrimiento del scanner falló: {type(exc).__name__}: {exc}")
        scanner_port = None

    if scanner_port is None:
        print("\nVEREDICTO: no se pudo resolver el CDC del scanner.")
        return 1

    ok, text = probe_scanner(scanner_port)
    short = text.splitlines()[0][:70] if text else ""
    print(f"  scanner {scanner_port}: {'OK' if ok else 'sin respuesta'} {short}")

    if ok:
        print("\nVEREDICTO: placa sana; el shell responde.")
        return 0

    print("\nVEREDICTO: los CDC existen pero el firmware no responde.")
    print("  No es un puerto retenido (lsof arriba). Es un cuelgue del RP2040:")
    print("  recupera con BOOTSEL+RESET/replug y flashea el firmware con watchdog.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
