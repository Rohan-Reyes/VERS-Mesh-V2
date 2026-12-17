"""
VERS Pi 5 VESA mount, rev B: Pi 5 case + VERS receiver / UPS side bay + double VESA plate.

  "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe" -b --python build_pi5_vesa_mount.py -- [--fast] [--stl-only]

Starts from the original three-part design in Downloads (left untouched):
  VERS_Pi5_1_Base.stl (111.4 x 96.4 x 28)   VERS_Pi5_2_Lid.stl (dovetail rails)   VERS_Pi5_3_WallPlate.stl
Changes:
  1. Pi base raised 12 mm (stretched above z = 25, so every port cut-out and standoff keeps its place).
  2. New side bay (same 108.4 x 96.4 footprint, wall, corner bosses, honeycomb floor) on the plain -X wall:
     2x18650 UPS on the floor, VERS receiver board (KiCad export) on 25 mm standoffs above it.
     Openings: receiver USB-C (outer wall), UPS USB-C in/out (bottom wall), SMA bulkhead for the Ra-02 (top wall).
  3. Second copy of the original lid for the bay.
  4. Wall plate doubled + bridged, with VESA 75 and VESA 100 (M4) holes, counterbored on the slot side.
Local frame (mm): base floor at z = 0, plate against the monitor at the top of the stack.
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
HW = os.path.dirname(HERE)
SRC = r"C:\Users\User\Downloads"
OUT = HERE
RENDERS = os.path.join(HERE, "renders")
os.makedirs(RENDERS, exist_ok=True)
ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
FAST = "--fast" in ARGS

# ---------------- measured from the original STLs ----------------
STRETCH_Z, STRETCH = 25.0, 12.0
H_BASE = 28.0 + STRETCH          # 40
LID_PLATE, LID_H = 3.0, 8.0
PLATE_T = 8.3
RAIL_GAP = 1.5                   # rails 5.0 tall, plate slots 3.5 deep
FOOT_W, FOOT_H = 108.4, 96.4     # lid / plate / bay footprint
WALL, FLOOR, R_CORNER = 2.4, 2.4, 6.0
BOSS_XY = (48.0, 42.0)
GAP_BAY = 3.2                    # clears the 3 mm tabs on the Pi base -X wall
BAY_X = -(FOOT_W / 2 + GAP_BAY + FOOT_W / 2)   # -111.6
STACK_LID = H_BASE
STACK_PLATE = H_BASE + LID_PLATE + RAIL_GAP    # plate (flipped) slot face
STACK_TOP = STACK_PLATE + PLATE_T              # face against the monitor

# receiver board in the bay (KiCad board 100 x 70, centred in the bay)
BATT = (77.0, 41.0, 21.0)
Z_RX_BOT = FLOOR + BATT[2] + 1.6               # 25.0


def rx_local(kx, ky):                          # KiCad mm -> bay-local mm
    return kx - 50.0, 35.0 - ky


# ---------------- helpers ----------------
def link(ob):
    bpy.context.scene.collection.objects.link(ob)
    return ob


def rrect(name, w, h, r, z0, z1, cx=0.0, cy=0.0, seg=10):
    bm = bmesh.new()
    pts = []
    r = max(0.01, min(r, w / 2 - 0.01, h / 2 - 0.01))
    for qx, qy, a0 in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
                       (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + qx + r * math.cos(a), cy + qy + r * math.sin(a)))
    bot = [bm.verts.new((x, y, z0)) for x, y in pts]
    top = [bm.verts.new((x, y, z1)) for x, y in pts]
    bm.faces.new(bot[::-1])
    bm.faces.new(top)
    for i in range(len(pts)):
        j = (i + 1) % len(pts)
        bm.faces.new((bot[i], bot[j], top[j], top[i]))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return link(bpy.data.objects.new(name, me))


def box(name, cx, cy, cz, sx, sy, sz, r=0.01):
    return rrect(name, sx, sy, r, cz - sz / 2, cz + sz / 2, cx, cy, seg=1 if r < 0.1 else 6)


def cyl(name, cx, cy, z0, z1, r, seg=40):
    bpy.ops.mesh.primitive_cylinder_add(vertices=seg, radius=r, depth=z1 - z0, location=(cx, cy, (z0 + z1) / 2))
    o = bpy.context.active_object
    o.name = name
    return o


def cyl_axis(name, p0, p1, r, seg=32):
    p0, p1 = Vector(p0), Vector(p1)
    d = p1 - p0
    bpy.ops.mesh.primitive_cylinder_add(vertices=seg, radius=r, depth=d.length, location=(p0 + p1) / 2)
    o = bpy.context.active_object
    o.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
    o.name = name
    return o


def hexprism(name, cx, cy, z0, z1, rc):
    bm = bmesh.new()
    pts = [(cx + rc * math.cos(math.radians(90 + 60 * i)), cy + rc * math.sin(math.radians(90 + 60 * i))) for i in range(6)]
    bot = [bm.verts.new((x, y, z0)) for x, y in pts]
    top = [bm.verts.new((x, y, z1)) for x, y in pts]
    bm.faces.new(bot[::-1])
    bm.faces.new(top)
    for i in range(6):
        j = (i + 1) % 6
        bm.faces.new((bot[i], bot[j], top[j], top[i]))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return link(bpy.data.objects.new(name, me))


def apply_bool(target, cutters, op="DIFFERENCE"):
    if not cutters:
        return
    col = bpy.data.collections.new("ops_" + target.name)
    bpy.context.scene.collection.children.link(col)
    for c in cutters:
        for uc in list(c.users_collection):
            uc.objects.unlink(c)
        col.objects.link(c)
    m = target.modifiers.new("b", "BOOLEAN")
    m.operation = op
    m.operand_type = "COLLECTION"
    m.collection = col
    m.solver = "EXACT"
    m.use_self = True
    m.use_hole_tolerant = True
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.modifier_apply(modifier=m.name)
    for c in list(col.objects):
        bpy.data.objects.remove(c, do_unlink=True)
    bpy.data.collections.remove(col)


def import_stl(name):
    bpy.ops.wm.stl_import(filepath=os.path.join(SRC, name))
    return bpy.context.active_object


def dup(ob, name):
    o = ob.copy()
    o.data = ob.data.copy()
    o.name = name
    return link(o)


def mat(name, rgb, rough=0.5, metal=0.0, coat=0.0, emit=None, es=0.0, img=None, trans=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if coat:
        b.inputs["Coat Weight"].default_value = coat
    if trans:
        b.inputs["Transmission Weight"].default_value = trans
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = es
    if img:
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(img)
        nt.links.new(t.outputs["Color"], b.inputs["Emission Color"])
        nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
        b.inputs["Emission Strength"].default_value = es
        b.inputs["Roughness"].default_value = 0.08
    return m


def assign(o, m):
    if o.type != "MESH":
        return
    o.data.materials.clear()
    o.data.materials.append(m)


def smooth(o, ang=35):
    try:
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.shade_auto_smooth(angle=math.radians(ang))
    except Exception:
        for p in o.data.polygons:
            p.use_smooth = False


# ---------------- printable parts ----------------
def build_pi_base():
    b = import_stl("VERS_Pi5_1_Base.stl")
    b.name = "Pi5_Base_tall"
    for v in b.data.vertices:
        if v.co.z > STRETCH_Z:
            v.co.z += STRETCH
    b.data.update()
    return b


def build_bay_base():
    bay = rrect("Bay_Base", FOOT_W, FOOT_H, R_CORNER, 0, H_BASE)
    inner = rrect("in", FOOT_W - 2 * WALL, FOOT_H - 2 * WALL, R_CORNER - WALL, FLOOR, H_BASE + 5)
    apply_bool(bay, [inner])
    adds = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            adds.append(cyl("boss", sx * BOSS_XY[0], sy * BOSS_XY[1], 16.0, H_BASE - 0.01, 3.1))
            # gusset to the wall corner
            adds.append(box("gus", sx * (BOSS_XY[0] + 2.0), sy * (BOSS_XY[1] + 2.0), (16.0 + H_BASE) / 2, 4.6, 4.6, H_BASE - 16.0))
            # receiver board standoffs (board holes 4 mm in from each corner)
            hx, hy = rx_local(4 if sx < 0 else 96, 4 if sy > 0 else 66)
            adds.append(cyl("so", hx, hy, FLOOR - 0.2, Z_RX_BOT, 3.0))
    # UPS board standoffs + battery-holder side rails
    for sx in (-1, 1):
        for sy in (-1, 1):
            adds.append(cyl("ups", sx * 31.0, -24.0 + sy * 16.0, FLOOR - 0.2, FLOOR + 3.5, 2.6))
        adds.append(box("rail", sx * (BATT[0] / 2 + 1.4), 23.5, FLOOR + 3.5, 2.2, BATT[1] * 0.7, 7.0))
    apply_bool(bay, adds, "UNION")
    cuts = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            cuts.append(cyl("bh", sx * BOSS_XY[0], sy * BOSS_XY[1], 17.0, H_BASE + 1, 1.3, seg=20))
            hx, hy = rx_local(4 if sx < 0 else 96, 4 if sy > 0 else 66)
            cuts.append(cyl("soh", hx, hy, FLOOR + 3, Z_RX_BOT + 1, 1.25, seg=20))   # M3 self-tap
            cuts.append(cyl("upsh", sx * 31.0, -24.0 + sy * 16.0, FLOOR, FLOOR + 4, 1.0, seg=16))
    # honeycomb floor, same cell as the Pi base (6.9 mm across flats, 9.0 mm pitch)
    rc, px, py = 6.9 / math.sqrt(3), 9.0, 7.8
    for row in range(-6, 7):
        for col in range(-6, 7):
            x = col * px + (px / 2 if row % 2 else 0)
            y = row * py
            if abs(x) > 42 or abs(y) > 38:
                continue
            if any((x - hx) ** 2 + (y - hy) ** 2 < 6.5 ** 2 for hx in (-46, 46) for hy in (-31, 31)):
                continue
            if any((x - sx * 31) ** 2 + (y + 24 - sy * 16) ** 2 < 5.5 ** 2 for sx in (-1, 1) for sy in (-1, 1)):
                continue
            cuts.append(hexprism("hx", x, y, -1, FLOOR + 0.5, rc))
    # openings: receiver USB-C (outer -X wall), UPS USB-C in/out (-Y wall), SMA bulkhead (+Y wall)
    ux, uy = rx_local(0, 21.0)
    cuts.append(box("usbc", -FOOT_W / 2, uy, Z_RX_BOT + 1.6 + 1.6, WALL * 3, 11.0, 6.0, r=1.5))
    for x in (-15.0, 15.0):
        c = rrect("upsio", 11.0, WALL * 3, 1.5, FLOOR + 3.5 + 1.6 - 1.2, FLOOR + 3.5 + 1.6 + 4.8, x, -FOOT_H / 2)
        cuts.append(c)
    sx_, sy_ = rx_local(78, 19)
    c = cyl_axis("sma", (sx_, FOOT_H / 2 - WALL * 2, Z_RX_BOT + 8.0), (sx_, FOOT_H / 2 + 1, Z_RX_BOT + 8.0), 3.3)
    cuts.append(c)
    # side vents on the outer wall (battery bay convection)
    for i in range(6):
        cuts.append(rrect("vent", WALL * 3, 2.2, 1.0, 6.0, 18.0, -FOOT_W / 2, -36 + i * 5.0))
    apply_bool(bay, cuts)
    bay.location.x = BAY_X
    return bay


def build_plate(plate_src):
    a = dup(plate_src, "VESA_Plate_Double")
    b = dup(plate_src, "tmp_plate_b")
    b.location.x = BAY_X
    bpy.context.view_layer.objects.active = b
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)
    # overlap 1.5 mm into each plate, stop short of the rounded corners, stay 0.05 mm inside top/bottom faces
    gx0, gx1 = BAY_X + FOOT_W / 2 - 1.5, -FOOT_W / 2 + 1.5
    bridge = box("bridge", (gx0 + gx1) / 2, 0.0, PLATE_T / 2, gx1 - gx0, FOOT_H - 2 * R_CORNER - 4.0, PLATE_T - 0.1)
    cx = BAY_X / 2
    ears = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            ears.append(rrect("ear", 16.0, 18.0, 6.0, 0.0, 5.0, cx + sx * 50.0, sy * 50.5))
    apply_bool(a, [b, bridge] + ears, "UNION")
    cuts = []
    for p in (37.5, 50.0):            # VESA 75 / VESA 100, M4
        for sx in (-1, 1):
            for sy in (-1, 1):
                x, y = cx + sx * p, sy * p
                cuts.append(cyl("m4", x, y, -1, PLATE_T + 1, 2.25, seg=24))
                cuts.append(cyl("cb", x, y, (PLATE_T if p == 37.5 else 5.0) - 3.0, PLATE_T + 1, 4.3, seg=32))
    apply_bool(a, cuts)
    return a


# ---------------- non-printed contents (render only) ----------------
def pi5_mock():
    obs = []
    z = 8.4
    pcb = box("Pi5_PCB", -37 + 42.5, -32.8 + 28, z + 0.8, 85, 56, 1.6, r=3.0)
    obs.append(("pcb", pcb))
    for (cx, cy, sx, sy, sz, kind) in (
            (48.0 - 9.0, -22.0, 21.5, 16.0, 13.5, "metal"),     # RJ45
            (48.0 - 7.5, -3.5, 17.5, 15.0, 16.0, "metal"),      # USB stack
            (48.0 - 7.5, 14.5, 17.5, 15.0, 16.0, "metal"),      # USB stack
            (-25.8, -32.8 + 3.0, 9.0, 7.5, 3.3, "metal"),       # USB-C power
            (-11.2, -32.8 + 3.0, 7.5, 6.5, 3.0, "metal"),       # micro HDMI 0
            (2.2, -32.8 + 3.0, 7.5, 6.5, 3.0, "metal"),         # micro HDMI 1
            (-4.5, 19.7, 51.0, 5.0, 8.5, "black"),              # GPIO header
            (-2.0, -5.0, 40.0, 35.0, 9.0, "cooler"),            # active cooler
            (-30.0, -3.0, 6.0, 9.0, 2.5, "white"),              # PCIe FFC
            (-36.0, -3.0, 12.0, 11.0, 1.4, "metal")):           # microSD
        o = box("Pi5_" + kind, cx, cy, z + 1.6 + sz / 2, sx, sy, sz, r=0.4)
        obs.append((kind, o))
    fan = cyl("Pi5_fan", -4.0, -5.0, z + 1.6 + 9.0, z + 1.6 + 9.3, 14.0)
    obs.append(("fanhub", fan))
    return obs


def bay_contents():
    obs = []
    bx, by = 0.0, 23.5
    holder = box("Batt_Holder", bx, by, FLOOR + BATT[2] / 2 - 2, BATT[0], BATT[1], BATT[2] - 4, r=1.5)
    obs.append(("holder", holder))
    for s in (-1, 1):
        c = cyl_axis("Cell", (bx - 32.5, by + s * 9.8, FLOOR + 10.2), (bx + 32.5, by + s * 9.8, FLOOR + 10.2), 9.1, seg=48)
        obs.append(("cell", c))
        for e in (-1, 1):
            t = cyl_axis("CellTerm", (bx + e * 32.5, by + s * 9.8, FLOOR + 10.2), (bx + e * 33.2, by + s * 9.8, FLOOR + 10.2), 4.0)
            obs.append(("metal", t))
    ups = box("UPS_PCB", 0, -24.0, FLOOR + 3.5 + 0.8, 70.0, 40.0, 1.6, r=1.5)
    obs.append(("upspcb", ups))
    for (cx, cy, sx, sy, sz, kind) in ((-15.0, -42.0, 9.0, 7.5, 3.3, "metal"), (15.0, -42.0, 9.0, 7.5, 3.3, "metal"),
                                       (-6.0, -22.0, 12.0, 12.0, 5.5, "black"), (14.0, -20.0, 8.0, 8.0, 1.2, "black"),
                                       (-24.0, -18.0, 4.0, 3.0, 1.0, "ledg"), (-19.0, -18.0, 4.0, 3.0, 1.0, "ledb")):
        obs.append((kind, box("UPS_" + kind, cx, cy, FLOOR + 3.5 + 1.6 + sz / 2, sx, sy, sz, r=0.3)))
    return obs


def import_receiver():
    path = os.path.join(HW, "enclosure", "board_glb", "VERS_V2_receiver.glb")
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    root = bpy.data.objects.new("Receiver", None)
    link(root)
    for o in new:
        if o.parent is None:
            o.parent = root
    root.scale = (1000, 1000, 1000)
    root.location = (-50.0, 35.0, Z_RX_BOT)
    return root, new


def antenna():
    obs = []
    sx_, _ = rx_local(78, 19)
    y0 = FOOT_H / 2
    nut = cyl_axis("SMA_nut", (sx_, y0 - 0.5, Z_RX_BOT + 8), (sx_, y0 + 6, Z_RX_BOT + 8), 4.2, seg=6)
    obs.append(("gold", nut))
    hinge = cyl_axis("Ant_hinge", (sx_, y0 + 6, Z_RX_BOT + 8), (sx_, y0 + 16, Z_RX_BOT + 8), 4.6)
    obs.append(("rubber", hinge))
    whip = cyl_axis("Ant_whip", (sx_, y0 + 16, Z_RX_BOT + 8), (sx_, y0 + 118, Z_RX_BOT + 8), 4.2, seg=32)
    obs.append(("rubber", whip))
    tip = cyl_axis("Ant_tip", (sx_, y0 + 118, Z_RX_BOT + 8), (sx_, y0 + 121, Z_RX_BOT + 8), 3.2)
    obs.append(("rubber", tip))
    return obs


def cable(name, pts, r, m):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = r
    cu.bevel_resolution = 4
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(pts) - 1)
    for bp, p in zip(sp.bezier_points, pts):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    o = link(bpy.data.objects.new(name, cu))
    o.data.materials.append(m)
    return o


# ---------------- scene ----------------
def studio(bg=(0.055, 0.058, 0.065), strength=1.0):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 40 if FAST else 256
    sc.cycles.use_denoising = True
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "OPTIX"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = True
        sc.cycles.device = "GPU"
    except Exception:
        pass
    sc.render.resolution_x, sc.render.resolution_y = (1600, 1000) if FAST else (2560, 1600)
    sc.view_settings.view_transform = "AgX"
    w = bpy.data.worlds.new("W")
    sc.world = w
    w.use_nodes = True
    n = next(x for x in w.node_tree.nodes if x.type == "BACKGROUND")
    n.inputs["Color"].default_value = (*bg, 1)
    n.inputs["Strength"].default_value = strength


def area(name, loc, target, size, energy, color=(1, 1, 1)):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = energy
    ld.size = size
    ld.color = color
    o = link(bpy.data.objects.new(name, ld))
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    return o


def camera(name, loc, target, lens=50, fstop=None):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.clip_start = 1
    cd.clip_end = 20000
    o = link(bpy.data.objects.new(name, cd))
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    if fstop and not FAST:
        cd.dof.use_dof = True
        cd.dof.aperture_fstop = fstop
        cd.dof.focus_distance = (Vector(target) - Vector(loc)).length
    bpy.context.scene.camera = o
    return o


def render(name):
    bpy.context.scene.render.filepath = os.path.join(RENDERS, name)
    bpy.ops.render.render(write_still=True)
    print("RENDERED", name)


def repair(o):
    """Weld coincident verts and close small boundary loops left by booleans (print-ready)."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(o.data)
    bm.free()
    o.data.update()


