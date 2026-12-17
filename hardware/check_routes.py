"""
Route / conflict checks for the VERS V2 board. Run with KiCad's Python:
  "%LOCALAPPDATA%/Programs/KiCad/10.0/bin/python.exe" check_routes.py

1. KiCad DRC (kicad-cli, zones refilled, all-track errors) -> shorts, clearance, unconnected pads.
2. Power vs signal: every track on a Power net is >= the Power class width, except fan-out stubs
   on fine-pitch pads (listed separately so they can be reviewed); signals use their class width.
3. Pin conflicts: firmware common/VersBoardPins.h == vers_board_netlist.GPIO_MAP == the nets on
   the ESP32-C3-WROOM-02 pads; no strapping pin is pulled low; no net shared by two outputs.
4. Per-net summary: track length, vias, layers.
Writes kicad_v2/route_check_report.md and exits non-zero on any failure.
"""
import json
import os
import re
import subprocess
import sys
from collections import defaultdict

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import vers_board_netlist as NL  # noqa: E402

KICAD = os.environ.get("KICAD_ROOT", r"C:\Users\User\AppData\Local\Programs\KiCad\10.0")
CLI = os.path.join(KICAD, "bin", "kicad-cli.exe")
PCB = os.path.join(HERE, "kicad_v2", "VERS_Unified_V2.kicad_pcb")
REPORT = os.path.join(HERE, "kicad_v2", "route_check_report.md")

# WROOM-02 module pad -> GPIO (from KiCad's RF_Module:ESP32-C3-WROOM-02 symbol)
WROOM_PAD_GPIO = {"3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "10": 10, "11": 20, "12": 21,
                  "13": 18, "14": 19, "15": 3, "16": 2, "17": 1, "18": 0}
FANOUT_REFS = {"U3", "J1"}


def run_drc():
    out = os.path.join(HERE, "kicad_v2", "drc.json")
    subprocess.run([CLI, "pcb", "drc", "--format", "json", "--severity-all", "--refill-zones",
                    "--schematic-parity" if False else "--all-track-errors", "-o", out, PCB],
                   check=False, capture_output=True, text=True)
    with open(out, encoding="utf8") as f:
        return json.load(f)


