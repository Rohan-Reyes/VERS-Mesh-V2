#pragma once
/*
 * VERS V2 system helpers: firmware banner, task watchdog (auto-recovery from hangs), power-aware cadence.
 */
#include <Arduino.h>
#include <esp_task_wdt.h>
#include "VersMeshProtocol.h"
#include "VersSecurity.h"

namespace vers_sys {

static constexpr uint32_t WDT_TIMEOUT_S = 15;   // longest blocking call is a 2 s LoRa TX wait

inline void watchdogBegin() {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    esp_task_wdt_config_t cfg = {};
    cfg.timeout_ms = WDT_TIMEOUT_S * 1000;
    cfg.idle_core_mask = 0;
    cfg.trigger_panic = true;              // panic -> reset -> node rejoins the mesh by itself
    if (esp_task_wdt_reconfigure(&cfg) != ESP_OK) esp_task_wdt_init(&cfg);
#else
    esp_task_wdt_init(WDT_TIMEOUT_S, true);
#endif
    esp_task_wdt_add(nullptr);
}

inline void watchdogFeed() { esp_task_wdt_reset(); }

inline const char* resetReasonName() {
    switch (esp_reset_reason()) {
        case ESP_RST_POWERON:  return "power-on";
        case ESP_RST_SW:       return "software";
        case ESP_RST_PANIC:    return "panic";
        case ESP_RST_INT_WDT:
        case ESP_RST_TASK_WDT:
        case ESP_RST_WDT:      return "watchdog";
        case ESP_RST_BROWNOUT: return "brownout";
        case ESP_RST_DEEPSLEEP:return "deep-sleep";
        default:               return "other";
    }
}

inline void banner(const char* role, const char* tag, const vers_sec::Sealer& sealer) {
    Serial.printf("[VERS] %s %s fw %s, boot #%lu, reset=%s, auth selftest=%s%s\n", role, tag, vers_v2::VERS_FW_VERSION,
                  static_cast<unsigned long>(sealer.bootCount()), resetReasonName(),
                  vers_sec::selfTest() ? "OK" : "FAIL",
                  vers_sec::usingDefaultKey() ? " (DEMO KEY: run tools/gen_netkey.py before deployment)" : "");
}

// Power-aware cadence: on battery below 20 % routine reports slow down 3x; alerts are never delayed.
inline uint32_t routinePeriod(uint32_t normalMs, float battV, uint8_t battPct, float presentV) {
    return (battV >= presentV && battPct < 20) ? normalMs * 3 : normalMs;
}

}  // namespace vers_sys
