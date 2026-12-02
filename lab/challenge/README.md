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
