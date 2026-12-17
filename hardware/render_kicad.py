"""
KiCad 3D renders (kicad-cli pcb render, raytraced) of the VERS V2 board and each node role.
Run with KiCad's Python after build_kicad_board.py:
  "%LOCALAPPDATA%/Programs/KiCad/10.0/bin/python.exe" render_kicad.py
Role boards are copies of the full board with the 3D models of unpopulated (DNP) parts removed.
Also exports the board GLBs the Blender enclosure script imports (run it afterwards).
"""
import os
import subprocess
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vers_board_netlist as NL  # noqa: E402

KICAD = os.environ.get("KICAD_ROOT", r"C:\Users\User\AppData\Local\Programs\KiCad\10.0")
CLI = os.path.join(KICAD, "bin", "kicad-cli.exe")
SRC = os.path.join(HERE, "kicad_v2", "VERS_Unified_V2.kicad_pcb")
OUT = os.path.join(HERE, "renders", "kicad")
os.makedirs(OUT, exist_ok=True)

ROLE_OF = {p["ref"]: p["role"] for p in NL.PARTS}


def role_board(role, extra=()):
    keep = set(NL.NODE_ROLES[role]) | set(extra)
    b = pcbnew.LoadBoard(SRC)
    for fp in b.GetFootprints():
        r = ROLE_OF.get(fp.GetReference())
        if r and r not in keep:
            fp.Models().clear()
            fp.SetDNP(True)
    name = role + "".join("_" + e.lower() for e in extra)
    path = os.path.join(HERE, "kicad_v2", "VERS_Unified_V2_%s.kicad_pcb" % name)
    pcbnew.SaveBoard(path, b)
    return path


def render(pcb, name, side="top", rotate=None, zoom=1.0, w=2400, h=1600, perspective=True, pan=None):
    out = os.path.join(OUT, name)
    cmd = [CLI, "pcb", "render", "-o", out, "-w", str(w), "-h", str(h), "--side", side,
           "--quality", "high", "--floor", "--background", "opaque", "--zoom", str(zoom),
           "--light-camera", "0.35", "--light-top", "0.55", "--light-side", "0.35"]
    if perspective:
        cmd.append("--perspective")
    if rotate:
        cmd += ["--rotate", rotate]
    if pan:
        cmd += ["--pan", pan]
    cmd.append(pcb)
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(name, "OK" if r.returncode == 0 else r.stdout[-400:] + r.stderr[-400:])


def export_enclosure_glbs():
    """Board GLBs for build_enclosure_blender.py. The origin MUST be the board's top-left corner
    (KiCad page 100,100 mm) and DNP parts must be dropped, or the board lands outside the case."""
    out_dir = os.path.join(HERE, "enclosure", "board_glb")
    os.makedirs(out_dir, exist_ok=True)
    for name, role, extra in (("home", "home", ()), ("env", "env", ("GPS",)), ("receiver", "receiver", ())):
        pcb = role_board(role, extra)
        out = os.path.join(out_dir, "VERS_V2_%s.glb" % name)
        cmd = [CLI, "pcb", "export", "glb", "--subst-models", "--no-dnp", "--include-tracks", "--include-pads",
               "--include-zones", "--include-silkscreen", "--include-soldermask", "--user-origin", "100x100mm",
               "-f", "-o", out, pcb]
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(os.path.basename(out), "OK" if r.returncode == 0 else r.stdout[-400:] + r.stderr[-400:])


if __name__ == "__main__":
    only = sys.argv[1:]
    jobs = [
        (SRC, "01_full_board_iso.png", dict(rotate="-38,0,-28", zoom=0.88)),
        (SRC, "02_full_board_top.png", dict(side="top", perspective=False, zoom=1.0)),
        (SRC, "03_full_board_bottom_modules.png", dict(rotate="142,0,-28", zoom=0.88)),
        (SRC, "04_closeup_controls.png", dict(rotate="-50,0,-15", zoom=2.3, pan="-1.2,1.4,0")),
    ]
    for role, n in (("home", "05"), ("env", "06"), ("extender", "07"), ("receiver", "08")):
        jobs.append((role_board(role), "%s_%s_node_iso.png" % (n, role), dict(rotate="-38,0,-28", zoom=0.88)))
    jobs.append((role_board("env", ("GPS",)), "09_env_node_with_gps_iso.png", dict(rotate="-38,0,-28", zoom=0.88)))
    jobs.append((SRC, "10_gps_option_closeup.png", dict(rotate="-45,0,-20", zoom=2.4, pan="-0.4,-0.9,0")))
    for pcb, name, kw in jobs:
        if only and not any(o in name for o in only):
            continue
        render(pcb, name, **kw)
    if not only or "glb" in only:
        export_enclosure_glbs()   # Env enclosure shows the optional GPS fitted (worst-case height)
