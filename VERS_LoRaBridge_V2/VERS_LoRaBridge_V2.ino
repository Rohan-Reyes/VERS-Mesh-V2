/*
 * ====================================================================================================
 *   V.E.R.S. - Specialized LoRa <-> EspNowMesh Bridge Node Firmware v2.2 (auth, gateway failover, ACK)
 *   Target: VERS V2 unified carrier (ESP32-C3-WROOM-02) + Ra-02 (SX1278) 433 MHz, Extender / Pi Receiver role
 *
 *   Role:
 *     1. Joins the local home EspNowMesh on Channel 1 (no hardcoded MACs).
 *     2. Bridges long-range 433 MHz LoRa packets (EnvironmentNodes / Barangay Hall) <-> EspNowMesh.
 *     3. Optional Barangay Hall MQTT Gateway (#define ENABLE_MQTT_GATEWAY 1) that translates
 *        compact mesh/LoRa binary packets into VERS Server JSON over Wi-Fi/MQTT.
 *        NOTE: If ENABLE_MQTT_GATEWAY == 1, lock the AP/Pi Hotspot to VERS_MESH_CHANNEL (Ch 1)!
 * ====================================================================================================
 */

#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include "EspNowMesh.h"
#include "../common/VersMeshProtocol.h"
#include "../common/VersBoardPins.h"
#include "../common/VersGps.h"
#include "../common/VersAccel.h"
#include "../common/VersSecurity.h"
#include "../common/VersSystem.h"

using namespace espnow_mesh;
using namespace vers_v2;

// --- Optional Barangay Hall Gateway Modes ---
// ENABLE_MQTT_GATEWAY   1 = Connect to Pi/m700 Wi-Fi (must be locked to Ch 1) & publish MQTT directly
// ENABLE_SERIAL_PI_BRIDGE 1 = Output JSON lines over USB-Serial for Raspberry Pi serial_to_mqtt.py
#ifndef ENABLE_MQTT_GATEWAY
#define ENABLE_MQTT_GATEWAY     0
#endif
#ifndef ENABLE_SERIAL_PI_BRIDGE
#define ENABLE_SERIAL_PI_BRIDGE 1
#endif
#if __has_include("../common/VersSecrets.h")
#include "../common/VersSecrets.h"          // local Wi-Fi / broker settings (git-ignored)
#else
#include "../common/VersSecrets.example.h"  // placeholders: copy to VersSecrets.h and edit
#endif
#define MQTT_PORT               1883

// --- Gateway role / self-healing (evaluation item 2) ---
// PRIMARY: normal path to the backend, announces itself every GW_HEARTBEAT_MS.
// BACKUP:  forwards to the backend only while the primary heartbeat is missing for GW_FAILOVER_MS,
//          and reports the measured recovery time on vers/gateway/<tag>.
// NONE:    LoRa extender, relays only.
#ifndef GATEWAY_ROLE
#define GATEWAY_ROLE            GW_ROLE_PRIMARY
#endif
#define GW_HEARTBEAT_MS         1500
#define GW_FAILOVER_MS          4500    // 3 missed heartbeats -> take over (target: recovery < 5 s)
#define HOST_ALIVE_MS           6000    // Pi serial bridge sends PI_HB every 2 s
#define ACK_RETRY_MS            3000    // re-send unacknowledged alerts to the backend
#define ACK_MAX_TRIES           20      // ~1 min of retries, then keep the newest in the queue
#define PENDING_SLOTS           16      // store-and-forward queue for alerts the backend has not confirmed

// --- Hardware pins: common/VersBoardPins.h (shared with the PCB netlist) ---
#define SEISMIC_JERK_G          1.45f
#define SEISMIC_WINDOW_MS       500
#define SEISMIC_MIN_HITS        3
#define SEISMIC_LATCH_MS        3000

// --- Rate Limiting & Deduplication ---
#define LORA_NORMAL_RELAY_MS    15000  // Max 1 non-critical telemetry relay to LoRa every 15s
#define BRIDGE_DUP_CACHE_SIZE   32

// --- Minimal Ra-02 (SX1278) Register Definitions (433 MHz, SF10, BW 125kHz, SyncWord 0x12) ---
#define REG_FIFO                0x00
#define REG_OP_MODE             0x01
#define REG_FRF_MSB             0x06
#define REG_FRF_MID             0x07
#define REG_FRF_LSB             0x08
#define REG_PA_CONFIG           0x09
#define REG_FIFO_ADDR_PTR       0x0D
#define REG_FIFO_TX_BASE_ADDR   0x0E
#define REG_FIFO_RX_BASE_ADDR   0x0F
#define REG_FIFO_RX_CURRENT     0x10
#define REG_IRQ_FLAGS           0x12
#define REG_RX_NB_BYTES         0x13
#define REG_PKT_RSSI_VALUE      0x1A
#define REG_MODEM_CONFIG_1      0x1D
#define REG_MODEM_CONFIG_2      0x1E
#define REG_MODEM_CONFIG_3      0x26
#define REG_SYNC_WORD           0x39
#define REG_DIO_MAPPING_1       0x40
#define REG_VERSION             0x42

