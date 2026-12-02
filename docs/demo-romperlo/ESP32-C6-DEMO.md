# Demo ESP32-C6: bypass de autenticación con LEDs

> **Decisión del usuario (2026-11-19):** se eligió la variante en la que el
> **C6 es la víctima** y el FaultyCat hace el glitch. Esa guía es
> `ESP32-C6-VICTIM-FAULTYCAT.md`. Este documento se conserva como la
> alternativa (C6 atacante autónomo con MOSFET propio).

> Estado: **diseño + firmware compilable**. Todavía **no** validado en hardware:
> en la sesión del 2026-11-19 no había FaultyCat, Glasgow ni ESP32-C6 conectados
> por USB. Este documento separa lo **verificado** (toolchain, pines, APIs,
> esquemático) de lo que **hay que caracterizar en banco** (tasa de acierto).

## 0. Decisión recomendada (TL;DR)

Para la primera demo que funcione de verdad, **el ESP32-C6 es el atacante**, no la
víctima:

- El C6 ejecuta la campaña, genera el pulso de crowbar, lee la respuesta del
  candado y muestra el estado en LEDs rojo/amarillo/verde/azul.
- La víctima es un **ATmega328P a 3,3 V / 8 MHz** con un candado digital
  (`PIN` + flag de autenticación). Es un target clásico de glitching, barato y
  recuperable.
- El pulso lo da un **MOSFET crowbar** (`IRLML6344` o similar) controlado
  directamente por un GPIO del C6. No hace falta PC ni FaultyCat para atacar.
- El **FaultyCat** se puede usar en una variante (sección 8.2) para disparar su
  crowbar/EMFI con el trigger del C6, pero no es necesario para la demo autónoma.

**Por qué no empezar con el C6 como víctima:** el C6 es un SoC RISC-V a 160 MHz,
con caché, BOD activo por defecto y módulo con *shield* metálico. El EMFI a través
del shield no es fiable (el paper de USENIX WOOT'24 sobre ESP32 **quitó el shield**
para poder inyectar); el crowbar es posible pero exige alimentar el C6 desde una
fuente separada, desactivar el BOD y caracterizar el rail. Es un objetivo de
investigación, no la primera demo de stand. Ver sección 8.1.

**Lo que sí está verificado:** el firmware del C6 compila con PlatformIO
(`espressif32` + Arduino-ESP32 3.3.11), incluyendo `esp_brownout_disable()` y
`esp_task_wdt_deinit()`; el pinout del DevKitC-1 está sacado de la guía oficial; el
crowbar del FaultyCat es un MOSFET de lado bajo entre `GLITCHER` (J7) y GND.

---

## 1. Restricciones y hechos comprobados

### 1.1 El C6 no puede ser *USB host*

El ESP32-C6 integra **USB Serial/JTAG** (dispositivo, 12 Mbps). No tiene USB OTG
host. Por eso el C6 **no puede controlar el FaultyCat por USB** sin un host
intermedio (PC, Raspberry Pi o un shield USB host). El DevKitC-1 tiene dos puertos
USB-C:

- **USB Type-C to UART**: va al puente USB-UART y a `UART0` (GPIO16/17). Es el que
  se usa para flashear y para los logs `Serial`.
- **ESP32-C6 USB Type-C**: va al USB nativo del chip (GPIO12/13). Es dispositivo,
  no host.

Consecuencia de diseño: si el C6 va a "hacer el ataque" solo, el actuador del
glitch tiene que colgar de un **GPIO** (MOSFET crowbar propio), no del USB.

Fuente: guía oficial ESP32-C6-DevKitC-1 v1.2, tabla de componentes y headers.

### 1.2 Pinout del DevKitC-1 (resumen útil)

| Header | Pin | Nombre | GPIO | Notas |
|---|---:|---|---:|---|
| J1 | 1 | 3V3 | — | salida del LDO de la placa; **no** usar para el rail que se crowbarrea |
| J1 | 2 | RST | — | reset del C6 |
| J1 | 3 | 4 | 4 | strapping (MTMS); evitar para el pulso |
| J1 | 4 | 5 | 5 | strapping (MTDI); evitar para el pulso |
| J1 | 5 | 6 | 6 | libre; **gate del crowbar** |
| J1 | 6 | 7 | 7 | libre; **trigger del target** |
| J1 | 7 | 0 | 0 | LED rojo |
| J1 | 8 | 1 | 1 | LED amarillo |
| J1 | 9 | 8 | 8 | LED RGB onboard (WS2812); no usar para otra cosa |
| J1 | 10 | 10 | 10 | UART1 TX → target RX |
| J1 | 11 | 11 | 11 | UART1 RX ← target TX |
| J1 | 12 | 2 | 2 | LED verde |
| J1 | 13 | 3 | 3 | LED azul |
| J1 | 14 | 5V | — | 5 V del USB |
| J1 | 15 | G | — | GND |
| J3 | 9 | 19 | 19 | botón start/stop (a GND, pull-up interno) |
| J3 | 10 | 18 | 18 | reset del target (activo bajo) |
| J3 | 1/12/15 | G | — | GND |

