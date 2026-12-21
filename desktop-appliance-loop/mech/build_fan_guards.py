"""Build Candidate A fan guards from the IIINNOW product specification."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import cadquery as cq
import yaml


def rim_section(radius, depth, wall):
    # The two mating faces meet at Y=0. Positive Y is rearward.
    end = depth / 2
    return [(radius-wall, 0), (radius, 0),
               (radius, end-1), (radius-1, end),
               (radius-3.4, end), (radius-3.4, end-3),
               (radius-wall, end-5)]


def guard(radius, depth, wall, center_z, direction, count, twist_deg):
    end = depth / 2
    section = rim_section(radius, depth, wall)
    ring = (cq.Workplane("XY").polyline([(r, direction*y) for r,y in section])
            .close().revolve(360, (0,0), (0,1)).val())
    inner = 18.0
    rib_outer = radius-2.6

    def flank(offset):
        points = []
        for index in range(9):
            fraction = index / 8
            r = inner-1 + (rib_outer-inner+1)*fraction
            angle = math.radians(twist_deg)*fraction**1.2 + offset/r
            points.append((r*math.cos(angle), r*math.sin(angle)))
        return points

    y = direction*(end-0.4)
    plane = cq.Plane((0,y,0), (1,0,0), (0,-direction,0))
    left, right = flank(-0.9), flank(0.9)[::-1]
    rib = (cq.Workplane(plane).moveTo(*left[0]).spline(left[1:], includeCurrent=True)
           .lineTo(*right[0]).spline(right[1:], includeCurrent=True)
           .close().extrude(wall).val())
    hub = cq.Workplane(plane).circle(inner).extrude(wall).val()
    ribs = [rib.rotate((0,0,0),(0,1,0), i*360/count) for i in range(count)]
    return ring.fuse(hub, *ribs).clean().translate((0,0,center_z))


DRAWING_DIMENSIONS = ("outer_diameter", "axial_depth", "nominal_rim_wall")
# Internal draft presets, not manufacturing process qualifications.
DRAWING_GRADE_DEVIATIONS_MM = {
    "C": (0.50, 0.30, 0.15),
    "B": (0.25, 0.15, 0.08),
    "A": (0.10, 0.08, 0.04),
}


def drawing_tolerances(mech):
    """Return explicit signed lower/upper deviations in millimetres."""
    grade = mech.get("guard_drawing_grade", "C")
    if not isinstance(grade, str) or grade not in DRAWING_GRADE_DEVIATIONS_MM:
        raise ValueError("mech.guard_drawing_grade must be C, B, or A.")
    config = mech.get("guard_drawing_tolerances_mm", {})
    if not isinstance(config, dict) or set(config) - {"front", "rear"}:
        raise ValueError("mech.guard_drawing_tolerances_mm must map front/rear to dimensions.")
    for part, dimensions in config.items():
        if not isinstance(dimensions, dict) or set(dimensions) != set(DRAWING_DIMENSIONS):
            raise ValueError(f"Specify all three drawing dimensions for {part}.")
        for key, pair in dimensions.items():
            if (not isinstance(pair, list) or len(pair) != 2 or
                    any(type(value) not in (int, float) or not math.isfinite(value) for value in pair) or
                    not pair[0] <= 0 <= pair[1] or pair[0] == pair[1]):
                raise ValueError(f"Invalid drawing deviation for {part}.{key}; expected [lower, upper].")
    preset = dict(zip(DRAWING_DIMENSIONS, DRAWING_GRADE_DEVIATIONS_MM[grade], strict=True))
    return grade, {name: config.get(name, {key: [-dev, dev] for key, dev in preset.items()})
                   for name in ("front", "rear")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--appearance", action="store_true", help="Export Stage 01 drawings and geometry")
    args = parser.parse_args()
    source = args.spec.read_bytes()
    spec = yaml.safe_load(source)
    mech = spec["mech"]
    grade, tolerances = drawing_tolerances(mech) if args.appearance else (None, {})
    frame = float(mech["fan_frame"]["size_mm"])
    thickness = float(mech["fan_frame"]["thickness_mm"])
    wall = float(mech["wall_thickness_mm"])
    clearance = float(mech["stack"]["clearance_mm"])
    radius = frame/math.sqrt(2) + clearance + wall
    axial_allowance = 10.0
    depth = thickness + 2*axial_allowance
    center_z = mech["stack"]["base_h_mm"] + mech["stack"]["neck_mm"] + radius
    expected = (2*radius, depth, center_z+radius)
    envelope = mech["envelope_mm"]
    if any(size > envelope[key] for size,key in zip(expected, ("l","w","h"))):
        raise ValueError("Guard exceeds the project envelope.")
    parts = {
        "front": guard(radius, depth, wall, center_z, -1, 36, 36),
        "rear": guard(radius, depth, wall, center_z, 1, 36, 18),
    }
    block = cq.Workplane("XY").box(frame, thickness, frame).translate((0,0,center_z)).val()
    args.output.mkdir(parents=True, exist_ok=True)
    assembly = cq.Assembly(name="LIT Candidate A fan guards")
    imported = {}
    for name, part in parts.items():
        if not part.isValid() or len(part.Solids()) != 1:
            raise ValueError(f"{name} must be one valid solid.")
        assembly.add(part, name=f"{name.capitalize()} guard", color=cq.Color(.91,.92,.94))
        path = args.output / f"lit-a-{name}-guard.step"
        cq.exporters.export(part, str(path))
        imported[name] = cq.importers.importStep(str(path)).val()
        assert imported[name].isValid() and len(imported[name].Solids()) == 1
    path = args.output / "lit-a-guards-assembly.step"
    assembly.export(str(path))
    model = cq.importers.importStep(str(path)).val()
    assert model.isValid() and len(model.Solids()) == 2
    bounds = model.BoundingBox()
    assert math.isclose(bounds.xlen, 2*radius, abs_tol=0.001)
    assert math.isclose(bounds.ylen, depth, abs_tol=0.001)
    assert math.isclose(bounds.zmax, expected[2], abs_tol=0.001)
    assert abs(imported["front"].BoundingBox().ymax) < 0.001
    assert abs(imported["rear"].BoundingBox().ymin) < 0.001
    overlap = {
        "front_rear": imported["front"].intersect(imported["rear"]).Volume(),
        "front_frame": imported["front"].intersect(block).Volume(),
        "rear_frame": imported["rear"].intersect(block).Volume(),
    }
    assert all(abs(value) < 1e-6 for value in overlap.values()), overlap
    report = {
        "spec_version": spec["meta"]["version"],
        "spec_sha256": hashlib.sha256(source).hexdigest(),
        "reference_frame_mm": [frame, thickness, frame],
        "axis_center_z_mm": center_z,
        "mating_plane_y_mm": 0,
        "width_depth_height_mm": [bounds.xlen,bounds.ylen,bounds.zlen],
        "absolute_z_range_mm": [bounds.zmin,bounds.zmax],
        "nominal_rim_wall_mm": wall,
        "solid_counts": {"front":1,"rear":1,"assembly":2},
        "overlap_volume_mm3": overlap,
        "assumptions": {"axial_allowance_each_side_mm": axial_allowance,
                        "rib_count_per_guard": 36, "rib_width_mm": 1.8,
                        "front_and_rear_twist_deg": [36,18]},
    }
    (args.output / "lit-a-validation.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    if args.appearance:
        export_appearance(args.output, model, radius, depth, wall, report, grade, tolerances)
    print(f"网罩检查: 2 个有效实体，外径 {2*radius:.2f} mm，深 {depth:.2f} mm，参考框架无干涉")


def export_part_drawing(output, name, part, points, revision):
    dimensions = part["dimensions_mm"]
    radius = dimensions["outer_diameter"] / 2
    half_depth = dimensions["axial_depth"]
    limits = part["acceptance_limits_mm"]

    def dimension_label(key):
        nominal = dimensions[key]
        if limits is None:
            return f"{nominal:.4f}"
        lower, upper = limits[key]
        return f"{nominal:.4f} [{lower:.4f}, {upper:.4f}]"

    tolerance_note = ("Tolerances pending engineering approval." if limits is None
                      else "Bracketed values show proposed limits in mm.")
    scale = min(250 / radius, 170 / half_depth)
    profile = " ".join(f"{60 + r*scale:.4f},{285 - abs(y)*scale:.4f}" for r, y in points)
    drawing = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 400" role="img">
  <title>{part["part_number"]} rim-section drawing</title>
  <rect width="780" height="400" fill="white"/>
  <g font-family="sans-serif" fill="black">
    <text x="30" y="38" font-size="23">{part["part_number"]} · Rim section</text>
    <text x="30" y="64">Specification {revision[:12]} · Draft grade {part["tolerance_grade"]} · mm</text>
    <text x="380" y="112">D01 · Outside diameter: ⌀{dimension_label("outer_diameter")}</text>
    <text x="380" y="145">D02 · Axial depth: {dimension_label("axial_depth")}</text>
    <text x="380" y="178">D03 · Nominal rim wall: {dimension_label("nominal_rim_wall")}</text>
    <text x="380" y="224">A · Mating plane Y=0</text>
    <text x="380" y="253">B · Guard axis +Y at Z={part["axis_center_z_mm"]:.4f}</text>
    <text x="380" y="299">{tolerance_note}</text>
    <text x="30" y="360">ENGINEERING DRAFT · signed profile and features in geometry.json</text>
  </g>
  <g fill="none" stroke="black">
    <path d="M45 285H330 M60 95V315" stroke-dasharray="5 4"/>
    <polygon points="{profile}" stroke-width="2"/>
  </g>
  <text x="332" y="290">A</text><text x="51" y="87">B</text>
</svg>
"""
    (output / f"{name}-guard-drawing.svg").write_text(drawing, encoding="utf-8")