#define MODE_LONG_RANGE_MODE    0x80
#define MODE_SLEEP              0x00
#define MODE_STDBY              0x01
#define MODE_TX                 0x03
#define MODE_RX_CONTINUOUS      0x05
#define IRQ_TX_DONE_MASK        0x08
#define IRQ_RX_DONE_MASK        0x40
#define IRQ_PAYLOAD_CRC_ERR     0x20

EspNowMesh mesh;
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
vers_accel::Accel accel;

char bridgeTag[12] = "V-Brg-0000";
vers_gps::Gps gps;                                   // optional ATGM336H on J9 (common/VersGps.h)
uint16_t loraSeqCounter = 1;
uint32_t lastNormalLoraRelayMs = 0;
uint32_t lastMqttReconnectMs = 0;
bool loraReady = false;
bool hasMpu = false;

vers_sec::Sealer   sealer;
vers_sec::Verifier verifier;

bool     gwActive = (GATEWAY_ROLE == GW_ROLE_PRIMARY);
uint32_t lastPrimaryHbMs = 0;           // backup: last heartbeat heard from a primary
uint32_t lastOwnHbMs = 0;
uint32_t lastHostAliveMs = 0;           // last PI_HB / PI_ACK from the Pi (or MQTT connected)
uint32_t failovers = 0;

// Store-and-forward of backend-bound alerts until the Pi confirms publication (PI_ACK:<id>).
struct PendingAlert {
    bool     used;
    uint32_t id;
    uint32_t lastTxMs;
    uint8_t  tries;
    char     topic[48];
    char     json[448];
};
PendingAlert pending[PENDING_SLOTS];
uint32_t nextAckId = 1;
uint32_t acked = 0, dropped = 0;

// Sustained vibration state (eliminates single-tap false positives)
uint32_t seismicHitsMs[SEISMIC_MIN_HITS] = {0};
uint8_t  seismicHitIdx = 0;
uint32_t seismicLatchUntilMs = 0;
uint32_t lastMpuPollMs = 0;
uint32_t lastBridgeTelemMs = 0;
float    peakAccelG = 1.0f;

struct BridgeDupEntry {
    uint8_t  mac[6];
    uint16_t seq;
    bool     used;
};
BridgeDupEntry bridgeDup[BRIDGE_DUP_CACHE_SIZE];
size_t bridgeDupCursor = 0;

bool isBridgeDup(const uint8_t mac[6], uint16_t seq) {
    for (size_t i = 0; i < BRIDGE_DUP_CACHE_SIZE; ++i) {
        if (bridgeDup[i].used && bridgeDup[i].seq == seq && memcmp(bridgeDup[i].mac, mac, 6) == 0) {
            return true;
        }
    }
    return false;
}

void markBridgeDup(const uint8_t mac[6], uint16_t seq) {
    memcpy(bridgeDup[bridgeDupCursor].mac, mac, 6);
    bridgeDup[bridgeDupCursor].seq = seq;
    bridgeDup[bridgeDupCursor].used = true;
    bridgeDupCursor = (bridgeDupCursor + 1) % BRIDGE_DUP_CACHE_SIZE;
}

// --- Ra-02 (SX1278) Low-Level SPI ---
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
    uint8_t ver = loraReadReg(REG_VERSION);
    if (ver != 0x12) {
        Serial.printf("[LORA] Unexpected Ra-02 (SX1278) version=0x%02X (expected 0x12)\n", ver);
        return false;
    }

    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_SLEEP);
    delay(5);

    // 433.0 MHz: frf = (433e6 * 2^19) / 32e6 = 0x6C4000
    loraWriteReg(REG_FRF_MSB, 0x6C);
    loraWriteReg(REG_FRF_MID, 0x40);
    loraWriteReg(REG_FRF_LSB, 0x00);

    loraWriteReg(REG_PA_CONFIG, 0x8F);        // PA_BOOST +20dBm
    loraWriteReg(REG_MODEM_CONFIG_1, 0x72);   // BW=125kHz, CR=4/5, Explicit Header
    loraWriteReg(REG_MODEM_CONFIG_2, 0xA4);   // SF10, TxContinuous=0, RxPayloadCrcOn=1
    loraWriteReg(REG_MODEM_CONFIG_3, 0x04);   // AgcAutoOn=1
    loraWriteReg(REG_SYNC_WORD, VERS_LORA_SYNC_WORD);
    loraWriteReg(REG_FIFO_TX_BASE_ADDR, 0x00);
    loraWriteReg(REG_FIFO_RX_BASE_ADDR, 0x00);
    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_RX_CONTINUOUS);
    return true;
}

