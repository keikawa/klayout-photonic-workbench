# SPDX-License-Identifier: MPL-2.0
"""Integration acceptance checks for process-bound recipes and GUI dispatch."""
from dataclasses import asdict, replace
import re
import json
from pathlib import Path
from unittest.mock import patch

import pya
import photonic_workbench as pwb

from photonic_workbench import runtime as runtimes, settings, trench
from photonic_workbench.process_operations import cleanup_cell
from photonic_workbench import BUNDLED_PDK_FILE
from photonic_workbench.pdk import PdkDefinition, load_pdk
from photonic_workbench.layer_conventions import DATATYPES
from check_geometry import shape_snapshot
from pdk_fixture import write_technology

PROCESS_FILE = BUNDLED_PDK_FILE.with_name("process.json")


def canonical(cell, reverse):
    layout = pya.Layout()
    layout.dbu = cell.layout().dbu
    flat = layout.create_cell("canonical")
    flat.copy_tree(cell)
    flat.flatten(True)
    result = []
    def original_layer_text(match):
        pair = tuple(map(int, match.group(0).split("/")))
        mapped = reverse.get(pair, pair)
        return "%d/%d" % mapped
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        pair = (info.layer, info.datatype)
        for shape in flat.shapes(index).each():
            description = shape.to_s()
            if shape.is_text():
                description = re.sub(r"\b\d+/\d+\b", original_layer_text, description)
            result.append((reverse.get(pair, pair), description))
    return sorted(result)


