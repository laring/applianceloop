#!/usr/bin/env python3
"""lit 桌面风扇 · 自动生成 PCB（KiCad pcbnew + Freerouting）
输入: spec/product.yaml、pcb/poc_power/circuit.json（由 pcb/power_block.py 生成）
流程: 板框 → 载入官方封装 → 按 spec 锚点与自动摆放 → 赋网络 → 导出 DSN → Freerouting
      → 导入布线 → 铺地 → DRC → 导出 Gerber/钻孔/坐标/STEP → 输出布局 JSON 与预览图
输出: pcb/poc_power/board/ 下的 .kicad_pcb、gerber、drill、pos、step，以及 board_layout.json、board_preview.png
用法: python pcb/build_board.py [--no-route]
环境变量: FREEROUTING_JAR（默认 /tmp/frt/fr_v2.1.0.jar，需 Java ≥ 21 且该版本可运行）
坐标: 局部坐标原点在 PCB 中心，x 向右、y 向后（前缘为负）；KiCad 板坐标 = (100 + x, 100 - y)
说明: 摆放与布线为自动结果，仅作工程参考，须经 DRC 与人工评审。
"""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pcbnew
import yaml
from pcbnew import FromMM, ToMM, VECTOR2I

SOURCE = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("IIINNOW_PIPELINE_WORKSPACE", SOURCE))
OUT = ROOT / "pcb/poc_power/board"
FP_DIR = Path(os.environ.get("KICAD_FOOTPRINT_DIR", "/usr/share/kicad/footprints"))
JAR = Path(os.environ.get("FREEROUTING_JAR", "/tmp/frt/fr_v2.1.0.jar"))
BX, BY = 100.0, 100.0
NO_ROUTE = "--no-route" in sys.argv

spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
circ = json.loads((ROOT / "pcb/poc_power/circuit.json").read_text(encoding="utf-8"))
pcb = spec["electrical"]["pcb"]
shape = pcb.get("shape", "trapezoid")
T = float(pcb["thickness_mm"])
if shape == "circle":
    R_PCB = float(pcb["diameter_mm"]) / 2
    L = W = 2 * R_PCB
    CH = 0.0
else:
    L, W, CH = float(pcb["size_mm"]["l"]), float(pcb["size_mm"]["w"]), float(pcb["front_chamfer_mm"])
USB_OVERHANG = float(spec["mech"].get("base_layout", {}).get("usb_overhang_mm", 1.0))

# 元器件高度（假设，待数据表核对）：[顶面向上高度, 底面向下高度] mm
HEIGHTS = {"R_0603": 0.55, "C_0603": 0.95, "C_0805": 1.45, "SOT-23-5": 1.45, "TSSOP-20": 1.2,
           "D_SMB": 2.3, "LED_0603": 0.7, "USB_C": 3.26, "SW_Push": float(spec["electrical"]["button"]["max_height_mm"]),
           "PinHeader": 8.5, "WS2812B": 1.6}   # WS2812B 高度为假设


HEIGHTS.update(pcb.get("heights_mm", {}))


def height_of(fpname):
    for k, v in HEIGHTS.items():
        if k in fpname:
            return v
    return 2.0


def K(x, y):                      # 局部(x, y向后) → KiCad 板坐标 mm
    return BX + x, BY - y


def V(x, y):
    return VECTOR2I(FromMM(x), FromMM(y))


# ---------- 板框（局部坐标，y 向后为正）----------
if shape == "circle":
    outline_local = [(R_PCB * math.cos(2 * math.pi * k / 72), R_PCB * math.sin(2 * math.pi * k / 72)) for k in range(72)]
else:
    outline_local = [(-L / 2, W / 2), (L / 2, W / 2), (L / 2, -W / 2 + CH),
                     (L / 2 - CH, -W / 2), (-L / 2 + CH, -W / 2), (-L / 2, -W / 2 + CH)]
outline_k = [K(x, y) for x, y in outline_local]

board = pcbnew.BOARD()
rules = pcb.get("routing_mm", {})
track_mm, clearance_mm = rules.get("track", 0.3), rules.get("clearance", 0.2)
via_mm, drill_mm = rules.get("via", 0.8), rules.get("drill", 0.4)
power_nets = rules.get("power_nets", [])


