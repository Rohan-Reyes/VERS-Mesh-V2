"""
Build the VERS Mesh V2 unified carrier board in KiCad 10 from vers_board_netlist.py.

Run with KiCad's Python:
  "%LOCALAPPDATA%/Programs/KiCad/10.0/bin/python.exe" build_kicad_board.py [--no-route]

Steps: project-local VERS.pretty footprints + VRML models for the owned modules (TP5100, Mini560,
Ra-02 shield can) -> place library footprints with nets -> outline, holes, GND pours -> route
(vers_router.py) -> fill zones -> save -> BOM/CPL.
"""
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vers_board_netlist as NL  # noqa: E402

KICAD_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(pcbnew.__file__))) \
    if "KiCad" in pcbnew.__file__ else ""
KICAD_ROOT = os.environ.get("KICAD_ROOT", r"C:\Users\User\AppData\Local\Programs\KiCad\10.0")
FP_DIR = os.path.join(KICAD_ROOT, "share", "kicad", "footprints")

OUT = os.path.join(HERE, "kicad_v2")
LIB = os.path.join(OUT, "VERS.pretty")
MOD3D = os.path.join(OUT, "3d")
PCB_PATH = os.path.join(OUT, "VERS_Unified_V2.kicad_pcb")
OX, OY = 100.0, 100.0  # board origin on the KiCad page

mm = pcbnew.FromMM


def P(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


# ------------------------------------------------------------------------------------------
# VRML models (KiCad VRML units: 1 unit = 2.54 mm)
# ------------------------------------------------------------------------------------------
def _box(x0, y0, z0, x1, y1, z1, rgb, spec=0.2):
    s = 1 / 2.54
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    pts = ", ".join("%.4f %.4f %.4f" % (a * s, b * s, c * s) for a, b, c in v)
    faces = "0,3,2,1,-1, 4,5,6,7,-1, 0,1,5,4,-1, 1,2,6,5,-1, 2,3,7,6,-1, 3,0,4,7,-1"
    return ("Shape { appearance Appearance { material Material { diffuseColor %.3f %.3f %.3f "
            "specularColor %.2f %.2f %.2f shininess 0.4 } }\n geometry IndexedFaceSet { coord Coordinate "
            "{ point [ %s ] } coordIndex [ %s ] } }\n" % (*rgb, spec, spec, spec, pts, faces))


def _cyl(cx, cy, z0, z1, r, rgb, n=20, spec=0.2):
    import math
    s = 1 / 2.54
    pts = []
    for z in (z0, z1):
        for i in range(n):
            a = 2 * math.pi * i / n
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a), z))
    idx = []
    for i in range(n):
        j = (i + 1) % n
        idx.append("%d,%d,%d,%d,-1" % (i, j, n + j, n + i))
    idx.append(",".join(str(n - 1 - i) for i in range(n)) + ",-1")
    idx.append(",".join(str(n + i) for i in range(n)) + ",-1")
    p = ", ".join("%.4f %.4f %.4f" % (a * s, b * s, c * s) for a, b, c in pts)
    return ("Shape { appearance Appearance { material Material { diffuseColor %.3f %.3f %.3f "
            "specularColor %.2f %.2f %.2f shininess 0.4 } }\n geometry IndexedFaceSet { coord Coordinate "
            "{ point [ %s ] } coordIndex [ %s ] } }\n" % (*rgb, spec, spec, spec, p, ", ".join(idx)))


def write_wrl(name, shapes):
    os.makedirs(MOD3D, exist_ok=True)
    with open(os.path.join(MOD3D, name), "w") as f:
        f.write("#VRML V2.0 utf8\n" + "".join(shapes))


# Colours
BLUE_PCB = (0.08, 0.22, 0.62)
GREEN_PCB = (0.05, 0.35, 0.15)
BLACK = (0.05, 0.05, 0.06)
TIN = (0.55, 0.56, 0.58)
GOLD = (0.85, 0.65, 0.25)
DARK = (0.18, 0.18, 0.20)
COPPER = (0.72, 0.45, 0.20)


