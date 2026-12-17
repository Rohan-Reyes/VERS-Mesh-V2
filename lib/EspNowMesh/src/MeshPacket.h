#pragma once

#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace espnow_mesh {

static constexpr uint16_t MESH_MAGIC          = 0x454D; // 'E','M'
static constexpr uint8_t  MESH_PROTO_VERSION  = 1;
static constexpr size_t   MESH_ESPNOW_MAX_LEN = 250;
static constexpr size_t   MESH_HEADER_SIZE    = 26;
static constexpr size_t   MESH_CRC_SIZE       = 2;
static constexpr size_t   MESH_MAX_PAYLOAD    = MESH_ESPNOW_MAX_LEN - MESH_HEADER_SIZE - MESH_CRC_SIZE; // 222 bytes
static constexpr uint8_t  MESH_DEFAULT_TTL    = 7;

static constexpr uint8_t  MESH_BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

enum PacketType : uint8_t {
    PKT_BEACON         = 0x01, // Periodic neighbor/route keepalive
    PKT_JOIN_REQ       = 0x02, // Fast-join discovery broadcast on boot
    PKT_JOIN_ACK       = 0x03, // Immediate neighbor response to JOIN_REQ
    PKT_DATA_UNICAST   = 0x10, // Routed unicast data payload
    PKT_DATA_BROADCAST = 0x11, // Mesh-wide flooded broadcast data payload
    PKT_DATA_ACK       = 0x12  // End-to-end application ACK
};

enum PacketFlags : uint8_t {
    FLAG_NONE    = 0x00,
    FLAG_ACK_REQ = 0x01
};

#pragma pack(push, 1)
struct MeshHeader {
    uint16_t magic;       // MESH_MAGIC (0x454D)
    uint8_t  version;     // MESH_PROTO_VERSION (1)
    uint8_t  type;        // PacketType
    uint32_t netId;       // Network ID hash (isolates separate meshes)
    uint8_t  srcMac[6];   // Original sender MAC
    uint8_t  dstMac[6];   // Final destination MAC (FF:FF:FF:FF:FF:FF = broadcast)
    uint16_t seqNum;      // Per-originator monotonic sequence number
    uint8_t  ttl;         // Remaining hops
    uint8_t  hopCount;    // Hops traversed so far (0 at originator)
    uint8_t  payloadLen;  // Payload length in bytes (0..MESH_MAX_PAYLOAD)
    uint8_t  flags;       // PacketFlags
};
#pragma pack(pop)

static_assert(sizeof(MeshHeader) == MESH_HEADER_SIZE, "MeshHeader must be 26 bytes packed");

struct MeshFrame {
    MeshHeader header;
    uint8_t    payload[MESH_MAX_PAYLOAD];
    uint16_t   crc16;
};

inline bool macEquals(const uint8_t* a, const uint8_t* b) {
    return memcmp(a, b, 6) == 0;
}

inline bool isBroadcastMac(const uint8_t* mac) {
    return macEquals(mac, MESH_BROADCAST_MAC);
}

inline bool isZeroMac(const uint8_t* mac) {
    static const uint8_t zero[6] = {0, 0, 0, 0, 0, 0};
    return macEquals(mac, zero);
}

// FNV-1a 32-bit hash for converting a human-readable network name into netId
inline uint32_t computeNetworkId(const char* networkName) {
    uint32_t hash = 2166136261u;
    if (!networkName) return hash;
    for (size_t i = 0; networkName[i] != '\0'; ++i) {
        hash ^= static_cast<uint8_t>(networkName[i]);
        hash *= 16777619u;
    }
    return hash;
}

// CRC-16/CCITT-FALSE
inline uint16_t computeCrc16(const uint8_t* data, size_t len) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint16_t>(data[i]) << 8;
        for (uint8_t b = 0; b < 8; ++b) {
            if (crc & 0x8000) {
                crc = static_cast<uint16_t>((crc << 1) ^ 0x1021);
            } else {
                crc = static_cast<uint16_t>(crc << 1);
            }
        }
    }
    return crc;
}

// Serialize a MeshFrame into a flat wire buffer (max 250 bytes). Returns total byte length, or 0 on error.
inline size_t encodeMeshFrame(const MeshFrame& frame, uint8_t* outBuf, size_t outMaxLen) {
    if (!outBuf || frame.header.payloadLen > MESH_MAX_PAYLOAD) {
        return 0;
    }
    const size_t bodyLen = MESH_HEADER_SIZE + frame.header.payloadLen;
    const size_t totalLen = bodyLen + MESH_CRC_SIZE;
    if (outMaxLen < totalLen || totalLen > MESH_ESPNOW_MAX_LEN) {
        return 0;
    }

    memcpy(outBuf, &frame.header, MESH_HEADER_SIZE);
    if (frame.header.payloadLen > 0) {
        memcpy(outBuf + MESH_HEADER_SIZE, frame.payload, frame.header.payloadLen);
    }

    const uint16_t crc = computeCrc16(outBuf, bodyLen);
    memcpy(outBuf + bodyLen, &crc, MESH_CRC_SIZE);
    return totalLen;
}

// Deserialize and validate a wire buffer into MeshFrame. Returns true if valid magic, version, netId, and CRC.
inline bool decodeMeshFrame(const uint8_t* inBuf, size_t inLen, uint32_t expectedNetId, MeshFrame& outFrame) {
    if (!inBuf || inLen < (MESH_HEADER_SIZE + MESH_CRC_SIZE) || inLen > MESH_ESPNOW_MAX_LEN) {
        return false;
    }

    memcpy(&outFrame.header, inBuf, MESH_HEADER_SIZE);

    if (outFrame.header.magic != MESH_MAGIC) {
        return false;
    }
    if (outFrame.header.version != MESH_PROTO_VERSION) {
        return false;
    }
    if (outFrame.header.netId != expectedNetId) {
        return false;
    }
    if (outFrame.header.payloadLen > MESH_MAX_PAYLOAD) {
        return false;
    }

    const size_t bodyLen = MESH_HEADER_SIZE + outFrame.header.payloadLen;
    if (inLen != bodyLen + MESH_CRC_SIZE) {
        return false;
    }

    uint16_t wireCrc = 0;
    memcpy(&wireCrc, inBuf + bodyLen, MESH_CRC_SIZE);
    const uint16_t calcCrc = computeCrc16(inBuf, bodyLen);
    if (wireCrc != calcCrc) {
        return false;
    }

    if (outFrame.header.payloadLen > 0) {
        memcpy(outFrame.payload, inBuf + MESH_HEADER_SIZE, outFrame.header.payloadLen);
    }
    outFrame.crc16 = wireCrc;
    return true;
}

} // namespace espnow_mesh