def export_appearance(output, model, radius, depth, wall, report, grade, tolerances):
    geometry = {
        "units": "mm",
        "axes": {"axis": "+Y", "mating_plane_y_mm": 0, "center_z_mm": report["axis_center_z_mm"]},
        "outer_diameter_mm": 2 * radius,
        "depth_mm": depth,
        "wall_mm": wall,
        "reference_frame_mm": report["reference_frame_mm"],
        "spec_sha256": report["spec_sha256"],
        "rim": {"plane": "radial-axial", "operation": "revolve", "angle_deg": 360},
        "grille": {**report["assumptions"], "hub_radius_mm": 18},
    }
    geometry["schema_version"] = 1
    geometry["tolerance_grade"] = grade
    geometry["parts"] = {}
    for name, direction in (("front", -1), ("rear", 1)):
        points = [(r, direction * y) for r, y in rim_section(radius, depth, wall)]
        geometry["rim"][name] = points
        part = {
            "part_number": f"LIT-A-{name.upper()}-GUARD",
            "drawing": f"{name}-guard-drawing.svg",
            "step": f"lit-a-{name}-guard.step",
            "axis_center_z_mm": report["axis_center_z_mm"],
            "dimensions_mm": {"outer_diameter": 2 * radius, "axial_depth": depth / 2,
                              "nominal_rim_wall": wall},
            "tolerance_grade": grade,
            "tolerances_mm": tolerances[name],
            "rim_profile_radial_axial_mm": points,
            "direction_y": direction,
            "rib_twist_deg": report["assumptions"]["front_and_rear_twist_deg"][0 if direction < 0 else 1],
        }
        deviations = part["tolerances_mm"]
        part["acceptance_limits_mm"] = None
        if deviations is not None:
            nominal = part["dimensions_mm"]
            limits = {key: [nominal[key] + lower, nominal[key] + upper]
                      for key, (lower, upper) in deviations.items()}
            if any(lower <= 0 or not math.isfinite(upper) for lower, upper in limits.values()):
                raise ValueError(f"Drawing limits must be finite and positive for {name}.")
            part["acceptance_limits_mm"] = limits
        geometry["parts"][name] = part
        export_part_drawing(output, name, part, points, report["spec_sha256"])
        # SVG local X is radius and SVG local Y is signed axial distance.
        path = "M " + " L ".join(f"{r:.12g} {y:.12g}" for r, y in points) + " Z"
        view_y = -depth / 2 if direction < 0 else 0
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {view_y} {radius} {depth/2}"'
               f' width="{radius}mm" height="{depth/2}mm">'
               f'<path d="{path}" fill="none" stroke="black"/></svg>\n')
        (output / f"{name}-rim.svg").write_text(svg, encoding="utf-8")
    (output / "geometry.json").write_text(json.dumps(geometry, indent=2) + "\n", encoding="utf-8")
    for name, camera in (("front-view", (0, -1, 0)), ("side-view", (1, 0, 0)),
                         ("cad-preview", (1, -1.5, 0.8))):
        cq.exporters.export(model, str(output / f"{name}.svg"), opt={
            "width": 720, "height": 480, "projectionDir": camera,
            "showAxes": False, "showHidden": False,
        })


if __name__ == "__main__":
    main()
