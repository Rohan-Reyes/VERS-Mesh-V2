# 3-Node Coincident Earthquake Consensus Plan (Next Release)

## Problem with Current `m700` Logic
In `vers_system.py` (lines 865–888), `active_earthquake_nodes` keeps any node's seismic flag alive for **60 seconds**. If 3 different nodes are accidentally bumped at `t = 0 s`, `t = 22 s`, and `t = 48 s`, the server treats them as a System-Wide Earthquake Warning.

## Next-Release Hardware Plan (accelerometer on every node role)
All 4 node types carry the unified board's **SC7A20 accelerometer (`0x18`, `SDA=GPIO 5`, `SCL=GPIO 6`)**, read by `common/VersAccel.h` (which also accepts an MPU6050 breakout at `0x68` for bench tests):
1. **2× Home Nodes** (`VERS_HomeNode_V2.ino`)
2. **1× Environmental Node** (`VERS_EnvironmentNode_V2.ino` — also used for slope tilt)
3. **1× LoRa Extender Node** (`VERS_LoRaBridge_V2.ino`, `ENABLE_MQTT_GATEWAY 0`)
4. **1× ESP-NOW/LoRa Receiver Node** (`VERS_LoRaBridge_V2.ino`, `ENABLE_SERIAL_PI_BRIDGE 1` / `ENABLE_MQTT_GATEWAY`)

## Two-Stage Coincident Shaking Detection

### Stage 1: Node-Level Sustained Vibration Filter (Already Implemented in V2)
Instead of triggering on a single accidental bump, every node samples its accelerometer at **20 Hz** (`50 ms`) and requires:
- **`>= 3` jerk hits** (`|accelG - 1.0| >= 1.45 G`) within a **`500 ms` window**, then
- Latches `HAZARD_SEISMIC` for **`3000 ms`** and immediately broadcasts `VersAlertPacket` (`SEISMIC <peak>G`) over EspNowMesh / LoRa.

### Stage 2: Backend Coincident-Time Consensus (`m700` `vers_system.py` Next Release)
Replace the 60-second bucket with a **tight 3.0-second coincidence window** (`COINCIDENCE_WINDOW_SEC = 3.0`) on message arrival (accounting for ~25 ms ESP-NOW + ~400 ms LoRa transit latency):

```python
COINCIDENCE_WINDOW_SEC = 3.0  # Nodes must shake within 3s of each other

# When a node reports earthquake == 1:
now = time.time()
active_earthquake_events[device_id] = {
    "ts": now,
    "accel_g": float(sensors.get("accel_g", 1.0)),
}
# Prune events older than 3.0 seconds
active_earthquake_events = {
    did: ev for did, ev in active_earthquake_events.items()
    if (now - ev["ts"]) <= COINCIDENCE_WINDOW_SEC
}

# System-wide earthquake only if >= 3 distinct nodes shook within the 3.0s window
if len(active_earthquake_events) >= 3:
    # Trigger System-Wide Earthquake Warning + Voice Alert
```

### Why This Works
- **Real Earthquake:** P/S-waves hit all buildings in the barangay within milliseconds of each other; all 4 node types (Home, Environmental, Extender, Receiver) report within `< 1 s`, well inside the `3.0 s` window.
- **Random Bumps / Footsteps / Tamper:** A person bumping 1 node, or 3 nodes bumped 5+ seconds apart, will never satisfy `>= 3` sustained-vibration events inside `3.0 s`.
