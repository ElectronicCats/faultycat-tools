# ESP32-C6 crowbar attacker

Firmware for the "rómpelo" demo: an ESP32-C6-DevKitC-1 drives a low-side
crowbar MOSFET on a small ATmega328P digital-lock target, sweeps delay/width,
reads `DENIED`/`GRANTED`, and shows the state on four LEDs.

**Full wiring, safety rules and bring-up procedure:**
[`docs/demo-romperlo/ESP32-C6-DEMO.md`](../../../../docs/demo-romperlo/ESP32-C6-DEMO.md)

## Pin map

| C6 GPIO | Function |
|---:|---|
| 0 | red LED (locked) |
| 1 | yellow LED (attacking) |
| 2 | green LED (granted) |
| 3 | blue LED (ready) |
| 6 | crowbar MOSFET gate (220 Ω; 10 kΩ pulldown) |
| 7 | target PD7 trigger (input, pulldown) |
| 10 | UART1 TX -> target PD0 |
| 11 | UART1 RX <- target PD1 |
| 18 | target RESET (active low) |
| 19 | start/stop button to GND |

The crowbar drain goes to the **target** 3.3 V rail only. Never to the C6
`3V3` pin, USB, or the FaultyCat rail.

## Build / flash

```bash
pio run
pio run -t upload --upload-port /dev/ttyACM0   # UART USB-C port
pio device monitor -b 115200
```

The native USB-C port is the C6 USB Serial/JTAG; the UART USB-C port is the
one that carries `Serial` (UART0). Use the UART port for this firmware.

## Console

| Command | Action |
|---|---|
| `s` | start sweep |
| `x` | stop |
| `r` | reset target, wait `READY` |
| `p <delay_us> <width_us>` | one attempt with `P0000` |
| `g <width_us>` | manual pulse — **dummy load only** |
| `w <window_us> <step_us>` | configure sweep |
| `c` | counters/config |
| `?` | help |

Default sweep: 0..10,000 µs in 2 µs steps, widths 1/2/4/8/16 µs, 20 µs
hard ceiling, 10 ms minimum period.

## Target companion

`../../arduino/glitch_target_lock/glitch_target_lock.ino` (ATmega328P, 3.3 V,
8 MHz). Compile:

```bash
arduino-cli compile --fqbn arduino:avr:pro:cpu=8MHzatmega328 \
  ../../arduino/glitch_target_lock
```