def set_routing_classes(target):
    settings = target.GetDesignSettings().m_NetSettings
    signal = settings.GetDefaultNetclass() if hasattr(settings, "GetDefaultNetclass") else settings.m_DefaultNetClass
    signal.SetTrackWidth(FromMM(track_mm))
    signal.SetClearance(FromMM(clearance_mm))
    signal.SetViaDiameter(FromMM(via_mm))
    signal.SetViaDrill(FromMM(drill_mm))
    if power_nets:
        power = pcbnew.NETCLASS("Power")
        power.SetTrackWidth(FromMM(rules["power_track"]))
        power.SetClearance(FromMM(clearance_mm))
        power.SetViaDiameter(FromMM(via_mm))
        power.SetViaDrill(FromMM(drill_mm))
        settings.SetNetclass("Power", power)
        for name in power_nets:
            settings.SetNetclassPatternAssignment(name, "Power")
        settings.RecomputeEffectiveNetclasses()

for i in range(len(outline_k)):
    a, b = outline_k[i], outline_k[(i + 1) % len(outline_k)]
    seg = pcbnew.PCB_SHAPE(board)
    seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
    seg.SetLayer(pcbnew.Edge_Cuts)
    seg.SetWidth(FromMM(0.1))
    seg.SetStart(V(*a)); seg.SetEnd(V(*b))
    board.Add(seg)


def dist_to_edges(px, py):
    best = 1e9
    for i in range(len(outline_k)):
        (x1, y1), (x2, y2) = outline_k[i], outline_k[(i + 1) % len(outline_k)]
        dx, dy = x2 - x1, y2 - y1
        t = max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)))
    return best


def inside(px, py):
    c, n = False, len(outline_k)
    for i in range(n):
        (x1, y1), (x2, y2) = outline_k[i], outline_k[(i + 1) % n]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            c = not c
    return c


# ---------- 网络 ----------
net_items = {}
rename = {}
for name in circ["nets"]:
    if name in ("NC", "__NOCONNECT"):              # 未用引脚不属于任何网络
        continue
    nm = name.replace("$", "")
    rename[name] = nm
    ni = pcbnew.NETINFO_ITEM(board, nm)
    board.Add(ni)
    net_items[nm] = ni

# ---------- 封装 ----------
fps = {}
for part in circ["parts"]:
    lib, name = part["footprint"].split(":")
    fp = pcbnew.FootprintLoad(str(FP_DIR / f"{lib}.pretty"), name)
    if fp is None:
        sys.exit(f"封装加载失败: {part['footprint']}")
    fp.SetReference(part["ref"])
    fp.SetValue(part["value"][:40])
    fp.Value().SetVisible(False)
    fps[part["ref"]] = fp
    board.Add(fp)

for net, pins in circ["nets"].items():
    if net not in rename:
        continue
    for ref, pad_name in pins:
        for pad in fps[ref].Pads():
            if pad.GetName() == pad_name:
                pad.SetNet(net_items[rename[net]])

# 未接网络的焊盘：各建一个单焊盘网络（避免 DSN 把它们归入 __NOCONNECT 并被误布线）
for ref, fp in fps.items():
    for pad in fp.Pads():
        if pad.GetNetname() == "" and pad.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH:
            nm = f"unconnected-({ref}-{pad.GetName()})"
            if nm not in net_items:
                ni = pcbnew.NETINFO_ITEM(board, nm)
                board.Add(ni)
                net_items[nm] = ni
            pad.SetNet(net_items[nm])

# 安装孔
holes = []
for i, h in enumerate(pcb["mount_holes"], start=1):
    mh = pcbnew.FootprintLoad(str(FP_DIR / "MountingHole.pretty"), "MountingHole_2.7mm_M2.5")
    mh.SetReference(f"H{i}")
    mh.Reference().SetVisible(False)
    mh.SetPosition(V(*K(h["x"], h["y"])))
    board.Add(mh)
    holes.append((h["x"], h["y"]))