Strapping pins del C6: **GPIO4, GPIO5, GPIO8, GPIO9, GPIO15**. No poner el gate
del crowbar ni el reset del target en esos pines, para no afectar el arranque.
GPIO8 es el LED RGB onboard; GPIO9 es el botón BOOT.

Fuente: <https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c6/esp32-c6-devkitc-1/user_guide.html>

### 1.3 BOD y watchdog del C6

- El **brownout detector** del C6 está activo por defecto. La API privada
  `esp_brownout_disable()` existe en
  `components/esp_hw_support/power_supply/brownout.c` y se declara en
  `esp_private/brownout.h`. Un sketch de prueba que la llama **compila y enlaza**
  con el framework instalado.
- `esp_task_wdt_deinit()` también compila. Si el firmware del atacante bloquea el
  loop durante una campaña, conviene desactivar el task WDT o alimentarlo.
- En el C6 **no** hay una API pública de Arduino para el BOD; es una API privada de
  ESP-IDF. Esto es aceptable para un banco, pero hay que revisarlo al cambiar de
  versión del core.

### 1.4 Crowbar del FaultyCat (por qué el MOSFET es aparte)

En el esquemático del FaultyCat (`faultycat/Hardware/FaultyCat.kicad_sch`) el
crowbar son dos MOSFET N en paralelo (`Q7`, `Q8`), con:

- **drain** al net `/GLITCHER` (header `J7`, 2 pines),
- **source** a GND,
- **gate** a `HPGLITCH2` (GP16) / `LPGLITCH2` (GP17) del RP2040.

Es decir: el FaultyCat **corta a GND** el nodo que le conectes en J7. No es una
fuente de alimentación; hay que alimentar el target aparte y con límite de
corriente. El crowbar del C6 es el mismo principio, pero con un MOSFET propio y el
GPIO del C6 como gate: más simple para una demo autónoma.

El **EMFI** del FaultyCat es otra cosa: salida SMA, condensador a ~250 V, bobina.
El C6 no puede generar EMFI; para EMFI hace falta el FaultyCat (o un driver
equivalente). Por eso la demo autónoma usa crowbar.

Fuente: `faultycat-firmware/docs/HARDWARE_V2.md`, `drivers/crowbar_mosfet/`, y el
netlist exportado del `.kicad_sch`.

### 1.5 EMFI sobre el C6: el shield

