"""
Protocol logic & multi-hop routing verification for EspNowMesh.
Mirrors MeshPacket.h and MeshRouter.cpp in Python to verify wire format,
CRC16, quick-join discovery, duplicate suppression, and multi-hop routing.
"""
import struct
from collections import deque

MESH_MAGIC = 0x454D
MESH_PROTO_VERSION = 1
MESH_HEADER_SIZE = 26
MESH_CRC_SIZE = 2
MESH_MAX_PAYLOAD = 222
MESH_DEFAULT_TTL = 7
BROADCAST_MAC = b"\xff\xff\xff\xff\xff\xff"

PKT_BEACON = 0x01
PKT_JOIN_REQ = 0x02
PKT_JOIN_ACK = 0x03
PKT_DATA_UNICAST = 0x10
PKT_DATA_BROADCAST = 0x11
PKT_DATA_ACK = 0x12
FLAG_NONE = 0x00
FLAG_ACK_REQ = 0x01

HEADER_FMT = "<HBBI6s6sHBBBB"
assert struct.calcsize(HEADER_FMT) == MESH_HEADER_SIZE


def fnv1a_32(name: str) -> int:
    h = 2166136261
    for b in name.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(pkt_type, net_id, src_mac, dst_mac, seq_num, ttl, hop_count, payload=b"", flags=0) -> bytes:
    assert len(payload) <= MESH_MAX_PAYLOAD
    hdr = struct.pack(
        HEADER_FMT,
        MESH_MAGIC,
        MESH_PROTO_VERSION,
        pkt_type,
        net_id,
        src_mac,
        dst_mac,
        seq_num,
        ttl,
        hop_count,
        len(payload),
        flags,
    )
    body = hdr + payload
    crc = crc16_ccitt(body)
    wire = body + struct.pack("<H", crc)
    assert len(wire) <= 250
    return wire


def decode_frame(wire: bytes, expected_net_id: int):
    if len(wire) < MESH_HEADER_SIZE + MESH_CRC_SIZE or len(wire) > 250:
        return None
    magic, ver, ptype, net_id, src, dst, seq, ttl, hops, plen, flags = struct.unpack(
        HEADER_FMT, wire[:MESH_HEADER_SIZE]
    )
    if magic != MESH_MAGIC or ver != MESH_PROTO_VERSION or net_id != expected_net_id:
        return None
    if plen > MESH_MAX_PAYLOAD or len(wire) != MESH_HEADER_SIZE + plen + MESH_CRC_SIZE:
        return None
    (wire_crc,) = struct.unpack("<H", wire[MESH_HEADER_SIZE + plen :])
    if wire_crc != crc16_ccitt(wire[: MESH_HEADER_SIZE + plen]):
        return None
    return {
        "type": ptype,
        "net_id": net_id,
        "src": src,
        "dst": dst,
        "seq": seq,
        "ttl": ttl,
        "hops": hops,
        "payload": wire[MESH_HEADER_SIZE : MESH_HEADER_SIZE + plen],
        "flags": flags,
    }


