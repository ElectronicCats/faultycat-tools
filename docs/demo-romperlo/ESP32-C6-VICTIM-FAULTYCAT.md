# Demo ESP32-C6 como víctima + FaultyCat (crowbar)

> Decisión del usuario, 2026-11-19: **el C6 es la víctima** y el ataque lo
> hace el **FaultyCat**. Los LEDs del C6 muestran el candado roto.
> Diseño alternativo (C6 como atacante con MOSFET propio): `ESP32-C6-DEMO.md`.

## 1. Idea

El C6 corre un candado digital: PIN incorrecto → rojo, correcto → verde.
Durante la comprobación, el C6 levanta un GPIO de *trigger*. El FaultyCat
ve ese flanco, espera `delay_us` y corta brevemente el VCC del módulo C6
con su crowbar (MOSFET de lado bajo, salida `HP`). Si el pulso corrompe el
flag de autenticación en SRAM, el PIN incorrecto devuelve `GRANTED` y el
C6 enciende el LED verde.

Lo que se ve en el **LED RGB onboard** del C6 (WS2812 en GPIO8):

| Color | Estado |
|---|---|
| Azul | arranque / listo |
| Amarillo | comprobando (ventana abierta, 80 ms visibles) |
| Rojo | cerrado / intento denegado |
| Verde | **bypass concedido** |

El RGB es un periférico alimentado desde `VCC_5V` (a través de D6), no desde
ninguno de los rails de 3,3 V. Por eso **mantiene su color aunque el crowbar
corte el VCC del módulo**; es mejor que los LEDs discretos para esta demo.

## 2. Arquitectura

```mermaid
flowchart LR
  PC[PC] -->|USB CDC| FC[FaultyCat v3]
  PC -->|USB-UART| C6[ESP32-C6 DevKitC-1]
  FC -->|J7 GLITCHER| VCC[ESP_3V3 módulo C6]
  FC -->|GND| C6
  FC -->|J9 TRIGGER_IN| C6
  FC -->|CH0/GP0 reset| C6
  PSU[3.3V fuente limitada] -->|J5 lado módulo| VCC
  C6 -->|RGB: azul/amarillo/rojo/verde| LEDS
```

En texto:

```
  PC ──USB──► FaultyCat ──J7──────► ESP_3V3 (módulo C6, lado J5)
                  │                      │
                  GND ───────────────────┴── GND común
                  J9 ◄── GPIO6 del C6 (trigger)
                  J10 ◄── 3V3 periférico del C6 (VREF del level shifter)
                  CH0 ──► RST del C6 (reset por intento, VREF=3.3V)

  PC ──USB-UART──► C6 (Serial 115200: BOOT / READY / DENIED / GRANTED)

  3.3V con límite de corriente ──► 1µF ──► ESP_3V3
                                          └── J7 del FaultyCat
```

## 3. Cableado detallado

### 3.1 Alimentación del módulo C6 (paso crítico)

El DevKitC-1 tiene el jumper **J5** entre el rail `VCC_3V3` (periféricos,
alimentado por USB) y `ESP_3V3` (VCC del módulo WROOM). El crowbar debe
cortar **solo** `ESP_3V3`, no el rail USB/periférico.

1. **Quitar el jumper J5** (fuente: guía oficial del DevKitC-1, sección
   *Current Measurement*).
2. Con USB conectado y J5 quitado, identificar con el multímetro el lado de
   J5 que **no** está a 3,3 V: es `ESP_3V3` (lado del módulo). El otro lado
   es `VCC_3V3` (periféricos). Verificar continuidad hasta el pin 2 (3V3)
   del módulo U4 si hace falta.
3. Alimentar `ESP_3V3` desde una **fuente de 3,3 V con límite de corriente**
   (~500 mA), con **1 µF** cerca del pin del módulo. No poner una resistencia
   serie grande: el C6 puede consumir varios cientos de mA y una de 10 Ω lo
   dejaría sin tensión. El límite de la fuente es la protección; una polyfuse
   de 500 mA es la segunda barrera.
4. El USB sigue alimentando el puente UART y los periféricos. Por eso el
   puerto USB-UART del C6 sigue vivo aunque el módulo se resetea/glitchea.

### 3.2 FaultyCat ↔ C6