# Module bodies are drawn in footprint coordinates (mm, +y down in KiCad becomes -y in VRML).
def tp5100_model(w, h, standoff):
    z = standoff
    sh = []
    sh.append(_box(-w / 2, -h / 2, z, w / 2, h / 2, z + 1.2, BLUE_PCB))
    sh.append(_box(-2.5, -2.5, z + 1.2, 2.5, 2.5, z + 2.4, BLACK))           # TP5100 QFN
    sh.append(_box(3.5, -4.0, z + 1.2, 10.5, 3.0, z + 5.2, DARK))             # 4R7 inductor
    sh.append(_box(-10.0, 3.2, z + 1.2, -6.5, 5.2, z + 2.6, (0.75, 0.55, 0.15)))  # tant cap
    sh.append(_box(-10.0, -5.2, z + 1.2, -6.5, -3.2, z + 2.6, (0.75, 0.55, 0.15)))
    sh.append(_box(-4.0, 4.0, z + 1.2, -2.5, 5.0, z + 1.8, (0.9, 0.1, 0.1)))  # LEDs
    sh.append(_box(-1.5, 4.0, z + 1.2, 0.0, 5.0, z + 1.8, (0.1, 0.8, 0.2)))
    for x in (-w / 2 + 1.5, w / 2 - 1.5):
        for y in (-1.27, 1.27):
            sh.append(_box(x - 0.32, y - 0.32, -3.0, x + 0.32, y + 0.32, z + 1.7, GOLD))
            sh.append(_box(x - 1.27, y - 1.27, 0.0, x + 1.27, y + 1.27, 2.5, BLACK))
    return sh


def mini560_model(w, h, standoff):
    z = standoff
    sh = [_box(-w / 2, -h / 2, z, w / 2, h / 2, z + 1.2, BLACK)]
    sh.append(_box(-2.5, -3.5, z + 1.2, 4.5, 3.5, z + 4.6, DARK))            # shielded inductor
    sh.append(_cyl(1.0, 0.0, z + 4.6, z + 4.7, 2.2, (0.3, 0.3, 0.32)))
    sh.append(_box(-7.0, -1.2, z + 1.2, -4.5, 1.2, z + 2.2, BLACK))          # SOT-23-6
    sh.append(_box(6.0, -3.5, z + 1.2, 8.5, -1.5, z + 2.5, (0.70, 0.55, 0.35)))  # MLCC
    sh.append(_box(6.0, 1.5, z + 1.2, 8.5, 3.5, z + 2.5, (0.70, 0.55, 0.35)))
    for x in (-w / 2 + 1.2, w / 2 - 1.2):
        for y in (-1.27, 1.27):
            sh.append(_box(x - 0.32, y - 0.32, -3.0, x + 0.32, y + 0.32, z + 1.7, GOLD))
            sh.append(_box(x - 1.27, y - 1.27, 0.0, x + 1.27, y + 1.27, 2.5, BLACK))
    return sh


def ra02_model():
    # 17 x 16 mm board, castellated pads at x=+/-8 (KiCad footprint), shield can, IPEX at top right
    sh = [_box(-8.5, -8.0, 0.0, 8.5, 8.0, 0.8, GREEN_PCB)]
    sh.append(_box(-7.0, -6.8, 0.8, 7.0, 7.3, 2.9, TIN, spec=0.6))
    sh.append(_cyl(5.6, 7.1, 0.8, 2.0, 1.3, GOLD))
    sh.append(_cyl(5.6, 7.1, 2.0, 2.3, 0.6, TIN))
    for i in range(8):
        y = -7.0 + 2.0 * i
        for x in (-8.5, 8.5):
            sh.append(_box(x - 0.45, y - 0.45, 0.0, x + 0.45, y + 0.45, 0.82, GOLD))
    return sh


def atgm336h_model():
    """ATGM336H 5-pin breakout plugged into J9 (PinSocket 1x05 vertical, pins along -y in VRML).
    The module lies flat on its header above the socket and reaches into the board (-x here).
    Outline approximate (about 16 x 13 mm board, 12 x 12 mm ceramic patch): measure yours."""
    z0 = 8.5 + 2.5                                   # socket top + male header spacer
    yc = -5.08                                       # centre of the 5 pins
    sh = [_box(-1.27, yc - 6.35, 8.5, 1.27, yc + 6.35, z0, BLACK)]     # header spacer
    for i in range(5):
        y = -2.54 * i
        sh.append(_box(-0.32, y - 0.32, 6.0, 0.32, y + 0.32, z0 + 1.8, GOLD))
    sh.append(_box(-14.5, yc - 6.6, z0, 1.6, yc + 6.6, z0 + 1.2, BLUE_PCB))
    sh.append(_box(-13.0, yc - 6.0, z0 + 1.2, -1.0, yc + 6.0, z0 + 5.2, (0.78, 0.70, 0.52)))  # patch
    sh.append(_box(-11.0, yc - 4.0, z0 + 5.2, -3.0, yc + 4.0, z0 + 5.3, TIN, spec=0.6))
    sh.append(_cyl(-7.0, yc, z0 + 5.3, z0 + 5.6, 0.7, GOLD))                                  # feed pin
    return sh


