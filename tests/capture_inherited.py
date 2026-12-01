# SPDX-License-Identifier: MPL-2.0
"""Differential checks against the immutable source snapshot using real KLayout."""
import ast
import hashlib
import json
import math
import os
import re
from pathlib import Path
import xml.etree.ElementTree as ET

import pya


# Explicit inherited set; new components are verified separately.
# The private baseline may contain additional recipes.
INHERITED_PCELL_NAMES = (
    'Elec_CoplanarLine',
    'Elec_GSGPad',
    'Elec_GSGPad_S',
    'Elec_InterdigitCap',
    'Elec_PNContact',
    'Elec_PadArray',
    'Elec_PadArrayOctagon',
    'Elec_Resistor',
    'GC_Focusing',
    'GC_Focusing_Elliptic',
    'MARK_ChipArea',
    'MARK_GlobalArea',
    'TEST_BarArray',
    'WG_Bend90',
    'WG_BraggGrating',
    'WG_DirectionalCoupler',
    'WG_EdgeCoupler',
    'WG_MMI1x2',
    'WG_MMI2x2',
    'WG_Microring',
    'WG_Racetrack',
    'WG_RectSpiral',
    'WG_SBend',
    'WG_SBendCos',
    'WG_Straight',
    'WG_StraightRib',
    'WG_Taper',
    'WG_TaperExp',
)


def shape_snapshot(cell, layer_map=None, *, exclude_layers=(), omit_route_length=False):
    layout = pya.Layout()
    layout.dbu = cell.layout().dbu
    flat = layout.create_cell("snapshot")
    flat.copy_tree(cell)
    flat.flatten(True)
    if omit_route_length:
        # Length annotation placement/rounding intentionally changed in 0.16.2.
        # Keep the core, ports, warning text and full-precision COMPREC comparison.
        for index in layout.layer_indexes():
            for shape in list(flat.shapes(index).each()):
                if shape.is_text() and re.fullmatch(r"[0-9]+(?:\.[0-9]+)? um", shape.text.string):
                    shape.delete()
    records = []
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        if (info.layer, info.datatype) in exclude_layers:
            continue
        shapes = []
        for shape in flat.shapes(index).each():
            if shape.is_box():
                shapes.append(("box", shape.box.to_s()))
            elif shape.is_polygon():
                shapes.append(("polygon", shape.polygon.to_s()))
            elif shape.is_simple_polygon():
                shapes.append(("simple_polygon", shape.simple_polygon.to_s()))
            elif shape.is_path():
                path = shape.path
                if info.datatype == 1:
                    # Port helper direction was corrected to outward in 0.13.1.
                    # Compare its physical geometry; separately test signed ports.
                    pts = list(path.each_point())
                    assert len(pts) == 2 and path.bgn_ext == path.end_ext == 0
                    pts.sort(key=lambda p: (p.x, p.y))
                    path = pya.Path(pts, path.width)
                shapes.append(("path", path.to_s()))
            elif shape.is_text():
                text = shape.text
                # New optional ruler paths do not alter the inherited recipe.
                # Their numeric meaning and persistence are tested separately.
                if (info.layer, info.datatype) == (104, 9):
                    payload = json.loads(text.string)
                    payload.pop("paths", None)
                    # Only the public route label changed; geometry/parameters stay comparable.
                    if payload.get("component") == "PolygonWG":
                        payload["component"] = "PolygonWG_v10"
                    text.string = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                shapes.append(("text", text.to_s()))
            else:
                raise AssertionError("Uncovered shape type: " + shape.to_s())
        if shapes:
            pair = (layer_map or {}).get((info.layer, info.datatype), (info.layer, info.datatype))
            records.append((*pair, sorted(shapes)))
    encoded = json.dumps(sorted(records), ensure_ascii=False, separators=(",", ":"))
    return {
        "sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "shapes": sum(len(row[2]) for row in records),
        "layers": sorted((row[0], row[1], len(row[2])) for row in records),
        "bbox": flat.bbox().to_s(),
    }


def reference_directory(repo):
    default = repo.parent / "klayout-photonic-workbench-private/reference/PhotonicsKit"
    base = Path(os.environ.get("PWB_REFERENCE_DIR", str(default)))
    if not (base / "manifest.json").is_file():
        raise FileNotFoundError("Private reference baseline not found. Set PWB_REFERENCE_DIR "
                                "to its PhotonicsKit directory: " + str(base))
    return base


