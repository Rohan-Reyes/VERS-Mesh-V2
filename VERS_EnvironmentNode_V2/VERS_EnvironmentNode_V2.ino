/*
 * ====================================================================================================
 *   V.E.R.S. - Environment Outpost Firmware v2.2 (LoRa-to-Bridge, authenticated frames, flood rate/ETA)
 *   Target: VERS V2 unified carrier (ESP32-C3-WROOM-02) + Ra-02 (SX1278) 433 MHz, Env role
 *
 *   Sends compact binary VersEnvTelemetry & VersAlertPacket over 433 MHz LoRa to any
 *   VERS_LoRaBridge_V2 in range, which injects alerts into the home EspNowMesh & MQTT.
 * ====================================================================================================
 */

#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include "../common/VersMeshProtocol.h"
#include "../common/VersBoardPins.h"
#include "../common/VersAccel.h"
#include "../common/VersSecurity.h"
#include "../common/VersSystem.h"
#include "../common/VersRisk.h"
#include "../common/VersGps.h"

using namespace vers_v2;

// --- Hardware pins: common/VersBoardPins.h (shared with the PCB netlist) ---
#define PIN_ULTRASONIC_TRIG     PIN_US_TRIG
#define PIN_ULTRASONIC_ECHO     PIN_US_ECHO     // 5 V echo arrives through the R15/R16 divider
#define PIN_SOIL_MOISTURE_ADC   PIN_SOIL_ADC

// --- Thresholds ---
#define SENSOR_MOUNT_HEIGHT_CM      400.0f
#define THRESHOLD_FLOOD_WARNING_CM  150.0f
#define THRESHOLD_FLOOD_CRITICAL_CM 250.0f
#define THRESHOLD_SOIL_SAT_PCT      82.0f
#define THRESHOLD_SLOPE_TILT_DEG    4.5f
#define SEISMIC_JERK_G              1.45f
#define SEISMIC_WINDOW_MS           500
#define SEISMIC_MIN_HITS            3
#define SEISMIC_LATCH_MS            3000
#define SOIL_ADC_DRY_RAW            3100
#define SOIL_ADC_WET_RAW            1200
#define FLOOD_SAMPLE_MS             10000   // water-depth history slot (7 slots = 60 s rate window)
#define FLOOD_EARLY_WARN_S          600     // warn early if the warning depth is < 10 min away and rising

// SF10-friendly LoRa cadence (avoids saturating 433 MHz)
#define ENV_TX_NORMAL_MS            20000
#define ENV_TX_ALERT_MS             2500

// --- Ra-02 (SX1278) Registers ---
#define REG_FIFO                0x00
#define REG_OP_MODE             0x01
#define REG_FRF_MSB             0x06
#define REG_FRF_MID             0x07
#define REG_FRF_LSB             0x08
#define REG_PA_CONFIG           0x09
#define REG_FIFO_ADDR_PTR       0x0D
#define REG_FIFO_TX_BASE_ADDR   0x0E
#define REG_IRQ_FLAGS           0x12
#define REG_MODEM_CONFIG_1      0x1D
#define REG_MODEM_CONFIG_2      0x1E
#define REG_MODEM_CONFIG_3      0x26
#define REG_SYNC_WORD           0x39
#define REG_VERSION             0x42
#define MODE_LONG_RANGE_MODE    0x80
#define MODE_SLEEP              0x00
#define MODE_STDBY              0x01
#define MODE_TX                 0x03
#define IRQ_TX_DONE_MASK        0x08

vers_accel::Accel accel;
bool hasMpu = false, loraReady = false;
vers_sec::Sealer sealer;
vers_risk::RateWindow<7> waterHistory;
uint32_t lastFloodSampleMs = 0;
float    waterRiseCmMin = 0.0f;
uint16_t etaWarnS = 0xFFFF;

uint8_t myMac[6] = {0};
char myNodeTag[12] = "V-Env-0000";
uint16_t seqCounter = 1;

float basePitch = 0.0f, baseRoll = 0.0f;
float waterDepthCm = 0.0f, soilPct = 0.0f, tiltDeltaDeg = 0.0f, battV = 7.8f;
uint8_t battPct = 100;
uint8_t alertLevel = ALERT_NORMAL;
uint8_t hazardMask = HAZARD_NONE;
uint32_t lastSenseMs = 0, lastTxMs = 0, lastSeismicMs = 0;
uint32_t seismicHitsMs[SEISMIC_MIN_HITS] = {0};
uint8_t  seismicHitIdx = 0;
uint32_t seismicLatchUntilMs = 0;

