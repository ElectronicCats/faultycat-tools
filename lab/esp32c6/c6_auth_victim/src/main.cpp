// ESP32-C6 *victim* — the glitch target is the comparison itself.
// -----------------------------------------------------------------------------
// No counters, no long checks. The auth decision is a single comparison:
//
//     if (pin_int == PIN_SECRET) ok = 1; else ok = 0;
//
// A configurable NOP sled sits BETWEEN the trigger and the comparison so the
// branch can be reached with the FaultyCat's 1 us delay resolution. It is a
// timing aid, not a counter being checked. Set it with `S<n>` over serial.
//
// The FaultyCat ADC (GP29, 8 KB ring) profiles the current draw so we can see
// when the comparison happens and aim the crowbar at it.
//
// State on the onboard RGB LED (WS2812, GPIO8):
//   blue=ready, yellow=comparing, red=denied, green=bypass.

#include <Arduino.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_private/brownout.h>
#include <Preferences.h>
#include "soc/gpio_struct.h"

static constexpr uint8_t PIN_TRIG = 6;   // -> FaultyCat J9
static constexpr uint8_t PIN_RGB  = 8;   // onboard WS2812

static const uint32_t PIN_SECRET = 1234;   // pin_int == PIN_SECRET
static volatile uint16_t g_sled = 0;       // NOPs between trigger and compare
static volatile char g_secret[4] = {'1', '2', '3', '4'};
static volatile uint8_t g_granted_latch = 0;
static Preferences prefs;

static inline void trig_high() { GPIO.out_w1ts.val = (1u << PIN_TRIG); }
static inline void trig_low()  { GPIO.out_w1tc.val = (1u << PIN_TRIG); }

static inline void rgb(uint8_t r, uint8_t g, uint8_t b) { rgbLedWrite(PIN_RGB, r, g, b); }
static inline void rgbReady()    { rgb(0, 0, 48); }
static inline void rgbChecking() { rgb(48, 34, 0); }
static inline void rgbLocked()   { rgb(48, 0, 0); }
static inline void rgbGranted()  { rgb(0, 48, 0); }

IRAM_ATTR __attribute__((noinline)) static uint8_t auth_check(const char *pin) {
  // Convert the 4 ASCII digits to an integer, exactly like a real PIN pad.
  uint32_t pin_int = 0;
  for (uint8_t i = 0; i < 4; i++) pin_int = pin_int * 10u + (uint32_t)(pin[i] - '0');

  portDISABLE_INTERRUPTS();
  trig_high();

  // Timing sled: puts the comparison a known number of cycles after the trigger.
  for (volatile uint16_t n = 0; n < g_sled; n++) {
    __asm__ __volatile__("nop");
  }

  // ---- THE ONLY GLITCH TARGET ---------------------------------------------
  uint8_t ok;
  if (pin_int == PIN_SECRET) ok = 1;
  else                      ok = 0;
  // -------------------------------------------------------------------------

  trig_low();
  portENABLE_INTERRUPTS();
  return ok;
}

void setup() {
  pinMode(PIN_TRIG, OUTPUT);
  digitalWrite(PIN_TRIG, LOW);
  esp_brownout_disable();
  esp_task_wdt_deinit();
  setCpuFrequencyMhz(80);
  Serial.begin(115200);
  delay(200);
  prefs.begin("c6lock", false);
  g_granted_latch = prefs.getUChar("bypass", 0);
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
      if (len >= 2 && line[0] == 'S') {
        line[len] = 0;
        g_sled = (uint16_t)strtoul(line + 1, nullptr, 10);
        Serial.printf("SLED=%u\n", (unsigned)g_sled);
      } else if (len >= 5 && line[0] == 'P') {
        line[len] = 0;
        rgbChecking();
        uint8_t grant = auth_check(line + 1);
        g_granted_latch = grant;
        prefs.putUChar("bypass", grant);
        if (grant) { rgbGranted(); Serial.println("GRANTED"); }
        else       { rgbLocked();  Serial.println("DENIED"); }
      }
      len = 0;
    } else if (len < sizeof(line) - 1) {
      line[len++] = c;
    } else {
      len = 0;
    }
  }

  static uint32_t last_announce = 0;
  if (g_granted_latch && millis() - last_announce > 200) {
    last_announce = millis();
    Serial.println("GRANTED");
  }
  delay(1);
}
