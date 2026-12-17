#pragma once
/*
 * VERS Mesh V2 unified carrier board (ESP32-C3-WROOM-02) — the only pin map.
 * Must match hardware/vers_board_netlist.py GPIO_MAP; tools/check_pins.py enforces this.
 *
 * Strapping pins: GPIO2 (LoRa RST) and GPIO8 (status LED) have 10k pull-ups so they read HIGH
 * at reset; GPIO9 is the BOOT button. Nothing on the board pulls them low during boot.
 */
#include <Arduino.h>

#define PIN_VBAT_ADC        0   // 100k / 33k divider from the 2S pack (ADC1_CH0)
#define PIN_SOIL_ADC        1   // Env: capacitive soil v1.2 (ADC1_CH1) when JP1 is bridged 1-2
#define PIN_GPS_RX          1   // optional ATGM336H TXD (J9) when JP1 is bridged 2-3 (rev 2.2)
#define PIN_LORA_RST        2   // Ra-02 RESET (strap, pulled up)
#define PIN_BUZZER          3   // Home: 2N2222 buzzer driver
#define PIN_US_TRIG         3   // Env: JSN-SR04T TRIG (same GPIO, different role)
#define PIN_SOS_BUTTON      4   // Home: SOS button to GND (use INPUT_PULLUP)
#define PIN_US_ECHO         4   // Env: JSN-SR04T ECHO via 10k/20k divider
#define PIN_I2C_SDA         5
#define PIN_I2C_SCL         6
#define PIN_LORA_MISO       7
#define PIN_STATUS_LED      8   // active LOW (strap, pulled up); LOW also powers the GPS via Q2
#define PIN_GPS_POWER       8   // same GPIO: LOW = GPS on (rev 2.2)
#define PIN_BOOT_BUTTON     9
#define PIN_LORA_CS         10  // pulled up: radio deselected during boot
#define PIN_USB_DM          18
#define PIN_USB_DP          19
#define PIN_LORA_MOSI       20
#define PIN_LORA_SCK        21

#define STATUS_LED_ON       LOW
#define STATUS_LED_OFF      HIGH

// Ra-02 DIO0 is not wired: the firmware polls REG_IRQ_FLAGS over SPI instead.

namespace vers_board {

// 2S Li-ion pack through R8 = 100k (top) and R9 = 33k (bottom).
constexpr float VBAT_DIVIDER = (100.0f + 33.0f) / 33.0f;
constexpr float VBAT_EMPTY_V = 6.0f;   // 2 x 3.0 V
constexpr float VBAT_FULL_V  = 8.4f;   // 2 x 4.2 V
constexpr float VBAT_PRESENT_V = 3.0f; // below this the node is on USB power only (Pi receiver)

inline void initBatterySense() {
    analogSetPinAttenuation(PIN_VBAT_ADC, ADC_11db);
}

// Returns pack voltage in volts (0 when no pack is connected).
inline float readBatteryVolts() {
    uint32_t mv = 0;
    for (int i = 0; i < 8; ++i) mv += analogReadMilliVolts(PIN_VBAT_ADC);
    return (mv / 8.0f) / 1000.0f * VBAT_DIVIDER;
}

inline uint8_t batteryPercent(float volts) {
    if (volts < VBAT_PRESENT_V) return 100;  // USB powered
    float pct = (volts - VBAT_EMPTY_V) / (VBAT_FULL_V - VBAT_EMPTY_V) * 100.0f;
    return static_cast<uint8_t>(constrain(pct, 0.0f, 100.0f));
}

}  // namespace vers_board