| FaultyCat | C6 | Nota |
|---|---|---|
| J7 (`GLITCHER`) | `ESP_3V3` (lado módulo de J5) | salida del crowbar HP |
| GND | GND (J1-15 / J3-1) | estrella común |
| J9 pin 1 (`TRIGGER_IN`) | GPIO6 (J1-5) | flanco de subida |
| J10 pin 1 (`TRIGGER_VREF`) | 3V3 periférico (J1-1) | VREF del level shifter U6 |
| CH0 / GP0 (J3) | RST (J1-2) | reset por intento; VREF switch en 3,3 V |
| — | USB-UART | cable separado al PC para `Serial` |

J9 y J10 tienen **los dos pines en el mismo net** (pass-through). Usar un
pin de cada conector y dejar el otro libre; **no** puentear el segundo pin a
GND, porque eso cortaría la referencia.

El switch `VREF` de la placa (SW7, 3 posiciones: 1,8 / 3,3 / 5 V) debe estar
en **3,3 V** para que el reset por GP0 llegue al C6 con nivel válido.

### 3.3 RGB en el C6

Se usa el WS2812 onboard (GPIO8) con `rgbLedWrite()`: azul = listo,
amarillo = comprobando (80 ms), rojo = denegado, verde = bypass. No hacen
falta LEDs ni resistencias externas. GPIO8 es strapping pin, pero solo se
conduce después del arranque; el estado de strapping se latchea en reset.

## 4. Firmware del C6 (víctima)

Proyecto: `faultycat-tools/lab/esp32c6/c6_auth_victim/`.

- **Compilado** con PlatformIO (`esp32-c6-devkitc-1`): `SUCCESS`, RAM 4,6 %,
  Flash 20,5 %.
- En `setup()`:
  - `esp_brownout_disable()` (API privada `esp_private/brownout.h`): sin esto,
    el BOD resetearía el chip en vez de dejarnos ver un fault.
  - `esp_task_wdt_deinit()`: la ventana larga no debe disparar el watchdog.
  - Imprime `BOOT reset=<razón>` y `READY` por `Serial` (115200).
- Protocolo: recibe `P0000\n` (o `P1234\n`) y responde `DENIED` / `GRANTED`.
- `auth_check()` es `IRAM_ATTR` + `noinline`, corre con interrupciones
  desactivadas y **no toca flash**:secretos y flag están en DRAM, el bucle
  está en IRAM y el trigger se escribe con registros (`GPIO.out_w1ts`/`w1tc`).
- Secuencia: trigger HIGH → comparar (primer fallo escribe `g_ok=0` una sola
  vez) → bucle final de ~7,5 ms → trigger LOW → rehabilitar interrupciones →
  respuesta y LEDs.
- Un `GRANTED` con `P0000` es el bypass. Un `BOOT ...` en lugar de la
  respuesta significa que el C6 se reseteó (no es un bypass).

## 5. Configuración del FaultyCat y campaign

Se usa el **crowbar**, no EMFI. El EMFI del FaultyCat tendría que atravesar
el shield metálico del módulo WROOM del C6; en el paper de USENIX WOOT'24
sobre ESP32 hubo que **retirar el shield** con aire caliente. Es una opción
de investigación, no la primera prueba.

Parámetros iniciales:

- `trigger = EXT_RISING` (el flanco lo pone el C6 en GPIO6).
- `output = HP` (GP16, el MOSFET real; `LP` solo para probar el enlace).
- `delay_us`: 0..1000 µs, paso 10 µs (dentro de la ventana de ~7,5 ms).
- `width_ns`: 100..500 ns, paso 50 ns (conservador; subir hasta 1000 ns si no
  hay efecto).

Script puente: `faultycat-tools/lab/scripts/run_c6_victim_crowbar.py`.

```bash
cd faultycat-tools
python3 lab/scripts/run_c6_victim_crowbar.py \
  --c6-port /dev/ttyACM1 \
  --delay 0:1000:10 --width 100:500:50 \
  --out runs/esp32c6-victim-crowbar.jsonl
```

El script:

1. conecta con `fc.connect()` (usa los CDCs del FaultyCat),
2. por intento: resetea el C6 con `cat.target_reset(0, 10)`, espera `READY`,
   configura, arma **y llama a `fire()`** (pasa a `WAITING`; sin esto el
   flanco externo se ignora), manda `P0000\n`, lee la respuesta del puerto
   USB-UART del C6 y consulta `cat.crowbar.status`,
3. escribe una línea JSON por intento (`delay_us`, `width_ns`, `result`,
   `state`, `err`, `elapsed_s`) y se detiene en el primer `granted`.

`runs/` está en `.gitignore`; los checkpoints no viajan con git.

## 6. Puesta en marcha

