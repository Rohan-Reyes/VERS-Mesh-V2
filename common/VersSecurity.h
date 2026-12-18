#pragma once
/*
 * VERS V2 message authentication + replay protection (ESP-NOW mesh and 433 MHz LoRa).
 *
 * Every application payload is sent as:   payload | origin MAC (6) | counter (4, LE) | tag (8)
 *   tag     = first 8 bytes of HMAC-SHA256(network key, "VERS2" | payload | origin | counter)
 *   counter = (boot count << 20) | per-boot sequence; the boot count lives in NVS, so a reboot never
 *             reuses counter values and receivers can reject anything not newer than the last frame
 *             they accepted from that origin.
 * Relays (mesh hops, the LoRa bridge) forward sealed frames unchanged, so the origin's identity and
 * counter survive multi-hop delivery; a second copy arriving by another path is rejected as a replay,
 * which doubles as duplicate suppression.
 *
 * This authenticates (integrity + origin + freshness); it does not encrypt. Alerts are not secret, but
 * forged warnings and replayed readings are rejected. tests/test_vers_auth.py mirrors this format.
 */
#include <Arduino.h>
#include <Preferences.h>
#include <string.h>
#include "mbedtls/md.h"
// A private key in the git-ignored VersNetKey.local.h (tools/gen_netkey.py) takes precedence over the public demo key.
#if __has_include("VersNetKey.local.h")
#include "VersNetKey.local.h"
#else
#include "VersNetKey.h"
#endif

namespace vers_sec {

static constexpr size_t ORIGIN_LEN  = 6;
static constexpr size_t CTR_LEN     = 4;
static constexpr size_t TAG_LEN     = 8;
static constexpr size_t TRAILER_LEN = ORIGIN_LEN + CTR_LEN + TAG_LEN;   // 18
static constexpr uint8_t DOMAIN[5]  = {'V', 'E', 'R', 'S', '2'};

// SHA-256 over a list of chunks with the mbedtls message-digest API (HMAC helpers are not available on
// every mbedtls build, so HMAC is composed below per RFC 2104).
inline bool sha256Chunks(const uint8_t* const* parts, const size_t* lens, size_t n, uint8_t out[32]) {
    mbedtls_md_context_t md;
    mbedtls_md_init(&md);
    const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    bool ok = info && mbedtls_md_setup(&md, info, 0) == 0 && mbedtls_md_starts(&md) == 0;
    for (size_t i = 0; ok && i < n; ++i) ok = mbedtls_md_update(&md, parts[i], lens[i]) == 0;
    ok = ok && mbedtls_md_finish(&md, out) == 0;
    mbedtls_md_free(&md);
    return ok;
}

inline bool computeTag(const uint8_t* key, size_t keyLen, const uint8_t* payload, size_t len,
                       const uint8_t origin[ORIGIN_LEN], uint32_t ctr, uint8_t out[TAG_LEN]) {
    uint8_t k0[64] = {0};                         // keys longer than the block are hashed first
    if (keyLen > 64) {
        const uint8_t* p[1] = {key};
        const size_t l[1] = {keyLen};
        if (!sha256Chunks(p, l, 1, k0)) return false;
    } else {
        memcpy(k0, key, keyLen);
    }
    uint8_t ipad[64], opad[64];
    for (int i = 0; i < 64; ++i) { ipad[i] = k0[i] ^ 0x36; opad[i] = k0[i] ^ 0x5C; }
    const uint8_t c[4] = {uint8_t(ctr), uint8_t(ctr >> 8), uint8_t(ctr >> 16), uint8_t(ctr >> 24)};
    uint8_t inner[32], full[32];
    const uint8_t* ip[5] = {ipad, DOMAIN, payload, origin, c};
    const size_t il[5] = {64, sizeof(DOMAIN), len, ORIGIN_LEN, 4};
    if (!sha256Chunks(ip, il, 5, inner)) return false;
    const uint8_t* op[2] = {opad, inner};
    const size_t ol[2] = {64, 32};
    if (!sha256Chunks(op, ol, 2, full)) return false;
    memcpy(out, full, TAG_LEN);
    return true;
}

inline bool tagEqual(const uint8_t* a, const uint8_t* b) {   // constant time
    uint8_t d = 0;
    for (size_t i = 0; i < TAG_LEN; ++i) d |= a[i] ^ b[i];
    return d == 0;
}

// Boot self-test against a vector produced by tests/test_vers_auth.py (fixed test key, not the network key).
inline bool selfTest() {
    static const uint8_t key[16] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15};
    static const uint8_t payload[3] = {0x22, 'O', 'K'};
    static const uint8_t origin[6] = {0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF};
    static const uint8_t expect[TAG_LEN] = VERS_AUTH_SELFTEST_TAG;
    uint8_t tag[TAG_LEN];
    return computeTag(key, sizeof(key), payload, sizeof(payload), origin, 0x00100001UL, tag) && tagEqual(tag, expect);
}

