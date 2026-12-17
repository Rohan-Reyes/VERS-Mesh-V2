"""
Small 2-layer grid autorouter for the VERS V2 board (KiCad pcbnew API + numpy).

- 0.25 mm grid, 8-direction A* per layer, vias between F.Cu and B.Cu.
- Separate clearance maps for Signal tracks, Power tracks and vias, so each class keeps
  its own width + clearance from every other net's copper.
- Multi-pad nets are routed as a tree (nearest remaining pad first).
- GND is not routed: both layers carry GND pours, and every SMD GND pad gets a short stub
  to a stitching via so it reaches the back pour even if the front pour is cut up.
- Failed nets are moved to the front of the queue and the whole board is re-routed.

KiCad's DRC (kicad-cli pcb drc) remains the final judge; check_routes.py runs it.
"""
import heapq
import math

import numpy as np
import pcbnew

G = 0.25            # grid pitch, mm
EDGE_CLR = 0.55     # copper to board edge (rule 0.5)
MARGIN = 0.06       # grid quantisation safety added to every clearance
VIA_COST = 12.0
TURN_COST = 0.35
F, B = 0, 1


class Router:
    def __init__(self, board, NL, ox, oy):
        self.board, self.NL, self.ox, self.oy = board, NL, ox, oy
        self.nx = int(round(NL.BOARD_W / G)) + 1
        self.ny = int(round(NL.BOARD_H / G)) + 1
        self.cls = {}
        for name, (w, c) in NL.NET_CLASSES.items():
            self.cls[name] = dict(hw=w / 2.0, clr=c)
        self.via = {"Power": (0.6, 0.3), "Signal": (0.6, 0.3)}
        self.clr = max(c for _, c in NL.NET_CLASSES.values())
        self.net_id = {}
        for i, n in enumerate(NL.all_nets(), 1):
            self.net_id[n] = i
        self.id_net = {v: k for k, v in self.net_id.items()}
        # owner grids: [class][layer] -> int32 (0 free, >0 net id, -1 blocked/multi)
        self.classes = ["Signal", "Power", "Via"]
        self.radius = {
            "Signal": self.cls["Signal"]["hw"] + self.clr + MARGIN,
            "Power": self.cls["Power"]["hw"] + self.clr + MARGIN,
            "Via": self.via["Power"][0] / 2 + self.clr + MARGIN,
        }
        self.grid = {c: [np.zeros((self.ny, self.nx), np.int32) for _ in (F, B)] for c in self.classes}
        self.pad_cells = {}  # net -> list of (layer, set(cells)) per pad
        self.tracks = []
        self.vias = []
        self.gnd_stub_ends = []
        self.gnd_stub_ends_pre = []
        self.fine_cells = set()   # fan-out stub ends: power nets reach these at signal width

    # ---------------- coordinates ----------------
    def to_mm(self, v):
        return pcbnew.ToMM(v.x) - self.ox, pcbnew.ToMM(v.y) - self.oy

    def cell_xy(self, i, j):
        return i * G, j * G

    def stamp_rect(self, layer, x0, y0, x1, y1, nid, grow):
        for c in self.classes:
            r = self.radius[c] + grow
            i0 = max(0, int(math.ceil((x0 - r) / G - 1e-9)))
            i1 = min(self.nx - 1, int(math.floor((x1 + r) / G + 1e-9)))
            j0 = max(0, int(math.ceil((y0 - r) / G - 1e-9)))
            j1 = min(self.ny - 1, int(math.floor((y1 + r) / G + 1e-9)))
            if i1 < i0 or j1 < j0:
                continue
            g = self.grid[c][layer][j0:j1 + 1, i0:i1 + 1]
            if nid <= 0:
                g[:] = -1
            else:
                free = g == 0
                other = (g != 0) & (g != nid)
                g[free] = nid
                g[other] = -1

    def stamp_rect_class(self, c, layer, x0, y0, x1, y1, nid):
        r = self.radius[c]
        i0 = max(0, int(math.ceil((x0 - r) / G - 1e-9)))
        i1 = min(self.nx - 1, int(math.floor((x1 + r) / G + 1e-9)))
        j0 = max(0, int(math.ceil((y0 - r) / G - 1e-9)))
        j1 = min(self.ny - 1, int(math.floor((y1 + r) / G + 1e-9)))
        if i1 >= i0 and j1 >= j0:
            self.grid[c][layer][j0:j1 + 1, i0:i1 + 1] = nid

    def block_vias(self, x, y, rad):
        # hole-to-hole: no other via within via radius + hole spacing (0.25) + margin
        r = rad + self.via["Signal"][0] / 2 + 0.3
        i0, i1 = max(0, int(math.ceil((x - r) / G))), min(self.nx - 1, int(math.floor((x + r) / G)))
        j0, j1 = max(0, int(math.ceil((y - r) / G))), min(self.ny - 1, int(math.floor((y + r) / G)))
        for L in (F, B):
            self.grid["Via"][L][j0:j1 + 1, i0:i1 + 1] = -1

    def stamp_disk(self, layer, x, y, rad, nid):
        for c in self.classes:
            r = self.radius[c] + rad
            i0 = max(0, int(math.ceil((x - r) / G)))
            i1 = min(self.nx - 1, int(math.floor((x + r) / G)))
            j0 = max(0, int(math.ceil((y - r) / G)))
            j1 = min(self.ny - 1, int(math.floor((y + r) / G)))
            if i1 < i0 or j1 < j0:
                continue
            jj, ii = np.mgrid[j0:j1 + 1, i0:i1 + 1]
            m = (ii * G - x) ** 2 + (jj * G - y) ** 2 <= r * r + 1e-9
            g = self.grid[c][layer][j0:j1 + 1, i0:i1 + 1]
            free = m & (g == 0)
            other = m & (g != 0) & (g != nid)
            g[free] = nid
            g[other] = -1

    # ---------------- obstacles ----------------
    def load_obstacles(self):
        # board edge
        for c in self.classes:
            k = int(math.ceil((EDGE_CLR + self.radius[c] - self.clr) / G))
            for L in (F, B):
                g = self.grid[c][L]
                g[:k, :] = -1
                g[-k:, :] = -1
                g[:, :k] = -1
                g[:, -k:] = -1
        # rule areas (antenna keepout) on footprints
        for fp in self.board.GetFootprints():
            for z in fp.Zones():
                if z.GetIsRuleArea() and z.GetDoNotAllowTracks():
                    bb = z.GetBoundingBox()
                    x0, y0 = self.to_mm(bb.GetOrigin())
                    x1, y1 = self.to_mm(bb.GetEnd())
                    for L in (F, B):
                        self.stamp_rect(L, x0, y0, x1, y1, -1, -self.clr)
        # pads
        for fp in self.board.GetFootprints():
            for pad in fp.Pads():
                net = pad.GetNetname()
                nid = self.net_id.get(net, 0)
                layers = []
                if pad.IsOnLayer(pcbnew.F_Cu):
                    layers.append(F)
                if pad.IsOnLayer(pcbnew.B_Cu):
                    layers.append(B)
                bb = pad.GetBoundingBox()
                x0, y0 = self.to_mm(bb.GetOrigin())
                x1, y1 = self.to_mm(bb.GetEnd())
                if pad.HasHole() and not layers:
                    layers = [F, B]
                if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                    layers = [F, B]
                    nid = -1
                for L in layers:
                    self.stamp_rect(L, x0, y0, x1, y1, nid if nid else -1, 0.0)
                    self.stamp_rect_class("Via", L, x0, y0, x1, y1, -1)   # no via-in-pad
                if nid > 0:
                    cells = set()
                    cx, cy = self.to_mm(pad.GetPosition())
                    for L in layers:
                        for j in range(int(math.floor(y0 / G)), int(math.ceil(y1 / G)) + 1):
                            for i in range(int(math.floor(x0 / G)), int(math.ceil(x1 / G)) + 1):
                                pt = pcbnew.VECTOR2I(pcbnew.FromMM(self.ox + i * G), pcbnew.FromMM(self.oy + j * G))
                                if pad.HitTest(pt):
                                    cells.add((L, i, j))
                        if not any(c[0] == L for c in cells):
                            cells.add((L, int(round(cx / G)), int(round(cy / G))))
                    self.pad_cells.setdefault(net, []).append(cells)
        self.fanout_all()
        # a pad's own copper always belongs to its net, even where a neighbour's clearance halo overlaps
        for net, plist in self.pad_cells.items():
            nid = self.net_id[net]
            for cells in plist:
                for (L, i, j) in cells:
                    for c in ("Signal", "Power"):
                        self.grid[c][L][j, i] = nid

    # ---------------- fine-pitch fan-out ----------------
    FANOUT = {"U3": 0.20, "J1": 0.25}   # ref -> stub width (mm)
    LOW_CURRENT = {"U3"}                # power legs to these pads may use signal width (SC7A20: ~10 uA)

    def fanout_all(self):
        for fp in self.board.GetFootprints():
            ref = fp.GetReference()
            if ref not in self.FANOUT:
                continue
            w = self.FANOUT[ref]
            pads = [p for p in fp.Pads() if p.GetNetname() and not p.HasHole()]
            if not pads:
                continue
            usb = [p for p in pads if ref == "J1" and p.GetNumber() in ("A6", "B6", "A7", "B7")]
            cs = [self.to_mm(p.GetPosition()) for p in pads]
            xs = [c[0] for c in cs]
            ys = [c[1] for c in cs]
            bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
            fx, fy = self.to_mm(fp.GetPosition())
            groups = {}
            for p, (cx, cy) in zip(pads, cs):
                if bx1 - bx0 < 0.3:
                    d = (1 if cx >= fx else -1, 0)
                elif by1 - by0 < 0.3:
                    d = (0, 1 if cy >= fy else -1)
                else:
                    dist = {(-1, 0): cx - bx0, (1, 0): bx1 - cx, (0, -1): cy - by0, (0, 1): by1 - cy}
                    d = min(dist, key=dist.get)
                groups.setdefault(d, []).append((p, cx, cy))
            for d, lst in groups.items():
                lst.sort(key=lambda t: (t[2], t[1]) if d[0] else (t[1], t[2]))
                for k, (p, cx, cy) in enumerate(lst):
                    if p in usb:
                        continue
                    self._stub(p, cx, cy, d, w, extra=((1.4 if ref == 'J1' else 0.9) if k % 2 else 0.0))
                if usb:
                    self._usb_cross(usb, d)

    def _usb_cross(self, usb, d):
        """USB-C D-/D+/D-/D+ interleave: join D- on B.Cu through two small vias right behind the
        pad row, run D+ past them and join it on F.Cu. Leaves one routing target per net."""
        byn = {p.GetNumber(): p for p in usb}
        vd, vdr, w = 0.45, 0.2, 0.2
        half = max((pcbnew.ToMM(p.GetBoundingBox().GetWidth()) if d[0] else
                    pcbnew.ToMM(p.GetBoundingBox().GetHeight())) for p in usb) / 2
        e1, e2 = half + 0.55, half + 1.55
        ends = {}
        for num, depth in (("A7", e1), ("B7", e1), ("A6", e2), ("B6", e2)):
            p = byn[num]
            cx, cy = self.to_mm(p.GetPosition())
            ex, ey = cx + d[0] * depth, cy + d[1] * depth
            self._add_seg(p.GetNetname(), F, cx, cy, ex, ey, w)
            ends[num] = (ex, ey)
        nm, np_ = byn["A7"].GetNetname(), byn["A6"].GetNetname()
        for num in ("A7", "B7"):
            x, y = ends[num]
            self.vias.append((nm, x, y, vd, vdr))
            for L in (F, B):
                self.stamp_disk(L, x, y, vd / 2, self.net_id[nm])
            self.block_vias(x, y, vd / 2)
        self._add_seg(nm, B, *ends["A7"], *ends["B7"], w)
        jx = (ends["A6"][0] + ends["B6"][0]) / 2
        jy = (ends["A6"][1] + ends["B6"][1]) / 2
        self._add_seg(np_, F, *ends["A6"], jx, jy, w)
        self._add_seg(np_, F, jx, jy, *ends["B6"], w)
        # targets: D- = the outer via (both layers), D+ = a grid point beyond the D+ join
        mx = (ends["A6"][0] + ends["B6"][0]) / 2 + d[0] * 0.5
        my = (ends["A6"][1] + ends["B6"][1]) / 2 + d[1] * 0.5
        gx, gy = round(mx / G) * G, round(my / G) * G
        jx = (ends["A6"][0] + ends["B6"][0]) / 2
        jy = (ends["A6"][1] + ends["B6"][1]) / 2
        self._add_seg(np_, F, jx, jy, jx + d[0] * 0.5, jy + d[1] * 0.5, w)
        self._add_seg(np_, F, jx + d[0] * 0.5, jy + d[1] * 0.5, gx, gy, w)
        vx, vy = ends["A7"]
        tgt_m = {(L, int(round(vx / G)), int(round(vy / G))) for L in (F, B)}
        tgt_p = {(F, int(round(gx / G)), int(round(gy / G)))}
        for net, tgt, nums in ((nm, tgt_m, ("A7", "B7")), (np_, tgt_p, ("A6", "B6"))):
            centres = [self.to_mm(byn[n].GetPosition()) for n in nums]
            keep = []
            for cells in self.pad_cells.get(net, []):
                hit = any(any(abs(i * G - cx) < 0.2 and abs(j * G - cy) < 0.2 for (_, i, j) in cells)
                          for cx, cy in centres)
                if not hit:
                    keep.append(cells)
            keep.append(tgt)
            self.pad_cells[net] = keep
            for (L, i, j) in tgt:
                for c in ("Signal", "Power"):
                    self.grid[c][L][j, i] = self.net_id[net]

    def _add_seg(self, net, L, x0, y0, x1, y1, w):
        if math.hypot(x1 - x0, y1 - y0) < 1e-6:
            return
        self.tracks.append((net, L, x0, y0, x1, y1, w))
        n = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / (G / 2))))
        for t in range(n + 1):
            self.stamp_disk(L, x0 + (x1 - x0) * t / n, y0 + (y1 - y0) * t / n, w / 2, self.net_id[net])

    def _stub(self, pad, cx, cy, d, w, extra):  # noqa: C901
        net = pad.GetNetname()
        nid = self.net_id[net]
        L = F if pad.IsOnLayer(pcbnew.F_Cu) else B
        bb = pad.GetBoundingBox()
        half = (pcbnew.ToMM(bb.GetWidth()) if d[0] else pcbnew.ToMM(bb.GetHeight())) / 2
        length = half + 0.9 + extra
        ax, ay = cx + d[0] * length, cy + d[1] * length
        # snap the end to the routing grid
        ex, ey = round(ax / G) * G, round(ay / G) * G
        pts = [(cx, cy), (ax, ay)] if (abs(ax - ex) < 1e-6 and abs(ay - ey) < 1e-6) else [(cx, cy), (ax, ay), (ex, ey)]
        if d[0]:
            pts = [(cx, cy), (ex, cy), (ex, ey)]
        else:
            pts = [(cx, cy), (cx, ey), (ex, ey)]
        for a, b in zip(pts, pts[1:]):
            if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-6:
                continue
            self.tracks.append((net, L, a[0], a[1], b[0], b[1], w))
            n = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / (G / 2))))
            for t in range(n + 1):
                self.stamp_disk(L, a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n, w / 2, nid)
        ei, ej = int(round(ex / G)), int(round(ey / G))
        lst = self.pad_cells.get(net, [])
        # replace this pad's own cell set by the stub end
        own = {(L, int(round(cx / G)), int(round(cy / G)))}
        for idx, cells in enumerate(lst):
            if own & cells or any(abs(i * G - cx) < 0.2 and abs(j * G - cy) < 0.2 for (_, i, j) in cells):
                lst[idx] = {(L, ei, ej)}
                if pad.GetParentFootprint().GetReference() in self.LOW_CURRENT:
                    self.fine_cells.add((L, ei, ej))
                break
        if net == "GND":
            self.gnd_stub_ends.append((L, ei, ej))
            if pad.GetParentFootprint().GetReference() != "J1":
                self.gnd_stub_ends_pre.append((L, ei, ej))

    # ---------------- A* ----------------
    def walkable(self, nid, cname):
        out = []
        for L in (F, B):
            g = self.grid[cname][L]
            out.append(((g == 0) | (g == nid)).ravel().tolist())
        gv0 = self.grid["Via"][F]
        gv1 = self.grid["Via"][B]
        via_ok = (((gv0 == 0) | (gv0 == nid)) & ((gv1 == 0) | (gv1 == nid))).ravel().tolist()
        return out, via_ok

    def astar(self, sources, targets, walk, via_ok, max_nodes=400000):
        nx = self.nx
        tgt = {(L, j * nx + i) for (L, i, j) in targets}
        tx = [i for (_, i, _) in targets]
        ty = [j for (_, _, j) in targets]
        tminx, tmaxx, tminy, tmaxy = min(tx), max(tx), min(ty), max(ty)

        def h(idx):
            i, j = idx % nx, idx // nx
            dx = max(tminx - i, 0, i - tmaxx)
            dy = max(tminy - j, 0, j - tmaxy)
            return (max(dx, dy) + 0.4142 * min(dx, dy))

        openh = []
        gbest = {}
        came = {}
        cnt = 0
        for (L, i, j) in sources:
            idx = j * nx + i
            if not walk[L][idx]:
                continue
            k = (L, idx)
            gbest[k] = 0.0
            came[k] = (None, -1)
            heapq.heappush(openh, (h(idx), 0.0, cnt, L, idx, -1))
            cnt += 1
        moves = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
                 (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)]
        expanded = 0
        while openh:
            f, neg_g, _, L, idx, d = heapq.heappop(openh)
            gc = -neg_g
            k = (L, idx)
            if gc > gbest.get(k, 1e18) + 1e-9:
                continue
            if k in tgt:
                path = []
                while k is not None:
                    path.append(k)
                    k = came[k][0]
                return path[::-1]
            expanded += 1
            if expanded > max_nodes:
                return None
            i, j = idx % nx, idx // nx
            wl = walk[L]
            for di, (dx, dy, c) in enumerate(moves):
                ni, nj = i + dx, j + dy
                if ni < 0 or nj < 0 or ni >= nx or nj >= self.ny:
                    continue
                nidx = nj * nx + ni
                if not wl[nidx]:
                    continue
                if dx and dy and not (wl[j * nx + ni] and wl[nj * nx + i]):
                    continue
                ng = gc + c + (TURN_COST if (d >= 0 and d != di) else 0.0)
                nk = (L, nidx)
                if ng < gbest.get(nk, 1e18) - 1e-9:
                    gbest[nk] = ng
                    came[nk] = (k, di)
                    heapq.heappush(openh, (ng + h(nidx), -ng, cnt, L, nidx, di))
                    cnt += 1
            # via
            if via_ok[idx]:
                OL = 1 - L
                if walk[OL][idx]:
                    ng = gc + VIA_COST
                    nk = (OL, idx)
                    if ng < gbest.get(nk, 1e18) - 1e-9:
                        gbest[nk] = ng
                        came[nk] = (k, -1)
                        heapq.heappush(openh, (ng + h(idx), -ng, cnt, OL, idx, -1))
                        cnt += 1
        return None

    # ---------------- commit ----------------
    def commit(self, net, path, width_class=None):
        nid = self.net_id[net]
        cname = width_class or self.NL.net_class(net)
        hw = self.cls[cname]["hw"]
        vd, vdr = self.via[cname]
        nx = self.nx
        pts = [(L, (idx % nx) * G, (idx // nx) * G) for (L, idx) in path]
        # vias
        for a, b in zip(pts, pts[1:]):
            if a[0] != b[0]:
                self.vias.append((net, a[1], a[2], vd, vdr))
                for L in (F, B):
                    self.stamp_disk(L, a[1], a[2], vd / 2, nid)
                self.block_vias(a[1], a[2], vd / 2)
        # segments: compress collinear runs on each layer
        run = [pts[0]]
        for p in pts[1:]:
            if p[0] != run[-1][0]:
                self._emit(net, run, hw, nid)
                run = [p]
                continue
            if len(run) >= 2:
                d1 = (run[-1][1] - run[-2][1], run[-1][2] - run[-2][2])
                d2 = (p[1] - run[-1][1], p[2] - run[-1][2])
                if abs(d1[0] * d2[1] - d1[1] * d2[0]) < 1e-9 and (d1[0] * d2[0] + d1[1] * d2[1]) > 0:
                    run[-1] = p
                    continue
            run.append(p)
        self._emit(net, run, hw, nid)

    def _emit(self, net, run, hw, nid):
        for a, b in zip(run, run[1:]):
            self.tracks.append((net, a[0], a[1], a[2], b[1], b[2], hw * 2))
            n = max(1, int(math.ceil(math.hypot(b[1] - a[1], b[2] - a[2]) / (G / 2))))
            for t in range(n + 1):
                x = a[1] + (b[1] - a[1]) * t / n
                y = a[2] + (b[2] - a[2]) * t / n
                self.stamp_disk(a[0], x, y, hw, nid)

    def route_net(self, net):
        nid = self.net_id[net]
        cname = self.NL.net_class(net)
        pads = [set(p) for p in self.pad_cells.get(net, []) if p]
        if len(pads) < 2:
            return True
        fine = [p for p in pads if p & self.fine_cells] if cname == "Power" else []
        normal = [p for p in pads if not (p & self.fine_cells)] if cname == "Power" else pads
        if not normal:
            normal, fine = fine[:1], fine[1:]
        tree = set(normal[0])
        for group, cls in ((normal[1:], cname), (fine, "Signal")):
            remaining = list(group)
            walk, via_ok = self.walkable(nid, cls)
            while remaining:
                targets = set().union(*remaining)
                path = self.astar(tree, targets, walk, via_ok)
                if path is None:
                    return False
                self.commit(net, path, width_class=cls)
                walk, via_ok = self.walkable(nid, cls)
                nx = self.nx
                for (L, idx) in path:
                    tree.add((L, idx % nx, idx // nx))
                end = path[-1]
                hit = (end[0], end[1] % nx, end[1] // nx)
                for p in remaining:
                    if hit in p:
                        tree |= p
                        remaining.remove(p)
                        break
        return True

    def stitch_gnd(self, R=24, skip=()):
        """Stub + via from each SMD GND pad, plus a coarse via fence, for the GND pours."""
        nid = self.net_id["GND"]
        walk, via_ok = self.walkable(nid, "Signal")
        nx = self.nx
        n_stub = 0
        starts = []
        done = getattr(self, "_gnd_done", set())
        self._gnd_done = done
        for fp in self.board.GetFootprints():
            if fp.GetReference() in self.FANOUT or fp.GetReference() in skip:
                continue
            for pad in fp.Pads():
                if pad.GetNetname() != "GND" or pad.HasHole():
                    continue
                L = F if pad.IsOnLayer(pcbnew.F_Cu) else B
                cx, cy = self.to_mm(pad.GetPosition())
                starts.append((L, int(round(cx / G)), int(round(cy / G))))
        if not skip:
            starts += self.gnd_stub_ends   # USB-C stubs only after signals are routed
        else:
            starts += [e for e in self.gnd_stub_ends if e in self.gnd_stub_ends_pre]
        for (L, si, sj) in starts:
            if (L, si, sj) in done:
                continue
            targets = set()
            for j in range(max(0, sj - R), min(self.ny, sj + R + 1)):
                for i in range(max(0, si - R), min(nx, si + R + 1)):
                    idx = j * nx + i
                    if via_ok[idx] and walk[L][idx] and (i, j) != (si, sj):
                        targets.add((L, i, j))
            if not targets:
                continue
            path = self.astar({(L, si, sj)}, targets, walk, via_ok, 60000)
            if not path:
                continue
            # never hop layers inside a stub: keep only the same-layer prefix
            path = [p for p in path if p[0] == L]
            end = path[-1]
            bi, bj = end[1] % nx, end[1] // nx
            if len(path) > 1:
                self.commit("GND", path)
            self.vias.append(("GND", bi * G, bj * G, 0.6, 0.3))
            for LL in (F, B):
                self.stamp_disk(LL, bi * G, bj * G, 0.3, nid)
            self.block_vias(bi * G, bj * G, 0.3)
            walk, via_ok = self.walkable(nid, "Signal")
            done.add((L, si, sj))
            n_stub += 1
        return n_stub

    def via_fence(self):
        nid = self.net_id["GND"]
        walk, via_ok = self.walkable(nid, "Signal")
        nx = self.nx
        # via fence on a 5 mm grid wherever it fits
        n_fence = 0
        step = int(5.0 / G)
        for j in range(step // 2, self.ny, step):
            for i in range(step // 2, nx, step):
                if via_ok[j * nx + i]:
                    self.vias.append(("GND", i * G, j * G, 0.6, 0.3))
                    for LL in (F, B):
                        self.stamp_disk(LL, i * G, j * G, 0.3, nid)
                    self.block_vias(i * G, j * G, 0.3)
                    walk, via_ok = self.walkable(nid, "Signal")
                    n_fence += 1
        return n_fence


def _hpwl(r, net):
    xs, ys = [], []
    for cells in r.pad_cells.get(net, []):
        for (_, i, j) in cells:
            xs.append(i)
            ys.append(j)
    return (max(xs) - min(xs) + max(ys) - min(ys)) if xs else 0


def route_board(board, NL, ox, oy, passes=6):
    order = None
    best = None
    for p in range(passes):
        r = Router(board, NL, ox, oy)
        r.load_obstacles()
        stubs = r.stitch_gnd(R=6, skip=("J1",))
        nets = [n for n in NL.all_nets() if n != "GND" and len(r.pad_cells.get(n, [])) >= 2]
        if order is None:
            # power first (wide, least flexible), then short signals before long ones
            order = sorted(nets, key=lambda n: (NL.net_class(n) != "Power", _hpwl(r, n)))
        failed = [n for n in order if not r.route_net(n)]
        print("route pass %d: %d/%d nets, failed: %s" % (p + 1, len(order) - len(failed), len(order), failed))
        if best is None or len(failed) < len(best[1]):
            best = (r, failed)
        if not failed:
            break
        order = failed + [n for n in order if n not in failed]
    r, failed = best
    stubs += r.stitch_gnd(R=24)
    fence = r.via_fence()
    print("GND stitching: %d pad stubs (before signal routing), %d fence vias" % (stubs, fence))
    _apply(board, r, ox, oy)
    return failed


def _apply(board, r, ox, oy):
    mm = pcbnew.FromMM
    for (net, L, x0, y0, x1, y1, w) in r.tracks:
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(pcbnew.VECTOR2I(mm(ox + x0), mm(oy + y0)))
        t.SetEnd(pcbnew.VECTOR2I(mm(ox + x1), mm(oy + y1)))
        t.SetWidth(mm(w))
        t.SetLayer(pcbnew.F_Cu if L == F else pcbnew.B_Cu)
        t.SetNet(board.FindNet(net))
        board.Add(t)
    for (net, x, y, d, dr) in r.vias:
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(pcbnew.VECTOR2I(mm(ox + x), mm(oy + y)))
        v.SetWidth(mm(d))
        v.SetDrill(mm(dr))
        v.SetNet(board.FindNet(net))
        board.Add(v)
