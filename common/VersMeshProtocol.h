#pragma once

#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "MeshPacket.h"

namespace vers_v2 {

static constexpr const char* VERS_FW_VERSION        = "2.3.0";   // bump on every firmware change; printed at boot
static constexpr const char* VERS_MESH_NETWORK_NAME = "VERS_BARANGAY_MESH_V2";
static constexpr uint8_t     VERS_MESH_CHANNEL      = 1;
static constexpr uint8_t     VERS_MESH_MAX_TTL      = 7;

// LoRa RF parameters (matching EnvironmentNode SX1276 @ 433 MHz)
static constexpr float   VERS_LORA_FREQ_MHZ  = 433.0f;
static constexpr float   VERS_LORA_BW_KHZ    = 125.0f;
static constexpr uint8_t VERS_LORA_SF        = 10;
static constexpr uint8_t VERS_LORA_SYNC_WORD = 0x12;

enum VersMsgType : uint8_t {
    VERS_MSG_HOME_TELEMETRY  = 0x20,
    VERS_MSG_ENV_TELEMETRY   = 0x21,
    VERS_MSG_ALERT_BROADCAST = 0x22,
    VERS_MSG_CMD             = 0x23,
    VERS_MSG_GW_HEARTBEAT    = 0x24,  // gateway failover: primary announces it is alive
    VERS_MSG_NODE_LOCATION   = 0x25   // node position (GPS fix or install-time coordinates)
};

enum VersGatewayRole : uint8_t {
    GW_ROLE_NONE    = 0,   // LoRa extender: relays only, never talks to the backend
    GW_ROLE_PRIMARY = 1,   // normal path to the backend (Pi receiver)
    GW_ROLE_BACKUP  = 2    // takes over when the primary heartbeat stops
};

enum VersAlertLevel : uint8_t {
    ALERT_NORMAL   = 0,
    ALERT_WARNING  = 1,
    ALERT_CRITICAL = 2,
    ALERT_SOS      = 3
};

enum VersHazardBits : uint8_t {
    HAZARD_NONE      = 0x00,
    HAZARD_FIRE      = 0x01,
    HAZARD_GAS       = 0x02,
    HAZARD_SEISMIC   = 0x04,
    HAZARD_FLOOD     = 0x08,
    HAZARD_LANDSLIDE = 0x10,
    HAZARD_SOS_BTN   = 0x20
};

enum VersCmdCode : uint8_t {
    CMD_CLEAR_ALERT  = 0,
    CMD_MUTE_BUZZER  = 1,
    CMD_UNMUTE_BUZZER= 2,
    CMD_EVACUATE     = 3
};

#pragma pack(push, 1)
struct VersHomeTelemetry {
    uint8_t  msgType;      // VERS_MSG_HOME_TELEMETRY
    char     nodeTag[12];  // e.g. "V-Home-A1B2"
    uint8_t  alertLevel;   // VersAlertLevel
    uint8_t  hazardMask;   // VersHazardBits
    int16_t  tempC_x10;    // Temperature in 0.1 C
    uint16_t humPct_x10;   // Humidity in 0.1 %
    uint16_t gasRaw;       // gas/smoke raw ADC (0 on the NSTF demo: no gas sensor fitted)
    uint16_t accelG_x100;  // Seismic accel magnitude * 100
    uint16_t battMv;       // Battery mV
    uint8_t  battPct;      // 0..100 %
    uint8_t  riskScore;    // 0..100 fused fire-risk score (common/VersRisk.h)
}; // 27 bytes

struct VersEnvTelemetry {
    uint8_t  msgType;      // VERS_MSG_ENV_TELEMETRY
    char     nodeTag[12];  // e.g. "V-Env-C3D4"
    uint8_t  alertLevel;   // VersAlertLevel
    uint8_t  hazardMask;   // VersHazardBits
    int16_t  waterCm_x10;  // Water depth in 0.1 cm
    uint16_t soilPct_x10;  // Soil moisture in 0.1 %
    int16_t  tiltDeg_x10;  // Slope tilt delta in 0.1 deg
    uint16_t battMv;       // Battery mV
    uint8_t  battPct;      // 0..100 %
    int16_t  riseCmMin_x10;// Water rate of rise, 0.1 cm/min (negative = falling)
    uint16_t etaWarnS;     // Estimated seconds until the flood WARNING depth (0xFFFF = not rising)
}; // 28 bytes

struct VersAlertPacket {
    uint8_t  msgType;      // VERS_MSG_ALERT_BROADCAST
    char     nodeTag[12];  // Origin node tag
    uint8_t  alertLevel;   // VersAlertLevel
    uint8_t  hazardMask;   // VersHazardBits
    char     reason[28];   // Short human-readable alert reason
}; // 43 bytes

struct VersGwHeartbeat {
    uint8_t  msgType;      // VERS_MSG_GW_HEARTBEAT
    char     nodeTag[12];  // gateway tag
    uint8_t  role;         // VersGatewayRole
    uint8_t  active;       // 1 = currently forwarding to the backend
    uint8_t  hostOk;       // 1 = backend host (Pi / MQTT) acknowledged recently
    uint32_t uptimeS;
}; // 20 bytes

struct VersNodeLocation {
    uint8_t  msgType;      // VERS_MSG_NODE_LOCATION
    char     nodeTag[12];
    int32_t  latE6;        // degrees * 1e6 (WGS84)
    int32_t  lonE6;
    uint8_t  source;       // vers_gps::Source: 1 manual, 2 GPS (this boot), 3 GPS (stored)
    uint8_t  sats;         // satellites used (0 for manual)
    uint8_t  hdop_x10;     // HDOP * 10 (0 for manual)
}; // 24 bytes

struct VersCmdPacket {
    uint8_t  msgType;      // VERS_MSG_CMD
    char     targetTag[12];// "ALL" or specific nodeTag
    uint8_t  cmdCode;      // VersCmdCode
}; // 14 bytes

// Lightweight LoRa wrapper (adds magic + origin MAC + seq + CRC16 for LoRa link integrity)
static constexpr uint16_t LORA_ENV_MAGIC = 0x564C; // 'V','L'
static constexpr size_t   LORA_MAX_BODY  = 72;     // largest payload (43) + auth trailer (18), with headroom

struct LoRaEnvelopeHeader {
    uint16_t magic;        // LORA_ENV_MAGIC
    uint8_t  originMac[6]; // Originator MAC (or synthetic MAC)
    uint16_t seqNum;       // Monotonic sequence for deduplication
    uint8_t  bodyLen;      // Length of Vers* payload
}; // 11 bytes
#pragma pack(pop)

// Helper: generate default node tag from ESP32 MAC, e.g. "V-Home-A1B2"
inline void makeNodeTag(const char* prefix, const uint8_t mac[6], char outTag[12]) {
    memset(outTag, 0, 12);
    snprintf(outTag, 12, "%s-%02X%02X", prefix, mac[4], mac[5]);
}

// Encode a Vers* payload into a LoRa frame (Header + Body + CRC16). Returns total bytes, or 0 on error.
inline size_t encodeLoRaEnvelope(const uint8_t originMac[6], uint16_t seqNum,
                                 const uint8_t* body, size_t bodyLen,
                                 uint8_t* outBuf, size_t outMax) {
    if (!body || bodyLen == 0 || bodyLen > LORA_MAX_BODY) return 0;
    const size_t totalLen = sizeof(LoRaEnvelopeHeader) + bodyLen + 2;
    if (!outBuf || outMax < totalLen) return 0;

    LoRaEnvelopeHeader hdr{};
    hdr.magic = LORA_ENV_MAGIC;
    memcpy(hdr.originMac, originMac, 6);
    hdr.seqNum = seqNum;
    hdr.bodyLen = static_cast<uint8_t>(bodyLen);

    memcpy(outBuf, &hdr, sizeof(hdr));
    memcpy(outBuf + sizeof(hdr), body, bodyLen);

    const uint16_t crc = espnow_mesh::computeCrc16(outBuf, sizeof(hdr) + bodyLen);
    memcpy(outBuf + sizeof(hdr) + bodyLen, &crc, 2);
    return totalLen;
}

// Decode and verify a LoRa frame. Returns true if valid magic & CRC16.
inline bool decodeLoRaEnvelope(const uint8_t* inBuf, size_t inLen,
                               LoRaEnvelopeHeader& outHdr,
                               uint8_t* outBody, size_t outBodyMax) {
    if (!inBuf || inLen < sizeof(LoRaEnvelopeHeader) + 3) return false;
    memcpy(&outHdr, inBuf, sizeof(LoRaEnvelopeHeader));
    if (outHdr.magic != LORA_ENV_MAGIC) return false;
    if (outHdr.bodyLen == 0 || outHdr.bodyLen > LORA_MAX_BODY || outHdr.bodyLen > outBodyMax) return false;
    if (inLen != sizeof(LoRaEnvelopeHeader) + outHdr.bodyLen + 2) return false;

    const size_t checkLen = sizeof(LoRaEnvelopeHeader) + outHdr.bodyLen;
    uint16_t wireCrc = 0;
    memcpy(&wireCrc, inBuf + checkLen, 2);
    if (wireCrc != espnow_mesh::computeCrc16(inBuf, checkLen)) return false;

    memcpy(outBody, inBuf + sizeof(LoRaEnvelopeHeader), outHdr.bodyLen);
    return true;
}

} // namespace vers_v2
