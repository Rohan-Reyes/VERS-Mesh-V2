#pragma once

#include "MeshPacket.h"
#include "MeshRouter.h"
#include <Arduino.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_idf_version.h>
#include <functional>

namespace espnow_mesh {

class EspNowMesh {
public:
    using ReceiveCallback   = std::function<void(const uint8_t* srcMac, const uint8_t* data, size_t len, uint8_t hops, bool isBroadcast)>;
    using NodeEventCallback = std::function<void(const uint8_t* mac)>;
    using AckCallback       = std::function<void(const uint8_t* srcMac, uint16_t seqNum)>;

    EspNowMesh();
    ~EspNowMesh();

    // Initialize Wi-Fi STA + ESP-NOW and trigger fast-join burst.
    // All nodes with the same networkName and channel auto-discover each other.
    bool begin(const char* networkName, uint8_t channel = 1, uint8_t maxTtl = MESH_DEFAULT_TTL);
    void end();

    // Must be called frequently in Arduino loop().
    void update();

    // Send data to every node in the mesh (multi-hop flood with duplicate suppression).
    bool sendBroadcast(const uint8_t* data, size_t len);
    bool sendBroadcast(const char* text);

    // Send data to a specific node (uses multi-hop next-hop route, or floods if route unknown).
    bool sendUnicast(const uint8_t* destMac, const uint8_t* data, size_t len, bool requestAck = false);
    bool sendUnicast(const uint8_t* destMac, const char* text, bool requestAck = false);

    // Event callbacks
    void onReceive(ReceiveCallback cb)      { _onReceive = cb; }
    void onNodeJoined(NodeEventCallback cb) { _onNodeJoined = cb; }
    void onNodeLeft(NodeEventCallback cb)   { _onNodeLeft = cb; }
    void onAck(AckCallback cb)              { _onAck = cb; }

    // Status & diagnostics
    const uint8_t* selfMac() const          { return _selfMac; }
    uint32_t networkId() const              { return _netId; }
    bool isInitialized() const              { return _initialized; }
    bool isJoined() const                   { return _joined; }
    size_t neighborCount() const            { return _router.neighborCount(); }
    size_t routeCount() const               { return _router.routeCount(); }
    const MeshRouter& router() const        { return _router; }

    static void macToString(const uint8_t* mac, char* outBuf, size_t outSize);

private:
    static constexpr size_t RX_QUEUE_SIZE = 32;
    static constexpr size_t TX_QUEUE_SIZE = 24;
    static constexpr uint32_t BEACON_INTERVAL_MS = 8000;
    static constexpr uint32_t PRUNE_INTERVAL_MS  = 3000;

    struct RxSlot {
        uint8_t  senderMac[6];
        int8_t   rssi;
        uint8_t  data[MESH_ESPNOW_MAX_LEN];
        uint16_t len;
        bool     used;
    };

    struct TxJob {
        uint32_t dueMs;
        uint8_t  nextHopMac[6];
        uint8_t  data[MESH_ESPNOW_MAX_LEN];
        uint16_t len;
        bool     used;
    };

    static EspNowMesh* _instance;
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 0, 0)
    static void onEspNowRecv(const esp_now_recv_info_t* info, const uint8_t* data, int len);
#else
    static void onEspNowRecv(const uint8_t* mac, const uint8_t* data, int len);
#endif

    void enqueueRxFromCallback(const uint8_t* mac, int8_t rssi, const uint8_t* data, int len);
    void processRxQueue(uint32_t nowMs);
    void processTxQueue(uint32_t nowMs);
    void handleFrame(const uint8_t* prevHopMac, int8_t rssi, const MeshFrame& frame, uint32_t nowMs);

    bool ensureEspNowPeer(const uint8_t* mac);
    void removeEspNowPeer(const uint8_t* mac);
    bool sendRawNow(const uint8_t* nextHopMac, const uint8_t* buf, size_t len);
    bool scheduleRaw(const uint8_t* nextHopMac, const uint8_t* buf, size_t len, uint32_t delayMs);
    bool transmitFrame(const uint8_t* nextHopMac, const MeshFrame& frame, uint32_t delayMs = 0);

    void sendControlPacket(PacketType type, const uint8_t* dstMac, uint8_t ttl, uint32_t delayMs = 0);
    void forwardFrame(const MeshFrame& incoming, uint32_t nowMs);

    uint8_t  _selfMac[6];
    uint32_t _netId;
    uint8_t  _channel;
    uint8_t  _maxTtl;
    uint16_t _seqCounter;
    bool     _initialized;
    bool     _joined;

    uint32_t _nextBeaconMs;
    uint32_t _nextPruneMs;

    MeshRouter _router;

    portMUX_TYPE _rxMux;
    RxSlot   _rxQueue[RX_QUEUE_SIZE];
    size_t   _rxHead;
    size_t   _rxTail;

    TxJob    _txQueue[TX_QUEUE_SIZE];

    ReceiveCallback   _onReceive;
    NodeEventCallback _onNodeJoined;
    NodeEventCallback _onNodeLeft;
    AckCallback       _onAck;
};

} // namespace espnow_mesh
