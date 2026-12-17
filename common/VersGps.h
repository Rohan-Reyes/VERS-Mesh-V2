#pragma once
/*
 * Optional ATGM336H GPS (board rev 2.2: socket J9, solder jumper JP1 bridged 2-3).
 *
 * Hardware facts this code relies on:
 *   - GPS TXD reaches GPIO1 (PIN_GPS_RX) only when JP1 is bridged 2-3 (1-2 = soil sensor instead).
 *   - The GPS is powered through Q2 while GPIO8 (status LED) is LOW, so the LED is lit while it runs.
 *
 * Behaviour: every boot powers the GPS for up to 4 s to see whether a module answers on GPIO1
 * (checksummed NMEA). No answer = no module, or JP1 on soil: the GPS is switched off and detected()
 * stays false, so the Env node keeps reading soil. With a module and no stored fix, it waits for the
 * first good fix (GGA quality > 0, >= 4 satellites, HDOP <= 5), stores it in NVS and switches off.
 * With a stored fix it switches off as soon as the module is seen (begin(true) re-acquires). Nodes without GPS can be given coordinates at
 * build time with -DVERS_NODE_LAT=14.5995 -DVERS_NODE_LON=120.9842 (source = manual).
 *
 * Non-blocking: call begin() in setup(), poll() every loop(); poll() returns true once done.
 * While active() is true the sketch must not write the status LED.
 */
#include <Arduino.h>
#include <Preferences.h>
#include "VersBoardPins.h"