def load_reference(repo):
    base = reference_directory(repo)
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8-sig"))
    for record in manifest["files"]:
        assert hashlib.sha256((base / record["path"]).read_bytes()).hexdigest() == record["sha256"]
    ns = {"__name__": "photonicskit_reference"}
    for name in ("PhotonicsCommon", "PhotonicsKit_PCell", "AutoSmoothWaveguideRouter", "ComponentExtractor"):
        path = base / "macros" / "PhotonicsKit" / (name + ".lym")
        code = ET.parse(path).getroot().findtext("text")
        exec(compile(code, str(path), "exec"), ns)
    return ns


def load_command_definitions(path, ns):
    # Commands end in main(). Inspect definitions without triggering a UI/file action.
    if path.suffix == ".lym":
        code = ET.parse(path).getroot().findtext("text")
    else:
        code = path.read_text(encoding="utf-8")
    tree = ast.parse(code, filename=str(path))
    tail = tree.body[-1]
    assert isinstance(tail, ast.Expr) and isinstance(tail.value, ast.Call)
    assert isinstance(tail.value.func, ast.Name) and tail.value.func.id == "main"
    tree.body.pop()
    exec(compile(tree, str(path), "exec"), ns)


def capture(repo, ns, reference, output_dir):
    library_name = "PhotonicsKit_PCells" if reference else "GeneralPhotonics_PCells"
    router_name = "PolygonWGLib_v10" if reference else "GeneralPhotonics_Routing"
    watcher = ns["wg_auto_watcher_poly_v10"] if reference else ns.router.watcher
    watcher.timer.stop()
    lib = pya.Library.library_by_name(library_name)
    names = sorted(lib.layout().pcell_names())
    if reference:
        assert set(INHERITED_PCELL_NAMES) <= set(names), names
        names = list(INHERITED_PCELL_NAMES)
    else:
        assert set(names) == set(INHERITED_PCELL_NAMES) | {"WG_Cross"}, names
        # Unregistered recipes must not remain hidden in the distributed source.
        source = ast.parse(ns.definition.pcell_file.read_text(encoding="utf-8"))
        assert {n.name for n in ast.walk(source) if isinstance(n, ast.ClassDef)} == set(names)
        names = list(INHERITED_PCELL_NAMES)
    result = {"pcell_names": names, "parameters": {}, "cases": {}}
    for name in names:
        decl = lib.layout().pcell_declaration(lib.layout().pcell_id(name))
        result["parameters"][name] = [
            (p.name, p.type, str(p.default)) for p in decl.get_parameters()
        ]
    cases = [(name, name, {}) for name in names]
    cases += [
        ("MMI1x2_sbend", "WG_MMI1x2", {"use_sbend": True}),
        ("MMI2x2_sbend_layer1", "WG_MMI2x2", {"use_sbend": True, "layer": pya.LayerInfo(1, 0)}),
        ("straight_custom", "WG_Straight", {"length": 21.37, "width": 0.7}),
        ("ring_without_drop", "WG_Microring", {"with_drop_waveguide": False}),
        ("MMI_without_ports", "WG_MMI1x2", {"ports": False}),
    ]
    for label, name, params in cases:
        layout = pya.Layout()
        layout.dbu = 0.001
        cell = layout.create_cell(name, library_name, params)
        assert cell is not None, label
        if name == "Elec_Resistor" and not reference:
            # This is a deliberate mask-layer change, not an ignored geometry difference.
            assert not cell.shapes(layout.layer(16, 0)).is_empty()
            assert cell.shapes(layout.layer(18, 5)).is_empty()
            result["cases"][label] = shape_snapshot(cell, {(16, 0): (18, 5)})
        else:
            result["cases"][label] = shape_snapshot(cell)
        assert result["cases"][label]["shapes"] > 0, label
    routes = {
        "route_straight": ([(0, 0), (20, 0)], 5),
        "route_right_angle": ([(0, 0), (20, 0), (20, 20)], 5),
        "route_oblique": ([(0, 0), (20, 0), (30, 10), (50, 10)], 5),
        "route_radius_warning": ([(0, 0), (2, 0), (2, 2)], 5),
    }
    for label, (points, radius) in routes.items():
        layout = pya.Layout()
        layout.dbu = 0.001
        path = pya.DPath([pya.DPoint(x, y) for x, y in points], 0.5)
        cell = layout.create_cell("PolygonWG_v10", router_name, {"path_obj": path, "radius": radius})
        if label == "route_radius_warning":
            if not reference:
                # The old polygon omitted both caps when its two straights
                # vanished. Check the repaired R=2 quarter-circle independently.
                pts = []
                for r, samples in ((2.25, range(33)), (1.75, range(32, -1, -1))):
                    for j in samples:
                        a = -math.pi / 2 + math.pi / 2 * j / 32
                        pts.append(pya.DPoint(r * math.cos(a), 2 + r * math.sin(a)))
                expected = pya.Region(pya.DPolygon(pts).to_itype(layout.dbu))
                actual = pya.Region(cell.begin_shapes_rec(layout.layer(0, 0)))
                assert (expected ^ actual).is_empty(), 'Radius-warning route cap geometry'
            # Its warning, path, ports and annotations still match the original;
            # the intentionally fixed physical polygon is checked above.
            result["cases"][label] = shape_snapshot(cell, exclude_layers=((0, 0),), omit_route_length=True)
            assert any(layer[0] == 998 for layer in result["cases"][label]["layers"])
        else:
            result["cases"][label] = shape_snapshot(cell, omit_route_length=True)
    # Extraction and GDS save/read on a synthetic hierarchy (no user layout).
    layout = pya.Layout()
    layout.dbu = 0.001
    top = layout.create_cell("TOP")
    mmi = layout.create_cell("WG_MMI1x2", library_name, {})
    straight = layout.create_cell("WG_Straight", library_name, {"length": 17.25})
    top.insert(pya.CellInstArray(mmi.cell_index(), pya.Trans(0, False, 10000, 20000)))
    top.insert(pya.CellInstArray(straight.cell_index(), pya.Trans(1, True, 50000, 60000)))
    result["extracted"] = (ns["extract_components"] if reference else ns.extractor.extract)(layout, top)
    assert len(result["extracted"]) == 2
    # Compare the shared physical inventory. The new extractor adds placement,
    # physical layers and port types; it no longer exports raw helper geometry.
    result["extracted"] = [dict(component_id=c["component_id"], component=c["component"],
        domains=c["domains"], params=c["params"], version=c["version"], cell=c["cell"],
        comprec_position=c["comprec_position"], ports=[dict(name=p["name"], domain=p["domain"],
            center=p["center"], width=p["width"], angle_deg=p["angle_deg"] % 180)
            for p in c["ports"]]) for c in result["extracted"]]
    before = shape_snapshot(top)
    gds = output_dir / "roundtrip.gds"
    layout.write(str(gds))
    restored = pya.Layout()
    restored.read(str(gds))
    assert shape_snapshot(restored.cell("TOP")) == before
    result["roundtrip"] = before
    # Drive the inherited watcher's actual callback in a real KLayout view.
    mw = pya.Application.instance().main_window()
    cv = mw.create_layout(1)
    active_layout = cv.layout()
    active_layout.dbu = 0.001
    active_top = active_layout.create_cell("ROUTE_TEST")
    cv.cell = active_top
    guide = active_layout.layer(0, 2)
    active_top.shapes(guide).insert(pya.DPath([pya.DPoint(0, 0), pya.DPoint(20, 0), pya.DPoint(20, 20)], 0.5))
    watcher.on_timeout()
    assert active_top.shapes(guide).is_empty()
    assert sum(1 for _ in active_top.each_inst()) == 1
    result["auto_route"] = shape_snapshot(active_top, omit_route_length=True)
    trench_file = output_dir / "trench.gds"
    source_before = shape_snapshot(active_top)
    context = {
        "layout": active_layout, "top_cell": active_top,
        "main_window": mw, "layout_view": mw.current_view(),
    }
    if reference:
        command = reference_directory(repo) / "macros/PhotonicsKit/GenerateTrench.lym"
        command_ns = dict(ns)
        load_command_definitions(command, command_ns)
        command_ns["build_output_path"] = lambda cv, top: str(trench_file)
        command_ns["generate_trench_copy"](context, 2.0)
    else:
        from photonic_workbench.trench import generate_trench_copy
        generate_trench_copy(context, 2.0, ns.definition, output_path=trench_file)
    assert shape_snapshot(active_top) == source_before
    trench = pya.Layout()
    trench.read(str(trench_file))
    result["trench"] = shape_snapshot(trench.top_cell())
    assert any(layer[0:2] == (0, 3) for layer in result["trench"]["layers"])
    assert not any(layer[1] in (1, 2, 9) for layer in result["trench"]["layers"])
    return result
