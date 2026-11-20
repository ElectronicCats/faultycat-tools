// ESP32-C6 *victim* — digital lock for the FaultyCat crowbar demo
// -----------------------------------------------------------------------------
// The C6 is the target. It checks a 4-digit PIN, raises GPIO6 as a trigger,
// and keeps a volatile flag in SRAM during a long IRAM window. The FaultyCat
// sees that trigger, waits `delay_us`, then shorts the C6 module VCC with its
// crowbar. If the dip corrupts g_ok from 0 to nonzero, a WRONG PIN returns
// GRANTED and the onboard RGB LED turns green.
//
// State is shown on the onboard WS2812 RGB LED (GPIO8):
//   blue  = boot / ready
//   yellow= checking (window open)
//   red   = locked / denied
//   green = BYPASS granted
//
// The RGB LED is a board peripheral powered from VCC_3V3, so it keeps its
// last colour even while the module rail (ESP_3V3) is being glitched.
//
// Wiring / safety / characterization:
//   docs/demo-romperlo/ESP32-C6-VICTIM-FAULTYCAT.md

#include <Arduino.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_private/brownout.h>
#include "soc/gpio_struct.h"

static constexpr uint8_t PIN_TRIG  = 6;   // -> FaultyCat J9 (TRIGGER_IN)
static constexpr uint8_t PIN_RGB   = 8;   // onboard WS2812 (strapping pin, fine after boot)

// ~120000 * ~10 cycles @ 160 MHz ≈ 7.5 ms window. Measure with a scope.
static constexpr uint32_t FINAL_ITER = 120000;

// Kept in DRAM, not flash/rodata: the IRAM window must not touch flash.
static volatile uint8_t g_ok = 0;
static volatile char    g_secret[4] = {'1', '2', '3', '4'};

// Direct register writes — safe from inside an IRAM function.
static inline void trig_high() { GPIO.out_w1ts.val = (1u << PIN_TRIG); }
static inline void trig_low()  { GPIO.out_w1tc.val = (1u << PIN_TRIG); }

// Modest brightness: the WS2812 is very bright at full scale.
static inline void rgb(uint8_t r, uint8_t g, uint8_t b) {
  rgbLedWrite(PIN_RGB, r, g, b);
}
static inline void rgbReady()    { rgb(0, 0, 48); }
static inline void rgbChecking() { rgb(48, 34, 0); }
static inline void rgbLocked()   { rgb(48, 0, 0); }
static inline void rgbGranted()  { rgb(0, 48, 0); }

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
  pinMode(PIN_TRIG, OUTPUT);
  digitalWrite(PIN_TRIG, LOW);

  esp_brownout_disable();
  esp_task_wdt_deinit();

  Serial.begin(115200);
  delay(200);
  rgbReady();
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
        rgbChecking();
        delay(80);   // make the yellow "checking" state visible to the public
        uint8_t grant = auth_check(line + 1);

        if (grant) {
          rgbGranted();
          Serial.println("GRANTED");
        } else {
          rgbLocked();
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