1. **Sin crowbar**: flashear `c6_auth_victim`, abrir el monitor a 115200,
   ver `BOOT`/`READY`, mandar `P1234` → verde/`GRANTED`, `P0000` → rojo/
   `DENIED`. Confirmar que GPIO6 (trigger) sube durante la comprobación.
2. **Quitar J5 y alimentar el módulo** desde la fuente limitada; verificar
   que el C6 sigue arrancando y que el puerto USB-UART sigue vivo.
3. **Crowbar descargado**: con `output LP` y un delay corto, disparar un
   intento y medir en el osciloscopio el pulso en `ESP_3V3`. Confirmar que
   el rail cae y se recupera y que el C6 no se resetea. Si se resetea, bajar
   anchura.
4. **Barrido**: ejecutar el script con la rejilla inicial. Mirar la columna
   `result`: `locked` es lo normal, `reset` significa que el dip fue demasiado
   profundo, `granted` es el objetivo.
5. **Repetibilidad**: una vez encontrado un par, repetirlo 10 veces. Si no es
   estable, afinar `FINAL_ITER` (ventana), anchura y fuente.
6. **Demo de stand**: fijar el par ganador, dejar los LEDs a la vista y
   explicar que el primer intento con PIN incorrecto puede fallar: eso mismo
   es el ataque real.

## 7. Riesgos y cómo mitigarlos

| Riesgo | Síntoma | Mitigación |
|---|---|---|
| El C6 se resetea (`BOOT`) | No hay `DENIED`; reaparece `READY` | Pulso más corto/débil; fuente con límite; comprobar que el BOD está desactivado |
| El C6 se cuelga | Sin trigger/respuesta | Reset por GP0; bajar `FINAL_ITER`; revisar VREF=3,3 V |
| Flash corrupta | No arranca tras reset | No hay escrituras a flash dentro de la ventana; reflashear por USB |
| El rail USB/periférico se corta | Se desconecta el puerto serie | J5 **quitado**: crowbar solo en `ESP_3V3`, nunca en J1-1 ni en VBUS |
| Falta de flanco trigger | `state` no llega a FIRED | J9/J10 bien cableados; VREF en 3,3 V; revisar GPIO6 |
| Falso positivo | `GRANTED` sin LED verde | Comparar respuesta UART y LED; repetir el par |
| EMFI por el shield | Ningún efecto | No usar EMFI sin retirar el shield del módulo |

**Regla de oro:** el crowbar del FaultyCat (J7) va **únicamente** al lado
`ESP_3V3` de J5. Nunca al pin 3V3 del header J1, nunca a USB, nunca al rail
del propio FaultyCat.

## 8. Lo comprobado y lo que falta

Comprobado en esta sesión (sin hardware conectado):

- `c6_auth_victim` compila; `esp_brownout_disable()`,
  `esp_task_wdt_deinit()`, `IRAM_ATTR` y `GPIO.out_w1ts` enlazan con el
  framework instalado.
- `run_c6_victim_crowbar.py` pasa `py_compile` y muestra `--help`.
- El crowbar del FaultyCat es un MOSFET de lado bajo entre `GLITCHER` (J7) y
  GND (Q7/Q8, gates GP16/GP17); J9/J10 son la entrada de trigger con VREF.
- El jumper J5 del DevKitC-1 separa `VCC_3V3` de `ESP_3V3`.

Falta (bloqueado sin hardware):

- Conectar C6 + FaultyCat; comprobar J5, fuente limitada y VREF.
- Medir la ventana real del trigger y el pulso del crowbar.
- Buscar el primer `granted` y medir repetibilidad.
- Si no aparece nunca: considerar reloj más bajo (bajar `FINAL_ITER` no
  ayuda; lo que ayuda es acortar el ciclo de instrucción del target, p. ej.
  correr el C6 a 80 MHz durante la ventana o pasar a un target AVR).

## 9. Referencias

- Guía ESP32-C6-DevKitC-1 (pinout, J5, power options):
  <https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c6/esp32-c6-devkitc-1/user_guide.html>
- Esquemático DevKitC-1 (J5 entre `VCC_3V3` y `ESP_3V3`, módulo U4 pin 2):
  <https://cdn-shop.adafruit.com/product-files/5672/5672_esp32-c6-devkitc-1-schematics.pdf>
- FaultyCat `HARDWARE_V2.md`, `drivers/crowbar_mosfet/`, netlist de
  `Hardware/FaultyCat.kicad_sch` (J7, J9, J10, Q7/Q8).
- `faultycat-tools/docs/02-Usage-Guide.md` (crowbar, campaign).
- USENIX WOOT'24, *Breaking Espressif's ESP32 V3* (shield removal para EMFI).
