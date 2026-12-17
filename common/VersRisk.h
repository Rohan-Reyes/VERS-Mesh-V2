#pragma once
/*
 * VERS V2 calibratable risk scoring (evaluation item 4: replace strict-AND with weighted fusion).
 *
 * Fire (Home node, AHT20 only on the NSTF demo):
 *   score = 40 * temperature rise + 25 * humidity drop + 20 * rate of temperature rise + 15 * persistence
 *   (each term normalised 0..1). Bands: 0-24 normal, 25-49 advisory, 50-74 warning, 75-100 critical.
 *   The original strict-AND rule is kept as an override: if it fires, the score is at least 80, so a low
 *   fused score can never suppress a validated critical alarm.
 * Flood (Env node): rate of rise and estimated time to the warning depth.
 *
 * Weights and thresholds are starting points to be calibrated against logged trials
 * (tools/trial_stats.py computes sensitivity/specificity per threshold).
 */
#include <math.h>
#include <stdint.h>

namespace vers_risk {

struct FireWeights {
    float wRise = 40, wDry = 25, wRate = 20, wPersist = 15;
    float riseFullC = 7.0f;          // temperature rise (C) that saturates the term
    float dryFullPct = 14.0f;        // humidity drop (percentage points) that saturates the term
    float rateFullCPerMin = 3.0f;    // heating rate that saturates the term
    uint32_t persistFullMs = 30000;  // how long elevated conditions must last to saturate
};

enum Band : uint8_t { BAND_NORMAL = 0, BAND_ADVISORY = 1, BAND_WARNING = 2, BAND_CRITICAL = 3 };

inline float clamp01(float v) { return v < 0 ? 0 : (v > 1 ? 1 : v); }

inline uint8_t fireScore(float riseC, float dryPct, float rateCPerMin, uint32_t persistMs, bool strictAnd,
                         const FireWeights& w = FireWeights()) {
    float s = w.wRise * clamp01(riseC / w.riseFullC) + w.wDry * clamp01(dryPct / w.dryFullPct) +
              w.wRate * clamp01(rateCPerMin / w.rateFullCPerMin) +
              w.wPersist * clamp01(static_cast<float>(persistMs) / w.persistFullMs);
    if (strictAnd && s < 80) s = 80;                      // validated rule always wins
    return static_cast<uint8_t>(s > 100 ? 100 : s + 0.5f);
}

inline Band band(uint8_t score) {
    return score >= 75 ? BAND_CRITICAL : score >= 50 ? BAND_WARNING : score >= 25 ? BAND_ADVISORY : BAND_NORMAL;
}

// Fixed-interval history for rates (e.g. one sample every 10 s, 7 slots = 60 s span).
template <uint8_t N>
struct RateWindow {
    float v[N] = {0};
    uint8_t count = 0, head = 0;
    void push(float x) { v[head] = x; head = (head + 1) % N; if (count < N) ++count; }
    // change per minute across the window, given the sampling interval
    float perMinute(uint32_t intervalMs) const {
        if (count < 2) return 0;
        const float newest = v[(head + N - 1) % N];
        const float oldest = v[(head + N - count) % N];
        return (newest - oldest) * 60000.0f / (intervalMs * (count - 1));
    }
};

// Seconds until `level` reaches `threshold` at `ratePerMin`; 0xFFFF if not rising (or > 18 h).
inline uint16_t etaSeconds(float level, float threshold, float ratePerMin) {
    if (level >= threshold) return 0;
    if (ratePerMin <= 0.05f) return 0xFFFF;
    const float s = (threshold - level) / ratePerMin * 60.0f;
    return s > 65000 ? 0xFFFF : static_cast<uint16_t>(s);
}

}  // namespace vers_risk