def make_module_fp(name, w, h, pad_x, desc):
    """Header-mounted breakout module: 2 pads at each end, 2.54 mm pitch."""
    fp = pcbnew.FOOTPRINT(None)
    fp.SetFPID(pcbnew.LIB_ID("VERS", name))
    fp.SetLibDescription(desc)
    fp.SetAttributes(pcbnew.FP_THROUGH_HOLE)
    num = 1
    for x in (-pad_x, pad_x):
        for y in (-1.27, 1.27):
            pad = pcbnew.PAD(fp)
            pad.SetNumber(str(num))
            pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetShape(pcbnew.PAD_SHAPE_RECT if num == 1 else pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetSize(pcbnew.VECTOR2I(mm(1.7), mm(1.7)))
            pad.SetDrillSize(pcbnew.VECTOR2I(mm(1.0), mm(1.0)))
            pad.SetLayerSet(pad.PTHMask())
            pad.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
            fp.Add(pad)
            num += 1
    for layer, grow in ((pcbnew.F_SilkS, 0.15), (pcbnew.F_CrtYd, 0.5), (pcbnew.F_Fab, 0.0)):
        r = pcbnew.PCB_SHAPE(fp)
        r.SetShape(pcbnew.SHAPE_T_RECT)
        r.SetStart(pcbnew.VECTOR2I(mm(-w / 2 - grow), mm(-h / 2 - grow)))
        r.SetEnd(pcbnew.VECTOR2I(mm(w / 2 + grow), mm(h / 2 + grow)))
        r.SetLayer(layer)
        r.SetWidth(mm(0.12 if layer != pcbnew.F_CrtYd else 0.05))
        fp.Add(r)
    m = pcbnew.FP_3DMODEL()
    m.m_Filename = "${KIPRJMOD}/3d/%s.wrl" % name
    fp.Models().append(m)
    fp.Reference().SetLayer(pcbnew.F_SilkS)
    fp.Value().SetLayer(pcbnew.F_Fab)
    return fp


# Approximate outlines: MEASURE your modules and edit w/h/pad_x before ordering boards.
MODULES = {
    "TP5100_Module": dict(w=25.0, h=16.0, pad_x=11.0, standoff=6.0,
                          desc="TP5100 2S charger breakout on 2x2 headers (outline approximate)"),
    "Mini560_Module": dict(w=20.0, h=11.0, pad_x=8.8, standoff=6.0,
                           desc="Mini560 buck breakout on 2x2 headers (outline approximate)"),
}


def build_library():
    if not os.path.isdir(LIB):
        os.makedirs(OUT, exist_ok=True)
        pcbnew.PCB_IO_KICAD_SEXPR().CreateLibrary(LIB)
    for name, d in MODULES.items():
        fp = make_module_fp(name, d["w"], d["h"], d["pad_x"], d["desc"])
        pcbnew.PCB_IO_KICAD_SEXPR().FootprintSave(LIB, fp)
    write_wrl("TP5100_Module.wrl", tp5100_model(25.0, 16.0, 6.0))
    write_wrl("Mini560_Module.wrl", mini560_model(20.0, 11.0, 6.0))
    write_wrl("Ra-02.wrl", ra02_model())
    write_wrl("ATGM336H_on_socket.wrl", atgm336h_model())


def load_fp(spec):
    lib, name = spec.split(":")
    path = LIB if lib == "VERS" else os.path.join(FP_DIR, lib + ".pretty")
    fp = pcbnew.FootprintLoad(path, name)
    if fp is None:
        raise RuntimeError("footprint not found: " + spec)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def add_outline(board):
    w, h, r = NL.BOARD_W, NL.BOARD_H, NL.CORNER_R
    segs = [((r, 0), (w - r, 0)), ((w, r), (w, h - r)), ((w - r, h), (r, h)), ((0, h - r), (0, r))]
    for a, b in segs:
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(P(*a))
        s.SetEnd(P(*b))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        board.Add(s)
    import math
    k = r * (1 - math.sqrt(0.5))
    arcs = (((0, r), (k, k), (r, 0)), ((w - r, 0), (w - k, k), (w, r)),
            ((w, h - r), (w - k, h - k), (w - r, h)), ((r, h), (k, h - k), (0, h - r)))
    for a0, am, a1 in arcs:
        a = pcbnew.PCB_SHAPE(board)
        a.SetShape(pcbnew.SHAPE_T_ARC)
        a.SetArcGeometry(P(*a0), P(*am), P(*a1))
        a.SetLayer(pcbnew.Edge_Cuts)
        a.SetWidth(mm(0.1))
        board.Add(a)


def add_holes(board):
    for i, (x, y) in enumerate(NL.MOUNT_HOLES, 1):
        fp = load_fp("MountingHole:MountingHole_3.2mm_M3_Pad_Via")
        fp.SetReference("H%d" % i)
        fp.SetPosition(P(x, y))
        fp.Reference().SetVisible(False)
        board.Add(fp)
        for pad in fp.Pads():
            pad.SetNet(board.FindNet("GND"))


def add_text(board, text, x, y, size=1.2, layer=pcbnew.F_SilkS, bold=False):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(text)
    t.SetPosition(P(x, y))
    t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(size * (0.2 if bold else 0.15)))
    board.Add(t)