bool sendOverLoRa(const uint8_t originMac[6], uint16_t seq, const uint8_t* body, size_t bodyLen) {
    if (!loraReady) return false;
    uint8_t frame[sizeof(LoRaEnvelopeHeader) + LORA_MAX_BODY + 2];
    size_t frameLen = encodeLoRaEnvelope(originMac, seq, body, bodyLen, frame, sizeof(frame));
    if (frameLen == 0) return false;

    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_STDBY);
    loraWriteReg(REG_FIFO_ADDR_PTR, 0x00);
    for (size_t i = 0; i < frameLen; ++i) {
        loraWriteReg(REG_FIFO, frame[i]);
    }
    loraWriteReg(REG_IRQ_FLAGS, 0xFF);
    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_TX);

    uint32_t t0 = millis();
    while ((loraReadReg(REG_IRQ_FLAGS) & IRQ_TX_DONE_MASK) == 0) {
        if (millis() - t0 > 2000) break;
        delay(2);
    }
    loraWriteReg(REG_IRQ_FLAGS, 0xFF);
    loraWriteReg(REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_RX_CONTINUOUS);
    return true;
}

bool hostAlive() {
#if ENABLE_MQTT_GATEWAY
    if (mqtt.connected()) return true;
#endif
    return lastHostAliveMs != 0 && millis() - lastHostAliveMs < HOST_ALIVE_MS;
}

// Seal a frame this bridge originates and send the same signed bytes over the mesh and LoRa.
void broadcastOwn(const uint8_t* payload, size_t len, bool overLoRa = true) {
    uint8_t frame[LORA_MAX_BODY];
    const size_t n = sealer.seal(payload, len, frame, sizeof(frame));
    if (!n) return;
    mesh.sendBroadcast(frame, n);
    if (overLoRa) sendOverLoRa(mesh.selfMac(), loraSeqCounter++, frame, n);
}

void onBackendAck(uint32_t id) {
    for (auto& p : pending) {
        if (p.used && p.id == id) {
            p.used = false;
            ++acked;
            return;
        }
    }
}

void writeBackend(const char* topic, const char* json, uint32_t ackId) {
#if ENABLE_MQTT_GATEWAY
    if (mqtt.connected() && mqtt.publish(topic, json)) {
        if (ackId) onBackendAck(ackId);
    }
#endif
#if ENABLE_SERIAL_PI_BRIDGE
    Serial.print("PI_MQTT:{\"topic\":\"");
    Serial.print(topic);
    Serial.print("\",\"ack\":");
    Serial.print(ackId);
    Serial.print(",\"payload\":");
    Serial.print(json);
    Serial.println("}");
#endif
}

// Critical messages are queued until acknowledged; routine telemetry is fire-and-forget.
void deliverToBackend(const char* topic, JsonDocument& doc, bool critical) {
    if (!gwActive) return;
    char json[448];
    if (serializeJson(doc, json, sizeof(json)) >= sizeof(json) - 1) {
        Serial.println("[GW] JSON too large, not delivered");
        return;
    }
    if (!critical) {
        writeBackend(topic, json, 0);
        return;
    }
    PendingAlert* slot = nullptr;
    for (auto& p : pending) if (!p.used) { slot = &p; break; }
    if (!slot) {                                  // queue full: overwrite the oldest
        slot = &pending[0];
        for (auto& p : pending) if (p.lastTxMs < slot->lastTxMs) slot = &p;
        ++dropped;
    }
    slot->used = true;
    slot->id = nextAckId++;
    slot->tries = 1;
    slot->lastTxMs = millis();
    strncpy(slot->topic, topic, sizeof(slot->topic) - 1);
    slot->topic[sizeof(slot->topic) - 1] = 0;
    strncpy(slot->json, json, sizeof(slot->json) - 1);
    slot->json[sizeof(slot->json) - 1] = 0;
    writeBackend(slot->topic, slot->json, slot->id);
}

void retryPending() {
    if (!gwActive) return;
    const uint32_t now = millis();
    for (auto& p : pending) {
        if (!p.used || now - p.lastTxMs < ACK_RETRY_MS) continue;
        if (!hostAlive()) continue;               // host down: hold the message (store-and-forward)
        if (p.tries >= ACK_MAX_TRIES) { p.used = false; ++dropped; continue; }
        ++p.tries;
        p.lastTxMs = now;
        writeBackend(p.topic, p.json, p.id);
    }
}