def place(ref, x, y, rot=0.0, flip=False):
    fp = fps[ref]
    fp.SetOrientationDegrees(0)
    fp.SetPosition(V(*K(x, y)))
    if flip and not fp.IsFlipped():
        fp.Flip(fp.GetPosition(), False)
    if rot:
        fp.SetOrientationDegrees(rot)


def bbox_mm(fp):
    bb = fp.GetBoundingBox(False, False)
    return (ToMM(bb.GetLeft()), ToMM(bb.GetTop()), ToMM(bb.GetRight()), ToMM(bb.GetBottom()))


def overlap(a, b, m):
    return not (a[2] + m <= b[0] or b[2] + m <= a[0] or a[3] + m <= b[1] or b[3] + m <= a[1])


EDGE_MARGIN, GAP = 0.8, 0.6
obstacles = []
for hx, hy in holes:                           # 安装孔禁布区（两面螺钉头）
    kx, ky = K(hx, hy)
    obstacles.append((kx - 3, ky - 3, kx + 3, ky + 3))

# ---- 布局：由 spec 的 pcb.layout 驱动 ----
LY = pcb["layout"]
OBST = {"top": list(obstacles), "bottom": list(obstacles)}     # 两面分别记录占位；通孔件同时占两面


def sides_of(ref):
    if any(p_.GetAttribute() == pcbnew.PAD_ATTRIB_PTH for p_ in fps[ref].Pads()):
        return ["top", "bottom"]
    return ["bottom" if fps[ref].IsFlipped() else "top"]


def fixed(ref):
    if ref != LY["usb"]["ref"]:                                # USB-C 故意伸出板边，其余固定件的焊盘须离板边 ≥ 0.55 mm（DRC 要求 0.5）
        for pad in fps[ref].Pads():
            pb = pad.GetBoundingBox()
            for cx, cy_ in ((ToMM(pb.GetLeft()), ToMM(pb.GetTop())), (ToMM(pb.GetRight()), ToMM(pb.GetTop())),
                            (ToMM(pb.GetLeft()), ToMM(pb.GetBottom())), (ToMM(pb.GetRight()), ToMM(pb.GetBottom()))):
                if not inside(cx, cy_) or dist_to_edges(cx, cy_) < 0.55:
                    sys.exit(f"固定位置的器件焊盘离板边不足 0.55 mm: {ref} 焊盘 {pad.GetName()}（检查 spec 的 pcb.layout）")
    bb = bbox_mm(fps[ref])
    for sd in sides_of(ref):
        hit = next((o for o in OBST[sd] if overlap(bb, o, 0.2)), None)
        if hit:
            sys.exit(f"固定位置的器件重叠或超出禁布区: {ref} 占位 {[round(v, 1) for v in bb]} 与已有占位 {[round(v, 1) for v in hit]} 相撞"
                     f"（板坐标 mm，中心在 ({BX}, {BY})；检查 spec 的 pcb.layout）")
        OBST[sd].append(bb)


front_y_local = -R_PCB if shape == "circle" else -W / 2        # USB 所在前缘的局部 y
usb_ref = LY["usb"]["ref"]
fps[usb_ref].SetPosition(V(BX, BY))
front_off = bbox_mm(fps[usb_ref])[3] - BY                      # 开口朝 KiCad +y（前），bbox 下沿为前端
fps[usb_ref].SetPosition(V(BX, BY - front_y_local + USB_OVERHANG - front_off))   # 前端恰好伸出前缘 USB_OVERHANG
fixed(usb_ref)
for ref, a in LY.get("anchors", {}).items():
    place(ref, a["x"], a["y"], rot=a.get("rot", 0), flip=a.get("side") == "bottom")
    fixed(ref)
ring = LY.get("ring")
ring_refs, ring_caps = [], []
if ring:                                                       # 环形排布（灯珠及其去耦电容）
    n_r = int(ring["count"])
    ring_refs = [f"{ring['prefix']}{k + 1}" for k in range(n_r)]
    ring_caps = [f"{ring['cap_prefix']}{k + 1}" for k in range(n_r)] if ring.get("cap_prefix") else []
    for k, ref in enumerate(ring_refs):
        ang = math.radians(float(ring.get("start_deg", 90)) - k * 360.0 / n_r)
        place(ref, ring["radius_mm"] * math.cos(ang), ring["radius_mm"] * math.sin(ang))
        fixed(ref)
        if ring_caps:
            cr = float(ring["cap_radius_mm"])
            place(ring_caps[k], cr * math.cos(ang), cr * math.sin(ang))
            fixed(ring_caps[k])