El módulo `ESP32-C6-WROOM-1` lleva un **shield metálico** sobre el chip y la flash.
El paper "Breaking Espressif's ESP32 V3" (USENIX WOOT'24) describe un ataque EMFI
sobre un `ESP32-WROOM-32E` y, para habilitarlo, **retira el shield** con aire
caliente. No es un paso no destructivo. Para la variante C6-víctima con EMFI
habría que asumir esa modificación (o usar un módulo sin shield), además de
caracterizar posición/anchura. Para la primera demo, crowbar.

Fuente: <https://www.usenix.org/system/files/woot24-delvaux.pdf>

---

## 2. Arquitectura de la demo recomendada

### 2.1 Diagrama

```mermaid
flowchart LR
  PC[PC / USB 5V] -->|USB UART| C6[ESP32-C6 DevKitC-1]
  C6 -->|GPIO6 + 220Ω| Q[IRLML6344 crowbar]
  Q -->|drain| TVCC[Target VCC 3.3V]
  Q -->|source| GND[GND star]
  PSU[5V supply] --> LDO[3.3V LDO] --> R[10Ω 2W] --> TVCC
  TVCC --> T[ATmega328P digital lock]
  T -->|PD1 TX / PD0 RX| C6
  T -->|PD7 trigger| C6
  C6 -->|GPIO18 reset| T
  T --> LEDT[LED rojo / verde]
  C6 --> LEDC[LED rojo/amarillo/verde/azul]
```

Esquema en texto:

```
   PC USB ──► ESP32-C6 ── GPIO6 ──220Ω──► gate IRLML6344
                 │  ▲                         drain ──► Target VCC (3.3V)
                 │  │                         source ─► GND
                 │  └── GPIO7 ◄── PD7 (trigger) ── ATmega328P
                 │      GPIO11 ◄── PD1 (TX)  ────┤
                 │      GPIO10 ──► PD0 (RX)  ────┤
                 │      GPIO18 ──► RESET ────────┤
                 │                               │
                 └── GND ────────────────────────┴── GND
                                                  │
   5V ──► LDO 3.3V ──10Ω 2W──► VCC del ATmega ───┘
                              │
                             1µF + 100nF a GND
```

### 2.2 Dominios de alimentación (clave para no resetear el C6)

- **C6**: alimentado por su USB (PC o cargador). Su LDO de 3,3 V alimenta solo la
  lógica del C6 y los LEDs.
- **Target**: alimentado por una **fuente de 3,3 V separada** (LDO próprio o fuente
  de banco), con **10 Ω en serie** y **1 µF** en el VCC del ATmega. El crowbar
  corta **solo** ese rail.
- **GND común** en estrella, en el source del MOSFET / GND del ATmega. La corriente
  del pulso circula por el lazo target→MOSFET→GND del target, no por el USB del C6.
- **Nunca** conectar el drain del crowbar al pin `3V3` del C6: si se dispara, se
  lleva por delante el LDO del DevKit y posiblemente el C6.

### 2.3 Por qué un ATmega328P y no el C6 como víctima

| Criterio | C6 como víctima | ATmega328P como víctima |
|---|---|---|
| Núcleo | RISC-V 160 MHz, caché | AVR 8 MHz, sin caché |
| BOD | activo por defecto; API privada | fuse; se puede desactivar |
| Shield | módulo WROOM con shield | DIP-28, chip expuesto |
| Alimentación | LDO + caps del DevKit | rail propio, control total |
| Recuperación | USB/BOOT | ISP, chip barato |
| EMFI | hay que quitar el shield | bobina directa sobre el chip |
| Riesgo de brick | alto | bajo |
| Tasa de éxito esperada | desconocida/baja | a caracterizar, pero mucho más simple |

El ATmega328P a 3,3 V/8 MHz es además **compatible de nivel** con el C6 (ambos
3,3 V), lo que elimina level shifters en UART, trigger y reset.

---

## 3. Hardware

### 3.1 Lista de materiales (BOM)

| Cant. | Componente | Valor / nota |
|---:|---|---|
| 1 | ESP32-C6-DevKitC-1 | el del usuario |
| 1 | ATmega328P DIP-28 | o Arduino Pro Mini 3,3 V/8 MHz modificado |
| 1 | zócalo DIP-28 | para reemplazar el ATmega si se daña |
| 1 | cristal 8 MHz + 2×22 pF | UART fiable |
| 1 | 10 kΩ | pull-up de RESET |
| 2 | 100 nF | decoupling VCC/AVCC |
| 1 | 1 µF | bulk del rail del target (el que descarga el crowbar) |
| 1 | 10 Ω 2 W | límite de corriente del crowbar |
| 1 | IRLML6344 (o IRLML0060) | MOSFET crowbar, lógica 3,3 V |
| 1 | 220 Ω | gate del MOSFET |
| 1 | 10 kΩ | pulldown del gate |
| 1 | 100 mA polyfuse | protección si el MOSFET queda en corto |
| 1 | AMS1117-3.3 + 10 µF | LDO del target |
| 4 | LED rojo/amarillo/verde/azul | estado en el C6 |
| 4 | 330 Ω | LEDs del C6 |
| 2 | LED rojo/verde | estado en el target |
| 2 | 330 Ω | LEDs del target |
| 1 | pulsador | start/stop en GPIO19 |
| 1 | protoboard / PCB | montaje fijo |
| — | cables, USB, osciloscopio | puesta en marcha |

Opcional para caracterizar: FaultyCat v3, Glasgow, fuente de banco con límite de
corriente, sonda de corriente, osciloscopio.

### 3.2 Conexionado C6 ↔ target

| C6 | GPIO | Dirección | Target (ATmega328P DIP-28) | Nota |
|---|---:|---|---|---|
| J1-5 | 6 | out | Gate MOSFET vía 220 Ω; 10 kΩ a GND | crowbar |
| J1-6 | 7 | in | PD7 (pin 13) trigger; 10 kΩ a GND | ventana de auth |
| J1-10 | 10 | out | PD0 (pin 2) RXD | UART 9600 8N1 |
| J1-11 | 11 | in | PD1 (pin 3) TXD | UART 9600 8N1 |
| J3-10 | 18 | out | RESET (pin 1); 10 kΩ a 3,3 V | activo bajo |
| J3-9 | 19 | in | pulsador a GND | pull-up interno |
| J1-15 / J3-1 | — | — | GND | estrella |
| J1-1 | — | — | **no conectar** | 3V3 del C6 |

Target:

| ATmega328P pin | Función | Conexión |
|---:|---|---|
| 1 | RESET | 10 kΩ a 3,3 V; C6 GPIO18 |
| 2 | PD0/RXD | C6 GPIO10 |
| 3 | PD1/TXD | C6 GPIO11 |
| 7 | VCC | 3,3 V del LDO a través de 10 Ω; 1 µF + 100 nF a GND |
| 8 | GND | GND estrella |
| 9/10 | XTAL1/XTAL2 | cristal 8 MHz + 22 pF a GND cada uno |
| 11 | PD5 | LED rojo + 330 Ω a GND |
| 12 | PD6 | LED verde + 330 Ω a GND |
| 13 | PD7 | C6 GPIO7 (trigger) + 10 kΩ a GND |
| 20 | AVCC | 3,3 V; 100 nF a GND |
| 21 | AREF | 100 nF a GND |
| 22 | GND | GND estrella |
| 17/18/19 | PB3/MOSI, PB4/MISO, PB5/SCK | header ISP 2×3 para grabar |
| 1/17/18/19 | RESET/MOSI/MISO/SCK | header ISP (con VCC/GND) |

### 3.3 El crowbar

```
Target VCC ──────┬──── drain
                 │      Q1 IRLML6344
                 │      source ── GND
                 │      gate ── 220Ω ── C6 GPIO6
                 │              │
                 │             10kΩ
                 │              │
                 └──────────────┴── GND
```

- `IRLML6344`: MOSFET N de nivel lógico, `Vds` 30 V, `Rds(on)` de decenas de mΩ
  con `Vgs=3,3 V`. Suficiente para el pulso (∼330 mA con 10 Ω).
- `IRLML0060` (el del FaultyCat) también sirve; su `Rds(on)` a 3,3 V es algo mayor.
- **Pulso máximo en firmware: 20 µs.** El rail del target se recupera en decenas de
  µs; no hace falta más.
- **Periodo mínimo entre pulsos: 10 ms.** Protege MOSFET, LDO y resistencia.
- **Resistencia 10 Ω 2 W** en serie con el VCC del target: si el MOSFET queda en
  corto, disipa ∼1,1 W; la polyfuse de 100 mA y la fuente con límite son la
  segunda barrera.
- **1 µF** en el VCC del target: es el depósito que el crowbar descarga rápido.
  El de 10 µF del LDO está **antes** de la 10 Ω, no frena el flanco.
- **Pulldown de 10 kΩ** en el gate: si el C6 está en reset o el GPIO está en
  alta impedancia, el MOSFET está apagado.
- **Gate con 220 Ω**: limita la corriente pico del GPIO (∼15 mA) y amortigua el
  ringing. El lazo gate→source debe ser corto.

### 3.4 Alimentación del target

```
5V (cargador o fuente) ──► AMS1117-3.3 ──► 10 µF ──► 10Ω 2W ──► VCC target
                                                              │
                                                         1µF + 100nF
                                                              │
                                                             GND
```

- El LDO debe tolerar el pulso de corriente del crowbar (∼330 mA durante µs).
- La fuente de 5 V con límite de corriente (o polyfuse) evita daños si el MOSFET
  se queda cerrado.
- **No** alimentar el target desde el pin `5V` o `3V3` del C6: el pulso metería
  ruido en el USB del C6 y podría resetearlo.

### 3.5 LEDs del C6

| LED | GPIO | Significado |
|---|---:|---|
| Rojo | 0 | candado cerrado / idle |
| Amarillo | 1 | atacando (parpadea por intento) |
| Verde | 2 | bypass concedido |
| Azul | 3 | listo / target reseteado |

Los LEDs van de GPIO a LED a 330 Ω a GND (activo alto). El LED RGB onboard
(GPIO8) se deja libre; opcionalmente se puede usar como latido con
`rgbLedWrite(8, r, g, b)`.

---

## 4. Firmware del C6 (atacante)

Proyecto: `faultycat-tools/lab/esp32c6/crowbar_attacker/`.

### 4.1 Máquina de estados

```
IDLE ──(botón/'s')──► CAMPAIGN
                         │
                         ├─ por cada (delay, width):
                         │    1. enviar PIN incorrecto "P0000\n"
                         │    2. esperar trigger HIGH del target
                         │    3. delay_us
                         │    4. pulso crowbar width_us
                         │    5. esperar trigger LOW
                         │    6. leer línea: DENIED / GRANTED / READY / timeout
                         │    7. si GRANTED → SUCCESS
                         │       si timeout/reset → reset target y seguir
                         │
                         └─ fin de barrido → IDLE (sin éxito)

SUCCESS: verde fijo, rojo/apagado, log del par ganador
```

### 4.2 Protocolo con el target

| Dirección | Línea | Significado |
|---|---|---|
| C6 → target | `P0000\n` | intento con PIN incorrecto (4 dígitos) |
| C6 → target | `P1234\n` | PIN correcto (sanity check) |
| target → C6 | `READY\n` | arranque / reset |
| target → C6 | `DENIED\n` | comprobación fallida |
| target → C6 | `GRANTED\n` | bypass logrado (o PIN correcto) |

El target **solo** responde `GRANTED` si su flag `g_ok` quedó en nonzero después
del bucle de comprobación. Un `GRANTED` con `P0000` es la señal de bypass.

### 4.3 Barrido y parámetros

- `window_us`: duración máxima de la ventana de auth del target (por defecto
  10.000 µs; se mide con el osciloscopio en PD7).
- `step_us`: paso del delay (por defecto 2 µs).
- `widths`: anchuras de pulso a probar (por defecto 1, 2, 4, 8, 16 µs).
- Para cada anchura se barre el delay de 0 a `window_us`; el primer `GRANTED`
  gana. El log incluye `n`, `d`, `w`, `r`, `ms`.
- El barrido es determinista y repetible; el par ganador se puede fijar luego
  para la demo de stand (no se barre delante del público).

### 4.4 Comandos de consola (USB UART, 115200)

| Comando | Acción |
|---|---|
| `s` | iniciar campaña |
| `x` | detener campaña |
| `r` | resetear target y esperar `READY` |
| `p <delay_us> <width_us>` | un intento con `P0000` |
| `g <width_us>` | pulso manual **solo con carga dummy**; no usar con target vivo |
| `w <window_us> <step_us>` | configurar barrido |
| `c` | estado/contadores |
| `?` | ayuda |

`g` existe para calibrar el pulso con osciloscopio y una resistencia dummy; el
firmware lo etiqueta como peligroso. Para el target, usar `p` o `s`.

### 4.5 Límites de seguridad en firmware

- `MAX_WIDTH_US = 20`.
- `MIN_PERIOD_MS = 10` entre pulsos.
- El GPIO del crowbar se pone LOW en `setup()` antes de cualquier otra cosa.
- Si el target no responde 10 veces seguidas, la campaña se detiene y marca error
  (rojo/azul) para que el operador revise.
- El task WDT se desactiva o se alimenta; la campaña no debe quedar colgada.

### 4.6 Compilación (verificada)

```bash
cd faultycat-tools/lab/esp32c6/crowbar_attacker
pio run
```

Resultado esperado: `SUCCESS`, imagen `firmware.factory.bin` para
`esp32-c6-devkitc-1`. En la sesión del 2026-11-19 el build de un sketch equivalente
tardó ~410 s la primera vez (descarga/compilación del core) y terminó con
`RAM 4.6%`, `Flash 20.5%`.

---

## 5. Firmware del target (candado)

Proyecto: `faultycat-tools/lab/arduino/glitch_target_lock/`.

### 5.1 Comportamiento

- Arranca con LED rojo (cerrado), `g_ok=0`, y envía `READY`.
- Espera `P` + 4 dígitos + `\n`.
- `checkPin()`:
  1. `g_ok = 1`.
  2. `PD7 = HIGH` (empieza la ventana).
  3. Compara los 4 dígitos; en el **primer** fallo hace `g_ok = 0` y `break`
     (una sola escritura: nada posterior la revierte).
  4. Un **bucle final largo** (`FINAL_ITER`) mantiene la ventana abierta para
     que el crowbar pueda flipar el byte.
  5. `PD7 = LOW`.
  6. Si `g_ok != 0`: LED verde, `GRANTED`; si no: LED rojo, `DENIED`.
- El flag `g_ok` es `volatile uint8_t` en SRAM: un glitch que lo ponga a nonzero
  después del fallo produce el bypass. Es el objetivo del crowbar.
- No escribe flash/EEPROM durante la comprobación; el riesgo de corrupción se
  limita a la ejecución, no a una escritura.

### 5.2 Ventana de auth

`FINAL_ITER` se ajusta para que la ventana total (PD7 alto) sea de ∼5–10 ms a
8 MHz. El valor exacto se mide con el osciloscopio; el C6 tiene `window_us`
configurable. El bucle final es deliberadamente largo para que el barrido del C6
(2 µs de paso) tenga una ventana amplia donde caer **después** de la única
escritura de `g_ok=0`.

### 5.3 Fuses y reloj (ATmega328P)

- Reloj: cristal externo 8 MHz (recomendado para UART fiable) o interno 8 MHz
  calibrado. A 3,3 V, 8 MHz está dentro de la especificación (0–10 MHz a 2,7 V).
- **BOD**: para el glitch profundo, desactivar el BOD (BODLEVEL=111) o dejarlo en
  2,7 V para dips superficiales. La tabla 28-5 del datasheet ATmega328P dice:
  `111` = BOD disabled, `101` = 2,7 V, `100` = 4,3 V. **Verificar siempre** el
  valor leído con `avrdude` antes de escribirlo; no copiar un byte de otra placa.
- Sin bootloader (o con bootloader, da igual): el sketch no usa la flash como
  almacenamiento. Grabar por ISP (Glasgow/Arduino ISP) y guardar el `.hex` para
  recuperar.
- Reset: 10 kΩ a 3,3 V; **sin** condensador grande en RESET (un 100 nF puede
  mantener el reset bajo durante el crowbar). Si hace falta ruido, 10 nF como
  máximo.

### 5.4 Compilación

```bash
arduino-cli compile --fqbn arduino:avr:pro:cpu=8MHzatmega328 \
  faultycat-tools/lab/arduino/glitch_target_lock
```

(El FQBN exacto se confirma con `arduino-cli board details -b arduino:avr:pro`;
el core `arduino:avr` 1.8.8 está instalado.)

---

## 6. Puesta en marcha (tutorial de banco)

### Paso 1 — C6 solo, sin target

1. Flashear `crowbar_attacker` por el puerto **UART** del DevKitC-1.
2. Abrir el monitor a 115200.
3. Verificar: mensaje de arranque, LEDs rojo+azul, `READY`.
4. Pulsar el botón: el amarillo parpadea, la campaña intenta y falla por
   `NO_TRIGGER` (no hay target). Pulsar de nuevo o enviar `x` para parar.
5. **No** conectar todavía el MOSFET al target.

### Paso 2 — Calibrar el pulso con carga dummy

1. Sustituir el target por una resistencia de 10 Ω 2 W entre el drain y GND, y
   alimentar el drain con 3,3 V a través de la 10 Ω (o usar una fuente limitada).
2. Conectar el osciloscopio en el drain (o en el gate).
3. Enviar `g 1`, `g 2`, `g 5`, `g 10`; medir anchura y amplitud.
4. Ajustar el firmware/expectativa: `digitalWrite` + `delayMicroseconds` añaden
   ∼0,5–1 µs de overhead; la anchura real es mayor que la nominal. Anotar la
   correspondencia.

### Paso 3 — Target solo (sin crowbar)

1. Alimentar el ATmega con 3,3 V (sin conectar el drain del MOSFET todavía).
2. Grabar el sketch del candado por ISP.
3. Abrir el UART del target (o el `Serial1` del C6) y probar:
   - `P1234` → `GRANTED`, LED verde.
   - `P0000` → `DENIED`, LED rojo.
4. Verificar el trigger PD7 con el osciloscopio: alto durante la comprobación,
   bajo después. Medir la ventana.
5. Ajustar `FINAL_ITER` si la ventana no está en 5–10 ms.

### Paso 4 — Conectar el crowbar y ver la temporización

1. Con el target apagado, conectar drain al VCC del target (después de la 10 Ω),
   source a GND estrella, gate al C6 GPIO6.
2. Encender; verificar con el multímetro que el drain está a 3,3 V y el gate a
   0 V en reposo.
3. Enviar `p 100 2`; en el osciloscopio, disparar con PD7 (trigger) y mirar el
   pulso en el drain. Medir el retardo real desde PD7↑ hasta el pulso.
4. Ajustar el offset del barrido si hace falta (el `delay_us` nominal no incluye
   el tiempo de polling del C6).

### Paso 5 — Barrido y búsqueda del bypass

1. Configurar `w 12000 2` (ventana 12 ms, paso 2 µs).
2. `s`; observar amarillo, contadores y log.
3. Si aparece `GRANTED` con `P0000`: verde en C6 y target, log del par ganador.
4. Si termina sin éxito: probar anchuras mayores (hasta 20 µs), cambiar
   `FINAL_ITER`, revisar la alimentación y el BOD, o bajar el reloj del target a
   1 MHz para ensanchar la ventana de instrucción. **No** asumir que el primer
   barrido va a funcionar: es caracterización.
5. Repetir el par ganador 10 veces para medir repetibilidad. Si es <50%, la demo
   de stand no puede depender de un solo disparo; usar una campaña corta o un
   target más fácil.

### Paso 6 — Demo de stand

1. Resetear el target (LED rojo).
2. El visitante pulsa el botón.
3. El C6 ejecuta **solo el par ganador** (modo `p d w` o una campaña corta),
   muestra amarillo mientras ataca y verde si el flag se corrompe.
4. Si falla, el C6 lo explica con el LED rojo/contadores y permite reintentar; el
   operador puede lanzar la campaña completa entre visitantes.

---

## 7. Riesgos y mitigaciones

| Riesgo | Síntoma | Mitigación |
|---|---|---|
| El target se resetea en vez de glitchear | `READY` en vez de `DENIED`; trigger se va | Bajar anchura, desactivar BOD, revisar 1 µF/10 Ω |
| El target se cuelga | Sin respuesta; trigger alto | Reset por GPIO18; bajar `DELAY_ITER`; revisar UART |
| Flash del target corrupta | No arranca ni con reset | Regrabar por ISP; guardar `.hex`; no escribir flash en el sketch |
| MOSFET queda en corto | 3,3 V del target a 0; resistencia caliente | 10 Ω 2 W + polyfuse 100 mA + fuente limitada; gate pulldown |
| El C6 se resetea | USB desconecta; LEDs reinician | Rail del target separado; GND estrella; 100 µF en 5 V del C6; lazo de gate corto |
| Falso positivo | `GRANTED` pero LED del target rojo | Comparar UART y LED; repetir; revisar parser |
| UART con basura | Línea rara tras el pulso | Flush antes del intento; leer línea completa; timeout |
| Nivel 5 V en el C6 | Pines del C6 dañados | Target 3,3 V; si es 5 V, level shifter/divisor |
| Strapping pins | El C6 no arranca o entra en download | No usar GPIO4/5/8/9/15 para el pulso/reset |

**Regla de oro:** el crowbar va **solo** al rail del target. Nunca al 3V3 del C6,
nunca al USB, nunca al rail del FaultyCat.

---

## 8. Alternativas (y por qué no son la primera opción)

### 8.1 C6 como víctima + FaultyCat

Arquitectura:

- C6 con firmware de candado: flag `volatile` en IRAM/DRAM, trigger GPIO, UART,
  LEDs; `esp_brownout_disable()`, `esp_task_wdt_deinit()`, interrupciones
  desactivadas durante la comprobación.
- PC + `faultycat-tools` arma el crowbar del FaultyCat con trigger externo del C6
  (GP8 del FaultyCat, `TRIGGER_VREF` a 3,3 V), barre delay/width por USB, lee la
  respuesta del C6 por UART.
- Alimentación del C6: **fuente de 3,3 V separada** en el pin 3V3 (no el LDO del
  DevKit) para que el crowbar no tenga que descargar los capacitores del LDO; el
  USB se usa solo para el puente UART o los logs, con cuidado de no back-feed.
- EMFI: requiere retirar el shield del módulo (USENIX WOOT'24); no es la primera
  opción.
- Crowbar: no requiere shield, pero el C6 tiene BOD, caché y un rail con caps;
  hay que caracterizar. Es un objetivo de investigación, no la demo de stand.

**Ventaja:** el C6 es literalmente la víctima; los LEDs del C6 muestran el candado
roto. **Desventaja:** tasa de éxito desconocida, riesgo de brick, más hardware.

### 8.2 C6 como trigger/UI + crowbar del FaultyCat

- El target es el ATmega; el C6 envía el PIN, genera el trigger al FaultyCat y lee
  la respuesta.
- El PC arma/configura el FaultyCat por USB (o se deja una Raspberry Pi oculta).
- El crowbar del FaultyCat corta el VCC del target por J7; el C6 no necesita
  MOSFET propio.
- **Ventaja:** usa el FaultyCat y su límite de 50 µs; los LEDs del C6 siguen
  siendo la interfaz. **Desventaja:** no es autónomo; el PC/RPi es parte del
  sistema; el trigger del C6 debe respetar `TRIGGER_VREF`.

### 8.3 C6 como UI inalámbrica

- El C6 no es USB host; puede hablar por Wi-Fi/MQTT con un PC/RPi que controla el
  FaultyCat. Los LEDs del C6 son un display remoto.
- **Ventaja:** bonito para el stand. **Desventaja:** más piezas, más latencia, no
  es el C6 el que hace el ataque.

### 8.4 C6 como víctima con un fallo modelado (no recomendado)

Se podría hacer que un GPIO del C6 simule el glitch y mueva los LEDs, pero eso no
es una demo de fault injection real. No usarlo en el stand sin etiquetarlo como
maqueta.

---

## 9. Decisiones pendientes

1. **¿C6 atacante (recomendado) o C6 víctima?** La primera es la que puede estar
   funcionando antes; la segunda es investigación.
2. **Target:** ATmega328P DIP en protoboard (control total) vs Pro Mini 3,3 V
   (cómodo pero con LDO/caps que hay que modificar).
3. **Reloj del target:** 8 MHz (UART fácil) vs 1 MHz (ventana de instrucción más
   ancha, UART a 4800/1200 y bootloader distinto).
4. **¿Entra el FaultyCat en la demo?** Si sí, variante 8.2; si no, crowbar propio.
5. **Tasa de éxito objetivo:** definir cuántos intentos puede esperar el público
   (p. ej. 1 de cada 5 pulsaciones) y si se usa campaña corta o un par fijo.

---

## 10. Evidencia y referencias

- **ESP32-C6-DevKitC-1 v1.2 user guide** — pinout, LEDs, USB, strapping:
  <https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c6/esp32-c6-devkitc-1/user_guide.html>
- **ESP32-C6 datasheet** — USB Serial/JTAG (dispositivo), BOD, strapping:
  <https://www.espressif.com/sites/default/files/documentation/esp32-c6_datasheet_en.pdf>
- **Arduino-ESP32 3.3.11 / PlatformIO espressif32 55.3.311** — build verificado
  del sketch C6 con `esp_brownout_disable()` y `esp_task_wdt_deinit()`.
- **FaultyCat HW v2.x** — `docs/HARDWARE_V2.md`, `drivers/crowbar_mosfet/`,
  `Hardware/FaultyCat.kicad_sch` (Q7/Q8, J7, GP16/GP17).
- **ATmega328P datasheet** — tabla 28-5 (BODLEVEL), curvas de velocidad vs VCC.
- **USENIX WOOT'24, "Breaking Espressif's ESP32 V3"** — EMFI sobre ESP32, retirada
  del shield: <https://www.usenix.org/system/files/woot24-delvaux.pdf>
- **Espressif AR2023-007** — bypass de Secure Boot/Flash Encryption en C3/C6 con
  CPA+FI (contexto de la variante C6-víctima, no de esta demo):
  <https://documentation.espressif.com/AR2023-007%20Security%20Advisory%20Concerning%20Bypassing%20Secure%20Boot%20and%20Flash%20Encryption%20using%20CPA%20and%20FI%20attack%20on%20ESP32-C3%20and%20ESP32-C6%20EN.html>
- **Estado del laboratorio:** `HANDOFF.md` (campaña de lock bits, hardware
  desconectado al 2026-11-19).

---

## 11. Qué falta para considerarlo "demo terminada"

- [ ] Montar el target y verificar `P1234`/`P0000` sin glitch.
- [ ] Medir la ventana PD7 y el pulso del crowbar con osciloscopio.
- [ ] Encontrar un par `(delay, width)` que produzca `GRANTED` con `P0000`.
- [ ] Medir repetibilidad (mínimo 10 intentos) y elegir el modo de stand.
- [ ] Montar el conjunto en una caja con los LEDs visibles y el botón accesible.
- [ ] Escribir la guía de operador (reset, reflash, qué hacer si el target no
      responde) y la de recuperación (ISP, `.hex`, fuses).
- [ ] Grabar un video/GIF del LED rojo → amarillo → verde para el tutorial.
