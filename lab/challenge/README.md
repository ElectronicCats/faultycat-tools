# Protocol Sniffer CTF — UART + SPI

Reto de sniffing de protocolo con dos banderas. El target reemite el
mensaje **sin** la palabra clave; el jugador debe descubrirla en el
tráfico y mandarla dos veces para obtener la flag.

## Canales

| Canal | Transporte | Palabra clave | Flag |
|---|---|---|---|
| UART | USB del Uno, 115200 8N1 | `EC` | `FLAG{UART_EC_2F7A}` |
| SPI | FaultyCat serprog, CH0–CH3 | `BUGCON` | `FLAG{SPI_BUGCON_9C4D}` |

Lógica:

- `Hola <clave>` → `Hola` (la clave se filtra).
- `Hola` → `Error`.
- `<clave> <clave>` → flag.
- Cualquier otra cosa con una clave y texto → el texto sin la clave.

## Cableado

### UART

Solo el **USB del Uno** al PC. El firmware usa `Serial` a 115200.

### SPI

El FaultyCat hace de maestro SPI por **serprog** (bit-bang). Por defecto
usa los canales del scanner:

| FaultyCat | Arduino Uno |
|---|---|
| CH0 (CS) | D10 (SS) |
| CH1 (MOSI) | D11 (MOSI) |
| CH2 (MISO) | D12 (MISO) |
| CH3 (SCK) | D13 (SCK) |
| GND | GND |

- `J10` = **5 V** (lado target del level shifter).
- `SW7` = **3,3 V**.
- **No** hace falta el crowbar: quita el cable de **J7/XTAL1**.
- El SPI es modo 0, MSB first. La trama es de 32 B:
  - escritura: `[0xAA, len, mensaje..., 0...]`
  - respuesta: `[0x55, len, mensaje..., 0...]`

## Subir el firmware

```bash
cd ~/Documents/faultycat/faultycat-tools
arduino-cli board list
arduino-cli upload -p /dev/ttyACM0 --fqbn arduino:avr:uno \
  lab/arduino/protocol_challenge
```

Si el upload no sincroniza, quita el cable de J7 de XTAL1 (el reto no
usa el crowbar) y vuelve a intentarlo.

## Arrancar la interfaz

```bash
cd ~/Documents/faultycat/faultycat-tools
.venv/bin/python lab/challenge/app.py
```

Abre <http://127.0.0.1:5000>.

- **UART**: escribe un mensaje y pulsa Enviar.
- **SPI**: igual, pero el backend habla serprog con el FaultyCat.
- **Sniff demo**: manda `Hola EC` / `Hola BUGCON` y muestra el **TX real**
  en hex + ASCII. Ahí aparece la palabra clave; la respuesta solo devuelve
  `Hola`.
- Cuando descubras la clave, mándala **dos veces** (`EC EC` /
  `BUGCON BUGCON`) para capturar la flag.

## Detalles internos

- `lab/challenge/serprog_spi.py`: cliente del protocolo serprog
  (`S_CMD_O_SPIOP`, 0x13) sobre el CDC del scanner.
- `lab/challenge/app.py`: Flask; UART por el USB del Uno, SPI por serprog.
- `lab/challenge/templates/index.html`: interfaz.
- `lab/arduino/protocol_challenge/protocol_challenge.ino`: target UART +
  SPI slave.

El modo serprog ocupa el CDC del scanner; la UART va por el USB del Uno,
así que no compiten. Al cerrar la app se cierra el puerto del scanner y el
firmware sale de serprog (DTR drop).

---

# Variante de dos Arduinos + LA pasivo (la del canvas)

```text
HTML/Flask (5001) ──USB──► Arduino MASTER ──UART/SPI──► Arduino TARGET
      │
      └──USB──► FaultyCat scanner (LA pasivo) ──taps──► líneas UART/SPI
```

## Firmware

- Target: `lab/arduino/protocol_challenge_2board/protocol_challenge_2board.ino`
  - UART en **D2/D3** (SoftwareSerial, 9600) hacia el maestro.
  - SPI slave en **D10–D13** (modo 0).
  - USB solo imprime `TARGET READY`.
- Maestro: `lab/arduino/protocol_master/protocol_master.ino`
  - USB 115200: comandos `U <msg>` / `S <msg>` desde la web.
  - UART en **D2/D3** (9600) hacia el target.
  - SPI maestro en **D10–D13** (modo 0, 100 kHz).

Subida:

```bash
arduino-cli upload -p <target_port> --fqbn arduino:avr:uno \
  lab/arduino/protocol_challenge_2board
arduino-cli upload -p <master_port> --fqbn arduino:avr:uno \
  lab/arduino/protocol_master
```

Si el target no sincroniza, quita el cable de **J7/XTAL1**: este reto no
usa el crowbar.

## Cableado

UART (cruzar TX/RX):

| Maestro | Target |
|---|---|
| D3 (TX) | D2 (RX) |
| D2 (RX) | D3 (TX) |
| GND | GND |

SPI:

| Maestro | Target |
|---|---|
| D10 (SS) | D10 (SS) |
| D11 (MOSI) | D11 (MOSI) |
| D12 (MISO) | D12 (MISO) |
| D13 (SCK) | D13 (SCK) |
| GND | GND |

LA pasivo del FaultyCat (J10 = 5 V, SW7 = 3,3 V):

| Canal LA | Señal |
|---|---|
| CH0 | UART TX del maestro (D3) → trigger UART |
| CH1 | UART TX del target (D3) |
| CH2 | SPI CS (D10) → trigger SPI |
| CH3 | SPI SCK (D13) |
| CH4 | SPI MOSI (D11) |
| CH5 | SPI MISO (D12) |
| GND | GND común |

## Arrancar

```bash
.venv/bin/python lab/challenge/app_la.py
```

Abre <http://127.0.0.1:5001>. La app descubre el maestro por el banner
`MASTER READY` y usa el scanner del FaultyCat para el LA.

- `Sniff demo` manda `Hola EC` / `Hola BUGCON`; el canvas muestra UART
  TX/RX o SPI CS/SCK/MOSI/MISO y el decodificador enseña la palabra clave
  en el TX.
- Envía `EC EC` / `BUGCON BUGCON` y captura las flags.

## Decodificador

`lab/challenge/la_decode.py`:

- UART 9600 8N1 sobre CH0/CH1 (muestreo a 1 µs).
- SPI modo 0 sobre CH2–CH5; la trama de 32 B de escritura y 32 B de
  lectura se separan en `write_text` / `read_text`.
- `waveform()` devuelve las transiciones por canal para el canvas.

Validado con tramas sintéticas: UART `Hola EC`/`Hola` y SPI
`[0xAA,...]`/`[0x55,...]`.
