#pragma once

#include "MeshPacket.h"
#include <stdint.h>
#include <stddef.h>

namespace espnow_mesh {

static constexpr size_t   MESH_MAX_NEIGHBORS   = 19;     // ESP-NOW max 20 peers; 1 reserved for broadcast
static constexpr size_t   MESH_MAX_ROUTES      = 64;     // Multi-hop known destinations (supports 50+ nodes)
static constexpr size_t   MESH_DUP_CACHE_SIZE  = 256;    // Recent (srcMac, seqNum) ring buffer for 50-node traffic
static constexpr uint32_t MESH_DUP_EXPIRE_MS   = 12000;  // 12s duplicate window
static constexpr uint32_t MESH_NEIGHBOR_TTL_MS = 30000;  // 30s neighbor timeout
static constexpr uint32_t MESH_ROUTE_TTL_MS    = 35000;  // 35s route timeout

struct NeighborEntry {
    uint8_t  mac[6];
    int8_t   rssi;
    uint32_t lastSeenMs;
    bool     active;
};

struct RouteEntry {
    uint8_t  destMac[6];
    uint8_t  nextHopMac[6];
    uint8_t  hopCount;
    int8_t   rssi;
    uint32_t lastSeenMs;
    bool     active;
};

struct DupEntry {
    uint8_t  srcMac[6];
    uint16_t seqNum;
    uint32_t seenMs;
    bool     active;
};

struct NeighborUpsertResult {
    bool isNew;
    bool evicted;
    uint8_t evictedMac[6];
};

class MeshRouter {
public:
    MeshRouter();

    void reset(const uint8_t* selfMac);

    // Duplicate suppression
    bool hasSeen(const uint8_t* srcMac, uint16_t seqNum, uint32_t nowMs) const;
    void markSeen(const uint8_t* srcMac, uint16_t seqNum, uint32_t nowMs);
    void clearSeenForNode(const uint8_t* srcMac);

    // Direct 1-hop neighbor table (maps to ESP-NOW peer list)
    NeighborUpsertResult upsertNeighbor(const uint8_t* mac, int8_t rssi, uint32_t nowMs);
    bool removeNeighbor(const uint8_t* mac);
    bool hasNeighbor(const uint8_t* mac) const;
    size_t pruneStaleNeighbors(uint32_t nowMs, uint8_t outRemovedMacs[][6], size_t maxOut);
    size_t neighborCount() const;
    const NeighborEntry* neighbors() const { return _neighbors; }

    // Multi-hop routing table
    void updateRoute(const uint8_t* destMac, const uint8_t* nextHopMac,
                     uint8_t hopCount, int8_t rssi, uint32_t nowMs);
    bool lookupNextHop(const uint8_t* destMac, uint32_t nowMs, uint8_t outNextHopMac[6]) const;
    void invalidateViaNextHop(const uint8_t* nextHopMac);
    size_t pruneStaleRoutes(uint32_t nowMs);
    size_t routeCount() const;
    const RouteEntry* routes() const { return _routes; }

private:
    uint8_t       _selfMac[6];
    NeighborEntry _neighbors[MESH_MAX_NEIGHBORS];
    RouteEntry    _routes[MESH_MAX_ROUTES];
    DupEntry      _dupCache[MESH_DUP_CACHE_SIZE];
    size_t        _dupCursor;
};

} // namespace espnow_mesh