uint8_t loraReadReg(uint8_t addr) {
    digitalWrite(PIN_LORA_CS, LOW);
    SPI.transfer(addr & 0x7F);
    uint8_t val = SPI.transfer(0x00);
    digitalWrite(PIN_LORA_CS, HIGH);
    return val;
}

void loraWriteReg(uint8_t addr, uint8_t val) {
    digitalWrite(PIN_LORA_CS, LOW);
    SPI.transfer(addr | 0x80);
    SPI.transfer(val);
    digitalWrite(PIN_LORA_CS, HIGH);
}

bool initSx1276() {
    pinMode(PIN_LORA_CS, OUTPUT);
    digitalWrite(PIN_LORA_CS, HIGH);
    pinMode(PIN_LORA_RST, OUTPUT);
    digitalWrite(PIN_LORA_RST, LOW);
    delay(10);
    digitalWrite(PIN_LORA_RST, HIGH);
    delay(10);

    SPI.begin(PIN_LORA_SCK, PIN_LORA_MISO, PIN_LORA_MOSI, PIN_LORA_CS);
    if (loraReadReg(REG_VERSION) != 0x12) return false;

    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_SLEEP);
    delay(5);
    loraWriteReg(REG_FRF_MSB, 0x6C);
    loraWriteReg(REG_FRF_MID, 0x40);
    loraWriteReg(REG_FRF_LSB, 0x00);
    loraWriteReg(REG_PA_CONFIG, 0x8F);
    loraWriteReg(REG_MODEM_CONFIG_1, 0x72);
    loraWriteReg(REG_MODEM_CONFIG_2, 0xA4);
    loraWriteReg(REG_MODEM_CONFIG_3, 0x04);
    loraWriteReg(REG_SYNC_WORD, VERS_LORA_SYNC_WORD);
    loraWriteReg(REG_FIFO_TX_BASE_ADDR, 0x00);
    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_STDBY);
    return true;
}

void sendLoRaPacket(const uint8_t* body, size_t bodyLen) {
    if (!loraReady) return;
    uint8_t sealed[LORA_MAX_BODY];
    const size_t sealedLen = sealer.seal(body, bodyLen, sealed, sizeof(sealed));   // HMAC + counter trailer
    if (sealedLen == 0) return;
    uint8_t frame[sizeof(LoRaEnvelopeHeader) + LORA_MAX_BODY + 2];
    size_t frameLen = encodeLoRaEnvelope(myMac, seqCounter++, sealed, sealedLen, frame, sizeof(frame));
    if (frameLen == 0) return;

    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_STDBY);
    loraWriteReg(REG_FIFO_ADDR_PTR, 0x00);
    for (size_t i = 0; i < frameLen; ++i) loraWriteReg(REG_FIFO, frame[i]);
    loraWriteReg(REG_IRQ_FLAGS, 0xFF);
    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_TX);

    uint32_t t0 = millis();
    while ((loraReadReg(REG_IRQ_FLAGS) & IRQ_TX_DONE_MASK) == 0) {
        if (millis() - t0 > 2000) break;
        delay(2);
    }
    loraWriteReg(REG_IRQ_FLAGS, 0xFF);
}

// ---- node location (optional GPS on J9, or -DVERS_NODE_LAT/LON) ----
vers_gps::Gps gps;
static constexpr uint32_t LOCATION_PERIOD_MS = 6UL * 3600UL * 1000UL;
static constexpr uint32_t LOCATION_FIRST_MS  = 15000;
uint32_t lastLocationMs = 0;
bool locationSent = false;

