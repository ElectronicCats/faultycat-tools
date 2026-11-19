// ATmega328P "digital lock" target — demo "rómpelo"
// -----------------------------------------------------------------------------
// 3.3 V, 8 MHz. Wrong PIN -> DENIED; correct PIN -> GRANTED.
//
// The auth check deliberately keeps a volatile flag in SRAM and a long loop:
// a crowbar glitch on VCC during the loop can flip g_ok from 0 to nonzero,
// turning a wrong PIN into GRANTED. That is the fault this demo exploits.
//
// Wiring (see docs/demo-romperlo/ESP32-C6-DEMO.md):
//   PD7 (pin 13) -> C6 GPIO7   trigger, high during the check
//   PD0 (pin 2)  <- C6 GPIO10  UART RX
//   PD1 (pin 3)  -> C6 GPIO11  UART TX
//   PD5 (pin 11) -> red LED + 330R -> GND
//   PD6 (pin 12) -> green LED + 330R -> GND
//   RESET (pin 1) <- C6 GPIO18, 10k pull-up to 3.3 V
//
// Fuses: external 8 MHz crystal (or internal 8 MHz), BOD disabled for the
// deepest glitch (ATmega328P datasheet Table 28-5: BODLEVEL 111 = disabled).
// Verify the fuse bytes with avrdude before writing; see the doc.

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