void emitGatewayStatus(const char* event, uint32_t recoveryMs) {
    JsonDocument doc;
    doc["id"] = bridgeTag;
    doc["event"] = event;
    doc["role"] = GATEWAY_ROLE == GW_ROLE_PRIMARY ? "primary" : GATEWAY_ROLE == GW_ROLE_BACKUP ? "backup" : "extender";
    doc["active"] = gwActive;
    doc["host_ok"] = hostAlive();
    doc["recovery_ms"] = recoveryMs;
    doc["failovers"] = failovers;
    doc["pending"] = [] { int n = 0; for (auto& p : pending) n += p.used; return n; }();
    doc["acked"] = acked;
    doc["auth_rejected"] = verifier.stats().badTag + verifier.stats().tooShort;
    doc["uptime_s"] = millis() / 1000;
    char topic[48];
    snprintf(topic, sizeof(topic), "vers/gateway/%s", bridgeTag);
    char json[448];
    serializeJson(doc, json, sizeof(json));
    if (gwActive || strcmp(event, "standby") == 0) writeBackend(topic, json, 0);
}

void gatewayTick() {
    const uint32_t now = millis();
    if (GATEWAY_ROLE == GW_ROLE_PRIMARY && now - lastOwnHbMs >= GW_HEARTBEAT_MS) {
        lastOwnHbMs = now;
        VersGwHeartbeat hb{};
        hb.msgType = VERS_MSG_GW_HEARTBEAT;
        memcpy(hb.nodeTag, bridgeTag, sizeof(hb.nodeTag));
        hb.role = GW_ROLE_PRIMARY;
        hb.active = 1;
        hb.hostOk = hostAlive();
        hb.uptimeS = now / 1000;
        broadcastOwn(reinterpret_cast<const uint8_t*>(&hb), sizeof(hb), false);   // mesh only
    }
    if (GATEWAY_ROLE == GW_ROLE_BACKUP && !gwActive && now - lastPrimaryHbMs >= GW_FAILOVER_MS) {
        gwActive = true;
        ++failovers;
        const uint32_t recovery = lastPrimaryHbMs ? now - lastPrimaryHbMs : 0;
        Serial.printf("[GW] primary silent for %lu ms -> BACKUP ACTIVE\n", static_cast<unsigned long>(recovery));
        emitGatewayStatus("failover", recovery);
    }
}

void onPrimaryHeartbeat(const VersGwHeartbeat& hb) {
    if (GATEWAY_ROLE != GW_ROLE_BACKUP) return;
    lastPrimaryHbMs = millis();
    if (gwActive && hb.hostOk) {                  // primary is back and has its host: hand over
        emitGatewayStatus("standby", 0);
        gwActive = false;
        Serial.println("[GW] primary back -> BACKUP STANDBY");
    }
}

