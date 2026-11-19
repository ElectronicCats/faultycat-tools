// ESP32-C6 *victim* — digital lock for the FaultyCat crowbar demo
// -----------------------------------------------------------------------------
// The C6 is the target. It checks a 4-digit PIN, raises PD? no: GPIO6 as a
// trigger, and keeps a volatile flag in SRAM during a long IRAM window.
// The FaultyCat sees that trigger, waits `delay_us`, then shorts the C6
// module's VCC through its crowbar MOSFET. If the dip corrupts g_ok from
// 0 to nonzero, the wrong PIN returns GRANTED and the green LED lights.
//
// Wiring / safety / characterization:
//   docs/demo-romperlo/ESP32-C6-VICTIM-FAULTYCAT.md
//
// Notes:
//  * BOD is disabled at boot (private ESP-IDF API) — a brownout would reset
//    the chip instead of giving us a usable fault.
//  * The task WDT is deinitialized so the long IRAM window cannot trip it.
//  * auth_check() is IRAM_ATTR + noinline and touches only DRAM/ registers:
//    no flash access while the rail is being glitched.

#include <Arduino.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_private/brownout.h>
#include "soc/gpio_struct.h"

static constexpr uint8_t PIN_LED_RED    = 0;
static constexpr uint8_t PIN_LED_YELLOW = 1;
static constexpr uint8_t PIN_LED_GREEN  = 2;
static constexpr uint8_t PIN_LED_BLUE   = 3;
static constexpr uint8_t PIN_TRIG       = 6;  // -> FaultyCat J9 (TRIGGER_IN)

// ~120000 * ~10 cycles @ 160 MHz ≈ 7.5 ms window. Measure with a scope.
static constexpr uint32_t FINAL_ITER = 120000;

// Kept in DRAM, not in flash/rodata: the IRAM window must not touch flash.
static volatile uint8_t g_ok = 0;
static volatile char    g_secret[4] = {'1', '2', '3', '4'};

// Direct register writes — safe from inside an IRAM function.
static inline void trig_high() { GPIO.out_w1ts.val = (1u << PIN_TRIG); }
static inline void trig_low()  { GPIO.out_w1tc.val = (1u << PIN_TRIG); }

IRAM_ATTR __attribute__((noinline)) static uint8_t auth_check(const char *pin) {
  g_ok = 1;
  portDISABLE_INTERRUPTS();
  trig_high();

  for (uint8_t i = 0; i < 4; i++) {
    if (pin[i] != g_secret[i]) {
      g_ok = 0;   // one write only; a later glitch can flip it back
      break;
    }
  }

  // Long, flash-free window. The FaultyCat sweeps its pulse across this.
  for (volatile uint32_t j = 0; j < FINAL_ITER; j++) {
    __asm__ __volatile__("nop");
  }

  trig_low();
  portENABLE_INTERRUPTS();
  return g_ok;
}

void setup() {
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_LED_YELLOW, OUTPUT);
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_LED_BLUE, OUTPUT);
  pinMode(PIN_TRIG, OUTPUT);

  digitalWrite(PIN_TRIG, LOW);
  digitalWrite(PIN_LED_RED, HIGH);
  digitalWrite(PIN_LED_YELLOW, LOW);
  digitalWrite(PIN_LED_GREEN, LOW);
  digitalWrite(PIN_LED_BLUE, HIGH);

  esp_brownout_disable();
  esp_task_wdt_deinit();

  Serial.begin(115200);
  delay(200);
  Serial.printf("BOOT reset=%d\n", (int)esp_reset_reason());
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
        digitalWrite(PIN_LED_YELLOW, HIGH);
        uint8_t grant = auth_check(line + 1);
        digitalWrite(PIN_LED_YELLOW, LOW);

        if (grant) {
          digitalWrite(PIN_LED_GREEN, HIGH);
          digitalWrite(PIN_LED_RED, LOW);
          Serial.println("GRANTED");
        } else {
          digitalWrite(PIN_LED_RED, HIGH);
          digitalWrite(PIN_LED_GREEN, LOW);
          Serial.println("DENIED");
        }
      }
      len = 0;
    } else if (len < sizeof(line) - 1) {
      line[len++] = c;
    } else {
      len = 0;
    }
  }

  delay(1);
}
