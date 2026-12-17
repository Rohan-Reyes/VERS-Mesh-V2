#include "MeshRouter.h"
#include <string.h>

namespace espnow_mesh {

MeshRouter::MeshRouter() : _dupCursor(0) {
    memset(_selfMac, 0, 6);
    memset(_neighbors, 0, sizeof(_neighbors));
    memset(_routes, 0, sizeof(_routes));
    memset(_dupCache, 0, sizeof(_dupCache));
}

void MeshRouter::reset(const uint8_t* selfMac) {
    if (selfMac) {
        memcpy(_selfMac, selfMac, 6);
    } else {
        memset(_selfMac, 0, 6);
    }
    memset(_neighbors, 0, sizeof(_neighbors));
    memset(_routes, 0, sizeof(_routes));
    memset(_dupCache, 0, sizeof(_dupCache));
    _dupCursor = 0;
}

bool MeshRouter::hasSeen(const uint8_t* srcMac, uint16_t seqNum, uint32_t nowMs) const {
    if (!srcMac) return false;
    for (size_t i = 0; i < MESH_DUP_CACHE_SIZE; ++i) {
        const DupEntry& e = _dupCache[i];
        if (!e.active) continue;
        if (static_cast<uint32_t>(nowMs - e.seenMs) > MESH_DUP_EXPIRE_MS) continue;
        if (e.seqNum == seqNum && macEquals(e.srcMac, srcMac)) {
            return true;
        }
    }
    return false;
}

void MeshRouter::markSeen(const uint8_t* srcMac, uint16_t seqNum, uint32_t nowMs) {
    if (!srcMac) return;
    // Update if already present
    for (size_t i = 0; i < MESH_DUP_CACHE_SIZE; ++i) {
        DupEntry& e = _dupCache[i];
        if (e.active && e.seqNum == seqNum && macEquals(e.srcMac, srcMac)) {
            e.seenMs = nowMs;
            return;
        }
    }
    DupEntry& slot = _dupCache[_dupCursor];
    memcpy(slot.srcMac, srcMac, 6);
    slot.seqNum = seqNum;
    slot.seenMs = nowMs;
    slot.active = true;
    _dupCursor = (_dupCursor + 1) % MESH_DUP_CACHE_SIZE;
}

void MeshRouter::clearSeenForNode(const uint8_t* srcMac) {
    if (!srcMac) return;
    for (size_t i = 0; i < MESH_DUP_CACHE_SIZE; ++i) {
        if (_dupCache[i].active && macEquals(_dupCache[i].srcMac, srcMac)) {
            _dupCache[i].active = false;
        }
    }
}

NeighborUpsertResult MeshRouter::upsertNeighbor(const uint8_t* mac, int8_t rssi, uint32_t nowMs) {
    NeighborUpsertResult res{};
    if (!mac || isBroadcastMac(mac) || isZeroMac(mac) || macEquals(mac, _selfMac)) {
        return res;
    }

    int freeIdx = -1;
    int oldestIdx = 0;
    uint32_t oldestAge = 0;

    for (size_t i = 0; i < MESH_MAX_NEIGHBORS; ++i) {
        if (_neighbors[i].active) {
            if (macEquals(_neighbors[i].mac, mac)) {
                _neighbors[i].rssi = rssi;
                _neighbors[i].lastSeenMs = nowMs;
                return res;
            }
            const uint32_t age = static_cast<uint32_t>(nowMs - _neighbors[i].lastSeenMs);
            if (age >= oldestAge) {
                oldestAge = age;
                oldestIdx = static_cast<int>(i);
            }
        } else if (freeIdx < 0) {
            freeIdx = static_cast<int>(i);
        }
    }

    int targetIdx = freeIdx;
    if (targetIdx < 0) {
        // Evict the stalest neighbor to stay within ESP-NOW's 20-peer hardware limit
        targetIdx = oldestIdx;
        res.evicted = true;
        memcpy(res.evictedMac, _neighbors[targetIdx].mac, 6);
    }

    memcpy(_neighbors[targetIdx].mac, mac, 6);
    _neighbors[targetIdx].rssi = rssi;
    _neighbors[targetIdx].lastSeenMs = nowMs;
    _neighbors[targetIdx].active = true;
    res.isNew = true;
    return res;
}

bool MeshRouter::removeNeighbor(const uint8_t* mac) {
    if (!mac) return false;
    for (size_t i = 0; i < MESH_MAX_NEIGHBORS; ++i) {
        if (_neighbors[i].active && macEquals(_neighbors[i].mac, mac)) {
            _neighbors[i].active = false;
            return true;
        }
    }
    return false;
}

bool MeshRouter::hasNeighbor(const uint8_t* mac) const {
    if (!mac) return false;
    for (size_t i = 0; i < MESH_MAX_NEIGHBORS; ++i) {
        if (_neighbors[i].active && macEquals(_neighbors[i].mac, mac)) {
            return true;
        }
    }
    return false;
}

size_t MeshRouter::pruneStaleNeighbors(uint32_t nowMs, uint8_t outRemovedMacs[][6], size_t maxOut) {
    size_t removed = 0;
    for (size_t i = 0; i < MESH_MAX_NEIGHBORS; ++i) {
        if (!_neighbors[i].active) continue;
        if (static_cast<uint32_t>(nowMs - _neighbors[i].lastSeenMs) > MESH_NEIGHBOR_TTL_MS) {
            if (outRemovedMacs && removed < maxOut) {
                memcpy(outRemovedMacs[removed], _neighbors[i].mac, 6);
            }
            _neighbors[i].active = false;
            ++removed;
        }
    }
    return removed;
}

size_t MeshRouter::neighborCount() const {
    size_t count = 0;
    for (size_t i = 0; i < MESH_MAX_NEIGHBORS; ++i) {
        if (_neighbors[i].active) ++count;
    }
    return count;
}

void MeshRouter::updateRoute(const uint8_t* destMac, const uint8_t* nextHopMac,
                             uint8_t hopCount, int8_t rssi, uint32_t nowMs) {
    if (!destMac || !nextHopMac) return;
    if (isBroadcastMac(destMac) || isZeroMac(destMac) || macEquals(destMac, _selfMac)) return;
    if (isBroadcastMac(nextHopMac) || isZeroMac(nextHopMac) || macEquals(nextHopMac, _selfMac)) return;

    int freeIdx = -1;
    int oldestIdx = 0;
    uint32_t oldestAge = 0;

    for (size_t i = 0; i < MESH_MAX_ROUTES; ++i) {
        RouteEntry& r = _routes[i];
        if (r.active) {
            if (macEquals(r.destMac, destMac)) {
                const bool expired = static_cast<uint32_t>(nowMs - r.lastSeenMs) > MESH_ROUTE_TTL_MS;
                const bool sameNextHop = macEquals(r.nextHopMac, nextHopMac);
                const bool strictlyShorter = hopCount < r.hopCount;
                const bool sameHopsBetterRssi = (hopCount == r.hopCount) && (rssi > r.rssi + 4);

                if (expired || sameNextHop || strictlyShorter || sameHopsBetterRssi) {
                    memcpy(r.nextHopMac, nextHopMac, 6);
                    r.hopCount = hopCount;
                    r.rssi = rssi;
                    r.lastSeenMs = nowMs;
                }
                return;
            }
            const uint32_t age = static_cast<uint32_t>(nowMs - r.lastSeenMs);
            if (age >= oldestAge) {
                oldestAge = age;
                oldestIdx = static_cast<int>(i);
            }
        } else if (freeIdx < 0) {
            freeIdx = static_cast<int>(i);
        }
    }

    int targetIdx = (freeIdx >= 0) ? freeIdx : oldestIdx;
    RouteEntry& r = _routes[targetIdx];
    memcpy(r.destMac, destMac, 6);
    memcpy(r.nextHopMac, nextHopMac, 6);
    r.hopCount = hopCount;
    r.rssi = rssi;
    r.lastSeenMs = nowMs;
    r.active = true;
}

bool MeshRouter::lookupNextHop(const uint8_t* destMac, uint32_t nowMs, uint8_t outNextHopMac[6]) const {
    if (!destMac || !outNextHopMac) return false;
    for (size_t i = 0; i < MESH_MAX_ROUTES; ++i) {
        const RouteEntry& r = _routes[i];
        if (!r.active) continue;
        if (static_cast<uint32_t>(nowMs - r.lastSeenMs) > MESH_ROUTE_TTL_MS) continue;
        if (macEquals(r.destMac, destMac)) {
            memcpy(outNextHopMac, r.nextHopMac, 6);
            return true;
        }
    }
    return false;
}

void MeshRouter::invalidateViaNextHop(const uint8_t* nextHopMac) {
    if (!nextHopMac) return;
    for (size_t i = 0; i < MESH_MAX_ROUTES; ++i) {
        if (_routes[i].active && macEquals(_routes[i].nextHopMac, nextHopMac)) {
            _routes[i].active = false;
        }
    }
}

size_t MeshRouter::pruneStaleRoutes(uint32_t nowMs) {
    size_t removed = 0;
    for (size_t i = 0; i < MESH_MAX_ROUTES; ++i) {
        if (_routes[i].active &&
            static_cast<uint32_t>(nowMs - _routes[i].lastSeenMs) > MESH_ROUTE_TTL_MS) {
            _routes[i].active = false;
            ++removed;
        }
    }
    return removed;
}

size_t MeshRouter::routeCount() const {
    size_t count = 0;
    for (size_t i = 0; i < MESH_MAX_ROUTES; ++i) {
        if (_routes[i].active) ++count;
    }
    return count;
}

} // namespace espnow_mesh
