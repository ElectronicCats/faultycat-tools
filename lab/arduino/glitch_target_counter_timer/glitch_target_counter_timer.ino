// ATmega328P "counter + timer trigger" target — clock-glitch phase sweep
// -----------------------------------------------------------------------------
// El contador es el mismo del target anterior, pero el trigger ya no lo pone
// el software en D7: lo genera el Timer1 en D9 (PB1/OC1A) con resolución de
// 1 ciclo de CPU (62,5 ns a 16 MHz). Así el FaultyCat puede disparar el
// crowbar de XTAL1 en fases distintas del reloj, cosa imposible con el delay
// en µs del FaultyCat (1 µs = 16 ciclos exactos).
//
// Comandos por SoftwareSerial (D2/D3, 9600):
//   C          -> ronda con phase=1
//   T<phase>   -> ronda con Timer1 OCR1A=phase (0..65535 ciclos)
//   ?          -> ayuda
//
// Respuesta: COUNT <a> <b> <esperado>
//
// Wiring:
//   D9  (PB1/OC1A) -> FaultyCat J9 TRIGGER_IN
//   D2  <- FaultyCat TX
//   D3  -> FaultyCat RX
//   J7  -> XTAL1 (pin 9 del ATmega), GND -> GND
//
// El timer arranca justo antes del bucle; el primer flanco de subida de D9
// ocurre phase+1 ciclos después. El FaultyCat dispara en ese flanco.

#include <Arduino.h>
#include <SoftwareSerial.h>

static const uint8_t PIN_TRIG      = 9;   // PB1 / OC1A
static const uint8_t PIN_FW_RX     = 2;
static const uint8_t PIN_FW_TX     = 3;
static const uint8_t PIN_LED_RED   = 5;
static const uint8_t PIN_LED_GREEN = 6;

SoftwareSerial fwSerial(PIN_FW_RX, PIN_FW_TX);

static const uint32_t RUN_ITERS = 100000;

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

static void run_count(uint16_t phase) {
    g_a = 0;
    g_b = 0;
    digitalWrite(PIN_LED_RED, HIGH);
    digitalWrite(PIN_LED_GREEN, LOW);

    // D9 como salida GPIO baja antes de conectar el OC1A del timer.
    pinMode(PIN_TRIG, OUTPUT);
    digitalWrite(PIN_TRIG, LOW);

    // Timer1: CTC con OCR1A como TOP, sin prescaler, OC1A toggle.
    // El primer compare match (y por tanto el primer flanco de subida de D9)
    // ocurre phase+1 ciclos después de arrancar el timer.
    TCCR1A = 0;
    TCCR1B = 0;
    TCNT1  = 0;
    OCR1A  = phase;
    TCCR1A = (1 << COM1A0);              // toggle OC1A on compare match
    TCCR1B = (1 << WGM12) | (1 << CS10); // CTC, clk/1

    // Bucle sin interrupciones; el timer sigue en hardware.
    const uint8_t old_sreg = SREG;
    cli();
    for (volatile uint32_t i = 0; i < RUN_ITERS; i++) {
        g_a++;
        g_b++;
    }
    SREG = old_sreg;

    // Parar el timer y devolver D9 a GPIO bajo.
    TCCR1A = 0;
    TCCR1B = 0;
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
                    run_count(1);
                } else if (line[0] == 'T' || line[0] == 't') {
                    line[len] = 0;
                    const unsigned long phase = strtoul(line + 1, NULL, 10);
                    run_count((uint16_t)phase);
                } else if (line[0] == '?') {
                    fwSerial.println("CMD C | T<phase> | ?");
                }
            }
            len = 0;
        } else if (len < sizeof(line) - 1) {
            line[len++] = c;
        } else {
            len = 0;
        }
    }
}