class SimNode:
    def __init__(self, name: str, mac: bytes, net_id: int, radio_bus):
        self.name = name
        self.mac = mac
        self.net_id = net_id
        self.radio = radio_bus
        self.seq = 1
        self.neighbors = set()
        self.routes = {}  # dst -> (next_hop, hops)
        self.seen = set()
        self.received_data = []
        self.received_acks = []
        self.joined = False

    def boot_join(self):
        wire = encode_frame(PKT_JOIN_REQ, self.net_id, self.mac, BROADCAST_MAC, self.seq, 1, 0)
        self.seq += 1
        self.radio.tx(self.mac, BROADCAST_MAC, wire)

    def send_beacon(self):
        wire = encode_frame(PKT_BEACON, self.net_id, self.mac, BROADCAST_MAC, self.seq, MESH_DEFAULT_TTL, 0)
        self.seq += 1
        self.radio.tx(self.mac, BROADCAST_MAC, wire)

    def send_unicast(self, dst_mac: bytes, payload: bytes, req_ack=True):
        seq = self.seq
        self.seq += 1
        self.seen.add((self.mac, seq))
        flags = FLAG_ACK_REQ if req_ack else FLAG_NONE
        wire = encode_frame(PKT_DATA_UNICAST, self.net_id, self.mac, dst_mac, seq, MESH_DEFAULT_TTL, 0, payload, flags)
        next_hop = self.routes[dst_mac][0] if dst_mac in self.routes else BROADCAST_MAC
        self.radio.tx(self.mac, next_hop, wire)
        return seq

    def on_rx(self, prev_hop: bytes, wire: bytes):
        f = decode_frame(wire, self.net_id)
        if not f:
            return
        if f["src"] == self.mac:
            return
        if f["type"] == PKT_JOIN_REQ:
            self.seen = {k for k in self.seen if k[0] != f["src"]}
        key = (f["src"], f["seq"])
        if key in self.seen:
            return
        self.seen.add(key)

        self.neighbors.add(prev_hop)
        total_hops = f["hops"] + 1
        cur = self.routes.get(f["src"])
        if cur is None or total_hops < cur[1] or cur[0] == prev_hop:
            self.routes[f["src"]] = (prev_hop, total_hops)

        t = f["type"]
        if t == PKT_JOIN_REQ:
            ack = encode_frame(PKT_JOIN_ACK, self.net_id, self.mac, prev_hop, self.seq, 1, 0)
            self.seq += 1
            self.radio.tx(self.mac, prev_hop, ack)
        elif t in (PKT_JOIN_ACK, PKT_BEACON):
            self.joined = True
            if f["ttl"] > 1:
                self._forward(f)
        elif t == PKT_DATA_UNICAST:
            if f["dst"] == self.mac:
                self.received_data.append((f["src"], f["payload"], total_hops))
                if f["flags"] & FLAG_ACK_REQ:
                    ack_pl = struct.pack("<H", f["seq"])
                    ack_w = encode_frame(PKT_DATA_ACK, self.net_id, self.mac, f["src"], self.seq, MESH_DEFAULT_TTL, 0, ack_pl)
                    self.seq += 1
                    nh = self.routes[f["src"]][0] if f["src"] in self.routes else BROADCAST_MAC
                    self.radio.tx(self.mac, nh, ack_w)
            elif f["ttl"] > 1:
                self._forward(f)
        elif t == PKT_DATA_ACK:
            if f["dst"] == self.mac:
                (acked_seq,) = struct.unpack("<H", f["payload"])
                self.received_acks.append((f["src"], acked_seq))
            elif f["ttl"] > 1:
                self._forward(f)

    def _forward(self, f):
        wire = encode_frame(
            f["type"], self.net_id, f["src"], f["dst"], f["seq"],
            f["ttl"] - 1, f["hops"] + 1, f["payload"], f["flags"]
        )
        if f["dst"] == BROADCAST_MAC:
            self.radio.tx(self.mac, BROADCAST_MAC, wire)
        else:
            nh = self.routes[f["dst"]][0] if f["dst"] in self.routes else BROADCAST_MAC
            self.radio.tx(self.mac, nh, wire)


class RadioBus:
    def __init__(self, links):
        self.links = links  # mac -> set of reachable neighbor macs
        self.nodes = {}
        self.queue = deque()
        self.tx_count = 0

    def tx(self, sender_mac: bytes, next_hop: bytes, wire: bytes):
        self.tx_count += 1
        self.queue.append((sender_mac, next_hop, wire))

    def step_all(self):
        while self.queue:
            sender, next_hop, wire = self.queue.popleft()
            for nbr in self.links[sender]:
                if next_hop == BROADCAST_MAC or next_hop == nbr:
                    self.nodes[nbr].on_rx(sender, wire)


