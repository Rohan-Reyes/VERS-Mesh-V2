"""
VERS evidence tools for the paper (evaluation sections IV.1-IV.3). Standard library only.

  python tools/vers_analysis.py trials   trials.csv     # detection statistics
  python tools/vers_analysis.py delivery delivery.csv   # application-level PDR per origin (from msg_ctr)
  python tools/vers_analysis.py power    power.csv      # battery-only endurance / discharge summary
  python tools/vers_analysis.py record   power.csv --broker <broker-ip>   # log battery from MQTT

trials.csv columns : trial_id, subsystem, condition, truth (1 = real hazard, 0 = negative control),
                     detected (1/0), stimulus_ms, detect_ms, alert_ms  (timestamps optional)
delivery.csv       : the --log file written by pi_receiver/serial_to_mqtt.py
power.csv          : time_s, node, battery_v, battery_pct  (written by `record`)
"""
import csv
import math
import statistics
import sys
from collections import defaultdict


# ---------------------------------------------------------------- statistics
def wilson(k, n, z=1.959964):
    """95 % Wilson score interval for k successes in n trials -> (low, high) as fractions."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def confusion(rows):
    tp = sum(1 for r in rows if r["truth"] == 1 and r["detected"] == 1)
    fn = sum(1 for r in rows if r["truth"] == 1 and r["detected"] == 0)
    fp = sum(1 for r in rows if r["truth"] == 0 and r["detected"] == 1)
    tn = sum(1 for r in rows if r["truth"] == 0 and r["detected"] == 0)
    return tp, fn, fp, tn


def metrics(tp, fn, fp, tn):
    sens = tp / (tp + fn) if tp + fn else float("nan")
    spec = tn / (tn + fp) if tn + fp else float("nan")
    prec = tp / (tp + fp) if tp + fp else float("nan")
    f1 = 2 * prec * sens / (prec + sens) if tp and (prec + sens) else 0.0
    return dict(sensitivity=sens, specificity=spec, precision=prec, f1=f1,
                sens_ci=wilson(tp, tp + fn), spec_ci=wilson(tn, tn + fp))


def describe(xs):
    xs = sorted(xs)
    if not xs:
        return "n=0"
    q = lambda f: xs[min(len(xs) - 1, int(round(f * (len(xs) - 1))))]
    sd = statistics.stdev(xs) if len(xs) > 1 else 0.0
    return "n=%d mean=%.3f sd=%.3f median=%.3f p95=%.3f min=%.3f max=%.3f" % (
        len(xs), statistics.mean(xs), sd, q(0.5), q(0.95), xs[0], xs[-1])


def cmd_trials(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            r["truth"] = int(r["truth"])
            r["detected"] = int(r["detected"])
            rows.append(r)
    by = defaultdict(list)
    for r in rows:
        by[r["subsystem"]].append(r)
    for sub, rs in sorted(by.items()):
        tp, fn, fp, tn = confusion(rs)
        m = metrics(tp, fn, fp, tn)
        print("== %s: %d trials (%d positive, %d negative controls)" % (sub, len(rs), tp + fn, fp + tn))
        print("   confusion  TP=%d FN=%d FP=%d TN=%d" % (tp, fn, fp, tn))
        print("   sensitivity %.1f %% (95 %% CI %.1f-%.1f)   specificity %.1f %% (95 %% CI %.1f-%.1f)" % (
            100 * m["sensitivity"], 100 * m["sens_ci"][0], 100 * m["sens_ci"][1],
            100 * m["specificity"], 100 * m["spec_ci"][0], 100 * m["spec_ci"][1]))
        print("   precision %.1f %%   F1 %.3f" % (100 * m["precision"], m["f1"]))
        for a, b, label in (("stimulus_ms", "detect_ms", "stimulus -> sensor detection"),
                            ("detect_ms", "alert_ms", "detection -> alert received"),
                            ("stimulus_ms", "alert_ms", "stimulus -> alert received (end-to-end)")):
            d = [(float(r[b]) - float(r[a])) / 1000 for r in rs
                 if r.get(a) not in (None, "") and r.get(b) not in (None, "") and r["detected"] == 1]
            if d:
                print("   %-42s s: %s" % (label, describe(d)))


def cmd_delivery(path):
    """PDR from signed counters: every origin numbers its frames, so gaps are real end-to-end losses."""
    seen = defaultdict(set)
    published = acked = 0
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if r["event"] == "published" and r["origin"] and r["msg_ctr"] not in ("", "0"):
                seen[r["origin"]].add(int(r["msg_ctr"]))
                published += 1
            elif r["event"] == "acked":
                acked += 1
    total_exp = total_got = 0
    print("origin              boot-epochs  expected  received  lost   PDR")
    for origin, ctrs in sorted(seen.items()):
        epochs = defaultdict(list)
        for c in ctrs:
            epochs[c >> 20].append(c & 0xFFFFF)
        exp = sum(max(v) - min(v) + 1 for v in epochs.values())
        got = len(ctrs)
        total_exp += exp
        total_got += got
        print("%-18s  %11d  %8d  %8d  %4d  %.5f %%" % (origin, len(epochs), exp, got, exp - got, 100.0 * got / exp))
    if total_exp:
        lo, hi = wilson(total_got, total_exp)
        print("ALL                              %8d  %8d  %4d  %.5f %% (95 %% CI %.5f-%.5f)" % (
            total_exp, total_got, total_exp - total_got, 100.0 * total_got / total_exp, 100 * lo, 100 * hi))
    print("publish events: %d, broker-confirmed alerts: %d" % (published, acked))
    print("note: counters cover only frames that reached the backend path; frames sent before the first or after"
          " the last received counter of an epoch are not counted.")


def cmd_power(path):
    by = defaultdict(list)
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            by[r["node"]].append((float(r["time_s"]), float(r["battery_v"]), float(r.get("battery_pct") or 0)))
    for node, pts in sorted(by.items()):
        pts.sort()
        hours = (pts[-1][0] - pts[0][0]) / 3600
        dv = pts[0][1] - pts[-1][1]
        rate = dv / hours if hours else 0
        print("== %s: %.2f h logged, %.3f V -> %.3f V (%.1f %% -> %.1f %%), %.4f V/h" % (
            node, hours, pts[0][1], pts[-1][1], pts[0][2], pts[-1][2], rate))
        if rate > 0:
            print("   linear estimate to 6.0 V (2S empty): %.1f h more" % ((pts[-1][1] - 6.0) / rate))


def cmd_record(path, broker):
    import json
    import time
    import paho.mqtt.client as mqtt
    f = open(path, "a", newline="")
    w = csv.writer(f)
    if f.tell() == 0:
        w.writerow(["time_s", "node", "battery_v", "battery_pct"])

    def on_message(c, u, msg):
        try:
            j = json.loads(msg.payload)
            mv = j.get("sensors", {}).get("batt_mv") or j.get("batt_mv")
            v = (mv / 1000.0) if mv else float("nan")
            w.writerow(["%.1f" % time.time(), j.get("id", msg.topic), "%.3f" % v, j.get("battery", "")])
            f.flush()
        except Exception as e:
            print("skip:", e)

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="vers-power-logger")
    c.on_message = on_message
    c.connect(broker, 1883, 30)
    c.subscribe("vers/data/+")
    print("logging battery telemetry to", path, "(Ctrl+C to stop)")
    c.loop_forever()


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    cmd, path = sys.argv[1], sys.argv[2]
    if cmd == "trials":
        cmd_trials(path)
    elif cmd == "delivery":
        cmd_delivery(path)
    elif cmd == "power":
        cmd_power(path)
    elif cmd == "record":
        cmd_record(path, sys.argv[sys.argv.index("--broker") + 1] if "--broker" in sys.argv else "localhost")
    else:
        print(__doc__)