void emitBackendJson(const uint8_t* data, size_t len, const uint8_t origin[6], uint32_t ctr) {
#if !(ENABLE_MQTT_GATEWAY || ENABLE_SERIAL_PI_BRIDGE)
    (void)data;
    (void)len;
    return;
#else
    if (len < 1) return;
    JsonDocument doc;
    char topic[64];

    if (data[0] == VERS_MSG_HOME_TELEMETRY && len >= sizeof(VersHomeTelemetry)) {
        VersHomeTelemetry h{};
        memcpy(&h, data, sizeof(h));
        doc["id"] = h.nodeTag;
        doc["battery"] = h.battPct;

        JsonObject sensors = doc["sensors"].to<JsonObject>();
        const float hum = constrain(h.humPct_x10 / 10.0f, 1.0f, 99.0f);
        const int gasScaled = constrain(static_cast<int>(h.gasRaw / 50), 0, 499);
        sensors["temperature"] = h.tempC_x10 / 10.0f;
        sensors["humidity"]    = hum;
        sensors["gas"]         = gasScaled;
        sensors["gas_raw"]     = h.gasRaw;
        sensors["fire"]        = (h.hazardMask & HAZARD_FIRE) ? 1 : 0;
        sensors["flood"]       = (h.hazardMask & HAZARD_FLOOD) ? 1 : 0;
        sensors["earthquake"]  = (h.hazardMask & HAZARD_SEISMIC) ? 1 : 0;
        sensors["sos"]         = (h.hazardMask & HAZARD_SOS_BTN) ? 1 : 0;
        sensors["manual_sos"]  = (h.hazardMask & HAZARD_SOS_BTN) ? 1 : 0;
        sensors["accel_g"]     = h.accelG_x100 / 100.0f;
        sensors["risk_score"]  = h.riskScore;
        sensors["batt_mv"]     = h.battMv;
        snprintf(topic, sizeof(topic), "vers/data/%s", h.nodeTag);
    } else if (data[0] == VERS_MSG_ENV_TELEMETRY && len >= sizeof(VersEnvTelemetry)) {
        VersEnvTelemetry e{};
        memcpy(&e, data, sizeof(e));
        doc["id"] = e.nodeTag;
        doc["battery"] = e.battPct;

        JsonObject sensors = doc["sensors"].to<JsonObject>();
        sensors["humidity"]   = 50; // Nominal value so m700 calculate_risk() does not flag missing/0% fault
        sensors["flood"]      = (e.hazardMask & HAZARD_FLOOD) ? 1 : 0;
        sensors["earthquake"] = (e.hazardMask & HAZARD_LANDSLIDE) ? 1 : 0;
        sensors["water_cm"]   = e.waterCm_x10 / 10.0f;
        sensors["soil_pct"]   = e.soilPct_x10 / 10.0f;
        sensors["tilt_deg"]   = e.tiltDeg_x10 / 10.0f;
        sensors["rise_cm_min"] = e.riseCmMin_x10 / 10.0f;
        sensors["batt_mv"]     = e.battMv;
        if (e.etaWarnS != 0xFFFF) sensors["eta_warning_s"] = e.etaWarnS;
        snprintf(topic, sizeof(topic), "vers/data/%s", e.nodeTag);
    } else if (data[0] == VERS_MSG_ALERT_BROADCAST && len >= sizeof(VersAlertPacket)) {
        VersAlertPacket a{};
        memcpy(&a, data, sizeof(a));
        doc["id"] = a.nodeTag;
        doc["battery"] = 100;

        JsonObject sensors = doc["sensors"].to<JsonObject>();
        sensors["humidity"]   = 50;
        sensors["fire"]       = (a.hazardMask & HAZARD_FIRE) ? 1 : 0;
        sensors["flood"]      = (a.hazardMask & HAZARD_FLOOD) ? 1 : 0;
        sensors["earthquake"] = (a.hazardMask & (HAZARD_SEISMIC | HAZARD_LANDSLIDE)) ? 1 : 0;
        sensors["sos"]        = (a.hazardMask & HAZARD_SOS_BTN) ? 1 : 0;
        sensors["manual_sos"] = (a.hazardMask & HAZARD_SOS_BTN) ? 1 : 0;
        doc["alert_reason"]   = a.reason;
        doc["alert_level"]    = a.alertLevel;
        snprintf(topic, sizeof(topic), "vers/data/%s", a.nodeTag);
    } else if (data[0] == VERS_MSG_NODE_LOCATION && len >= sizeof(VersNodeLocation)) {
        VersNodeLocation l{};
        memcpy(&l, data, sizeof(l));
        char tag[13];
        memcpy(tag, l.nodeTag, 12);
        tag[12] = 0;
        doc["id"] = tag;
        doc["lat"] = serialized(String(l.latE6 / 1e6, 6));
        doc["lon"] = serialized(String(l.lonE6 / 1e6, 6));
        doc["source"] = l.source == vers_gps::SRC_MANUAL ? "manual" : "gps";
        if (l.source != vers_gps::SRC_MANUAL) {
            doc["sats"] = l.sats;
            doc["hdop"] = l.hdop_x10 / 10.0f;
        }
        snprintf(topic, sizeof(topic), "vers/location/%s", tag);
    } else {
        return;
    }

    // provenance for server-side de-duplication and timing analysis
    char originStr[18];
    EspNowMesh::macToString(origin, originStr, sizeof(originStr));
    doc["origin"] = originStr;
    doc["msg_ctr"] = ctr;
    doc["gw"] = bridgeTag;
    doc["gw_rx_ms"] = millis();
    const bool telemetry = data[0] == VERS_MSG_HOME_TELEMETRY || data[0] == VERS_MSG_ENV_TELEMETRY;
    const bool critical = data[0] == VERS_MSG_ALERT_BROADCAST
                       || data[0] == VERS_MSG_NODE_LOCATION      // rare and wanted: use the ACK queue
                       || (telemetry && data[13] >= ALERT_WARNING);
    deliverToBackend(topic, doc, critical);
#endif
}

