# La señal del crowbar, parámetro a parámetro

Guía visual de lo que configura cada parámetro del CLI y del firmware sobre la
señal de ataque. El crowbar es un **cortocircuito controlado VCC→GND** sobre el
riel del target: cada pulso baja el riel a 0 V durante `--width-ns` y luego lo
deja recuperarse.

![Riel del target y gate del FET en gráficas separadas, con cotas de medida por tramo](crowbar_signal.png)

*Arriba: riel del target (0–5 V) con cotas. Abajo: gate del FET (0–3,3 V). Las
bandas de color marcan la región que controla cada parámetro; las cotas con
flechas indican el tamaño real de cada tramo, y P1–P3 son los pulsos que
genera `repeat`.*

## Qué configura cada parámetro

| Parámetro | Dónde vive | Qué controla en la señal |
|---|---|---|
| `--delay-us` | CLI (`crowbar configure`) · firmware `delay_us` | Retardo del **trigger al primer pulso**. Durante ese tiempo el riel se queda en 5 V, intacto. |
| `--width-ns` | CLI · firmware `width_ns` | **Ancho de cada pulso** (cuánto tiempo el riel queda cortado a 0 V). Techo seguro por defecto: **50000 ns (50 µs)**. |
| `inter_pulse_gap_us` | firmware (host de campañas: `delay2`) | **Hueco entre los pulsos 2..N**. Durante el hueco el riel se recupera a 5 V. `0` = igual que `--delay-us`. |
| `repeat` | u32 opcional del protocolo / eje de campaña | **Pulsos por trigger**: cuántas caídas dispara cada `crowbar fire`. |
| `--output lp\|hp` | CLI · firmware `output` | Qué rama del MOSFET conduce (LP = suave, HP = potencia real). Se ve en la traza **gate**. |

## Anatomía de la señal (de izquierda a derecha)

1. **TRIG**: llega el trigger; desde aquí cuenta `--delay-us`.
2. **Primer pulso**: el riel cae de 5 V a 0 V durante `--width-ns`.
3. **`inter_pulse_gap_us`**: el riel se recupera a 5 V antes del siguiente pulso.
4. Se repite hasta completar `repeat` pulsos.
5. **Recuperación final**: el riel vuelve a 5 V (curva exponencial, carga de los
   condensadores del riel).

La regla del target es la misma que usa el reto UART/SPI: la gráfica es el
*efecto físico* de esa configuración sobre el riel; el LA mide los pines
digitales que disparan el gate.

## Notas de seguridad y compatibilidad

- Techo seguro de `--width-ns`: **50 µs por defecto** (commit `a411b00`,
  *safe-by-default*); el rango completo de hardware queda detrás de
  `CROWBAR_UNLOCK_HW_LIMITS` y es solo para caracterización en banco.
- El nombre del hueco en el firmware es `inter_pulse_gap_us` (renombrado desde
  `delay2_us`, commit `3327501`); el wire no cambia y los hosts que mandan
  `delay2` siguen siendo compatibles.
- La figura usa el mismo render que el playground de la app web
  (sección **03 · Señal ↔ Config**); los valores del ejemplo son
  `--delay-us 50`, `--width-ns 10000`, hueco 60 µs y `repeat 3`.
