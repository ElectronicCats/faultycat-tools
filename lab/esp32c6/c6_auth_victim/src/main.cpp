// ESP32-C6 *victim* — digital lock for the FaultyCat crowbar demo
// -----------------------------------------------------------------------------
// Glitch target follows the proven notebook pattern (04-attack-loop.ipynb,
// glitch_target.ino): a WRONG PIN runs a long counter in IRAM and the lock
// fails open if the count is corrupted.
//
//   correct PIN -> GRANTED immediately
//   wrong PIN   -> count 0..N in IRAM; if count != N -> GRANTED (bypass)
//
// A crowbar pulse landing anywhere in the loop can corrupt `cnt` (kept in
// DRAM with `volatile`), so there are N stores to hit instead of one bit.
//
// State on the onboard RGB LED (WS2812, GPIO8):
//   blue=ready, yellow=checking, red=denied, green=bypass.
//
// Wiring / safety: docs/demo-romperlo/ESP32-C6-VICTIM-FAULTYCAT.md

#include <Arduino.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_private/brownout.h>
#include <Preferences.h>
#include "soc/gpio_struct.h"

static constexpr uint8_t PIN_TRIG = 6;   // -> FaultyCat J9
static constexpr uint8_t PIN_RGB  = 8;   // onboard WS2812

// 300*300 = 90000 stores to DRAM. At 80 MHz this is a few ms; measure with
// the scope and adjust so the trigger window matches the sweep range.
static constexpr uint16_t COUNT_I = 300;
static constexpr uint16_t COUNT_J = 300;
static constexpr uint32_t EXPECTED = (uint32_t)COUNT_I * COUNT_J;

static volatile char g_secret[4] = {'1', '2', '3', '4'};
static volatile uint8_t g_granted_latch = 0;   // repeat GRANTED until next command
static Preferences prefs;                     // survives a brownout POWERON reset

static inline void trig_high() { GPIO.out_w1ts.val = (1u << PIN_TRIG); }
static inline void trig_low()  { GPIO.out_w1tc.val = (1u << PIN_TRIG); }

static inline void rgb(uint8_t r, uint8_t g, uint8_t b) { rgbLedWrite(PIN_RGB, r, g, b); }
static inline void rgbReady()    { rgb(0, 0, 48); }
static inline void rgbChecking() { rgb(48, 34, 0); }
static inline void rgbLocked()   { rgb(48, 0, 0); }
static inline void rgbGranted()  { rgb(0, 48, 0); }

IRAM_ATTR __attribute__((noinline)) static uint8_t auth_check(const char *pin) {
  bool pin_ok = true;
  for (uint8_t i = 0; i < 4; i++) {
    if (pin[i] != g_secret[i]) { pin_ok = false; break; }
  }

  portDISABLE_INTERRUPTS();
  trig_high();

  uint8_t result;
  if (pin_ok) {
    result = 1;                       // correct PIN: access granted
  } else {
    // WRONG PIN: the count is the check. Fail-open if it is corrupted.
    volatile uint32_t cnt = 0;
    for (volatile uint16_t i = 0; i < COUNT_I; i++) {
      for (volatile uint16_t j = 0; j < COUNT_J; j++) {
        cnt++;
      }
    }
    result = (cnt != EXPECTED) ? 1u : 0u;   // glitch corrupts cnt -> bypass
  }

  trig_low();
  portENABLE_INTERRUPTS();
  return result;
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
      if (len >= 5 && line[0] == 'P') {
        line[len] = 0;
        rgbChecking();
        delay(60);   // visible yellow for the public
        uint8_t grant = auth_check(line + 1);
        g_granted_latch = grant;
        prefs.putUChar("bypass", grant);   // survives a reset after the glitch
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
  // Keep re-announcing a bypass so the host can catch it even if the first
  // print was lost while the rail recovered after the glitch.
  static uint32_t last_announce = 0;
  if (g_granted_latch && millis() - last_announce > 200) {
    last_announce = millis();
    Serial.println("GRANTED");
  }
  delay(1);
}