namespace vers_gps {

enum Source : uint8_t { SRC_NONE = 0, SRC_MANUAL = 1, SRC_GPS = 2, SRC_GPS_STORED = 3 };

struct Fix {
    int32_t latE6 = 0;      // degrees * 1e6
    int32_t lonE6 = 0;
    uint8_t source = SRC_NONE;
    uint8_t sats = 0;
    uint8_t hdop_x10 = 0;
    bool valid() const { return source != SRC_NONE; }
};

static constexpr uint32_t DETECT_MS      = 4000;     // no valid NMEA by then -> no module
static constexpr uint32_t ACQUIRE_MS     = 180000;   // cold start budget (ATGM336H ~32 s typical)
static constexpr uint8_t  MAX_HDOP_X10   = 50;
static constexpr uint32_t GPS_BAUD       = 9600;

// ---- NMEA helpers (pure functions, mirrored by tests/test_vers_gps.py) ----
inline int hexNibble(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

// "$....*HH": XOR of everything between '$' and '*'
inline bool checksumOk(const char* s) {
    if (!s || s[0] != '$') return false;
    uint8_t x = 0;
    const char* p = s + 1;
    while (*p && *p != '*') x ^= static_cast<uint8_t>(*p++);
    if (*p != '*') return false;
    int h = hexNibble(p[1]), l = hexNibble(p[2]);
    return h >= 0 && l >= 0 && x == ((h << 4) | l);
}

// ddmm.mmmm / dddmm.mmmm + hemisphere -> degrees * 1e6 (integer maths, no float rounding drift)
inline bool coordToE6(const char* f, char hemi, int32_t& out) {
    if (!f || !*f) return false;
    const char* dot = strchr(f, '.');
    int intLen = dot ? static_cast<int>(dot - f) : static_cast<int>(strlen(f));
    if (intLen < 3) return false;
    int degDigits = intLen - 2;
    int32_t deg = 0;
    for (int i = 0; i < degDigits; ++i) {
        if (!isdigit(static_cast<unsigned char>(f[i]))) return false;
        deg = deg * 10 + (f[i] - '0');
    }
    // minutes * 1e5 (up to 5 decimals)
    int64_t min1e5 = 0;
    for (int i = degDigits; i < intLen; ++i) min1e5 = min1e5 * 10 + (f[i] - '0');
    int dec = 0;
    if (dot) {
        for (const char* p = dot + 1; *p && isdigit(static_cast<unsigned char>(*p)) && dec < 5; ++p, ++dec)
            min1e5 = min1e5 * 10 + (*p - '0');
    }
    for (; dec < 5; ++dec) min1e5 *= 10;
    int64_t e6 = static_cast<int64_t>(deg) * 1000000 + (min1e5 * 10) / 60;   // min/60 deg
    if (hemi == 'S' || hemi == 'W') e6 = -e6;
    else if (hemi != 'N' && hemi != 'E') return false;
    out = static_cast<int32_t>(e6);
    return true;
}

// Parses $GPGGA / $GNGGA / $BDGGA. Returns true and fills f when the sentence carries a fix.
inline bool parseGga(const char* line, Fix& f) {
    if (!checksumOk(line)) return false;
    if (strlen(line) < 7 || strncmp(line + 3, "GGA,", 4) != 0) return false;
    char buf[100];
    strncpy(buf, line, sizeof(buf) - 1);
    buf[sizeof(buf) - 1] = 0;
    char* star = strchr(buf, '*');
    if (star) *star = 0;
    const char* field[15] = {nullptr};
    int n = 0;
    char* p = buf;
    field[n++] = p;
    while (*p && n < 15) {
        if (*p == ',') { *p = 0; field[n++] = p + 1; }
        ++p;
    }
    if (n < 9) return false;
    // 0 $xxGGA 1 time 2 lat 3 N/S 4 lon 5 E/W 6 quality 7 sats 8 hdop
    if (!field[6] || atoi(field[6]) <= 0) return false;
    int32_t lat, lon;
    if (!coordToE6(field[2], field[3][0], lat) || !coordToE6(field[4], field[5][0], lon)) return false;
    f.latE6 = lat;
    f.lonE6 = lon;
    f.sats = static_cast<uint8_t>(constrain(atoi(field[7]), 0, 255));
    float hd = atof(field[8]);
    f.hdop_x10 = static_cast<uint8_t>(constrain(static_cast<int>(hd * 10.0f + 0.5f), 0, 255));
    f.source = SRC_GPS;
    return true;
}

// ---- runtime ----
class Gps {
public:
    // forceAcquire: re-acquire even if a fix is stored (e.g. node was moved)
    void begin(bool forceAcquire = false) {
        loadStored();
        force_ = forceAcquire;
        pinMode(PIN_STATUS_LED, OUTPUT);
        digitalWrite(PIN_STATUS_LED, STATUS_LED_ON);         // Q2 on: GPS powered, LED lit
        Serial1.begin(GPS_BAUD, SERIAL_8N1, PIN_GPS_RX, -1);
        startMs_ = millis();
        len_ = 0;
        state_ = DETECTING;
        Serial.println("[GPS] powered, looking for NMEA on GPIO1");
    }

    bool active() const { return state_ == DETECTING || state_ == ACQUIRING; }
    bool detected() const { return detected_; }
    const Fix& fix() const { return fix_; }

    bool poll() {
        if (!active()) return true;
        while (Serial1.available()) {
            char c = static_cast<char>(Serial1.read());
            if (c == '$') len_ = 0;
            if (c == '\r' || c == '\n') {
                if (len_ > 6) { line_[len_] = 0; onLine(); }
                len_ = 0;
                if (!active()) return true;
            } else if (len_ < sizeof(line_) - 1) {
                line_[len_++] = c;
            }
        }
        const uint32_t el = millis() - startMs_;
        if (state_ == DETECTING && el > DETECT_MS) {
            Serial.println("[GPS] no module (or JP1 set to soil) - GPS off");
            finish();
        } else if (state_ == ACQUIRING && el > ACQUIRE_MS) {
            Serial.println("[GPS] no fix in time - keeping previous/manual location");
            finish();
        }
        return !active();
    }

private:
    enum State : uint8_t { IDLE, DETECTING, ACQUIRING, DONE };

    void onLine() {
        if (!checksumOk(line_)) return;
        if (!detected_) {
            detected_ = true;
            state_ = ACQUIRING;
            if (fix_.source == SRC_GPS_STORED && !force_) {
                Serial.println("[GPS] module detected, using stored fix");
                finish();
                return;
            }
            Serial.println("[GPS] module detected, waiting for a fix");
        }
        Fix f;
        if (parseGga(line_, f) && f.hdop_x10 <= MAX_HDOP_X10 && f.sats >= 4) {
            fix_ = f;
            store();
            Serial.printf("[GPS] fix %.6f, %.6f sats=%u hdop=%.1f\n", fix_.latE6 / 1e6, fix_.lonE6 / 1e6,
                          fix_.sats, fix_.hdop_x10 / 10.0f);
            finish();
        }
    }

    void finish() {
        Serial1.end();
        pinMode(PIN_GPS_RX, INPUT);                          // hand GPIO1 back (soil ADC on Env)
        digitalWrite(PIN_STATUS_LED, STATUS_LED_OFF);        // Q2 off
        state_ = DONE;
    }

    void loadStored() {
        Preferences p;
        if (p.begin("vers_gps", true)) {
            if (p.isKey("lat")) {
                fix_.latE6 = p.getInt("lat", 0);
                fix_.lonE6 = p.getInt("lon", 0);
                fix_.sats = p.getUChar("sats", 0);
                fix_.hdop_x10 = p.getUChar("hdop", 0);
                fix_.source = SRC_GPS_STORED;
            }
            p.end();
        }
#if defined(VERS_NODE_LAT) && defined(VERS_NODE_LON)
        if (!fix_.valid()) {
            fix_.latE6 = static_cast<int32_t>(VERS_NODE_LAT * 1e6);
            fix_.lonE6 = static_cast<int32_t>(VERS_NODE_LON * 1e6);
            fix_.source = SRC_MANUAL;
        }
#endif
    }

    void store() {
        Preferences p;
        if (p.begin("vers_gps", false)) {
            p.putInt("lat", fix_.latE6);
            p.putInt("lon", fix_.lonE6);
            p.putUChar("sats", fix_.sats);
            p.putUChar("hdop", fix_.hdop_x10);
            p.end();
        }
    }

    Fix fix_;
    State state_ = IDLE;
    bool detected_ = false;
    bool force_ = false;
    uint32_t startMs_ = 0;
    char line_[100];
    size_t len_ = 0;
};

}  // namespace vers_gps
