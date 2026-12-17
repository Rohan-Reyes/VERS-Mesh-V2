#include "EspNowMesh.h"
#include <WiFi.h>
#include <string.h>

namespace espnow_mesh {

EspNowMesh* EspNowMesh::_instance = nullptr;

EspNowMesh::EspNowMesh()
    : _netId(0),
      _channel(1),
      _maxTtl(MESH_DEFAULT_TTL),
      _seqCounter(0),
      _initialized(false),
      _joined(false),
      _nextBeaconMs(0),
      _nextPruneMs(0),
      _rxMux(portMUX_INITIALIZER_UNLOCKED),
      _rxHead(0),
      _rxTail(0) {
    memset(_selfMac, 0, 6);
    memset(_rxQueue, 0, sizeof(_rxQueue));
    memset(_txQueue, 0, sizeof(_txQueue));
}

EspNowMesh::~EspNowMesh() {
    end();
}

void EspNowMesh::macToString(const uint8_t* mac, char* outBuf, size_t outSize) {
    if (!mac || !outBuf || outSize < 18) return;
    snprintf(outBuf, outSize, "%02X:%02X:%02X:%02X:%02X:%02X",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

bool EspNowMesh::begin(const char* networkName, uint8_t channel, uint8_t maxTtl) {
    if (_initialized) {
        end();
    }

    _netId = computeNetworkId(networkName);
    _channel = (channel >= 1 && channel <= 13) ? channel : 1;
    _maxTtl = (maxTtl >= 1) ? maxTtl : 1;
    _seqCounter = 1;
    _joined = false;
    _rxHead = 0;
    _rxTail = 0;
    memset(_rxQueue, 0, sizeof(_rxQueue));
    memset(_txQueue, 0, sizeof(_txQueue));

    WiFi.mode(WIFI_STA);
    WiFi.disconnect(false, true);
    delay(20);

    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(_channel, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);

    if (esp_wifi_get_mac(WIFI_IF_STA, _selfMac) != ESP_OK) {
        return false;
    }

    _router.reset(_selfMac);

    if (esp_now_init() != ESP_OK) {
        return false;
    }

    _instance = this;
    if (esp_now_register_recv_cb(&EspNowMesh::onEspNowRecv) != ESP_OK) {
        esp_now_deinit();
        _instance = nullptr;
        return false;
    }

    // Register broadcast peer so we can discover neighbors without hardcoding MACs
    if (!ensureEspNowPeer(MESH_BROADCAST_MAC)) {
        esp_now_deinit();
        _instance = nullptr;
        return false;
    }

    _initialized = true;
    const uint32_t nowMs = millis();
    _nextBeaconMs = nowMs + BEACON_INTERVAL_MS + static_cast<uint32_t>(esp_random() % 2000);
    _nextPruneMs  = nowMs + PRUNE_INTERVAL_MS;

    // Fast-Join Burst: 3 JOIN_REQ broadcasts within ~160ms for sub-second discovery
    sendControlPacket(PKT_JOIN_REQ, MESH_BROADCAST_MAC, 1, 0);
    sendControlPacket(PKT_JOIN_REQ, MESH_BROADCAST_MAC, 1, 55 + (esp_random() % 20));
    sendControlPacket(PKT_JOIN_REQ, MESH_BROADCAST_MAC, 1, 145 + (esp_random() % 30));

    return true;
}

void EspNowMesh::end() {
    if (!_initialized) return;
    esp_now_unregister_recv_cb();
    esp_now_deinit();
    if (_instance == this) {
        _instance = nullptr;
    }
    _initialized = false;
    _joined = false;
}

#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 0, 0)
void EspNowMesh::onEspNowRecv(const esp_now_recv_info_t* info, const uint8_t* data, int len) {
    if (!_instance || !info || !data || len <= 0) return;
    const int8_t rssi = (info->rx_ctrl) ? static_cast<int8_t>(info->rx_ctrl->rssi) : -60;
    _instance->enqueueRxFromCallback(info->src_addr, rssi, data, len);
}
#else
void EspNowMesh::onEspNowRecv(const uint8_t* mac, const uint8_t* data, int len) {
    if (!_instance || !mac || !data || len <= 0) return;
    _instance->enqueueRxFromCallback(mac, -60, data, len);
}
#endif

void EspNowMesh::enqueueRxFromCallback(const uint8_t* mac, int8_t rssi, const uint8_t* data, int len) {
    if (len > static_cast<int>(MESH_ESPNOW_MAX_LEN)) return;

    portENTER_CRITICAL(&_rxMux);
    const size_t nextHead = (_rxHead + 1) % RX_QUEUE_SIZE;
    if (nextHead != _rxTail) {
        RxSlot& slot = _rxQueue[_rxHead];
        memcpy(slot.senderMac, mac, 6);
        slot.rssi = rssi;
        memcpy(slot.data, data, static_cast<size_t>(len));
        slot.len = static_cast<uint16_t>(len);
        slot.used = true;
        _rxHead = nextHead;
    }
    portEXIT_CRITICAL(&_rxMux);
}

void EspNowMesh::update() {
    if (!_initialized) return;

    const uint32_t nowMs = millis();

    // 1. Drain RX queue
    processRxQueue(nowMs);

    // 2. Flush due TX jobs (jittered JOIN_ACKs & multi-hop forwards)
    processTxQueue(nowMs);

    // 3. Periodic multi-hop beacon for route convergence & self-healing
    if (static_cast<int32_t>(nowMs - _nextBeaconMs) >= 0) {
        sendControlPacket(PKT_BEACON, MESH_BROADCAST_MAC, _maxTtl, 0);
        _nextBeaconMs = nowMs + BEACON_INTERVAL_MS + static_cast<uint32_t>(esp_random() % 2000);
    }

    // 4. Prune stale neighbors and routes
    if (static_cast<int32_t>(nowMs - _nextPruneMs) >= 0) {
        uint8_t removedMacs[MESH_MAX_NEIGHBORS][6];
        const size_t removed = _router.pruneStaleNeighbors(nowMs, removedMacs, MESH_MAX_NEIGHBORS);
        for (size_t i = 0; i < removed; ++i) {
            removeEspNowPeer(removedMacs[i]);
            _router.invalidateViaNextHop(removedMacs[i]);
            if (_onNodeLeft) {
                _onNodeLeft(removedMacs[i]);
            }
        }
        _router.pruneStaleRoutes(nowMs);
        _nextPruneMs = nowMs + PRUNE_INTERVAL_MS;
    }
}

void EspNowMesh::processRxQueue(uint32_t nowMs) {
    while (true) {
        RxSlot local{};
        bool hasItem = false;

        portENTER_CRITICAL(&_rxMux);
        if (_rxTail != _rxHead) {
            local = _rxQueue[_rxTail];
            _rxQueue[_rxTail].used = false;
            _rxTail = (_rxTail + 1) % RX_QUEUE_SIZE;
            hasItem = local.used;
        }
        portEXIT_CRITICAL(&_rxMux);

        if (!hasItem) break;

        MeshFrame frame{};
        if (decodeMeshFrame(local.data, local.len, _netId, frame)) {
            handleFrame(local.senderMac, local.rssi, frame, nowMs);
        }
    }
}

void EspNowMesh::processTxQueue(uint32_t nowMs) {
    for (size_t i = 0; i < TX_QUEUE_SIZE; ++i) {
        TxJob& job = _txQueue[i];
        if (!job.used) continue;
        if (static_cast<int32_t>(nowMs - job.dueMs) >= 0) {
            sendRawNow(job.nextHopMac, job.data, job.len);
            job.used = false;
        }
    }
}

void EspNowMesh::handleFrame(const uint8_t* prevHopMac, int8_t rssi, const MeshFrame& frame, uint32_t nowMs) {
    const MeshHeader& hdr = frame.header;

    // Ignore our own packets echoed back via multi-hop flooding
    if (macEquals(hdr.srcMac, _selfMac)) {
        return;
    }

    // If a node just rebooted and sent JOIN_REQ, clear its old duplicate cache entries
    if (hdr.type == PKT_JOIN_REQ) {
        _router.clearSeenForNode(hdr.srcMac);
    }

    // Duplicate suppression
    if (_router.hasSeen(hdr.srcMac, hdr.seqNum, nowMs)) {
        return;
    }
    _router.markSeen(hdr.srcMac, hdr.seqNum, nowMs);

    // 1. Register/refresh 1-hop neighbor (prevHopMac)
    const NeighborUpsertResult nRes = _router.upsertNeighbor(prevHopMac, rssi, nowMs);
    if (nRes.evicted) {
        removeEspNowPeer(nRes.evictedMac);
        _router.invalidateViaNextHop(nRes.evictedMac);
    }
    if (nRes.isNew) {
        ensureEspNowPeer(prevHopMac);
        _joined = true;
        if (_onNodeJoined) {
            _onNodeJoined(prevHopMac);
        }
    }

    // 2. Passive route learning: srcMac is reachable via prevHopMac in (hopCount + 1) hops
    const uint8_t totalHops = static_cast<uint8_t>(hdr.hopCount + 1);
    _router.updateRoute(hdr.srcMac, prevHopMac, totalHops, rssi, nowMs);

    // 3. Dispatch by packet type
    switch (hdr.type) {
        case PKT_JOIN_REQ: {
            // Immediately reply with JOIN_ACK (with small random jitter to avoid collisions)
            const uint32_t jitter = 5 + (esp_random() % 30);
            sendControlPacket(PKT_JOIN_ACK, prevHopMac, 1, jitter);
            break;
        }

        case PKT_JOIN_ACK:
        case PKT_BEACON: {
            _joined = true;
            if (hdr.ttl > 1) {
                forwardFrame(frame, nowMs);
            }
            break;
        }

        case PKT_DATA_BROADCAST: {
            if (_onReceive) {
                _onReceive(hdr.srcMac, frame.payload, hdr.payloadLen, totalHops, true);
            }
            if (hdr.ttl > 1) {
                forwardFrame(frame, nowMs);
            }
            break;
        }

        case PKT_DATA_UNICAST: {
            if (macEquals(hdr.dstMac, _selfMac)) {
                if (_onReceive) {
                    _onReceive(hdr.srcMac, frame.payload, hdr.payloadLen, totalHops, false);
                }
                if (hdr.flags & FLAG_ACK_REQ) {
                    MeshFrame ack{};
                    ack.header.magic      = MESH_MAGIC;
                    ack.header.version    = MESH_PROTO_VERSION;
                    ack.header.type       = PKT_DATA_ACK;
                    ack.header.netId      = _netId;
                    memcpy(ack.header.srcMac, _selfMac, 6);
                    memcpy(ack.header.dstMac, hdr.srcMac, 6);
                    ack.header.seqNum     = _seqCounter++;
                    ack.header.ttl        = _maxTtl;
                    ack.header.hopCount   = 0;
                    ack.header.payloadLen = sizeof(uint16_t);
                    ack.header.flags      = FLAG_NONE;
                    memcpy(ack.payload, &hdr.seqNum, sizeof(uint16_t));

                    uint8_t nextHop[6];
                    if (_router.lookupNextHop(hdr.srcMac, nowMs, nextHop)) {
                        transmitFrame(nextHop, ack, 0);
                    } else {
                        transmitFrame(MESH_BROADCAST_MAC, ack, 0);
                    }
                }
            } else if (hdr.ttl > 1) {
                forwardFrame(frame, nowMs);
            }
            break;
        }

        case PKT_DATA_ACK: {
            if (macEquals(hdr.dstMac, _selfMac)) {
                if (_onAck && hdr.payloadLen >= sizeof(uint16_t)) {
                    uint16_t ackedSeq = 0;
                    memcpy(&ackedSeq, frame.payload, sizeof(uint16_t));
                    _onAck(hdr.srcMac, ackedSeq);
                }
            } else if (hdr.ttl > 1) {
                forwardFrame(frame, nowMs);
            }
            break;
        }

        default:
            break;
    }
}

void EspNowMesh::forwardFrame(const MeshFrame& incoming, uint32_t nowMs) {
    MeshFrame fwd = incoming;
    fwd.header.ttl      = static_cast<uint8_t>(incoming.header.ttl - 1);
    fwd.header.hopCount = static_cast<uint8_t>(incoming.header.hopCount + 1);

    const uint32_t jitterMs = 3 + (esp_random() % 12);

    if (isBroadcastMac(fwd.header.dstMac)) {
        transmitFrame(MESH_BROADCAST_MAC, fwd, jitterMs);
    } else {
        uint8_t nextHop[6];
        if (_router.lookupNextHop(fwd.header.dstMac, nowMs, nextHop)) {
            transmitFrame(nextHop, fwd, 0);
        } else {
            // Route unknown: fall back to controlled flood so packet still delivers
            transmitFrame(MESH_BROADCAST_MAC, fwd, jitterMs);
        }
    }
}

bool EspNowMesh::sendBroadcast(const uint8_t* data, size_t len) {
    if (!_initialized || !data || len == 0 || len > MESH_MAX_PAYLOAD) {
        return false;
    }
    MeshFrame frame{};
    frame.header.magic      = MESH_MAGIC;
    frame.header.version    = MESH_PROTO_VERSION;
    frame.header.type       = PKT_DATA_BROADCAST;
    frame.header.netId      = _netId;
    memcpy(frame.header.srcMac, _selfMac, 6);
    memcpy(frame.header.dstMac, MESH_BROADCAST_MAC, 6);
    frame.header.seqNum     = _seqCounter++;
    frame.header.ttl        = _maxTtl;
    frame.header.hopCount   = 0;
    frame.header.payloadLen = static_cast<uint8_t>(len);
    frame.header.flags      = FLAG_NONE;
    memcpy(frame.payload, data, len);

    _router.markSeen(_selfMac, frame.header.seqNum, millis());
    return transmitFrame(MESH_BROADCAST_MAC, frame, 0);
}

bool EspNowMesh::sendBroadcast(const char* text) {
    if (!text) return false;
    return sendBroadcast(reinterpret_cast<const uint8_t*>(text), strlen(text));
}

bool EspNowMesh::sendUnicast(const uint8_t* destMac, const uint8_t* data, size_t len, bool requestAck) {
    if (!_initialized || !destMac || !data || len == 0 || len > MESH_MAX_PAYLOAD) {
        return false;
    }
    if (isBroadcastMac(destMac)) {
        return sendBroadcast(data, len);
    }
    if (macEquals(destMac, _selfMac)) {
        return false;
    }

    MeshFrame frame{};
    frame.header.magic      = MESH_MAGIC;
    frame.header.version    = MESH_PROTO_VERSION;
    frame.header.type       = PKT_DATA_UNICAST;
    frame.header.netId      = _netId;
    memcpy(frame.header.srcMac, _selfMac, 6);
    memcpy(frame.header.dstMac, destMac, 6);
    frame.header.seqNum     = _seqCounter++;
    frame.header.ttl        = _maxTtl;
    frame.header.hopCount   = 0;
    frame.header.payloadLen = static_cast<uint8_t>(len);
    frame.header.flags      = requestAck ? FLAG_ACK_REQ : FLAG_NONE;
    memcpy(frame.payload, data, len);

    const uint32_t nowMs = millis();
    _router.markSeen(_selfMac, frame.header.seqNum, nowMs);

    uint8_t nextHop[6];
    if (_router.lookupNextHop(destMac, nowMs, nextHop)) {
        return transmitFrame(nextHop, frame, 0);
    }
    // Route not yet known: flood fallback (receiving node will reply/beacon and populate route)
    return transmitFrame(MESH_BROADCAST_MAC, frame, 0);
}

bool EspNowMesh::sendUnicast(const uint8_t* destMac, const char* text, bool requestAck) {
    if (!text) return false;
    return sendUnicast(destMac, reinterpret_cast<const uint8_t*>(text), strlen(text), requestAck);
}

void EspNowMesh::sendControlPacket(PacketType type, const uint8_t* dstMac, uint8_t ttl, uint32_t delayMs) {
    MeshFrame frame{};
    frame.header.magic      = MESH_MAGIC;
    frame.header.version    = MESH_PROTO_VERSION;
    frame.header.type       = static_cast<uint8_t>(type);
    frame.header.netId      = _netId;
    memcpy(frame.header.srcMac, _selfMac, 6);
    memcpy(frame.header.dstMac, dstMac ? dstMac : MESH_BROADCAST_MAC, 6);
    frame.header.seqNum     = _seqCounter++;
    frame.header.ttl        = ttl;
    frame.header.hopCount   = 0;
    frame.header.payloadLen = 0;
    frame.header.flags      = FLAG_NONE;

    const uint8_t* nextHop = (dstMac && !isBroadcastMac(dstMac)) ? dstMac : MESH_BROADCAST_MAC;
    transmitFrame(nextHop, frame, delayMs);
}

bool EspNowMesh::ensureEspNowPeer(const uint8_t* mac) {
    if (!mac) return false;
    if (esp_now_is_peer_exist(mac)) {
        return true;
    }
    esp_now_peer_info_t peer{};
    memcpy(peer.peer_addr, mac, 6);
    peer.channel = _channel;
    peer.encrypt = false;
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 0, 0)
    peer.ifidx = WIFI_IF_STA;
#endif
    return (esp_now_add_peer(&peer) == ESP_OK);
}

void EspNowMesh::removeEspNowPeer(const uint8_t* mac) {
    if (!mac || isBroadcastMac(mac)) return;
    if (esp_now_is_peer_exist(mac)) {
        esp_now_del_peer(mac);
    }
}

bool EspNowMesh::sendRawNow(const uint8_t* nextHopMac, const uint8_t* buf, size_t len) {
    if (!nextHopMac || !buf || len == 0) return false;
    if (!isBroadcastMac(nextHopMac) && !ensureEspNowPeer(nextHopMac)) {
        return false;
    }
    return (esp_now_send(nextHopMac, buf, len) == ESP_OK);
}

bool EspNowMesh::scheduleRaw(const uint8_t* nextHopMac, const uint8_t* buf, size_t len, uint32_t delayMs) {
    if (delayMs == 0) {
        return sendRawNow(nextHopMac, buf, len);
    }
    for (size_t i = 0; i < TX_QUEUE_SIZE; ++i) {
        if (!_txQueue[i].used) {
            _txQueue[i].used = true;
            _txQueue[i].dueMs = millis() + delayMs;
            memcpy(_txQueue[i].nextHopMac, nextHopMac, 6);
            memcpy(_txQueue[i].data, buf, len);
            _txQueue[i].len = static_cast<uint16_t>(len);
            return true;
        }
    }
    // Queue full: send immediately as fallback
    return sendRawNow(nextHopMac, buf, len);
}

bool EspNowMesh::transmitFrame(const uint8_t* nextHopMac, const MeshFrame& frame, uint32_t delayMs) {
    uint8_t wire[MESH_ESPNOW_MAX_LEN];
    const size_t wireLen = encodeMeshFrame(frame, wire, sizeof(wire));
    if (wireLen == 0) return false;
    return scheduleRaw(nextHopMac, wire, wireLen, delayMs);
}

} // namespace espnow_mesh