def check_processes(output_dir):
    general = load_pdk(BUNDLED_PDK_FILE)
    general_runtime = runtimes.current_runtime()
    # Component requirements are separate from the universal layer-type convention.
    invalid_process = replace(general.process, process_id="invalid", layers=tuple(
        layer for layer in general.process.layers if layer.name != "N_LOW"))
    libraries_before = set(pya.Library.library_names())
    technologies_before = set(pya.Technology.technology_names())
    try:
        runtimes.register_pdk(PdkDefinition(invalid_process, general.pcell_file,
            write_technology(output_dir / "invalid pdk", "PWB_Invalid"), general.waveguide_defaults))
    except ValueError as exc:
        assert "N_LOW" in str(exc)
    else:
        raise AssertionError("Missing component layer accepted")
    assert set(pya.Library.library_names()) == libraries_before
    assert set(pya.Technology.technology_names()) == technologies_before

    data = json.loads(PROCESS_FILE.read_text(encoding="utf-8"))
    data["id"] = "remapped"
    for n, layer in enumerate(data["layers"].values()):
        layer["layer"] = 2000 + n * 7
    data["layers"]["METAL_MARK"] = {"type": "general", "layer": 50000}
    # Move a complete PDK folder: its process and PCell file must still resolve locally.
    pdk_folder = output_dir / "standalone pdk"
    (pdk_folder / "data").mkdir(parents=True)
    process_file = pdk_folder / "data/process.json"
    process_file.write_text(json.dumps(data), encoding="utf-8")
    manifest = pdk_folder / "pdk.json"
    (pdk_folder / "pcells.py").write_bytes(general.pcell_file.read_bytes())
    manifest.write_text(json.dumps(dict(schema_version=4, process="data/process.json",
        pcells="pcells.py", waveguide_defaults=asdict(general.waveguide_defaults))), encoding="utf-8")
    write_technology(pdk_folder, "PWB_Remap")
    relocated = output_dir / "relocated pdk"
    assert pdk_folder.resolve().parent == output_dir.resolve()
    assert relocated.resolve().parent == output_dir.resolve()
    pdk_folder.rename(relocated)
    manifest = relocated / "pdk.json"
    assert not list(relocated.rglob("__init__.py"))
    alternative = load_pdk(manifest)
    runtime = runtimes.register_pdk(alternative)
    assert runtime.provider is not general_runtime.provider
    assert Path(runtime.provider.__file__).resolve() == (relocated / "pcells.py").resolve()
    assert runtimes.register_pdk(alternative) is runtime
    tech = pya.Technology.technology_by_name(alternative.technology)
    assert Path(tech.base_path()).resolve() == relocated.resolve()
    assert tech.save_layout_options.gds2_max_vertex_count == 8000
    assert Path(tech.eff_layer_properties_file()).is_relative_to(output_dir)
    assert not Path(tech.eff_layer_properties_file()).is_relative_to(relocated)
    assert runtime.pcell_library.technologies() == [alternative.technology]
    assert runtime.router.library.technologies() == [alternative.technology]
    reverse = {alternative.process.layer_map[role]: pair for role, pair in general.process.layer_map.items()}
    names = sorted(general_runtime.pcell_library.layout().pcell_names())
    for name in names:
        original_layout, changed_layout = pya.Layout(), pya.Layout()
        original_layout.technology_name = general.technology
        changed_layout.technology_name = alternative.technology
        original_layout.dbu = general.dbu_um
        changed_layout.dbu = alternative.dbu_um
        original = original_layout.create_cell(name, general.component_library, {})
        changed = changed_layout.create_cell(name, alternative.component_library, {})
        assert canonical(changed, reverse) == canonical(original, {}), "Remap differs: " + name
    assert set(DATATYPES) == {"waveguide", "general"}
    assert dict(DATATYPES["general"]) == {"core": 0}
    roles = alternative.process.layer_map
    check_layout = pya.Layout()
    check_layout.technology_name = alternative.technology
    resistor = check_layout.create_cell("Elec_Resistor", alternative.component_library, {})
    assert not resistor.shapes(check_layout.layer(*roles["RES_CONT.core"])).is_empty()
    res_number = roles["RES.core"][0]
    assert resistor.shapes(check_layout.layer(res_number, 5)).is_empty()
    # Generic shapes may use a general layer, but must not emit phantom optical ports.
    for name in ("WG_Straight", "WG_Bend90", "WG_MMI1x2", "WG_Microring"):
        drawn = check_layout.create_cell(name, alternative.component_library,
                                        {"layer": pya.LayerInfo(*roles["MET0.core"])})
        flat = check_layout.create_cell("GENERAL_" + name)
        flat.copy_tree(drawn)
        flat.flatten(True)
        assert not flat.shapes(check_layout.layer(*roles["MET0.core"])).is_empty()
        assert all(check_layout.get_info(index).datatype != 1 or flat.shapes(index).is_empty()
                   for index in check_layout.layer_indexes())
    cleanup_cell(resistor, check_layout, alternative.process, "helpers")
    assert not resistor.shapes(check_layout.layer(*roles["RES_CONT.core"])).is_empty()
    for layer in alternative.process.layers:
        for role, datatype in DATATYPES[layer.kind].items():
            assert layer.pair(role) == (layer.number, datatype)
    try:
        runtimes.register_pdk(replace(alternative, process=replace(alternative.process, version="conflicting")))
    except ValueError:
        pass
    else:
        raise AssertionError("Conflicting registration accepted")
    try:
        alternative.process.layer_map["WG0.core"] = (123, 456)
    except TypeError:
        pass
    else:
        raise AssertionError("Derived mapping is mutable")

    assert runtime.router.get_default_radius() == alternative.waveguide_defaults.bend_radius_um
    settings.write_float_config(alternative.setting_key("default_bend_radius_um"), 11.0)
    settings.write_float_config(alternative.setting_key("trench_width_um"), 4.0)
    assert runtime.router.get_default_radius() == 11.0
    assert general_runtime.router.get_default_radius() == 5.0
    assert trench.read_trench_width_um(alternative) == 4.0
    assert trench.read_trench_width_um(general) == 2.0
    mw = pya.Application.instance().main_window()
    cv = mw.create_layout(alternative.technology, 1)
    layout = cv.layout()
    # A valid view can have layers but no current cell while loading a layout.
    layout.layer(*roles["WG0.path"])
    assert runtime.active_context() is None
    runtime.router.watcher.on_timeout()
    top = layout.create_cell("REMAPPED")
    cv.cell = top
    displayed = {node.name: node for node in mw.current_view().each_layer() if not node.has_children()}
    assert displayed["WG0"].source_layer == alternative.process.layer_map["WG0.core"][0]
    assert displayed["WG0_PORT"].source_datatype == 1
    assert displayed["WG0"].fill_color & 0xffffff == 0x38761d
    assert displayed["METAL_MARK"].source_layer == 50000
    assert runtimes.current_runtime() is runtime
    roles = alternative.process.layer_map
    guide = layout.layer(*roles["WG0.path"])
    top.shapes(guide).insert(pya.DPath([pya.DPoint(0, 0), pya.DPoint(50, 0), pya.DPoint(50, 50)], 0.5))
    general_runtime.router.watcher.on_timeout()
    assert not top.shapes(guide).is_empty()
    runtime.router.watcher.on_timeout()
    assert top.shapes(guide).is_empty()
    route = next(top.each_inst()).cell
    assert route.pcell_parameters_by_name()["radius"] == 11.0
    assert not route.shapes(layout.layer(*roles["WG0.core"])).is_empty()
    assert route.shapes(layout.layer(0, 0)).is_empty()
    records = runtime.extractor.extract(layout, top)
    assert len(records) == 1 and len(records[0]["ports"]) == 2
    assert all(port["layer"] == {"layer": roles["WG0.core"][0], "datatype": 0} for port in records[0]["ports"])
    from photonic_workbench.ports import PORT_PREFIX
    mixed = layout.create_cell("WG_Straight", general.component_library, {"length": 13.})
    runtimes.prepare_save(layout)
    for cell in (route, mixed):
        assert sum(m.name.startswith(PORT_PREFIX) for m in cell.each_meta_info()) == 2

    # A marker has its own purpose, rather than borrowing a waveguide etch role.
    mark = layout.layer(*roles["METAL_MARK.core"])
    unrelated = layout.layer(50001, 2)
    for index in (mark, unrelated):
        top.shapes(index).insert(pya.Box(60000, 0, 61000, 1000))
    source = shape_snapshot(top)
    output = output_dir / "remapped_trench.gds"
    trench.generate_trench_copy(dict(layout=layout, top_cell=top, main_window=mw,
        layout_view=mw.current_view()), 4.0, alternative, output_path=output)
    assert shape_snapshot(top) == source
    result = pya.Layout()
    result.read(str(output))
    out = result.top_cell()
    assert not out.shapes(result.layer(*roles["WG0.etch"])).is_empty()
    assert out.shapes(result.layer(*roles["WG0.core"])).is_empty()
    assert out.shapes(result.layer(*roles["WG0.port"])).is_empty()
    assert out.shapes(result.layer(*roles["WG0.path"])).is_empty()
    assert not out.shapes(result.layer(*roles["METAL_MARK.core"])).is_empty()
    assert not out.shapes(result.layer(50001, 2)).is_empty()
    cleanup_cell(route, layout, alternative.process, "ports")
    assert route.shapes(layout.layer(*roles["WG0.port"])).is_empty()
    assert not route.shapes(layout.layer(*roles["WG0.core"])).is_empty()

    # Same services work for one arbitrary named waveguide, with no tables or service factories.
    custom_dir = output_dir / "custom pdk"
    custom_dir.mkdir()
    (custom_dir / "dimensions.py").write_text("PORT_WIDTH = 0.5\n", encoding="utf-8")
    (custom_dir / "pcells.py").write_text("""import pya
from .dimensions import PORT_WIDTH
from photonic_workbench.ports import add_port
from photonic_workbench.component_records import add_component_record
REQUIRED_LAYERS = {"OPTICAL": "waveguide"}

def register_pcells(layout, process, layers, defaults):
    cell = layout.create_cell("Custom")
    add_port(cell, "A", pya.DPoint(0, 0), 0, PORT_WIDTH,
             layers["system.text"], layers["OPTICAL.port"])
    add_component_record(cell, "Custom", ["OPTICAL"], {})
""", encoding="utf-8")
    (custom_dir / "process.json").write_text(json.dumps(dict(schema_version=3, id="independent",
        version="1", layers={"OPTICAL": dict(type="waveguide", layer=60000)})), encoding="utf-8")
    (custom_dir / "pdk.json").write_text(json.dumps(dict(schema_version=4, process="process.json",
        pcells="pcells.py", waveguide_defaults=asdict(general.waveguide_defaults))), encoding="utf-8")
    write_technology(custom_dir, "PWB_Independent", dbu=0.002, styled=False)
    custom = load_pdk(custom_dir / "pdk.json")
    custom_runtime = runtimes.register_pdk(custom)
    assert custom_runtime.provider is not runtime.provider
    assert not list(custom_dir.rglob("__init__.py"))
    cv = mw.create_layout(custom.technology, 1)
    ly = cv.layout()
    assert ly.dbu == custom.dbu_um == 0.002
    assert custom_runtime.pcell_library.layout().dbu == 0.002
    assert custom_runtime.router.library.layout().dbu == 0.002
    ct = ly.create_cell("TOP")
    cv.cell = ct
    guide = ly.layer(60000, 2)
    ct.shapes(guide).insert(pya.DPath([pya.DPoint(0, 0), pya.DPoint(50, 0), pya.DPoint(50, 50)], 0.5))
    custom_runtime.router.watcher.on_timeout()
    assert ct.shapes(guide).is_empty()
    records = custom_runtime.extractor.extract(ly, ct)
    assert len(records) == 1 and records[0]["domains"] == ["OPTICAL"]
    assert len(records[0]["ports"]) == 2
    component = ly.create_cell("Custom", custom.component_library)
    ct.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans(1, False, 100, 200)))
    records = custom_runtime.extractor.extract(ly, ct)
    record = next(item for item in records if item["component"] == "Custom")
    port = record["ports"][0]
    assert port["name"] == "A" and port["domain"] == "OPTICAL"
    assert port["center"] == {"x": 100.0, "y": 200.0} and port["angle_deg"] == 90.0

    unknown = "PWB_Unregistered"
    pya.Technology.create_technology(unknown)
    cv = mw.create_layout(unknown, 1)
    ly = cv.layout()
    ct = ly.create_cell("UNKNOWN")
    cv.cell = ct
    ct.shapes(ly.layer(0, 2)).insert(pya.DPath([pya.DPoint(0, 0), pya.DPoint(20, 0)], 0.5))
    general_runtime.router.watcher.on_timeout()
    assert not ct.shapes(ly.layer(0, 2)).is_empty()
    toolbar = pwb._routing_toolbar
    toolbar.clearance.stepUp()
    assert not toolbar.clearance.isEnabled()
    try:
        runtimes.current_runtime()
    except ValueError:
        pass
    else:
        raise AssertionError("Unknown technology used default PDK")
    with patch.object(pya, "MessageBox") as box:
        for command in ("trench", "flatten", "extract"):
            runtimes.run_command(command)
            box.warning.assert_called_once()
            message = box.warning.call_args.args[1]
            assert unknown in message and general.technology in message
            box.warning.reset_mock()
    assert cv.technology == unknown
    runtimes.stop()
    return dict(status="passed", relocatable_pdk=True, technology_and_display_relocated=True, technology_dbu=True, local_pcells_without_init=True, remapped_pcells=len(names), fixed_datatypes=True,
                shared_routing_and_extraction=True, independent_settings=True,
                independent_resistor_contact=True, general_has_no_optical_ports=True,
                marker_preserved=True, registration_validation=True, unknown_technology_untouched=True)
