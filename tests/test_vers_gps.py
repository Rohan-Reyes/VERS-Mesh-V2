"""
Line-by-line Python mirror of the NMEA helpers in common/VersGps.h (checksumOk, coordToE6, parseGga),
checked against known sentences. There is no native C++ compiler on this machine, so the C++ itself is
only compile-checked by PlatformIO; keep this file in step with the header.
Run:  python tests/test_vers_gps.py
"""


def checksum_ok(s):
    if not s.startswith("$") or "*" not in s:
        return False
    body, _, tail = s[1:].partition("*")
    x = 0
    for ch in body:
        x ^= ord(ch)
    try:
        return len(tail) >= 2 and x == int(tail[:2], 16)
    except ValueError:
        return False


def coord_to_e6(f, hemi):
    if not f:
        return None
    int_part, _, dec = f.partition(".")
    if len(int_part) < 3 or not int_part.isdigit():
        return None
    deg_digits = len(int_part) - 2
    deg = int(int_part[:deg_digits])
    min1e5 = int(int_part[deg_digits:])
    d = 0
    for ch in dec:
        if not ch.isdigit() or d >= 5:
            break
        min1e5 = min1e5 * 10 + int(ch)
        d += 1
    min1e5 *= 10 ** (5 - d)
    e6 = deg * 1_000_000 + (min1e5 * 10) // 60
    if hemi in "SW":
        e6 = -e6
    elif hemi not in "NE" or not hemi:
        return None
    return e6


def parse_gga(line):
    if not checksum_ok(line) or line[3:7] != "GGA,":
        return None
    f = line.split("*")[0].split(",")
    if len(f) < 9 or not f[6] or int(f[6]) <= 0:
        return None
    lat = coord_to_e6(f[2], f[3][:1])
    lon = coord_to_e6(f[4], f[5][:1])
    if lat is None or lon is None:
        return None
    return dict(lat=lat, lon=lon, sats=int(f[7] or 0), hdop_x10=int(float(f[8] or 0) * 10 + 0.5))


def nmea(body):
    x = 0
    for ch in body:
        x ^= ord(ch)
    return "$%s*%02X" % (body, x)


def main():
    # 1. the textbook GGA sentence (checksum 47 is the published value)
    s = "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47"
    assert checksum_ok(s)
    g = parse_gga(s)
    assert g == dict(lat=48117300, lon=11516666, sats=8, hdop_x10=9), g

    # 2. Manila, ATGM336H talker ID GN (GPS+BeiDou)
    s = nmea("GNGGA,031522.000,1435.97000,N,12059.05200,E,1,11,0.8,12.0,M,0.0,M,,")
    g = parse_gga(s)
    assert g and abs(g["lat"] / 1e6 - 14.599500) < 1e-6 and abs(g["lon"] / 1e6 - 120.984200) < 1e-6, g

    # 3. southern / western hemispheres
    g = parse_gga(nmea("GPGGA,000000,3352.12800,S,15112.36000,W,1,05,1.2,0,M,0,M,,"))
    assert g["lat"] < 0 and g["lon"] < 0, g

    # 4. no fix (quality 0, as the module sends while searching) -> ignored
    assert parse_gga(nmea("GNGGA,031522.000,,,,,0,00,99.9,,,,,,")) is None

    # 5. corrupted byte -> checksum fails (this is also what rejects soil-ADC noise on GPIO1)
    bad = s[:20] + ("1" if s[20] != "1" else "2") + s[21:]
    assert not checksum_ok(bad) and parse_gga(bad) is None

    # 6. RMC/GSV and other sentences are not GGA
    assert parse_gga(nmea("GNRMC,031522.000,A,1435.97,N,12059.05,E,0.0,0.0,171226,,,A")) is None
    print("test_vers_gps: 6/6 PASS")


if __name__ == "__main__":
    main()
