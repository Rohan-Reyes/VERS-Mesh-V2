"""
VERS Mesh V2 enclosure: model, export STLs, render previews (separate from the KiCad board renders).

  "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe" -b --python build_enclosure_blender.py -- [home|env] [--fast]

The board is the real KiCad export (kicad-cli pcb export glb, enclosure/board_glb/*.glb), so every
cut-out lines up with the actual connector positions from vers_board_netlist.py.

Stack-up (mm, z up):  floor 2.4 | 2S 18650 holder 20.5 | 1.0 gap | back modules 11.4 | PCB 1.6 |
                      front parts <= 17.4 (GPS option) | lid 2.4
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

HW = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HW)
import vers_board_netlist as NL  # noqa: E402

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ROLE = next((a for a in ARGS if a in ("home", "env")), "home")
FAST = "--fast" in ARGS
OUT_R = os.path.join(HW, "renders", "enclosure")
OUT_S = os.path.join(HW, "enclosure")
os.makedirs(OUT_R, exist_ok=True)

# ---------------- dimensions ----------------
BW, BH = NL.BOARD_W, NL.BOARD_H
WALL = 2.4
FLOOR = 2.4
GAP = 1.0                     # board edge to inner wall
IW, IH = BW + 2 * GAP, BH + 2 * GAP
OW, OH = IW + 2 * WALL, IH + 2 * WALL
R_OUT = 5.0
BATT_H = 20.5                 # 2x18650 side-by-side holder
BATT_W, BATT_L = 41.0, 77.0
BACK_DEPTH = 11.4             # deepest back-side module (KiCad GLB min z = -11.28)
Z_PCB_BOT = FLOOR + BATT_H + GAP + BACK_DEPTH
Z_PCB_TOP = Z_PCB_BOT + 1.6
FRONT_H = 17.4                # tallest front part: optional ATGM336H on J9 (~16.3 mm)
Z_LID_IN = Z_PCB_TOP + FRONT_H + 1.0
Z_TOP = Z_LID_IN + WALL
Z_SPLIT = Z_PCB_TOP + 4.0     # base/lid parting line, just above the board


def kx(x):  # KiCad board mm -> Blender x
    return x - BW / 2


def ky(y):
    return BH / 2 - y


def part(ref):
    return next(p for p in NL.PARTS if p["ref"] == ref)


# ---------------- mesh helpers ----------------
def rrect_prism(name, w, h, r, z0, z1, cx=0.0, cy=0.0, seg=10):
    bm = bmesh.new()
    pts = []
    r = min(r, w / 2 - 0.01, h / 2 - 0.01)
    for (qx, qy, a0) in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
                         (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + qx + r * math.cos(a), cy + qy + r * math.sin(a)))
    bot = [bm.verts.new((x, y, z0)) for x, y in pts]
    top = [bm.verts.new((x, y, z1)) for x, y in pts]
    bm.faces.new(bot[::-1])
    bm.faces.new(top)
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bot[i], bot[j], top[j], top[i]))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def box(name, cx, cy, cz, sx, sy, sz):
    return rrect_prism(name, sx, sy, 0.01, cz - sz / 2, cz + sz / 2, cx, cy, seg=1)


def cyl(name, cx, cy, z0, z1, r, seg=40, axis="Z"):
    bpy.ops.mesh.primitive_cylinder_add(vertices=seg, radius=r, depth=z1 - z0)
    ob = bpy.context.active_object
    ob.name = name
    if axis == "Z":
        ob.location = (cx, cy, (z0 + z1) / 2)
    elif axis == "X":
        ob.rotation_euler = (0, math.radians(90), 0)
        ob.location = ((z0 + z1) / 2, cx, cy)   # cx=y, cy=z for X-axis holes
    elif axis == "Y":
        ob.rotation_euler = (math.radians(90), 0, 0)
        ob.location = (cx, (z0 + z1) / 2, cy)
    return ob


def boolean(target, cutter, op="DIFFERENCE"):
    m = target.modifiers.new("b", "BOOLEAN")
    m.operation = op
    m.object = cutter
    try:
        m.solver = "EXACT"
    except TypeError:
        pass
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.modifier_apply(modifier=m.name)
    bpy.data.objects.remove(cutter, do_unlink=True)


def cut_all(target, cutters):
    """Subtract many (possibly overlapping) cutters in one exact boolean via a collection operand."""
    if not cutters:
        return
    col = bpy.data.collections.new("cutters_" + target.name)
    bpy.context.scene.collection.children.link(col)
    for c in cutters:
        for uc in list(c.users_collection):
            uc.objects.unlink(c)
        col.objects.link(c)
    m = target.modifiers.new("cuts", "BOOLEAN")
    m.operation = "DIFFERENCE"
    m.operand_type = "COLLECTION"
    m.collection = col
    try:
        m.solver = "EXACT"
        m.use_self = True
        m.use_hole_tolerant = True
    except (TypeError, AttributeError):
        pass
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.modifier_apply(modifier=m.name)
    for c in list(col.objects):
        bpy.data.objects.remove(c, do_unlink=True)
    bpy.data.collections.remove(col)
    print("cut", target.name, "verts", len(target.data.vertices))


def union_all(target, parts):
    for p in parts:
        boolean(target, p, "UNION")


def bevel(ob, w=0.6, seg=3):
    m = ob.modifiers.new("bev", "BEVEL")
    m.width = w
    m.segments = seg
    m.limit_method = "ANGLE"
    m.angle_limit = math.radians(40)
    m.harden_normals = False
    return m


def shade_smooth(ob):
    for p in ob.data.polygons:
        p.use_smooth = True
    try:
        ob.modifiers.new("wn", "WEIGHTED_NORMAL")
    except Exception:
        pass


# ---------------- materials ----------------
def mat(name, rgb, rough=0.5, metal=0.0, trans=0.0, emit=None, emit_s=0.0, coat=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if trans:
        b.inputs["Transmission Weight"].default_value = trans
    if coat:
        b.inputs["Coat Weight"].default_value = coat
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = emit_s
    return m


def assign(ob, m):
    ob.data.materials.clear()
    ob.data.materials.append(m)


# ---------------- build ----------------
def build_base():
    base = rrect_prism("Base", OW, OH, R_OUT, 0, Z_SPLIT)
    inner = rrect_prism("BaseIn", IW, IH, R_OUT - WALL, FLOOR, Z_SPLIT + 5)
    boolean(base, inner)
    adds = []
    # board standoffs (M3 heat-set) under the four mounting holes
    for (hx, hy) in NL.MOUNT_HOLES:
        adds.append(cyl("so", kx(hx), ky(hy), FLOOR - 0.5, Z_PCB_BOT, 3.6))
    # lid screw bosses in the corners
    for sx in (-1, 1):
        for sy in (-1, 1):
            adds.append(cyl("lb", sx * (OW / 2 - 5.2), sy * (OH / 2 - 5.2), FLOOR - 0.5, Z_SPLIT - 0.01, 3.4))
    # battery holder retaining rails
    bx0, by0 = 0.0, ky(20.0)
    for s in (-1, 1):
        adds.append(box("rail", bx0 + s * (BATT_L / 2 + 1.6), by0, FLOOR + 3.5, 2.4, BATT_W * 0.6, 7))
    union_all(base, adds)
    cuts = []
    for (hx, hy) in NL.MOUNT_HOLES:
        cuts.append(cyl("sh", kx(hx), ky(hy), FLOOR, Z_PCB_BOT + 1, 2.0))
    for sx in (-1, 1):
        for sy in (-1, 1):
            cuts.append(cyl("lh", sx * (OW / 2 - 5.2), sy * (OH / 2 - 5.2), FLOOR + 2, Z_SPLIT + 1, 2.0))
            cuts.append(cyl("cs", sx * (OW / 2 - 5.2), sy * (OH / 2 - 5.2), -1, FLOOR + 0.6, 2.0))
    # left wall: USB-C (J1), DC jack (J2), terminal block (J3) — at their KiCad positions
    xl = -OW / 2
    cuts.append(box("usb", xl, ky(part("J1")["y"]), Z_PCB_TOP + 1.6, WALL * 3, 10.0, 4.6))
    # these two sit above the split line partly; base takes the lower part of the opening
    cuts.append(box("dc", xl, ky(part("J2")["y"]), Z_PCB_TOP + 5.5, WALL * 3, 10.5, 11.5))
    cuts.append(box("tb", xl, ky(part("J3")["y"]) - 2.5, Z_PCB_TOP + 5.0, WALL * 3, 11.0, 10.5))
    # right wall: SMA bulkhead for the Ra-02 antenna, PG7 cable gland for the Env sensors
    xr = OW / 2
    cuts.append(cyl("sma", ky(part("U5")["y"]), Z_PCB_BOT - 6, xr - WALL * 2, xr + 1, 3.25, axis="X"))
    cuts.append(cyl("pg7", ky(40.0), Z_PCB_BOT - 7, xr - WALL * 2, xr + 1, 6.25, axis="X"))
    # floor: keyhole wall-mount slots and vents
    for sx in (-1, 1):
        cuts.append(box("kh", sx * 28, 12, FLOOR / 2, 4.2, 9, FLOOR * 3))
        cuts.append(cyl("khc", sx * 28, 16.5, -1, FLOOR + 1, 4.2))
    for i in range(-4, 5):
        cuts.append(box("fv", i * 8.5, -22, FLOOR / 2, 2.2, 14, FLOOR * 3))
    cut_all(base, cuts)
    return base


def build_lid():
    lid = rrect_prism("Lid", OW, OH, R_OUT, Z_SPLIT, Z_TOP)
    inner = rrect_prism("LidIn", IW, IH, R_OUT - WALL, Z_SPLIT - 5, Z_LID_IN)
    boolean(lid, inner)
    # locating lip that drops into the base
    lip = rrect_prism("lip", IW - 0.4, IH - 0.4, R_OUT - WALL - 0.2, Z_SPLIT - 2.5, Z_SPLIT + 0.5)
    lipin = rrect_prism("lipin", IW - 3.6, IH - 3.6, R_OUT - WALL - 1.8, Z_SPLIT - 4, Z_SPLIT + 1)
    boolean(lip, lipin)
    adds = [lip]
    for sx in (-1, 1):
        for sy in (-1, 1):
            adds.append(cyl("lb", sx * (OW / 2 - 5.2), sy * (OH / 2 - 5.2), Z_SPLIT + 0.01, Z_TOP - 0.5, 3.4))
    union_all(lid, adds)
    cuts = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            cuts.append(cyl("sc", sx * (OW / 2 - 5.2), sy * (OH / 2 - 5.2), Z_SPLIT - 3, Z_TOP + 1, 1.7))
            cuts.append(cyl("cb", sx * (OW / 2 - 5.2), sy * (OH / 2 - 5.2), Z_TOP - 1.6, Z_TOP + 1, 3.0))
    zt = Z_TOP - WALL / 2
    if ROLE == "home":
        # OLED window: the SSD1306 module sits on J5 and its glass extends toward the MCU
        j5 = part("J5")
        cuts.append(rrect_prism("oled", 25.0, 14.0, 1.2, Z_LID_IN - 1, Z_TOP + 1, kx(j5["x"] + 3.8), ky(j5["y"] - 13.5)))
        # SOS button bore (SW3 centre) + buzzer grille (BZ1 centre)
        sw3 = part("SW3")
        cuts.append(cyl("sos", kx(sw3["x"] + 3.25), ky(sw3["y"] + 2.25), Z_LID_IN - 1, Z_TOP + 1, 6.2))
        bz = part("BZ1")
        bcx, bcy = kx(bz["x"] + 3.8), ky(bz["y"])
        for ring, n in ((0, 1), (2.4, 6), (4.8, 12)):
            for i in range(n):
                a = 2 * math.pi * i / n
                cuts.append(cyl("gr", bcx + ring * math.cos(a), bcy + ring * math.sin(a), Z_LID_IN - 1, Z_TOP + 1, 0.8, seg=16))
        # AHT20 breathing slots next to J6
        j6 = part("J6")
        for i in range(5):
            cuts.append(box("aht", kx(j6["x"] - 6 + i * 2.2), ky(j6["y"] + 5), zt, 1.1, 9, WALL * 3))
    # status LED light pipe, power slide switch slot, RESET/BOOT pin holes
    d2 = part("D2")
    cuts.append(cyl("led", kx(d2["x"] + 1.27), ky(d2["y"]), Z_LID_IN - 1, Z_TOP + 1, 1.7, seg=24))
    sw4 = part("SW4")
    cuts.append(rrect_prism("sw", 9.0, 3.6, 1.2, Z_LID_IN - 1, Z_TOP + 1, kx(sw4["x"] + 2.0), ky(sw4["y"])))
    for ref in ("SW1", "SW2"):
        p = part(ref)
        cuts.append(cyl("pin", kx(p["x"]), ky(p["y"]), Z_LID_IN - 1, Z_TOP + 1, 1.1, seg=16))
    # upper halves of the left-wall connector openings
    xl = -OW / 2
    cuts.append(box("dc", xl, ky(part("J2")["y"]), Z_PCB_TOP + 5.5, WALL * 3, 10.5, 11.5))
    cuts.append(box("tb", xl, ky(part("J3")["y"]) - 2.5, Z_PCB_TOP + 5.0, WALL * 3, 11.0, 10.5))
    # side vents on the long walls (convection past the Mini560 / TP5100)
    for i in range(-5, 6):
        for sy in (-1, 1):
            cuts.append(box("sv", i * 6.0, sy * OH / 2, Z_LID_IN - 6, 2.0, WALL * 3, 7))
    cut_all(lid, cuts)
    # raised wordmark + debossed hazard ring around SOS
    bpy.ops.object.text_add(location=(kx(70), ky(64), Z_TOP - 0.01))
    t = bpy.context.active_object
    t.data.body = "V.E.R.S."
    t.data.size = 6.0
    t.data.extrude = 0.35
    t.data.align_x = "CENTER"
    t.data.align_y = "CENTER"
    try:
        t.data.font = bpy.data.fonts.load(r"C:\Windows\Fonts\bahnschrift.ttf")
    except Exception:
        pass
    bpy.ops.object.convert(target="MESH")
    t.name = "LidLogo"
    t.location.z = Z_TOP + 0.34
    return lid, t


def build_sos_cap():
    if ROLE != "home":
        return None
    sw3 = part("SW3")
    cx, cy = kx(sw3["x"] + 3.25), ky(sw3["y"] + 2.25)
    plunger_top = Z_PCB_TOP + 4.3  # 6 mm tactile, ~4.3 mm actuator height
    cap = cyl("SOS_Cap", cx, cy, plunger_top, Z_TOP + 1.6, 5.8)
    flange = cyl("fl", cx, cy, Z_LID_IN - 2.2, Z_LID_IN - 0.8, 7.4)
    boolean(cap, flange, "UNION")
    bevel(cap, 0.8, 4)
    return cap


def build_battery():
    holder = box("BattHolder", 0, ky(20.0), FLOOR + BATT_H / 2, BATT_L, BATT_W, BATT_H)
    cells = []
    for s in (-1, 1):
        c = cyl("Cell", 0, 0, -32.5, 32.5, 9.1, seg=48, axis="X")
        c.location = (0, ky(20.0) + s * 9.8, FLOOR + 9.6)
        cells.append(c)
    return holder, cells


def build_oled():
    if ROLE != "home":
        return []
    j5 = part("J5")
    x0 = kx(j5["x"] + 3.8)
    pcb = box("OLED_PCB", x0, ky(j5["y"] - 11.5), Z_PCB_TOP + 10.5, 27.3, 27.8, 1.2)
    glass = box("OLED_Glass", x0, ky(j5["y"] - 13.5), Z_PCB_TOP + 11.6, 26.0, 16.0, 1.2)
    active = box("OLED_Active", x0, ky(j5["y"] - 13.0), Z_PCB_TOP + 12.21, 21.7, 10.9, 0.02)
    return [pcb, glass, active]


def import_board():
    path = os.path.join(HW, "enclosure", "board_glb", "VERS_V2_%s.glb" % ROLE)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    roots = [o for o in new if o.parent is None]
    root = bpy.data.objects.new("Board", None)
    bpy.context.scene.collection.objects.link(root)
    for r in roots:
        r.parent = root
    root.scale = (1000, 1000, 1000)
    root.location = (-BW / 2, BH / 2, Z_PCB_BOT)
    return root, new


# ---------------- scene ----------------
def studio(world_strength=0.6):
    sc = bpy.context.scene
    try:
        sc.render.engine = "CYCLES"
    except TypeError:
        pass
    sc.cycles.samples = 48 if FAST else 220
    sc.cycles.use_denoising = True
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = dev
                prefs.get_devices()
                for d in prefs.devices:
                    d.use = True
                sc.cycles.device = "GPU"
                break
            except Exception:
                continue
    except Exception:
        pass
    sc.render.resolution_x, sc.render.resolution_y = (1600, 1067) if FAST else (2400, 1600)
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast" if "AgX - Medium High Contrast" in \
        [i.identifier for i in bpy.types.ColorManagedViewSettings.bl_rna.properties["look"].enum_items] else "None"
    w = bpy.data.worlds.new("W")
    sc.world = w
    w.use_nodes = True
    bg = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (0.70, 0.71, 0.73, 1)
    bg.inputs["Strength"].default_value = world_strength
    # sweep backdrop
    bpy.ops.mesh.primitive_plane_add(size=6000, location=(0, 0, -0.01))
    floor = bpy.context.active_object
    floor.name = "Sweep"
    assign(floor, mat("sweep", (0.72, 0.73, 0.75), rough=0.65))
    for name, loc, rot, size, e in (("Key", (-160, -140, 210), (math.radians(48), 0, math.radians(-42)), 140, 52000),
                                    ("Fill", (190, -60, 120), (math.radians(62), 0, math.radians(68)), 200, 14000),
                                    ("Rim", (40, 220, 160), (math.radians(-55), 0, math.radians(170)), 120, 26000)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = e
        ld.size = size
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        lo.rotation_euler = rot
        sc.collection.objects.link(lo)


def camera(loc, target, lens=58, name="Cam"):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.dof.use_dof = not FAST
    cd.dof.aperture_fstop = 11.0
    co = bpy.data.objects.new(name, cd)
    bpy.context.scene.collection.objects.link(co)
    co.location = loc
    tgt = Vector(target)
    co.rotation_euler = (tgt - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    cd.dof.focus_distance = (tgt - Vector(loc)).length
    bpy.context.scene.camera = co
    return co


def render(name):
    bpy.context.scene.render.filepath = os.path.join(OUT_R, name)
    bpy.ops.render.render(write_still=True)
    print("RENDERED", name)


def export_stl(obs, name):
    bpy.ops.object.select_all(action="DESELECT")
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[0]
    path = os.path.join(OUT_S, name)
    try:
        bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True, apply_modifiers=True)
    except AttributeError:
        bpy.ops.export_mesh.stl(filepath=path, use_selection=True)
    print("STL", path)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    base = build_base()
    lid, logo = build_lid()
    cap = build_sos_cap()
    holder, cells = build_battery()
    oled = build_oled()
    board, board_objs = import_board()

    for o in (base, lid):
        bevel(o, 0.7, 3)
        shade_smooth(o)

    m_base = mat("PETG charcoal", (0.045, 0.048, 0.055), rough=0.42, coat=0.15)
    m_lid = mat("PETG signal white", (0.80, 0.80, 0.78), rough=0.38, coat=0.1)
    m_logo = mat("logo", (0.02, 0.02, 0.025), rough=0.5)
    m_red = mat("SOS red", (0.62, 0.03, 0.02), rough=0.35, coat=0.3)
    m_holder = mat("holder", (0.03, 0.03, 0.03), rough=0.6)
    m_cell = mat("cell wrap", (0.08, 0.22, 0.55), rough=0.3, coat=0.5)
    m_oled_pcb = mat("oled pcb", (0.02, 0.10, 0.25), rough=0.5)
    m_glass = mat("oled glass", (0.01, 0.01, 0.012), rough=0.05, coat=1.0)
    m_pix = mat("oled px", (0.0, 0.0, 0.0), emit=(0.35, 0.75, 1.0), emit_s=1.6)
    assign(base, m_base)
    assign(lid, m_lid)
    assign(logo, m_logo)
    if cap:
        assign(cap, m_red)
        shade_smooth(cap)
    assign(holder, m_holder)
    for c in cells:
        assign(c, m_cell)
        shade_smooth(c)
    for o in oled:
        assign(o, {"OLED_PCB": m_oled_pcb, "OLED_Glass": m_glass}.get(o.name, m_pix))

    # STLs (print-ready, mm)
    export_stl([base], "VERS_V2_Enclosure_Base.stl")
    export_stl([lid, logo], "VERS_V2_Enclosure_Lid_%s.stl" % ROLE)
    if cap:
        export_stl([cap], "VERS_V2_SOS_Button_Cap.stl")
    if "--stl-only" in ARGS:
        return

    studio()
    lid_parts = [lid, logo] + ([cap] if cap else [])
    tag = ROLE

    # 1. closed hero
    camera((-185, -205, 165), (0, 0, Z_TOP * 0.45), lens=62)
    render("01_%s_enclosure_closed.png" % tag)

    # 2. exploded: lid lifted and rotated, board lifted out of the base
    lift = 62
    for o in lid_parts:
        o.location.z += lift + 30
    board.location.z += 30
    for o in oled:
        o.location.z += 30
    camera((-205, -215, 215), (0, 0, Z_TOP + 22), lens=52, name="Cam2")
    render("02_%s_enclosure_exploded.png" % tag)
    for o in lid_parts:
        o.location.z -= lift + 30
    board.location.z -= 30
    for o in oled:
        o.location.z -= 30

    # 3. left wall ports (USB-C / DC / terminal) close-up
    camera((-190, -40, Z_PCB_TOP + 30), (-OW / 2, 0, Z_PCB_TOP + 4), lens=70, name="Cam3")
    render("03_%s_enclosure_ports.png" % tag)

    # 4. cutaway through the board centre line (shows the stack-up)
    cutter = box("cut", 0, 0, Z_TOP / 2, OW + 40, 150, Z_TOP + 40)
    cutter.location.y = ky(30.0) - 75
    cutter.hide_render = True
    for o in [base, lid, logo, holder] + cells + ([cap] if cap else []):
        m = o.modifiers.new("cutaway", "BOOLEAN")
        m.operation = "DIFFERENCE"
        m.object = cutter
        try:
            m.solver = "EXACT"
        except TypeError:
            pass
    # section the board too: drop every board mesh whose centre lies in the removed half
    cut_y = ky(30.0)
    for o in board_objs + oled:
        if o.type != "MESH":
            continue
        c = sum((o.matrix_world @ Vector(v) for v in o.bound_box), Vector()) / 8
        if c.y < cut_y:
            o.hide_render = True
        else:
            m = o.modifiers.new("cutaway", "BOOLEAN")
            m.operation = "DIFFERENCE"
            m.object = cutter
            try:
                m.solver = "FLOAT"
            except TypeError:
                pass
    camera((-150, -260, 95), (0, ky(30.0), Z_PCB_BOT), lens=55, name="Cam4")
    render("04_%s_enclosure_cutaway.png" % tag)


main()