def export_stl(o, name):
    repair(o)
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.wm.stl_export(filepath=os.path.join(OUT, name), export_selected_objects=True, apply_modifiers=True)
    print("STL", name)


def monitor(screen_img, mats):
    """24-inch class monitor, screen facing -Y, back face at y = back_y. Units mm."""
    W, H = 540.0, 322.0
    obs = {}
    # built in XY with thickness along local z, then rotated so local z -> world -Y
    body = rrect("Mon_Body", W, H, 6.0, -8.0, 8.0)
    body.rotation_euler = (math.radians(90), 0, 0)
    assign(body, mats["mon"])
    bez = rrect("Mon_Screen", 527.0, 296.5, 1.0, 8.0, 8.3)   # front face (local +z -> world -y)
    bez.rotation_euler = (math.radians(90), 0, 0)
    bez.location.z = 4.0
    # UV for the screenshot
    me = bez.data
    uv = me.uv_layers.new()
    for poly in me.polygons:
        for li in poly.loop_indices:
            v = me.vertices[me.loops[li].vertex_index].co
            uv.data[li].uv = (v.x / 527.0 + 0.5, v.y / 296.5 + 0.5)
    assign(bez, mats["screen"])
    hump = rrect("Mon_Back", 300.0, 200.0, 40.0, -30.0, -8.0)
    hump.rotation_euler = (math.radians(90), 0, 0)
    hump.location.z = -10.0
    assign(hump, mats["mon"])
    # stand: neck behind the lower half of the back hump, flat foot
    neck = box("Mon_Neck", 0, 41.0, -165.0, 70.0, 22.0, 210.0, r=6.0)
    assign(neck, mats["stand"])
    foot = rrect("Mon_Foot", 250.0, 190.0, 30.0, -282.0, -272.0, 0.0, 41.0)
    assign(foot, mats["stand"])
    obs.update(body=body, screen=bez, hump=hump, neck=neck, foot=foot)
    return obs, 30.0   # back face of the hump at world y = +30 (local z -30 rotated)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    # 1 Blender unit = 1 mm (STL is unitless; the GLB root is scaled x1000 from metres)

    lid_src = import_stl("VERS_Pi5_2_Lid.stl")
    plate_src = import_stl("VERS_Pi5_3_WallPlate.stl")
    pi_base = build_pi_base()
    bay = build_bay_base()
    plate = build_plate(plate_src)
    bpy.data.objects.remove(plate_src, do_unlink=True)

    export_stl(pi_base, "VERS_Pi5_1_Base_tall.stl")
    bay_copy = dup(bay, "bay_export")
    bay_copy.location.x = 0
    export_stl(bay_copy, "VERS_Pi5_4_Receiver_UPS_Bay.stl")
    bpy.data.objects.remove(bay_copy, do_unlink=True)
    export_stl(lid_src, "VERS_Pi5_2_Lid_print_x2.stl")
    plate_exp = dup(plate, "plate_export")
    plate_exp.location.x = -BAY_X / 2
    export_stl(plate_exp, "VERS_Pi5_3_VESA_Plate_Double.stl")
    bpy.data.objects.remove(plate_exp, do_unlink=True)
    if "--stl-only" in ARGS:
        return

    # ---------- materials ----------
    M = dict(
        pla=mat("PLA graphite", (0.035, 0.037, 0.042), rough=0.55, coat=0.05),
        lid=mat("PETG signal orange", (0.85, 0.30, 0.04), rough=0.42, coat=0.15),
        plate=mat("PETG graphite", (0.08, 0.085, 0.095), rough=0.5),
        pcb=mat("Pi green", (0.02, 0.22, 0.09), rough=0.45, coat=0.4),
        metal=mat("nickel", (0.75, 0.75, 0.77), rough=0.22, metal=1.0),
        black=mat("black plastic", (0.015, 0.015, 0.017), rough=0.45),
        white=mat("white plastic", (0.85, 0.85, 0.83), rough=0.4),
        cooler=mat("anodised", (0.10, 0.10, 0.11), rough=0.3, metal=1.0),
        fanhub=mat("fan", (0.02, 0.02, 0.022), rough=0.35),
        holder=mat("holder", (0.02, 0.02, 0.02), rough=0.6),
        cell=mat("cell wrap", (0.10, 0.33, 0.72), rough=0.25, coat=0.6),
        upspcb=mat("ups pcb", (0.02, 0.05, 0.22), rough=0.45, coat=0.3),
        ledg=mat("led g", (0.0, 0.0, 0.0), emit=(0.1, 1.0, 0.3), es=8.0),
        ledb=mat("led b", (0.0, 0.0, 0.0), emit=(0.1, 0.45, 1.0), es=8.0),
        gold=mat("gold", (0.9, 0.68, 0.3), rough=0.25, metal=1.0),
        rubber=mat("rubber", (0.025, 0.025, 0.028), rough=0.7),
        cable=mat("cable", (0.03, 0.03, 0.035), rough=0.55),
        mon=mat("monitor shell", (0.07, 0.072, 0.08), rough=0.4, coat=0.25),
        stand=mat("stand", (0.12, 0.12, 0.13), rough=0.3, metal=0.8),
        # assets/vers_console.png is a private screenshot (git-ignored); without it the screen is a dark panel
        screen=(mat("screen", (0.0, 0.0, 0.0), img=os.path.join(HERE, "assets", "vers_console.png"), es=1.25)
                if os.path.exists(os.path.join(HERE, "assets", "vers_console.png"))
                else mat("screen", (0.02, 0.03, 0.05), emit=(0.05, 0.12, 0.25), es=0.6)),
        desk=mat("oak desk", (0.33, 0.21, 0.12), rough=0.42),
        wall=mat("wall", (0.55, 0.56, 0.58), rough=0.9),
    )

    # ---------- assemble the mount in its local frame ----------
    lid_pi = lid_src
    lid_pi.name = "Lid_Pi"
    lid_pi.location.z = STACK_LID
    lid_bay = dup(lid_src, "Lid_Bay")
    lid_bay.location = (BAY_X, 0, STACK_LID)
    plate.rotation_euler = (math.radians(180), 0, 0)
    plate.location.z = STACK_TOP
    assign(pi_base, M["pla"])
    assign(bay, M["pla"])
    assign(lid_pi, M["lid"])
    assign(lid_bay, M["lid"])
    assign(plate, M["plate"])
    for o in (pi_base, bay, lid_pi, lid_bay, plate):
        smooth(o)

    inner = []
    for kind, o in pi5_mock():
        assign(o, M.get(kind, M["black"]))
        inner.append(o)
    for kind, o in bay_contents():
        assign(o, M.get(kind, M["black"]))
        o.location.x += BAY_X
        inner.append(o)
    rx_root, rx_objs = import_receiver()
    rx_root.location.x += BAY_X
    ant = []
    for kind, o in antenna():
        assign(o, M[kind])
        o.location.x += BAY_X
        ant.append(o)

    mount = bpy.data.objects.new("Mount", None)
    link(mount)
    for o in [pi_base, bay, lid_pi, lid_bay, plate, rx_root] + inner + ant:
        if o.parent is None:
            o.parent = mount

    # cables (in mount-local coordinates): UPS out -> Pi USB-C, receiver USB-C -> Pi USB-A, Pi HDMI -> monitor
    cab = []
    yb = -FOOT_H / 2
    cab.append(cable("C_ups_pi", [(BAY_X + 15, yb - 2, 10.6), (BAY_X + 22, yb - 22, 11), (-40, yb - 24, 15), (-25.8, yb - 6, 13.5), (-25.8, yb + 8, 13.5)], 1.9, M["cable"]))
    cab.append(cable("C_ups_in", [(BAY_X - 15, yb - 2, 10.6), (BAY_X - 15, yb - 30, 9), (BAY_X - 5, yb - 90, 20), (BAY_X + 10, yb - 260, 40)], 1.9, M["cable"]))
    ux, uy = rx_local(0, 21.0)
    cab.append(cable("C_rx_pi", [(BAY_X - FOOT_W / 2 - 2, uy, Z_RX_BOT + 3.2), (BAY_X - FOOT_W / 2 - 18, uy - 10, Z_RX_BOT), (BAY_X - 40, yb - 34, 8), (40, yb - 40, 8), (FOOT_W / 2 + 22, -20, 12), (FOOT_W / 2 + 4, -3.5, 16.5)], 1.7, M["cable"]))
    cab.append(cable("C_hdmi", [(-11.2, yb - 2, 13.5), (-11.2, yb - 25, 16), (5, yb - 70, 40), (40, yb - 120, STACK_TOP + 10)], 2.4, M["cable"]))
    for c in cab:
        c.parent = mount

    studio()

    # ---------- 1. exploded product shot (no monitor) ----------
    mount.location = (0, 0, 0)
    floor = rrect("Floor", 5000, 5000, 1, -400, -399)
    assign(floor, mat("floor", (0.07, 0.075, 0.085), rough=0.7))
    floor.hide_render = True
    for c in cab:
        c.hide_render = True
    for a in ant:
        a.hide_render = True
    ex = {lid_pi: 70, lid_bay: 70, plate: 140}
    for o, dz in ex.items():
        o.location.z += dz
    area("K", (-260, -420, 420), (-55, 0, 60), 260, 300000)
    area("F", (420, -200, 150), (-55, 0, 60), 300, 90000, (0.85, 0.9, 1.0))
    area("R", (-80, 420, 360), (-55, 0, 60), 220, 160000, (1.0, 0.85, 0.7))
    camera("CamEx", (230, -430, 330), (-60, 0, 85), lens=48, fstop=9)
    sc.view_settings.exposure = 0.5
    render("01_pi5_mount_exploded.png")
    for o, dz in ex.items():
        o.location.z -= dz
    for c in cab:
        c.hide_render = False
    for a in ant:
        a.hide_render = False
    for o in list(bpy.data.objects):
        if o.type == "LIGHT":
            bpy.data.objects.remove(o, do_unlink=True)

    # ---------- monitor scene ----------
    mobs, back_y = monitor(None, M)
    desk = rrect("Desk", 1600, 800, 10, -312, -282, 0, 150)
    assign(desk, M["desk"])
    wall = rrect("Wall", 3000, 30, 1, -320, 1400, 0, 600)
    assign(wall, M["wall"])
    # mount: local z (toward the monitor) -> world -Y; local y -> world +Z
    mount.rotation_euler = (math.radians(90), 0, 0)
    stack_x = -BAY_X / 2   # centre the pair on the VESA pattern
    mount.location = (stack_x * 1.0, back_y + STACK_TOP, 25.0)

    # 2. front hero with the VERS console on screen
    area("Kf", (-700, -900, 500), (0, 0, 0), 600, 1.2e6)
    area("Ff", (800, -700, 200), (0, 0, 0), 700, 3.5e5, (0.85, 0.9, 1.0))
    area("Rim", (300, 600, 600), (0, 0, 0), 500, 6e5, (1.0, 0.85, 0.7))
    camera("CamFront", (-520, -980, 120), (0, 0, -20), lens=40, fstop=5.6)
    sc.view_settings.exposure = 0.4
    render("02_monitor_front_vers_console.png")

    # 3. rear three-quarter: mount on the VESA, antenna up, cables down
    area("Kr", (900, 1100, 500), (0, 60, 0), 700, 4.5e6)
    area("Fr", (-500, 800, 350), (0, 60, 0), 600, 2.2e6, (0.85, 0.9, 1.0))
    area("Top", (0, 250, 700), (0, 60, 0), 500, 1.2e6)
    camera("CamRear", (620, 980, 260), (-30, 80, 10), lens=45, fstop=6.3)
    wall.hide_render = True
    sc.view_settings.exposure = 0.6
    render("03_monitor_rear_mount.png")

    # 4. rear close-up of the receiver / UPS bay side (receiver USB-C, vents, SMA antenna, cables)
    area("Kc", (-420, 420, 260), (-60, 60, 20), 220, 9e5)
    camera("CamClose", (-330, 420, 190), (-35, 70, 15), lens=55, fstop=4.0)
    render("04_mount_closeup.png")


main()
