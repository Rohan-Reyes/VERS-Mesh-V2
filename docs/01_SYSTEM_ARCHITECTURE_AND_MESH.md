# 01 — System Architecture, EspNowMesh Protocol & `m700` Parity

## 1. Hybrid Mesh Topology (Up to 50 Nodes)
V.E.R.S. Mesh V2 separates the network into **4 specialized roles** so normal home nodes stay low-cost while long-range links use 433 MHz LoRa:

1. **Home Nodes (`VERS_HomeNode_V2.ino`):** `ESP32-C3` nodes without LoRa. Flash identical firmware to up to 50 homes; each auto-generates its `V-Home-XXXX` tag from its MAC and joins `VERS_BARANGAY_MESH_V2` on **Wi-Fi Channel 1**.
2. **Environmental Outpost (`VERS_EnvironmentNode_V2.ino`):** Distant river/slope node with `SX1278` (`Ra-02`) 433 MHz LoRa, `JSN-SR04T` ultrasonic, capacitive soil moisture, and 3-axis IMU. Wi-Fi is turned off to save power.
3. **LoRa Extender Node (`VERS_LoRaBridge_V2.ino`, `ENABLE_MQTT_GATEWAY 0`):** Dedicated `ESP32-C3` + `Ra-02` bridge that injects long-range LoRa alerts into `EspNowMesh` and relays critical home alerts back over LoRa (normal telemetry rate-limited to 1 packet / 15 s).
4. **Pi Receiver Node (`VERS_LoRaBridge_V2.ino`, `ENABLE_SERIAL_PI_BRIDGE 1`):** Plugs into the Raspberry Pi via USB-C (`serial_to_mqtt.py`) and outputs `PI_MQTT:` JSON lines straight into Mosquitto (`<broker-ip>:1883` or localhost), avoiding Wi-Fi channel-hopping drops.

---

## 2. EspNowMesh Zero-Config Quick Join & Routing
- **Quick Join (~10–40 ms):** On `mesh.begin()`, each node registers only the broadcast address (`FF:FF:FF:FF:FF:FF`) and emits a 3-packet `PKT_JOIN_REQ` burst (`0 ms`, `~55–75 ms`, `~145–175 ms`). Neighbors auto-register the new peer (`esp_now_add_peer`) and reply with jittered `PKT_JOIN_ACK` (`5–34 ms`).
- **50-Node Scaling (`MeshRouter.h` / `EspNowMesh.h`):**
  - `MESH_MAX_NEIGHBORS = 19` (LRU/oldest-peer eviction to respect ESP-NOW's 20-peer hardware limit).
  - `MESH_MAX_ROUTES = 64`, `MESH_DUP_CACHE_SIZE = 256`, `MESH_DEFAULT_TTL = 7` hops.
  - Periodic beacons every `8000 ms + 0..2000 ms` jitter; neighbor timeout `30 s`, route timeout `35 s`.
- **Node-to-Node Latency:**
  - **Routed Unicast (`sendUnicast`, route known):** `0 ms` artificial forwarding delay → **~2–5 ms** (1 hop), **~10–25 ms** (6 hops).
  - **Broadcast (`sendBroadcast`):** `3–14 ms` random forwarding jitter per hop → **~5–16 ms/hop**.
- **Range (Barangay Homes):**
  - **Indoors (CHB concrete walls):** ~15–35 m/hop; **Window/porch:** ~50–120 m/hop; **Outdoor LOS:** ~150–250 m/hop.

---

## 3. `m700` Backend Parity (`vers_system.py`)
`VERS_LoRaBridge_V2.ino` translates compact binary `VersMeshProtocol.h` frames (24–43 bytes) into the exact JSON schema expected by `m700`:
- **Telemetry (`vers/data/<nodeTag>`):** `{"id": "...", "battery": ..., "sensors": {"temperature", "humidity" (1..99), "gas" (0..499), "fire", "flood", "earthquake", "sos", "manual_sos"}}`.
- **Operator Broadcasts (`vers/cmd/+`):** Parses `{"title": "VERS BROADCAST", "message": "...", "level": 1..3}` and `{"action": "CLEAR_BROADCAST"}` and relays them into `EspNowMesh` + `LoRa`.
- **3-Node Earthquake Consensus:** See [EARTHQUAKE_CONSENSUS_PLAN.md](../EARTHQUAKE_CONSENSUS_PLAN.md) for the 20 Hz sustained vibration filter (`>= 3` hits in `500 ms`) and the next-release `3.0 s` coincident-window consensus on `m700`.