class Sealer {
public:
    void begin(const uint8_t selfMac[ORIGIN_LEN]) {
        memcpy(origin_, selfMac, ORIGIN_LEN);
        Preferences p;
        p.begin("vers_sec", false);
        boot_ = p.getUInt("boot", 0) + 1;
        p.putUInt("boot", boot_);
        p.end();
        seq_ = 0;
    }
    uint32_t bootCount() const { return boot_; }

    // Writes payload + trailer to out. Returns total length or 0 if it does not fit.
    size_t seal(const uint8_t* payload, size_t len, uint8_t* out, size_t outMax) {
        if (len + TRAILER_LEN > outMax) return 0;
        if (seq_ >= 0xFFFFF) {                    // 1M frames in one boot: advance the epoch
            Preferences p;
            p.begin("vers_sec", false);
            boot_ = p.getUInt("boot", boot_) + 1;
            p.putUInt("boot", boot_);
            p.end();
            seq_ = 0;
        }
        const uint32_t ctr = (boot_ << 20) | (++seq_ & 0xFFFFF);
        if (out != payload) memmove(out, payload, len);
        memcpy(out + len, origin_, ORIGIN_LEN);
        uint8_t c[4] = {uint8_t(ctr), uint8_t(ctr >> 8), uint8_t(ctr >> 16), uint8_t(ctr >> 24)};
        memcpy(out + len + ORIGIN_LEN, c, CTR_LEN);
        if (!computeTag(VERS_NET_KEY, sizeof(VERS_NET_KEY), out, len, origin_, ctr, out + len + ORIGIN_LEN + CTR_LEN)) return 0;
        lastCtr_ = ctr;
        return len + TRAILER_LEN;
    }
    uint32_t lastCounter() const { return lastCtr_; }

private:
    uint8_t  origin_[ORIGIN_LEN] = {0};
    uint32_t boot_ = 0, seq_ = 0, lastCtr_ = 0;
};

enum class Verdict : uint8_t { OK, TOO_SHORT, BAD_TAG, REPLAY };

inline const char* verdictName(Verdict v) {
    switch (v) {
        case Verdict::OK:        return "OK";
        case Verdict::TOO_SHORT: return "TOO_SHORT";
        case Verdict::BAD_TAG:   return "BAD_TAG";
        default:                 return "REPLAY";
    }
}

class Verifier {
public:
    struct Stats { uint32_t ok = 0, tooShort = 0, badTag = 0, replay = 0; };

    // Checks a sealed frame. On OK, innerLen is the payload length and origin/ctr are filled in.
    Verdict verify(const uint8_t* in, size_t len, size_t& innerLen, uint8_t origin[ORIGIN_LEN], uint32_t& ctr) {
        if (len <= TRAILER_LEN) { ++stats_.tooShort; return Verdict::TOO_SHORT; }
        innerLen = len - TRAILER_LEN;
        memcpy(origin, in + innerLen, ORIGIN_LEN);
        const uint8_t* c = in + innerLen + ORIGIN_LEN;
        ctr = uint32_t(c[0]) | (uint32_t(c[1]) << 8) | (uint32_t(c[2]) << 16) | (uint32_t(c[3]) << 24);
        uint8_t tag[TAG_LEN];
        if (!computeTag(VERS_NET_KEY, sizeof(VERS_NET_KEY), in, innerLen, origin, ctr, tag) ||
            !tagEqual(tag, in + innerLen + ORIGIN_LEN + CTR_LEN)) {
            ++stats_.badTag;
            return Verdict::BAD_TAG;
        }
        Entry* e = find(origin);
        if (e && ctr <= e->ctr) { ++stats_.replay; return Verdict::REPLAY; }
        if (!e) e = alloc(origin);
        e->ctr = ctr;
        e->lastMs = millis();
        ++stats_.ok;
        return Verdict::OK;
    }
    // Peek without recording (used to check whether a frame is new before relaying it).
    bool isNewer(const uint8_t origin[ORIGIN_LEN], uint32_t ctr) {
        Entry* e = find(origin);
        return !e || ctr > e->ctr;
    }
    const Stats& stats() const { return stats_; }

private:
    struct Entry { uint8_t mac[ORIGIN_LEN]; uint32_t ctr; uint32_t lastMs; bool used; };
    static constexpr size_t N = 64;    // 50-node barangay + gateways
    Entry table_[N] = {};
    Stats stats_;

    Entry* find(const uint8_t m[ORIGIN_LEN]) {
        for (auto& e : table_) if (e.used && memcmp(e.mac, m, ORIGIN_LEN) == 0) return &e;
        return nullptr;
    }
    Entry* alloc(const uint8_t m[ORIGIN_LEN]) {
        Entry* victim = &table_[0];
        for (auto& e : table_) {
            if (!e.used) { victim = &e; break; }
            if (e.lastMs < victim->lastMs) victim = &e;
        }
        memcpy(victim->mac, m, ORIGIN_LEN);
        victim->ctr = 0;
        victim->used = true;
        return victim;
    }
};

inline bool usingDefaultKey() { return VERS_NET_KEY_IS_DEFAULT != 0; }

}  // namespace vers_sec
