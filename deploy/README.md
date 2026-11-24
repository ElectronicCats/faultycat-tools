# FaultyCat USB recovery

`99-faultycat-usb.rules` grants the local user write access to the
FaultyCat usbfs node so `faultycat.recovery.usb_bus_reset()` can recover a
latched USB PHY without `sudo`.

```bash
sudo install -m 644 deploy/99-faultycat-usb.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --attr-match=idVendor=1209
```

Verify:

```bash
python lab/scripts/audit_faultycat_ports.py --reset-usb
```

The rule matches only VID:PID `1209:fa17` (FaultyCat v3).