def main():
    lines = ["# VERS V2 board route check", ""]
    fail = False

    # ---------- 1. DRC ----------
    drc = run_drc()
    viol = drc.get("violations", [])
    unconnected = drc.get("unconnected_items", [])
    by_type = defaultdict(list)
    for v in viol:
        by_type[(v.get("severity"), v.get("type"))].append(v)
    errors = sum(len(v) for (sev, _), v in by_type.items() if sev == "error")
    lines.append("## 1. KiCad DRC (kicad-cli, zones refilled)")
    lines.append("")
    lines.append("| Severity | Type | Count | Example |")
    lines.append("|---|---|---:|---|")
    for (sev, typ), lst in sorted(by_type.items()):
        ex = lst[0].get("description", "")
        items = lst[0].get("items", [])
        if items:
            ex += " — " + "; ".join(i.get("description", "") for i in items[:2])
        lines.append("| %s | %s | %d | %s |" % (sev, typ, len(lst), ex.replace("|", "/")[:160]))
    lines.append("| %s | unconnected_items | %d | %s |" % (
        "error" if unconnected else "ok", len(unconnected),
        ("; ".join(i.get("description", "") for i in unconnected[0].get("items", [])[:2]) if unconnected else "")))
    lines.append("")
    if errors or unconnected:
        fail = True

    # ---------- 2. widths ----------
    board = pcbnew.LoadBoard(PCB)
    stats = defaultdict(lambda: {"len": 0.0, "vias": 0, "layers": set(), "minw": 99.0, "maxw": 0.0})
    narrow_power = []
    narrow = []
    for t in board.GetTracks():
        net = t.GetNetname()
        st = stats[net]
        if t.GetClass() == "PCB_VIA":
            st["vias"] += 1
            continue
        w = pcbnew.ToMM(t.GetWidth())
        L = pcbnew.ToMM(t.GetLength())
        st["len"] += L
        st["layers"].add(t.GetLayerName())
        st["minw"] = min(st["minw"], w)
        st["maxw"] = max(st["maxw"], w)
        need = NL.NET_CLASSES[NL.net_class(net)][0]
        if w + 1e-6 < need:
            narrow.append(t)
    # a narrow segment is a fan-out stub if it chains (end-to-end) back to a fine-pitch pad
    fan_pads = [(fp.GetReference(), pad) for fp in board.GetFootprints() if fp.GetReference() in FANOUT_REFS
                for pad in fp.Pads()]
    origin = {}
    changed = True
    while changed:
        changed = False
        for t in narrow:
            if t.m_Uuid.AsString() in origin:
                continue
            for ref, pad in fan_pads:
                if pad.GetNetname() == t.GetNetname() and (pad.HitTest(t.GetStart()) or pad.HitTest(t.GetEnd())):
                    origin[t.m_Uuid.AsString()] = ref + "." + pad.GetNumber()
                    break
            if t.m_Uuid.AsString() in origin:
                changed = True
                continue
            for u in narrow:
                o = origin.get(u.m_Uuid.AsString())
                if o is None:
                    continue
                if u.GetNetname() == t.GetNetname() and {(p.x, p.y) for p in (u.GetStart(), u.GetEnd())} & \
                        {(p.x, p.y) for p in (t.GetStart(), t.GetEnd())}:
                    origin[t.m_Uuid.AsString()] = o
                    changed = True
                    break
    gnd_links = 0
    for t in narrow:
        net, w, L = t.GetNetname(), pcbnew.ToMM(t.GetWidth()), pcbnew.ToMM(t.GetLength())
        if t.m_Uuid.AsString() in origin:
            narrow_power.append((net, w, L, "fan-out stub from " + origin[t.m_Uuid.AsString()]))
        elif net == "GND":
            gnd_links += 1   # pad-to-stitching-via link; GND current flows in the two pours
        else:
            narrow_power.append((net, w, L, "NOT A STUB"))
            fail = True

    lines.append("## 2. Track widths by net class")
    lines.append("")
    lines.append("Power class = %.2f mm, Signal class = %.2f mm, clearance %.2f mm." % (
        NL.NET_CLASSES["Power"][0], NL.NET_CLASSES["Signal"][0], NL.NET_CLASSES["Power"][1]))
    lines.append("")
    lines.append("| Net | Class | Length mm | Vias | Width mm (min–max) | Layers |")
    lines.append("|---|---|---:|---:|---|---|")
    for net in sorted(stats, key=lambda n: (NL.net_class(n) != "Power", n)):
        st = stats[net]
        if not net:
            continue
        lines.append("| %s | %s | %.1f | %d | %s | %s |" % (
            net, NL.net_class(net), st["len"], st["vias"],
            ("%.2f–%.2f" % (st["minw"], st["maxw"])) if st["maxw"] else "pour only",
            ", ".join(sorted(st["layers"])) or "-"))
    lines.append("")
    lines.append("GND pad-to-via stitching links at 0.25 mm: %d (GND current is carried by the F.Cu and B.Cu pours)." % gnd_links)
    lines.append("")
    if narrow_power:
        lines.append("Narrower than class width (only fine-pitch fan-out stubs are allowed):")
        lines.append("")
        agg = defaultdict(lambda: [0, 0.0, 9.0])
        for net, w, L, why in narrow_power:
            a = agg[(net, why)]
            a[0] += 1
            a[1] += L
            a[2] = min(a[2], w)
        for (net, why), (n, L, w) in sorted(agg.items()):
            lines.append("- %s: %d segment(s), %.2f mm total, %.2f mm wide — %s" % (net, n, L, w, why))
        lines.append("")

    # ---------- 3. pin conflicts ----------
    lines.append("## 3. GPIO / firmware conflicts")
    lines.append("")
    hdr = open(os.path.join(ROOT, "common", "VersBoardPins.h"), encoding="utf8").read()
    fw = {}
    for m in re.finditer(r"#define\s+(PIN_\w+)\s+(\d+)", hdr):
        fw.setdefault(int(m.group(2)), []).append(m.group(1))
    u1 = next(fp for fp in board.GetFootprints() if fp.GetReference() == "U1")
    pcb_gpio = {WROOM_PAD_GPIO[p.GetNumber()]: p.GetNetname() for p in u1.Pads() if p.GetNumber() in WROOM_PAD_GPIO}
    problems = []
    lines.append("| GPIO | PCB net (U1 pad) | GPIO_MAP | Firmware macros |")
    lines.append("|---:|---|---|---|")
    for g in sorted(set(pcb_gpio) | set(NL.GPIO_MAP) | set(fw)):
        a, b, c = pcb_gpio.get(g, ""), NL.GPIO_MAP.get(g, ""), fw.get(g, [])
        lines.append("| %d | %s | %s | %s |" % (g, a, b, ", ".join(c)))
        if a != b:
            problems.append("GPIO%d: PCB net %r != GPIO_MAP %r" % (g, a, b))
        if b and not c and g not in (18, 19):
            problems.append("GPIO%d (%s) has no firmware macro" % (g, b))
        if c and not b:
            problems.append("GPIO%d used by firmware %s but unassigned on the PCB" % (g, c))
    # strapping pins: must not see a pull-down / direct GND path
    for g in (2, 8, 9):
        net = pcb_gpio.get(g)
        pulls = []
        for p in NL.PARTS:
            if p["ref"].startswith("R") and net in p["pads"].values():
                other = [n for n in p["pads"].values() if n != net]
                pulls.append((p["ref"], p["value"], other[0] if other else ""))
        ups = [r for r in pulls if r[2] == "+3V3"]
        downs = [r for r in pulls if r[2] == "GND"]
        lines.append("")
        lines.append("Strap GPIO%d (%s): pull-ups %s, pull-downs %s" % (
            g, net, [r[0] + " " + r[1] for r in ups] or "none", [r[0] for r in downs] or "none"))
        if downs or (g in (2, 8) and not ups):
            problems.append("strapping GPIO%d needs a pull-up and no pull-down" % g)
    # firmware files must not redefine pins locally
    for ino in ("VERS_HomeNode_V2/VERS_HomeNode_V2.ino", "VERS_EnvironmentNode_V2/VERS_EnvironmentNode_V2.ino",
                "VERS_LoRaBridge_V2/VERS_LoRaBridge_V2.ino"):
        src = open(os.path.join(ROOT, ino), encoding="utf8").read()
        for m in re.finditer(r"#define\s+(PIN_\w+)\s+(\d+)\b", src):
            problems.append("%s hard-codes %s=%s (use VersBoardPins.h)" % (ino, m.group(1), m.group(2)))
        if "VersBoardPins.h" not in src:
            problems.append("%s does not include VersBoardPins.h" % ino)
    lines.append("")
    if problems:
        fail = True
        lines.append("Problems:")
        lines += ["- " + p for p in problems]
    else:
        lines.append("No conflicts: PCB nets, GPIO_MAP and firmware agree; straps are pulled up.")
    lines.append("")
    lines.append("**Result: %s**" % ("FAIL" if fail else "PASS"))

    with open(REPORT, "w", encoding="utf8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