# 其余器件：按期望位置（局部坐标）自动避让，顺序即摆放顺序；值可写 [x, y] 或 {x, y, side}
unplaced = []
for ref, pv in LY.get("prefs", {}).items():
    px, py, flip = (pv["x"], pv["y"], pv.get("side") == "bottom") if isinstance(pv, dict) else (pv[0], pv[1], False)
    prot = pv.get("rot", 0) if isinstance(pv, dict) else 0
    done = False
    for rad in [k * 0.5 for k in range(0, 80)]:
        cands = [(0, 0)] if rad == 0 else [(rad * math.cos(a * math.pi / 18), rad * math.sin(a * math.pi / 18)) for a in range(36)]
        for dx, dy in cands:
            place(ref, px + dx, py + dy, rot=prot, flip=flip)
            bb = bbox_mm(fps[ref])
            corners = [(bb[0], bb[1]), (bb[2], bb[1]), (bb[0], bb[3]), (bb[2], bb[3])]
            if all(inside(*c) and dist_to_edges(*c) >= EDGE_MARGIN for c in corners) and \
               not any(overlap(bb, o, GAP) for sd in sides_of(ref) for o in OBST[sd]):
                for sd in sides_of(ref):
                    OBST[sd].append(bb)
                done = True
                break
        if done:
            break
    if not done:
        unplaced.append(ref)
missing = [r for r in fps if r not in LY.get("prefs", {}) and r not in LY.get("anchors", {}) and r != usb_ref
           and r not in ring_refs and r not in ring_caps]
if missing:
    sys.exit(f"spec 的 pcb.layout 没有覆盖这些器件: {missing}")
if unplaced:
    sys.exit(f"自动摆放失败，放不下: {unplaced}（需加大 PCB 或调整 spec）")
print(f"摆放完成：{len(fps)} 个器件，{len(holes)} 个安装孔")

OUT.mkdir(parents=True, exist_ok=True)
pcb_path = OUT / "lit_board.kicad_pcb"
if rules:
    # KiCad CLI reads the job's .kicad_pro, rather than the Python object's defaults.
    default_class = {"name": "Default", "track_width": track_mm, "clearance": clearance_mm,
                     "via_diameter": via_mm, "via_drill": drill_mm}
    classes = [default_class]
    if power_nets:
        classes.append({**default_class, "name": "Power", "track_width": rules["power_track"]})
    project = {
        "meta": {"filename": pcb_path.with_suffix(".kicad_pro").name, "version": 1},
        "board": {"design_settings": {"rules": {"min_track_width": track_mm,
                                                "min_clearance": clearance_mm,
                                                "min_through_hole_diameter": drill_mm}}},
        "net_settings": {"meta": {"version": 3}, "classes": classes,
                         "netclass_patterns": [{"pattern": net, "netclass": "Power"} for net in power_nets]},
    }
    pcb_path.with_suffix(".kicad_pro").write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")
    if rules.get("reference_layer") == "fab":
        for fp in fps.values():
            fp.Reference().SetLayer(pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab)
board.BuildConnectivity()
pcbnew.SaveBoard(str(pcb_path), board)
placement = pcb_path.read_bytes()
# 重新载入：从文件载入的板子带有工程设置，铺地填充才不会崩溃（KiCad 7 的已知限制）
def load_placement():
    pcb_path.write_bytes(placement)
    placed = pcbnew.LoadBoard(str(pcb_path))
    try:
        set_routing_classes(placed)
    except (AttributeError, TypeError) as e:
        if rules:
            raise
        print("警告: 未能设置默认网络类规则:", e)
    return placed


board = load_placement()

report = []


