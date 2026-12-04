# SPDX-License-Identifier: MPL-2.0
"""PCell generation, geometry roundtrips, path conversion, and trench checks."""
import ast
import hashlib
import json
import math

import pya


PCELL_NAMES = (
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
    'WG_Cross',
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
    'WG_Termination',
)


def shape_snapshot(cell):
    layout = pya.Layout()
    layout.dbu = cell.layout().dbu
    flat = layout.create_cell("snapshot")
    flat.copy_tree(cell)
    flat.flatten(True)
    records = []
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        shapes = []
        for shape in flat.shapes(index).each():
            for kind in ("box", "polygon", "simple_polygon", "path", "text"):
                if getattr(shape, "is_" + kind)():
                    shapes.append((kind, getattr(shape, kind).to_s()))
                    break
            else:
                raise AssertionError("Uncovered shape type: " + shape.to_s())
        if shapes:
            records.append((info.layer, info.datatype, sorted(shapes)))
    encoded = json.dumps(sorted(records), ensure_ascii=False, separators=(",", ":"))
    return {
        "sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "shapes": sum(len(row[2]) for row in records),
        "layers": sorted((row[0], row[1], len(row[2])) for row in records),
        "bbox": flat.bbox().to_s(),
    }


def check_geometry(ns, output_dir):
    library_name = ns.definition.component_library
    router_name = ns.definition.routing_library
    watcher = ns.router.watcher
    watcher.timer.stop()
    lib = pya.Library.library_by_name(library_name)
    names = sorted(lib.layout().pcell_names())
    assert set(names) == set(PCELL_NAMES), names
    # Every distributed component class must be registered.
    source = ast.parse(ns.definition.pcell_file.read_text(encoding="utf-8"))
    assert {n.name for n in ast.walk(source) if isinstance(n, ast.ClassDef)} == set(names)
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
        if name == "Elec_Resistor":
            assert not cell.shapes(layout.layer(16, 0)).is_empty()
            assert cell.shapes(layout.layer(18, 5)).is_empty()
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
            # Check the R=2 quarter-circle when both straight sections vanish.
            pts = []
            for r, samples in ((2.25, range(33)), (1.75, range(32, -1, -1))):
                for j in samples:
                    a = -math.pi / 2 + math.pi / 2 * j / 32
                    pts.append(pya.DPoint(r * math.cos(a), 2 + r * math.sin(a)))
            expected = pya.Region(pya.DPolygon(pts).to_itype(layout.dbu))
            actual = pya.Region(cell.begin_shapes_rec(layout.layer(0, 0)))
            assert (expected ^ actual).is_empty(), 'Radius-warning route cap geometry'
        result["cases"][label] = shape_snapshot(cell)
        if label == "route_radius_warning":
            assert any(layer[0] == 998 for layer in result["cases"][label]["layers"])
    # Extraction and GDS save/read on a synthetic hierarchy (no user layout).
    layout = pya.Layout()
    layout.dbu = 0.001
    top = layout.create_cell("TOP")
    mmi = layout.create_cell("WG_MMI1x2", library_name, {})
    straight = layout.create_cell("WG_Straight", library_name, {"length": 17.25})
    top.insert(pya.CellInstArray(mmi.cell_index(), pya.Trans(0, False, 10000, 20000)))
    top.insert(pya.CellInstArray(straight.cell_index(), pya.Trans(1, True, 50000, 60000)))
    result["extracted"] = ns.extractor.extract(layout, top)
    assert len(result["extracted"]) == 2
    before = shape_snapshot(top)
    gds = output_dir / "roundtrip.gds"
    layout.write(str(gds))
    restored = pya.Layout()
    restored.read(str(gds))
    assert shape_snapshot(restored.cell("TOP")) == before
    result["roundtrip"] = before
    # Drive path conversion in a real KLayout view.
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
    result["auto_route"] = shape_snapshot(active_top)
    trench_file = output_dir / "trench.gds"
    source_before = shape_snapshot(active_top)
    context = {
        "layout": active_layout, "top_cell": active_top,
        "main_window": mw, "layout_view": mw.current_view(),
    }
    from photonic_workbench.trench import generate_trench_copy
    generate_trench_copy(context, 2.0, ns.definition, output_path=trench_file)
    assert shape_snapshot(active_top) == source_before
    trench = pya.Layout()
    trench.read(str(trench_file))
    result["trench"] = shape_snapshot(trench.top_cell())
    assert any(layer[0:2] == (0, 3) for layer in result["trench"]["layers"])
    assert not any(layer[1] in (1, 2, 9) for layer in result["trench"]["layers"])
    return result
