"""
Reference model of common/VersSecurity.h (run: python tests/test_vers_auth.py).

  * prints the boot self-test tag that VersNetKey.h must carry (VERS_AUTH_SELFTEST_TAG)
  * checks seal/verify, tamper rejection, wrong-key rejection, replay and duplicate-path rejection,
    counter epochs across reboots, and the trailer size limits for ESP-NOW and LoRa.
"""
import hashlib
import hmac
import struct

DOMAIN = b"VERS2"
TRAILER = 6 + 4 + 8


def tag(key, payload, origin, ctr):
    return hmac.new(key, DOMAIN + payload + origin + struct.pack("<I", ctr), hashlib.sha256).digest()[:8]


def seal(key, payload, origin, ctr):
    return payload + origin + struct.pack("<I", ctr) + tag(key, payload, origin, ctr)


class Verifier:
    def __init__(self, key):
        self.key, self.last = key, {}

    def verify(self, frame):
        if len(frame) <= TRAILER:
            return "TOO_SHORT", None
        inner, origin = frame[:-TRAILER], frame[-TRAILER:-12]
        ctr = struct.unpack("<I", frame[-12:-8])[0]
        if not hmac.compare_digest(tag(self.key, inner, origin, ctr), frame[-8:]):
            return "BAD_TAG", None
        if origin in self.last and ctr <= self.last[origin]:
            return "REPLAY", None
        self.last[origin] = ctr
        return "OK", inner


def selftest_vector():
    key = bytes(range(16))
    return tag(key, bytes([0x22]) + b"OK", bytes.fromhex("AABBCCDDEEFF"), 0x00100001)


def main():
    v = selftest_vector()
    print("VERS_AUTH_SELFTEST_TAG = {%s}" % ", ".join("0x%02X" % b for b in v))

    key = bytes(range(32))
    other = bytes(32)
    home = bytes.fromhex("A0B1C2D3E4F5")
    alert = bytes([0x22]) + b"V-Home-E4F5" + b"\0" + bytes([3, 0x20]) + b"HOME SOS TRIGGERED".ljust(28, b"\0")
    assert len(alert) == 43
    boot1 = 1 << 20
    f1 = seal(key, alert, home, boot1 | 1)
    assert len(f1) == 43 + 18 <= 250 - 32, "fits an ESP-NOW frame with mesh header"
    assert len(f1) <= 72, "fits LORA_MAX_BODY"

    rx = Verifier(key)
    assert rx.verify(f1) == ("OK", alert)
    assert rx.verify(f1)[0] == "REPLAY"                         # same frame via a second path / replay
    tampered = bytearray(f1)
    tampered[14] ^= 0x01                                        # flip alert level bit
    assert rx.verify(bytes(tampered))[0] == "BAD_TAG"
    forged = seal(other, alert, home, boot1 | 50)               # attacker without the network key
    assert rx.verify(forged)[0] == "BAD_TAG"
    spoof = bytearray(f1)
    spoof[43:49] = bytes.fromhex("010203040506")                # claim another origin
    assert rx.verify(bytes(spoof))[0] == "BAD_TAG"
    assert rx.verify(seal(key, alert, home, boot1 | 2))[0] == "OK"
    old = seal(key, alert, home, boot1 | 1)                     # captured earlier, replayed later
    assert rx.verify(old)[0] == "REPLAY"
    boot2 = 2 << 20                                             # node rebooted: new epoch is always newer
    assert rx.verify(seal(key, alert, home, boot2 | 1))[0] == "OK"
    assert rx.verify(seal(key, alert, home, boot1 | 999))[0] == "REPLAY"
    assert rx.verify(b"\x22" * 10)[0] == "TOO_SHORT"
    print("ALL VERS AUTH TESTS PASSED (seal/verify, tamper, forged key, origin spoof, replay, reboot epoch)")


if __name__ == "__main__":
    main()
