// ESP32-C6 *victim* — handshake-driven comparison glitch demo.
// -----------------------------------------------------------------------------
// Protocol (host/FaultyCat drives the timing):
//   1. host sends "P0000\n"  -> C6 stores the PIN, does NOT check yet
//   2. FaultyCat drives GO high (scanner GP2 -> C6 GPIO3)
//   3. C6 raises CHECK (GPIO6 -> FaultyCat GP8) and runs the comparison:
//          if (pin_int == PIN_SECRET) ok = 1; else ok = 0;
//      A configurable NOP sled places the `if` a known time after CHECK.
//   4. C6 lowers CHECK when the comparison ends, replies GRANTED/DENIED and
//      stores the outcome in NVS (survives a reset).
//   5. FaultyCat sees CHECK fall, verifies, resets C6 via GP0 for next try.
//
// BOD/WDT off, 80 MHz, IRAM function, no flash access in the window.
// RGB: blue=ready, yellow=comparing, red=denied, green=bypass.

#include <Arduino.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_private/brownout.h>
#include <Preferences.h>
#include "soc/gpio_struct.h"

static constexpr uint8_t PIN_CHECK = 6;   // -> FaultyCat J9 / GP8 (trigger)
static constexpr uint8_t PIN_GO    = 3;   // <- FaultyCat scanner GP2 (GO)
static constexpr uint8_t PIN_RGB   = 8;   // onboard WS2812

static const uint32_t PIN_SECRET = 1234;
static volatile uint16_t g_sled = 0;
static char g_pin[5] = {'0', '0', '0', '0', 0};
static volatile uint8_t g_granted_latch = 0;
static volatile bool g_auto = false;   // self-trigger for on-device campaigns
static Preferences prefs;

static inline void check_high() { GPIO.out_w1ts.val = (1u << PIN_CHECK); }
static inline void check_low()  { GPIO.out_w1tc.val = (1u << PIN_CHECK); }
static inline bool go_level()   { return (GPIO.in.val & (1u << PIN_GO)) != 0; }

static inline void rgb(uint8_t r, uint8_t g, uint8_t b) { rgbLedWrite(PIN_RGB, r, g, b); }
static inline void rgbReady()    { rgb(0, 0, 48); }
static inline void rgbChecking() { rgb(48, 34, 0); }
static inline void rgbLocked()   { rgb(48, 0, 0); }
static inline void rgbGranted()  { rgb(0, 48, 0); }

IRAM_ATTR __attribute__((noinline)) static uint8_t auth_check(const char *pin) {
  uint32_t pin_int = 0;
  for (uint8_t i = 0; i < 4; i++) pin_int = pin_int * 10u + (uint32_t)(pin[i] - '0');

  portDISABLE_INTERRUPTS();
  check_high();

  for (volatile uint16_t n = 0; n < g_sled; n++) {
    __asm__ __volatile__("nop");
  }

  // ---- THE ONLY GLITCH TARGET ---------------------------------------------
  uint8_t ok;
  if (pin_int == PIN_SECRET) ok = 1;
  else                      ok = 0;
  // -------------------------------------------------------------------------

  check_low();
  portENABLE_INTERRUPTS();
  return ok;
}

static void run_and_report() {
  rgbChecking();
  uint8_t grant = auth_check(g_pin);
  g_granted_latch = grant;
  prefs.putUChar("bypass", grant);
  if (grant) { rgbGranted(); Serial.println("GRANTED"); }
  else       { rgbLocked();  Serial.println("DENIED"); }
}

void setup() {
  pinMode(PIN_CHECK, OUTPUT);
  digitalWrite(PIN_CHECK, LOW);
  pinMode(PIN_GO, INPUT_PULLDOWN);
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
  static bool go_prev = false;

  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (len >= 1 && line[0] == 'A') {
        g_auto = !g_auto;
        Serial.printf("AUTO=%d\n", g_auto ? 1 : 0);
      } else if (len >= 2 && line[0] == 'S') {
        line[len] = 0;
        g_sled = (uint16_t)strtoul(line + 1, nullptr, 10);
        Serial.printf("SLED=%u\n", (unsigned)g_sled);
      } else if (len >= 5 && line[0] == 'P') {
        line[len] = 0;
        for (uint8_t i = 0; i < 4; i++) g_pin[i] = line[i + 1];
        g_pin[4] = 0;
        Serial.printf("PIN=%s\n", g_pin);
      }
      len = 0;
    } else if (len < sizeof(line) - 1) {
      line[len++] = c;
    } else {
      len = 0;
    }
  }

  // GO rising edge -> run the comparison on the stored PIN.
  bool go = go_level();
  if (go && !go_prev) run_and_report();
  go_prev = go;

  // Auto mode: the C6 supplies its own trigger periodically, so the host
  // campaign does not have to drive GO from another thread/CDC.
  static uint32_t last_auto = 0;
  if (g_auto && millis() - last_auto > 120) {
    last_auto = millis();
    run_and_report();
  }

  static uint32_t last_announce = 0;
  if (g_granted_latch && millis() - last_announce > 200) {
    last_announce = millis();
    Serial.println("GRANTED");
  }
  delay(1);
}
