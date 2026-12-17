"""
Coincident-shaking earthquake consensus for the m700 backend (vers_system.py).

Replaces the 60-second "any 3 nodes ever" bucket with:
  * a system-wide warning only when distinct nodes report shaking within COINCIDENCE_WINDOW_SEC of
    each other (real P/S-wave arrival across a barangay is well under 1 s; 3 s allows for LoRa airtime);
  * a quorum computed from HEALTHY nodes (heard from within NODE_HEALTHY_SEC): normally 3, but if only
    2 nodes are online, both must agree (never fewer than 2).

Drop-in usage inside on_message() — see m700_earthquake_consensus.patch:
    eq_count, eq_healthy, eq_required = CONSENSUS.update(device_id, bool(is_earthquake), current_time)
    if is_earthquake and eq_count >= eq_required: ...system-wide warning...
"""
COINCIDENCE_WINDOW_SEC = 3.0
NODE_HEALTHY_SEC = 30.0
EQ_QUORUM_MAX = 3
EQ_QUORUM_MIN = 2


class EarthquakeConsensus:
    def __init__(self, window=COINCIDENCE_WINDOW_SEC, healthy=NODE_HEALTHY_SEC,
                 quorum_max=EQ_QUORUM_MAX, quorum_min=EQ_QUORUM_MIN):
        self.window = window
        self.healthy_sec = healthy
        self.quorum_max = quorum_max
        self.quorum_min = quorum_min
        self.shaking = {}     # device_id -> last shaking report time
        self.last_seen = {}   # device_id -> last report of any kind

    def update(self, device_id, is_shaking, now):
        """Record one report. Returns (coincident_shaking_nodes, healthy_nodes, required_quorum)."""
        self.last_seen[device_id] = now
        for did in [d for d, ts in self.last_seen.items() if now - ts > self.healthy_sec]:
            del self.last_seen[did]
        if is_shaking:
            self.shaking[device_id] = now
        for did in [d for d, ts in self.shaking.items() if now - ts > self.window]:
            del self.shaking[did]
        healthy = len(self.last_seen)
        required = max(self.quorum_min, min(self.quorum_max, healthy))
        return len(self.shaking), healthy, required

    def is_system_wide(self, device_id, is_shaking, now):
        count, _, required = self.update(device_id, is_shaking, now)
        return bool(is_shaking) and count >= required


CONSENSUS = EarthquakeConsensus()
