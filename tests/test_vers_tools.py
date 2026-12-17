"""Tests for tools/vers_analysis.py, pi_receiver/serial_to_mqtt.parse_line and the risk-score model
(run: python tests/test_vers_tools.py)."""
import contextlib
import csv
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "pi_receiver"))
import vers_analysis as va  # noqa: E402
from serial_to_mqtt import parse_line  # noqa: E402


def test_wilson_matches_evaluation():
    lo, hi = va.wilson(20, 20)                    # evaluation p.7: 20/20 -> 83.9-100 %
    assert abs(lo - 0.839) < 0.001 and hi == 1.0


def test_confusion_metrics():
    rows = [dict(truth=1, detected=1)] * 18 + [dict(truth=1, detected=0)] * 2 + \
           [dict(truth=0, detected=0)] * 19 + [dict(truth=0, detected=1)] * 1
    tp, fn, fp, tn = va.confusion(rows)
    assert (tp, fn, fp, tn) == (18, 2, 1, 19)
    m = va.metrics(tp, fn, fp, tn)
    assert abs(m["sensitivity"] - 0.9) < 1e-9 and abs(m["specificity"] - 0.95) < 1e-9


def test_delivery_pdr_from_counters():
    tmp = tempfile.mktemp(suffix=".csv")
    with open(tmp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pi_time", "topic", "ack_id", "event", "origin", "msg_ctr", "gw", "gw_rx_ms"])
        boot = 3 << 20
        for seq in range(1, 101):
            if seq in (40, 41):                   # two frames lost
                continue
            w.writerow([0, "vers/data/x", 0, "published", "AA:BB:CC:DD:EE:01", boot | seq, "g", 0])
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        va.cmd_delivery(tmp)
    os.remove(tmp)
    text = out.getvalue()
    assert "100        98     2  98.00000 %" in text, text


def test_parse_line():
    t, ack, payload = parse_line('PI_MQTT:{"topic":"vers/data/V-Home-01","ack":7,"payload":{"id":"V-Home-01"}}')
    assert t == "vers/data/V-Home-01" and ack == 7 and payload == '{"id":"V-Home-01"}'
    assert parse_line("[NODE] hello") is None


def fire_score(rise, dry, rate, persist_ms, strict):
    """Python mirror of vers_risk::fireScore (common/VersRisk.h) for calibration studies."""
    c = lambda v: max(0.0, min(1.0, v))
    s = 40 * c(rise / 7.0) + 25 * c(dry / 14.0) + 20 * c(rate / 3.0) + 15 * c(persist_ms / 30000)
    if strict and s < 80:
        s = 80
    return int(min(100, s + 0.5))


def test_fire_score_properties():
    assert fire_score(0, 0, 0, 0, False) == 0
    assert fire_score(3.5, 7.0, 0, 0, True) == 80          # strict-AND rule can never be suppressed
    assert fire_score(7.0, 0.0, 3.0, 30000, False) == 75   # dry sensor failed: heat + rate + persistence still critical
    assert fire_score(2.0, 3.0, 0.2, 0, False) < 25        # warm afternoon stays normal


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("PASS", name)
    print("ALL %d TOOL TESTS PASSED" % n)
