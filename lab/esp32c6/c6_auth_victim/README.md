# ESP32-C6 víctima — FaultyCat crowbar demo

El C6 corre un candado digital. El FaultyCat dispara su crowbar (`HP`) contra
el VCC del **módulo** C6 y el C6 muestra el resultado en su **LED RGB
onboard**: azul = arranque, amarillo = comprobando, rojo = cerrado,
verde = bypass. El RGB sigue encendido aunque se corte el VCC del módulo.

**Guía completa (cableado, J5, seguridad, campaign):**
[`docs/demo-romperlo/ESP32-C6-VICTIM-FAULTYCAT.md`](../../../../docs/demo-romperlo/ESP32-C6-VICTIM-FAULTYCAT.md)

## Pines

| GPIO | Función |
|---:|---|
| 8 | LED RGB onboard (WS2812): azul/amarillo/rojo/verde |
| 6 | trigger al FaultyCat J9 (`TRIGGER_IN`) |

Protocolo USB-UART a 115200: `BOOT ...`, `READY`, y respuestas
`DENIED` / `GRANTED` a `P0000\n` o `P1234\n`.

## Build

```bash
pio run
pio run -t upload --upload-port /dev/ttyACM1   # puerto USB-UART del C6
```

## Campaign

```bash
cd ../../..   # faultycat-tools
python3 lab/scripts/run_c6_victim_crowbar.py \
  --c6-port /dev/ttyACM1 \
  --delay 0:1000:10 --width 100:500:50 \
  --out runs/esp32c6-victim-crowbar.jsonl
```

Requiere: jumper **J5 quitado**, módulo alimentado desde fuente 3,3 V con
límite de corriente, J7 del FaultyCat en `ESP_3V3`, J10 a 3,3 V, VREF del
FaultyCat en 3,3 V y CH0→RST del C6.

**Nunca** conectar el crowbar al pin 3V3 del header J1 ni a USB.