def import_ses(brd, ses_path):
    """解析 Freerouting 的 SES 结果并写入板子（KiCad 7 的 Python 接口不能对已载入的板子导入 SES）。
    导入后清理：1) 删除落在另一段同层同网络走线内部的重叠短走线；2) 反复删除端点悬空的走线。"""
    import re
    t = Path(ses_path).read_text(encoding="utf-8")
    n = int(re.search(r"\(resolution\s+\w+\s+(\d+)\)", t).group(1))
    mm = lambda v: int(v) / n / 1000.0                      # 分辨率为 um 的 n 倍
    segs, via_list = [], []
    for blk in re.split(r"\n\s*\(net ", t[t.index("(network_out"):])[1:]:
        name = blk.split("\n", 1)[0].strip().strip('"')
        if name == "__NOCONNECT":                            # 安装孔等无网络焊盘的伪网络，不导入
            continue
        net = brd.FindNet(name)
        if net is None:
            continue
        for m in re.finditer(r"\(path\s+(\S+)\s+(\d+)\s+([^)]*)\)", blk):
            layer = pcbnew.F_Cu if m.group(1) == "F.Cu" else pcbnew.B_Cu
            c = m.group(3).split()
            pts = [(mm(c[i]), -mm(c[i + 1])) for i in range(0, len(c) - 1, 2)]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                tr = pcbnew.PCB_TRACK(brd)
                tr.SetStart(V(x1, y1)); tr.SetEnd(V(x2, y2))
                tr.SetWidth(FromMM(mm(m.group(2)))); tr.SetLayer(layer); tr.SetNet(net)
                brd.Add(tr)
                segs.append([tr, layer, net.GetNetCode(), (x1, y1), (x2, y2), True])
        for m in re.finditer(r'\(via\s+"?[^"\s]+"?\s+(-?\d+)\s+(-?\d+)', blk):
            v = pcbnew.PCB_VIA(brd)
            x, y = mm(m.group(1)), -mm(m.group(2))
            v.SetPosition(V(x, y))
            v.SetViaType(pcbnew.VIATYPE_THROUGH)
            v.SetWidth(FromMM(via_mm)); v.SetDrill(FromMM(drill_mm))
            v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); v.SetNet(net)
            brd.Add(v)
            via_list.append((x, y, via_mm / 2, net.GetNetCode()))

    def dist_pt_seg(p, a_, b_):
        dx, dy = b_[0] - a_[0], b_[1] - a_[1]
        d2 = dx * dx + dy * dy
        t_ = 0 if d2 == 0 else max(0, min(1, ((p[0] - a_[0]) * dx + (p[1] - a_[1]) * dy) / d2))
        return math.hypot(p[0] - (a_[0] + t_ * dx), p[1] - (a_[1] + t_ * dy))

    removed = 0
    for i, si in enumerate(segs):                           # 1) 重叠短走线
        for j, sj in enumerate(segs):
            if i == j or not si[5] or not sj[5] or si[1] != sj[1] or si[2] != sj[2]:
                continue
            li, lj = math.dist(si[3], si[4]), math.dist(sj[3], sj[4])
            if dist_pt_seg(si[3], sj[3], sj[4]) < 0.002 and dist_pt_seg(si[4], sj[3], sj[4]) < 0.002 \
                    and (li < lj - 1e-6 or (abs(li - lj) <= 1e-6 and i > j)):
                brd.Remove(si[0]); si[5] = False; removed += 1
                break

    pads = []                                               # (netcode, bbox mm, 是否在两面, 层)
    for fp in brd.GetFootprints():
        for pad in fp.Pads():
            bb = pad.GetBoundingBox()
            pads.append((pad.GetNetCode(), (ToMM(bb.GetLeft()), ToMM(bb.GetTop()), ToMM(bb.GetRight()), ToMM(bb.GetBottom())), pad))

    def end_ok(pt, seg):
        for nc, (x0, y0, x1, y1), pad in pads:
            if nc == seg[2] and pad.IsOnLayer(seg[1]) and x0 - 0.01 <= pt[0] <= x1 + 0.01 and y0 - 0.01 <= pt[1] <= y1 + 0.01:
                return True
        for vx, vy, r, nc in via_list:
            if nc == seg[2] and math.hypot(pt[0] - vx, pt[1] - vy) <= r + 0.01:
                return True
        for o in segs:
            if o is not seg and o[5] and o[1] == seg[1] and o[2] == seg[2] and dist_pt_seg(pt, o[3], o[4]) < 0.002:
                return True
        return False

    changed = True
    while changed:                                          # 2) 反复删除悬空走线
        changed = False
        for sg in segs:
            if sg[5] and not (end_ok(sg[3], sg) and end_ok(sg[4], sg)):
                brd.Remove(sg[0]); sg[5] = False; removed += 1; changed = True
    brd.BuildConnectivity()
    return sum(1 for s_ in segs if s_[5]), len(via_list), removed


