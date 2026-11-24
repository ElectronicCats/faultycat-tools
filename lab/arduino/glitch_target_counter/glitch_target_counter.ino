// ATmega328P "counter skip" target — demo de corrupción de conteo
// -----------------------------------------------------------------------------
// Arduino Uno (ATmega328P, 5 V, 16 MHz). El target ejecuta un bucle de
// RUN_ITERS iteraciones incrementando dos contadores independientes en SRAM.
// Un glitch de VCC durante el bucle puede:
//   - saltarse un INC (a != b), o
//   - corromper el contador de iteraciones (a/b != RUN_ITERS), o
//   - hacer que el CPU salte instrucciones (el conteo final no cuadra).
// El target imprime el resultado y el host compara con el valor esperado.
//
// Ventaja frente al bypass de contraseña: el trigger está alto durante todo
// el bucle (~100 ms), no durante una sola instrucción. Cualquier pulso dentro
// de esa ventana puede corromper el conteo; no hace falta alinear el delay
// con un `if` concreto.
//
// Wiring (FaultyCat v3, SW7=3.3 V, J10=5 V):
//   D7  (pin 13, PD7) -> FaultyCat J9 (TRIGGER_IN, GP8)
//   D2  (pin 4)       <- FaultyCat J3-2 (CH0/GP0, TX)  [SoftwareSerial RX]
//   D3  (pin 5)       -> FaultyCat J3-3 (CH1/GP1, RX)  [SoftwareSerial TX]
//   J7 (un solo pin)  -> Uno 5V (cátodo del MBR120)
//   D5 rojo, D6 verde, 330R a GND
//
// Comandos por SoftwareSerial:
//   C  -> ejecutar una ronda de conteo
//   ?  -> ayuda
//
// Respuesta:
//   READY                      al arrancar
//   COUNT <a> <b> <esperado>   al terminar (a==b==esperado = sano)
//
// BOD: si el ATmega resetea en cada intento, el BOD está cortando antes de
// que el SRAM se corrompa. Revisa el fusible extendido (0xFD en un Uno de
// fábrica, BOD 1.8 V) antes de tocar nada; no lo cambies a ciegas.

#include <Arduino.h>
#include <SoftwareSerial.h>

static const uint8_t PIN_TRIG      = 7;  // PD7
static const uint8_t PIN_FW_RX     = 2;  // FaultyCat TX -> D2
static const uint8_t PIN_FW_TX     = 3;  // FaultyCat RX <- D3
static const uint8_t PIN_LED_RED   = 5;  // PD5
static const uint8_t PIN_LED_GREEN = 6;  // PD6

SoftwareSerial fwSerial(PIN_FW_RX, PIN_FW_TX);

// Iteraciones por ronda. Con el bucle a ~20 ciclos/iteración son ~125 ms
// a 16 MHz: una ventana enorme para el crowbar. Ajusta si hace falta.
static const uint32_t RUN_ITERS = 100000;

// Dos contadores independientes, en SRAM (volatile). Un glitch que se salte
// un incremento o voltee un bit hace que a != b o que no cuadren con N.
static volatile uint32_t g_a;
static volatile uint32_t g_b;

static void report() {
    const bool ok = (g_a == g_b) && (g_a == RUN_ITERS);
    digitalWrite(PIN_LED_GREEN, ok ? HIGH : LOW);
    digitalWrite(PIN_LED_RED, ok ? LOW : HIGH);
    fwSerial.print("COUNT ");
    fwSerial.print(g_a);
    fwSerial.print(' ');
    fwSerial.print(g_b);
    fwSerial.print(' ');
    fwSerial.println(RUN_ITERS);
}

static void run_count() {
    g_a = 0;
    g_b = 0;
    digitalWrite(PIN_LED_RED, HIGH);
    digitalWrite(PIN_LED_GREEN, LOW);

    // D7 alto durante todo el bucle: es la ventana de trigger del FaultyCat.
    digitalWrite(PIN_TRIG, HIGH);

    // Sin interrupciones: el conteo es determinista y el glitch no compite
    // con el tick de millis() ni con SoftwareSerial.
    const uint8_t old_sreg = SREG;
    cli();
    for (volatile uint32_t i = 0; i < RUN_ITERS; i++) {
        g_a++;
        g_b++;
    }
    SREG = old_sreg;

    digitalWrite(PIN_TRIG, LOW);
    report();
}

void setup() {
    pinMode(PIN_TRIG, OUTPUT);
    digitalWrite(PIN_TRIG, LOW);
    pinMode(PIN_LED_RED, OUTPUT);
    pinMode(PIN_LED_GREEN, OUTPUT);
    digitalWrite(PIN_LED_RED, HIGH);
    digitalWrite(PIN_LED_GREEN, LOW);

    fwSerial.begin(9600);
    delay(100);
    fwSerial.println("READY");
}

void loop() {
    static char line[16];
    static uint8_t len = 0;

    while (fwSerial.available()) {
        const char c = (char)fwSerial.read();
        if (c == '\n' || c == '\r') {
            if (len >= 1) {
                if (line[0] == 'C' || line[0] == 'c') {
                    run_count();
                } else if (line[0] == '?') {
                    fwSerial.println("CMD C=count ?=help");
                }
            }
            len = 0;
        } else if (len < sizeof(line) - 1) {
            line[len++] = c;
        } else {
            len = 0;  // línea demasiado larga: descartar
        }
    }
}