void pollLoRaRx() {
    if (!loraReady) return;
    uint8_t irq = loraReadReg(REG_IRQ_FLAGS);
    if ((irq & IRQ_RX_DONE_MASK) == 0) return;

    loraWriteReg(REG_IRQ_FLAGS, 0xFF);
    if (irq & IRQ_PAYLOAD_CRC_ERR) return;

    uint8_t rxLen = loraReadReg(REG_RX_NB_BYTES);
    uint8_t fifoAddr = loraReadReg(REG_FIFO_RX_CURRENT);
    loraWriteReg(REG_FIFO_ADDR_PTR, fifoAddr);

    uint8_t buf[128];
    if (rxLen > sizeof(buf)) rxLen = sizeof(buf);
    for (uint8_t i = 0; i < rxLen; ++i) {
        buf[i] = loraReadReg(REG_FIFO);
    }

    LoRaEnvelopeHeader hdr{};
    uint8_t body[LORA_MAX_BODY];
    if (!decodeLoRaEnvelope(buf, rxLen, hdr, body, sizeof(body))) {
        return;
    }
    if (isBridgeDup(hdr.originMac, hdr.seqNum)) {
        return;
    }
    markBridgeDup(hdr.originMac, hdr.seqNum);

    size_t innerLen = 0;
    uint8_t origin[6];
    uint32_t ctr = 0;
    const vers_sec::Verdict v = verifier.verify(body, hdr.bodyLen, innerLen, origin, ctr);
    if (v != vers_sec::Verdict::OK) {
        if (v != vers_sec::Verdict::REPLAY) Serial.printf("[AUTH] LoRa frame rejected: %s\n", vers_sec::verdictName(v));
        return;
    }
    Serial.printf("[BRIDGE LoRa->Mesh] %u bytes ctr=%lu\n", hdr.bodyLen, static_cast<unsigned long>(ctr));
    mesh.sendBroadcast(body, hdr.bodyLen);                 // forward the signed frame unchanged
    emitBackendJson(body, innerLen, origin, ctr);
}

void onMeshRx(const uint8_t* srcMac, const uint8_t* raw, size_t rawLen, uint8_t hops, bool isBroadcast) {
    if (rawLen < 1 || rawLen > LORA_MAX_BODY) return;
    size_t len = 0;
    uint8_t origin[6];
    uint32_t ctr = 0;
    const vers_sec::Verdict v = verifier.verify(raw, rawLen, len, origin, ctr);
    if (v != vers_sec::Verdict::OK) {
        if (v != vers_sec::Verdict::REPLAY) Serial.printf("[AUTH] mesh frame rejected: %s\n", vers_sec::verdictName(v));
        return;
    }
    const uint8_t* data = raw;
    if (data[0] == VERS_MSG_GW_HEARTBEAT && len >= sizeof(VersGwHeartbeat)) {
        VersGwHeartbeat hb{};
        memcpy(&hb, data, sizeof(hb));
        onPrimaryHeartbeat(hb);
        return;                                       // gateway control traffic stays on the mesh
    }

    emitBackendJson(data, len, origin, ctr);

    bool isCritical = false;
    if (data[0] == VERS_MSG_ALERT_BROADCAST) {
        isCritical = true;
    } else if (data[0] == VERS_MSG_HOME_TELEMETRY && len >= sizeof(VersHomeTelemetry)) {
        isCritical = (data[13] >= ALERT_WARNING); // alertLevel offset
    }

    const uint32_t now = millis();
    if (isCritical || (now - lastNormalLoraRelayMs >= LORA_NORMAL_RELAY_MS)) {
        if (!isCritical) lastNormalLoraRelayMs = now;
        const uint16_t seq = loraSeqCounter++;
        markBridgeDup(srcMac, seq);
        sendOverLoRa(srcMac, seq, raw, rawLen);          // signed frame, unchanged
        Serial.printf("[BRIDGE Mesh->LoRa] %s %u bytes (hops=%u)\n",
                      isCritical ? "CRITICAL" : "TELEM", static_cast<unsigned>(len), hops);
    }
}

void handleBackendCommandJson(const char* topic, const uint8_t* payload, size_t length) {
    JsonDocument doc;
    if (deserializeJson(doc, payload, length) != DeserializationError::Ok) return;

    const char* action = doc["action"] | "";
    if (strcmp(action, "CLEAR_BROADCAST") == 0) {
        VersCmdPacket cmd{};
        cmd.msgType = VERS_MSG_CMD;
        strncpy(cmd.targetTag, "ALL", sizeof(cmd.targetTag) - 1);
        cmd.cmdCode = CMD_CLEAR_ALERT;
        broadcastOwn(reinterpret_cast<const uint8_t*>(&cmd), sizeof(cmd));
        return;
    }

    // Standard m700 /api/broadcast payload: {"title":"VERS BROADCAST","message":"...","level":1..3}
    const char* message = doc["message"] | "";
    if (strlen(message) > 0) {
        VersAlertPacket ap{};
        ap.msgType = VERS_MSG_ALERT_BROADCAST;
        strncpy(ap.nodeTag, "BARANGAY", sizeof(ap.nodeTag) - 1);
        int lvl = doc["level"] | 1;
        ap.alertLevel = static_cast<uint8_t>(constrain(lvl, 1, 3));
        ap.hazardMask = HAZARD_NONE;
        strncpy(ap.reason, message, sizeof(ap.reason) - 1);
        broadcastOwn(reinterpret_cast<const uint8_t*>(&ap), sizeof(ap));
        return;
    }

    // Legacy/direct command fallback: {"target":"ALL","cmd":0..3}
    if (!doc["cmd"].isNull()) {
        VersCmdPacket cmd{};
        cmd.msgType = VERS_MSG_CMD;
        const char* target = doc["target"] | "ALL";
        if (topic && strncmp(topic, "vers/cmd/", 9) == 0 && strcmp(topic, "vers/cmd/all") != 0) {
            target = topic + 9;
        }
        strncpy(cmd.targetTag, target, sizeof(cmd.targetTag) - 1);
        cmd.cmdCode = doc["cmd"] | CMD_CLEAR_ALERT;
        broadcastOwn(reinterpret_cast<const uint8_t*>(&cmd), sizeof(cmd));
    }
}