def log(s=""):
    print(s)
    report.append(s)


# ---------- 布线 → 铺地 → DRC（最多重试 3 次，Freerouting 每次结果略有差异）----------
def fill_zone_and_drc():
    gnd = board.FindNet("GND")
    z = pcbnew.ZONE(board)
    z.SetLayer(pcbnew.B_Cu)
    z.SetNet(gnd)
    z.SetMinThickness(FromMM(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL if rules.get("solid_ground") else pcbnew.ZONE_CONNECTION_THERMAL)
    ol = z.Outline()
    ol.NewOutline()
    for x, y in outline_k:
        ol.Append(FromMM(x), FromMM(y))
    board.Add(z)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.BuildConnectivity()
    pcbnew.SaveBoard(str(pcb_path), board)
    drc_path = OUT / "drc_report.txt"
    result = subprocess.run(
        ["kicad-cli", "pcb", "drc", "--format", "json", "--output", str(drc_path), str(pcb_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip())
    data = json.loads(drc_path.read_text(encoding="utf-8"))
    violations = data["violations"]
    lib_warn = sum(item["type"] == "lib_footprint_issues" for item in violations)
    return len(violations) - lib_warn, len(data["unconnected_items"]), lib_warn


def design_digest():
    components = []
    for fp in sorted(board.GetFootprints(), key=lambda item: item.GetReference()):
        pads = sorted([
            (p.GetName(), p.GetNetname(), p.GetPosition().x, p.GetPosition().y,
             p.GetSize().x, p.GetSize().y, p.GetDrillSize().x, p.GetDrillSize().y, int(p.GetShape()))
            for p in fp.Pads()
        ])
        footprint_id = fp.GetFPID()
        components.append((fp.GetReference(), fp.GetValue(), str(footprint_id.GetLibNickname()),
                           str(footprint_id.GetLibItemName()), fp.IsFlipped(), fp.GetOrientationDegrees(), pads))
    data = json.dumps([pcb, outline_local, components], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def apply_route(session_path):
    if rules.get("native_session"):
        if not pcbnew.ImportSpecctraSES(board, str(session_path)):
            raise RuntimeError("KiCad 原生 SES 导入失败")
        imported = list(board.GetTracks())
        vias = sum(track.Type() == pcbnew.PCB_VIA_T for track in imported)
        wires = len(imported) - vias
        log(f"KiCad 原生导入: {wires} 段走线，{vias} 个过孔")
    else:
        wires, vias, removed = import_ses(board, session_path)
        log(f"导入布线结果: {wires} 段走线，{vias} 个过孔（清理冗余/悬空走线 {removed} 段）")
    return wires > 0


routed = False
unconnected = viol = lib_warn = None
if not NO_ROUTE:
    dsn, ses = OUT / "lit_board.dsn", OUT / "lit_board.ses"
    pinned = ROOT / "pcb/reference_route.ses"
    if not pinned.is_file():
        pinned = SOURCE / "pcb/reference_route.ses"
    signature = pinned.with_suffix(".sha256")
    validated = False
    if pinned.is_file() and signature.is_file():
        if design_digest() == signature.read_text(encoding="ascii").strip():
            try:
                routed = apply_route(pinned)
                viol, unconnected, lib_warn = fill_zone_and_drc()
                validated = routed and viol == 0 and unconnected == 0
            except Exception as error:
                log(f"已验证布线基线无法导入: {error}")
            if validated:
                log("已使用同一设计的布线基线，本次重新铺地并通过 KiCad DRC")
            else:
                log("布线基线未通过本次 DRC，转入重新布线")
                board = load_placement()
                routed = False
                unconnected = viol = lib_warn = None
        else:
            log("布线设计已变化，转入重新布线")
    if not validated and not JAR.exists():
        log(f"[WARN] 未找到 Freerouting（{JAR}），跳过自动布线")
    elif not validated:
        best_attempt = None
        for attempt in range(1, 4):
            if attempt > 1:
                board = load_placement()
            if not pcbnew.ExportSpecctraDSN(board, str(dsn)):
                log("[FAIL] 导出 DSN 失败")
                break
            if ses.exists():
                ses.unlink()
            log(f"运行 Freerouting（第 {attempt} 次）…")
            cmd = ["java", "-Djava.awt.headless=true", "-jar", str(JAR), "-de", str(dsn), "-do", str(ses), "-mp", "40"]
            if rules.get("optimize") is False:
                cmd.extend(["-mt", "0"])
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=280,
                                   env={**os.environ, "FREEROUTING__GUI__ENABLED": "false"})
                (OUT / "freerouting.log").write_text((r.stdout or "") + (r.stderr or ""), encoding="utf-8")
            except subprocess.TimeoutExpired:
                log("[WARN] Freerouting 超时")
            if not ses.exists():
                log("[WARN] Freerouting 未产生布线结果，详见 freerouting.log")
                continue
            try:
                routed = apply_route(ses)
            except Exception as e:
                log(f"[FAIL] 导入布线结果失败: {e}")
                continue
            try:
                viol, unconnected, lib_warn = fill_zone_and_drc()
            except Exception as e:
                log(f"[WARN] 铺地或 DRC 调用失败: {e}")
                break
            if viol == 0 and unconnected == 0:
                break
            score = (unconnected, viol)
            if best_attempt is None or score < best_attempt[0]:
                best_attempt = (score, lib_warn, routed, pcb_path.read_bytes(),
                                (OUT / "drc_report.txt").read_bytes())
            log(f"本次结果未达标（违规 {viol}，未连接 {unconnected}），重试")
        if best_attempt and (viol != 0 or unconnected != 0):
            (unconnected, viol), lib_warn, routed, saved_board, saved_report = best_attempt
            pcb_path.write_bytes(saved_board)
            (OUT / "drc_report.txt").write_bytes(saved_report)
            board = pcbnew.LoadBoard(str(pcb_path))
else:
    if rules:
        log(f"布线设计 SHA256: {design_digest()}")
    try:
        viol, unconnected, lib_warn = fill_zone_and_drc()
    except Exception as e:
        log(f"[WARN] 铺地或 DRC 调用失败: {e}")

tracks = [t for t in board.GetTracks()]
n_via = sum(1 for t in tracks if t.Type() == pcbnew.PCB_VIA_T)
log(f"布线: {'已导入' if routed else '未布线'}，走线段 {len(tracks) - n_via}，过孔 {n_via}")
log(f"DRC: 违规 {viol}，未连接项 {unconnected}（另有 {lib_warn} 条封装库登记警告，已忽略）")

# ---------- 制造输出 ----------
def cli(*args):
    r = subprocess.run(["kicad-cli", "pcb", "export", *args], capture_output=True, text=True)
    return r.returncode == 0, (r.stderr or r.stdout).strip()[:160]


gdir, ddir = OUT / "gerber", OUT / "drill"
fab = OUT / "lit_fab.zip"
fab.unlink(missing_ok=True)
verified = routed and viol == 0 and unconnected == 0
exports_ok = False
if verified:
    gdir.mkdir(exist_ok=True)
    ddir.mkdir(exist_ok=True)
    exports_ok = True
    for name, args in [
        ("Gerber", ["gerbers", "--output", str(gdir), str(pcb_path)]),
        ("钻孔", ["drill", "--output", str(ddir) + "/", str(pcb_path)]),
        ("坐标", ["pos", "--output", str(OUT / "lit_board.pos"), "--units", "mm", "--side", "both", str(pcb_path)]),
        ("STEP", ["step", "--output", str(OUT / "lit_board.step"), "--board-only", "--force", str(pcb_path)]),
    ]:
        ok, msg = cli(*args)
        exports_ok &= ok
        log(f"导出 {name}: {'成功' if ok else '失败 ' + msg}")
    if exports_ok:
        import zipfile
        with zipfile.ZipFile(fab, "w", zipfile.ZIP_DEFLATED) as zf:
            for directory in (gdir, ddir):
                for file in sorted(directory.iterdir()):
                    if file.is_file():
                        zf.write(file, file.name)
else:
    log("布线或 DRC 未通过，保留诊断数据，未生成制造包")

# ---------- 布局 JSON（供结构检查）----------
fps = {fp.GetReference(): fp for fp in board.GetFootprints() if not fp.GetReference().startswith("H")}
layout = {"outline_local": outline_local, "parts": []}
for ref, fp in list(fps.items()):
    bb = bbox_mm(fp)
    x0, x1 = bb[0] - BX, bb[2] - BX
    y_a, y_b = BY - bb[3], BY - bb[1]                      # 局部 y（向后为正）
    pos = fp.GetPosition()
    side = "bottom" if fp.IsFlipped() else "top"
    layout["parts"].append({"ref": ref, "footprint": str(fp.GetFPID().GetLibItemName()), "side": side,
                            "x": round(ToMM(pos.x) - BX, 3), "y": round(BY - ToMM(pos.y), 3),
                            "bbox": [round(x0, 3), round(y_a, 3), round(x1, 3), round(y_b, 3)],
                            "height_mm": height_of(str(fp.GetFPID().GetLibItemName()))})
(OUT.parent / "board_layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=1), encoding="utf-8")

# ---------- 预览图 ----------
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon, Rectangle, Circle
    fig, ax = plt.subplots(figsize=(8, 7), dpi=150)
    ax.add_patch(Polygon(outline_k, closed=True, fc="#e8f3e8", ec="k", lw=1.2))
    for t in tracks:
        if t.Type() == pcbnew.PCB_VIA_T:
            p = t.GetPosition()
            try:
                width = t.GetWidth(pcbnew.F_Cu)
            except TypeError:
                width = t.GetWidth()
            ax.add_patch(Circle((ToMM(p.x), ToMM(p.y)), ToMM(width) / 2, fc="gold", ec="k", lw=0.3))
        else:
            a, b = t.GetStart(), t.GetEnd()
            ax.plot([ToMM(a.x), ToMM(b.x)], [ToMM(a.y), ToMM(b.y)],
                    color="#c33" if t.GetLayer() == pcbnew.F_Cu else "#36c", lw=max(0.6, ToMM(t.GetWidth()) * 3), solid_capstyle="round", alpha=0.85)
    for ref, fp in fps.items():
        b = bbox_mm(fp)
        ax.add_patch(Rectangle((b[0], b[1]), b[2] - b[0], b[3] - b[1], fill=False, ec="#555" if not fp.IsFlipped() else "#999", ls="-" if not fp.IsFlipped() else "--", lw=0.6))
        ax.text((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, ref, fontsize=5, ha="center", va="center")
        for pad in fp.Pads():
            p = pad.GetPosition(); s = pad.GetSize()
            ax.add_patch(Rectangle((ToMM(p.x) - ToMM(s.x) / 2, ToMM(p.y) - ToMM(s.y) / 2), ToMM(s.x), ToMM(s.y), fc="#d4a017", ec="none", alpha=0.7))
    for hx, hy in holes:
        kx, ky = K(hx, hy); ax.add_patch(Circle((kx, ky), 1.35, fc="w", ec="k"))
    xs_, ys_ = [q[0] for q in outline_k], [q[1] for q in outline_k]; ax.set_xlim(min(xs_) - 4, max(xs_) + 4); ax.set_ylim(max(ys_) + 6, min(ys_) - 4); ax.set_aspect("equal")
    ax.set_title("lit board (top view; red=F.Cu, blue=B.Cu, dashed=bottom-side parts)", fontsize=8)
    fig.savefig(OUT.parent / "board_preview.png"); plt.close(fig)
except Exception as e:
    log(f"[WARN] 预览图生成失败: {e}")

ok = verified and exports_ok
log("结论: " + ("布线完成且 DRC 通过" if ok else "未达标，见上方信息"))
(OUT.parent / "board_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
sys.exit(0 if ok else 1)
