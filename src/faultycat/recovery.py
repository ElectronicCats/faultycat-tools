"""Software recovery for a FaultyCat whose USB PHY has latched up.

The crowbar's high-current pulses can leave the RP2040's USB peripheral
unresponsive while the CPU keeps running: ``lsusb`` still shows the device,
the four ``/dev/ttyACM*`` nodes exist, no process holds them, but no CDC
answers and the kernel logs no disconnect. A hardware watchdog cannot fix
that (the CPU is alive and still feeding it).

:func:`usb_bus_reset` issues ``USBDEVFS_RESET`` on the usbfs node, which
re-enumerates the device and clears the latched PHY without unplugging it.
It needs write access to ``/dev/bus/usb/BBB/DDD``; install
``deploy/99-faultycat-usb.rules`` once to grant it.

:func:`magic_baud_bootsel` is the RP2040 1200-baud touch. It only works when
the firmware is alive enough to process line-coding callbacks, so it is for
reflashing a healthy board, not for a latched PHY.
"""

from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path

VID = 0x1209
PID = 0xFA17

# linux/usbdevice_fs.h: _IO('U', 20)
USBDEVFS_RESET = 0x5517


def _sysfs_devices() -> list[Path]:
    base = Path("/sys/bus/usb/devices")
    found = []
    for dev in base.glob("*"):
        try:
            vid = (dev / "idVendor").read_text().strip()
            pid = (dev / "idProduct").read_text().strip()
        except OSError:
            continue
        if vid.lower() == f"{VID:04x}" and pid.lower() == f"{PID:04x}":
            found.append(dev)
    return found


def usb_node() -> str | None:
    """Return the usbfs node (``/dev/bus/usb/BBB/DDD``) of the FaultyCat."""
    devs = _sysfs_devices()
    if not devs:
        return None
    dev = devs[0]
    try:
        bus = int((dev / "busnum").read_text().strip())
        addr = int((dev / "devnum").read_text().strip())
    except OSError:
        return None
    return f"/dev/bus/usb/{bus:03d}/{addr:03d}"


def usb_bus_reset() -> bool:
    """Reset the FaultyCat's USB port. Returns False if no board is present.

    Raises ``PermissionError`` with the udev-rule hint when the node is not
    writable, so the caller can tell "needs one-time setup" apart from
    "board is gone".
    """
    node = usb_node()
    if node is None:
        return False
    try:
        fd = os.open(node, os.O_WRONLY)
    except PermissionError as exc:
        raise PermissionError(
            f"no write access to {node}; install deploy/99-faultycat-usb.rules "
            "(one-time, needs sudo) or run `sudo usbreset 1209:fa17`"
        ) from exc
    try:
        fcntl.ioctl(fd, USBDEVFS_RESET, 0)
    finally:
        os.close(fd)
    return True


def magic_baud_bootsel(wait_s: float = 3.0) -> list[str]:
    """Open every FaultyCat CDC at 1200 baud to request RP2040 BOOTSEL.

    Returns the ports touched. The board re-enumerates as ``2e8a:0003``
    (RPI-RP2) when its firmware is alive to handle the line-coding callback.
    """
    import serial  # noqa: PLC0415
    from serial.tools import list_ports  # noqa: PLC0415

    ports = sorted(
        p.device for p in list_ports.comports() if p.vid == VID and p.pid == PID
    )
    for dev in ports:
        try:
            ser = serial.Serial(dev, 1200, timeout=0.2)
            ser.close()
        except Exception:  # noqa: BLE001 — best effort, try the next CDC
            pass
        time.sleep(0.1)
    time.sleep(wait_s)
    return ports


__all__ = ["usb_bus_reset", "usb_node", "magic_baud_bootsel", "USBDEVFS_RESET"]
