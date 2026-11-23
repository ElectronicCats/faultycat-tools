// ATmega328P "digital lock" target — demo "rómpelo"
// -----------------------------------------------------------------------------
// Arduino Uno (ATmega328P, 5 V, 16 MHz). Wrong PIN -> DENIED; right -> GRANTED.
//
// The auth check keeps a volatile flag in SRAM and a long loop: a crowbar
// glitch on VCC during the loop can flip g_ok from 0 to nonzero, turning a
// wrong PIN into GRANTED. That is the fault this demo exploits.
//
// Wiring to FaultyCat v3 (derived from board_v2.h / uart.c / KiCad netlist),
// with the FaultyCat VREF switch (SW7) at 5 V:
//   D7  (pin 13, PD7) -> FaultyCat J9 (TRIGGER_IN, GP8)
//   D0  (pin 2, RXD)  <- FaultyCat J3-2 (CH0/GP0, TX)
//   D1  (pin 3, TXD)  -> FaultyCat J3-3 (CH1/GP1, RX)
//   RESET (pin 1)     <- FaultyCat J3-4 (CH2/GP2)
//   J7 (GLITCHER, HP) -> Uno 5V, GND common
//   D5 (pin 11) red LED, D6 (pin 12) green LED, 330R each to GND
//
// BOD: for a deeper glitch set BODLEVEL=111 (disabled) or 101 (2.7 V) using
// avrdude; verify the fuse bytes you read before writing anything.

#include <Arduino.h>

static const uint8_t PIN_TRIG      = 7;  // PD7
static const uint8_t PIN_LED_RED   = 5;  // PD5
static const uint8_t PIN_LED_GREEN = 6;  // PD6

static const char SECRET[] = "1234";

// Tune this so PD7 stays high for ~5-10 ms at 8 MHz. Measure it with a scope.
static const uint16_t FINAL_ITER = 4000;

// The glitch target: a wrong PIN clears it once; the long final delay gives
// the crowbar a wide window to flip this byte from 0 to nonzero.
static volatile uint8_t g_ok = 0;

static void checkPin(const char *pin) {
  g_ok = 1;
  digitalWrite(PIN_LED_RED, HIGH);
  digitalWrite(PIN_LED_GREEN, LOW);
  digitalWrite(PIN_TRIG, HIGH);

  for (uint8_t i = 0; i < 4; i++) {
    if (pin[i] != SECRET[i]) {
      g_ok = 0;
      break;  // one write only; no later write can undo a glitch
    }
  }

  // Long final window: the C6 sweeps its delay across this loop.
  for (volatile uint16_t j = 0; j < FINAL_ITER; j++) {
    __asm__ __volatile__("nop");
  }

  digitalWrite(PIN_TRIG, LOW);

  if (g_ok) {
    digitalWrite(PIN_LED_GREEN, HIGH);
    digitalWrite(PIN_LED_RED, LOW);
    Serial.println("GRANTED");
  } else {
    digitalWrite(PIN_LED_RED, HIGH);
    digitalWrite(PIN_LED_GREEN, LOW);
    Serial.println("DENIED");
  }
}

void setup() {
  pinMode(PIN_TRIG, OUTPUT);
  digitalWrite(PIN_TRIG, LOW);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_LED_GREEN, OUTPUT);
  digitalWrite(PIN_LED_RED, HIGH);
  digitalWrite(PIN_LED_GREEN, LOW);

  Serial.begin(9600);
  delay(100);
  Serial.println("READY");
}

void loop() {
  static char line[16];
  static uint8_t len = 0;

  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (len >= 5 && line[0] == 'P') {
        line[len] = 0;
        checkPin(line + 1);
      }
      len = 0;
    } else if (len < sizeof(line) - 1) {
      line[len++] = c;
    } else {
      len = 0;  // overflow: drop the line
    }
  }
}