def add_zone(board, net, layer, keepouts=()):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(board.FindNet(net))
    z.SetLocalClearance(mm(0.3))
    z.SetMinThickness(mm(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THT_THERMAL)  # SMD solid, THT thermal
    z.SetThermalReliefGap(mm(0.3))
    z.SetThermalReliefSpokeWidth(mm(0.4))
    z.SetAssignedPriority(0)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    ol = z.Outline()
    ol.NewOutline()
    for x, y in ((0.3, 0.3), (NL.BOARD_W - 0.3, 0.3), (NL.BOARD_W - 0.3, NL.BOARD_H - 0.3), (0.3, NL.BOARD_H - 0.3)):
        ol.Append(mm(OX + x), mm(OY + y))
    board.Add(z)
    return z


def setup_rules(board):
    ds = board.GetDesignSettings()
    ds.m_MinClearance = mm(0.2)
    ds.m_TrackMinWidth = mm(0.2)
    ds.m_ViasMinSize = mm(0.45)
    ds.m_MinThroughDrill = mm(0.2)   # WROOM-02 footprint thermal vias are 0.2 mm (JLC min)
    ds.m_CopperEdgeClearance = mm(0.5)
    ns = ds.m_NetSettings
    for cname, (w, c) in NL.NET_CLASSES.items():
        nc = pcbnew.NETCLASS(cname) if cname != "Default" else ns.GetDefaultNetclass()
        nc.SetTrackWidth(mm(w))
        nc.SetClearance(mm(c))
        nc.SetViaDiameter(mm(0.8 if cname == "Power" else 0.6))
        nc.SetViaDrill(mm(0.4 if cname == "Power" else 0.3))
        ns.SetNetclass(cname, nc)
    for net in NL.all_nets():
        ns.SetNetclassPatternAssignment(net, NL.net_class(net))


def build(route=True):
    build_library()
    board = pcbnew.BOARD()
    for net in NL.all_nets():
        board.Add(pcbnew.NETINFO_ITEM(board, net))
    setup_rules(board)
    add_outline(board)
    add_holes(board)

    for part in NL.PARTS:
        fp = load_fp(part["fp"])
        fp.SetReference(part["ref"])
        fp.SetValue(part["value"])
        fp.SetPosition(P(part["x"], part["y"]))
        fp.SetOrientationDegrees(part["rot"])
        fp.SetField("Role", part["role"])
        fp.GetField("Role").SetVisible(False)
        if part.get("lcsc"):
            fp.SetField("LCSC", part["lcsc"])
            f = fp.GetField("LCSC")
            if f:
                f.SetVisible(False)

        if part["fp"].endswith("Ra-01-LoRa"):
            # KiCad has no Ra-01/Ra-02 STEP; use our VRML shield-can model
            fp.Models().clear()
            m = pcbnew.FP_3DMODEL()
            m.m_Filename = "${KIPRJMOD}/3d/Ra-02.wrl"
            fp.Models().append(m)
        if part["ref"] == "J9":
            # show the optional GPS module seated in its socket
            m = pcbnew.FP_3DMODEL()
            m.m_Filename = "${KIPRJMOD}/3d/ATGM336H_on_socket.wrl"
            fp.Models().append(m)
        for pad in fp.Pads():
            net = part["pads"].get(pad.GetNumber())
            if net:
                pad.SetNet(board.FindNet(net))
        if any(k in part["fp"] for k in ("0603", "0805", "SOD-123", "SOT-23", "LGA-12")):
            fp.Reference().SetLayer(pcbnew.F_Fab)
        fp.Reference().SetTextSize(pcbnew.VECTOR2I(mm(0.9), mm(0.9)))
        fp.Reference().SetTextThickness(mm(0.13))
        board.Add(fp)
        if part.get("side") == "B":
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)

    add_text(board, "V.E.R.S. MESH V2", 82.5, 4.2, 1.25, bold=True)
    add_text(board, "Unified carrier rev 2.2", 82.5, 6.3, 0.85)
    add_text(board, "C3-WROOM-02 | Ra-02 | SC7A20", 82.5, 8.1, 0.8)

    add_zone(board, "GND", pcbnew.F_Cu)
    add_zone(board, "GND", pcbnew.B_Cu)

    if route:
        import vers_router
        vers_router.route_board(board, NL, OX, OY)

    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    prune_gnd_vias(board)
    filler.Fill(board.Zones())
    for _ in range(3):
        if not stitch_islands(board):
            break
        filler.Fill(board.Zones())
    os.makedirs(OUT, exist_ok=True)
    pcbnew.SaveBoard(PCB_PATH, board)
    write_project()
    write_fab_files(board)
    print("saved", PCB_PATH)
    return board