#if ENABLE_MQTT_GATEWAY
void onMqttMessage(char* topic, byte* payload, unsigned int length) {
    handleBackendCommandJson(topic, payload, length);
}
#endif

#if ENABLE_SERIAL_PI_BRIDGE
void pollSerialPiCommands() {
    static char lineBuf[320];
    static size_t lineIdx = 0;
    while (Serial.available()) {
        char c = static_cast<char>(Serial.read());
        if (c == '\n' || c == '\r') {
            if (lineIdx > 0) {
                lineBuf[lineIdx] = '\0';
                if (strncmp(lineBuf, "PI_ACK:", 7) == 0) {
                    lastHostAliveMs = millis();
                    onBackendAck(strtoul(lineBuf + 7, nullptr, 10));
                } else if (strncmp(lineBuf, "PI_HB", 5) == 0) {
                    lastHostAliveMs = millis();
                } else if (strncmp(lineBuf, "PI_CMD:", 7) == 0) {
                    lastHostAliveMs = millis();
                    const char* jsonPtr = lineBuf + 7;
                    handleBackendCommandJson("vers/cmd/all",
                                             reinterpret_cast<const uint8_t*>(jsonPtr),
                                             strlen(jsonPtr));
                }
                lineIdx = 0;
            }
        } else if (lineIdx < sizeof(lineBuf) - 1) {
            lineBuf[lineIdx++] = c;
        }
    }
}
#endif

void setup() {
    Serial.begin(115200);
    delay(200);
    memset(bridgeDup, 0, sizeof(bridgeDup));

#if ENABLE_MQTT_GATEWAY
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS, VERS_MESH_CHANNEL);
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 8000) delay(100);
    mqtt.setServer(MQTT_BROKER_IP, MQTT_PORT);
    mqtt.setBufferSize(512);
    mqtt.setCallback(onMqttMessage);
#endif

    mesh.onReceive(onMeshRx);
    if (!mesh.begin(VERS_MESH_NETWORK_NAME, VERS_MESH_CHANNEL, VERS_MESH_MAX_TTL)) {
        Serial.println("[BRIDGE V2] EspNowMesh init failed!");
        while (true) delay(1000);
    }
    makeNodeTag("V-Brg", mesh.selfMac(), bridgeTag);
    vers_sys::watchdogBegin();
    sealer.begin(mesh.selfMac());
    if (vers_sec::usingDefaultKey())
        Serial.println(F("[SEC] WARNING: public demo network key in use. Run tools/gen_netkey.py before deployment."));
    if (!vers_sec::selfTest())
        Serial.println(F("[SEC] ERROR: HMAC self-test failed."));
    vers_sys::banner("BRIDGE", bridgeTag, sealer);
    memset(pending, 0, sizeof(pending));
    Serial.printf("[GW] role=%s\n", GATEWAY_ROLE == GW_ROLE_PRIMARY ? "PRIMARY" : GATEWAY_ROLE == GW_ROLE_BACKUP ? "BACKUP" : "EXTENDER");
    loraReady = initSx1276();

    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
    Wire.setClock(400000);
    Wire.setTimeOut(50);
    hasMpu = accel.begin(Wire);
    vers_board::initBatterySense();
    pinMode(PIN_STATUS_LED, OUTPUT);
    digitalWrite(PIN_STATUS_LED, STATUS_LED_OFF);

    gps.begin();
    Serial.printf("[BRIDGE V2] %s online (LoRa=%s, accel=%s, ch=%u)\n",
                  bridgeTag, loraReady ? "OK" : "FAIL", accel.name(), VERS_MESH_CHANNEL);
}

// ---- own location (extender / receiver with the optional GPS, or -DVERS_NODE_LAT/LON) ----
static constexpr uint32_t LOCATION_PERIOD_MS = 6UL * 3600UL * 1000UL;
static constexpr uint32_t LOCATION_FIRST_MS  = 15000;
uint32_t lastLocationMs = 0;
bool locationSent = false;

