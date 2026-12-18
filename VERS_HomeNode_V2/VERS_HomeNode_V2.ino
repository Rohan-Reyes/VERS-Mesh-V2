/*
 * ====================================================================================================
 *   V.E.R.S. - Smart Home Node Firmware v2.2 (Zero-Config EspNowMesh, authenticated frames)
 *   Target: VERS V2 unified carrier (ESP32-C3-WROOM-02), Home role — no Ra-02; EspNowMesh on Channel 1
 *   Flash identical firmware to every home node — zero hardcoded MAC addresses.
 * ====================================================================================================
 */

#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Adafruit_AHTX0.h>
#include <Adafruit_Sensor.h>

#include "EspNowMesh.h"
#include "../common/VersMeshProtocol.h"
#include "../common/VersBoardPins.h"
#include "../common/VersAccel.h"
#include "../common/VersSecurity.h"
#include "../common/VersSystem.h"
#include "../common/VersRisk.h"
#include "../common/VersGps.h"

using namespace espnow_mesh;
using namespace vers_v2;

// --- Hardware pins: common/VersBoardPins.h (shared with the PCB netlist) ---
#define PIN_ONBOARD_LED         PIN_STATUS_LED
#define PIN_MASTER_BUTTON       PIN_SOS_BUTTON
#define PIN_BUZZER_PWM          PIN_BUZZER

// --- Thresholds ---
#define GAS_THRESHOLD_RAW       11500   // no gas sensor in the NSTF demo BOM; gasRaw stays 0
#define FIRE_TEMP_DELTA_C       3.5f
#define FIRE_HUMID_DELTA_PCT    7.0f
#define SEISMIC_JERK_G          1.45f
#define SEISMIC_WINDOW_MS       500
#define SEISMIC_MIN_HITS        3
#define SEISMIC_LATCH_MS        3000
#define TELEMETRY_NORMAL_MS     5000
#define TELEMETRY_ALERT_MS      1500

// --- Peripherals (gracefully optional if disconnected) ---
Adafruit_SSD1306 display(128, 64, &Wire, -1);
Adafruit_AHTX0   aht;
vers_accel::Accel accel;

bool hasOled = false, hasAht = false, hasMpu = false;

EspNowMesh mesh;
char myNodeTag[12] = "V-Home-0000";
vers_sec::Sealer   sealer;     // signs everything this node sends
vers_sec::Verifier verifier;   // rejects forged / replayed frames

// --- Fused fire risk (common/VersRisk.h) ---
#define RISK_SAMPLE_MS          10000   // temperature history slot (7 slots = 60 s rate window)
vers_risk::RateWindow<7> tempHistory;
uint32_t lastRiskSampleMs = 0;
uint32_t riskElevatedSinceMs = 0;      // when the partial score first exceeded the advisory band
uint8_t  curRiskScore = 0;

// --- Local State ---
float baselineTempC = 28.0f;
float baselineHumPct = 65.0f;
float curTempC = 28.0f, curHumPct = 65.0f, curAccelG = 1.0f, curBattV = 7.8f;
uint16_t curGasRaw = 0;
uint8_t  curBattPct = 100;
uint8_t  localAlert = ALERT_NORMAL;
uint8_t  localHazard = HAZARD_NONE;
bool     buzzerEnabled = true;
bool     sosLatched = false;

// --- Mesh Alert State (received from neighbor homes or LoRa-bridged nodes) ---
char     remoteAlertOrigin[12] = "";
char     remoteAlertReason[28] = "NONE";
uint8_t  remoteAlertLevel = ALERT_NORMAL;
uint32_t remoteAlertMs = 0;

uint32_t lastSensorMs = 0;
uint32_t lastSeismicSampleMs = 0;
uint32_t seismicHitsMs[SEISMIC_MIN_HITS] = {0};
uint8_t  seismicHitIdx = 0;
uint32_t seismicLatchUntilMs = 0;
uint32_t lastTxMs = 0;
uint32_t lastOledMs = 0;
uint32_t lastBtnMs = 0;
bool     lastBtnState = HIGH;

void triggerAlertBeep(uint8_t level) {
    if (!buzzerEnabled || level == ALERT_NORMAL) {
        noTone(PIN_BUZZER_PWM);
        return;
    }
    const uint16_t freq = (level >= ALERT_CRITICAL) ? 2400 : 1600;
    tone(PIN_BUZZER_PWM, freq, 150);
}

// Every frame leaves the node signed (payload | origin | counter | HMAC tag).
bool meshSendSealed(const uint8_t* payload, size_t len) {
    uint8_t frame[96];
    const size_t n = sealer.seal(payload, len, frame, sizeof(frame));
    return n && mesh.sendBroadcast(frame, n);
}