def main():
    net_id = fnv1a_32("MyZeroConfigMesh")
    mac_a = b"\xAA\x00\x00\x00\x00\x01"
    mac_b = b"\xAA\x00\x00\x00\x00\x02"
    mac_c = b"\xAA\x00\x00\x00\x00\x03"
    mac_d = b"\xAA\x00\x00\x00\x00\x04"

    # Linear 4-node topology: A <-> B <-> C <-> D
    links = {
        mac_a: {mac_b},
        mac_b: {mac_a, mac_c},
        mac_c: {mac_b, mac_d},
        mac_d: {mac_c},
    }
    bus = RadioBus(links)
    nodes = {
        mac_a: SimNode("A", mac_a, net_id, bus),
        mac_b: SimNode("B", mac_b, net_id, bus),
        mac_c: SimNode("C", mac_c, net_id, bus),
        mac_d: SimNode("D", mac_d, net_id, bus),
    }
    bus.nodes = nodes

    # 1. Quick-join without any hardcoded MACs
    for n in nodes.values():
        n.boot_join()
    bus.step_all()
    assert all(n.joined for n in nodes.values()), "All nodes must quick-join"
    assert nodes[mac_a].neighbors == {mac_b}
    assert nodes[mac_b].neighbors == {mac_a, mac_c}

    # 2. Beacon convergence across 3 hops
    for n in nodes.values():
        n.send_beacon()
    bus.step_all()
    assert nodes[mac_a].routes[mac_d] == (mac_b, 3), f"Expected (B, 3), got {nodes[mac_a].routes.get(mac_d)}"
    assert nodes[mac_d].routes[mac_a] == (mac_c, 3), f"Expected (C, 3), got {nodes[mac_d].routes.get(mac_a)}"

    # 3. Routed 3-hop unicast A -> D with end-to-end ACK D -> A
    tx_before = bus.tx_count
    seq = nodes[mac_a].send_unicast(mac_d, b"Hello across 3 hops!", req_ack=True)
    bus.step_all()
    tx_used = bus.tx_count - tx_before

    assert nodes[mac_d].received_data == [(mac_a, b"Hello across 3 hops!", 3)]
    assert nodes[mac_a].received_acks == [(mac_d, seq)]
    assert tx_used == 6, f"Expected exact 6 unicast hops (3 data + 3 ack), got {tx_used}"

    # 4. Corrupt CRC rejection
    bad_wire = bytearray(encode_frame(PKT_BEACON, net_id, mac_a, BROADCAST_MAC, 99, 7, 0))
    bad_wire[10] ^= 0xFF
    assert decode_frame(bytes(bad_wire), net_id) is None

    # 5. 50-node mesh simulation (5x10 grid with diagonal links -> max 9 hops, or 5x10 with 8-way adjacency -> max 9 hops;
    #    actually in 5x10 with 8-way adjacency, corner (0,0) to (4,9) is max(4,9)=9, so let's use 7x8=56 or 5x10 with ttl=7 on 7x7+1 = 50 nodes!)
    #    In a 7x7 grid + 1 node (50 nodes) with 8-way neighbor links, max distance from corner (0,0) to (6,6) is 6 hops <= TTL 7!
    grid_links = {}
    grid_macs = []
    for idx in range(50):
        grid_macs.append(bytes([0xBB, 0x00, 0x00, 0x00, 0x00, idx + 1]))
    coords = [(i // 7, i % 7) for i in range(49)] + [(7, 3)]
    for i, (r1, c1) in enumerate(coords):
        nbrs = set()
        for j, (r2, c2) in enumerate(coords):
            if i != j and max(abs(r1 - r2), abs(c1 - c2)) <= 1:
                nbrs.add(grid_macs[j])
        grid_links[grid_macs[i]] = nbrs

    bus50 = RadioBus(grid_links)
    nodes50 = {m: SimNode(f"N{i+1}", m, net_id, bus50) for i, m in enumerate(grid_macs)}
    bus50.nodes = nodes50

    for n in nodes50.values():
        n.boot_join()
    bus50.step_all()
    assert all(n.joined for n in nodes50.values()), "All 50 nodes must quick-join"

    for n in nodes50.values():
        n.send_beacon()
    bus50.step_all()

    # Verify corner-to-corner 6-hop unicast + ACK across 50-node mesh
    src50, dst50 = grid_macs[0], grid_macs[48]  # (0,0) -> (6,6) = 6 hops
    assert dst50 in nodes50[src50].routes, "Corner node must have route to opposite corner in 50-node mesh"
    assert nodes50[src50].routes[dst50][1] == 6
    tx50_before = bus50.tx_count
    seq50 = nodes50[src50].send_unicast(dst50, b"50-node mesh test!", req_ack=True)
    bus50.step_all()
    tx50_used = bus50.tx_count - tx50_before
    assert nodes50[dst50].received_data == [(src50, b"50-node mesh test!", 6)]
    assert nodes50[src50].received_acks == [(dst50, seq50)]
    assert tx50_used == 12, f"Expected 12 unicast transmissions (6 data + 6 ack), got {tx50_used}"

    print("ALL MESH SIMULATION CHECKS PASSED!")
    print(f"4-node 3-hop unicast + ACK: {tx_used} transmissions.")
    print(f"50-node 6-hop unicast + ACK: {tx50_used} transmissions (all 50 joined & converged).")


if __name__ == "__main__":
    main()