void sendLocation() {
    const vers_gps::Fix& f = gps.fix();
    VersNodeLocation pkt{};
    pkt.msgType = VERS_MSG_NODE_LOCATION;
    memcpy(pkt.nodeTag, myNodeTag, sizeof(pkt.nodeTag));
    pkt.latE6 = f.latE6;
    pkt.lonE6 = f.lonE6;
    pkt.source = f.source;
    pkt.sats = f.sats;
    pkt.hdop_x10 = f.hdop_x10;
    sendLoRaPacket(reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
    Serial.printf("[LOC] %.6f, %.6f source=%u\n", f.latE6 / 1e6, f.lonE6 / 1e6, f.source);
}

void locationTick(uint32_t now) {
    if (!gps.poll() || !gps.fix().valid() || now < LOCATION_FIRST_MS) return;
    if (!locationSent || now - lastLocationMs >= LOCATION_PERIOD_MS) {
        locationSent = true;
        lastLocationMs = now;
        sendLocation();
    }
}

void readSensors() {
    // Ultrasonic JSN-SR04T
    digitalWrite(PIN_ULTRASONIC_TRIG, LOW);
    delayMicroseconds(2);
    digitalWrite(PIN_ULTRASONIC_TRIG, HIGH);
    delayMicroseconds(15);
    digitalWrite(PIN_ULTRASONIC_TRIG, LOW);
    long dur = pulseIn(PIN_ULTRASONIC_ECHO, HIGH, 30000);
    if (dur > 0) {
        float distCm = (dur * 0.0343f) / 2.0f;
        waterDepthCm = max(0.0f, SENSOR_MOUNT_HEIGHT_CM - distCm);
    }

    // Flood trend: rate of rise and time until the warning depth
    const uint32_t nowMs = millis();
    if (lastFloodSampleMs == 0 || nowMs - lastFloodSampleMs >= FLOOD_SAMPLE_MS) {
        lastFloodSampleMs = nowMs;
        waterHistory.push(waterDepthCm);
    }
    waterRiseCmMin = waterHistory.perMinute(FLOOD_SAMPLE_MS);
    etaWarnS = vers_risk::etaSeconds(waterDepthCm, THRESHOLD_FLOOD_WARNING_CM, waterRiseCmMin);

    // Capacitive Soil Moisture (GPIO1 belongs to the GPS when JP1 is bridged to it)
    if (!gps.active() && !gps.detected()) {
        int raw = analogRead(PIN_SOIL_MOISTURE_ADC);
        float pct = (static_cast<float>(SOIL_ADC_DRY_RAW - raw) /
                     static_cast<float>(SOIL_ADC_DRY_RAW - SOIL_ADC_WET_RAW)) * 100.0f;
        soilPct = constrain(pct, 0.0f, 100.0f);
    } else {
        soilPct = 0.0f;                                   // no soil sensor on this node
    }

    float ax, ay, az;
    if (hasMpu && accel.read(ax, ay, az)) {
        float pitch = atan2f(ax, sqrtf(ay * ay + az * az)) * 57.2958f;
        float roll  = atan2f(ay, az) * 57.2958f;
        tiltDeltaDeg = max(fabsf(pitch - basePitch), fabsf(roll - baseRoll));
    }

    battV = vers_board::readBatteryVolts();   // 2S pack (6.0-8.4 V) via the 100k/33k divider
    battPct = vers_board::batteryPercent(battV);

    uint8_t prevAlert = alertLevel;
    alertLevel = ALERT_NORMAL;
    hazardMask = HAZARD_NONE;

    if (waterDepthCm >= THRESHOLD_FLOOD_CRITICAL_CM) {
        hazardMask |= HAZARD_FLOOD;
        alertLevel = ALERT_CRITICAL;
    } else if (waterDepthCm >= THRESHOLD_FLOOD_WARNING_CM) {
        hazardMask |= HAZARD_FLOOD;
        alertLevel = ALERT_WARNING;
    } else if (etaWarnS <= FLOOD_EARLY_WARN_S) {
        hazardMask |= HAZARD_FLOOD;               // predicted: warning depth reached within 10 min at this rate
        alertLevel = ALERT_WARNING;
    }

    if (soilPct >= THRESHOLD_SOIL_SAT_PCT || tiltDeltaDeg >= THRESHOLD_SLOPE_TILT_DEG) {
        hazardMask |= HAZARD_LANDSLIDE;
        if (alertLevel < ALERT_CRITICAL) alertLevel = ALERT_WARNING;
    }

    if (static_cast<int32_t>(millis() - seismicLatchUntilMs) < 0) {
        hazardMask |= HAZARD_SEISMIC;
        if (alertLevel < ALERT_CRITICAL) alertLevel = ALERT_WARNING;
    }

    if (alertLevel > prevAlert) {
        VersAlertPacket ap{};
        ap.msgType = VERS_MSG_ALERT_BROADCAST;
        memcpy(ap.nodeTag, myNodeTag, sizeof(ap.nodeTag));
        ap.alertLevel = alertLevel;
        ap.hazardMask = hazardMask;
        if ((hazardMask & HAZARD_FLOOD) && waterDepthCm < THRESHOLD_FLOOD_WARNING_CM) {
            snprintf(ap.reason, sizeof(ap.reason), "FLOOD ETA %us +%.1fcm/m", etaWarnS, waterRiseCmMin);
        } else {
            snprintf(ap.reason, sizeof(ap.reason),
                     (hazardMask & HAZARD_FLOOD) ? "FLOOD W:%.0fcm" : "SLOPE S:%.0f%%",
                     (hazardMask & HAZARD_FLOOD) ? waterDepthCm : soilPct);
        }
        sendLoRaPacket(reinterpret_cast<const uint8_t*>(&ap), sizeof(ap));
    }
}

void sendTelemetry() {
    VersEnvTelemetry pkt{};
    pkt.msgType = VERS_MSG_ENV_TELEMETRY;
    memcpy(pkt.nodeTag, myNodeTag, sizeof(pkt.nodeTag));
    pkt.alertLevel = alertLevel;
    pkt.hazardMask = hazardMask;
    pkt.waterCm_x10 = static_cast<int16_t>(waterDepthCm * 10.0f);
    pkt.soilPct_x10 = static_cast<uint16_t>(soilPct * 10.0f);
    pkt.tiltDeg_x10 = static_cast<int16_t>(tiltDeltaDeg * 10.0f);
    pkt.battMv = static_cast<uint16_t>(battV * 1000.0f);
    pkt.battPct = battPct;
    pkt.riseCmMin_x10 = static_cast<int16_t>(constrain(waterRiseCmMin * 10.0f, -32000.0f, 32000.0f));
    pkt.etaWarnS = etaWarnS;
    sendLoRaPacket(reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
    Serial.printf("[ENV V2 LoRa TX] %s water=%.1fcm rise=%.2fcm/min eta=%us soil=%.1f%% tilt=%.1fdeg lvl=%u\n",
                  myNodeTag, waterDepthCm, waterRiseCmMin, etaWarnS, soilPct, tiltDeltaDeg, alertLevel);
}

void setup() {
    Serial.begin(115200);
    delay(200);

    WiFi.mode(WIFI_STA);
    esp_wifi_get_mac(WIFI_IF_STA, myMac);
    WiFi.mode(WIFI_OFF); // Save power on solar outpost; LoRa-only!
    makeNodeTag("V-Env", myMac, myNodeTag);
    vers_sys::watchdogBegin();
    sealer.begin(myMac);
    if (vers_sec::usingDefaultKey())
        Serial.println(F("[SEC] WARNING: public demo network key in use. Run tools/gen_netkey.py before deployment."));
    if (!vers_sec::selfTest())
        Serial.println(F("[SEC] ERROR: HMAC self-test failed."));
    vers_sys::banner("ENV", myNodeTag, sealer);

    pinMode(PIN_ULTRASONIC_TRIG, OUTPUT);
    pinMode(PIN_ULTRASONIC_ECHO, INPUT);
    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
    Wire.setClock(400000);

    vers_board::initBatterySense();
    pinMode(PIN_STATUS_LED, OUTPUT);
    digitalWrite(PIN_STATUS_LED, STATUS_LED_OFF);
    hasMpu = accel.begin(Wire);
    float ax, ay, az;
    if (hasMpu && accel.read(ax, ay, az)) {
        basePitch = atan2f(ax, sqrtf(ay * ay + az * az)) * 57.2958f;
        baseRoll  = atan2f(ay, az) * 57.2958f;
    }

    loraReady = initSx1276();
    gps.begin();
    Serial.printf("[ENV V2] %s started (LoRa=%s, accel=%s)\n", myNodeTag, loraReady ? "OK" : "FAIL", accel.name());
}

void loop() {
    vers_sys::watchdogFeed();
    const uint32_t now = millis();
    locationTick(now);
    if (now - lastSeismicMs >= 50) {
        lastSeismicMs = now;
        if (hasMpu) {
            float accelG = accel.magnitude();
            if (fabsf(accelG - 1.0f) >= SEISMIC_JERK_G) {
                seismicHitsMs[seismicHitIdx] = now;
                seismicHitIdx = (seismicHitIdx + 1) % SEISMIC_MIN_HITS;
                uint8_t hits = 0;
                for (uint8_t i = 0; i < SEISMIC_MIN_HITS; ++i) {
                    if (seismicHitsMs[i] > 0 && (now - seismicHitsMs[i]) <= SEISMIC_WINDOW_MS) ++hits;
                }
                if (hits >= SEISMIC_MIN_HITS) {
                    seismicLatchUntilMs = now + SEISMIC_LATCH_MS;
                }
            }
        }
    }
    if (now - lastSenseMs >= 1000) {
        lastSenseMs = now;
        readSensors();
    }
    const uint32_t period = (alertLevel > ALERT_NORMAL)
        ? ENV_TX_ALERT_MS
        : vers_sys::routinePeriod(ENV_TX_NORMAL_MS, battV, battPct, vers_board::VBAT_PRESENT_V);
    if (now - lastTxMs >= period) {
        lastTxMs = now;
        sendTelemetry();
    }
}