def stitch_islands(board):
    """Give every GND pour island with no via/THT pad a stitching via into the other layer's pour."""
    import math
    zones = {z.GetLayer(): z for z in board.Zones() if z.GetNetname() == "GND"}
    anchors = [t.GetPosition() for t in board.GetTracks() if t.GetClass() == "PCB_VIA" and t.GetNetname() == "GND"]
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetname() == "GND" and pad.HasHole():
                anchors.append(pad.GetPosition())
    added = 0
    for layer, z in zones.items():
        other = [zz for ll, zz in zones.items() if ll != layer][0]
        fp_ = z.GetFilledPolysList(layer)
        op = other.GetFilledPolysList(other.GetLayer())
        for k in range(fp_.OutlineCount()):
            outline = fp_.Outline(k)
            if any(outline.PointInside(a) for a in anchors):
                continue
            bb = outline.BBox()
            best = None
            step = mm(0.25)
            y = bb.GetY()
            while y < bb.GetBottom() and best is None:
                x = bb.GetX()
                while x < bb.GetRight():
                    pt = pcbnew.VECTOR2I(int(x), int(y))
                    ring = [pcbnew.VECTOR2I(int(x + mm(0.5) * math.cos(a)), int(y + mm(0.5) * math.sin(a)))
                            for a in [i * math.pi / 4 for i in range(8)]]
                    if all(fp_.Contains(q) and op.Contains(q) for q in [pt] + ring):
                        best = pt
                        break
                    x += step
                y += step
            if best is None:
                print("GND island at (%.1f, %.1f) on %s could not be stitched" % (
                    pcbnew.ToMM(bb.Centre().x) - OX, pcbnew.ToMM(bb.Centre().y) - OY, board.GetLayerName(layer)))
                continue
            v = pcbnew.PCB_VIA(board)
            v.SetPosition(best)
            v.SetWidth(mm(0.6))
            v.SetDrill(mm(0.3))
            v.SetNet(board.FindNet("GND"))
            board.Add(v)
            anchors.append(best)
            added += 1
    print("island stitching vias added: %d" % added)
    return added


def prune_gnd_vias(board):
    """Remove GND stitching vias that no track uses and that a pour does not reach on both layers."""
    zones = {z.GetLayer(): z for z in board.Zones() if z.GetNetname() == "GND"}
    ends = set()
    for t in board.GetTracks():
        if t.GetClass() != "PCB_VIA" and t.GetNetname() == "GND":
            ends.add((t.GetStart().x, t.GetStart().y))
            ends.add((t.GetEnd().x, t.GetEnd().y))
    removed = 0
    for v in [t for t in board.GetTracks() if t.GetClass() == "PCB_VIA" and t.GetNetname() == "GND"]:
        pos = v.GetPosition()
        if (pos.x, pos.y) in ends:
            continue
        ok = all(z.GetFilledPolysList(layer).Contains(pos) for layer, z in zones.items())
        if not ok:
            board.Remove(v)
            removed += 1
    print("pruned %d unreachable GND vias" % removed)