void locationTick(uint32_t now) {
    if (!gps.poll() || !gps.fix().valid() || now < LOCATION_FIRST_MS) return;
    if (locationSent && now - lastLocationMs < LOCATION_PERIOD_MS) return;
    locationSent = true;
    lastLocationMs = now;
    const vers_gps::Fix& f = gps.fix();
    VersNodeLocation pkt{};
    pkt.msgType = VERS_MSG_NODE_LOCATION;
    memcpy(pkt.nodeTag, bridgeTag, sizeof(pkt.nodeTag));
    pkt.latE6 = f.latE6;
    pkt.lonE6 = f.lonE6;
    pkt.source = f.source;
    pkt.sats = f.sats;
    pkt.hdop_x10 = f.hdop_x10;
    broadcastOwn(reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
    emitBackendJson(reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt), mesh.selfMac(), sealer.lastCounter());
}

void pollBridgeSeismic() {
    if (!hasMpu) return;
    const uint32_t now = millis();
    if (now - lastMpuPollMs < 50) return; // 20 Hz seismic sampling
    lastMpuPollMs = now;

    const float accelG = accel.magnitude();
    if (accelG > peakAccelG) peakAccelG = accelG;

    const bool wasLatched = static_cast<int32_t>(now - seismicLatchUntilMs) < 0;
    if (fabsf(accelG - 1.0f) >= SEISMIC_JERK_G) {
        seismicHitsMs[seismicHitIdx] = now;
        seismicHitIdx = (seismicHitIdx + 1) % SEISMIC_MIN_HITS;

        uint8_t recentHits = 0;
        for (uint8_t i = 0; i < SEISMIC_MIN_HITS; ++i) {
            if (seismicHitsMs[i] > 0 && (now - seismicHitsMs[i]) <= SEISMIC_WINDOW_MS) {
                ++recentHits;
            }
        }
        if (recentHits >= SEISMIC_MIN_HITS) {
            seismicLatchUntilMs = now + SEISMIC_LATCH_MS;
            if (!wasLatched) {
                VersAlertPacket ap{};
                ap.msgType = VERS_MSG_ALERT_BROADCAST;
                memcpy(ap.nodeTag, bridgeTag, sizeof(ap.nodeTag));
                ap.alertLevel = ALERT_WARNING;
                ap.hazardMask = HAZARD_SEISMIC;
                snprintf(ap.reason, sizeof(ap.reason), "SEISMIC %.2fG", peakAccelG);

                broadcastOwn(reinterpret_cast<const uint8_t*>(&ap), sizeof(ap));
                emitBackendJson(reinterpret_cast<const uint8_t*>(&ap), sizeof(ap), mesh.selfMac(), sealer.lastCounter());
            }
        }
    }

    // Periodic bridge health/seismic heartbeat every 10s
    if (now - lastBridgeTelemMs >= 10000) {
        lastBridgeTelemMs = now;
        const bool isSeismic = static_cast<int32_t>(now - seismicLatchUntilMs) < 0;
        VersHomeTelemetry ht{};
        ht.msgType = VERS_MSG_HOME_TELEMETRY;
        memcpy(ht.nodeTag, bridgeTag, sizeof(ht.nodeTag));
        ht.alertLevel = isSeismic ? ALERT_WARNING : ALERT_NORMAL;
        ht.hazardMask = isSeismic ? HAZARD_SEISMIC : HAZARD_NONE;
        ht.tempC_x10 = 280;
        ht.humPct_x10 = 500;
        ht.gasRaw = 0;
        ht.accelG_x100 = static_cast<uint16_t>(peakAccelG * 100.0f);
        const float vb = vers_board::readBatteryVolts();   // 0 V on the USB-powered Pi receiver
        ht.battMv = static_cast<uint16_t>((vb < vers_board::VBAT_PRESENT_V ? 5.0f : vb) * 1000.0f);
        ht.battPct = vers_board::batteryPercent(vb);
        emitBackendJson(reinterpret_cast<const uint8_t*>(&ht), sizeof(ht), mesh.selfMac(), 0);
        emitGatewayStatus("heartbeat", 0);
        peakAccelG = 1.0f;
    }
}

void loop() {
    vers_sys::watchdogFeed();
    mesh.update();
    locationTick(millis());
    gatewayTick();
    retryPending();
    pollLoRaRx();
    pollBridgeSeismic();

#if ENABLE_SERIAL_PI_BRIDGE
    pollSerialPiCommands();
#endif

#if ENABLE_MQTT_GATEWAY
    if (WiFi.status() == WL_CONNECTED) {
        if (!mqtt.connected() && (millis() - lastMqttReconnectMs >= 5000)) {
            lastMqttReconnectMs = millis();
            if (mqtt.connect(bridgeTag)) {
                mqtt.subscribe("vers/cmd/+");
            }
        }
        mqtt.loop();
    }
#endif
}