void sendAlertBroadcast(uint8_t level, uint8_t hazardMask, const char* reason) {
    VersAlertPacket pkt{};
    pkt.msgType = VERS_MSG_ALERT_BROADCAST;
    memcpy(pkt.nodeTag, myNodeTag, sizeof(pkt.nodeTag));
    pkt.alertLevel = level;
    pkt.hazardMask = hazardMask;
    strncpy(pkt.reason, reason ? reason : "ALERT", sizeof(pkt.reason) - 1);
    meshSendSealed(reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
}

// ---- node location (optional GPS on J9, or -DVERS_NODE_LAT/LON) ----
vers_gps::Gps gps;
static constexpr uint32_t LOCATION_PERIOD_MS = 6UL * 3600UL * 1000UL;   // re-announce every 6 h
static constexpr uint32_t LOCATION_FIRST_MS  = 20000;                   // let the mesh settle first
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
    meshSendSealed(reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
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
    if (hasAht) {
        sensors_event_t hum, temp;
        aht.getEvent(&hum, &temp);
        curTempC = temp.temperature;
        curHumPct = hum.relative_humidity;
    }
    // Seismic sampling runs at 20 Hz in loop(); here we only read the battery divider.
    curBattV = vers_board::readBatteryVolts();
    curBattPct = vers_board::batteryPercent(curBattV);

    uint8_t prevAlert = localAlert;
    localHazard = HAZARD_NONE;
    localAlert = ALERT_NORMAL;

    if (curGasRaw >= GAS_THRESHOLD_RAW) {
        localHazard |= HAZARD_GAS;
        localAlert = ALERT_CRITICAL;
    }
    // Fused fire score: rise + dryness + heating rate + persistence, strict-AND rule as override.
    const uint32_t nowMs = millis();
    if (hasAht && (lastRiskSampleMs == 0 || nowMs - lastRiskSampleMs >= RISK_SAMPLE_MS)) {
        lastRiskSampleMs = nowMs;
        tempHistory.push(curTempC);
    }
    const float riseC = curTempC - baselineTempC;
    const float dryPct = baselineHumPct - curHumPct;
    const float ratePerMin = tempHistory.perMinute(RISK_SAMPLE_MS);
    const bool strictAnd = riseC >= FIRE_TEMP_DELTA_C && dryPct >= FIRE_HUMID_DELTA_PCT;
    const uint8_t partial = vers_risk::fireScore(riseC, dryPct, ratePerMin, 0, false);
    if (partial >= 25) {
        if (riskElevatedSinceMs == 0) riskElevatedSinceMs = nowMs;
    } else {
        riskElevatedSinceMs = 0;
    }
    const uint32_t persistMs = riskElevatedSinceMs ? nowMs - riskElevatedSinceMs : 0;
    curRiskScore = hasAht ? vers_risk::fireScore(riseC, dryPct, ratePerMin, persistMs, strictAnd) : 0;
    const vers_risk::Band fireBand = vers_risk::band(curRiskScore);
    if (fireBand == vers_risk::BAND_CRITICAL) {
        localHazard |= HAZARD_FIRE;
        localAlert = ALERT_CRITICAL;
    } else if (fireBand == vers_risk::BAND_WARNING && localAlert < ALERT_WARNING) {
        localAlert = ALERT_WARNING;              // "verify event" band: warn, no fire bit yet
    }
    if (static_cast<int32_t>(millis() - seismicLatchUntilMs) < 0) {
        localHazard |= HAZARD_SEISMIC;
        if (localAlert < ALERT_WARNING) localAlert = ALERT_WARNING;
    }
    if (sosLatched) {
        localHazard |= HAZARD_SOS_BTN;
        localAlert = ALERT_SOS;
    }

    if (localAlert > prevAlert) {
        char fireReason[28];
        snprintf(fireReason, sizeof(fireReason), "FIRE RISK %u/100", curRiskScore);
        const char* reason = (localHazard & HAZARD_SOS_BTN) ? "HOME SOS BUTTON" :
                             (localHazard & HAZARD_FIRE)    ? "FIRE DETECTED" :
                             (localHazard & HAZARD_GAS)     ? "GAS/SMOKE SPIKE" :
                             (localHazard & HAZARD_SEISMIC) ? "SEISMIC TREMOR" : fireReason;
        sendAlertBroadcast(localAlert, localHazard, reason);
    }
}

void sendTelemetry() {
    VersHomeTelemetry pkt{};
    pkt.msgType = VERS_MSG_HOME_TELEMETRY;
    memcpy(pkt.nodeTag, myNodeTag, sizeof(pkt.nodeTag));
    pkt.alertLevel = localAlert;
    pkt.hazardMask = localHazard;
    pkt.tempC_x10 = static_cast<int16_t>(curTempC * 10.0f);
    pkt.humPct_x10 = static_cast<uint16_t>(curHumPct * 10.0f);
    pkt.gasRaw = curGasRaw;
    pkt.accelG_x100 = static_cast<uint16_t>(curAccelG * 100.0f);
    pkt.battMv = static_cast<uint16_t>(curBattV * 1000.0f);
    pkt.battPct = curBattPct;
    pkt.riskScore = curRiskScore;

    meshSendSealed(reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
}

void updateOled() {
    if (!hasOled) return;
    display.clearDisplay();
    display.setTextSize(1);
    display.setTextColor(SSD1306_WHITE);
    display.setCursor(0, 0);
    display.printf("%s  N:%u R:%u\n", myNodeTag,
                   static_cast<unsigned>(mesh.neighborCount()),
                   static_cast<unsigned>(mesh.routeCount()));
    display.printf("T:%.1fC H:%.0f%% R:%u\n", curTempC, curHumPct, curRiskScore);
    display.printf("Bat:%.1fV(%u%%)\n", curBattV, curBattPct);

    if (remoteAlertLevel > ALERT_NORMAL && (millis() - remoteAlertMs < 30000)) {
        display.printf("! %s:\n  %s\n", remoteAlertOrigin, remoteAlertReason);
    } else if (localAlert > ALERT_NORMAL) {
        display.printf("LOCAL ALERT LVL:%u\n", localAlert);
    } else {
        display.println("MESH: OK (NO ALERTS)");
    }
    display.display();
}

void handleMeshMessage(const uint8_t* srcMac, const uint8_t* rawData, size_t rawLen, uint8_t hops, bool isBroadcast) {
    size_t len = 0;
    uint8_t origin[6];
    uint32_t ctr = 0;
    const vers_sec::Verdict v = verifier.verify(rawData, rawLen, len, origin, ctr);
    if (v != vers_sec::Verdict::OK) {
        if (v != vers_sec::Verdict::REPLAY) {   // replays are normal duplicates from other mesh paths
            Serial.printf("[AUTH] rejected %s frame (%u bytes)\n", vers_sec::verdictName(v), static_cast<unsigned>(rawLen));
        }
        return;
    }
    const uint8_t* data = rawData;
    if (len < 1) return;
    const uint8_t msgType = data[0];

    if (msgType == VERS_MSG_ALERT_BROADCAST && len >= sizeof(VersAlertPacket)) {
        VersAlertPacket pkt{};
        memcpy(&pkt, data, sizeof(pkt));
        strncpy(remoteAlertOrigin, pkt.nodeTag, sizeof(remoteAlertOrigin) - 1);
        strncpy(remoteAlertReason, pkt.reason, sizeof(remoteAlertReason) - 1);
        remoteAlertLevel = pkt.alertLevel;
        remoteAlertMs = millis();

        Serial.printf("[MESH ALERT | %u hops] %s (lvl=%u): %s\n",
                      hops, pkt.nodeTag, pkt.alertLevel, pkt.reason);
        triggerAlertBeep(pkt.alertLevel);
    } else if (msgType == VERS_MSG_ENV_TELEMETRY && len >= sizeof(VersEnvTelemetry)) {
        VersEnvTelemetry env{};
        memcpy(&env, data, sizeof(env));
        if (env.alertLevel >= ALERT_WARNING) {
            strncpy(remoteAlertOrigin, env.nodeTag, sizeof(remoteAlertOrigin) - 1);
            snprintf(remoteAlertReason, sizeof(remoteAlertReason),
                     "ENV W:%.0fcm S:%.0f%%", env.waterCm_x10 / 10.0f, env.soilPct_x10 / 10.0f);
            remoteAlertLevel = env.alertLevel;
            remoteAlertMs = millis();
            triggerAlertBeep(env.alertLevel);
        }
        Serial.printf("[ENV via MESH | %u hops] %s water=%.1fcm soil=%.1f%% lvl=%u\n",
                      hops, env.nodeTag, env.waterCm_x10 / 10.0f, env.soilPct_x10 / 10.0f, env.alertLevel);
    } else if (msgType == VERS_MSG_CMD && len >= sizeof(VersCmdPacket)) {
        VersCmdPacket cmd{};
        memcpy(&cmd, data, sizeof(cmd));
        if (strcmp(cmd.targetTag, "ALL") == 0 || strcmp(cmd.targetTag, myNodeTag) == 0) {
            if (cmd.cmdCode == CMD_MUTE_BUZZER) buzzerEnabled = false;
            else if (cmd.cmdCode == CMD_UNMUTE_BUZZER) buzzerEnabled = true;
            else if (cmd.cmdCode == CMD_CLEAR_ALERT) {
                sosLatched = false;
                remoteAlertLevel = ALERT_NORMAL;
                noTone(PIN_BUZZER_PWM);
            } else if (cmd.cmdCode == CMD_EVACUATE) {
                strncpy(remoteAlertOrigin, "BARANGAY", sizeof(remoteAlertOrigin) - 1);
                strncpy(remoteAlertReason, "EVACUATE NOW", sizeof(remoteAlertReason) - 1);
                remoteAlertLevel = ALERT_CRITICAL;
                remoteAlertMs = millis();
                triggerAlertBeep(ALERT_CRITICAL);
            }
        }
    }
}

void setup() {
    Serial.begin(115200);
    delay(200);

    vers_sys::watchdogBegin();
    pinMode(PIN_ONBOARD_LED, OUTPUT);
    digitalWrite(PIN_ONBOARD_LED, STATUS_LED_OFF);
    vers_board::initBatterySense();
    pinMode(PIN_MASTER_BUTTON, INPUT_PULLUP);
    pinMode(PIN_BUZZER_PWM, OUTPUT);

    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
    Wire.setClock(400000);
    Wire.setTimeOut(50);

    hasOled = display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
    hasAht  = aht.begin();
    hasMpu  = accel.begin(Wire);
    Serial.printf("[HOME V2] OLED=%d AHT20=%d accel=%s\n", hasOled, hasAht, accel.name());

    if (hasAht) {
        sensors_event_t hum, temp;
        aht.getEvent(&hum, &temp);
        baselineTempC = temp.temperature;
        baselineHumPct = hum.relative_humidity;
    }

    mesh.onReceive(handleMeshMessage);
    mesh.onNodeJoined([](const uint8_t* mac) {
        char m[18];
        EspNowMesh::macToString(mac, m, sizeof(m));
        Serial.printf("[MESH] + Neighbor %s (total=%u)\n", m, static_cast<unsigned>(mesh.neighborCount()));
    });

    if (!mesh.begin(VERS_MESH_NETWORK_NAME, VERS_MESH_CHANNEL, VERS_MESH_MAX_TTL)) {
        Serial.println("[HOME V2] Mesh init failed!");
        while (true) delay(1000);
    }

    makeNodeTag("V-Home", mesh.selfMac(), myNodeTag);
    sealer.begin(mesh.selfMac());
    if (vers_sec::usingDefaultKey())
        Serial.println(F("[SEC] WARNING: public demo network key in use. Run tools/gen_netkey.py before deployment."));
    if (!vers_sec::selfTest())
        Serial.println(F("[SEC] ERROR: HMAC self-test failed."));
    vers_sys::banner("HOME", myNodeTag, sealer);
    gps.begin();                                   // no-op cost when no module is fitted (~4 s detect)
    Serial.printf("[HOME V2] Started %s on ch %u\n", myNodeTag, VERS_MESH_CHANNEL);
}

void loop() {
    vers_sys::watchdogFeed();
    mesh.update();

    const uint32_t now = millis();
    locationTick(now);

    // SOS button (active LOW)
    const bool btn = digitalRead(PIN_MASTER_BUTTON);
    if (btn == LOW && lastBtnState == HIGH && (now - lastBtnMs > 250)) {
        lastBtnMs = now;
        sosLatched = !sosLatched;
        if (sosLatched) {
            sendAlertBroadcast(ALERT_SOS, HAZARD_SOS_BTN, "HOME SOS TRIGGERED");
        }
    }
    lastBtnState = btn;

    if (now - lastSeismicSampleMs >= 50) {
        lastSeismicSampleMs = now;
        if (hasMpu) {
            curAccelG = accel.magnitude();
            if (fabsf(curAccelG - 1.0f) >= SEISMIC_JERK_G) {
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

    if (now - lastSensorMs >= 500) {
        lastSensorMs = now;
        readSensors();
    }

    const uint32_t txPeriod = (localAlert > ALERT_NORMAL)
        ? TELEMETRY_ALERT_MS
        : vers_sys::routinePeriod(TELEMETRY_NORMAL_MS, curBattV, curBattPct, vers_board::VBAT_PRESENT_V);
    if (now - lastTxMs >= txPeriod) {
        lastTxMs = now;
        sendTelemetry();
        if (!gps.active())                         // the LED pin also powers the GPS while it runs
            digitalWrite(PIN_ONBOARD_LED, (localAlert > ALERT_NORMAL) ? STATUS_LED_ON : STATUS_LED_OFF);
    }

    if (now - lastOledMs >= 500) {
        lastOledMs = now;
        updateOled();
    }
}