def write_project():
    import json
    rules = {"min_clearance": 0.2, "min_track_width": 0.2, "min_via_diameter": 0.45,
             "min_via_annular_width": 0.1, "min_through_hole_diameter": 0.2, "min_hole_clearance": 0.25,
             "min_hole_to_hole": 0.25, "min_copper_edge_clearance": 0.5, "min_silk_clearance": 0.0,
             "min_text_height": 0.8, "min_text_thickness": 0.08}
    classes = [{"name": "Default", "clearance": 0.2, "track_width": 0.25, "via_diameter": 0.6,
                "via_drill": 0.3, "wire_width": 6, "bus_width": 12, "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)",
                "schematic_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647}]
    for i, (name, (w, c)) in enumerate(NL.NET_CLASSES.items()):
        classes.append({"name": name, "clearance": c, "track_width": w, "via_diameter": 0.6, "via_drill": 0.3,
                        "wire_width": 6, "bus_width": 12, "line_style": 0, "priority": i,
                        "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)"})
    pro = {"meta": {"filename": os.path.basename(os.path.splitext(PCB_PATH)[0]) + ".kicad_pro", "version": 3},
           "board": {"design_settings": {"rules": rules, "defaults": {}, "diff_pair_dimensions": [],
                                         "track_widths": [], "via_dimensions": []}},
           "net_settings": {"classes": classes, "meta": {"version": 4},
                            "netclass_patterns": [{"netclass": NL.net_class(n), "pattern": n} for n in NL.all_nets()]},
           "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []}}
    with open(os.path.splitext(PCB_PATH)[0] + ".kicad_pro", "w") as f:
        json.dump(pro, f, indent=2)
    with open(os.path.join(OUT, "fp-lib-table"), "w") as f:
        f.write('(fp_lib_table\n  (version 7)\n  (lib (name "VERS")(type "KiCad")(uri "${KIPRJMOD}/VERS.pretty")'
                '(options "")(descr "VERS module footprints"))\n)\n')
    # Narrow exceptions for manufacturer footprints only (all within JLCPCB 2-layer limits).
    with open(os.path.splitext(PCB_PATH)[0] + ".kicad_dru", "w") as f:
        f.write("""(version 1)
(rule "SC7A20 LGA-12 0.5 mm pitch: pad-to-pad inside the package"
  (condition "A.Parent == 'U3' && B.Parent == 'U3'")
  (constraint clearance (min 0.1mm)))
(rule "SC7A20 fan-out stubs next to the package pads"
  (condition "A.intersectsCourtyard('U3') || B.intersectsCourtyard('U3')")
  (constraint clearance (min 0.15mm)))
(rule "ESP32-C3-WROOM-02 footprint thermal vias (0.2 mm drill)"
  (condition "A.Parent == 'U1'")
  (constraint hole_size (min 0.2mm)))
(rule "USB-C D+/D- crossover next to the connector"
  (condition "A.intersectsCourtyard('J1') || B.intersectsCourtyard('J1')")
  (constraint clearance (min 0.15mm)))
(rule "USB4105 locating pegs vs its own pads"
  (condition "A.Parent == 'J1' && B.Parent == 'J1'")
  (constraint hole_clearance (min 0.15mm)))
""")


def write_fab_files(board):
    import csv
    rows = []
    for part in NL.PARTS:
        rows.append(part)
    with open(os.path.join(OUT, "bom_all_roles.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Ref", "Value", "Footprint", "Role", "LCSC"])
        for p in rows:
            w.writerow([p["ref"], p["value"], p["fp"], p["role"], p.get("lcsc", "")])
    with open(os.path.join(OUT, "jlcpcb_bom_common.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC"])
        groups = {}
        for p in rows:
            if p["role"] == "COMMON" and p.get("lcsc"):
                groups.setdefault((p["value"], p["fp"], p["lcsc"]), []).append(p["ref"])
        for (val, fpn, lcsc), refs in sorted(groups.items()):
            w.writerow([val, ",".join(refs), fpn.split(":")[1], lcsc])
    with open(os.path.join(OUT, "jlcpcb_cpl_common.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for p in rows:
            if p["role"] == "COMMON" and p.get("lcsc"):
                w.writerow([p["ref"], "%.2fmm" % p["x"], "%.2fmm" % (NL.BOARD_H - p["y"]), "Top", p["rot"]])


if __name__ == "__main__":
    build(route="--no-route" not in sys.argv)
